from fastapi import APIRouter, Query, Request
from sqlalchemy import func, select

from app.core.config import VERIFIED_MODELS
from app.dependencies import Auth
from app.models import ModelPolicy, RequestLog, UserModelPolicy
from app.repositories.usage import statistics
from app.schemas import ErrorResponse, Profile
from app.services.quota_service import limits_and_usage

router = APIRouter(prefix="/api/v1/users", tags=["Users"])


@router.get("/me/requests")
async def my_requests(request: Request, auth: Auth, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
    async with request.app.state.sessions() as session:
        where = RequestLog.user_id == auth.user.id
        total = await session.scalar(select(func.count()).select_from(RequestLog).where(where))
        rows = (await session.scalars(select(RequestLog).where(where).order_by(RequestLog.id.desc()).offset((page - 1) * page_size).limit(page_size))).all()
        return {"total": total, "page": page, "page_size": page_size, "items": [
            {"request_id": row.request_id, "requested_at": row.requested_at, "status_code": row.status_code,
             "completion_status": row.completion_status, "requested_model": row.requested_model,
             "upstream_model": row.upstream_model, "is_streaming": row.is_streaming,
             "prompt_tokens": row.prompt_tokens, "completion_tokens": row.completion_tokens,
             "total_tokens": row.total_tokens, "usage_status": row.usage_status,
             "estimated_cost": row.estimated_cost, "cost_currency": row.cost_currency}
            for row in rows]}


@router.get("/me/models")
async def my_models(request: Request, auth: Auth):
    async with request.app.state.sessions() as session:
        policies = {p.model: p for p in (await session.scalars(select(ModelPolicy))).all()}
        permissions = {p.model: p for p in (await session.scalars(select(UserModelPolicy).where(UserModelPolicy.user_id == auth.user.id))).all()}
        return [{"model": model, "allowed": (policies[model].enabled if model in policies else True) and (permissions[model].allowed if model in permissions else True),
                 "max_output_tokens": policies[model].max_output_tokens if model in policies else None,
                 "is_configured_default": model == request.app.state.settings.deepseek_model}
                for model in VERIFIED_MODELS]


@router.get("/me/limits")
async def my_limits(request: Request, auth: Auth):
    return await limits_and_usage(request.app.state.sessions, request.app.state.settings, auth.user.id)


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
