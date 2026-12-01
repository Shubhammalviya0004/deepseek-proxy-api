import asyncio
import logging
import time
import uuid

import anyio
from fastapi import Request
from fastapi.responses import JSONResponse

from app.core.exceptions import ProxyError, invalid_key
from app.repositories.usage import begin_request, finish_request
from app.services.auth_service import authenticate
from app.services.usage_observer import usage_status
from app.services.alerts import observe_request_alerts, record_alert

logger = logging.getLogger("proxy")
CHAT_PATH = "/api/v1/chat/completions"


def error_response(error: ProxyError, request_id: str):
    return JSONResponse(
        {
            "error": {
                "code": error.code,
                "message": error.message,
                "request_id": request_id,
            }
        },
        status_code=error.status,
        headers={
            **error.headers,
            "X-Response-Origin": "proxy",
            "Cache-Control": "no-store",
        },
    )


class RequestMiddleware:
    """Pure ASGI middleware; does not buffer response streams or capture body in logs."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        state = scope.setdefault("state", {})
        state["request_id"] = "req_" + uuid.uuid4().hex
        request = Request(scope, receive)
        application = scope["app"]
        start = time.monotonic()
        status = 500
        response_started = False
        logged = False

        async def metadata_send(message):
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                status = message["status"]
                response_started = True
                message["headers"] += [
                    (b"x-request-id", state["request_id"].encode()),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                ]
            await send(message)

        try:
            # Authenticate chat before parsing/body validation, so rejected authenticated
            # requests (including 413/422) have one authoritative usage record.
            if scope["path"] == CHAT_PATH and scope["method"] == "POST":
                scheme, _, raw = request.headers.get("authorization", "").partition(" ")
                if scheme.lower() != "bearer" or not raw:
                    raise invalid_key()
                auth = await authenticate(application, raw)
                state["auth"] = auth
                state["raw_key"] = raw
                await begin_request(
                    application.state.sessions,
                    request_id=state["request_id"],
                    user_id=auth.user.id,
                    api_key_id=auth.key.id,
                    endpoint=CHAT_PATH,
                )
                logged = True
                await application.state.limiter.check(
                    f"chat:{auth.user.id}",
                    application.state.settings.rate_limit_per_minute,
                )

            # Bound request memory even for chunked bodies with no Content-Length.
            chunks = []
            size = 0
            while True:
                event = await receive()
                if event["type"] == "http.disconnect":
                    state["completion_status"] = "cancelled"
                    return
                size += len(event.get("body", b""))
                if size > application.state.settings.max_request_body_bytes:
                    raise ProxyError(
                        413,
                        "REQUEST_TOO_LARGE",
                        "The request body exceeds the configured limit.",
                    )
                chunks.append(event.get("body", b""))
                if not event.get("more_body", False):
                    break
            buffered = b"".join(chunks)
            delivered = False

            async def bounded_receive():
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {
                        "type": "http.request",
                        "body": buffered,
                        "more_body": False,
                    }
                return await receive()

            await self.app(scope, bounded_receive, metadata_send)
        except ProxyError as error:
            await error_response(error, state["request_id"])(
                scope, receive, metadata_send
            )
        except asyncio.CancelledError:
            state["completion_status"] = "cancelled"
            raise
        except Exception:
            # Do not let server traceback logging expose SQL parameter values or input.
            logger.error("request_failed", extra={"request_id": state["request_id"]})
            if not response_started:
                await error_response(
                    ProxyError(500, "INTERNAL_ERROR", "An internal error occurred."),
                    state["request_id"],
                )(scope, receive, metadata_send)
            else:
                state["completion_status"] = "interrupted"
        finally:
            if logged:
                completion = state.get("completion_status") or (
                    "rate_limited"
                    if status == 429
                    else "completed"
                    if 200 <= status < 300
                    else "failed"
                )
                fields = dict(
                    status_code=status,
                    duration_ms=round((time.monotonic() - start) * 1000),
                    is_streaming=state.get("is_streaming", False),
                    completion_status=completion,
                    requested_model=state.get("requested_model"),
                    **state.get("usage_metadata", {}),
                    usage_status=usage_status(state.get("usage_metadata", {}), state.get("usage_completed", False)),
                )
                with anyio.CancelScope(shield=True):
                    try:
                        heartbeat = state.get("reservation_heartbeat")
                        if heartbeat:
                            heartbeat.cancel()
                            await asyncio.gather(heartbeat, return_exceptions=True)
                        usage_unavailable = await finish_request(
                            application.state.sessions, state["request_id"], reservation_owner=state.get("reservation_owner"), **fields
                        )
                        if usage_unavailable:
                            await record_alert(application.state.sessions, "usage_reconciliation_required", "warning", "Provider usage is incomplete or unavailable; retained reservations may require reconciliation.")
                    except Exception:
                        logger.error(
                            "usage_persistence_failed",
                            extra={"request_id": state["request_id"]},
                        )
                    if status == 429:
                        await record_alert(application.state.sessions, "request_rate_or_quota_rejected", "warning", "A chat request exceeded a rate or request quota.")
                    await observe_request_alerts(application.state.sessions, application.state.settings, state["auth"].user.id, status)
                logger.info(
                    "chat_request_finished",
                    extra={
                        "request_id": state["request_id"],
                        "user_id": state["auth"].user.id,
                        "api_key_id": state["auth"].key.id,
                        **fields,
                    },
                )
            state.pop("raw_key", None)
