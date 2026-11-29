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
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                yield app, client, calls

    return factory


async def account(client, name="developer"):
    registration = await client.post(
        "/api/v1/auth/register",
        json={"username": name, "email": f"{name}@example.com", "password": PASSWORD},
    )
    assert registration.status_code == 201, registration.text
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": f"{name}@example.com", "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    return response.json()


def authorization(key):
    return {"Authorization": f"Bearer {key}"}
