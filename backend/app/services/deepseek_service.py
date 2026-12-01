import asyncio
from collections.abc import AsyncIterator

import anyio
import httpx

from app.core.exceptions import ProxyError
from app.services.alerts import record_alert


class SecretLeak(Exception):
    pass


async def until_disconnect(request, operation):
    """Cancel upstream work even if a client leaves before response headers arrive.

    Called only after the incoming JSON body is consumed, and never while
    StreamingResponse owns the receive channel.
    """

    async def disconnected():
        while True:
            if (await request.receive())["type"] == "http.disconnect":
                return

    job = asyncio.create_task(operation)
    watcher = asyncio.create_task(disconnected())
    delivered = False
    try:
        done, _ = await asyncio.wait(
            (job, watcher), return_when=asyncio.FIRST_COMPLETED
        )
        if job in done:
            result = await job
            delivered = True
            return result
        request.state.completion_status = "cancelled"
        raise ProxyError(499, "CLIENT_DISCONNECTED", "The client disconnected.")
    finally:
        watcher.cancel()
        if not job.done():
            job.cancel()
        with anyio.CancelScope(shield=True):
            results = await asyncio.gather(job, watcher, return_exceptions=True)
            if not delivered and isinstance(results[0], httpx.Response):
                await results[0].aclose()


async def guarded_bytes(
    chunks: AsyncIterator[bytes], secrets: list[bytes]
) -> AsyncIterator[bytes]:
    """Keep only a secret-length suffix; detect credentials split across network chunks.

    Safe bytes are forwarded unchanged. A detected secret terminates the response rather
    than rewriting upstream content. Escaped JSON and URL encodings are included by caller.
    """
    import json
    from urllib.parse import quote

    patterns = []
    for secret in secrets:
        if secret:
            patterns.extend(
                [
                    secret,
                    json.dumps(secret.decode())[1:-1].encode(),
                    quote(secret.decode(), safe="").encode(),
                ]
            )
    pending = b""
    async for chunk in chunks:
        pending += chunk
        if any(secret in pending for secret in patterns):
            raise SecretLeak()
        # Retain only bytes that could actually be the start of a secret.
        # Normal short SSE deltas therefore appear immediately.
        keep = 0
        for pattern in patterns:
            for length in range(min(len(pattern) - 1, len(pending)), keep, -1):
                if pending.endswith(pattern[:length]):
                    keep = length
                    break
        safe = pending[:-keep] if keep else pending
        if safe:
            yield safe
        pending = pending[-keep:] if keep else b""
    if pending:
        yield pending


async def open_upstream(app, payload: dict) -> httpx.Response:
    settings = app.state.settings
    company_key = settings.deepseek_api_key.get_secret_value()
    if not company_key:
        await record_alert(app.state.sessions, "deepseek_not_configured", "warning", "DeepSeek credentials are not configured.")
        raise ProxyError(
            503,
            "DEEPSEEK_NOT_CONFIGURED",
            "Configure the backend DEEPSEEK_API_KEY to enable chat.",
        )
    request = app.state.http.build_request(
        "POST",
        settings.deepseek_base_url + "/chat/completions",
        headers={
            "Authorization": f"Bearer {company_key}",
            "Content-Type": "application/json",
            "Accept-Encoding": "identity",
        },
        json=payload,
    )
    try:
        response = await app.state.http.send(request, stream=True)
        if response.status_code == 401:
            await record_alert(app.state.sessions, "deepseek_auth_failure", "critical", "DeepSeek rejected the configured credentials.")
        return response
    except httpx.TimeoutException:
        raise ProxyError(
            504, "UPSTREAM_TIMEOUT", "DeepSeek did not respond in time."
        ) from None
    except httpx.HTTPError:
        raise ProxyError(
            502, "UPSTREAM_UNAVAILABLE", "Could not connect to DeepSeek."
        ) from None


def safe_headers(upstream, protected: list[bytes]) -> dict:
    # Do not trust upstream cookies, redirects, cache controls, auth challenges or arbitrary headers.
    headers = {}
    for name in ("content-type", "retry-after"):
        value = upstream.headers.get(name)
        if value and not any(
            secret.decode() in value for secret in protected if secret
        ):
            headers[name] = value
    headers["X-Response-Origin"] = "deepseek"
    headers["Cache-Control"] = "no-store"
    return headers


class CompletionMarker:
    """Bounded SSE line observer; pass-through bytes are never reconstructed."""

    def __init__(self):
        self.pending = b""
        self.done = False

    def feed(self, chunk: bytes):
        self.pending += chunk
        while b"\n" in self.pending:
            line, self.pending = self.pending.split(b"\n", 1)
            if line.rstrip(b"\r") == b"data: [DONE]":
                self.done = True
        # No need to retain complete model output or malformed very long lines.
        self.pending = self.pending[-64:]
