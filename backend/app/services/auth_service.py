import re
import secrets
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select, update

from app.core.exceptions import ProxyError, invalid_key
from app.core.security import DUMMY_HASH, hash_key, hash_password, verify_password
from app.models import APIKey, AdminAudit, User, utcnow
from app.repositories.accounts import create_user, find_user, replace_key


@dataclass(frozen=True)
class AuthContext:
    user: User
    key: APIKey


async def authenticate(app, raw: str) -> AuthContext:
    settings = app.state.settings
    if not re.fullmatch(re.escape(settings.api_key_prefix) + r"[A-Za-z0-9_-]{43}", raw):
        raise invalid_key()
    async with app.state.sessions() as session:
        row = (
            await session.execute(
                select(APIKey, User)
                .join(User, APIKey.user_id == User.id)
                .where(APIKey.key_hash == hash_key(raw))
            )
        ).first()
        if row is None:
            raise invalid_key()
        key, user = row
        if key.revoked_at or key.active_slot != 1 or key.expires_at <= utcnow():
            raise invalid_key()
        if user.approval_status == "approved" and not user.is_active:
            raise invalid_key()
        if user.role != "user" or user.approval_status != "approved" or not user.is_active:
            raise ProxyError(403, "ACCOUNT_NOT_APPROVED", "Account is not approved or is inactive.")
        await session.execute(update(APIKey).where(APIKey.id == key.id).values(last_used_at=utcnow()))
        if key.key_ciphertext is None:
            # Preserve an existing hash-only key when its owner next presents it.
            await session.execute(
                update(APIKey)
                .where(
                    APIKey.id == key.id,
                    APIKey.active_slot == 1,
                    APIKey.revoked_at.is_(None),
                    APIKey.key_ciphertext.is_(None),
                )
                .values(key_ciphertext=app.state.proxy_keys.encrypt(raw, key.user_id))
            )
        await session.commit()
        return AuthContext(user, key)


async def renewal_candidate(app, raw: str):
    settings = app.state.settings
    if not re.fullmatch(re.escape(settings.api_key_prefix) + r"[A-Za-z0-9_-]{43}", raw):
        raise invalid_key()
    async with app.state.sessions() as session:
        row = (await session.execute(select(APIKey, User).join(User, APIKey.user_id == User.id)
            .where(APIKey.key_hash == hash_key(raw)))).first()
        if not row:
            raise invalid_key()
        key, user = row
        if (key.revoked_at or key.active_slot != 1 or key.expires_at > utcnow()
                or user.role != "user" or user.approval_status != "approved" or not user.is_active):
            raise invalid_key()
        return key, user


async def renew_key(app, raw: str, password: str):
    key, user = await renewal_candidate(app, raw)
    if not await verify_password(user.password_hash, password):
        raise ProxyError(401, "INVALID_CREDENTIALS", "Invalid credentials.")
    async with app.state.sessions.begin() as session:
        # The user row serializes this operation with key replacement and account changes.
        locked = await session.execute(update(User).where(
            User.id == user.id, User.role == "user", User.approval_status == "approved",
            User.is_active.is_(True), User.password_hash == user.password_hash,
        ).values(updated_at=User.updated_at))
        if locked.rowcount != 1:
            raise invalid_key()
        now = utcnow()
        expires_at = now + timedelta(days=app.state.settings.api_key_expiry_days)
        changed = await session.execute(update(APIKey).where(
            APIKey.id == key.id, APIKey.user_id == user.id, APIKey.key_hash == hash_key(raw),
            APIKey.active_slot == 1, APIKey.revoked_at.is_(None), APIKey.expires_at <= now,
        ).values(expires_at=expires_at))
        if changed.rowcount != 1:
            raise invalid_key()
        session.add(AdminAudit(admin_id=None, action="user_api_key_renewed", target_id=key.id,
            previous_state=key.expires_at.isoformat(), updated_state=expires_at.isoformat(),
            reason=f"User {user.id} renewed their expired API key", result="success"))
    return {"message": "API key renewed successfully", "expires_at": expires_at}


async def register(app, data):
    return await create_user(
        app.state.sessions,
        username=data.username,
        email=str(data.email),
        role="user",
        approval_status="pending",
        is_active=False,
        password_hash=await hash_password(data.password.get_secret_value()),
    )


async def issue_key(app, user_id: int, current_key_id: int | None = None, *, reuse_existing: bool = False):
    settings = app.state.settings
    def new_key():
        raw = settings.api_key_prefix + secrets.token_urlsafe(32)
        return APIKey(
            user_id=user_id,
            key_hash=hash_key(raw),
            key_ciphertext=app.state.proxy_keys.encrypt(raw, user_id),
            key_prefix=raw[: len(settings.api_key_prefix) + 4],
            active_slot=1,
            expires_at=utcnow() + timedelta(days=settings.api_key_expiry_days),
        )
    user, key = await replace_key(
        app.state.sessions, user_id, new_key, current_key_id, reuse_existing=reuse_existing
    )
    raw = app.state.proxy_keys.decrypt(key.key_ciphertext, user_id, key.key_hash)
    return {"auth_key": raw, "expires_at": key.expires_at, "user": user}


async def login(app, data):
    user = await find_user(app.state.sessions, str(data.email))
    valid = await verify_password(
        user.password_hash if user else DUMMY_HASH, data.password.get_secret_value()
    )
    if not user or not valid or user.role != "user" or (user.approval_status == "approved" and not user.is_active):
        raise ProxyError(
            401,
            "INVALID_CREDENTIALS",
            "Invalid email or password.",
            {"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active or user.approval_status != "approved":
        messages = {
            "pending": "Your registration is successful. Please wait for administrator approval.",
            "rejected": "Your account application has been rejected. Please contact the administrator.",
            "suspended": "Your account has been suspended. API access is currently disabled.",
        }
        raise ProxyError(403, "ACCOUNT_NOT_APPROVED", messages.get(user.approval_status, "Account is inactive."))
    return await issue_key(app, user.id, reuse_existing=True)
