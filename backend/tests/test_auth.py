import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.core.security import hash_key
from app.models import APIKey, User, utcnow
from tests.conftest import PASSWORD, account, authorization


async def test_registration_hash_normalization_and_duplicates(app_factory):
    async with app_factory() as (app, client, _):
        payload = {
            "username": " Developer ",
            "email": "DEVELOPER@EXAMPLE.COM",
            "password": PASSWORD,
        }
        response = await client.post("/api/v1/auth/register", json=payload)
        assert response.status_code == 201
        assert response.json()["user"]["username"] == "developer"
        assert "password" not in response.text
        async with app.state.sessions() as session:
            user = await session.scalar(select(User))
            assert user.password_hash.startswith("$argon2id$")
            assert user.password_hash != PASSWORD
            assert user.email == "developer@example.com"
        assert (
            await client.post(
                "/api/v1/auth/register", json={**payload, "username": "different"}
            )
        ).status_code == 409
        assert (
            await client.post(
                "/api/v1/auth/register", json={**payload, "email": "other@example.com"}
            )
        ).status_code == 409


@pytest.mark.parametrize(
    "override",
    [
        {"username": "x"},
        {"username": "invalid space"},
        {"email": "invalid"},
        {"password": "short"},
        {"password": "x" * 129},
        {"extra": "forbidden"},
    ],
)
async def test_registration_validation(app_factory, override):
    async with app_factory() as (_, client, _):
        response = await client.post(
            "/api/v1/auth/register",
            json={
                "username": "developer",
                "email": "developer@example.com",
                "password": PASSWORD,
                **override,
            },
        )
        assert response.status_code == 422
        assert PASSWORD not in response.text
        assert "input" not in response.text


async def test_concurrent_duplicate_registration(app_factory):
    async with app_factory() as (_, client, _):

        async def register():
            return await client.post(
                "/api/v1/auth/register",
                json={
                    "username": "developer",
                    "email": "developer@example.com",
                    "password": PASSWORD,
                },
            )

        responses = await asyncio.gather(register(), register())
        assert sorted(r.status_code for r in responses) == [201, 409]


async def test_login_and_secure_key_storage(app_factory):
    async with app_factory() as (app, client, _):
        login = await account(client)
        raw = login["auth_key"]
        assert len(raw) == 49 and raw.startswith("proxy_")
        async with app.state.sessions() as session:
            key = await session.scalar(select(APIKey))
            assert key.key_hash == hash_key(raw)
            assert key.key_hash != raw
            assert key.key_ciphertext and raw not in key.key_ciphertext
            assert app.state.proxy_keys.decrypt(key.key_ciphertext, key.user_id, key.key_hash) == raw
            assert 29 < (key.expires_at - utcnow()).total_seconds() / 86400 <= 30
        replacement = await client.post(
            "/api/v1/auth/login",
            json={"email": "developer@example.com", "password": PASSWORD},
        )
        assert replacement.headers["cache-control"] == "no-store"
        assert replacement.json()["auth_key"] == raw
        assert replacement.json()["expires_at"] == login["expires_at"]
        assert (
            await client.get("/api/v1/users/me", headers=authorization(raw))
        ).status_code == 200
        assert (
            await client.get(
                "/api/v1/users/me",
                headers=authorization(replacement.json()["auth_key"]),
            )
        ).status_code == 200


@pytest.mark.parametrize("kind", ["unknown", "wrong", "short", "inactive"])
async def test_generic_login_failure(app_factory, kind):
    async with app_factory() as (app, client, _):
        await account(client)
        if kind == "inactive":
            async with app.state.sessions.begin() as session:
                await session.execute(update(User).values(is_active=False))
        response = await client.post(
            "/api/v1/auth/login",
            json={
                "email": "unknown@example.com"
                if kind == "unknown"
                else "developer@example.com",
                "password": "bad"
                if kind == "short"
                else "wrong-password"
                if kind == "wrong"
                else PASSWORD,
            },
        )
        assert response.status_code == 401
        assert response.json()["error"]["message"] == "Invalid email or password."


