import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app import workflow
from app.db import Base
from app.models import (
    ActionRecord,
    Conversation,
    CustomerSuppression,
    Message,
    Shipment,
    TimelineEvent,
)
from app.tms import TmsError

IST = ZoneInfo("Asia/Kolkata")


def _valid_date(offset: int = 1) -> str:
    day = datetime.now(IST).date() + timedelta(days=offset)
    while day.weekday() == 6:
        day += timedelta(days=1)
    return day.isoformat()


def _ndr(
    awb: str,
    reason: str = "CUSTOMER_NOT_REACHABLE",
    language: str = "en",
    phone: str = "9876543210",
) -> dict:
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": "Test brand",
        "reason_code": reason,
        "customer": {"preferred_language": language, "phone": phone},
        "address": {"city": "Pune", "pincode": "411001"},
    }


class ProjectionTmsClient:
    writes: list[dict] = []
    projections: dict[str, dict] = {}
    mode: str = "success"
    shipment_calls: int = 0
    pincode_calls: list[str] = []

    def __init__(self, *_args, **_kwargs):
        pass

    @classmethod
    def reset(cls) -> None:
        cls.writes = []
        cls.projections = {}
        cls.mode = "success"
        cls.shipment_calls = 0
        cls.pincode_calls = []

    @classmethod
    def base_shipment(cls, awb: str) -> dict:
        return {
            "awb": awb,
            "status": "OPEN",
            "payment_mode": "COD",
            "cod_amount": 500,
            "next_attempt": None,
            "opted_out": False,
            "address": {"line1": "Old", "landmark": "Old", "city": "Pune", "pincode": "411001"},
            "timeline": [],
        }

    @classmethod
    def apply_write(cls, awb: str, action: str, payload: dict) -> None:
        shipment = cls.projections.setdefault(awb, cls.base_shipment(awb))
        timeline = shipment["timeline"]
        if action == "reattempt":
            shipment["status"] = "REATTEMPT_SCHEDULED"
            shipment["next_attempt"] = {"date": payload.get("date"), "slot": payload.get("slot")}
            timeline.append(
                {
                    "at": datetime.now(IST).isoformat(),
                    "event": "REATTEMPT_SCHEDULED",
                    "detail": f"{payload.get('date')} {payload.get('slot')}",
                }
            )
        elif action == "address_update":
            shipment["address"] = {**shipment.get("address", {}), **payload}
            timeline.append(
                {
                    "at": datetime.now(IST).isoformat(),
                    "event": "ADDRESS_UPDATED",
                    "detail": f"{payload.get('line1')} {payload.get('pincode')}",
                }
            )
        elif action == "prepaid":
            shipment["payment_mode"] = "PREPAID"
            shipment["payment_link"] = "https://pay.example/link"
            timeline.append(
                {
                    "at": datetime.now(IST).isoformat(),
                    "event": "PAYMENT_LINK_SENT",
                    "detail": "sent",
                }
            )
        elif action == "rto":
            shipment["status"] = "RTO_CONFIRMED"
            timeline.append(
                {
                    "at": datetime.now(IST).isoformat(),
                    "event": "RTO_CONFIRMED",
                    "detail": "confirmed",
                }
            )
        elif action == "opt_out":
            shipment["opted_out"] = True
            timeline.append(
                {"at": datetime.now(IST).isoformat(), "event": "CUSTOMER_OPTED_OUT", "detail": "ok"}
            )

    async def check_pincode(self, pincode: str) -> dict:
        type(self).pincode_calls.append(pincode)
        return {"pincode": pincode, "valid": True, "serviceable": pincode != "999999"}

    async def write_action(self, awb, action, payload, *, idempotency_key):
        cls = type(self)
        cls.writes.append(
            {
                "awb": awb,
                "action": action,
                "payload": payload,
                "idempotency_key": idempotency_key,
            }
        )
        if cls.mode == "definitive_fail":
            raise TmsError("invalid", status_code=400, code="validation_error")
        if cls.mode == "rate_limited":
            raise TmsError("limited", status_code=429, code="rate_limited")
        if cls.mode == "timeout_after_apply":
            cls.apply_write(awb, action, payload)
            raise TmsError("response lost", code="timeout")
        if cls.mode == "timeout_no_apply":
            raise TmsError("response lost", code="timeout")
        if cls.mode == "success_unverified":
            return {"ok": True}
        cls.apply_write(awb, action, payload)
        if action == "prepaid":
            return {"payment_link": "https://pay.example/link"}
        return {"ok": True}

    async def get_shipment(self, awb: str) -> dict:
        cls = type(self)
        cls.shipment_calls += 1
        return cls.projections.get(awb, cls.base_shipment(awb))


