import asyncio
from datetime import timedelta

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import select, update

from app.core.config import Settings
from app.core.key_store import ProxyKeyStore
from app.models import APIKey, utcnow
from tests.conftest import PASSWORD, account, approve_registered, authorization

LOGIN = {"email": "developer@example.com", "password": PASSWORD}


async def test_repeated_logout_and_login_keep_key_and_expiry(app_factory):
    async with app_factory() as (app, client, _):
        initial = await account(client)
        headers = authorization(initial["auth_key"])
        for _ in range(3):
            logout = await client.post("/api/v1/auth/logout", headers=headers)
            assert logout.status_code == 200
            assert logout.headers["cache-control"] == "no-store"
            assert (await client.get("/api/v1/users/me", headers=headers)).status_code == 200
            response = await client.post("/api/v1/auth/login", json=LOGIN)
            assert response.status_code == 200
            assert response.json()["auth_key"] == initial["auth_key"]
            assert response.json()["expires_at"] == initial["expires_at"]
        async with app.state.sessions() as session:
            assert len((await session.scalars(select(APIKey))).all()) == 1


async def test_simultaneous_first_logins_return_same_key(app_factory):
    async with app_factory() as (app, client, _):
        registration = await client.post("/api/v1/auth/register", json={"username": "developer", **LOGIN})
        assert registration.status_code == 201
        await approve_registered(client, registration.json()["user"]["id"])
        responses = await asyncio.gather(*[client.post("/api/v1/auth/login", json=LOGIN) for _ in range(4)])
        assert all(r.status_code == 200 for r in responses)
        assert len({r.json()["auth_key"] for r in responses}) == 1
        async with app.state.sessions() as session:
            assert len((await session.scalars(select(APIKey))).all()) == 1


@pytest.mark.parametrize("kind", ["expired", "revoked", "legacy"])
async def test_expired_is_retrieved_but_revoked_or_unrecoverable_is_not_replaced(app_factory, kind):
    async with app_factory() as (app, client, _):
        initial = await account(client)
        fields = {
            "expired": {"expires_at": utcnow() - timedelta(seconds=1)},
            "revoked": {"revoked_at": utcnow(), "active_slot": None},
            "legacy": {"key_ciphertext": None},
        }[kind]
        async with app.state.sessions.begin() as session:
            await session.execute(update(APIKey).values(**fields))
        result = await client.post("/api/v1/auth/login", json=LOGIN)
        if kind == "expired":
            assert result.status_code == 200
            assert result.json()["auth_key"] == initial["auth_key"]
            assert (await client.get("/api/v1/users/me", headers=authorization(initial["auth_key"]))).status_code == 401
        else:
            assert result.status_code == (403 if kind == "revoked" else 409)
        repeated = await client.post("/api/v1/auth/login", json=LOGIN)
        assert repeated.status_code == result.status_code
        async with app.state.sessions() as session:
            assert len((await session.scalars(select(APIKey))).all()) == 1


async def test_key_survives_backend_restart(app_factory, tmp_path):
    database = SecretStr(f"sqlite+aiosqlite:///{tmp_path / 'persistent.db'}")
    async with app_factory(database_url=database) as (_, client, _):
        initial = await account(client)
    async with app_factory(database_url=database) as (_, client, _):
        response = await client.post("/api/v1/auth/login", json=LOGIN)
        assert response.status_code == 200
        assert response.json()["auth_key"] == initial["auth_key"]
        assert response.json()["expires_at"] == initial["expires_at"]
        assert (
            await client.get("/api/v1/users/me", headers=authorization(initial["auth_key"]))
        ).status_code == 200


async def test_presenting_legacy_key_preserves_it_on_next_login(app_factory):
    async with app_factory() as (app, client, _):
        initial = await account(client)
        async with app.state.sessions.begin() as session:
            await session.execute(update(APIKey).values(key_ciphertext=None))
        assert (
            await client.post("/api/v1/auth/logout", headers=authorization(initial["auth_key"]))
        ).status_code == 200
        repeated = await client.post("/api/v1/auth/login", json=LOGIN)
        assert repeated.json()["auth_key"] == initial["auth_key"]


@pytest.mark.parametrize("kind", ["wrong_secret", "tampered", "empty"])
async def test_decryption_failure_does_not_rotate_working_key(app_factory, kind):
    async with app_factory() as (app, client, _):
        initial = await account(client)
        if kind == "wrong_secret":
            app.state.proxy_keys = ProxyKeyStore(
                Settings(_env_file=None, api_key_encryption_key=SecretStr(Fernet.generate_key().decode()))
            )
        else:
            async with app.state.sessions.begin() as session:
                await session.execute(
                    update(APIKey).values(key_ciphertext="" if kind == "empty" else "invalid-ciphertext")
                )
        result = await client.post("/api/v1/auth/login", json=LOGIN)
        assert result.status_code == 500
        assert initial["auth_key"] not in result.text
        assert (
            await client.get("/api/v1/users/me", headers=authorization(initial["auth_key"]))
        ).status_code == 200
        async with app.state.sessions() as session:
            assert len((await session.scalars(select(APIKey))).all()) == 1


def test_encrypted_key_is_bound_to_owner_and_hash():
    from app.core.security import hash_key

    store = ProxyKeyStore(
        Settings(_env_file=None, api_key_encryption_key=SecretStr(Fernet.generate_key().decode()))
    )
    raw = "proxy_" + "a" * 43
    ciphertext = store.encrypt(raw, 1)
    with pytest.raises(RuntimeError):
        store.decrypt(ciphertext, 2, hash_key(raw))
    with pytest.raises(RuntimeError):
        store.decrypt(ciphertext, 1, hash_key("different"))
