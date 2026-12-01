"""Administrator authentication and approval operations."""
import csv
import io
import json
import secrets
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from sqlalchemy import func, select, text, update

from app.core.exceptions import ProxyError, invalid_key
from app.core.security import DUMMY_HASH, hash_key, hash_password, verify_password
from app.dependencies import auth_limit, bearer
from app.models import AccountStateHistory, AdminAudit, AdminSession, AdminSetupToken, Alert, APIKey, ModelPolicy, ModelPricing, QuotaPolicy, RequestLog, User, UserModelPolicy, utcnow
from app.core.config import VERIFIED_MODELS
from app.services.quota_service import limits_and_usage, lock_quotas, resolved_limits
from app.schemas import Login, Register

router = APIRouter(prefix="/api/v1/admin", tags=["Administration"])


async def require_admin(request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    if not credentials:
        raise invalid_key()
    async with request.app.state.sessions() as session:
        row = (await session.execute(select(AdminSession, User).join(User, User.id == AdminSession.admin_id).where(
            AdminSession.token_hash == hash_key(credentials.credentials)))).first()
        if not row:
            raise invalid_key()
        token, user = row
        if token.revoked_at or token.expires_at <= utcnow() or user.role != "admin" or not user.is_active:
            raise invalid_key()
        return user


Admin = Annotated[User, Depends(require_admin)]


@router.post("/auth/login", dependencies=[Depends(auth_limit)])
async def login(data: Login, request: Request):
    async with request.app.state.sessions() as session:
        user = await session.scalar(select(User).where(User.email == str(data.email)))
    valid = await verify_password(user.password_hash if user else DUMMY_HASH, data.password.get_secret_value())
    if not user or not valid or user.role != "admin" or not user.is_active:
        async with request.app.state.sessions.begin() as session:
            session.add(AdminAudit(admin_id=user.id if user and user.role == "admin" else None, action="admin_login", result="failed"))
            await session.flush()
            failures = await session.scalar(select(func.count()).select_from(AdminAudit).where(
                AdminAudit.action == "admin_login", AdminAudit.result == "failed", AdminAudit.created_at >= utcnow() - timedelta(minutes=15)))
        if failures >= request.app.state.settings.admin_login_failure_alert_threshold:
            from app.services.alerts import record_alert
            await record_alert(request.app.state.sessions, "repeated_admin_login_failures", "warning", "Repeated administrator sign-in failures were detected within 15 minutes.")
        raise ProxyError(401, "INVALID_CREDENTIALS", "Invalid email or password.")
    token = secrets.token_urlsafe(32)
    expiry = utcnow() + timedelta(hours=8)
    async with request.app.state.sessions.begin() as session:
        session.add(AdminSession(admin_id=user.id, token_hash=hash_key(token), expires_at=expiry))
        session.add(AdminAudit(admin_id=user.id, action="admin_login", result="success"))
    from fastapi.responses import JSONResponse
    return JSONResponse({"access_token": token, "token_type": "bearer", "expires_at": expiry.isoformat()}, headers={"Cache-Control": "no-store"})


@router.get("/auth/me")
async def me(admin: Admin):
    return {"id": admin.id, "username": admin.username, "email": admin.email, "role": admin.role}


@router.post("/auth/logout")
async def logout(request: Request, admin: Admin, credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer)]):
    async with request.app.state.sessions.begin() as session:
        await session.execute(update(AdminSession).where(AdminSession.token_hash == hash_key(credentials.credentials), AdminSession.admin_id == admin.id).values(revoked_at=utcnow()))
        session.add(AdminAudit(admin_id=admin.id, action="admin_logout", result="success"))
    return {"message": "Logout successful"}


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=128, repr=False)
    new_password: str = Field(min_length=8, max_length=128, repr=False)


@router.post("/auth/change-password")
async def change_password(data: PasswordChange, request: Request, admin: Admin):
    if not await verify_password(admin.password_hash, data.current_password):
        raise ProxyError(401, "INVALID_CREDENTIALS", "Invalid email or password.")
    replacement = await hash_password(data.new_password)
    async with request.app.state.sessions.begin() as session:
        result = await session.execute(update(User).where(User.id == admin.id, User.password_hash == admin.password_hash, User.role == "admin", User.is_active.is_(True)).values(password_hash=replacement))
        if result.rowcount != 1:
            raise ProxyError(409, "ACCOUNT_CHANGED", "Account changed. Please sign in again.")
        await session.execute(update(AdminSession).where(AdminSession.admin_id == admin.id, AdminSession.revoked_at.is_(None)).values(revoked_at=utcnow()))
        session.add(AdminAudit(admin_id=admin.id, action="admin_password_change", result="success"))
    return {"message": "Password changed. Sign in again."}


class AdminPrivilegeChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: SecretStr = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=1000)


class AdminReset(AdminPrivilegeChange):
    new_password: SecretStr | None = Field(default=None, min_length=8, max_length=128)


class AdminCreate(AdminPrivilegeChange):
    username: str
    email: str
    new_password: SecretStr | None = Field(default=None, min_length=8, max_length=128)


def admin_create_validation_message(errors):
    # Use only known field names and fixed messages; never include input or Pydantic context.
    messages = {
        "username": "Username must be 3-32 characters using letters, numbers, or underscores.",
        "email": "Email must be a valid email address.",
        "new_password": "New administrator password must be 8-128 characters.",
        "password": "New administrator password must be 8-128 characters.",
        "current_password": "Current administrator password must be 1-128 characters.",
        "reason": "Reason is required and must be at most 1,000 characters.",
    }
    result = []
    for error in errors:
        location = error.get("loc", ())
        field = location[-1] if location else None
        if error.get("type") == "extra_forbidden":
            message = "An unsupported field was sent. Check that the backend is up to date."
        else:
            message = messages.get(field, "Check the administrator creation fields.")
        if message not in result:
            result.append(message)
    return " ".join(result) or "Check the administrator creation fields."


class AdminSetup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    setup_token: SecretStr = Field(min_length=20, max_length=128)
    new_password: SecretStr = Field(min_length=8, max_length=128)