@pytest.fixture
def workflow_db(monkeypatch, tmp_path):
    monkeypatch.setattr(workflow.settings, "app_encryption_key", Fernet.generate_key().decode())
    engine = create_engine(
        f"sqlite:///{tmp_path / 'workflow.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(workflow, "TmsClient", ProjectionTmsClient)
    ProjectionTmsClient.reset()
    with session_factory() as db:
        yield db
    engine.dispose()


@pytest.mark.parametrize(
    "language,date_text,slot,confirm,expected_word",
    [
        ("en", "{date}", "morning", "Yes, correct", "scheduled"),
        ("hi", "{date}", "सुबह", "हाँ, सही है", "तय"),
        ("hinglish", "{date}", "dopahar", "Haan sahi hai", "schedule"),
        ("ta", "{date}", "மாலை", "ஆம், சரி", "திட்டமிடப்பட்டது"),
    ],
)
def test_reattempt_works_in_all_supported_languages(
    workflow_db, language, date_text, slot, confirm, expected_word
):
    ndr = _ndr(f"LANG-{language}", language=language)
    conversation, _ = workflow.start_conversation(workflow_db, ndr, "test-key")
    assert conversation.language == language

    import asyncio

    date = _valid_date()
    first = asyncio.run(
        workflow.handle_customer_message(
            workflow_db, conversation.id, f"{date_text.format(date=date)} {slot}"
        )
    )
    assert len(first) == 1
    assert workflow_db.get(Conversation, conversation.id).phase == "confirming"
    assert ProjectionTmsClient.writes == []

    confirmed = asyncio.run(workflow.handle_customer_message(workflow_db, conversation.id, confirm))
    assert len(confirmed) == 1
    assert expected_word in confirmed[0]
    action = workflow_db.scalar(
        select(ActionRecord).where(ActionRecord.conversation_id == conversation.id)
    )
    assert action is not None and action.status == "completed"
    assert action.action_type == "reattempt"
    assert action.payload["date"] == date
    assert action.payload["slot"] == {
        "सुबह": "morning",
        "dopahar": "afternoon",
        "மாலை": "evening",
    }.get(slot, slot)
    assert ProjectionTmsClient.writes[0]["action"] == "reattempt"


def test_prepaid_flow_confirms_and_returns_payment_link(workflow_db):
    import asyncio

    conversation, _ = workflow.start_conversation(
        workflow_db, _ndr("COD-1", reason="COD_NOT_READY"), "test-key"
    )
    first = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "I can pay online")
    )
    assert "confirm" in first[0].lower()
    confirmed = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "Yes, confirm prepaid")
    )
    assert "https://pay.example/link" in confirmed[0]
    action = workflow_db.scalar(
        select(ActionRecord).where(ActionRecord.conversation_id == conversation.id)
    )
    assert action is not None and action.status == "completed" and action.action_type == "prepaid"
    assert workflow_db.get(Conversation, conversation.id).status == "resolved"


def test_refusal_clarifies_once_then_confirms_rto(workflow_db):
    conversation, _ = workflow.start_conversation(
        workflow_db, _ndr("RTO-1", reason="CUSTOMER_REFUSED"), "test-key"
    )
    clarify = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "what do you mean?")
    )
    assert "confirm" in clarify[0].lower()
    assert ProjectionTmsClient.writes == []

    wants = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "I want delivery")
    )
    assert "day" in wants[0].lower() or "slot" in wants[0].lower()

    first = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "I don't want it, return it")
    )
    assert "confirm" in first[0].lower()
    confirmed = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "Yes, correct")
    )
    assert "return" in confirmed[0].lower() or "marked" in confirmed[0].lower()
    action = workflow_db.scalar(
        select(ActionRecord).where(ActionRecord.conversation_id == conversation.id)
    )
    assert action is not None and action.action_type == "rto" and action.status == "completed"


