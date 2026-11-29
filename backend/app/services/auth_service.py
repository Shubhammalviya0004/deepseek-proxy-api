import re
import secrets
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select, update

from app.core.exceptions import ProxyError, invalid_key
from app.core.security import DUMMY_HASH, hash_key, hash_password, verify_password
from app.models import APIKey, User, utcnow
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
        if key.revoked_at or key.active_slot != 1 or key.expires_at <= utcnow() or not user.is_active:
            raise invalid_key()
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


async def register(app, data):
    return await create_user(
        app.state.sessions,
        username=data.username,
        email=str(data.email),
        password_hash=await hash_password(data.password.get_secret_value()),
    )


async def issue_key(app, user_id: int, current_key_id: int | None = None, *, reuse_existing: bool = False):
    settings = app.state.settings
    raw = settings.api_key_prefix + secrets.token_urlsafe(32)
    key = APIKey(
        user_id=user_id,
        key_hash=hash_key(raw),
        key_ciphertext=app.state.proxy_keys.encrypt(raw, user_id),
        key_prefix=raw[: len(settings.api_key_prefix) + 4],
        active_slot=1,
        expires_at=utcnow() + timedelta(days=settings.api_key_expiry_days),
    )
    user, key = await replace_key(
        app.state.sessions, user_id, key, current_key_id, reuse_existing=reuse_existing
    )
    raw = app.state.proxy_keys.decrypt(key.key_ciphertext, user_id, key.key_hash)
    return {"auth_key": raw, "expires_at": key.expires_at, "user": user}


async def login(app, data):
    user = await find_user(app.state.sessions, str(data.email))
    valid = await verify_password(
        user.password_hash if user else DUMMY_HASH, data.password.get_secret_value()
    )
    if not user or not valid or not user.is_active:
        raise ProxyError(
            401,
            "INVALID_CREDENTIALS",
            "Invalid email or password.",
            {"WWW-Authenticate": "Bearer"},
        )
    return await issue_key(app, user.id, reuse_existing=True)
