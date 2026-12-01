from sqlalchemy import select
from app.core.security import verify_password
from app.models import AdminSetupToken, User
from tests.conftest import PASSWORD, account, authorization

async def test_direct_admin_creation_login_and_password_secrecy(app_factory):
    async with app_factory(auth_rate_limit_per_minute=1000) as (app, client, _):
        user_key = (await account(client))["auth_key"]
        acting = (await client.post('/api/v1/admin/auth/login', json={'email':'fixture-admin@example.com', 'password':PASSWORD})).json()['access_token']
        headers = authorization(acting)
        password = 'NewAdministratorPassword42!'
        body = {'username':'direct_admin', 'email':'direct-admin@example.com', 'new_password':password, 'current_password':PASSWORD, 'reason':'Operations'}
        assert (await client.post('/api/v1/admin/administrators', headers=authorization(user_key), json=body)).status_code == 401
        assert (await client.post('/api/v1/admin/administrators', headers=headers, json={**body, 'current_password':'wrong'})).status_code == 401
        bad = await client.post('/api/v1/admin/administrators', headers=headers, json={**body, 'new_password':'short'})
        assert bad.status_code == 422 and 'short' not in bad.text
        created = await client.post('/api/v1/admin/administrators', headers=headers, json=body)
        assert created.status_code == 201 and created.headers['cache-control'] == 'no-store'
        assert 'setup_token' not in created.json() and password not in created.text
        async with app.state.sessions() as session:
            user = await session.get(User, created.json()['id'])
            assert (user.role, user.approval_status, user.is_active) == ('admin', 'approved', True)
            assert user.password_hash != password and await verify_password(user.password_hash, password)
            assert await session.scalar(select(AdminSetupToken).where(AdminSetupToken.admin_id == user.id)) is None
        assert (await client.post('/api/v1/admin/auth/logout', headers=headers)).status_code == 200
        assert (await client.get('/api/v1/admin/auth/me', headers=headers)).status_code == 401
        assert (await client.post('/api/v1/admin/auth/login', json={'email':body['email'], 'password':'incorrect'})).status_code == 401
        login = await client.post('/api/v1/admin/auth/login', json={'email':body['email'], 'password':password})
        assert login.status_code == 200
        new_headers = authorization(login.json()['access_token'])
        assert (await client.get('/api/v1/admin/administrators', headers=new_headers)).status_code == 200
        assert (await client.post('/api/v1/admin/auth/login', json={'email':'fixture-admin@example.com', 'password':PASSWORD})).status_code == 200
        assert (await client.post('/api/v1/auth/login', json={'email':'developer@example.com', 'password':PASSWORD})).status_code == 200
        audit = await client.get('/api/v1/admin/audit-logs', headers=new_headers)
        assert password not in audit.text and PASSWORD not in audit.text

async def test_admin_creation_validation_is_field_specific_and_redacted(app_factory):
    async with app_factory(auth_rate_limit_per_minute=1000) as (_, client, _):
        await account(client)
        acting = (await client.post('/api/v1/admin/auth/login', json={'email':'fixture-admin@example.com', 'password':PASSWORD})).json()['access_token']
        headers = authorization(acting)
        body = {'username':'valid_admin', 'email':'valid@example.com', 'new_password':'ValidPassword42!', 'current_password':PASSWORD, 'reason':'Operations'}
        cases = [({'new_password':'tiny'}, 'New administrator password must be 8-128 characters.'), ({'current_password':''}, 'Current administrator password must be 1-128 characters.'), ({'reason':''}, 'Reason is required and must be at most 1,000 characters.'), ({'username':'invalid name'}, 'Username must be 3-32 characters using letters, numbers, or underscores.'), ({'email':'not-an-email'}, 'Email must be a valid email address.'), ({'unrecognized_secret':'secret-marker'}, 'An unsupported field was sent. Check that the backend is up to date.')]
        for changes, expected in cases:
            response = await client.post('/api/v1/admin/administrators', headers=headers, json={**body, **changes})
            assert response.status_code == 422
            assert expected in response.json()['error']['message']
            assert 'ValidPassword42!' not in response.text and PASSWORD not in response.text and 'secret-marker' not in response.text