def test_never_ordered_requires_clarification_and_customer_confirm_before_rto(workflow_db):
    conversation, _ = workflow.start_conversation(
        workflow_db, _ndr("RTO-NEVER-ORDERED", reason="CUSTOMER_REFUSED"), "test-key"
    )

    clarification = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "I never ordered this")
    )
    assert "schedule another delivery" in clarification[0].lower()
    assert "or return" in clarification[0].lower()
    assert conversation.phase == "clarifying_refusal"
    assert conversation.pending_action is None
    assert ProjectionTmsClient.writes == []

    proposed = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "I don't want it; return it")
    )
    assert "confirm" in proposed[0].lower()
    assert conversation.pending_action["type"] == "rto"
    assert ProjectionTmsClient.writes == []

    completed = asyncio.run(workflow.handle_customer_message(workflow_db, conversation.id, "yes"))
    action = workflow_db.scalar(
        select(ActionRecord).where(ActionRecord.conversation_id == conversation.id)
    )
    assert "return" in completed[0].lower()
    assert action is not None and action.action_type == "rto" and action.status == "completed"
    assert len(ProjectionTmsClient.writes) == 1


def test_unresolved_refusal_hands_off_after_one_clarification(workflow_db):
    conversation, _ = workflow.start_conversation(
        workflow_db, _ndr("RTO-AMBIGUOUS", reason="CUSTOMER_REFUSED"), "test-key"
    )
    asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "I never ordered this")
    )

    reply = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "I'm not sure")
    )

    assert "support team" in reply[0].lower()
    assert conversation.status == "needs_human"
    assert conversation.human_takeover
    assert ProjectionTmsClient.writes == []


def test_invalid_sunday_and_expired_dates_are_rejected(workflow_db):
    conversation, _ = workflow.start_conversation(workflow_db, _ndr("DATE-1"), "test-key")
    today = datetime.now(IST).date()
    # Use an explicitly old date and the next Sunday date to cover both validation branches.
    old = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "2020-01-01 morning")
    )
    assert "today through three days" in old[0].lower()
    assert ProjectionTmsClient.writes == []
    explicit_sunday = (today + timedelta(days=(6 - today.weekday()) % 7)).isoformat()
    reply = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, f"{explicit_sunday} morning")
    )
    assert "today through three days" in reply[0].lower()
    assert ProjectionTmsClient.writes == []


def test_valid_today_through_three_days_boundary_and_invalid_negative_confirmation(workflow_db):
    import asyncio

    conversation, _ = workflow.start_conversation(workflow_db, _ndr("DATE-2"), "test-key")
    today = datetime.now(IST).date()
    valid = None
    for offset in range(0, 4):
        candidate = today + timedelta(days=offset)
        if candidate.weekday() != 6:
            valid = candidate
            break
    assert valid is not None
    first = asyncio.run(
        workflow.handle_customer_message(
            workflow_db, conversation.id, f"{valid.isoformat()} afternoon"
        )
    )
    assert "confirm" in first[0].lower()
    asyncio.run(workflow.handle_customer_message(workflow_db, conversation.id, "No, cancel it"))
    assert ProjectionTmsClient.writes == []
    assert workflow_db.get(Conversation, conversation.id).pending_action is None


