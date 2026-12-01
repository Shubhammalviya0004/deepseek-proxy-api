import json
from datetime import timedelta

import httpx
from sqlalchemy import select

from app.models import ModelPricing, RequestLog, User, utcnow
from app.services.pricing import estimated_cost
from app.services.usage_observer import SSEUsageObserver, usage_status
from tests.conftest import PASSWORD, account, authorization


async def test_json_usage_is_persisted_without_changing_response(app_factory):
    document = {"model": "deepseek-v4-pro", "choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 7, "total_tokens": 27, "prompt_cache_hit_tokens": 5, "prompt_cache_miss_tokens": 15, "completion_tokens_details": {"reasoning_tokens": 3}}}
    body = json.dumps(document).encode()
    async def upstream(request):
        return httpx.Response(200, content=body, headers={"content-type": "application/json"})
    async with app_factory(upstream) as (app, client, _):
        key = (await account(client))["auth_key"]
        response = await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello", "model": "deepseek-v4-pro"})
        assert response.content == body
        async with app.state.sessions() as session:
            row = await session.scalar(select(RequestLog))
            assert (row.requested_model, row.upstream_model, row.prompt_tokens, row.completion_tokens, row.total_tokens) == ("deepseek-v4-pro", "deepseek-v4-pro", 20, 7, 27)
            assert (row.cache_hit_tokens, row.cache_miss_tokens, row.reasoning_tokens, row.usage_status) == (5, 15, 3, "complete")


def test_sse_observer_handles_boundaries_repeated_metadata_and_incomplete_stream():
    observer = SSEUsageObserver()
    stream = b'data: {"model":"deepseek-flash"}\r\ndata: \r\n\r\ndata: {"usage":{"prompt_tokens":10,"completion_tokens":2,"total_tokens":12}}\r\n\r\ndata: {"usage":{"prompt_tokens":10,"completion_tokens":2,"total_tokens":12}}\r\n\r\ndata: [DONE]\r\n\r\n'
    for b in stream:
        observer.feed(bytes([b]))
    assert observer.done
    assert observer.metadata["total_tokens"] == 12
    assert usage_status(observer.metadata, True) == "complete"
    assert usage_status(observer.metadata, False) == "partial"
    assert usage_status({}, True) == "unavailable"


def test_sse_observer_limits_untrusted_event_memory():
    observer = SSEUsageObserver(max_event_bytes=32)
    observer.feed(b"data: " + b"x" * 1000 + b"\n\n")
    assert not observer.pending and not observer.lines and not observer.metadata


async def test_stream_usage_is_forwarded_unchanged_and_persisted(app_factory):
    body = (b'data: {"model":"deepseek-flash","choices":[]}\n\n'
            b'data: {"usage":{"prompt_tokens":20,"completion_tokens":7,"total_tokens":27}}\n\n'
            b'data: [DONE]\n\n')
    async def upstream(request):
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})
    async with app_factory(upstream) as (app, client, _):
        key = (await account(client))["auth_key"]
        response = await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello", "stream": True})
        assert response.content == body
        async with app.state.sessions() as session:
            row = await session.scalar(select(RequestLog))
            assert (row.upstream_model, row.prompt_tokens, row.completion_tokens, row.total_tokens, row.usage_status) == ("deepseek-flash", 20, 7, 27, "complete")


