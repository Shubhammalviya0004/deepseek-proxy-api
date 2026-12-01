import asyncio
import time

import httpx
import pytest
import uvicorn
from sqlalchemy import select

from app.models import RequestLog
from tests.conftest import COMPANY_KEY, account, authorization

SSE = [
    b": keep-alive\r\n\r\n",
    b'data: {"choices":[{"delta":{"content":"Hello"}}]}\n\n',
    b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n',
]


class FakeStream(httpx.AsyncByteStream):
    def __init__(self, chunks=None, error=None, delay=0):
        self.chunks = chunks if chunks is not None else SSE
        self.error = error
        self.delay = delay
        self.closed = False

    async def __aiter__(self):
        for chunk in self.chunks:
            if self.delay:
                await asyncio.sleep(self.delay)
            yield chunk
        if self.error:
            raise self.error

    async def aclose(self):
        self.closed = True


@pytest.mark.parametrize(
    "mode", ["complete", "missing_marker", "broken", "timeout", "secret"]
)
async def test_stream_preservation_completion_and_cleanup(app_factory, mode):
    chunks = SSE if mode == "complete" else SSE[:2]
    if mode == "secret":
        chunks = [
            b"data: " + COMPANY_KEY[:10].encode(),
            COMPANY_KEY[10:].encode() + b"\n\n",
        ]
    error = (
        httpx.ReadTimeout("sensitive timeout")
        if mode == "timeout"
        else httpx.ReadError("sensitive failure")
        if mode == "broken"
        else None
    )
    stream = FakeStream(chunks, error)

    async def upstream(request):
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=stream
        )

    async with app_factory(upstream) as (app, client, _):
        response = await client.post(
            "/api/v1/chat/completions",
            headers=authorization((await account(client))["auth_key"]),
            json={"prompt": "Hello", "stream": True},
        )
        assert response.status_code == 200
        assert response.headers["x-accel-buffering"] == "no"
        assert "content-length" not in response.headers
        assert stream.closed
        assert not app.state.limiter.active
        if mode != "secret":
            assert response.content == b"".join(chunks)
        else:
            assert COMPANY_KEY not in response.text
        async with app.state.sessions() as session:
            log = await session.scalar(select(RequestLog))
            assert log.is_streaming
            assert log.completion_status == (
                "completed" if mode == "complete" else "interrupted"
            )


async def test_stream_upstream_failure_before_headers(app_factory):
    async def upstream(request):
        return httpx.Response(
            402,
            content=b'{"error":"insufficient balance"}',
            headers={"content-type": "application/json"},
        )

    async with app_factory(upstream) as (_, client, _):
        response = await client.post(
            "/api/v1/chat/completions",
            headers=authorization((await account(client))["auth_key"]),
            json={"prompt": "Hello", "stream": True},
        )
        assert response.status_code == 402
        assert response.content == b'{"error":"insufficient balance"}'


@pytest.mark.parametrize("cancel", [False, True])
async def test_real_socket_progressive_delivery_and_disconnect(app_factory, cancel):
    # ASGITransport buffers responses; a real Uvicorn loopback socket proves progression and disconnect cleanup.
    import socket

    stream = FakeStream(SSE if not cancel else SSE[:2] * 100, delay=0.15)

    async def upstream(request):
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=stream
        )

    async with app_factory(upstream) as (app, client, _):
        headers = authorization((await account(client))["auth_key"])
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            lifespan="off",
            log_level="critical",
            access_log=False,
        )
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            for _ in range(100):
                if server.started:
                    break
                await asyncio.sleep(0.02)
            assert server.started
            async with httpx.AsyncClient(trust_env=False) as real_client:
                start = time.monotonic()
                async with real_client.stream(
                    "POST",
                    f"http://127.0.0.1:{port}/api/v1/chat/completions",
                    headers=headers,
                    json={"prompt": "Hello", "stream": True},
                ) as response:
                    assert response.status_code == 200
                    chunks = []
                    first = None
                    async for chunk in response.aiter_bytes():
                        first = first or time.monotonic()
                        chunks.append(chunk)
                        if cancel:
                            break
                if not cancel:
                    assert b"".join(chunks) == b"".join(SSE)
                    assert first - start < 0.40
                    assert time.monotonic() - first >= 0.20
            for _ in range(100):
                if stream.closed and not app.state.limiter.active:
                    break
                await asyncio.sleep(0.02)
            assert stream.closed
            assert not app.state.limiter.active
            # Stream closure precedes the middleware's separate DB transaction.
            # Wait for its persisted final state rather than racing that transaction.
            for _ in range(100):
                async with app.state.sessions() as session:
                    record = await session.scalar(select(RequestLog))
                    if record.completion_status != "started":
                        break
                await asyncio.sleep(0.02)
            async with app.state.sessions() as session:
                record = await session.scalar(select(RequestLog))
                assert record.completion_status == (
                    "cancelled" if cancel else "completed"
                )
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, timeout=5)
            sock.close()


async def test_real_socket_disconnect_before_upstream_headers(app_factory):
    import socket

    entered, stopped = asyncio.Event(), asyncio.Event()

    async def upstream(request):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    async with app_factory(upstream) as (app, client, _):
        headers = authorization((await account(client))["auth_key"])
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(app, lifespan="off", log_level="critical", access_log=False)
        )
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            for _ in range(100):
                if server.started:
                    break
                await asyncio.sleep(0.02)
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            body = b'{"prompt":"Hello","stream":true}'
            writer.write(
                (
                    f"POST /api/v1/chat/completions HTTP/1.1\r\nHost: localhost\r\nAuthorization: {headers['Authorization']}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
                ).encode()
                + body
            )
            await writer.drain()
            await asyncio.wait_for(entered.wait(), 3)
            writer.close()
            await writer.wait_closed()
            await asyncio.wait_for(stopped.wait(), 3)
            for _ in range(100):
                if not app.state.limiter.active:
                    break
                await asyncio.sleep(0.02)
            assert not app.state.limiter.active
            for _ in range(100):
                async with app.state.sessions() as session:
                    record = await session.scalar(select(RequestLog))
                    if record.completion_status != "started":
                        break
                await asyncio.sleep(0.02)
            assert record.completion_status == "cancelled"
            assert record.status_code == 499
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, 5)
            sock.close()
