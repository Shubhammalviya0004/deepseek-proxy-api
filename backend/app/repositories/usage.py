from sqlalchemy import case, func, select, update

from app.models import ModelPricing, QuotaReservation, RequestLog, utcnow
from app.services.pricing import estimated_cost
from app.services.quota_service import lock_quotas


async def begin_request(sessions, **fields):
    async with sessions.begin() as session:
        session.add(RequestLog(**fields))


async def finish_request(sessions, request_id: str, *, reservation_owner=None, **fields):
    async with sessions.begin() as session:
        await lock_quotas(session)
        reservation = await session.get(QuotaReservation, request_id)
        if reservation and reservation.owner_id is not None:
            if (reservation_owner != reservation.owner_id or reservation.finished_at is not None
                    or reservation.lease_expires_at is None or reservation.lease_expires_at <= utcnow()):
                return
        elif reservation_owner is not None:
            return
        if fields.get("usage_status") == "complete" and fields.get("upstream_model"):
            row = await session.scalar(select(RequestLog).where(RequestLog.request_id == request_id, RequestLog.completion_status == "started"))
            if row is None:
                return
            pricing = await session.scalar(select(ModelPricing).where(
                ModelPricing.model == fields["upstream_model"], ModelPricing.effective_at <= row.requested_at
            ).order_by(ModelPricing.effective_at.desc()).limit(1))
            if pricing:
                amount = estimated_cost(fields, pricing)
                if amount is not None:
                    fields.update(pricing_id=pricing.id, estimated_cost=amount, cost_currency=pricing.currency)
        result = await session.execute(
            update(RequestLog)
            .where(RequestLog.request_id == request_id, RequestLog.completion_status == "started")
            .values(**fields)
        )
        if result.rowcount != 1:
            return
        reservation_result = await session.execute(update(QuotaReservation).where(
            QuotaReservation.request_id == request_id,
            QuotaReservation.finished_at.is_(None),
        ).values(finished_at=utcnow(), consumed_tokens=fields.get("total_tokens") if fields.get("usage_status") == "complete" else None))
        return reservation_result.rowcount == 1 and fields.get("usage_status") != "complete"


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