def test_decimal_pricing_avoids_double_counting_cache_tokens():
    price = ModelPricing(input_price="2", output_price="4", cache_hit_price="0.5", cache_miss_price="2", unit_tokens=1000000)
    usage = {"usage_status": "complete", "prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120, "cache_hit_tokens": 40, "cache_miss_tokens": 60}
    assert estimated_cost(usage, price) == "0.00022"
    assert estimated_cost({**usage, "cache_miss_tokens": 50}, price) is None
    assert estimated_cost({**usage, "usage_status": "partial"}, price) is None


async def test_request_cost_snapshot_is_not_repriced(app_factory):
    async def upstream(request):
        return httpx.Response(200, json={"model": "deepseek-flash", "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}, "choices": []})
    async with app_factory(upstream) as (app, client, _):
        key = (await account(client))["auth_key"]
        async with app.state.sessions.begin() as session:
            admin = await session.scalar(select(User).where(User.role == "admin"))
            session.add(ModelPricing(model="deepseek-flash", effective_at=utcnow()-timedelta(days=1), currency="USD", unit_tokens=1000000, input_price="2", output_price="4", created_by=admin.id))
        response = await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt":"hello"})
        assert response.status_code == 200
        async with app.state.sessions.begin() as session:
            row = await session.scalar(select(RequestLog))
            assert row.estimated_cost == "0.00028"
            assert row.cost_currency == "USD" and row.pricing_id is not None
            session.add(ModelPricing(model="deepseek-flash", effective_at=utcnow()+timedelta(days=1), currency="USD", unit_tokens=1000000, input_price="9", output_price="9", created_by=admin.id))
        async with app.state.sessions() as session:
            assert (await session.scalar(select(RequestLog))).estimated_cost == "0.00028"


async def test_admin_model_restriction_blocks_upstream(app_factory):
    async with app_factory() as (app, client, calls):
        key = (await account(client))["auth_key"]
        login = await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})
        admin_headers = authorization(login.json()["access_token"])
        user = (await client.get("/api/v1/users/me", headers=authorization(key))).json()
        result = await client.patch(f"/api/v1/admin/users/{user['id']}/models/deepseek-flash", headers=admin_headers, json={"allowed": False})
        assert result.status_code == 200, result.text
        blocked = await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello", "model": "deepseek-flash"})
        assert blocked.status_code == 403 and blocked.json()["error"]["code"] == "MODEL_FORBIDDEN"
        assert not calls
        result = await client.patch(f"/api/v1/admin/users/{user['id']}/models/deepseek-flash", headers=admin_headers, json={"allowed": True})
        assert result.status_code == 200
        allowed = await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello", "model": "deepseek-flash"})
        assert allowed.status_code == 200 and len(calls) == 1


async def test_admin_pricing_versions_and_analytics(app_factory):
    async with app_factory() as (_, client, _):
        key = (await account(client))["auth_key"]
        login = await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})
        headers = authorization(login.json()["access_token"])
        payload = {"model": "deepseek-flash", "effective_at": (utcnow()+timedelta(hours=1)).isoformat(), "currency": "USD", "unit_tokens": 1000000, "input_price": "0.250000000001", "output_price": "1.5"}
        created = await client.post("/api/v1/admin/pricing", headers=headers, json=payload)
        assert created.status_code == 201, created.text
        duplicate = await client.post("/api/v1/admin/pricing", headers=headers, json=payload)
        assert duplicate.status_code == 409
        result = await client.get("/api/v1/admin/pricing", headers=headers)
        assert result.json()["items"][0]["input_price"] == "0.250000000001"
        assert (await client.get("/api/v1/admin/pricing", headers=authorization(key))).status_code == 401
        assert (await client.get("/api/v1/admin/analytics/tokens", headers=headers)).status_code == 200
        assert (await client.get("/api/v1/admin/analytics/costs", headers=headers)).status_code == 200


async def test_csv_export_is_authorized_and_escapes_formulas(app_factory):
    async with app_factory() as (_, client, _):
        key = (await account(client))["auth_key"]
        login = await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})
        headers = authorization(login.json()["access_token"])
        users = (await client.get("/api/v1/admin/users", headers=headers)).json()["items"]
        await client.post(f"/api/v1/admin/users/{users[0]['id']}/suspend", headers=headers, json={"reason": "=1+1"})
        report = await client.get("/api/v1/admin/reports/approvals.csv", headers=headers)
        assert report.status_code == 200
        assert "'=1+1" in report.text
        filtered = await client.get("/api/v1/admin/reports/approvals.csv", headers=headers, params={"user_id": 999999})
        assert filtered.status_code == 200 and "'=1+1" not in filtered.text
        filtered = await client.get("/api/v1/admin/reports/approvals.csv", headers=headers, params={"end": "2000-01-01T00:00:00Z"})
        assert filtered.status_code == 200 and "'=1+1" not in filtered.text
        assert (await client.get("/api/v1/admin/reports/approvals.csv", headers=headers, params={"start": "2000-01-01T00:00:00"})).status_code == 422
        assert (await client.get("/api/v1/admin/reports/approvals.csv", headers=authorization(key))).status_code in (401, 403)
        audit = (await client.get("/api/v1/admin/audit-logs", headers=headers)).json()["items"]
        assert any(item["action"] == "report_export" for item in audit)


async def test_overview_analytics_real_records_and_missing_values(app_factory):
    async with app_factory() as (_, client, _):
        key = (await account(client))["auth_key"]
        await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello"})
        admin = (await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})).json()["access_token"]
        result = await client.get("/api/v1/admin/analytics/overview", headers=authorization(admin))
        assert result.status_code == 200, result.text
        data = result.json()
        assert data["requests"] == 1 and data["successful"] == 1
        assert data["unauthorized"] is None and data["total_tokens"] is None
        assert data["p95_latency_ms"] is not None and data["users"]["total"] == 1
        assert (await client.get("/api/v1/admin/analytics/overview", headers=authorization(key))).status_code == 401
        invalid = await client.get("/api/v1/admin/analytics/overview", headers=authorization(admin), params={"start": "2020-01-01T00:00:00Z", "end": "2023-01-01T00:00:00Z"})
        assert invalid.status_code == 422
