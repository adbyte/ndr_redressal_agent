"""Demo Lab scenarios backed by the real workflow and (mostly) real sandbox TMS.

Scenarios 1-7 create a fresh sandbox NDR with the configured tenant key, run
simulated customer turns through the real state machine, and perform live TMS
write-backs with timeline reconciliation. Scenario 8 is explicitly labelled as
a local fixture simulation so it can safely demonstrate timeout handling
without injecting a fault into the shared sandbox.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import workflow
from app.models import ActionRecord, Conversation, Shipment, TimelineEvent, utcnow
from app.serializers import (
    action_summary,
    conversation_detail,
    conversation_messages,
    missing_fields,
    pending_preview,
    timeline_events,
)

IST = ZoneInfo("Asia/Kolkata")


def _valid_reattempt_date() -> str:
    day = datetime.now(IST).date() + timedelta(days=1)
    while day.weekday() == 6:
        day += timedelta(days=1)
    return day.isoformat()


def scenario_catalog() -> list[dict[str, Any]]:
    day = _valid_reattempt_date()
    return [
        {
            "id": "hinglish_reattempt",
            "title": "Hinglish re-attempt request",
            "description": "Hinglish customer provides a valid date/slot and confirms the scheduled re-attempt.",
            "mode": "live_sandbox",
            "label": "Real sandbox AWB · simulated customer turns",
            "reason_code": "CUSTOMER_NOT_REACHABLE",
            "language": "hinglish",
            "turns": [f"{day} morning bhej do", "Haan sahi hai"],
            "reminder": False,
        },
        {
            "id": "hindi_address",
            "title": "Hindi address correction with pincode serviceability",
            "description": "Hindi customer starts with an unserviceable pincode, corrects it, and confirms the address update.",
            "mode": "live_sandbox",
            "label": "Real sandbox AWB · simulated customer turns",
            "reason_code": "ADDRESS_ISSUE",
            "language": "hi",
            "turns": [
                "मकान 12, गली 4, शिव मंदिर के पास, पिनकोड 999999",
                "पिनकोड 411021",
                "हाँ, सही है",
            ],
            "reminder": False,
        },
        {
            "id": "tamil_future_delivery",
            "title": "Tamil future-delivery request",
            "description": "Tamil customer chooses a valid date and evening slot, then confirms the re-attempt.",
            "mode": "live_sandbox",
            "label": "Real sandbox AWB · simulated customer turns",
            "reason_code": "FUTURE_DELIVERY_REQUESTED",
            "language": "ta",
            "turns": [f"{day} மாலை", "ஆம், சரி"],
            "reminder": False,
        },
        {
            "id": "cod_prepaid",
            "title": "COD not ready → prepaid conversion",
            "description": "Customer short of cash consents to prepaid conversion and confirms; TMS returns a payment link.",
            "mode": "live_sandbox",
            "label": "Real sandbox AWB · simulated customer turns",
            "reason_code": "COD_NOT_READY",
            "language": "en",
            "turns": ["I can pay online", "Yes, confirm prepaid"],
            "reminder": False,
        },
        {
            "id": "refusal_rto",
            "title": "Customer refusal → RTO",
            "description": "Customer explicitly insists on refusal, confirms, and the RTO is written to TMS.",
            "mode": "live_sandbox",
            "label": "Real sandbox AWB · simulated customer turns",
            "reason_code": "CUSTOMER_REFUSED",
            "language": "en",
            "turns": ["I don't want it, return it", "Yes, correct"],
            "reminder": False,
        },
        {
            "id": "stop_opt_out",
            "title": "Customer opts out with STOP",
            "description": "STOP takes precedence, suppression is stored locally, and the opt-out is written to TMS.",
            "mode": "live_sandbox",
            "label": "Real sandbox AWB · simulated customer turns",
            "reason_code": "CUSTOMER_NOT_REACHABLE",
            "language": "en",
            "turns": ["STOP"],
            "reminder": False,
        },
        {
            "id": "no_reply_reminder",
            "title": "No reply → exactly one reminder",
            "description": "No customer reply; the reminder worker sends one reminder and hands the case to operations.",
            "mode": "live_sandbox",
            "label": "Real sandbox AWB · simulated no-reply reminder",
            "reason_code": "CUSTOMER_NOT_REACHABLE",
            "language": "en",
            "turns": [],
            "reminder": True,
        },
        {
            "id": "ambiguous_timeout",
            "title": "TMS timeout / ambiguous write result",
            "description": "Simulated lost write response: the agent does not claim success and creates a human-review state.",
            "mode": "fixture_simulated",
            "label": "Local fixture simulation · no real TMS write",
            "reason_code": "CUSTOMER_NOT_REACHABLE",
            "language": "en",
            "turns": ["Yes, correct"],
            "reminder": False,
        },
    ]


def _timeline_for(db: Session, awb: str) -> list[dict[str, Any]]:
    events = db.scalars(
        select(TimelineEvent).where(TimelineEvent.awb == awb).order_by(TimelineEvent.id.asc())
    ).all()
    return timeline_events(list(events))


def _actions_for(db: Session, conversation_id: str) -> list[dict[str, Any]]:
    records = db.scalars(
        select(ActionRecord)
        .where(ActionRecord.conversation_id == conversation_id)
        .order_by(ActionRecord.id.asc())
    ).all()
    return [action_summary(record) for record in records]


async def run_scenario(
    db: Session,
    scenario_id: str,
    api_key: str | None,
    client_factory,
) -> dict[str, Any]:
    catalog = {item["id"]: item for item in scenario_catalog()}
    scenario = catalog.get(scenario_id)
    if scenario is None:
        raise ValueError("Unknown demo scenario")
    if scenario["mode"] == "fixture_simulated":
        return await _run_ambiguous_fixture(db, scenario)
    if not api_key:
        raise ValueError("TMS_API_KEY is not configured for live sandbox scenarios")
    client = client_factory(api_key)
    ndr = await client.create_sandbox_ndr(
        reason_code=scenario["reason_code"],
        language=scenario["language"],
        customer_name="Demo Customer",
    )
    ndr = isolate_demo_customer(ndr, scenario["language"])
    conversation, opening = workflow.start_conversation(db, ndr, api_key)
    return await _execute_turns(db, scenario, conversation, opening, "live_sandbox", ndr)


def isolate_demo_customer(ndr: dict[str, Any], language: str) -> dict[str, Any]:
    # The sandbox reuses a dummy phone across fresh demo shipments.
    customer = {
        **(ndr.get("customer") or {}),
        "preferred_language": language,
        "phone": str(uuid.uuid4().int),
    }
    return {**ndr, "customer": customer}


async def _execute_turns(
    db: Session,
    scenario: dict[str, Any],
    conversation: Conversation,
    opening: str | None,
    mode: str,
    ndr: dict[str, Any],
) -> dict[str, Any]:
    steps: list[dict[str, Any]] = []
    if opening:
        steps.append(
            {
                "customer_message": None,
                "assistant_messages": [opening],
                "language": conversation.language,
                "new_timeline_events": _timeline_for(db, conversation.awb),
            }
        )
    for turn in scenario.get("turns", []):
        seen_ids = {event["id"] for event in _timeline_for(db, conversation.awb)}
        replies = await workflow.handle_customer_message(db, conversation.id, turn)
        db.refresh(conversation)
        new_events = [
            event for event in _timeline_for(db, conversation.awb) if event["id"] not in seen_ids
        ]
        steps.append(
            {
                "customer_message": turn,
                "assistant_messages": replies,
                "language": conversation.language,
                "phase": conversation.phase,
                "status": conversation.status,
                "pending_action": pending_preview(conversation.pending_action),
                "missing_fields": missing_fields(conversation.pending_action),
                "actions": _actions_for(db, conversation.id),
                "new_timeline_events": new_events,
            }
        )
    if scenario.get("reminder"):
        seen_ids = {event["id"] for event in _timeline_for(db, conversation.awb)}
        conversation.next_reminder_at = utcnow() - timedelta(seconds=1)
        db.commit()
        sent = workflow.mark_reminders(db, conversation_id=conversation.id)
        db.refresh(conversation)
        new_events = [
            event for event in _timeline_for(db, conversation.awb) if event["id"] not in seen_ids
        ]
        reminder_messages = [
            message.text for message in conversation.messages if message.role == "assistant"
        ]
        steps.append(
            {
                "customer_message": None,
                "assistant_messages": [reminder_messages[-1]] if sent and reminder_messages else [],
                "language": conversation.language,
                "phase": conversation.phase,
                "status": conversation.status,
                "reminder_sent": bool(sent),
                "pending_action": pending_preview(conversation.pending_action),
                "missing_fields": missing_fields(conversation.pending_action),
                "actions": _actions_for(db, conversation.id),
                "new_timeline_events": new_events,
            }
        )

    refreshed = db.scalar(select(Conversation).where(Conversation.id == conversation.id))
    if refreshed is None:
        raise ValueError("Conversation disappeared during demo run")
    conversation = refreshed
    shipment = db.get(Shipment, conversation.awb)
    detail = conversation_detail(db, conversation)
    return {
        "scenario_id": scenario["id"],
        "title": scenario["title"],
        "description": scenario["description"],
        "mode": mode,
        "label": scenario["label"],
        "awb": conversation.awb,
        "ndr_id": ndr.get("ndr_id"),
        "conversation_id": conversation.id,
        "initial_message": opening,
        "steps": steps,
        "final_state": {
            "status": conversation.status,
            "phase": conversation.phase,
            "language": conversation.language,
            "opted_out": conversation.opted_out,
            "human_takeover": conversation.human_takeover,
            "reminder_count": conversation.reminder_count,
            "pending_action": detail.get("pending_action"),
            "missing_fields": detail.get("missing_fields"),
        },
        "actions": _actions_for(db, conversation.id),
        "timeline": _timeline_for(db, conversation.awb),
        "messages": conversation_messages(list(conversation.messages)),
        "shipment": {
            "awb": shipment.awb if shipment else conversation.awb,
            "brand": shipment.brand if shipment else ndr.get("brand", ""),
            "reason_code": shipment.reason_code if shipment else ndr.get("reason_code"),
            "city": shipment.city if shipment else "",
            "status": shipment.status if shipment else None,
        },
    }


class _LostResponseTimeoutClient:
    """Test double: write times out and timeline never confirms the action."""

    def __init__(self, *_args, **_kwargs):
        pass

    async def check_pincode(self, pincode: str) -> dict[str, Any]:
        return {"pincode": pincode, "valid": True, "serviceable": True}

    async def write_action(self, awb, action, payload, *, idempotency_key):
        from app.tms import TmsError

        raise TmsError("Simulated timeout after accepting write", code="timeout")

    async def get_shipment(self, awb: str) -> dict[str, Any]:
        return {
            "awb": awb,
            "status": "OPEN",
            "payment_mode": "COD",
            "next_attempt": None,
            "opted_out": False,
            "timeline": [],
        }


async def _run_ambiguous_fixture(db: Session, scenario: dict[str, Any]) -> dict[str, Any]:
    suffix = uuid.uuid4().hex[:8].upper()
    awb = f"DEMO-SIM-{suffix}"
    fixture_ndr = {
        "ndr_id": f"DEMO-NDR-{suffix}",
        "awb": awb,
        "brand": "Demo Fixture",
        "reason_code": "CUSTOMER_NOT_REACHABLE",
        "customer": {
            "preferred_language": "en",
            "phone": f"90000{suffix[:5]}" if suffix[:5].isdigit() else "9000000000",
        },
        "address": {"city": "Pune"},
    }
    conversation, opening = workflow.start_conversation(db, fixture_ndr, "fixture-simulated-key")
    day = _valid_reattempt_date()
    payload = {"date": day, "slot": "morning", "note": "Customer-confirmed NDR re-attempt"}
    conversation.pending_action = {"type": "reattempt", "payload": payload}
    conversation.phase = "confirming"
    workflow.add_message(db, conversation.id, "customer", "Yes, correct", actor="customer")
    db.commit()
    seen_ids = {event["id"] for event in _timeline_for(db, awb)}
    reply = await workflow._commit_action(
        db,
        conversation,
        conversation.shipment,
        _LostResponseTimeoutClient(),  # type: ignore[arg-type]
        "reattempt",
        payload,
    )
    workflow.add_message(db, conversation.id, "assistant", reply)
    workflow.add_timeline(
        db,
        awb,
        "demo.fixture_simulated",
        conversation_id=conversation.id,
        detail={"note": "Local fixture simulation; no sandbox TMS write was made"},
    )
    db.commit()
    db.refresh(conversation)
    new_events = [event for event in _timeline_for(db, awb) if event["id"] not in seen_ids]
    steps = [
        {
            "customer_message": None,
            "assistant_messages": [opening],
            "language": conversation.language,
            "new_timeline_events": [],
        },
        {
            "customer_message": "Yes, correct",
            "assistant_messages": [reply],
            "language": conversation.language,
            "phase": conversation.phase,
            "status": conversation.status,
            "pending_action": pending_preview(conversation.pending_action),
            "missing_fields": missing_fields(conversation.pending_action),
            "actions": _actions_for(db, conversation.id),
            "new_timeline_events": new_events,
        },
    ]
    detail = conversation_detail(db, conversation)
    shipment = db.get(Shipment, awb)
    return {
        "scenario_id": scenario["id"],
        "title": scenario["title"],
        "description": scenario["description"],
        "mode": "fixture_simulated",
        "label": scenario["label"],
        "awb": awb,
        "ndr_id": fixture_ndr["ndr_id"],
        "conversation_id": conversation.id,
        "initial_message": opening,
        "steps": steps,
        "final_state": {
            "status": conversation.status,
            "phase": conversation.phase,
            "language": conversation.language,
            "opted_out": conversation.opted_out,
            "human_takeover": conversation.human_takeover,
            "reminder_count": conversation.reminder_count,
            "pending_action": detail.get("pending_action"),
            "missing_fields": detail.get("missing_fields"),
        },
        "actions": _actions_for(db, conversation.id),
        "timeline": _timeline_for(db, awb),
        "messages": conversation_messages(list(conversation.messages)),
        "shipment": {
            "awb": awb,
            "brand": shipment.brand if shipment else "Demo Fixture",
            "reason_code": shipment.reason_code if shipment else fixture_ndr["reason_code"],
            "city": shipment.city if shipment else "Pune",
            "status": shipment.status if shipment else None,
        },
    }