async def reauthenticate_admin(session, admin, credentials):
    actor = await session.get(User, admin.id)
    token = await session.scalar(select(AdminSession).where(AdminSession.admin_id == admin.id, AdminSession.token_hash == hash_key(credentials.credentials)))
    if (not actor or actor.role != "admin" or not actor.is_active or actor.password_hash != admin.password_hash
            or not token or token.revoked_at or token.expires_at <= utcnow()):
        raise invalid_key()


@router.post("/auth/setup", dependencies=[Depends(auth_limit)])
async def complete_admin_setup(data: AdminSetup, request: Request):
    replacement = await hash_password(data.new_password.get_secret_value())
    token_hash = hash_key(data.setup_token.get_secret_value())
    async with request.app.state.sessions.begin() as session:
        await lock_quotas(session)
        now = utcnow()
        setup = await session.get(AdminSetupToken, token_hash)
        if not setup or setup.consumed_at is not None or setup.expires_at <= now:
            raise ProxyError(400, "INVALID_SETUP_TOKEN", "Setup token is invalid or expired.")
        target = await session.get(User, setup.admin_id)
        if not target or target.role != "admin" or target.is_active:
            raise ProxyError(400, "INVALID_SETUP_TOKEN", "Setup token is invalid or expired.")
        setup.consumed_at = now
        target.password_hash, target.is_active = replacement, True
        session.add(AdminAudit(admin_id=target.id, action="admin_password_setup", target_id=target.id, result="success"))
    return {"message": "Administrator password configured. Sign in."}


@router.post("/administrators", status_code=201, dependencies=[Depends(auth_limit)])
async def create_administrator(data: AdminCreate, request: Request, admin: Admin,
                               credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer)]):
    if not data.reason.strip():
        raise ProxyError(422, "INVALID_REQUEST", "A reason is required.")
    if not await verify_password(admin.password_hash, data.current_password.get_secret_value()):
        raise ProxyError(401, "INVALID_CREDENTIALS", "Invalid email or password.")
    from pydantic import ValidationError
    try:
        validated = Register(username=data.username, email=data.email, password=data.new_password if data.new_password is not None else secrets.token_urlsafe(32))
    except ValidationError as exc:
        raise ProxyError(422, "INVALID_REQUEST", admin_create_validation_message(exc.errors())) from None
    direct = data.new_password is not None
    secret = None if direct else secrets.token_urlsafe(32)
    password_hash = await hash_password(data.new_password.get_secret_value() if direct else secrets.token_urlsafe(32))
    expiry = None if direct else utcnow() + timedelta(minutes=30)
    from sqlalchemy.exc import IntegrityError
    try:
        async with request.app.state.sessions.begin() as session:
            await lock_quotas(session)
            await reauthenticate_admin(session, admin, credentials)
            target = User(username=validated.username, email=str(validated.email), password_hash=password_hash,
                          role="admin", approval_status="approved", is_active=direct)
            session.add(target)
            await session.flush()
            if not direct:
                session.add(AdminSetupToken(token_hash=hash_key(secret), admin_id=target.id, expires_at=expiry, created_by=admin.id))
            session.add(AdminAudit(admin_id=admin.id, action="admin_create", target_id=target.id, previous_state=None,
                                   updated_state="active" if direct else "inactive; setup pending", reason=data.reason.strip(), result="success"))
            target_id = target.id
    except IntegrityError:
        raise ProxyError(409, "ACCOUNT_EXISTS", "Username or email is already in use.") from None
    from fastapi.responses import JSONResponse
    result = {"id": target_id} if direct else {"id": target_id, "setup_token": secret, "expires_at": expiry.isoformat()}
    return JSONResponse(result, status_code=201, headers={"Cache-Control": "no-store"})


@router.get("/administrators")
async def administrators(request: Request, admin: Admin, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)):
    async with request.app.state.sessions() as session:
        total = await session.scalar(select(func.count()).select_from(User).where(User.role == "admin"))
        rows = (await session.scalars(select(User).where(User.role == "admin").order_by(User.id).offset((page - 1) * page_size).limit(page_size))).all()
        return {"total": total, "page": page, "page_size": page_size,
                "items": [{"id": u.id, "username": u.username, "email": u.email, "is_active": u.is_active, "created_at": u.created_at} for u in rows]}