def test_reminder_is_sent_once_and_cancelled_by_customer_reply(workflow_db):
    import asyncio

    conversation, _ = workflow.start_conversation(workflow_db, _ndr("REM-1"), "test-key")
    conversation.next_reminder_at = workflow.utcnow() - timedelta(minutes=1)
    workflow_db.commit()
    assert workflow.mark_reminders(workflow_db) == 1
    workflow_db.refresh(conversation)
    assert conversation.reminder_count == 1
    assert conversation.status == "needs_human"
    assert conversation.next_reminder_at is None
    # Even if a stale due timestamp is set, the persistent counter prevents another reminder.
    conversation.next_reminder_at = workflow.utcnow() - timedelta(minutes=1)
    workflow_db.commit()
    assert workflow.mark_reminders(workflow_db) == 0
    assistant_messages = [
        message
        for message in workflow_db.scalars(
            select(Message).where(
                Message.conversation_id == conversation.id, Message.role == "assistant"
            )
        )
        if "checking in" in message.text.lower()
    ]
    assert len(assistant_messages) == 1

    second, _ = workflow.start_conversation(
        workflow_db, _ndr("REM-2", phone="9000000001"), "test-key"
    )
    asyncio.run(workflow.handle_customer_message(workflow_db, second.id, "hello"))
    workflow_db.refresh(second)
    assert second.next_reminder_at is None
    assert workflow.mark_reminders(workflow_db) == 0


def test_stop_write_failure_still_suppresses_locally(workflow_db):
    import asyncio

    ProjectionTmsClient.mode = "definitive_fail"
    conversation, _ = workflow.start_conversation(
        workflow_db, _ndr("STOP-FAIL", phone="9111111111"), "test-key"
    )
    reply = asyncio.run(workflow.handle_customer_message(workflow_db, conversation.id, "STOP"))
    assert "opted out" in reply[0].lower()
    workflow_db.refresh(conversation)
    assert conversation.opted_out is True
    assert conversation.status == "opted_out"
    shipment = workflow_db.get(Shipment, "STOP-FAIL")
    assert workflow_db.get(CustomerSuppression, shipment.customer_key_hash) is not None
    action = workflow_db.scalar(
        select(ActionRecord).where(ActionRecord.conversation_id == conversation.id)
    )
    assert action is not None and action.status == "failed"
    event_types = {
        event.event_type
        for event in workflow_db.scalars(
            select(TimelineEvent).where(TimelineEvent.awb == "STOP-FAIL")
        )
    }
    assert "opt_out.write_failed" in event_types
    # Later inbound messages must not trigger more writes or replies.
    later = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "reschedule tomorrow")
    )
    assert later == []
    assert len(ProjectionTmsClient.writes) == 1

    second, opening = workflow.start_conversation(
        workflow_db, _ndr("STOP-FAIL-2", phone="9111111111"), "test-key"
    )
    assert opening is None
    assert second.status == "opted_out"


def test_lost_response_reconciles_via_timeline_without_duplicate_write(workflow_db):
    import asyncio

    ProjectionTmsClient.mode = "timeout_after_apply"
    conversation, _ = workflow.start_conversation(workflow_db, _ndr("LOST-1"), "test-key")
    date = _valid_date()
    asyncio.run(workflow.handle_customer_message(workflow_db, conversation.id, f"{date} evening"))
    reply = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "Yes, correct")
    )
    assert "scheduled" in reply[0].lower()
    workflow_db.refresh(conversation)
    assert conversation.status == "resolved"
    action = workflow_db.scalar(
        select(ActionRecord).where(ActionRecord.conversation_id == conversation.id)
    )
    assert action is not None and action.status == "completed"
    assert action.response["reconciled"] is True
    assert len(ProjectionTmsClient.writes) == 1


def test_unverified_write_becomes_human_review_and_reconciles_later(workflow_db):
    import asyncio

    ProjectionTmsClient.mode = "success_unverified"
    conversation, _ = workflow.start_conversation(workflow_db, _ndr("UNVERIFIED-1"), "test-key")
    date = _valid_date()
    asyncio.run(workflow.handle_customer_message(workflow_db, conversation.id, f"{date} morning"))
    reply = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "Yes, correct")
    )
    assert "couldn't confirm" in reply[0].lower()
    workflow_db.refresh(conversation)
    assert conversation.status == "needs_human"
    assert conversation.human_takeover is True
    action = workflow_db.scalar(
        select(ActionRecord).where(ActionRecord.conversation_id == conversation.id)
    )
    assert action is not None and action.status == "unknown"
    # A subsequent customer "yes" must not blindly write again while in human review.
    again = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "Yes, correct")
    )
    assert again == []
    assert len(ProjectionTmsClient.writes) == 1

    ProjectionTmsClient.apply_write("UNVERIFIED-1", "reattempt", {"date": date, "slot": "morning"})
    result = asyncio.run(workflow.reconcile_pending_actions(workflow_db))
    assert result == {"checked": 1, "reconciled": 1, "still_pending": 0}
    workflow_db.refresh(conversation)
    workflow_db.refresh(action)
    assert action.status == "completed"
    assert conversation.status == "resolved"
    assert conversation.human_takeover is False


