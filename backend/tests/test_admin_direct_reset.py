from datetime import timedelta
from sqlalchemy import select
from app.core.security import hash_key, verify_password
from app.models import AdminSetupToken, User, utcnow
from tests.conftest import PASSWORD, account, authorization

async def test_direct_reset_revokes_sessions_and_tokens_preserves_status(app_factory):
    async with app_factory(auth_rate_limit_per_minute=1000) as (app, client, _):
        await account(client)
        actor = (await client.post('/api/v1/admin/auth/login', json={'email':'fixture-admin@example.com', 'password':PASSWORD})).json()['access_token']
        headers = authorization(actor)
        old_password = 'OldPassword42!'
        new_password = 'NewPassword42!'
        created = await client.post('/api/v1/admin/administrators', headers=headers, json={'username':'reset_admin', 'email':'reset@example.com', 'new_password':old_password, 'current_password':PASSWORD, 'reason':'Test'})
        assert created.status_code == 201
        uid = created.json()['id']
        old_session = (await client.post('/api/v1/admin/auth/login', json={'email':'reset@example.com', 'password':old_password})).json()['access_token']
        async with app.state.sessions.begin() as session:
            session.add(AdminSetupToken(token_hash=hash_key('synthetic-setup-token-123456'), admin_id=uid, expires_at=utcnow()+timedelta(minutes=30), created_by=1))
        endpoint = f'/api/v1/admin/administrators/{uid}/reset'
        body = {'new_password':new_password, 'current_password':PASSWORD, 'reason':'Credential rotation'}
        denied = await client.post(endpoint, headers=headers, json={**body, 'current_password':'wrong'})
        assert denied.status_code == 401 and 'Current administrator password is incorrect.' in denied.text
        bad = await client.post(endpoint, headers=headers, json={**body, 'new_password':'short'})
        assert bad.status_code == 422 and 'New administrator password must be 8-128 characters.' in bad.text and 'short' not in bad.text
        response = await client.post(endpoint, headers=headers, json=body)
        assert response.status_code == 200 and 'setup_token' not in response.json() and new_password not in response.text
        assert (await client.get('/api/v1/admin/auth/me', headers=authorization(old_session))).status_code == 401
        assert (await client.post('/api/v1/admin/auth/login', json={'email':'reset@example.com','password':old_password})).status_code == 401
        new_login = await client.post('/api/v1/admin/auth/login', json={'email':'reset@example.com','password':new_password})
        assert new_login.status_code == 200
        assert (await client.post('/api/v1/admin/auth/setup', json={'setup_token':'synthetic-setup-token-123456','new_password':'AnotherPass42!'})).status_code == 400
        async with app.state.sessions() as session:
            target = await session.get(User, uid)
            assert (target.role, target.approval_status, target.is_active) == ('admin','approved',True)
            assert await verify_password(target.password_hash, new_password)
            token = await session.scalar(select(AdminSetupToken).where(AdminSetupToken.admin_id == uid))
            assert token.consumed_at is not None
        audit = await client.get('/api/v1/admin/audit-logs', headers=headers)
        assert new_password not in audit.text and PASSWORD not in audit.text

async def test_direct_reset_keeps_inactive_admin_inactive(app_factory):
    async with app_factory(auth_rate_limit_per_minute=1000) as (app, client, _):
        await account(client)
        actor = (await client.post('/api/v1/admin/auth/login', json={'email':'fixture-admin@example.com','password':PASSWORD})).json()['access_token']
        headers = authorization(actor)
        created = await client.post('/api/v1/admin/administrators', headers=headers, json={'username':'inactive_admin','email':'inactive@example.com','current_password':PASSWORD,'reason':'Test'})
        uid, token = created.json()['id'], created.json()['setup_token']
        result = await client.post(f'/api/v1/admin/administrators/{uid}/reset', headers=headers, json={'new_password':'NewPassword42!','current_password':PASSWORD,'reason':'Reset'})
        assert result.status_code == 200
        assert (await client.post('/api/v1/admin/auth/setup', json={'setup_token':token,'new_password':'AnotherPass42!'})).status_code == 400
        async with app.state.sessions() as session:
            target = await session.get(User, uid)
            assert (target.role, target.approval_status, target.is_active) == ('admin','approved',False)
