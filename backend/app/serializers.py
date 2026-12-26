"""Redaction-safe serializers for operator-facing API responses."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ActionRecord, Conversation, Message, TimelineEvent

SENSITIVE_KEYS = {
    "line1",
    "address",
    "landmark",
    "pincode",
    "phone",
    "phone_number",
    "email",
    "customer_name",
    "payment_link",
    "url",
    "secret",
    "api_key",
    "tms_api_key",
}
PAYMENT_URL_PATTERN = re.compile(r"https?://\S+", re.I)


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()


def redact_text(text: str) -> str:
    return PAYMENT_URL_PATTERN.sub("[PAYMENT LINK]", text or "")


def mask_idempotency_key(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 10:
        return "…"
    return f"{value[:6]}…{value[-4:]}"


def redact_mapping(value: Any, *, parent_key: str | None = None) -> Any:
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if lowered == "order_ciphertext":
                continue
            if lowered in SENSITIVE_KEYS and item not in (None, ""):
                if lowered in {"payment_link", "url"}:
                    result[key] = "[PAYMENT LINK]"
                elif lowered == "pincode":
                    result[key] = "[PINCODE]"
                else:
                    result[key] = "[REDACTED]"
            elif lowered in {"idempotency_key", "api_key", "secret"} and isinstance(item, str):
                result[key] = mask_idempotency_key(item)
            else:
                result[key] = redact_mapping(item, parent_key=lowered)
        return result
    if isinstance(value, list):
        return [redact_mapping(item, parent_key=parent_key) for item in value]
    if isinstance(value, str):
        if parent_key in {"payment_link", "url"}:
            return "[PAYMENT LINK]"
        return redact_text(value)
    return value


def action_summary(record: ActionRecord) -> dict[str, Any]:
    response = record.response or {}
    timeline_verified = response.get("timeline_verified") if isinstance(response, dict) else None
    if timeline_verified is None and record.status == "completed":
        timeline_verified = None
    if record.status == "completed":
        reconciliation = (
            "verified"
            if timeline_verified
            else (
                "deduplicated"
                if isinstance(response, dict) and response.get("timeline_verified") is False
                else "completed"
            )
        )
        tms_response_status = "verified" if timeline_verified else "success"
    elif record.status == "unknown":
        reconciliation = "pending_reconciliation"
        tms_response_status = "unknown"
    elif record.status in {"failed", "rejected"}:
        reconciliation = "not_applied"
        tms_response_status = record.status
    else:
        reconciliation = "pending"
        tms_response_status = "pending"
    if isinstance(response, dict) and response.get("reconciled"):
        reconciliation = "reconciled"
    return {
        "id": record.id,
        "awb": record.awb,
        "conversation_id": record.conversation_id,
        "action_type": record.action_type,
        "status": record.status,
        "status_label": {
            "completed": "succeeded",
            "pending": "pending",
            "unknown": "unknown",
            "failed": "failed",
            "rejected": "cancelled",
        }.get(record.status, record.status),
        "payload": redact_mapping(record.payload or {}),
        "response": redact_mapping(response) if isinstance(response, dict) else {},
        "idempotency_key_masked": mask_idempotency_key(record.idempotency_key),
        "tms_response_status": tms_response_status,
        "reconciliation": reconciliation,
        "timeline_verified": timeline_verified,
        "actor": "system",
        "policy_result": "authorized_after_customer_confirmation",
        "created_at": iso(record.created_at),
        "completed_at": iso(record.completed_at),
    }


def timeline_events(events: list[TimelineEvent]) -> list[dict[str, Any]]:
    return [
        {
            "id": event.id,
            "event_type": event.event_type,
            "detail": redact_mapping(event.detail or {}),
            "created_at": iso(event.created_at),
        }
        for event in sorted(events, key=lambda item: (item.created_at, item.id))
    ]


def conversation_messages(messages: list[Message]) -> list[dict[str, Any]]:
    return [
        {
            "id": message.id,
            "role": message.role,
            "actor": message.actor,
            "text": redact_text(message.text),
            "created_at": iso(message.created_at),
        }
        for message in sorted(messages, key=lambda item: item.id)
    ]


def missing_fields(pending: dict[str, Any] | None) -> list[str]:
    if not pending:
        return []
    kind = pending.get("type")
    if kind == "address_update":
        return [field for field in ("line1", "landmark", "pincode") if not pending.get(field)]
    if kind == "reattempt":
        payload = pending.get("payload") or {}
        return [field for field in ("date", "slot") if not payload.get(field)]
    return []


def pending_preview(pending: dict[str, Any] | None) -> dict[str, Any] | None:
    if not pending:
        return None
    kind = pending.get("type")
    if kind == "address_update":
        return {
            "type": kind,
            "line1_present": bool(pending.get("line1")),
            "line1": "[ADDRESS]" if pending.get("line1") else None,
            "landmark": "[ADDRESS]" if pending.get("landmark") else None,
            "pincode_present": bool(pending.get("pincode")),
            "pincode": "[PINCODE]" if pending.get("pincode") else None,
        }
    if kind == "reattempt":
        payload = pending.get("payload") or {}
        return {
            "type": kind,
            "date": payload.get("date"),
            "slot": payload.get("slot"),
            "note": "Customer-confirmed NDR re-attempt" if payload.get("note") else None,
        }
    if kind == "prepaid":
        return {"type": kind, "mode": "prepaid"}
    if kind == "rto":
        payload = pending.get("payload") or {}
        return {"type": kind, "reason": payload.get("reason")}
    return {"type": kind}


def conversation_summary(conversation: Conversation) -> dict[str, Any]:
    pending = conversation.pending_action or {}
    last_message = None
    if conversation.messages:
        last = max(conversation.messages, key=lambda item: item.id)
        last_message = {
            "role": last.role,
            "actor": last.actor,
            "text": redact_text(last.text)[:180],
            "created_at": iso(last.created_at),
        }
    return {
        "id": conversation.id,
        "awb": conversation.awb,
        "source_ndr_id": conversation.source_ndr_id,
        "language": conversation.language,
        "status": conversation.status,
        "phase": conversation.phase,
        "human_takeover": conversation.human_takeover,
        "opted_out": conversation.opted_out,
        "reminder_count": conversation.reminder_count,
        "pending_action_type": pending.get("type") if isinstance(pending, dict) else None,
        "missing_fields": missing_fields(pending if isinstance(pending, dict) else None),
        "created_at": iso(conversation.created_at),
        "resolved_at": iso(conversation.resolved_at),
        "last_message": last_message,
    }


def conversation_detail(db: Session, conversation: Conversation) -> dict[str, Any]:
    actions = db.scalars(
        select(ActionRecord)
        .where(ActionRecord.conversation_id == conversation.id)
        .order_by(ActionRecord.id.asc())
    ).all()
    pending = conversation.pending_action if isinstance(conversation.pending_action, dict) else None
    return {
        **conversation_summary(conversation),
        "messages": conversation_messages(conversation.messages or []),
        "pending_action": pending_preview(pending),
        "pending_confirmation": conversation.phase == "confirming" and pending is not None,
        "extracted_intent": {
            "intent": pending.get("type") if pending else None,
            "language": conversation.language,
            "pending": pending_preview(pending),
            "missing_fields": missing_fields(pending),
        },
        "workflow": {
            "status": conversation.status,
            "phase": conversation.phase,
            "language": conversation.language,
            "human_takeover": conversation.human_takeover,
            "reminder_count": conversation.reminder_count,
            "next_reminder_at": iso(conversation.next_reminder_at),
            "opted_out": conversation.opted_out,
        },
        "human_takeover": conversation.human_takeover,
        "opted_out": conversation.opted_out,
        "reminder_count": conversation.reminder_count,
        "next_reminder_at": iso(conversation.next_reminder_at),
        "last_customer_message_at": iso(
            next(
                (
                    item.created_at
                    for item in sorted(
                        conversation.messages or [], key=lambda m: m.id, reverse=True
                    )
                    if item.role == "customer"
                ),
                None,
            )
        ),
        "last_agent_message_at": iso(
            next(
                (
                    item.created_at
                    for item in sorted(
                        conversation.messages or [], key=lambda m: m.id, reverse=True
                    )
                    if item.role == "assistant"
                ),
                None,
            )
        ),
        "actions": [action_summary(action) for action in actions],
        "tms_action_history": [action_summary(action) for action in actions],
    }
