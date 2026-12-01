import pytest

from app.core.security import hash_password
from app.models import User
from tests.conftest import PASSWORD


@pytest.mark.asyncio
async def test_pending_approval_and_suspension_block_upstream(app_factory):
    async with app_factory() as (app, client, calls):
        async with app.state.sessions.begin() as session:
            session.add(User(username="admin1", email="admin@example.com", password_hash=await hash_password(PASSWORD), role="admin", approval_status="approved", is_active=True))
        reg = await client.post("/api/v1/auth/register", json={"username": "newuser", "email": "new@example.com", "password": PASSWORD})
        assert reg.status_code == 201
        user_id = reg.json()["user"]["id"]
        pending = await client.post("/api/v1/auth/login", json={"email": "new@example.com", "password": PASSWORD})
        assert pending.status_code == 403
        assert not calls
        admin = await client.post("/api/v1/admin/auth/login", json={"email": "admin@example.com", "password": PASSWORD})
        assert admin.status_code == 200
        headers = {"Authorization": "Bearer " + admin.json()["access_token"]}
        assert (await client.get("/api/v1/admin/users/pending", headers=headers)).json()[0]["id"] == user_id
        assert (await client.post(f"/api/v1/admin/users/{user_id}/approve", headers=headers, json={})).status_code == 200
        login = await client.post("/api/v1/auth/login", json={"email": "new@example.com", "password": PASSWORD})
        assert login.status_code == 200
        user_headers = {"Authorization": "Bearer " + login.json()["auth_key"]}
        assert (await client.get("/api/v1/admin/users/pending", headers=user_headers)).status_code == 401
        assert (await client.post(f"/api/v1/admin/users/{user_id}/suspend", headers=headers, json={"reason": "test"})).status_code == 200
        blocked = await client.post("/api/v1/chat/completions", headers=user_headers, json={"prompt": "hello"})
        assert blocked.status_code == 403
        assert not calls
