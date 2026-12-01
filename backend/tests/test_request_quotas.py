import asyncio
import csv
import io

import httpx
from pydantic import SecretStr
from sqlalchemy import select

from app.models import QuotaReservation
from tests.conftest import PASSWORD, account, authorization


async def test_concurrent_request_quota_across_workers_and_restart(app_factory, tmp_path):
    entered, release = asyncio.Event(), asyncio.Event()

    async def upstream(request):
        entered.set()
        await release.wait()
        return httpx.Response(200, json={"choices": []})

    db = SecretStr(f"sqlite+aiosqlite:///{tmp_path / 'shared.db'}")
    async with app_factory(upstream, database_url=db, rate_limit_per_minute=1000) as (app, client, calls):
        key = (await account(client))["auth_key"]
        user = (await client.get("/api/v1/users/me", headers=authorization(key))).json()
        login = await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})
        admin_headers = authorization(login.json()["access_token"])
        limits = {"requests_per_minute": None, "concurrency": None, "daily_requests": 1, "monthly_requests": None}
        assert (await client.patch(f"/api/v1/admin/users/{user['id']}/limits", headers=admin_headers, json=limits)).status_code == 200
        async with app_factory(upstream, database_url=db, rate_limit_per_minute=1000) as (_, second, other_calls):
            first = asyncio.create_task(client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello"}))
            await asyncio.wait_for(entered.wait(), timeout=5)
            rejected = await second.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello"})
            assert rejected.status_code == 429 and rejected.json()["error"]["code"] == "QUOTA_EXCEEDED"
            assert not other_calls
            release.set()
            assert (await first).status_code == 200
        assert len(calls) == 1
        async with app.state.sessions() as session:
            reservations = (await session.scalars(select(QuotaReservation))).all()
            assert len(reservations) == 1 and reservations[0].finished_at is not None
    async with app_factory(upstream, database_url=db, rate_limit_per_minute=1000) as (_, client, _):
        assert (await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello"})).status_code == 429


async def test_override_removal_and_user_isolation(app_factory):
    async with app_factory() as (_, client, _):
        one = (await account(client, "firstuser"))["auth_key"]
        two = (await account(client, "seconduser"))["auth_key"]
        admin = (await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})).json()["access_token"]
        headers = authorization(admin)
        user_id = (await client.get("/api/v1/users/me", headers=authorization(one))).json()["id"]
        assert (await client.patch(f"/api/v1/admin/users/{user_id}/limits", headers=headers, json={"daily_requests": 1})).status_code == 200
        assert (await client.post("/api/v1/chat/completions", headers=authorization(one), json={"prompt": "one"})).status_code == 200
        usage = (await client.get("/api/v1/users/me/limits", headers=authorization(one))).json()["usage"]
        assert usage["daily_requests"] == 1 and usage["daily_requests_remaining"] == 0
        assert (await client.post("/api/v1/chat/completions", headers=authorization(one), json={"prompt": "two"})).status_code == 429
        assert (await client.post("/api/v1/chat/completions", headers=authorization(two), json={"prompt": "other"})).status_code == 200
        assert (await client.patch(f"/api/v1/admin/users/{user_id}/limits", headers=headers, json={})).status_code == 200
        assert (await client.post("/api/v1/chat/completions", headers=authorization(one), json={"prompt": "three"})).status_code == 200
        stats = (await client.get("/api/v1/users/me/limits", headers=authorization(one))).json()
        assert stats["usage"]["daily_requests"] == 2 and stats["limits"]["daily_requests"] is None
        assert (await client.get(f"/api/v1/admin/users/{user_id}/limits", headers=authorization(two))).status_code == 401
        alerts = (await client.get("/api/v1/admin/alerts?status=open", headers=headers)).json()["items"]
        assert any(alert["category"] == "request_rate_or_quota_rejected" for alert in alerts)


async def test_failed_upstream_releases_slot_but_consumes_daily_request(app_factory):
    async def upstream(request):
        return httpx.Response(503, json={"error": "unavailable"})

    async with app_factory(upstream) as (app, client, _):
        key = (await account(client))["auth_key"]
        user_id = (await client.get("/api/v1/users/me", headers=authorization(key))).json()["id"]
        admin = (await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})).json()["access_token"]
        assert (await client.patch(f"/api/v1/admin/users/{user_id}/limits", headers=authorization(admin), json={"daily_requests": 2, "concurrency": 1})).status_code == 200
        for _ in range(2):
            assert (await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello"})).status_code == 503
        assert (await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello"})).status_code == 429
        async with app.state.sessions() as session:
            rows = (await session.scalars(select(QuotaReservation))).all()
            assert len(rows) == 2 and all(row.finished_at is not None for row in rows)


async def test_quota_csv_exports_actual_filtered_user_snapshot(app_factory):
    async with app_factory() as (_, client, _):
        first = (await account(client, "firstuser"))["auth_key"]
        second = (await account(client, "seconduser"))["auth_key"]
        user_id = (await client.get("/api/v1/users/me", headers=authorization(first))).json()["id"]
        admin = (await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})).json()["access_token"]
        headers = authorization(admin)
        assert (await client.patch(f"/api/v1/admin/users/{user_id}/limits", headers=headers, json={"daily_requests": 2})).status_code == 200
        assert (await client.post("/api/v1/chat/completions", headers=authorization(first), json={"prompt": "hello"})).status_code == 200
        result = await client.get("/api/v1/admin/reports/quotas.csv", headers=headers, params={"user_id": user_id})
        assert result.status_code == 200
        rows = list(csv.DictReader(io.StringIO(result.text)))
        assert len(rows) == 1 and rows[0]["user_id"] == str(user_id)
        assert rows[0]["daily_requests"] == "1" and rows[0]["daily_requests_remaining"] == "1"
        assert rows[0]["timezone"] == "UTC" and "daily_cost_unknown" in rows[0]
        assert (await client.get("/api/v1/admin/reports/quotas.csv", headers=authorization(second))).status_code == 401
