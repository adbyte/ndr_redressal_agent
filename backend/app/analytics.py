"""Operational analytics and cost reporting.

All metrics distinguish actual observations from estimated or unavailable
values. Definitions and the selected reporting range travel with the response
so the console never presents a bare, unexplained number.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import metrics
from app.config import settings
from app.models import ActionRecord, Conversation, Message, Shipment, TimelineEvent, utcnow

RESCUE_ACTIONS = ("reattempt", "address_update", "prepaid")
ACTION_LABELS = {
    "reattempt": "Re-attempt scheduled",
    "address_update": "Address updated",
    "prepaid": "Converted to prepaid",
    "rto": "Return to origin",
    "opt_out": "Customer opted out",
}


def _parse_boundary(value: str | None, *, end_of_day: bool = False) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        if len(text) == 10:
            parsed = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=UTC)
            if end_of_day:
                parsed = parsed + timedelta(days=1) - timedelta(microseconds=1)
            return parsed
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    except ValueError:
        return None


def parse_range(
    time_range: str | None = "all",
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    now = utcnow()
    key = (time_range or "all").lower().strip()
    label = {
        "24h": "Last 24 hours",
        "7d": "Last 7 days",
        "30d": "Last 30 days",
        "all": "All time",
        "custom": "Custom range",
    }.get(key, "All time")
    start: datetime | None = None
    end: datetime | None = None
    if key in {"24h", "7d", "30d"}:
        days = {"24h": 1, "7d": 7, "30d": 30}[key]
        start = now - timedelta(days=days)
        end = now
    elif key == "all":
        start = None
        end = None
    start = _parse_boundary(date_from) or start
    end = _parse_boundary(date_to, end_of_day=True) or end
    if start and end and start > end:
        start, end = end, start
    selected = "custom" if date_from or date_to else key
    if selected not in {"24h", "7d", "30d", "all", "custom"}:
        selected = "all"
    if selected == "custom":
        label = "Custom range"
    return {
        "key": selected,
        "label": label,
        "start": start.isoformat() if start else None,
        "end": end.isoformat() if end else None,
        "timezone": "UTC",
        "start_dt": start,
        "end_dt": end,
    }


def _range_filters(column, range_info: dict[str, Any]) -> list[Any]:
    filters = []
    if range_info["start_dt"] is not None:
        filters.append(column >= range_info["start_dt"])
    if range_info["end_dt"] is not None:
        filters.append(column <= range_info["end_dt"])
    return filters


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()


def _median_resolution_seconds(db: Session, conversation_filters: list[Any]) -> float | None:
    rows = db.execute(
        select(Conversation.created_at, Conversation.resolved_at).where(
            Conversation.resolved_at.is_not(None), *conversation_filters
        )
    ).all()
    durations = []
    for created_at, resolved_at in rows:
        if not resolved_at or not created_at:
            continue
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=UTC)
        if resolved_at.tzinfo is None:
            resolved_at = resolved_at.replace(tzinfo=UTC)
        durations.append(max((resolved_at - created_at).total_seconds(), 0.0))
    return statistics.median(durations) if durations else None


def _tms_request_count() -> int:
    snapshot = metrics.snapshot()["labeled"].get("tms_requests_total", {})
    return int(round(sum(snapshot.values())))


def _retry_count() -> int:
    return int(round(metrics.snapshot()["counters"].get("tms_retry_total", 0)))


def _cost_basis(db: Session, range_info: dict[str, Any]) -> dict[str, Any]:
    conversation_filters = _range_filters(Conversation.created_at, range_info)
    contacted = db.scalar(select(func.count(Conversation.id)).where(*conversation_filters)) or 0
    outbound_messages = (
        db.scalar(
            select(func.count(Message.id))
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Message.role == "assistant", *conversation_filters)
        )
        or 0
    )
    human_reviews = (
        db.scalar(
            select(func.count(Conversation.id)).where(
                Conversation.human_takeover.is_(True), *conversation_filters
            )
        )
        or 0
    )
    tms_requests = _tms_request_count()
    retries = _retry_count()
    actions = (
        db.scalar(
            select(func.count(ActionRecord.id)).where(
                *_range_filters(ActionRecord.created_at, range_info)
            )
        )
        or 0
    )

    # Allocate monthly hosting across a bounded range; for all-time use one month.
    if range_info["start_dt"] and range_info["end_dt"]:
        days = max((range_info["end_dt"] - range_info["start_dt"]).total_seconds() / 86400, 1.0)
        hosting_fraction = min(days / 30.0, 1.0)
        hosting_label = f"{days:.1f} day(s) of hosting"
    else:
        hosting_fraction = 1.0
        hosting_label = "1 month hosting assumption"

    components: list[dict[str, Any]] = [
        {
            "key": "ai",
            "label": "AI / model usage",
            "rate_inr": settings.ai_cost_per_conversation_inr,
            "unit": "per contacted conversation",
            "quantity": contacted,
            "basis": "Contacted conversations in range",
            "assumption": "Deterministic pilot uses no paid LLM calls; set only if a provider is added.",
        },
        {
            "key": "messaging",
            "label": "Messaging / channel",
            "rate_inr": settings.messaging_cost_per_message_inr,
            "unit": "per outbound message",
            "quantity": outbound_messages,
            "basis": "Outbound assistant/operator messages in range",
            "assumption": "Simulator channel has no provider fee; set if WhatsApp provider is enabled.",
        },
        {
            "key": "hosting",
            "label": "Hosting / infrastructure",
            "rate_inr": settings.hosting_cost_per_month_inr,
            "unit": "per month (allocated)",
            "quantity": round(hosting_fraction, 4),
            "basis": hosting_label,
            "assumption": "Monthly hosting is allocated over the selected range.",
        },
        {
            "key": "tms",
            "label": "TMS / integration traffic",
            "rate_inr": settings.tms_cost_per_request_inr,
            "unit": "per TMS request",
            "quantity": tms_requests,
            "basis": "TMS requests observed since process start; action records otherwise",
            "assumption": "Runtime request counter; resets when the backend restarts.",
        },
        {
            "key": "human_review",
            "label": "Attributable human review",
            "rate_inr": settings.human_review_cost_per_conversation_inr,
            "unit": "per taken-over conversation",
            "quantity": human_reviews,
            "basis": "Conversations with human takeover in range",
            "assumption": "Attributable review time only; excludes baseline NDR desk cost.",
        },
        {
            "key": "retry",
            "label": "Retry traffic",
            "rate_inr": settings.retry_cost_per_action_inr,
            "unit": "per retry",
            "quantity": retries,
            "basis": "TMS retry attempts observed since process start",
            "assumption": "Runtime retry counter; bounded retries only.",
        },
    ]
    configured_components = 0
    total = 0.0
    for component in components:
        rate = component["rate_inr"]
        if rate is None:
            component["configured"] = False
            component["cost_inr"] = None
        else:
            configured_components += 1
            component["configured"] = True
            cost = round(float(rate) * float(component["quantity"]), 2)
            component["cost_inr"] = cost
            total += cost
    total_value = round(total, 2) if configured_components else None
    return {
        "components": components,
        "configured_components": configured_components,
        "total_component_count": len(components),
        "total_cost_inr": total_value,
        "contacted": contacted,
        "outbound_messages": outbound_messages,
        "human_reviews": human_reviews,
        "tms_requests": tms_requests,
        "retries": retries,
        "actions": actions,
        "status": "unavailable"
        if total_value is None
        else ("estimated" if configured_components < len(components) else "estimated"),
        "formula": "(AI + messaging + hosting + TMS/integration + attributable human review + retry costs) / verified rescued shipments",
        "note": "All configured components are estimates based on the assumptions listed; no provider prices are invented. Unconfigured components are excluded from the displayed estimate and shown as not configured.",
    }


def cost_summary(
    db: Session,
    range_info: dict[str, Any],
    *,
    verified_rescued: int | None = None,
) -> dict[str, Any]:
    basis = _cost_basis(db, range_info)
    if verified_rescued is None:
        action_filters = _range_filters(ActionRecord.created_at, range_info)
        verified_rescued = (
            db.scalar(
                select(func.count(func.distinct(ActionRecord.awb))).where(
                    ActionRecord.status == "completed",
                    ActionRecord.action_type.in_(RESCUE_ACTIONS),
                    ActionRecord.awb.in_(
                        select(Shipment.awb).where(Shipment.status == "delivered").correlate(None)
                    ),
                    *action_filters,
                )
            )
            or 0
        )
    total = basis["total_cost_inr"]
    per_rescue = (
        round(total / verified_rescued, 2) if total is not None and verified_rescued else None
    )
    benchmark = float(settings.cost_review_benchmark_inr)
    return {
        **basis,
        "verified_rescued": verified_rescued,
        "cost_per_verified_rescue_inr": per_rescue,
        "cost_per_verified_rescue_status": "unavailable" if per_rescue is None else "estimated",
        "benchmark": {
            "amount_inr": benchmark,
            "is_review_benchmark": True,
            "exceeded": (per_rescue > benchmark) if per_rescue is not None else None,
            "note": "The finance discussion's benchmark is a review trigger, not a guaranteed cost or product claim.",
        },
        "status": "unavailable" if per_rescue is None else "estimated",
    }


def overview(db: Session, range_info: dict[str, Any]) -> dict[str, Any]:
    shipment_filters = _range_filters(Shipment.created_at, range_info)
    conversation_filters = _range_filters(Conversation.created_at, range_info)
    action_filters = _range_filters(ActionRecord.created_at, range_info)

    total_ndrs = db.scalar(select(func.count(Shipment.awb)).where(*shipment_filters)) or 0
    open_ndrs = (
        db.scalar(
            select(func.count(Shipment.awb)).where(Shipment.status == "open", *shipment_filters)
        )
        or 0
    )
    contacted = db.scalar(select(func.count(Conversation.id)).where(*conversation_filters)) or 0
    responded = (
        db.scalar(
            select(func.count(func.distinct(Conversation.id)))
            .join(Message, Message.conversation_id == Conversation.id)
            .where(Message.role == "customer", *conversation_filters)
        )
        or 0
    )
    resolved = (
        db.scalar(
            select(func.count(Conversation.id)).where(
                Conversation.status == "resolved", *conversation_filters
            )
        )
        or 0
    )
    opted_out = (
        db.scalar(
            select(func.count(Conversation.id)).where(
                or_(Conversation.opted_out.is_(True), Conversation.status == "opted_out"),
                *conversation_filters,
            )
        )
        or 0
    )
    human_handoffs = (
        db.scalar(
            select(func.count(Conversation.id)).where(
                or_(Conversation.human_takeover.is_(True), Conversation.status == "needs_human"),
                *conversation_filters,
            )
        )
        or 0
    )
    pending_human = (
        db.scalar(select(func.count(Conversation.id)).where(Conversation.status == "needs_human"))
        or 0
    )
    actions_completed = (
        db.scalar(
            select(func.count(ActionRecord.id)).where(
                ActionRecord.status == "completed", *action_filters
            )
        )
        or 0
    )
    actions_failed = (
        db.scalar(
            select(func.count(ActionRecord.id)).where(
                ActionRecord.status.in_(("failed", "rejected")), *action_filters
            )
        )
        or 0
    )
    actions_unknown = (
        db.scalar(
            select(func.count(ActionRecord.id)).where(
                ActionRecord.status == "unknown", *action_filters
            )
        )
        or 0
    )
    verified_rescued = (
        db.scalar(
            select(func.count(func.distinct(ActionRecord.awb))).where(
                ActionRecord.status == "completed",
                ActionRecord.action_type.in_(RESCUE_ACTIONS),
                ActionRecord.awb.in_(
                    select(Shipment.awb).where(Shipment.status == "delivered").correlate(None)
                ),
                *action_filters,
            )
        )
        or 0
    )
    median_seconds = _median_resolution_seconds(db, conversation_filters)
    costs = cost_summary(db, range_info, verified_rescued=verified_rescued)

    response_rate = round(responded * 100 / contacted, 1) if contacted else None
    rescued_pct = round(verified_rescued * 100 / contacted, 1) if contacted else 0.0
    cost_per = costs["cost_per_verified_rescue_inr"]
    definitions = {
        "total_open_ndrs": "Shipments in the NDR projection with status open at the reporting snapshot. Range applies to NDR creation time.",
        "contacted": "Conversations started in the selected range. Simulator traffic is labelled separately from live provider contact.",
        "customer_response_rate": "Share of contacted conversations with at least one inbound customer message in the range.",
        "recovery_actions_completed": "TMS write actions marked completed after timeline verification or reconciliation in the range.",
        "verified_rescued_shipments": "Distinct delivered AWBs with a completed re-attempt, address update or prepaid conversion in the range.",
        "rescued_percent": "Verified rescued shipments divided by contacted conversations in the range.",
        "human_handoffs": "Conversations in the range with human takeover or needs-human status.",
        "median_resolution_time": "Median elapsed seconds from conversation start to resolved timestamp for conversations started in the range.",
        "cost_per_verified_rescue": "Estimated configured cost components divided by verified rescued shipments. Unavailable when no verified rescues or no cost rates are configured.",
        "reattempt_success": "Unavailable until delivery completion events are ingested; a scheduled re-attempt is not proof of delivery.",
    }
    values = {
        "total_open_ndrs": open_ndrs,
        "total_ndrs": total_ndrs,
        "contacted": contacted,
        "responded": responded,
        "customer_response_rate": response_rate,
        "resolved": resolved,
        "recovery_actions_completed": actions_completed,
        "verified_rescued": verified_rescued,
        "rescued": verified_rescued,
        "rescued_percent": rescued_pct,
        "human_handoffs": human_handoffs,
        "pending_human": pending_human,
        "median_time_to_resolve_seconds": round(median_seconds)
        if median_seconds is not None
        else None,
        "reattempt_success_percent": None,
        "cost_per_rescued_inr": cost_per,
        "cost_per_verified_rescue_inr": cost_per,
        "opt_out_count": opted_out,
        "failed_actions": actions_failed,
        "unknown_actions": actions_unknown,
    }
    metric_meta = {}
    unavailable = {
        "customer_response_rate",
        "cost_per_verified_rescue_inr",
        "reattempt_success_percent",
        "median_time_to_resolve_seconds",
    }
    for key, value in values.items():
        status = "actual"
        if key in {"cost_per_rescued_inr", "cost_per_verified_rescue_inr"}:
            status = "unavailable" if value is None else "estimated"
        elif key in unavailable and value is None:
            status = "unavailable"
        metric_meta[key] = {
            "value": value,
            "status": status,
            "time_range": range_info["label"],
            "definition": definitions.get(key, key.replace("_", " ").capitalize()),
        }
    return {
        **values,
        "range": {k: v for k, v in range_info.items() if not k.endswith("_dt")},
        "definitions": definitions,
        "metric_metadata": metric_meta,
        "cost": costs,
        "generated_at": utcnow().isoformat(),
        "channel_mode": "simulator",
        "channel_note": "Customer turns are simulator/evaluator traffic; no outbound WhatsApp provider is configured.",
    }


def reason_distribution(db: Session, range_info: dict[str, Any]) -> dict[str, Any]:
    shipment_filters = _range_filters(Shipment.created_at, range_info)
    rows = db.execute(
        select(Shipment.reason_code, func.count(Shipment.awb))
        .where(*shipment_filters)
        .group_by(Shipment.reason_code)
        .order_by(func.count(Shipment.awb).desc())
    ).all()
    total = sum(count for _, count in rows) or 0
    open_rows: dict[Any, Any] = dict(
        db.execute(
            select(Shipment.reason_code, func.count(Shipment.awb))
            .where(Shipment.status == "open", *shipment_filters)
            .group_by(Shipment.reason_code)
        ).all()
    )
    completed_by_reason: dict[Any, Any] = dict(
        db.execute(
            select(
                Shipment.reason_code,
                func.count(func.distinct(ActionRecord.awb)),
            )
            .join(ActionRecord, ActionRecord.awb == Shipment.awb)
            .where(
                ActionRecord.status == "completed",
                ActionRecord.action_type.in_(RESCUE_ACTIONS),
                ActionRecord.awb.in_(
                    select(Shipment.awb).where(Shipment.status == "delivered").correlate(None)
                ),
                *_range_filters(Shipment.created_at, range_info),
                *_range_filters(ActionRecord.created_at, range_info),
            )
            .group_by(Shipment.reason_code)
        ).all()
    )
    reasons = [
        {
            "reason_code": reason,
            "count": count,
            "share_percent": round(count * 100 / total, 1) if total else 0.0,
            "open_count": int(open_rows.get(reason, 0)),
            "verified_rescued": int(completed_by_reason.get(reason, 0)),
        }
        for reason, count in rows
    ]
    return {
        "reasons": reasons,
        "total": total,
        "range": {k: v for k, v in range_info.items() if not k.endswith("_dt")},
    }


def outcomes(db: Session, range_info: dict[str, Any]) -> dict[str, Any]:
    conversation_filters = _range_filters(Conversation.created_at, range_info)
    action_filters = _range_filters(ActionRecord.created_at, range_info)

    action_rows = db.execute(
        select(ActionRecord.action_type, ActionRecord.status, func.count(ActionRecord.id))
        .where(*action_filters)
        .group_by(ActionRecord.action_type, ActionRecord.status)
    ).all()
    action_outcomes = [
        {
            "action_type": action_type,
            "label": ACTION_LABELS.get(action_type, action_type.replace("_", " ").title()),
            "status": status,
            "count": count,
        }
        for action_type, status, count in sorted(action_rows, key=lambda row: (row[0], row[1]))
    ]

    total_ndrs = (
        db.scalar(
            select(func.count(Shipment.awb)).where(*_range_filters(Shipment.created_at, range_info))
        )
        or 0
    )
    contacted = db.scalar(select(func.count(Conversation.id)).where(*conversation_filters)) or 0
    responded = (
        db.scalar(
            select(func.count(func.distinct(Conversation.id)))
            .join(Message, Message.conversation_id == Conversation.id)
            .where(Message.role == "customer", *conversation_filters)
        )
        or 0
    )
    completed = (
        db.scalar(
            select(func.count(ActionRecord.id)).where(
                ActionRecord.status == "completed", *action_filters
            )
        )
        or 0
    )
    verified_rescued = (
        db.scalar(
            select(func.count(func.distinct(ActionRecord.awb))).where(
                ActionRecord.status == "completed",
                ActionRecord.action_type.in_(RESCUE_ACTIONS),
                ActionRecord.awb.in_(
                    select(Shipment.awb).where(Shipment.status == "delivered").correlate(None)
                ),
                *action_filters,
            )
        )
        or 0
    )
    funnel = [
        {"stage": "NDRs ingested", "value": total_ndrs},
        {"stage": "Contacted", "value": contacted},
        {"stage": "Customer responded", "value": responded},
        {"stage": "Actions completed", "value": completed},
        {"stage": "Verified rescued", "value": verified_rescued},
    ]

    conversations = db.execute(
        select(
            Conversation.id, Conversation.language, Conversation.status, Conversation.created_at
        ).where(*conversation_filters)
    ).all()
    customer_conversations = set(
        db.scalars(
            select(Message.conversation_id)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Message.role == "customer", *conversation_filters)
        ).all()
    )
    completed_actions = db.execute(
        select(ActionRecord.conversation_id, ActionRecord.awb, ActionRecord.action_type).where(
            ActionRecord.awb.in_(select(Shipment.awb).where(Shipment.status == "delivered")),
            ActionRecord.status == "completed",
            *action_filters,
        )
    ).all()
    rescued_awbs_by_conversation: dict[str, set[str]] = defaultdict(set)
    for conversation_id, awb, action_type in completed_actions:
        if action_type in RESCUE_ACTIONS:
            rescued_awbs_by_conversation[conversation_id].add(awb)
    by_language_map: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "language": "",
            "contacted": 0,
            "responded": 0,
            "resolved": 0,
            "verified_rescued": 0,
        }
    )
    for conversation_id, language, status, _created_at in conversations:
        bucket = by_language_map[language or "unknown"]
        bucket["language"] = language or "unknown"
        bucket["contacted"] += 1
        if conversation_id in customer_conversations:
            bucket["responded"] += 1
        if status == "resolved":
            bucket["resolved"] += 1
        bucket["verified_rescued"] += len(rescued_awbs_by_conversation.get(conversation_id, set()))
    by_language = []
    for bucket in sorted(
        by_language_map.values(), key=lambda item: item["contacted"], reverse=True
    ):
        bucket["response_rate_percent"] = (
            round(bucket["responded"] * 100 / bucket["contacted"], 1)
            if bucket["contacted"]
            else None
        )
        bucket["rescue_rate_percent"] = (
            round(bucket["verified_rescued"] * 100 / bucket["contacted"], 1)
            if bucket["contacted"]
            else None
        )
        by_language.append(bucket)

    volume_map: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "open": 0})
    for created_at, status in db.execute(
        select(Shipment.created_at, Shipment.status).where(
            *_range_filters(Shipment.created_at, range_info)
        )
    ).all():
        day = created_at.date().isoformat() if hasattr(created_at, "date") else str(created_at)[:10]
        volume_map[day]["total"] += 1
        if status == "open":
            volume_map[day]["open"] += 1
    volume_over_time = [{"date": day, **values} for day, values in sorted(volume_map.items())[-30:]]

    trend_events = (
        "tms.write_failed",
        "tms.write_unknown",
        "tms.action.unverified",
        "human.takeover",
        "opt_out.write_failed",
        "customer.opt_out.local_suppression",
    )
    trend_map: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for event_type, created_at in db.execute(
        select(TimelineEvent.event_type, TimelineEvent.created_at).where(
            TimelineEvent.event_type.in_(trend_events),
            *_range_filters(TimelineEvent.created_at, range_info),
        )
    ).all():
        day = created_at.date().isoformat() if hasattr(created_at, "date") else str(created_at)[:10]
        trend_map[day][event_type] += 1
    failure_and_handoff_trends = []
    for day, counts in sorted(trend_map.items())[-30:]:
        total = sum(counts.values())
        failure_and_handoff_trends.append({"date": day, "total": total, **dict(counts)})

    return {
        "action_outcomes": action_outcomes,
        "funnel": funnel,
        "by_language": by_language,
        "volume_over_time": volume_over_time,
        "failure_and_handoff_trends": failure_and_handoff_trends,
        "range": {k: v for k, v in range_info.items() if not k.endswith("_dt")},
        "definitions": {
            "funnel": "Counts follow the NDR recovery process from ingestion to verified rescue for the selected range.",
            "by_language": "Conversation outcomes grouped by detected/preferred language; verified rescues are distinct AWBs per conversation.",
            "volume_over_time": "NDR creation volume by UTC calendar day (last 30 days in range).",
            "failure_and_handoff_trends": "Counts of TMS failure/unknown, human takeover, and opt-out reconciliation events by UTC day.",
        },
    }


def cost_report(db: Session, range_info: dict[str, Any]) -> dict[str, Any]:
    return {
        "range": {k: v for k, v in range_info.items() if not k.endswith("_dt")},
        **cost_summary(db, range_info),
    }


def _iso_or_none(value: datetime | None) -> str | None:
    return _iso(value)
