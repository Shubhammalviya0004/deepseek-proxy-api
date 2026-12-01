from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import ProxyError, invalid_key
from app.models import APIKey, Alert, User, utcnow


async def create_user(sessions, **fields) -> User:
    async with sessions() as session:
        user = User(**fields)
        session.add(user)
        try:
            await session.flush()
            session.add(Alert(dedup_key=f"pending-user:{user.id}", category="pending_registration", severity="info", status="open", user_id=user.id, message="A user is awaiting approval."))
            await session.commit()
        except IntegrityError:
            await session.rollback()
            raise ProxyError(409, "ACCOUNT_EXISTS", "The username or email is already registered.") from None
        return user


async def find_user(sessions, email: str) -> User | None:
    async with sessions() as session:
        return await session.scalar(select(User).where(User.email == email))


async def replace_key(
    sessions,
    user_id: int,
    new_key_factory,
    current_key_id: int | None = None,
    *,
    reuse_existing: bool = False,
) -> tuple[User, APIKey]:
    async with sessions.begin() as session:
        # Acquire a database writer/row lock BEFORE reading the current key. Works across workers.
        result = await session.execute(
            update(User).where(User.id == user_id, User.is_active.is_(True), User.role == "user", User.approval_status == "approved").values(updated_at=utcnow())
        )
        if result.rowcount != 1:
            raise invalid_key()
        user = await session.get(User, user_id)
        if reuse_existing:
            current = await session.scalar(
                select(APIKey).where(APIKey.user_id == user_id, APIKey.active_slot == 1).with_for_update()
            )
            if current and not current.revoked_at:
                if current.key_ciphertext is None:
                    raise ProxyError(409, "KEY_MATERIAL_UNAVAILABLE", "The current API key cannot be retrieved. Contact an administrator.")
                return user, current
            if await session.scalar(select(APIKey.id).where(APIKey.user_id == user_id).limit(1)) is not None:
                raise ProxyError(403, "KEY_REVOKED", "Your API key is revoked. Contact an administrator.")
        if current_key_id is not None:
            current = await session.get(APIKey, current_key_id, with_for_update=True)
            if (
                not current
                or current.user_id != user_id
                or current.revoked_at
                or current.expires_at <= utcnow()
                or current.active_slot != 1
            ):
                raise invalid_key()
        await session.execute(
            update(APIKey)
            .where(APIKey.user_id == user_id, APIKey.active_slot == 1)
            .values(revoked_at=utcnow(), active_slot=None, key_ciphertext=None)
        )
        new_key = new_key_factory()
        session.add(new_key)
        await session.flush()  # Any failure rolls back the revocation too.
        return user, new_key