@pytest.mark.parametrize(
    "kind", ["missing", "invalid", "malformed", "expired", "revoked", "inactive"]
)
async def test_authentication_rejections(app_factory, kind):
    async with app_factory() as (app, client, _):
        login = await account(client)
        raw = login["auth_key"]
        async with app.state.sessions.begin() as session:
            if kind == "expired":
                await session.execute(
                    update(APIKey).values(expires_at=utcnow() - timedelta(seconds=1))
                )
            if kind == "revoked":
                await session.execute(
                    update(APIKey).values(revoked_at=utcnow(), active_slot=None)
                )
            if kind == "inactive":
                await session.execute(update(User).values(is_active=False))
        headers = (
            {}
            if kind == "missing"
            else authorization(
                "proxy_" + "x" * 43
                if kind == "invalid"
                else "bad"
                if kind == "malformed"
                else raw
            )
        )
        response = await client.get("/api/v1/users/me", headers=headers)
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
        assert response.headers["x-response-origin"] == "proxy"


async def test_rotation_logout_and_history(app_factory):
    async with app_factory() as (_, client, _):
        initial = await account(client)
        old = authorization(initial["auth_key"])
        await client.post(
            "/api/v1/chat/completions", headers=old, json={"prompt": "Hello"}
        )
        rotated = await client.post("/api/v1/auth/regenerate-key", headers=old)
        assert rotated.status_code == 200
        assert rotated.headers["cache-control"] == "no-store"
        new = authorization(rotated.json()["auth_key"])
        assert (await client.get("/api/v1/users/me", headers=old)).status_code == 401
        profile = (await client.get("/api/v1/users/me", headers=new)).json()
        assert profile["total_requests"] == profile["successful_requests"] == 1
        assert "hash" not in str(profile)
        assert (
            await client.post("/api/v1/auth/logout", headers=new)
        ).status_code == 200
        assert (await client.get("/api/v1/users/me", headers=new)).status_code == 200
        repeated = await client.post(
            "/api/v1/auth/login",
            json={"email": "developer@example.com", "password": PASSWORD},
        )
        assert repeated.json()["auth_key"] == rotated.json()["auth_key"]
        assert repeated.json()["expires_at"] == rotated.json()["expires_at"]


async def test_concurrent_rotations_and_login(app_factory):
    async with app_factory() as (app, client, _):
        initial = await account(client)

        async def rotate():
            return await client.post(
                "/api/v1/auth/regenerate-key",
                headers=authorization(initial["auth_key"]),
            )

        responses = await asyncio.gather(rotate(), rotate())
        assert sorted(r.status_code for r in responses) == [200, 401]
        logins = await asyncio.gather(
            *[
                client.post(
                    "/api/v1/auth/login",
                    json={"email": "developer@example.com", "password": PASSWORD},
                )
                for _ in range(3)
            ]
        )
        rotated = next(r.json()["auth_key"] for r in responses if r.status_code == 200)
        assert all(r.status_code == 200 and r.json()["auth_key"] == rotated for r in logins)
        async with app.state.sessions() as session:
            keys = (
                await session.scalars(select(APIKey).where(APIKey.active_slot == 1))
            ).all()
            assert len(keys) == 1


async def test_rotation_rollback_preserves_old_key(app_factory, monkeypatch):
    from app import models
    from sqlalchemy import event

    async with app_factory() as (_, client, _):
        initial = await account(client)
        headers = authorization(initial["auth_key"])

        def fail(*args):
            raise RuntimeError("test insertion failure")

        event.listen(models.APIKey, "before_insert", fail)
        try:
            assert (
                await client.post("/api/v1/auth/regenerate-key", headers=headers)
            ).status_code == 500
        finally:
            event.remove(models.APIKey, "before_insert", fail)
        assert (
            await client.get("/api/v1/users/me", headers=headers)
        ).status_code == 200


async def test_user_isolation(app_factory):
    async with app_factory() as (_, client, _):
        a = await account(client, "first")
        b = await account(client, "second")
        await client.post(
            "/api/v1/chat/completions",
            headers=authorization(a["auth_key"]),
            json={"prompt": "Hello"},
        )
        profile = (
            await client.get("/api/v1/users/me", headers=authorization(b["auth_key"]))
        ).json()
        assert profile["username"] == "second"
        assert profile["total_requests"] == 0
