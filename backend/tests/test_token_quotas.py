import asyncio

import httpx
from pydantic import SecretStr
from sqlalchemy import select

from app.models import LegacyQuotaUsage, ModelPricing, QuotaReservation, RequestLog, User, utcnow
from app.repositories.usage import finish_request
from tests.conftest import PASSWORD, account, authorization


async def setup_user(client, limits):
    key = (await account(client))["auth_key"]
    user_id = (await client.get("/api/v1/users/me", headers=authorization(key))).json()["id"]
    admin = (await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})).json()["access_token"]
    response = await client.patch(f"/api/v1/admin/users/{user_id}/limits", headers=authorization(admin), json=limits)
    assert response.status_code == 200, response.text
    return key


async def test_token_reservations_serialized_across_instances_and_reconciled(app_factory, tmp_path):
    entered, release = asyncio.Event(), asyncio.Event()

    async def upstream(request):
        entered.set()
        await release.wait()
        return httpx.Response(200, json={"model": "deepseek-flash", "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}, "choices": []})

    db = SecretStr(f"sqlite+aiosqlite:///{tmp_path / 'tokens.db'}")
    async with app_factory(upstream, database_url=db, rate_limit_per_minute=1000) as (app, client, calls):
        key = await setup_user(client, {"daily_tokens": 3000, "monthly_tokens": 3000, "max_output_tokens": 100})
        async with app_factory(upstream, database_url=db, rate_limit_per_minute=1000) as (_, other, other_calls):
            first = asyncio.create_task(client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello"}))
            await asyncio.wait_for(entered.wait(), 5)
            denied = await other.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello"})
            assert denied.status_code == 429
            assert not other_calls
            during = (await client.get("/api/v1/users/me/limits", headers=authorization(key))).json()["usage"]
            assert during["daily_tokens_reserved"] > 0 and during["daily_tokens_actual"] == 0
            release.set()
            assert (await first).status_code == 200
        usage = (await client.get("/api/v1/users/me/limits", headers=authorization(key))).json()["usage"]
        assert usage["daily_tokens_actual"] == 8 and usage["daily_tokens_reserved"] == 0
        assert usage["daily_tokens_remaining"] == 2992
        async with app.state.sessions() as session:
            reservations = (await session.scalars(select(QuotaReservation))).all()
            assert len(reservations) == 1 and reservations[0].consumed_tokens == 8
            request_id = reservations[0].request_id
        await finish_request(app.state.sessions, request_id, completion_status="completed", usage_status="complete", total_tokens=900)
        async with app.state.sessions() as session:
            assert (await session.get(QuotaReservation, request_id)).consumed_tokens == 8
        assert len(calls) == 1


async def test_unavailable_usage_retains_reservation_and_caps_are_enforced(app_factory):
    async with app_factory() as (_, client, calls):
        key = await setup_user(client, {"daily_tokens": 3000, "max_input_bytes": 1000, "max_output_tokens": 100})
        assert (await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello", "max_tokens": 101})).status_code == 429
        assert not calls
        assert (await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello"})).status_code == 200
        admin = (await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})).json()["access_token"]
        alerts = (await client.get("/api/v1/admin/alerts", headers=authorization(admin))).json()["items"]
        assert any(a["category"] == "usage_reconciliation_required" for a in alerts)
        usage = (await client.get("/api/v1/users/me/limits", headers=authorization(key))).json()["usage"]
        assert usage["daily_tokens_actual"] == 0 and usage["daily_tokens_reserved"] > 0
        assert (await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello"})).status_code == 429
        assert len(calls) == 1


async def test_spending_requires_pricing_and_reserves_atomically(app_factory, tmp_path):
    entered, release = asyncio.Event(), asyncio.Event()

    async def upstream(request):
        entered.set()
        await release.wait()
        return httpx.Response(200, json={"model": "deepseek-flash", "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}, "choices": []})

    db = SecretStr(f"sqlite+aiosqlite:///{tmp_path / 'spending.db'}")
    async with app_factory(upstream, database_url=db, rate_limit_per_minute=1000) as (app, client, calls):
        key = await setup_user(client, {"daily_spend": "0.003", "monthly_spend": "0.003", "max_output_tokens": 100})
        denied = await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello", "model": "deepseek-flash"})
        assert denied.status_code == 503 and denied.json()["error"]["code"] == "PRICING_UNAVAILABLE"
        assert not calls
        async with app.state.sessions.begin() as session:
            admin = await session.scalar(select(User).where(User.role == "admin"))
            session.add(ModelPricing(model="deepseek-flash", effective_at=utcnow(), currency="USD", unit_tokens=1000000,
                                     input_price="1", output_price="1", cache_hit_price="1", cache_miss_price="1", created_by=admin.id))
        async with app_factory(upstream, database_url=db, rate_limit_per_minute=1000) as (_, other, other_calls):
            first = asyncio.create_task(client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello", "model": "deepseek-flash"}))
            await asyncio.wait_for(entered.wait(), 5)
            denied = await other.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello", "model": "deepseek-flash"})
            assert denied.status_code == 429 and not other_calls
            release.set()
            assert (await first).status_code == 200
        usage = (await client.get("/api/v1/users/me/limits", headers=authorization(key))).json()["usage"]
        assert usage["daily_cost_actual"] == "0.000008" and float(usage["daily_cost_reserved"]) == 0


async def test_unknown_legacy_log_fails_closed(app_factory):
    async with app_factory() as (app, client, calls):
        key = await setup_user(client, {"daily_tokens": 100000, "max_output_tokens": 100})
        user_id = (await client.get("/api/v1/users/me", headers=authorization(key))).json()["id"]
        async with app.state.sessions.begin() as session:
            session.add(RequestLog(request_id="legacy-request", user_id=user_id, endpoint="/api/v1/chat/completions", usage_status="unavailable"))
            await session.flush()
            session.add(LegacyQuotaUsage(request_id="legacy-request"))
        response = await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello"})
        assert response.status_code == 503 and response.json()["error"]["code"] == "QUOTA_UNAVAILABLE"
        assert not calls
