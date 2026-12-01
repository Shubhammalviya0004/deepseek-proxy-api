from tests.conftest import PASSWORD, account, authorization


async def test_personal_history_and_model_permissions_are_isolated(app_factory):
    async with app_factory() as (_, client, _):
        first = (await account(client, "firstuser"))["auth_key"]
        second = (await account(client, "seconduser"))["auth_key"]
        first_headers, second_headers = authorization(first), authorization(second)
        assert (await client.post("/api/v1/chat/completions", headers=first_headers, json={"prompt": "one"})).status_code == 200
        history_one = (await client.get("/api/v1/users/me/requests", headers=first_headers)).json()
        history_two = (await client.get("/api/v1/users/me/requests", headers=second_headers)).json()
        assert history_one["total"] == 1 and history_two["total"] == 0
        assert history_one["items"][0]["usage_status"] == "unavailable"
        user_id = (await client.get("/api/v1/users/me", headers=first_headers)).json()["id"]
        admin = (await client.post("/api/v1/admin/auth/login", json={"email": "fixture-admin@example.com", "password": PASSWORD})).json()["access_token"]
        assert (await client.patch(f"/api/v1/admin/users/{user_id}/models/deepseek-flash", headers=authorization(admin), json={"allowed": False})).status_code == 200
        own = (await client.get("/api/v1/users/me/models", headers=first_headers)).json()
        other = (await client.get("/api/v1/users/me/models", headers=second_headers)).json()
        assert next(m for m in own if m["model"] == "deepseek-flash")["allowed"] is False
        assert next(m for m in other if m["model"] == "deepseek-flash")["allowed"] is True
