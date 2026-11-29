from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.exceptions import invalid_key
from app.services.auth_service import AuthContext, authenticate

bearer = HTTPBearer(
    auto_error=False,
    description="Your opaque proxy key returned by login; no company key.",
)


async def current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
):
    if getattr(request.state, "auth", None):
        return request.state.auth
    if not credentials or credentials.scheme.lower() != "bearer":
        raise invalid_key()
    context = await authenticate(request.app, credentials.credentials)
    request.state.auth = context
    return context


Auth = Annotated[AuthContext, Depends(current_user)]


async def auth_limit(request: Request):
    # Direct connection address only; arbitrary forwarded client headers are not trusted.
    ip = request.client.host if request.client else "unknown"
    await request.app.state.limiter.check(
        f"auth:{ip}", request.app.state.settings.auth_rate_limit_per_minute
    )