@router.post("/administrators/{user_id}/reset", dependencies=[Depends(auth_limit)])
async def reset_administrator(user_id: int, data: AdminReset, request: Request, admin: Admin,
                              credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer)]):
    if not data.reason.strip():
        raise ProxyError(422, "INVALID_REQUEST", "A reason is required.")
    if not await verify_password(admin.password_hash, data.current_password.get_secret_value()):
        raise ProxyError(401, "INVALID_CREDENTIALS", "Current administrator password is incorrect.")
    if admin.id == user_id:
        raise ProxyError(409, "INVALID_TRANSITION", "Use your password change or trusted local recovery.")
    direct = data.new_password is not None
    replacement = await hash_password(data.new_password.get_secret_value()) if direct else None
    secret = None if direct else secrets.token_urlsafe(32)
    now, expiry = utcnow(), utcnow() + timedelta(minutes=30)
    async with request.app.state.sessions.begin() as session:
        await lock_quotas(session)
        await reauthenticate_admin(session, admin, credentials)
        target = await session.scalar(select(User).where(User.id == user_id).with_for_update())
        if not target or target.role != "admin":
            raise ProxyError(404, "NOT_FOUND", "Administrator not found.")
        if not direct and target.is_active:
            active = await session.scalar(select(func.count()).select_from(User).where(User.role == "admin", User.is_active.is_(True)))
            if active <= 1:
                raise ProxyError(409, "LAST_ADMIN", "The last active administrator cannot be disabled.")
        prior = target.is_active
        if direct:
            target.password_hash = replacement
        else:
            target.is_active = False
        await session.execute(update(AdminSession).where(AdminSession.admin_id == user_id, AdminSession.revoked_at.is_(None)).values(revoked_at=now))
        await session.execute(update(AdminSetupToken).where(AdminSetupToken.admin_id == user_id, AdminSetupToken.consumed_at.is_(None)).values(consumed_at=now))
        if not direct:
            session.add(AdminSetupToken(token_hash=hash_key(secret), admin_id=user_id, expires_at=expiry, created_by=admin.id))
        session.add(AdminAudit(admin_id=admin.id, action="admin_password_reset" if direct else "admin_reset_initiated", target_id=user_id,
                               previous_state=json.dumps({"is_active": prior}), updated_state="password reset" if direct else "inactive; reset pending", reason=data.reason.strip(), result="success"))
    from fastapi.responses import JSONResponse
    result = {"id": user_id, "message": "Administrator password reset."} if direct else {"id": user_id, "setup_token": secret, "expires_at": expiry.isoformat()}
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.post("/administrators/{user_id}/{action}", dependencies=[Depends(auth_limit)])
async def change_admin_privilege(user_id: int, action: str, data: AdminPrivilegeChange, request: Request, admin: Admin,
                                 credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer)]):
    if action not in {"grant", "revoke", "activate", "deactivate"}:
        raise ProxyError(404, "NOT_FOUND", "Action not found.")
    reason = data.reason.strip()
    if not reason:
        raise ProxyError(422, "INVALID_REQUEST", "A reason is required.")
    if not await verify_password(admin.password_hash, data.current_password.get_secret_value()):
        raise ProxyError(401, "INVALID_CREDENTIALS", "Invalid email or password.")
    if admin.id == user_id:
        raise ProxyError(409, "INVALID_TRANSITION", "Administrators cannot change their own privileges.")
    async with request.app.state.sessions.begin() as session:
        # Serialize all privilege changes across workers and revalidate the actor after locking.
        await lock_quotas(session)
        await reauthenticate_admin(session, admin, credentials)
        target = await session.scalar(select(User).where(User.id == user_id).with_for_update())
        if not target:
            raise ProxyError(404, "NOT_FOUND", "Account not found.")
        previous = {"role": target.role, "is_active": target.is_active, "approval_status": target.approval_status}
        now = utcnow()
        if action == "grant":
            if target.role != "user" or target.approval_status != "approved" or not target.is_active:
                raise ProxyError(409, "INVALID_TRANSITION", "Only an active approved user can become an administrator.")
            target.role = "admin"
            await session.execute(update(APIKey).where(APIKey.user_id == user_id, APIKey.revoked_at.is_(None)).values(revoked_at=now, active_slot=None, key_ciphertext=None))
            await session.execute(update(AdminSession).where(AdminSession.admin_id == user_id, AdminSession.revoked_at.is_(None)).values(revoked_at=now))
        else:
            if target.role != "admin":
                raise ProxyError(404, "NOT_FOUND", "Administrator not found.")
            if action in {"revoke", "deactivate"} and target.is_active:
                active = await session.scalar(select(func.count()).select_from(User).where(User.role == "admin", User.is_active.is_(True)))
                if active <= 1:
                    raise ProxyError(409, "LAST_ADMIN", "The last active administrator cannot be disabled or demoted.")
            if action == "activate":
                if target.is_active:
                    raise ProxyError(409, "INVALID_TRANSITION", "Administrator is already active.")
                target.is_active = True
            elif action == "deactivate":
                if not target.is_active:
                    raise ProxyError(409, "INVALID_TRANSITION", "Administrator is already inactive.")
                target.is_active = False
            else:
                # Demotion requires a fresh approval; previously revoked keys stay revoked.
                target.role, target.approval_status, target.is_active = "user", "pending", False
                session.add(AccountStateHistory(user_id=user_id, admin_id=admin.id, previous_status=previous["approval_status"], new_status="pending", reason=reason))
                alert = await session.scalar(select(Alert).where(Alert.dedup_key == f"pending-user:{user_id}"))
                if alert:
                    alert.status, alert.resolved_at, alert.acknowledged_at, alert.admin_id = "open", None, None, None
                    alert.message, alert.last_occurred_at = "A demoted account requires administrator approval.", now
                    alert.occurrence_count += 1
                else:
                    session.add(Alert(dedup_key=f"pending-user:{user_id}", category="pending_registration", severity="info", status="open", user_id=user_id, message="A demoted account requires administrator approval."))
            await session.execute(update(AdminSession).where(AdminSession.admin_id == user_id, AdminSession.revoked_at.is_(None)).values(revoked_at=now))
        updated = {"role": target.role, "is_active": target.is_active, "approval_status": target.approval_status}
        await session.execute(update(AdminSetupToken).where(AdminSetupToken.admin_id == user_id, AdminSetupToken.consumed_at.is_(None)).values(consumed_at=now))
        session.add(AdminAudit(admin_id=admin.id, action="admin_" + action, target_id=user_id,
                               previous_state=json.dumps(previous), updated_state=json.dumps(updated), reason=reason, result="success"))
    return {"id": user_id, **updated}


@router.get("/users/pending")
async def pending(request: Request, admin: Admin):
    async with request.app.state.sessions() as session:
        users = (await session.scalars(select(User).where(User.role == "user", User.approval_status == "pending").order_by(User.id))).all()
        return [{"id": u.id, "username": u.username, "email": u.email, "created_at": u.created_at, "approval_status": u.approval_status} for u in users]


