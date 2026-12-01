import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from app.models import APIKey, AdminAudit, QuotaReservation, RequestLog, User, utcnow
from tests.conftest import PASSWORD, account, authorization


async def expire(app, user_id):
    async with app.state.sessions.begin() as db:
        await db.execute(update(APIKey).where(APIKey.user_id == user_id, APIKey.active_slot == 1)
                         .values(expires_at=utcnow() - timedelta(seconds=5)))


async def test_renewal_preserves_key_history_and_proxy_access(app_factory):
    async with app_factory() as (app, client, calls):
        data = await account(client)
        headers = authorization(data["auth_key"])
        assert (await client.post('/api/v1/chat/completions', headers=headers, json={'prompt': 'hello'})).status_code == 200
        async with app.state.sessions() as db:
            key = await db.scalar(select(APIKey).where(APIKey.user_id == data['user']['id']))
            identity = (key.id, key.key_hash, key.key_ciphertext)
            history = await db.scalar(select(func.count()).select_from(RequestLog))
            quotas = await db.scalar(select(func.count()).select_from(QuotaReservation))
        await expire(app, data['user']['id'])
        login_data = {'email': 'developer@example.com', 'password': PASSWORD}
        logged_in = await client.post('/api/v1/auth/login', json=login_data)
        assert logged_in.status_code == 200 and logged_in.json()['auth_key'] == data['auth_key']
        assert (await client.post('/api/v1/chat/completions', headers=headers, json={'prompt': 'hello'})).status_code == 401
        assert (await client.post('/api/v1/auth/login', json=login_data)).json()['auth_key'] == data['auth_key']
        assert (await client.get('/api/v1/auth/renew-key', headers=headers)).status_code == 200
        result = await client.post('/api/v1/auth/renew-key', headers=headers, json={'password': PASSWORD})
        assert result.status_code == 200, result.text
        async with app.state.sessions() as db:
            key = await db.get(APIKey, identity[0])
            assert (key.id, key.key_hash, key.key_ciphertext) == identity
            assert key.expires_at > utcnow() + timedelta(days=app.state.settings.api_key_expiry_days - 1)
            assert await db.scalar(select(func.count()).select_from(RequestLog)) == history
            assert await db.scalar(select(func.count()).select_from(QuotaReservation)) == quotas
            assert await db.scalar(select(func.count()).select_from(AdminAudit).where(AdminAudit.action == 'user_api_key_renewed')) == 1
        assert (await client.post('/api/v1/chat/completions', headers=headers, json={'prompt': 'hello'})).status_code == 200
        assert len(calls) == 2
        rotated = await client.post('/api/v1/auth/regenerate-key', headers=headers)
        assert rotated.status_code == 200 and rotated.json()['auth_key'] != data['auth_key']
        assert (await client.post('/api/v1/auth/renew-key', headers=headers, json={'password': PASSWORD})).status_code == 401


async def test_concurrent_expired_logins_never_replace_key(app_factory):
    async with app_factory() as (app, client, _):
        data = await account(client)
        await expire(app, data['user']['id'])
        results = await asyncio.gather(*[client.post('/api/v1/auth/login', json={'email': 'developer@example.com', 'password': PASSWORD}) for _ in range(4)])
        assert all(r.status_code == 200 and r.json()['auth_key'] == data['auth_key'] for r in results)
        async with app.state.sessions() as db:
            assert await db.scalar(select(func.count()).select_from(APIKey)) == 1


@pytest.mark.parametrize('kind', ['revoked', 'replaced', 'suspended', 'wrong_password', 'unexpired'])
async def test_ineligible_keys_cannot_be_renewed(app_factory, kind):
    async with app_factory() as (app, client, _):
        data = await account(client)
        headers = authorization(data['auth_key'])
        if kind == 'replaced':
            assert (await client.post('/api/v1/auth/regenerate-key', headers=headers)).status_code == 200
        elif kind != 'unexpired':
            await expire(app, data['user']['id'])
        async with app.state.sessions.begin() as db:
            if kind == 'revoked':
                await db.execute(update(APIKey).where(APIKey.user_id == data['user']['id']).values(revoked_at=utcnow(), active_slot=None))
            if kind == 'suspended':
                await db.execute(update(User).where(User.id == data['user']['id']).values(is_active=False, approval_status='suspended'))
        password = 'some-other-users-password' if kind == 'wrong_password' else PASSWORD
        assert (await client.post('/api/v1/auth/renew-key', headers=headers, json={'password': password})).status_code == 401
        if kind != 'wrong_password':
            assert (await client.get('/api/v1/auth/renew-key', headers=headers)).status_code == 401


async def test_renewal_is_atomic_and_does_not_accept_another_users_password(app_factory):
    async with app_factory() as (app, client, _):
        first = await account(client)
        second = await account(client, 'another')
        async with app.state.sessions.begin() as db:
            from app.core.security import hash_password
            await db.execute(update(User).where(User.id == second['user']['id']).values(password_hash=await hash_password('AnotherPassword42!')))
        await expire(app, first['user']['id'])
        headers = authorization(first['auth_key'])
        assert (await client.post('/api/v1/auth/renew-key', headers=headers, json={'password': 'AnotherPassword42!'})).status_code == 401
        results = await asyncio.gather(*[client.post('/api/v1/auth/renew-key', headers=headers, json={'password': PASSWORD}) for _ in range(2)])
        assert sorted(result.status_code for result in results) == [200, 401]
        async with app.state.sessions() as db:
            assert await db.scalar(select(func.count()).select_from(AdminAudit).where(AdminAudit.action == 'user_api_key_renewed')) == 1