def test_duplicate_recovery_action_is_blocked_across_conversations(workflow_db):
    import asyncio

    first, _ = workflow.start_conversation(workflow_db, _ndr("DUP-1"), "test-key")
    date = _valid_date()
    asyncio.run(workflow.handle_customer_message(workflow_db, first.id, f"{date} morning"))
    asyncio.run(workflow.handle_customer_message(workflow_db, first.id, "yes"))
    assert len(ProjectionTmsClient.writes) == 1

    second, opening = workflow.start_conversation(workflow_db, _ndr("DUP-1"), "test-key")
    assert opening is not None
    other_date = _valid_date(2)
    asyncio.run(workflow.handle_customer_message(workflow_db, second.id, f"{other_date} evening"))
    blocked = asyncio.run(workflow.handle_customer_message(workflow_db, second.id, "yes"))
    assert "already been processed" in blocked[0].lower()
    assert len(ProjectionTmsClient.writes) == 1
    assert workflow_db.get(Conversation, second.id).status == "resolved"


@pytest.mark.parametrize("mode", ["rate_limited", "timeout_no_apply"])
def test_tms_failure_never_reports_success(workflow_db, mode):
    import asyncio

    ProjectionTmsClient.mode = mode
    conversation, _ = workflow.start_conversation(workflow_db, _ndr(f"FAIL-{mode}"), "test-key")
    date = _valid_date()
    asyncio.run(workflow.handle_customer_message(workflow_db, conversation.id, f"{date} morning"))
    reply = asyncio.run(workflow.handle_customer_message(workflow_db, conversation.id, "yes"))
    assert "couldn't confirm" in reply[0].lower()
    workflow_db.refresh(conversation)
    assert conversation.status == "needs_human"
    action = workflow_db.scalar(
        select(ActionRecord).where(ActionRecord.conversation_id == conversation.id)
    )
    assert action is not None and action.status == "unknown"


def test_brand_policy_limits_and_stop(workflow_db, monkeypatch):
    import asyncio

    from app.config import BrandPolicy

    policy = BrandPolicy(tone="warm", languages={"en"}, actions=set())
    monkeypatch.setattr(workflow.settings, "brand_policies", {"Test brand": policy})
    conv, opening = workflow.start_conversation(workflow_db, _ndr("POLICY"), "key")
    assert opening.startswith("Hello!")
    asyncio.run(
        workflow._commit_action(
            workflow_db, conv, conv.shipment, ProjectionTmsClient(), "reattempt", {}
        )
    )
    assert conv.human_takeover and not ProjectionTmsClient.writes
    other, text = workflow.start_conversation(workflow_db, _ndr("POLICY2", language="ta"), "key")
    assert other.human_takeover and text is None
    asyncio.run(workflow.handle_customer_message(workflow_db, other.id, "STOP"))
    assert other.opted_out


def test_address_pin_before_landmark_is_retained_and_corrections_need_confirmation(workflow_db):
    import asyncio

    conversation, _ = workflow.start_conversation(
        workflow_db, _ndr("ADDRESS-ORDER", reason="ADDRESS_ISSUE"), "test-key"
    )

    def send(message):
        return asyncio.run(workflow.handle_customer_message(workflow_db, conversation.id, message))

    first = send("Postal code is 411021, Flat 4 Cedar Apartments, near City Library")
    assert "411021" in first[0]
    assert conversation.pending_action["landmark"] == "City Library"
    assert conversation.pending_action["line1"] == "Flat 4 Cedar Apartments"

    corrected = send("Yes, PIN code is 411022")
    assert "411022" in corrected[0]
    assert not ProjectionTmsClient.writes
    send("Yes, correct")
    assert ProjectionTmsClient.pincode_calls == ["411021", "411022"]
    assert ProjectionTmsClient.writes[0]["payload"]["pincode"] == "411022"