class Transition(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


@router.post("/users/{user_id}/{action}")
async def transition(user_id: int, action: str, data: Transition, request: Request, admin: Admin):
    allowed = {"approve": ({"pending", "rejected"}, "approved"), "reject": ({"pending"}, "rejected"),
               "suspend": ({"approved"}, "suspended"), "reactivate": ({"suspended"}, "approved")}
    if action not in allowed:
        raise ProxyError(404, "NOT_FOUND", "Action not found.")
    if action in {"reject", "suspend"} and not (data.reason or "").strip():
        raise ProxyError(422, "INVALID_REQUEST", "A reason is required.")
    sources, destination = allowed[action]
    async with request.app.state.sessions.begin() as session:
        user = await session.get(User, user_id)
        if not user or user.role != "user":
            raise ProxyError(404, "NOT_FOUND", "User not found.")
        previous = user.approval_status
        if previous not in sources:
            raise ProxyError(409, "INVALID_TRANSITION", "Account state transition is not allowed.")
        now = utcnow()
        values = {"approval_status": destination, "is_active": destination == "approved"}
        if action in {"approve", "reactivate"}:
            values.update(approved_by=admin.id, approved_at=now)
        elif action == "reject":
            values.update(rejected_by=admin.id, rejected_at=now, rejection_reason=data.reason.strip())
        else:
            values.update(suspended_at=now, suspension_reason=data.reason.strip())
        result = await session.execute(update(User).where(User.id == user_id, User.role == "user", User.approval_status == previous).values(**values))
        if result.rowcount != 1:
            raise ProxyError(409, "INVALID_TRANSITION", "Account state changed concurrently.")
        session.add(AccountStateHistory(user_id=user_id, admin_id=admin.id, previous_status=previous, new_status=destination, reason=data.reason))
        session.add(AdminAudit(admin_id=admin.id, action="user_" + action, target_id=user_id, previous_state=previous, updated_state=destination, reason=data.reason, result="success"))
        if previous == "pending":
            alert = await session.scalar(select(Alert).where(Alert.dedup_key == f"pending-user:{user_id}", Alert.status != "resolved"))
            if alert:
                prior_alert = alert.status
                alert.status, alert.resolved_at, alert.admin_id = "resolved", now, admin.id
                session.add(AdminAudit(admin_id=admin.id, action="alert_resolve", target_id=alert.id, previous_state=prior_alert, updated_state="resolved", result="success"))
    return {"id": user_id, "approval_status": destination}


def public_user(user):
    return {"id": user.id, "username": user.username, "email": user.email,
            "approval_status": user.approval_status, "is_active": user.is_active,
            "created_at": user.created_at}


@router.get("/dashboard")
async def dashboard(request: Request, admin: Admin):
    async with request.app.state.sessions() as session:
        statuses = dict((await session.execute(select(User.approval_status, func.count()).where(User.role == "user").group_by(User.approval_status))).all())
        total = await session.scalar(select(func.count()).select_from(RequestLog))
        success = await session.scalar(select(func.count()).select_from(RequestLog).where(RequestLog.completion_status == "completed", RequestLog.status_code >= 200, RequestLog.status_code < 300))
        pending = await session.scalar(select(func.count()).select_from(RequestLog).where(RequestLog.completion_status == "started"))
        keys = await session.scalar(select(func.count()).select_from(APIKey).where(APIKey.active_slot == 1, APIKey.revoked_at.is_(None), APIKey.expires_at > utcnow()))
        unresolved = await session.scalar(select(func.count()).select_from(Alert).where(Alert.status != "resolved"))
        return {"users": statuses, "total_users": sum(statuses.values()), "active_keys": keys,
                "total_requests": total, "successful_requests": success, "pending_requests": pending,
                "failed_requests": total - success - pending, "unresolved_alerts": unresolved}


@router.get("/users")
async def users(request: Request, admin: Admin, search: str = "", status: str = "", page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)):
    query = select(User).where(User.role == "user")
    if search:
        escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(User.username.ilike(f"%{escaped}%", escape="\\") | User.email.ilike(f"%{escaped}%", escape="\\"))
    if status:
        query = query.where(User.approval_status == status)
    async with request.app.state.sessions() as session:
        total = await session.scalar(select(func.count()).select_from(query.subquery()))
        rows = (await session.scalars(query.order_by(User.id.desc()).offset((page - 1) * page_size).limit(page_size))).all()
        return {"items": [public_user(u) for u in rows], "total": total, "page": page, "page_size": page_size}


@router.get("/users/{user_id}")
async def user_detail(user_id: int, request: Request, admin: Admin):
    async with request.app.state.sessions() as session:
        user = await session.get(User, user_id)
        if not user or user.role != "user":
            raise ProxyError(404, "NOT_FOUND", "User not found.")
        return public_user(user)


@router.get("/users/{user_id}/approval-history")
async def approval_history(user_id: int, request: Request, admin: Admin):
    async with request.app.state.sessions() as session:
        rows = (await session.scalars(select(AccountStateHistory).where(AccountStateHistory.user_id == user_id).order_by(AccountStateHistory.id.desc()))).all()
        return [{"id": r.id, "admin_id": r.admin_id, "previous_status": r.previous_status, "new_status": r.new_status, "reason": r.reason, "created_at": r.created_at} for r in rows]


@router.get("/api-keys")
async def keys(request: Request, admin: Admin, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)):
    async with request.app.state.sessions() as session:
        total = await session.scalar(select(func.count()).select_from(APIKey))
        rows = (await session.execute(select(APIKey, User.username).join(User).order_by(APIKey.id.desc()).offset((page - 1) * page_size).limit(page_size))).all()
        return {"total": total, "items": [{"id": k.id, "user_id": k.user_id, "username": name, "key_prefix": k.key_prefix, "created_at": k.created_at, "expires_at": k.expires_at, "last_used_at": k.last_used_at, "revoked_at": k.revoked_at, "status": "revoked" if k.revoked_at or k.active_slot != 1 else "expired" if k.expires_at <= utcnow() else "active"} for k, name in rows]}


@router.post("/api-keys/{key_id}/revoke")
async def revoke_key(key_id: int, request: Request, admin: Admin):
    async with request.app.state.sessions.begin() as session:
        result = await session.execute(update(APIKey).where(APIKey.id == key_id, APIKey.active_slot == 1, APIKey.revoked_at.is_(None)).values(revoked_at=utcnow(), active_slot=None, key_ciphertext=None))
        if result.rowcount != 1:
            raise ProxyError(404, "NOT_FOUND", "Active key not found.")
        session.add(AdminAudit(admin_id=admin.id, action="key_revoke", target_id=key_id, previous_state="active", updated_state="revoked", result="success"))
    return {"message": "Key revoked"}


@router.get("/requests")
async def requests(request: Request, admin: Admin, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)):
    async with request.app.state.sessions() as session:
        total = await session.scalar(select(func.count()).select_from(RequestLog))
        rows = (await session.scalars(select(RequestLog).order_by(RequestLog.id.desc()).offset((page - 1) * page_size).limit(page_size))).all()
        return {"total": total, "items": [{"request_id": r.request_id, "user_id": r.user_id, "api_key_id": r.api_key_id, "requested_at": r.requested_at, "status_code": r.status_code, "duration_ms": r.duration_ms, "is_streaming": r.is_streaming, "completion_status": r.completion_status, "requested_model": r.requested_model, "upstream_model": r.upstream_model, "prompt_tokens": r.prompt_tokens, "completion_tokens": r.completion_tokens, "total_tokens": r.total_tokens, "cache_hit_tokens": r.cache_hit_tokens, "cache_miss_tokens": r.cache_miss_tokens, "reasoning_tokens": r.reasoning_tokens, "usage_status": r.usage_status, "estimated_cost": r.estimated_cost, "cost_currency": r.cost_currency} for r in rows]}


