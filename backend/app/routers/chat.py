import asyncio

import anyio
import httpx
from fastapi import APIRouter, Request
from fastapi.responses import Response, StreamingResponse

from app.core.exceptions import ProxyError
from app.dependencies import Auth
from app.schemas import ChatRequest, ErrorResponse
from app.services.deepseek_service import (
    SecretLeak,
    guarded_bytes,
    open_upstream,
    safe_headers,
    until_disconnect,
)
from app.services.usage_observer import SSEUsageObserver, parse_json_metadata
from app.services.model_policy import enforce_model_policy
from app.services.quota_service import renew_reservation, reserve_request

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
            for code in (401, 403, 413, 422, 429, 502, 503, 504)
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
    request.state.requested_model = payload["model"]
    await enforce_model_policy(request.app.state.sessions, auth.user.id, payload)
    owner_id = request.app.state.reservation_worker_id
    await reserve_request(request.app.state.sessions, settings, auth.user.id, request.state.request_id, payload, owner_id)
    request.state.reservation_owner = owner_id
    parent_task = asyncio.current_task()

    async def heartbeat():
        try:
            while True:
                await asyncio.sleep(settings.reservation_heartbeat_seconds)
                if not await renew_reservation(request.app.state.sessions, request.state.request_id, owner_id, settings.reservation_lease_seconds):
                    parent_task.cancel()
                    return
        except asyncio.CancelledError:
            raise
        except Exception:
            # On a database partition this worker must stop, rather than operate unfenced.
            parent_task.cancel()

    request.state.reservation_heartbeat = asyncio.create_task(heartbeat())

    async def check_lease():
        if not await renew_reservation(request.app.state.sessions, request.state.request_id, owner_id, settings.reservation_lease_seconds):
            raise ProxyError(503, "RESERVATION_EXPIRED", "Request ownership expired.")

    await check_lease()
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
            await check_lease()
            if upstream.is_success:
                request.state.usage_metadata = parse_json_metadata(body)
                request.state.usage_completed = True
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
        headers["content-type"] = "text/event-stream"

        observer = SSEUsageObserver()
        request.state.usage_metadata = observer.metadata

        async def stream():
            try:
                async for chunk in guarded_bytes(upstream.aiter_bytes(), protected):
                    await check_lease()
                    observer.feed(chunk)
                    yield chunk
                request.state.completion_status = (
                    "completed" if observer.done else "interrupted"
                )
                request.state.usage_completed = observer.done
            except asyncio.CancelledError:
                request.state.completion_status = "cancelled"
                raise
            except (httpx.HTTPError, SecretLeak, ProxyError):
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
