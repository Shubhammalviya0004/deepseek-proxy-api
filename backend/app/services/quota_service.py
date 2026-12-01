"""Database-serialized request admission. UTC windows; unfinished slots fail closed."""
import json
import math
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING, localcontext

from sqlalchemy import func, select, update

from app.core.exceptions import ProxyError
from app.models import AdminAudit, LegacyQuotaUsage, ModelPricing, QuotaLock, QuotaPolicy, QuotaReservation, RequestLog, utcnow


def resolved_limits(settings, global_policy, user_policy):
    defaults = {"requests_per_minute": settings.rate_limit_per_minute,
                "concurrency": settings.max_concurrent_requests_per_user,
                "daily_requests": None, "monthly_requests": None,
                "daily_tokens": None, "monthly_tokens": None,
                "max_input_bytes": None, "max_output_tokens": None,
                "daily_spend": None, "monthly_spend": None}
    for policy in (global_policy, user_policy):
        if policy:
            for key in defaults:
                value = getattr(policy, key)
                if value is not None:
                    defaults[key] = value
    # The existing process-local abuse limiter remains an additional hard ceiling.
    defaults["requests_per_minute"] = min(defaults["requests_per_minute"], settings.rate_limit_per_minute)
    defaults["concurrency"] = min(defaults["concurrency"], settings.max_concurrent_requests_per_user)
    return defaults


def remaining_budget(limit, actual, reserved, unknown):
    if limit is None or unknown:
        return None
    with localcontext() as context:
        context.prec = 80
        return str(max(Decimal(0), Decimal(limit) - actual - reserved))


async def lock_quotas(session):
    result = await session.execute(update(QuotaLock).where(QuotaLock.id == 1).values(revision=QuotaLock.revision + 1))
    if result.rowcount != 1:
        raise ProxyError(503, "QUOTA_UNAVAILABLE", "Quota state unavailable; run database migrations.")


async def token_totals(session, user_id, since):
    rows = (await session.execute(select(QuotaReservation, RequestLog).join(
        RequestLog, RequestLog.request_id == QuotaReservation.request_id
    ).where(QuotaReservation.user_id == user_id, QuotaReservation.created_at >= since))).all()
    actual = reserved = 0
    unknown = False
    for reservation, log in rows:
        consumed = reservation.consumed_tokens
        if consumed is None and log.usage_status == "complete":
            consumed = log.total_tokens
        if consumed is not None:
            actual += consumed
        elif reservation.reserved_tokens is not None:
            reserved += reservation.reserved_tokens
        else:
            unknown = True
    legacy = (await session.scalars(select(RequestLog).join(LegacyQuotaUsage, LegacyQuotaUsage.request_id == RequestLog.request_id).where(RequestLog.user_id == user_id, RequestLog.requested_at >= since))).all()
    for log in legacy:
        if log.usage_status == "complete" and log.total_tokens is not None:
            actual += log.total_tokens
        else:
            unknown = True
    return actual, reserved, unknown


async def cost_totals(session, user_id, since):
    query = select(QuotaReservation, RequestLog).join(RequestLog, RequestLog.request_id == QuotaReservation.request_id).where(QuotaReservation.created_at >= since)
    if user_id is not None:
        query = query.where(QuotaReservation.user_id == user_id)
    rows = (await session.execute(query)).all()
    actual = Decimal(0)
    reserved = Decimal(0)
    unknown = False
    with localcontext() as context:
        context.prec = 80
        for reservation, log in rows:
            if log.estimated_cost is not None and log.cost_currency == "USD":
                actual += Decimal(log.estimated_cost)
            elif reservation.reserved_cost is not None and reservation.reserved_currency == "USD":
                reserved += Decimal(reservation.reserved_cost)
            else:
                unknown = True
        legacy_query = select(RequestLog).join(LegacyQuotaUsage, LegacyQuotaUsage.request_id == RequestLog.request_id).where(RequestLog.requested_at >= since)
        if user_id is not None:
            legacy_query = legacy_query.where(RequestLog.user_id == user_id)
        for log in (await session.scalars(legacy_query)).all():
            if log.estimated_cost is not None and log.cost_currency == "USD":
                actual += Decimal(log.estimated_cost)
            else:
                unknown = True
    return actual, reserved, unknown