class PricingCreate(BaseModel):
    model: str
    effective_at: datetime
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    unit_tokens: int = Field(ge=1, le=1000000000)
    input_price: Decimal = Field(ge=0, max_digits=24, decimal_places=12)
    output_price: Decimal = Field(ge=0, max_digits=24, decimal_places=12)
    cache_hit_price: Decimal | None = Field(default=None, ge=0, max_digits=24, decimal_places=12)
    cache_miss_price: Decimal | None = Field(default=None, ge=0, max_digits=24, decimal_places=12)

    @field_validator("model")
    @classmethod
    def supported_model(cls, value):
        if value not in VERIFIED_MODELS:
            raise ValueError("Unsupported model")
        return value

    @field_validator("effective_at")
    @classmethod
    def timezone_required(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Timezone is required")
        return value.astimezone(timezone.utc)


@router.get("/pricing")
async def list_pricing(request: Request, admin: Admin, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)):
    async with request.app.state.sessions() as session:
        total = await session.scalar(select(func.count()).select_from(ModelPricing))
        rows = (await session.scalars(select(ModelPricing).order_by(ModelPricing.effective_at.desc(), ModelPricing.id.desc()).offset((page - 1) * page_size).limit(page_size))).all()
        return {"total": total, "items": [{"id": p.id, "model": p.model, "effective_at": p.effective_at, "currency": p.currency, "unit_tokens": p.unit_tokens, "input_price": p.input_price, "output_price": p.output_price, "cache_hit_price": p.cache_hit_price, "cache_miss_price": p.cache_miss_price, "created_at": p.created_at} for p in rows]}


@router.post("/pricing", status_code=201)
async def create_pricing(data: PricingCreate, request: Request, admin: Admin):
    if data.effective_at < utcnow():
        raise ProxyError(422, "INVALID_REQUEST", "Pricing effective time must not be in the past.")
    prices = {field: str(getattr(data, field)) if getattr(data, field) is not None else None for field in ("input_price", "output_price", "cache_hit_price", "cache_miss_price")}
    from sqlalchemy.exc import IntegrityError
    try:
        async with request.app.state.sessions.begin() as session:
            row = ModelPricing(model=data.model, effective_at=data.effective_at, currency=data.currency, unit_tokens=data.unit_tokens, created_by=admin.id, **prices)
            session.add(row)
            await session.flush()
            session.add(AdminAudit(admin_id=admin.id, action="pricing_create", target_id=row.id, updated_state=json.dumps({"model": data.model, "currency": data.currency, "effective_at": data.effective_at.isoformat(), "unit_tokens": data.unit_tokens, **prices}), result="success"))
            result = {"id": row.id}
    except IntegrityError:
        raise ProxyError(409, "PRICING_EXISTS", "A pricing version already exists for this model and effective time.") from None
    return result


@router.get("/analytics/tokens")
async def token_analytics(request: Request, admin: Admin):
    async with request.app.state.sessions() as session:
        total, complete, partial, unavailable, prompt, completion, tokens, cache_hit, cache_miss = (await session.execute(select(
            func.count(),
            func.count().filter(RequestLog.usage_status == "complete"),
            func.count().filter(RequestLog.usage_status == "partial"),
            func.count().filter(RequestLog.usage_status == "unavailable"),
            func.sum(RequestLog.prompt_tokens), func.sum(RequestLog.completion_tokens),
            func.sum(RequestLog.total_tokens), func.sum(RequestLog.cache_hit_tokens), func.sum(RequestLog.cache_miss_tokens),
        ))).one()
        groups = (await session.execute(select(RequestLog.upstream_model, func.count(), func.sum(RequestLog.total_tokens)).group_by(RequestLog.upstream_model))).all()
        return {"requests": total, "complete": complete, "partial": partial, "unavailable": unavailable,
                "prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": tokens,
                "cache_hit_tokens": cache_hit, "cache_miss_tokens": cache_miss,
                "by_model": [{"model": model, "requests": count, "total_tokens": value} for model, count, value in groups]}


