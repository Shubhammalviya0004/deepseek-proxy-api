from sqlalchemy import case, func, select, update

from app.models import RequestLog


async def begin_request(sessions, **fields):
    async with sessions.begin() as session:
        session.add(RequestLog(**fields))


async def finish_request(sessions, request_id: str, **fields):
    async with sessions.begin() as session:
        await session.execute(
            update(RequestLog)
            .where(RequestLog.request_id == request_id)
            .values(**fields)
        )


async def statistics(sessions, user_id: int):
    success = (
        (RequestLog.completion_status == "completed")
        & (RequestLog.status_code >= 200)
        & (RequestLog.status_code < 300)
    )
    pending = RequestLog.completion_status == "started"
    async with sessions() as session:
        total, successful, in_progress = (
            await session.execute(
                select(
                    func.count(),
                    func.coalesce(func.sum(case((success, 1), else_=0)), 0),
                    func.coalesce(func.sum(case((pending, 1), else_=0)), 0),
                ).where(RequestLog.user_id == user_id)
            )
        ).one()
    return dict(
        total_requests=total,
        successful_requests=successful,
        failed_requests=total - successful - in_progress,
        pending_requests=in_progress,
    )