async def reserve_request(sessions, settings, user_id, request_id, payload, owner_id):
    async with sessions.begin() as session:
        await lock_quotas(session)
        now = utcnow()
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        month = day.replace(day=1)
        next_month = month.replace(year=month.year + 1, month=1) if month.month == 12 else month.replace(month=month.month + 1)
        global_policy = await session.get(QuotaPolicy, 0)
        limits = resolved_limits(settings, global_policy, await session.get(QuotaPolicy, user_id))
        input_size = len(json.dumps(payload["messages"], ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        if limits["max_input_bytes"] is not None and input_size > limits["max_input_bytes"]:
            raise ProxyError(429, "QUOTA_EXCEEDED", "Maximum input size exceeded.")
        cap = limits["max_output_tokens"]
        spending_limited = any(limits[k] is not None for k in ("daily_spend", "monthly_spend")) or bool(global_policy and (global_policy.daily_spend is not None or global_policy.monthly_spend is not None))
        token_limited = limits["daily_tokens"] is not None or limits["monthly_tokens"] is not None or spending_limited
        if cap is not None:
            if payload.get("max_tokens") is not None and payload["max_tokens"] > cap:
                raise ProxyError(429, "QUOTA_EXCEEDED", "Maximum output token limit exceeded.")
            payload.setdefault("max_tokens", cap)
        elif token_limited:
            # Only alter omitted max_tokens when a token quota requires a reservation.
            payload.setdefault("max_tokens", 4096)
        estimate = input_size * 4 + 2048 + payload["max_tokens"] if payload.get("max_tokens") is not None else None
        price = await session.scalar(select(ModelPricing).where(ModelPricing.model == payload["model"], ModelPricing.effective_at <= now).order_by(ModelPricing.effective_at.desc()).limit(1))
        cost_estimate = None
        if price and price.currency == "USD" and price.cache_hit_price is not None and price.cache_miss_price is not None and estimate is not None:
            with localcontext() as context:
                context.prec = 80
                input_price = max(Decimal(v) for v in (price.input_price, price.cache_hit_price, price.cache_miss_price) if v is not None)
                cost_estimate = ((Decimal(estimate - payload["max_tokens"]) * input_price + Decimal(payload["max_tokens"]) * Decimal(price.output_price)) / Decimal(price.unit_tokens)).quantize(Decimal("1e-30"), rounding=ROUND_CEILING)
        if spending_limited and cost_estimate is None:
            raise ProxyError(503, "PRICING_UNAVAILABLE", "Complete USD input, output and cache pricing is required while spending limits are enabled.")
        base = QuotaReservation.user_id == user_id
        async def count(*conditions):
            return await session.scalar(select(func.count()).select_from(QuotaReservation).where(base, *conditions))
        active = await count(QuotaReservation.finished_at.is_(None))
        if limits["concurrency"] is not None and active >= limits["concurrency"]:
            raise ProxyError(429, "CONCURRENCY_LIMIT", "Too many active generations.", {"Retry-After": "1"})
        checks = [
            ("requests_per_minute", now - timedelta(seconds=60), 60),
            ("daily_requests", day, max(1, math.ceil((day + timedelta(days=1) - now).total_seconds()))),
            ("monthly_requests", month, max(1, math.ceil((next_month - now).total_seconds()))),
        ]
        for name, start, retry in checks:
            limit = limits[name]
            if limit is not None and await count(QuotaReservation.created_at >= start) >= limit:
                raise ProxyError(429, "QUOTA_EXCEEDED", f"{name.replace('_', ' ').capitalize()} limit reached.", {"Retry-After": str(retry)})
        for name, start, retry in (("daily_tokens", day, max(1, math.ceil((day + timedelta(days=1) - now).total_seconds()))),
                                   ("monthly_tokens", month, max(1, math.ceil((next_month - now).total_seconds())))):
            limit = limits[name]
            if limit is None:
                continue
            actual, reserved, unknown = await token_totals(session, user_id, start)
            if unknown:
                raise ProxyError(503, "QUOTA_UNAVAILABLE", "Previous usage is unknown; token quota cannot be safely checked.")
            if actual + reserved + estimate > limit:
                raise ProxyError(429, "QUOTA_EXCEEDED", f"{name.replace('_', ' ').capitalize()} limit reached.", {"Retry-After": str(retry)})
        if spending_limited:
            for name, start, retry in (("daily_spend", day, max(1, math.ceil((day + timedelta(days=1) - now).total_seconds()))),
                                       ("monthly_spend", month, max(1, math.ceil((next_month - now).total_seconds())))):
                global_limit = getattr(global_policy, name) if global_policy else None
                for scope, limit in ((user_id, limits[name]), (None, global_limit)):
                    if limit is None:
                        continue
                    actual_cost, reserved_cost, unknown = await cost_totals(session, scope, start)
                    if unknown:
                        raise ProxyError(503, "QUOTA_UNAVAILABLE", "Previous spending is unknown; budget cannot be safely checked.")
                    with localcontext() as context:
                        context.prec = 80
                        if actual_cost + reserved_cost + cost_estimate > Decimal(limit):
                            raise ProxyError(429, "QUOTA_EXCEEDED", f"{name.replace('_', ' ').capitalize()} limit reached.", {"Retry-After": str(retry)})
        session.add(QuotaReservation(request_id=request_id, user_id=user_id, created_at=now, reserved_tokens=estimate,
                                     reserved_cost=format(cost_estimate, "f") if cost_estimate is not None else None,
                                     reserved_currency="USD" if cost_estimate is not None else None,
                                     owner_id=owner_id, heartbeat_at=now,
                                     lease_expires_at=now + timedelta(seconds=settings.reservation_lease_seconds)))


async def renew_reservation(sessions, request_id, owner_id, lease_seconds):
    async with sessions.begin() as session:
        await lock_quotas(session)
        now = utcnow()
        result = await session.execute(update(QuotaReservation).where(
            QuotaReservation.request_id == request_id, QuotaReservation.owner_id == owner_id,
            QuotaReservation.finished_at.is_(None), QuotaReservation.lease_expires_at > now,
        ).values(heartbeat_at=now, lease_expires_at=now + timedelta(seconds=lease_seconds)))
        return result.rowcount == 1


async def recover_expired_reservations(sessions, batch_size=100):
    """Fence expired owners and release only local concurrency; keep uncertain budgets."""
    async with sessions.begin() as session:
        await lock_quotas(session)
        now = utcnow()
        rows = (await session.scalars(select(QuotaReservation).where(
            QuotaReservation.owner_id.is_not(None), QuotaReservation.finished_at.is_(None),
            QuotaReservation.lease_expires_at <= now,
        ).order_by(QuotaReservation.lease_expires_at).limit(batch_size))).all()
        for row in rows:
            row.finished_at = row.recovered_at = now
            await session.execute(update(RequestLog).where(RequestLog.request_id == row.request_id,
                RequestLog.completion_status == "started").values(completion_status="interrupted", usage_status="unavailable"))
            session.add(AdminAudit(admin_id=None, action="reservation_recovered", target_id=row.user_id,
                                   previous_state="leased", updated_state="recovered; usage uncertain",
                                   reason=f"Expired reservation {row.request_id}", result="success"))
        return len(rows)


async def limits_and_usage(sessions, settings, user_id):
    now = utcnow()
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month = day.replace(day=1)
    next_month = month.replace(year=month.year + 1, month=1) if month.month == 12 else month.replace(month=month.month + 1)
    async with sessions() as session:
        limits = resolved_limits(settings, await session.get(QuotaPolicy, 0), await session.get(QuotaPolicy, user_id))
        async def count(*conditions):
            return await session.scalar(select(func.count()).select_from(QuotaReservation).where(QuotaReservation.user_id == user_id, *conditions))
        daily_actual, daily_reserved, daily_unknown = await token_totals(session, user_id, day)
        monthly_actual, monthly_reserved, monthly_unknown = await token_totals(session, user_id, month)
        daily_cost, daily_cost_reserved, daily_cost_unknown = await cost_totals(session, user_id, day)
        monthly_cost, monthly_cost_reserved, monthly_cost_unknown = await cost_totals(session, user_id, month)
        daily_requests = await count(QuotaReservation.created_at >= day)
        monthly_requests = await count(QuotaReservation.created_at >= month)
        return {"limits": limits, "usage": {
            "requests_last_minute": await count(QuotaReservation.created_at >= now - timedelta(seconds=60)),
            "active_requests": await count(QuotaReservation.finished_at.is_(None)),
            "daily_requests": daily_requests,
            "daily_requests_remaining": max(0, limits["daily_requests"] - daily_requests) if limits["daily_requests"] is not None else None,
            "monthly_requests": monthly_requests,
            "monthly_requests_remaining": max(0, limits["monthly_requests"] - monthly_requests) if limits["monthly_requests"] is not None else None,
            "daily_tokens_actual": daily_actual, "daily_tokens_reserved": daily_reserved,
            "daily_tokens_unknown": daily_unknown,
            "daily_tokens_remaining": max(0, limits["daily_tokens"] - daily_actual - daily_reserved) if limits["daily_tokens"] is not None and not daily_unknown else None,
            "monthly_tokens_actual": monthly_actual, "monthly_tokens_reserved": monthly_reserved,
            "monthly_tokens_unknown": monthly_unknown,
            "monthly_tokens_remaining": max(0, limits["monthly_tokens"] - monthly_actual - monthly_reserved) if limits["monthly_tokens"] is not None and not monthly_unknown else None,
            "daily_cost_actual": str(daily_cost), "daily_cost_reserved": str(daily_cost_reserved), "daily_cost_unknown": daily_cost_unknown,
            "daily_cost_remaining": remaining_budget(limits["daily_spend"], daily_cost, daily_cost_reserved, daily_cost_unknown),
            "monthly_cost_actual": str(monthly_cost), "monthly_cost_reserved": str(monthly_cost_reserved), "monthly_cost_unknown": monthly_cost_unknown,
            "monthly_cost_remaining": remaining_budget(limits["monthly_spend"], monthly_cost, monthly_cost_reserved, monthly_cost_unknown),
            "cost_currency": "USD"},
            "daily_reset_at": day + timedelta(days=1), "monthly_reset_at": next_month, "timezone": "UTC"}