@router.get("/analytics/overview")
async def overview_analytics(request: Request, admin: Admin, start: datetime | None = None, end: datetime | None = None,
                             page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)):
    end = end or utcnow()
    start = start or end - timedelta(days=30)
    if start.utcoffset() is None or end.utcoffset() is None or start >= end or end - start > timedelta(days=366):
        raise ProxyError(422, "INVALID_REQUEST", "Use a timezone-aware date range up to 366 days.")
    where = (RequestLog.requested_at >= start, RequestLog.requested_at < end)
    success = (RequestLog.completion_status == "completed") & (RequestLog.status_code >= 200) & (RequestLog.status_code < 300)
    async with request.app.state.sessions() as session:
        total, successful, interrupted, cancelled, pending, limited, prompt, completion, tokens, hit, miss, avg = (await session.execute(select(
            func.count(), func.count().filter(success), func.count().filter(RequestLog.completion_status == "interrupted"),
            func.count().filter(RequestLog.completion_status == "cancelled"), func.count().filter(RequestLog.completion_status == "started"),
            func.count().filter(RequestLog.status_code == 429), func.sum(RequestLog.prompt_tokens), func.sum(RequestLog.completion_tokens),
            func.sum(RequestLog.total_tokens), func.sum(RequestLog.cache_hit_tokens), func.sum(RequestLog.cache_miss_tokens),
            func.avg(RequestLog.duration_ms).filter(RequestLog.completion_status != "started"),
        ).where(*where))).one()
        finished_count = await session.scalar(select(func.count()).select_from(RequestLog).where(*where, RequestLog.completion_status != "started"))
        p95 = await session.scalar(select(RequestLog.duration_ms).where(*where, RequestLog.completion_status != "started").order_by(RequestLog.duration_ms).offset(max(0, (95 * finished_count + 99) // 100 - 1)).limit(1)) if finished_count else None
        daily = (await session.execute(select(func.date(RequestLog.requested_at), func.count(), func.sum(RequestLog.total_tokens)).where(*where).group_by(func.date(RequestLog.requested_at)).order_by(func.date(RequestLog.requested_at)))).all()
        models = (await session.execute(select(RequestLog.upstream_model, func.count(), func.sum(RequestLog.total_tokens)).where(*where).group_by(RequestLog.upstream_model))).all()
        users = (await session.execute(select(RequestLog.user_id, func.count(), func.sum(RequestLog.total_tokens)).where(*where).group_by(RequestLog.user_id).order_by(func.sum(RequestLog.total_tokens).desc().nullslast(), RequestLog.user_id).offset((page - 1) * page_size).limit(page_size))).all()
        user_count = await session.scalar(select(func.count(func.distinct(RequestLog.user_id))).where(*where))
        return {"start": start, "end": end, "requests": total, "successful": successful,
                "failed": total - successful - pending, "interrupted": interrupted, "cancelled": cancelled, "pending": pending,
                "rate_or_quota_rejected": limited, "unauthorized": None,
                "success_rate": successful / (total - pending) if total > pending else None,
                "average_latency_ms": avg, "p95_latency_ms": p95,
                "prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": tokens,
                "cache_hit_tokens": hit, "cache_miss_tokens": miss,
                "daily": [{"date": str(day), "requests": count, "total_tokens": value} for day, count, value in daily],
                "models": [{"model": model, "requests": count, "total_tokens": value} for model, count, value in models],
                "users": {"total": user_count, "page": page, "page_size": page_size,
                          "items": [{"user_id": uid, "requests": count, "total_tokens": value} for uid, count, value in users]},
                "note": "Unauthorized requests without an authenticated user are not recorded. Missing token sums remain unavailable."}


@router.get("/analytics/costs")
async def cost_analytics(request: Request, admin: Admin):
    # Costs are stored as decimal strings, avoiding SQLite floating point aggregation.
    totals = {}
    missing_pricing = 0
    incomplete = 0
    async with request.app.state.sessions() as session:
        result = await session.stream(select(RequestLog.estimated_cost, RequestLog.cost_currency, RequestLog.usage_status))
        async for cost, currency, status in result:
            if cost is not None and currency:
                with localcontext() as context:
                    context.prec = 100
                    totals[currency] = totals.get(currency, Decimal(0)) + Decimal(cost)
            elif status == "complete":
                missing_pricing += 1
            else:
                incomplete += 1
    return {"estimated_totals": {currency: str(value) for currency, value in totals.items()},
            "complete_usage_without_cost": missing_pricing, "incomplete_or_missing_usage": incomplete,
            "note": "Estimates are based on configured prices, not provider invoices."}


@router.get("/audit-logs")
async def audit_logs(request: Request, admin: Admin, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)):
    async with request.app.state.sessions() as session:
        total = await session.scalar(select(func.count()).select_from(AdminAudit))
        rows = (await session.scalars(select(AdminAudit).order_by(AdminAudit.id.desc()).offset((page - 1) * page_size).limit(page_size))).all()
        return {"total": total, "items": [{"id": r.id, "admin_id": r.admin_id, "action": r.action, "target_id": r.target_id, "previous_state": r.previous_state, "updated_state": r.updated_state, "reason": r.reason, "result": r.result, "created_at": r.created_at} for r in rows]}


@router.get("/alerts")
async def alerts(request: Request, admin: Admin, status: str = "", page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)):
    query = select(Alert)
    if status:
        if status not in {"open", "acknowledged", "resolved"}:
            raise ProxyError(422, "INVALID_REQUEST", "Invalid alert status.")
        query = query.where(Alert.status == status)
    async with request.app.state.sessions() as session:
        total = await session.scalar(select(func.count()).select_from(query.subquery()))
        unresolved = await session.scalar(select(func.count()).select_from(Alert).where(Alert.status != "resolved"))
        rows = (await session.scalars(query.order_by(Alert.id.desc()).offset((page - 1) * page_size).limit(page_size))).all()
        return {"total": total, "unresolved": unresolved, "items": [{"id": a.id, "category": a.category, "severity": a.severity, "status": a.status, "user_id": a.user_id, "message": a.message, "created_at": a.created_at, "last_occurred_at": a.last_occurred_at, "occurrence_count": a.occurrence_count, "acknowledged_at": a.acknowledged_at, "resolved_at": a.resolved_at, "admin_id": a.admin_id} for a in rows]}


@router.post("/alerts/{alert_id}/{action}")
async def alert_transition(alert_id: int, action: str, request: Request, admin: Admin):
    states = {"acknowledge": ("open", "acknowledged"), "resolve": (None, "resolved")}
    if action not in states:
        raise ProxyError(404, "NOT_FOUND", "Action not found.")
    async with request.app.state.sessions.begin() as session:
        alert = await session.get(Alert, alert_id)
        if alert is None:
            raise ProxyError(404, "NOT_FOUND", "Alert not found.")
        previous = alert.status
        expected, target = states[action]
        if previous == "resolved" or (expected and previous != expected):
            raise ProxyError(409, "INVALID_TRANSITION", "Alert state transition is not allowed.")
        now = utcnow()
        values = {"status": target, "admin_id": admin.id, "acknowledged_at" if target == "acknowledged" else "resolved_at": now}
        result = await session.execute(update(Alert).where(Alert.id == alert_id, Alert.status == previous).values(**values))
        if result.rowcount != 1:
            raise ProxyError(409, "INVALID_TRANSITION", "Alert state changed concurrently.")
        session.add(AdminAudit(admin_id=admin.id, action="alert_" + action, target_id=alert_id, previous_state=previous, updated_state=target, result="success"))
    return {"id": alert_id, "status": target}


@router.get("/system/health")
async def system_health(request: Request, admin: Admin):
    database = "unavailable"
    migration = "unknown"
    try:
        async with request.app.state.sessions() as session:
            await session.execute(text("SELECT 1"))
            database = "connected"
            try:
                migration = (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar_one_or_none() or "unknown"
            except Exception:
                migration = "unavailable"
    except Exception:
        pass
    return {"backend": "available", "database": database, "migration_version": migration,
            "deepseek_configured": bool(request.app.state.settings.deepseek_api_key.get_secret_value()),
            "upstream_availability": "unknown"}


class ModelPolicyChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    max_output_tokens: int | None = Field(None, ge=1, le=393216)


@router.get("/models")
async def list_models(request: Request, admin: Admin):
    async with request.app.state.sessions() as session:
        policies = {p.model: p for p in (await session.scalars(select(ModelPolicy))).all()}
        return [{"model": model, "enabled": policies[model].enabled if model in policies else True,
                 "max_output_tokens": policies[model].max_output_tokens if model in policies else None,
                 "is_configured_default": model == request.app.state.settings.deepseek_model} for model in VERIFIED_MODELS]


@router.patch("/models/{model}")
async def set_model(model: str, data: ModelPolicyChange, request: Request, admin: Admin):
    if model not in VERIFIED_MODELS:
        raise ProxyError(404, "NOT_FOUND", "Model not found.")
    async with request.app.state.sessions.begin() as session:
        policy = await session.get(ModelPolicy, model)
        previous = f"enabled={policy.enabled}; max_output_tokens={policy.max_output_tokens}" if policy else "default"
        if policy is None:
            policy = ModelPolicy(model=model, enabled=data.enabled, max_output_tokens=data.max_output_tokens)
            session.add(policy)
        else:
            policy.enabled = data.enabled
            policy.max_output_tokens = data.max_output_tokens
        session.add(AdminAudit(admin_id=admin.id, action="model_policy_change", previous_state=previous, updated_state=f"{model}: enabled={data.enabled}; max_output_tokens={data.max_output_tokens}", result="success"))
    return {"model": model, **data.model_dump()}


class UserModelChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allowed: bool


@router.patch("/users/{user_id}/models/{model}")
async def set_user_model(user_id: int, model: str, data: UserModelChange, request: Request, admin: Admin):
    if model not in VERIFIED_MODELS:
        raise ProxyError(404, "NOT_FOUND", "Model not found.")
    async with request.app.state.sessions.begin() as session:
        user = await session.get(User, user_id)
        if user is None or user.role != "user":
            raise ProxyError(404, "NOT_FOUND", "User not found.")
        policy = await session.get(ModelPolicy, model)
        if policy is None:
            session.add(ModelPolicy(model=model, enabled=True))
            await session.flush()
        permission = await session.get(UserModelPolicy, (user_id, model))
        previous = permission.allowed if permission else True
        if permission is None:
            session.add(UserModelPolicy(user_id=user_id, model=model, allowed=data.allowed))
        else:
            permission.allowed = data.allowed
        session.add(AdminAudit(admin_id=admin.id, action="user_model_permission", target_id=user_id, previous_state=f"{model}: {previous}", updated_state=f"{model}: {data.allowed}", result="success"))
    return {"user_id": user_id, "model": model, "allowed": data.allowed}


class RequestLimits(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requests_per_minute: int | None = Field(None, ge=1, le=1000000, strict=True)
    concurrency: int | None = Field(None, ge=1, le=1000000, strict=True)
    daily_requests: int | None = Field(None, ge=1, le=1000000000, strict=True)
    monthly_requests: int | None = Field(None, ge=1, le=1000000000, strict=True)
    daily_tokens: int | None = Field(None, ge=1, le=1000000000, strict=True)
    monthly_tokens: int | None = Field(None, ge=1, le=1000000000, strict=True)
    max_input_bytes: int | None = Field(None, ge=1, le=1000000000, strict=True)
    max_output_tokens: int | None = Field(None, ge=1, le=393216, strict=True)
    daily_spend: Decimal | None = Field(None, gt=0, max_digits=20, decimal_places=8, allow_inf_nan=False)
    monthly_spend: Decimal | None = Field(None, gt=0, max_digits=20, decimal_places=8, allow_inf_nan=False)


async def change_limits(request, admin, scope_id, data):
    async with request.app.state.sessions.begin() as session:
        await lock_quotas(session)
        if scope_id:
            user = await session.get(User, scope_id)
            if user is None or user.role != "user":
                raise ProxyError(404, "NOT_FOUND", "User not found.")
        row = await session.get(QuotaPolicy, scope_id)
        old = {name: getattr(row, name) for name in RequestLimits.model_fields} if row else None
        values = data.model_dump(mode="json")
        if row is None:
            session.add(QuotaPolicy(scope_id=scope_id, **values))
        else:
            for name, value in values.items():
                setattr(row, name, value)
        session.add(AdminAudit(admin_id=admin.id, action="request_limits_change", target_id=scope_id or None,
                               previous_state=json.dumps(old), updated_state=json.dumps(values), result="success"))
    return {"scope_id": scope_id, "overrides": values}


@router.get("/limits")
async def get_global_limits(request: Request, admin: Admin):
    async with request.app.state.sessions() as session:
        row = await session.get(QuotaPolicy, 0)
        return {"overrides": {name: getattr(row, name) if row else None for name in RequestLimits.model_fields},
                "effective": resolved_limits(request.app.state.settings, row, None)}


@router.patch("/limits")
async def patch_global_limits(data: RequestLimits, request: Request, admin: Admin):
    return await change_limits(request, admin, 0, data)


@router.get("/users/{user_id}/limits")
async def get_user_limits(user_id: int, request: Request, admin: Admin):
    async with request.app.state.sessions() as session:
        user = await session.get(User, user_id)
        if user is None or user.role != "user":
            raise ProxyError(404, "NOT_FOUND", "User not found.")
        row = await session.get(QuotaPolicy, user_id)
        overrides = {name: getattr(row, name) if row else None for name in RequestLimits.model_fields}
    return {**await limits_and_usage(request.app.state.sessions, request.app.state.settings, user_id), "overrides": overrides}


@router.patch("/users/{user_id}/limits")
async def patch_user_limits(user_id: int, data: RequestLimits, request: Request, admin: Admin):
    if user_id < 1:
        raise ProxyError(404, "NOT_FOUND", "User not found.")
    return await change_limits(request, admin, user_id, data)


def csv_cell(value):
    if value is None:
        return ""
    value = str(value)
    if value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


@router.get("/reports/{report}.csv")
async def export_report(report: str, request: Request, admin: Admin, limit: int = Query(10000, ge=1, le=50000),
                        start: datetime | None = None, end: datetime | None = None, user_id: int | None = Query(None, ge=1)):
    from fastapi.responses import StreamingResponse
    if report == "quotas":
        if (start and start.utcoffset() is None) or (end and end.utcoffset() is None) or (start and end and start >= end):
            raise ProxyError(422, "INVALID_REQUEST", "Use a valid, timezone-aware date range.")
        async with request.app.state.sessions.begin() as session:
            session.add(AdminAudit(admin_id=admin.id, action="report_export", updated_state=json.dumps({"report": report, "start": start.isoformat() if start else None, "end": end.isoformat() if end else None, "user_id": user_id, "limit": limit}), result="success"))
        names = ["user_id", "requests_per_minute", "concurrency", "daily_requests_limit", "daily_requests", "daily_requests_remaining", "monthly_requests_limit", "monthly_requests", "monthly_requests_remaining", "daily_tokens_limit", "daily_tokens_actual", "daily_tokens_reserved", "daily_tokens_unknown", "daily_tokens_remaining", "monthly_tokens_limit", "monthly_tokens_actual", "monthly_tokens_reserved", "monthly_tokens_unknown", "monthly_tokens_remaining", "daily_spend_limit", "daily_cost_actual", "daily_cost_reserved", "daily_cost_unknown", "daily_cost_remaining", "monthly_spend_limit", "monthly_cost_actual", "monthly_cost_reserved", "monthly_cost_unknown", "monthly_cost_remaining", "daily_reset_at", "monthly_reset_at", "timezone"]

        def encode(values):
            output = io.StringIO(newline="")
            csv.writer(output, lineterminator="\r\n").writerow([csv_cell(v) for v in values])
            return output.getvalue().encode("utf-8")

        async def quota_rows():
            yield encode(names)
            async with request.app.state.sessions() as session:
                query = select(User.id).where(User.role == "user")
                if start:
                    query = query.where(User.created_at >= start)
                if end:
                    query = query.where(User.created_at < end)
                if user_id is not None:
                    query = query.where(User.id == user_id)
                ids = (await session.scalars(query.order_by(User.id).limit(limit))).all()
            for uid in ids:
                snapshot = await limits_and_usage(request.app.state.sessions, request.app.state.settings, uid)
                limits, usage = snapshot["limits"], snapshot["usage"]
                values = {"user_id": uid, **usage, "daily_reset_at": snapshot["daily_reset_at"], "monthly_reset_at": snapshot["monthly_reset_at"], "timezone": snapshot["timezone"],
                          **{name + "_limit": limits[name] for name in ("daily_requests", "monthly_requests", "daily_tokens", "monthly_tokens", "daily_spend", "monthly_spend")},
                          "requests_per_minute": limits["requests_per_minute"], "concurrency": limits["concurrency"]}
                yield encode([values.get(name) for name in names])
        return StreamingResponse(quota_rows(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="quotas.csv"', "Cache-Control": "no-store"})
    reports = {
        "users": (User, ["id", "username", "email", "approval_status", "is_active", "created_at"]),
        "pending": (User, ["id", "username", "email", "approval_status", "created_at"]),
        "approvals": (AccountStateHistory, ["id", "user_id", "admin_id", "previous_status", "new_status", "reason", "created_at"]),
        "keys": (APIKey, ["id", "user_id", "key_prefix", "created_at", "expires_at", "revoked_at", "last_used_at"]),
        "requests": (RequestLog, ["request_id", "user_id", "api_key_id", "requested_at", "duration_ms", "status_code", "is_streaming", "completion_status", "requested_model", "upstream_model"]),
        "tokens": (RequestLog, ["request_id", "user_id", "requested_at", "upstream_model", "prompt_tokens", "completion_tokens", "total_tokens", "cache_hit_tokens", "cache_miss_tokens", "reasoning_tokens", "usage_status"]),
        "costs": (RequestLog, ["request_id", "user_id", "requested_at", "upstream_model", "pricing_id", "estimated_cost", "cost_currency", "usage_status"]),
        "audit": (AdminAudit, ["id", "admin_id", "action", "target_id", "previous_state", "updated_state", "reason", "result", "created_at"]),
    }
    if report not in reports:
        raise ProxyError(404, "NOT_FOUND", "Report not found.")
    if (start and start.utcoffset() is None) or (end and end.utcoffset() is None):
        raise ProxyError(422, "INVALID_REQUEST", "Report dates must include a timezone.")
    if start and end and start >= end:
        raise ProxyError(422, "INVALID_REQUEST", "The start date must precede the end date.")
    if user_id is not None and report == "audit":
        raise ProxyError(422, "INVALID_REQUEST", "User filtering is unavailable for audit reports.")
    table, fields = reports[report]
    async with request.app.state.sessions.begin() as session:
        session.add(AdminAudit(admin_id=admin.id, action="report_export", updated_state=json.dumps({"report": report, "start": start.isoformat() if start else None, "end": end.isoformat() if end else None, "user_id": user_id, "limit": limit}), result="success"))

    def encode_row(values):
        output = io.StringIO(newline="")
        csv.writer(output, lineterminator="\r\n").writerow([csv_cell(value) for value in values])
        return output.getvalue().encode("utf-8")

    async def rows():
        yield encode_row(fields)
        async with request.app.state.sessions() as session:
            query = select(*(getattr(table, field) for field in fields))
            if report == "pending":
                query = query.where(User.role == "user", User.approval_status == "pending")
            timestamp = RequestLog.requested_at if table is RequestLog else table.created_at
            if start:
                query = query.where(timestamp >= start)
            if end:
                query = query.where(timestamp < end)
            if user_id is not None:
                query = query.where((User.id if table is User else table.user_id) == user_id)
            result = await session.stream(query.order_by(table.id).limit(limit))
            async for row in result:
                yield encode_row(row)

    return StreamingResponse(rows(), media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="{report}.csv"', "Cache-Control": "no-store"})
