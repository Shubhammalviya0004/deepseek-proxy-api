import asyncio
from datetime import timedelta

from pydantic import SecretStr
import pytest

from sqlalchemy import select, update

from app.core.exceptions import ProxyError
from app.models import AdminSetupToken, utcnow
from app.services.auth_service import issue_key
from tests.conftest import PASSWORD, account, authorization


async def test_promotion_and_demotion_revoke_credentials_and_require_new_approval(app_factory):
    async with app_factory() as (app, client, _):
        key = (await account(client))["auth_key"]
        user_id = (await client.get("/api/v1/users/me", headers=authorization(key))).json()["id"]
        admin_token = (await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})).json()["access_token"]
        headers = authorization(admin_token)
        endpoint = f"/api/v1/admin/administrators/{user_id}"
        payload = {"current_password": PASSWORD, "reason": "Administrative responsibilities"}
        assert (await client.post(endpoint + "/grant", headers=headers, json={**payload, "current_password": "incorrect"})).status_code == 401
        assert (await client.post(endpoint + "/grant", headers=authorization(key), json=payload)).status_code == 401
        assert (await client.post(endpoint + "/grant", headers=headers, json=payload)).status_code == 200
        # A login that read the old role before promotion must not issue a new key.
        with pytest.raises(ProxyError):
            await issue_key(app, user_id)
        assert (await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello"})).status_code in (401, 403)
        new_admin = await client.post("/api/v1/admin/auth/login", json={"email": "developer@example.com", "password": PASSWORD})
        assert new_admin.status_code == 200
        new_token = new_admin.json()["access_token"]
        assert (await client.get("/api/v1/admin/administrators", headers=authorization(new_token))).json()["total"] == 2
        assert (await client.post(endpoint + "/revoke", headers=headers, json=payload)).status_code == 200
        assert (await client.get("/api/v1/admin/auth/me", headers=authorization(new_token))).status_code == 401
        assert (await client.post("/api/v1/auth/login", json={"email": "developer@example.com", "password": PASSWORD})).status_code == 403
        assert (await client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello"})).status_code in (401, 403)
        logs = (await client.get("/api/v1/admin/audit-logs", headers=headers)).json()["items"]
        assert {"admin_grant", "admin_revoke"} <= {item["action"] for item in logs}


async def test_concurrent_admin_demotions_never_remove_last_active_admin(app_factory, tmp_path):
    db = SecretStr(f"sqlite+aiosqlite:///{tmp_path / 'admins.db'}")
    async with app_factory(database_url=db, auth_rate_limit_per_minute=1000) as (_, first, _):
        key = (await account(first))["auth_key"]
        user_id = (await first.get("/api/v1/users/me", headers=authorization(key))).json()["id"]
        admin_token = (await first.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})).json()["access_token"]
        admin_id = (await first.get("/api/v1/admin/auth/me", headers=authorization(admin_token))).json()["id"]
        body = {"current_password": PASSWORD, "reason": "Role review"}
        assert (await first.post(f"/api/v1/admin/administrators/{user_id}/grant", headers=authorization(admin_token), json=body)).status_code == 200
        second_token = (await first.post("/api/v1/admin/auth/login", json={"email": "developer@example.com", "password": PASSWORD})).json()["access_token"]
        async with app_factory(database_url=db, auth_rate_limit_per_minute=1000) as (_, second, _):
            responses = await asyncio.gather(
                first.post(f"/api/v1/admin/administrators/{user_id}/revoke", headers=authorization(admin_token), json=body),
                second.post(f"/api/v1/admin/administrators/{admin_id}/revoke", headers=authorization(second_token), json=body),
            )
            assert sorted(response.status_code for response in responses) == [200, 401]


async def test_admin_creation_and_single_use_reset(app_factory):
    async with app_factory(auth_rate_limit_per_minute=1000) as (_, client, _):
        await account(client)
        acting = (await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})).json()["access_token"]
        body = {"username": "second_admin", "email": "second-admin@example.com", "current_password": PASSWORD, "reason": "Operations"}
        response = await client.post("/api/v1/admin/administrators", headers=authorization(acting), json=body)
        assert response.status_code == 201 and response.headers["cache-control"] == "no-store"
        new_id, token = response.json()["id"], response.json()["setup_token"]
        assert (await client.post("/api/v1/admin/auth/login", json={"email": body["email"], "password": PASSWORD})).status_code == 401
        setup = {"setup_token": token, "new_password": PASSWORD}
        attempts = await asyncio.gather(client.post("/api/v1/admin/auth/setup", json=setup), client.post("/api/v1/admin/auth/setup", json=setup))
        assert sorted(response.status_code for response in attempts) == [200, 400]
        new_login = await client.post("/api/v1/admin/auth/login", json={"email": body["email"], "password": PASSWORD})
        assert new_login.status_code == 200
        old_session = new_login.json()["access_token"]
        reset = await client.post(f"/api/v1/admin/administrators/{new_id}/reset", headers=authorization(acting), json={"current_password": PASSWORD, "reason": "Credential rotation"})
        assert reset.status_code == 200
        assert (await client.get("/api/v1/admin/auth/me", headers=authorization(old_session))).status_code == 401
        assert (await client.post("/api/v1/admin/auth/setup", json={"setup_token": reset.json()["setup_token"], "new_password": "NewPassword42!"})).status_code == 200
        assert (await client.post("/api/v1/admin/auth/login", json={"email": body["email"], "password": "NewPassword42!"})).status_code == 200


async def test_admin_setup_expiry_and_secret_not_in_audit(app_factory):
    async with app_factory(auth_rate_limit_per_minute=1000) as (app, client, _):
        await account(client)
        acting = (await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})).json()["access_token"]
        response = await client.post("/api/v1/admin/administrators", headers=authorization(acting), json={"username": "expired_admin", "email": "expired-admin@example.com", "current_password": PASSWORD, "reason": "Expiry test"})
        secret = response.json()["setup_token"]
        async with app.state.sessions.begin() as session:
            await session.execute(update(AdminSetupToken).where(AdminSetupToken.admin_id == response.json()["id"]).values(expires_at=utcnow() - timedelta(seconds=1)))
            tokens = (await session.scalars(select(AdminSetupToken))).all()
            assert all(row.token_hash != secret for row in tokens)
        setup = await client.post("/api/v1/admin/auth/setup", json={"setup_token": secret, "new_password": PASSWORD})
        assert setup.status_code == 400
        audit = await client.get("/api/v1/admin/audit-logs", headers=authorization(acting))
        assert secret not in audit.text and PASSWORD not in audit.text


async def test_repeated_admin_login_failures_generate_deduplicated_alert(app_factory):
    async with app_factory(auth_rate_limit_per_minute=1000, admin_login_failure_alert_threshold=2) as (_, client, _):
        await account(client)
        for _ in range(3):
            assert (await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": "incorrect"})).status_code == 401
        token = (await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})).json()["access_token"]
        alerts = (await client.get("/api/v1/admin/alerts", headers=authorization(token))).json()["items"]
        matches = [alert for alert in alerts if alert["category"] == "repeated_admin_login_failures"]
        assert len(matches) == 1 and matches[0]["occurrence_count"] == 2
