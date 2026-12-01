from tests.conftest import PASSWORD, account, authorization
import httpx


async def test_pending_alert_acknowledgement_and_approval_resolution(app_factory):
    async with app_factory() as (_, client, _):
        await account(client, "seeduser")
        admin = (await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})).json()["access_token"]
        headers = authorization(admin)
        registration = await client.post("/api/v1/auth/register", json={"username": "waiting", "email": "waiting@example.com", "password": PASSWORD})
        user_id = registration.json()["user"]["id"]
        alerts = (await client.get("/api/v1/admin/alerts?status=open", headers=headers)).json()["items"]
        pending = next(alert for alert in alerts if alert["user_id"] == user_id)
        assert (await client.post(f"/api/v1/admin/alerts/{pending['id']}/acknowledge", headers=headers)).status_code == 200
        assert (await client.post(f"/api/v1/admin/users/{user_id}/approve", json={}, headers=headers)).status_code == 200
        resolved = (await client.get("/api/v1/admin/alerts?status=resolved", headers=headers)).json()["items"]
        assert any(alert["id"] == pending["id"] for alert in resolved)
        audits = (await client.get("/api/v1/admin/audit-logs", headers=headers)).json()["items"]
        assert {"alert_acknowledge", "alert_resolve"} <= {item["action"] for item in audits}


async def test_missing_configuration_alert_deduplicates(app_factory):
    from pydantic import SecretStr
    async with app_factory(deepseek_api_key=SecretStr("")) as (_, client, _):
        key = (await account(client))["auth_key"]
        user_headers = authorization(key)
        for _ in range(2):
            assert (await client.post("/api/v1/chat/completions", headers=user_headers, json={"prompt": "hello"})).status_code == 503
        admin = (await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})).json()["access_token"]
        alerts = (await client.get("/api/v1/admin/alerts?status=open", headers=authorization(admin))).json()["items"]
        missing = [a for a in alerts if a["category"] == "deepseek_not_configured"]
        assert len(missing) == 1 and missing[0]["occurrence_count"] == 2


async def test_repeated_failures_and_spikes_use_persistent_thresholds(app_factory):
    async def upstream(request):
        return httpx.Response(503, json={"error": "unavailable"})

    async with app_factory(upstream, operational_alert_threshold=2, request_spike_alert_threshold=2) as (_, client, _):
        key = (await account(client))["auth_key"]
        for _ in range(3):
            assert (await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello"})).status_code == 503
        admin = (await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})).json()["access_token"]
        alerts = (await client.get("/api/v1/admin/alerts?status=open", headers=authorization(admin))).json()["items"]
        for category in ("excessive_request_failures", "request_spike"):
            match = [alert for alert in alerts if alert["category"] == category]
            assert len(match) == 1 and match[0]["occurrence_count"] == 2


async def test_daily_request_threshold_alert_uses_configured_quota(app_factory):
    async with app_factory(quota_alert_percent=50) as (_, client, _):
        key = (await account(client))["auth_key"]
        user_id = (await client.get("/api/v1/users/me", headers=authorization(key))).json()["id"]
        admin = (await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})).json()["access_token"]
        headers = authorization(admin)
        assert (await client.patch(f"/api/v1/admin/users/{user_id}/limits", headers=headers, json={"daily_requests": 2, "daily_tokens": 3000, "max_output_tokens": 100})).status_code == 200
        assert (await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello"})).status_code == 200
        alerts = (await client.get("/api/v1/admin/alerts?status=open", headers=headers)).json()["items"]
        assert any(alert["category"] == "daily_requests_threshold" for alert in alerts)
        assert any(alert["category"] == "daily_tokens_threshold" for alert in alerts)
