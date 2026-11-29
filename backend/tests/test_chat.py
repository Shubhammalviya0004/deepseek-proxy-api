import json

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.models import RequestLog
from tests.conftest import COMPANY_KEY, account, authorization


@pytest.mark.parametrize(
    "status,body",
    [
        (200, b' { "choices": [], "unicode": "\\u00e9" }\n'),
        (201, b'{"original":true}'),
        (401, b'{"error":{"message":"bad upstream key"}}'),
        (402, b'{"error":"balance"}'),
        (429, b'{"error":"too many"}'),
        (503, b"upstream unavailable"),
    ],
)
async def test_original_status_body_and_upstream_auth(app_factory, status, body):
    async def upstream(request):
        assert request.url == "https://api.deepseek.com/chat/completions"
        assert request.headers["authorization"] == "Bearer " + COMPANY_KEY
        assert json.loads(request.content)["messages"] == [
            {"role": "user", "content": "Hello"}
        ]
        return httpx.Response(
            status,
            content=body,
            headers={
                "content-type": "application/json",
                "retry-after": "5",
                "set-cookie": "unsafe=1",
            },
        )

    async with app_factory(upstream) as (_, client, calls):
        login = await account(client)
        response = await client.post(
            "/api/v1/chat/completions",
            headers=authorization(login["auth_key"]),
            json={"prompt": "Hello"},
        )
        assert response.status_code == status and response.content == body
        assert response.headers["x-response-origin"] == "deepseek"
        assert response.headers["retry-after"] == "5"
        assert "set-cookie" not in response.headers
        assert login["auth_key"] not in str(calls[0].headers)


async def test_conversation_model_and_parameters(app_factory):
    async with app_factory(deepseek_model="deepseek-v4-pro") as (_, client, calls):
        headers = authorization((await account(client))["auth_key"])
        messages = [
            {"role": "system", "content": "Be concise"},
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Hi"},
            {"role": "user", "content": "Continue"},
        ]
        response = await client.post(
            "/api/v1/chat/completions",
            headers=headers,
            json={
                "messages": messages,
                "max_tokens": 200,
                "temperature": 0.5,
                "top_p": 0.9,
                "stop": ["end"],
                "thinking": {"type": "disabled"},
            },
        )
        assert response.status_code == 200
        payload = json.loads(calls[0].content)
        assert payload["model"] == "deepseek-v4-pro"
        assert payload["messages"] == messages
        assert payload["max_tokens"] == 200


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"prompt": " "},
        {"messages": []},
        {"prompt": "x", "messages": [{"role": "user", "content": "x"}]},
        {"messages": [{"role": "invalid", "content": "x"}]},
        {"prompt": "x", "model": "obsolete-model"},
        {"prompt": "x", "base_url": "http://evil"},
        {"prompt": "x", "headers": {"authorization": "evil"}},
        {"prompt": "x", "temperature": 3},
        {"prompt": "x", "top_p": 0},
        {"prompt": "x", "stream_options": {"include_usage": True}},
        {"prompt": "x", "stop": [""]},
    ],
)
async def test_invalid_payload_is_logged_and_never_forwarded(app_factory, payload):
    async with app_factory() as (app, client, calls):
        headers = authorization((await account(client))["auth_key"])
        assert (
            await client.post("/api/v1/chat/completions", headers=headers, json=payload)
        ).status_code == 422
        assert not calls
        async with app.state.sessions() as session:
            record = await session.scalar(select(RequestLog))
            assert record.status_code == 422 and record.completion_status == "failed"


@pytest.mark.parametrize(
    "error,status",
    [
        (httpx.ConnectError("secret network detail"), 502),
        (httpx.ReadTimeout("secret timeout detail"), 504),
    ],
)
async def test_connection_and_timeout(app_factory, error, status):
    async def upstream(request):
        raise error

    async with app_factory(upstream) as (_, client, _):
        headers = authorization((await account(client))["auth_key"])
        response = await client.post(
            "/api/v1/chat/completions", headers=headers, json={"prompt": "Hello"}
        )
        assert response.status_code == status
        assert "secret" not in response.text


async def test_missing_credentials_and_max_messages(app_factory):
    async with app_factory(
        deepseek_api_key=SecretStr(""), max_messages_per_request=1
    ) as (_, client, calls):
        headers = authorization((await account(client))["auth_key"])
        assert (
            await client.post(
                "/api/v1/chat/completions", headers=headers, json={"prompt": "Hi"}
            )
        ).status_code == 503
        assert (
            await client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "messages": [
                        {"role": "user", "content": "Hi"},
                        {"role": "user", "content": "Hi"},
                    ]
                },
            )
        ).status_code == 422
        assert not calls
