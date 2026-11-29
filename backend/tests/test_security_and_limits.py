import asyncio

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import Settings
from app.core.rate_limiter import RateLimiter
from app.models import RequestLog
from tests.conftest import COMPANY_KEY, account, authorization


async def test_rate_limiting_concurrent_rotation_and_isolation(app_factory):
    async with app_factory(rate_limit_per_minute=2) as (_, client, calls):
        a = await account(client)
        b = await account(client, "second")

        async def chat(key):
            return await client.post(
                "/api/v1/chat/completions",
                headers=authorization(key),
                json={"prompt": "Hello"},
            )

        responses = await asyncio.gather(*[chat(a["auth_key"]) for _ in range(4)])
        assert sorted(r.status_code for r in responses) == [200, 200, 429, 429]
        assert all(
            int(r.headers["retry-after"]) > 0 for r in responses if r.status_code == 429
        )
        new = await client.post(
            "/api/v1/auth/regenerate-key", headers=authorization(a["auth_key"])
        )
        assert (await chat(new.json()["auth_key"])).status_code == 429
        assert (await chat(b["auth_key"])).status_code == 200
        assert len(calls) == 3
        profile = (
            await client.get(
                "/api/v1/users/me", headers=authorization(new.json()["auth_key"])
            )
        ).json()
        assert (
            profile["total_requests"],
            profile["successful_requests"],
            profile["failed_requests"],
        ) == (5, 2, 3)


async def test_concurrent_generation_limit_and_release(app_factory):
    entered, release = asyncio.Event(), asyncio.Event()

    async def upstream(request):
        entered.set()
        await release.wait()
        return httpx.Response(200, json={"choices": []})

    async with app_factory(upstream, max_concurrent_requests_per_user=1) as (
        app,
        client,
        calls,
    ):
        headers = authorization((await account(client))["auth_key"])
        first = asyncio.create_task(
            client.post(
                "/api/v1/chat/completions", headers=headers, json={"prompt": "Hello"}
            )
        )
        await asyncio.wait_for(entered.wait(), 2)
        second = await client.post(
            "/api/v1/chat/completions", headers=headers, json={"prompt": "Hello"}
        )
        assert second.status_code == 429
        release.set()
        assert (await first).status_code == 200
        assert not app.state.limiter.active and len(calls) == 1


async def test_auth_abuse_protection(app_factory):
    async with app_factory(auth_rate_limit_per_minute=1) as (_, client, _):
        data = {"email": "unknown@example.com", "password": "WrongPassword"}
        assert (await client.post("/api/v1/auth/login", json=data)).status_code == 401
        response = await client.post("/api/v1/auth/login", json=data)
        assert response.status_code == 429 and "retry-after" in response.headers


async def test_invalid_chat_cannot_bypass_user_rate_limit(app_factory):
    async with app_factory(rate_limit_per_minute=1) as (_, client, calls):
        headers = authorization((await account(client))["auth_key"])
        first = await client.post(
            "/api/v1/chat/completions", headers=headers, content=b"{invalid"
        )
        second = await client.post(
            "/api/v1/chat/completions", headers=headers, content=b"{invalid"
        )
        assert first.status_code == 422
        assert second.status_code == 429
        assert not calls


async def test_rate_limiter_capacity_does_not_evict_live_windows():
    limiter = RateLimiter(capacity=1)
    await limiter.check("a", 1)
    from app.core.exceptions import ProxyError

    with pytest.raises(ProxyError):
        await limiter.check("b", 1)
    with pytest.raises(ProxyError):
        await limiter.check("a", 1)


@pytest.mark.parametrize("secret_kind", ["company", "user"])
async def test_upstream_credential_leaks_blocked(app_factory, secret_kind):
    raw = ""

    async def upstream(request):
        return httpx.Response(
            200, content=(COMPANY_KEY if secret_kind == "company" else raw).encode()
        )

    async with app_factory(upstream) as (_, client, _):
        raw = (await account(client))["auth_key"]
        response = await client.post(
            "/api/v1/chat/completions",
            headers=authorization(raw),
            json={"prompt": "Hello"},
        )
        assert response.status_code == 502
        assert raw not in response.text and COMPANY_KEY not in response.text


async def test_no_prompt_or_credentials_in_logs_or_usage(app_factory, capfd):
    async with app_factory() as (app, client, _):
        raw = (await account(client))["auth_key"]
        prompt = "PRIVATE_PROMPT_UNIQUE_7812"
        await client.post(
            "/api/v1/chat/completions",
            headers=authorization(raw),
            json={"prompt": prompt},
        )
        async with app.state.sessions() as session:
            record = await session.scalar(select(RequestLog))
            values = str(record.__dict__)
        captured = capfd.readouterr()
        combined = captured.out + captured.err + values
        for sensitive in (prompt, raw, COMPANY_KEY, "CorrectHorse42!"):
            assert sensitive not in combined
        assert "chat_request_finished" in captured.err


async def test_body_size_cors_and_validation_sanitization(app_factory):
    async with app_factory(max_request_body_bytes=256) as (app, client, calls):
        raw = (await account(client))["auth_key"]
        headers = authorization(raw)
        response = await client.post(
            "/api/v1/chat/completions", headers=headers, json={"prompt": "x" * 300}
        )
        assert response.status_code == 413 and not calls

        async def chunks():
            yield b'{"prompt":"'
            yield b"x" * 300
            yield b'"}'

        assert (
            await client.post(
                "/api/v1/chat/completions", headers=headers, content=chunks()
            )
        ).status_code == 413
        for origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
            allowed = await client.options(
                "/api/v1/auth/register",
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Content-Type",
                },
            )
            assert allowed.status_code == 200
            assert allowed.headers["access-control-allow-origin"] == origin
        denied = await client.options(
            "/api/v1/users/me",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert "access-control-allow-origin" not in denied.headers
        invalid = await client.post(
            "/api/v1/chat/completions",
            headers=headers,
            content=b'{broken "PRIVATE_DATA"',
        )
        assert invalid.status_code == 422 and "PRIVATE_DATA" not in invalid.text


def test_secret_safe_configuration_and_upstream_restriction():
    settings = Settings(_env_file=None, deepseek_api_key=COMPANY_KEY)
    assert COMPANY_KEY not in repr(settings)
    for override in (
        {"deepseek_base_url": "https://evil.example"},
        {"frontend_origins": ["*"]},
    ):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, **override)


async def test_health_and_openapi(app_factory, monkeypatch):
    async with app_factory() as (app, client, calls):
        response = await client.get("/health")
        assert response.json() == {"status": "healthy", "database": "connected"}
        assert not calls and COMPANY_KEY not in response.text
        schema = (await client.get("/openapi.json")).json()
        assert "HTTPBearer" in schema["components"]["securitySchemes"]
        assert (
            "text/event-stream"
            in schema["paths"]["/api/v1/chat/completions"]["post"]["responses"]["200"][
                "content"
            ]
        )
        assert (await client.get("/docs")).status_code == 200
        assert (await client.get("/redoc")).status_code == 200

        def unavailable():
            raise RuntimeError("sensitive DB URL")

        monkeypatch.setattr(app.state, "sessions", unavailable)
        response = await client.get("/health")
        assert response.status_code == 503
        assert "sensitive" not in response.text
