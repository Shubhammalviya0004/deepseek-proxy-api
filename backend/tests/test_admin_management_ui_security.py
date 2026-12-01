from tests.conftest import PASSWORD, account, authorization

async def test_management_authorization_deactivation_and_session_revocation(app_factory):
    async with app_factory(auth_rate_limit_per_minute=1000) as (_, client, _):
        user_key = (await account(client))["auth_key"]
        user_id = (await client.get('/api/v1/users/me', headers=authorization(user_key))).json()['id']
        admin_token = (await client.post('/api/v1/admin/auth/login', json={'email':'fixture-admin@example.com', 'password':PASSWORD})).json()['access_token']
        headers = authorization(admin_token)
        admin_id = (await client.get('/api/v1/admin/auth/me', headers=headers)).json()['id']
        assert (await client.get('/api/v1/admin/administrators')).status_code == 401
        assert (await client.get('/api/v1/admin/administrators', headers=authorization(user_key))).status_code == 401
        body = {'current_password':PASSWORD, 'reason':'Access review'}
        assert (await client.post(f'/api/v1/admin/administrators/{admin_id}/deactivate', headers=headers, json=body)).status_code == 409
        endpoint = f'/api/v1/admin/administrators/{user_id}'
        assert (await client.post(endpoint + '/grant', headers=headers, json=body)).status_code == 200
        second = (await client.post('/api/v1/admin/auth/login', json={'email':'developer@example.com', 'password':PASSWORD})).json()['access_token']
        assert (await client.post(endpoint + '/deactivate', headers=headers, json=body)).status_code == 200
        assert (await client.get('/api/v1/admin/auth/me', headers=authorization(second))).status_code == 401
        assert (await client.post(endpoint + '/activate', headers=headers, json=body)).status_code == 200
        assert (await client.post('/api/v1/admin/auth/login', json={'email':'developer@example.com', 'password':PASSWORD})).status_code == 200
