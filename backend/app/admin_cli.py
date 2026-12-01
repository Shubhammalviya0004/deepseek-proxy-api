"""Trusted local administrator bootstrap; passwords are read from the terminal."""
import argparse
import asyncio
import getpass

from sqlalchemy import select, update

from app.core.config import Settings
from app.core.security import hash_password
from app.database.connection import create_database
from app.models import AdminAudit, AdminBootstrap, AdminSession, AdminSetupToken, User, utcnow
from sqlalchemy.exc import IntegrityError
from app.schemas import Register
from app.services.quota_service import lock_quotas


async def create_admin():
    username = input("Admin username: ")
    email = input("Admin email: ")
    password = getpass.getpass("Admin password: ")
    if password != getpass.getpass("Confirm password: "):
        raise ValueError("Passwords do not match.")
    data = Register(username=username, email=email, password=password)
    engine, sessions = create_database(Settings())
    try:
        async with sessions.begin() as session:
            if await session.scalar(select(User.id).where(User.role == "admin").limit(1)):
                raise ValueError("An administrator already exists.")
            session.add(AdminBootstrap(id=1))
            await session.flush()
            session.add(User(username=data.username, email=str(data.email),
                             password_hash=await hash_password(password), role="admin",
                             approval_status="approved", is_active=True))
        print("Administrator created.")
    except IntegrityError:
        raise ValueError("Administrator bootstrap already completed, or account details are in use.") from None
    finally:
        await engine.dispose()


async def reset_password():
    email = input("Admin email: ").strip().lower()
    password = getpass.getpass("New password: ")
    if password != getpass.getpass("Confirm password: "):
        raise ValueError("Passwords do not match.")
    if not 8 <= len(password) <= 128:
        raise ValueError("Password must contain 8–128 characters.")
    replacement = await hash_password(password)
    engine, sessions = create_database(Settings())
    try:
        async with sessions.begin() as session:
            await lock_quotas(session)
            admin = await session.scalar(select(User).where(User.email == email, User.role == "admin"))
            if not admin:
                raise ValueError("Administrator not found.")
            admin.password_hash = replacement
            await session.execute(update(AdminSession).where(AdminSession.admin_id == admin.id, AdminSession.revoked_at.is_(None)).values(revoked_at=utcnow()))
            await session.execute(update(AdminSetupToken).where(AdminSetupToken.admin_id == admin.id, AdminSetupToken.consumed_at.is_(None)).values(consumed_at=utcnow()))
            session.add(AdminAudit(admin_id=admin.id, action="admin_password_recovery", result="success"))
        print("Password reset; existing administrator sessions were revoked.")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Trusted local administrator account maintenance")
    parser.add_argument("action", choices=("create", "reset-password"), nargs="?", default="create")
    args = parser.parse_args()
    asyncio.run(create_admin() if args.action == "create" else reset_password())
