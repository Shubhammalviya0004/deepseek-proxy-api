import asyncio

import anyio
import httpx
from fastapi import APIRouter, Request
from fastapi.responses import Response, StreamingResponse

from app.core.exceptions import ProxyError
from app.dependencies import Auth
from app.schemas import ChatRequest, ErrorResponse
from app.services.deepseek_service import (
    CompletionMarker,
    SecretLeak,
    guarded_bytes,
    open_upstream,
    safe_headers,
    until_disconnect,
)

router = APIRouter(prefix="/api/v1/chat", tags=["Chat"])


@router.post(
    "/completions",
    response_class=Response,
    summary="Proxy a DeepSeek chat completion",
    description="Provide exactly one of prompt or messages. Upstream status and body pass through unchanged, except credential leaks are blocked. No automatic retries. SSE is forwarded progressively; Swagger may buffer it. Supported subset: text conversations and documented sampling/thinking controls; tools, images and beta features are not enabled.",
    responses={
        200: {
            "description": "Original DeepSeek JSON or unchanged SSE events",
            "content": {
                "application/json": {
                    "schema": {"type": "object"},
                    "example": {
                        "choices": [
                            {"message": {"role": "assistant", "content": "Hello"}}
                        ]
                    },
                },
                "text/event-stream": {
                    "schema": {"type": "string"},
                    "example": 'data: {"choices":[{"delta":{"content":"Hello"}}]}\n\ndata: [DONE]\n\n',
                },
            },
        },
        **{
            code: {"model": ErrorResponse}
            for code in (401, 413, 422, 429, 502, 503, 504)
        },
        402: {"description": "Original DeepSeek insufficient balance response"},
        500: {"description": "Upstream server error or sanitized proxy error"},
    },
)
async def completions(data: ChatRequest, request: Request, auth: Auth):
    settings = request.app.state.settings
    request.state.is_streaming = data.stream
    payload = data.upstream_payload(
        settings.deepseek_model, settings.max_messages_per_request
    )
    slot = request.app.state.limiter.slot(
        auth.user.id, settings.max_concurrent_requests_per_user
    )
    await slot.__aenter__()
    upstream = None
    handed_off = False
    protected = [
        settings.deepseek_api_key.get_secret_value().encode(),
        request.state.raw_key.encode(),
    ]
    try:
        upstream = await until_disconnect(request, open_upstream(request.app, payload))
        headers = safe_headers(upstream, protected)
        if not data.stream or not upstream.is_success:
            # Non-stream responses are intentionally buffered to preserve body and status.
            async def read_body():
                return b"".join(
                    [
                        chunk
                        async for chunk in guarded_bytes(
                            upstream.aiter_bytes(), protected
                        )
                    ]
                )

            body = await until_disconnect(request, read_body())
            request.state.completion_status = (
                "completed" if upstream.is_success else "failed"
            )
            return Response(
                content=body, status_code=upstream.status_code, headers=headers
            )

        if "text/event-stream" not in upstream.headers.get("content-type", ""):
            raise ProxyError(
                502,
                "INVALID_UPSTREAM_STREAM",
                "DeepSeek returned an unexpected streaming format.",
            )
        headers.update(
            {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}
        )
        headers["Content-Type"] = "text/event-stream"

        async def stream():
            marker = CompletionMarker()
            try:
                async for chunk in guarded_bytes(upstream.aiter_bytes(), protected):
                    marker.feed(chunk)
                    yield chunk
                request.state.completion_status = (
                    "completed" if marker.done else "interrupted"
                )
            except asyncio.CancelledError:
                request.state.completion_status = "cancelled"
                raise
            except (httpx.HTTPError, SecretLeak):
                # Headers already sent: end the original stream without invented events.
                request.state.completion_status = "interrupted"
            finally:
                with anyio.CancelScope(shield=True):
                    await upstream.aclose()
                    await slot.__aexit__(None, None, None)

        handed_off = True
        return StreamingResponse(
            stream(), status_code=upstream.status_code, headers=headers
        )
    except SecretLeak:
        raise ProxyError(
            502,
            "UNSAFE_UPSTREAM_RESPONSE",
            "The upstream response was blocked for credential safety.",
        ) from None
    except httpx.TimeoutException:
        raise ProxyError(
            504, "UPSTREAM_TIMEOUT", "DeepSeek did not respond in time."
        ) from None
    except httpx.HTTPError:
        raise ProxyError(
            502, "UPSTREAM_UNAVAILABLE", "The DeepSeek connection was interrupted."
        ) from None
    finally:
        if not handed_off:
            with anyio.CancelScope(shield=True):
                if upstream is not None:
                    await upstream.aclose()
                await slot.__aexit__(None, None, None)
