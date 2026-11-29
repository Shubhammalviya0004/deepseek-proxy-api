from fastapi import APIRouter, Request

from app.dependencies import Auth
from app.repositories.usage import statistics
from app.schemas import ErrorResponse, Profile

router = APIRouter(prefix="/api/v1/users", tags=["Users"])


@router.get(
    "/me",
    response_model=Profile,
    summary="Read your profile and request usage",
    description="Usage is counted across all historical keys. Rejections, failures and interrupted streams count as failed; active requests count as pending.",
    responses={401: {"model": ErrorResponse}},
)
async def profile(request: Request, auth: Auth):
    return {
        "id": auth.user.id,
        "username": auth.user.username,
        "email": auth.user.email,
        "created_at": auth.user.created_at,
        "key_prefix": auth.key.key_prefix,
        "key_expires_at": auth.key.expires_at,
        **await statistics(request.app.state.sessions, auth.user.id),
    }
