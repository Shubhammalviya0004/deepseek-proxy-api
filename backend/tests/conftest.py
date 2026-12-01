from contextlib import asynccontextmanager

import httpx
import pytest
from asgi_lifespan import LifespanManager
from pydantic import SecretStr

from app.core.config import Settings
from app.main import create_app
from app.models import Base

PASSWORD = "CorrectHorse42!"
COMPANY_KEY = "test-company-credential-not-real-7f21"


@pytest.fixture
def app_factory(tmp_path):
    counter = 0

    @asynccontextmanager
    async def factory(handler=None, **overrides):
        nonlocal counter
        counter += 1
        calls = []

        async def upstream(request):
            calls.append(request)
            if handler:
                return await handler(request)
            return httpx.Response(
                200,
                content=b'{"choices":[{"message":{"content":"Hello"}}]}',
                headers={"content-type": "application/json"},
            )

        settings = Settings(
            _env_file=None,
            **{
                "database_url": SecretStr(
                    f"sqlite+aiosqlite:///{tmp_path / f'test{counter}.db'}"
                ),
                "deepseek_api_key": SecretStr(COMPANY_KEY),
                "app_env": "test",
                "api_key_encryption_key_file": tmp_path / "proxy-key-encryption.key",
                "auth_rate_limit_per_minute": 1000,
                **overrides,
            },
        )
        app = create_app(settings, httpx.MockTransport(upstream))
        async with LifespanManager(app):
            async with app.state.engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
                from sqlalchemy import text
                await connection.execute(text("INSERT INTO quota_lock (id, revision) SELECT 1, 0 WHERE NOT EXISTS (SELECT 1 FROM quota_lock WHERE id = 1)"))
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                yield app, client, calls

    return factory


async def approve_registered(client, user_id):
    # Exercise the real approval workflow before using a newly registered account.
    from sqlalchemy import select
    from app.core.security import hash_password
    from app.models import User

    sessions = client._transport.app.state.sessions
    async with sessions.begin() as session:
        admin = await session.scalar(select(User).where(User.email == "fixture-admin@example.com"))
        if admin is None:
            session.add(User(username="fixture_admin", email="fixture-admin@example.com",
                             password_hash=await hash_password(PASSWORD), role="admin",
                             approval_status="approved", is_active=True))
    admin_login = await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})
    assert admin_login.status_code == 200, admin_login.text
    approved = await client.post(
        f"/api/v1/admin/users/{user_id}/approve",
        json={}, headers=authorization(admin_login.json()["access_token"]),
    )
    assert approved.status_code == 200, approved.text


async def account(client, name="developer"):
    registration = await client.post(
        "/api/v1/auth/register",
        json={"username": name, "email": f"{name}@example.com", "password": PASSWORD},
    )
    assert registration.status_code == 201, registration.text
    await approve_registered(client, registration.json()["user"]["id"])
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": f"{name}@example.com", "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    return response.json()


def authorization(key):
    return {"Authorization": f"Bearer {key}"}
