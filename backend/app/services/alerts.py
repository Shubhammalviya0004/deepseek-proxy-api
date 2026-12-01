"""Best-effort, sanitized and deduplicated operational alerts."""
import logging
from datetime import timedelta
from decimal import Decimal, localcontext
from sqlalchemy import func, select
from app.models import Alert, QuotaPolicy, RequestLog, utcnow
from app.services.quota_service import limits_and_usage, lock_quotas

logger = logging.getLogger("proxy")


async def record_alert(sessions, category, severity, message):
    try:
        async with sessions.begin() as session:
            await lock_quotas(session)
            key = "system:" + category
            alert = await session.scalar(select(Alert).where(Alert.dedup_key == key))
            if alert is None:
                session.add(Alert(dedup_key=key, category=category, severity=severity, status="open", message=message))
            else:
                alert.last_occurred_at = utcnow()
                alert.occurrence_count += 1
                if alert.status == "resolved":
                    alert.status = "open"
                    alert.resolved_at = None
                    alert.acknowledged_at = None
                    alert.admin_id = None
    except Exception:
        logger.error("alert_persistence_failed")


async def observe_request_alerts(sessions, settings, user_id, status_code):
    """Windowed counts use persisted request metadata and never include payloads."""
    try:
        async with sessions() as session:
            since = utcnow() - timedelta(minutes=15)
            base = (RequestLog.requested_at >= since, RequestLog.completion_status != "started")
            signal = []
            if status_code >= 500:
                count = await session.scalar(select(func.count()).select_from(RequestLog).where(*base, RequestLog.status_code >= 500))
                if count >= settings.operational_alert_threshold:
                    signal.append(("excessive_request_failures", "warning", "Repeated server or upstream request failures were observed within 15 minutes."))
            if status_code == 504:
                count = await session.scalar(select(func.count()).select_from(RequestLog).where(*base, RequestLog.status_code == 504))
                if count >= settings.operational_alert_threshold:
                    signal.append(("repeated_timeouts", "warning", "Repeated request timeouts were observed within 15 minutes."))
            if status_code == 429:
                count = await session.scalar(select(func.count()).select_from(RequestLog).where(*base, RequestLog.status_code == 429))
                if count >= settings.operational_alert_threshold:
                    signal.append(("repeated_rate_or_quota_violations", "warning", "Repeated rate or quota rejections were observed within 15 minutes."))
            count = await session.scalar(select(func.count()).select_from(RequestLog).where(*base, RequestLog.user_id == user_id))
            if count >= settings.request_spike_alert_threshold:
                signal.append(("request_spike", "warning", "An unusually high request count was observed for a user within 15 minutes."))
            policies = (await session.scalars(select(QuotaPolicy).where(QuotaPolicy.scope_id.in_([0, user_id])))).all()
        if any(any(getattr(policy, field) is not None for field in ("daily_requests", "monthly_requests", "daily_tokens", "monthly_tokens", "daily_spend", "monthly_spend")) for policy in policies):
            snapshot = await limits_and_usage(sessions, settings, user_id)
            limits, usage = snapshot["limits"], snapshot["usage"]
            for window in ("daily", "monthly"):
                for kind in ("requests", "tokens", "spend"):
                    limit = limits[f"{window}_{kind}"]
                    if limit is None:
                        continue
                    if kind == "requests":
                        used = Decimal(usage[f"{window}_requests"])
                    elif kind == "tokens":
                        if usage[f"{window}_tokens_unknown"]:
                            continue
                        used = Decimal(usage[f"{window}_tokens_actual"] + usage[f"{window}_tokens_reserved"])
                    else:
                        if usage[f"{window}_cost_unknown"]:
                            continue
                        with localcontext() as context:
                            context.prec = 80
                            used = Decimal(usage[f"{window}_cost_actual"]) + Decimal(usage[f"{window}_cost_reserved"])
                    with localcontext() as context:
                        context.prec = 80
                        reached = used * 100 >= Decimal(limit) * settings.quota_alert_percent
                    if reached:
                        signal.append((f"{window}_{kind}_threshold", "warning", f"A user reached the configured {window} {kind} threshold."))
        for category, severity, message in signal:
            await record_alert(sessions, category, severity, message)
    except Exception:
        logger.error("alert_observation_failed")
