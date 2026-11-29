from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.schemas import Health

router = APIRouter(tags=["Health"])


@router.get(
    "/health",
    response_model=Health,
    summary="Check database connectivity",
    description="Runs SELECT 1. Never contacts DeepSeek or consumes credits.",
    responses={503: {"model": Health}},
)
async def health(request: Request):
    try:
        async with request.app.state.sessions() as session:
            await session.execute(text("SELECT 1"))
        return {"status": "healthy", "database": "connected"}
    except Exception:
        return JSONResponse(
            {"status": "unhealthy", "database": "unavailable"}, status_code=503
        )
