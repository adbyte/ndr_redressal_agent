import asyncio
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app import llm, metrics, workflow
from app.db import Base
from app.models import ActionRecord, CustomerSuppression, TimelineEvent
from app.security import mask_sensitive_text

IST = ZoneInfo("Asia/Kolkata")


def _valid_date(offset: int = 1) -> str:
    day = datetime.now(IST).date() + timedelta(days=offset)
    while day.weekday() == 6:
        day += timedelta(days=1)
    return day.isoformat()


def _interpretation(**overrides):
    data = {
        "intent": "reattempt",
        "confidence": 0.95,
        "language": "en",
        "entities": {"date": None, "slot": None, "pincode": None},
        "customer_confirmation": "not_yet",
        "opt_out": False,
        "abuse": False,
        "needs_clarification": False,
    }
    data.update(overrides)
    return llm.IntentInterpretation.model_validate(data)


def _ndr(awb: str, reason: str = "CUSTOMER_NOT_REACHABLE", phone: str = "9876543210") -> dict:
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": "Test brand",
        "reason_code": reason,
        "customer": {"preferred_language": "en", "phone": phone},
        "address": {"city": "Pune", "pincode": "411001"},
    }


class FakeTms:
    writes: list[dict] = []

    def __init__(self, *_args, **_kwargs):
        pass

    async def check_pincode(self, pincode: str) -> dict:
        return {"pincode": pincode, "serviceable": pincode != "999999"}

    async def write_action(self, awb, action, payload, *, idempotency_key):
        type(self).writes.append(
            {
                "awb": awb,
                "action": action,
                "payload": dict(payload or {}),
                "idempotency_key": idempotency_key,
            }
        )
        return {"ok": True}


@pytest.fixture
def workflow_db(monkeypatch, tmp_path):
    monkeypatch.setattr(workflow.settings, "app_encryption_key", Fernet.generate_key().decode())
    monkeypatch.setattr(workflow.settings, "llm_provider", "deterministic")
    engine = create_engine(
        f"sqlite:///{tmp_path / 'llm-workflow.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(workflow, "TmsClient", FakeTms)
    FakeTms.writes = []
    with session_factory() as db:
        yield db
    engine.dispose()


class ScriptedProvider(llm.LLMProvider):
    def __init__(self, name: str, results: list[object], model: str = "fake-model"):
        self.name = name
        self.model = model
        self.results = list(results)
        self.calls: list[tuple[str, llm.InterpretationContext]] = []

    def available(self) -> bool:
        return True

    async def interpret(self, text, context):
        self.calls.append((text, context))
        outcome = self.results.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        assert isinstance(outcome, llm.ProviderResult)
        return outcome


def _gemini_success(content: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [{"content": {"parts": [{"text": content}]}}],
            "usageMetadata": {"promptTokenCount": 42, "candidatesTokenCount": 33},
        },
    )


def test_intent_schema_is_strict_and_requires_all_fields():
    valid = _interpretation()
    assert valid.intent == "reattempt"
    assert valid.entities.date is None

    with pytest.raises(ValidationError):
        llm.IntentInterpretation.model_validate(
            {
                "intent": "reattempt",
                "confidence": 0.9,
                "language": "en",
                "entities": {},
                "customer_confirmation": "not_yet",
                "opt_out": False,
                "abuse": False,
                "needs_clarification": False,
                "unexpected": True,
            }
        )
    with pytest.raises(ValidationError):
        _interpretation(confidence=1.4)
    with pytest.raises(ValidationError):
        _interpretation(entities={"date": "two days from now", "slot": None, "pincode": None})
    partial = {
        "intent": "reattempt",
        "confidence": 0.9,
        "language": "en",
        "entities": {},
        "customer_confirmation": "not_yet",
        "opt_out": False,
        "abuse": False,
    }
    with pytest.raises(ValidationError):
        llm.IntentInterpretation.model_validate(partial)


def test_redaction_removes_pii_before_model_calls_and_hosted_skips_addresses():
    raw = (
        "Please call +91 98765-43210 or email a.b@example.com about Flat 7, Palm Apartments "
        "near SBI ATM pincode 560038. Link https://pay.example/secret"
    )
    redacted = llm.redact_for_model(raw, ["Palm Apartments"])
    for forbidden in (
        "98765-43210",
        "a.b@example.com",
        "560038",
        "https://pay.example/secret",
        "Palm Apartments",
    ):
        assert forbidden not in redacted
    assert llm.contains_address_like(raw) is True

    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        content = json.dumps(
            {
                "intent": "question",
                "confidence": 0.91,
                "language": "en",
                "entities": {"date": None, "slot": None, "pincode": None},
                "customer_confirmation": "not_yet",
                "opt_out": False,
                "abuse": False,
                "needs_clarification": False,
            }
        )
        return _gemini_success(content)

    provider = llm.GeminiProvider(
        api_key="test-secret-key",
        model="gemini-test",
        base_url="https://gemini.example/v1beta",
        transport=httpx.MockTransport(handler),
    )
    context = llm.InterpretationContext(
        language="en",
        reason_code="CUSTOMER_NOT_REACHABLE",
        phase="collecting",
        pending_type=None,
        today_ist=datetime.now(IST).date(),
    )
    non_address = (
        "Please call +91 98765-43210 or email a.b@example.com about my delivery. https://x.test"
    )
    result = asyncio.run(provider.interpret(non_address, context))
    assert result.interpretation.intent == "question"
    assert len(captured) == 1
    body_text = captured[0].content.decode("utf-8")
    assert "98765-43210" not in body_text
    assert "a.b@example.com" not in body_text
    assert "https://x.test" not in body_text
    assert "[PHONE]" in body_text
    assert "x-goog-api-key" in captured[0].headers
    assert captured[0].url.path.endswith("/models/gemini-test:generateContent")

    with pytest.raises(llm.SensitiveContentSkipped):
        asyncio.run(
            provider.interpret("Flat 302, Shanti Apartments, near SBI ATM, pincode 560038", context)
        )
    assert len(captured) == 1


def test_ollama_provider_redacts_input_and_repairs_invalid_json_once():
    captured: list[dict] = []
    responses = [
        httpx.Response(200, json={"message": {"content": "not json"}}),
        httpx.Response(
            200,
            json={
                "message": {
                    "content": json.dumps(
                        {
                            "intent": "reattempt",
                            "confidence": 0.93,
                            "language": "hinglish",
                            "entities": {"date": _valid_date(), "slot": "evening", "pincode": None},
                            "customer_confirmation": "not_yet",
                            "opt_out": False,
                            "abuse": False,
                            "needs_clarification": False,
                        }
                    )
                },
                "prompt_eval_count": 10,
                "eval_count": 20,
            },
        ),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8")))
        return responses[min(len(captured) - 1, len(responses) - 1)]

    provider = llm.OllamaProvider(
        model="small-local",
        base_url="http://ollama.local:11434",
        timeout_seconds=2.0,
        transport=httpx.MockTransport(handler),
    )
    context = llm.InterpretationContext(
        language="hinglish",
        reason_code="CUSTOMER_NOT_REACHABLE",
        phase="collecting",
        pending_type=None,
        today_ist=datetime.now(IST).date(),
    )
    result = asyncio.run(provider.interpret("kal shaam ko bhej do, call 9876543210", context))
    assert result.interpretation.entities.slot == "evening"
    assert result.prompt_tokens == 10 and result.completion_tokens == 20
    assert len(captured) == 2
    assert captured[0]["think"] is False
    assert captured[0]["stream"] is False
    assert captured[0]["format"]["type"] == "object"
    assert captured[0]["format"]["properties"]["intent"]["type"] == "string"
    assert "payment" in captured[0]["format"]["properties"]["question_topic"]["enum"]
    assert "nullable" not in json.dumps(captured[0]["format"])
    hosted_schema = llm.interpretation_json_schema()
    assert hosted_schema["type"] == "OBJECT"
    assert "payment" in hosted_schema["properties"]["question_topic"]["enum"]
    messages_text = json.dumps(captured[0]["messages"], ensure_ascii=False)
    assert "9876543210" not in messages_text
    assert "[PHONE]" in messages_text
    assert "schema" in captured[1]["messages"][-1]["content"].lower()


def test_ollama_timeout_is_safe_provider_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    provider = llm.OllamaProvider(
        model="small-local",
        base_url="http://ollama.local:11434",
        timeout_seconds=0.1,
        transport=httpx.MockTransport(handler),
    )
    context = llm.InterpretationContext(
        language="en",
        reason_code="CUSTOMER_NOT_REACHABLE",
        phase="collecting",
        pending_type=None,
        today_ist=datetime.now(IST).date(),
    )
    with pytest.raises(llm.LLMProviderError) as exc:
        asyncio.run(provider.interpret("hello", context))
    assert exc.value.code == "timeout"


def test_provider_ladder_escalates_on_error_and_low_confidence():
    metrics.reset()
    busy = ScriptedProvider("ollama", [llm.LLMProviderError("timeout")])
    unsure = ScriptedProvider(
        "small-local",
        [llm.ProviderResult(_interpretation(intent="human_handoff", confidence=0.2))],
    )
    accepted = ScriptedProvider(
        "gemini",
        [llm.ProviderResult(_interpretation(intent="reattempt", confidence=0.95))],
    )
    context = llm.InterpretationContext(
        language="en",
        reason_code="CUSTOMER_NOT_REACHABLE",
        phase="collecting",
        pending_type=None,
        today_ist=datetime.now(IST).date(),
    )
    decision = asyncio.run(
        llm.interpret_with_models(
            "ambiguous message with 9876543210",
            context,
            providers=[busy, unsure, accepted],
        )
    )
    assert decision is not None
    assert decision.interpretation is not None and decision.interpretation.intent == "reattempt"
    assert decision.provider == "gemini"
    outcomes = [attempt["outcome"] for attempt in decision.attempts]
    assert outcomes == ["error", "rejected", "accepted"]
    assert decision.attempts[1]["reason"] == "low_confidence"
    assert all("9876543210" not in str(attempt) for attempt in decision.attempts)
    snapshot = metrics.snapshot()
    assert snapshot["labeled"]["model_requests_total"]["ollama:error"] == 1.0
    assert snapshot["labeled"]["model_requests_total"]["small-local:rejected"] == 1.0
    assert snapshot["labeled"]["model_requests_total"]["gemini:accepted"] == 1.0
    assert snapshot["counters"]["model_errors_total"] == 1.0


def test_workflow_uses_model_for_ambiguous_message_then_requires_confirmation(
    workflow_db, monkeypatch
):
    date = _valid_date()
    provider = ScriptedProvider(
        "small-local",
        [
            llm.ProviderResult(
                _interpretation(
                    intent="reattempt",
                    confidence=0.94,
                    entities={"date": date, "slot": "afternoon", "pincode": None},
                )
            )
        ],
    )
    monkeypatch.setattr(workflow.llm, "providers_from_settings", lambda: [provider])
    conversation, _ = workflow.start_conversation(workflow_db, _ndr("LLM-REATTEMPT"), "test-key")
    message = "please arrange it for the following business day in the second half"
    reply = asyncio.run(workflow.handle_customer_message(workflow_db, conversation.id, message))
    assert "confirm" in reply[0].lower()
    assert date in reply[0]
    assert "afternoon" in reply[0].lower()
    assert FakeTms.writes == []
    workflow_db.refresh(conversation)
    assert conversation.phase == "confirming"
    assert conversation.pending_action["type"] == "reattempt"
    assert conversation.pending_action["payload"]["date"] == date
    assert conversation.clarification_attempts == 0
    assert len(provider.calls) == 1

    decisions = workflow_db.scalars(
        select(TimelineEvent).where(
            TimelineEvent.conversation_id == conversation.id,
            TimelineEvent.event_type == "agent.decision",
        )
    ).all()
    audit = decisions[-1].detail
    assert audit["llm"]["provider"] == "small-local"
    assert audit["llm"]["model"] == "fake-model"
    assert audit["llm"]["prompt_version"] == llm.PROMPT_VERSION
    assert audit["llm"]["resolution"] == "model"
    assert message not in json.dumps(audit)

    confirmed = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "Yes, correct")
    )
    assert "scheduled" in confirmed[0].lower()
    assert len(FakeTms.writes) == 1
    assert FakeTms.writes[0]["action"] == "reattempt"
    assert FakeTms.writes[0]["payload"]["date"] == date
    action = workflow_db.scalar(
        select(ActionRecord).where(ActionRecord.conversation_id == conversation.id)
    )
    assert action is not None and action.status == "completed"


def test_workflow_rejects_low_confidence_and_hands_off_after_repeated_failures(
    workflow_db, monkeypatch
):
    provider = ScriptedProvider(
        "small-local",
        [
            llm.ProviderResult(_interpretation(confidence=0.2)),
            llm.ProviderResult(_interpretation(confidence=0.3)),
        ],
    )
    monkeypatch.setattr(workflow.llm, "providers_from_settings", lambda: [provider])
    conversation, _ = workflow.start_conversation(workflow_db, _ndr("LLM-HANDOFF"), "test-key")
    first = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "hmm maybe something")
    )
    assert "could you tell me" in first[0].lower()
    workflow_db.refresh(conversation)
    assert conversation.status == "active"
    assert conversation.human_takeover is False
    assert conversation.clarification_attempts == 1

    second = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "whatever you think")
    )
    assert "support team" in second[0].lower()
    workflow_db.refresh(conversation)
    assert conversation.status == "needs_human"
    assert conversation.human_takeover is True
    assert conversation.clarification_attempts == 2
    assert FakeTms.writes == []
    events = workflow_db.scalars(
        select(TimelineEvent).where(TimelineEvent.conversation_id == conversation.id)
    ).all()
    handoffs = [event for event in events if event.event_type == "conversation.human_handoff"]
    assert len(handoffs) == 1
    assert handoffs[0].detail["reason"] == "repeated_unresolved"
    assert any(
        event.event_type == "agent.decision"
        and event.detail.get("llm", {}).get("outcome") == "rejected"
        for event in events
    )


def test_workflow_model_opt_out_performs_suppression_and_tms_action(workflow_db, monkeypatch):
    provider = ScriptedProvider(
        "small-local",
        [llm.ProviderResult(_interpretation(intent="opt_out", confidence=0.99, opt_out=True))],
    )
    monkeypatch.setattr(workflow.llm, "providers_from_settings", lambda: [provider])
    conversation, _ = workflow.start_conversation(
        workflow_db, _ndr("LLM-OPTOUT", phone="9123456780"), "test-key"
    )
    reply = asyncio.run(
        workflow.handle_customer_message(
            workflow_db, conversation.id, "please ensure nobody contacts me again"
        )
    )
    assert "opted out" in reply[0].lower()
    workflow_db.refresh(conversation)
    assert conversation.opted_out is True
    assert conversation.status == "opted_out"
    assert [write["action"] for write in FakeTms.writes] == ["opt_out"]
    shipment = conversation.shipment
    assert workflow_db.get(CustomerSuppression, shipment.customer_key_hash) is not None


def test_workflow_model_confirmation_commits_pending_action_and_decline_cancels(
    workflow_db, monkeypatch
):
    date = _valid_date()
    provider = ScriptedProvider(
        "small-local",
        [
            llm.ProviderResult(_interpretation(confidence=0.96, customer_confirmation="confirmed")),
            llm.ProviderResult(
                _interpretation(
                    intent="reattempt", confidence=0.96, customer_confirmation="declined"
                )
            ),
        ],
    )
    monkeypatch.setattr(workflow.llm, "providers_from_settings", lambda: [provider])
    conversation, _ = workflow.start_conversation(workflow_db, _ndr("LLM-CONFIRM"), "test-key")
    asyncio.run(workflow.handle_customer_message(workflow_db, conversation.id, f"{date} afternoon"))
    confirmed = asyncio.run(
        workflow.handle_customer_message(
            workflow_db, conversation.id, "kindly proceed with that plan"
        )
    )
    assert "scheduled" in confirmed[0].lower()
    assert len(FakeTms.writes) == 1
    assert FakeTms.writes[0]["action"] == "reattempt"
    workflow_db.refresh(conversation)
    assert conversation.status == "resolved"

    second, _ = workflow.start_conversation(
        workflow_db, _ndr("LLM-DECLINE", phone="9000000002"), "test-key"
    )
    asyncio.run(workflow.handle_customer_message(workflow_db, second.id, f"{date} morning"))
    declined = asyncio.run(
        workflow.handle_customer_message(
            workflow_db, second.id, "kindly do not go ahead with that plan"
        )
    )
    assert declined
    workflow_db.refresh(second)
    assert second.pending_action is None
    assert len(FakeTms.writes) == 1


def test_gemini_first_uses_correction_without_confirming_an_old_slot(workflow_db, monkeypatch):
    monkeypatch.setattr(workflow.settings, "llm_provider", "gemini")
    first_date = _valid_date()
    provider = ScriptedProvider(
        "gemini",
        [
            llm.ProviderResult(
                _interpretation(
                    intent="reattempt",
                    confidence=0.97,
                    language="hinglish",
                    entities=llm.IntentEntities(slot="evening"),
                    customer_confirmation="confirmed",
                )
            )
        ],
    )
    conversation, _ = workflow.start_conversation(workflow_db, _ndr("LLM-CORRECTION"), "test-key")
    conversation.phase = "confirming"
    conversation.pending_action = {
        "type": "reattempt",
        "payload": {"date": first_date, "slot": "morning"},
    }
    workflow_db.commit()
    monkeypatch.setattr(workflow.llm, "providers_from_settings", lambda: [provider])
    changed = asyncio.run(
        workflow.handle_customer_message(
            workflow_db, conversation.id, "Haan, but morning nahi, evening kar dijiye."
        )
    )
    assert "evening" in changed[0]
    assert not FakeTms.writes
    asyncio.run(workflow.handle_customer_message(workflow_db, conversation.id, "Haan sahi hai"))
    assert len(FakeTms.writes) == 1
    assert conversation.status == "resolved"


def test_explicit_human_request_hands_off_without_calling_models(workflow_db, monkeypatch):
    called = False

    def providers():
        nonlocal called
        called = True
        return []

    monkeypatch.setattr(workflow.llm, "providers_from_settings", providers)
    conversation, _ = workflow.start_conversation(workflow_db, _ndr("HUMAN-1"), "test-key")
    reply = asyncio.run(
        workflow.handle_customer_message(
            workflow_db, conversation.id, "I want to talk to a real person please"
        )
    )
    assert "support team" in reply[0].lower()
    assert called is False
    workflow_db.refresh(conversation)
    assert conversation.status == "needs_human"
    assert conversation.human_takeover is True
    assert FakeTms.writes == []
    events = workflow_db.scalars(
        select(TimelineEvent).where(TimelineEvent.conversation_id == conversation.id)
    ).all()
    assert any(
        event.event_type == "conversation.human_handoff"
        and event.detail["reason"] == "customer_requested"
        for event in events
    )


def test_configuration_status_and_mask_do_not_leak_secrets(monkeypatch):
    monkeypatch.setattr(workflow.settings, "gemini_api_key", "super-secret-key")
    monkeypatch.setattr(workflow.settings, "gemini_model", "gemini-test")
    monkeypatch.setattr(workflow.settings, "ollama_model", "small-local")
    monkeypatch.setattr(workflow.settings, "llm_provider", "hybrid")
    status = llm.configuration_status()
    assert status["mode"] == "hybrid"
    assert status["hosted_configured"] is True
    assert "super-secret-key" not in json.dumps(status)
    masked = mask_sensitive_text("Call 9876543210 at flat 1, pincode 411001")
    assert "9876543210" not in masked and "411001" not in masked


def test_providers_from_settings_builds_local_then_hosted_only_when_configured(monkeypatch):
    monkeypatch.setattr(workflow.settings, "llm_provider", "hybrid")
    monkeypatch.setattr(workflow.settings, "ollama_model", "small-local")
    monkeypatch.setattr(workflow.settings, "gemini_api_key", "hosted-secret")
    providers = llm.providers_from_settings()
    assert [provider.name for provider in providers] == ["ollama", "gemini"]
    assert providers[0].model == "small-local"
    assert providers[1].model == workflow.settings.gemini_model

    monkeypatch.setattr(workflow.settings, "llm_provider", "ollama")
    assert [provider.name for provider in llm.providers_from_settings()] == ["ollama"]

    monkeypatch.setattr(workflow.settings, "llm_provider", "deterministic")
    assert llm.providers_from_settings() == []


def test_hosted_provider_skips_address_like_text_and_workflow_hands_off_when_only_hosted(
    workflow_db, monkeypatch
):
    transport_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal transport_calls
        transport_calls += 1
        raise AssertionError("hosted provider must not receive address-like text")

    hosted = llm.GeminiProvider(
        api_key="hosted-secret",
        model="gemini-test",
        base_url="https://gemini.example/v1beta",
        transport=httpx.MockTransport(handler),
    )
    monkeypatch.setattr(workflow.llm, "providers_from_settings", lambda: [hosted])
    conversation, _ = workflow.start_conversation(workflow_db, _ndr("HOSTED-ADDRESS"), "test-key")
    message = "Flat 302, Shanti Apartments, near SBI ATM, pincode 560038 - please handle it"
    first = asyncio.run(workflow.handle_customer_message(workflow_db, conversation.id, message))
    assert first
    assert transport_calls == 0
    workflow_db.refresh(conversation)
    assert conversation.status == "active"
    assert conversation.clarification_attempts == 1
    second = asyncio.run(workflow.handle_customer_message(workflow_db, conversation.id, message))
    assert "support team" in second[0].lower()
    assert transport_calls == 0
    workflow_db.refresh(conversation)
    assert conversation.status == "needs_human"
    assert conversation.human_takeover is True
    assert FakeTms.writes == []
    decisions = workflow_db.scalars(
        select(TimelineEvent).where(
            TimelineEvent.conversation_id == conversation.id,
            TimelineEvent.event_type == "agent.decision",
        )
    ).all()
    assert any(
        event.detail.get("llm", {}).get("outcome") == "skipped_sensitive" for event in decisions
    )


def test_stop_wins_over_conflicting_model_output(workflow_db, monkeypatch):
    provider = ScriptedProvider(
        "small-local",
        [llm.ProviderResult(_interpretation(intent="reattempt", confidence=0.99, opt_out=True))],
    )
    monkeypatch.setattr(workflow.llm, "providers_from_settings", lambda: [provider])
    conversation, _ = workflow.start_conversation(
        workflow_db, _ndr("STOP-MODEL", phone="9222222222"), "test-key"
    )
    # This phrasing is not an exact deterministic STOP phrase, so the model is
    # consulted and returns a conflicting reattempt+opt_out interpretation.
    reply = asyncio.run(
        workflow.handle_customer_message(
            workflow_db, conversation.id, "nobody should message this number ever again"
        )
    )
    assert "opted out" in reply[0].lower()
    workflow_db.refresh(conversation)
    assert conversation.opted_out is True
    assert conversation.status == "opted_out"
    assert [write["action"] for write in FakeTms.writes] == ["opt_out"]

    # An exact deterministic STOP must never reach a model provider.
    def unexpected_providers():
        raise AssertionError("STOP must be handled before model providers are consulted")

    monkeypatch.setattr(workflow.llm, "providers_from_settings", unexpected_providers)
    second, _ = workflow.start_conversation(
        workflow_db, _ndr("STOP-EXACT", phone="9333333333"), "test-key"
    )
    stopped = asyncio.run(workflow.handle_customer_message(workflow_db, second.id, "STOP"))
    assert "opted out" in stopped[0].lower()
    workflow_db.refresh(second)
    assert second.opted_out is True


def test_model_address_update_rejects_vague_text(workflow_db, monkeypatch):
    provider = ScriptedProvider(
        "small-local",
        [
            llm.ProviderResult(_interpretation(intent="address_update", confidence=0.93)),
            llm.ProviderResult(_interpretation(intent="address_update", confidence=0.93)),
        ],
    )
    monkeypatch.setattr(workflow.llm, "providers_from_settings", lambda: [provider])
    conversation, _ = workflow.start_conversation(
        workflow_db, _ndr("ADDRESS-VAGUE", phone="9444444444"), "test-key"
    )
    for vague in ("something is wrong with the destination, fix it", "please change it 2"):
        reply = asyncio.run(workflow.handle_customer_message(workflow_db, conversation.id, vague))
        assert "house number" in reply[0].lower()
        workflow_db.refresh(conversation)
        assert conversation.pending_action["type"] == "address_update"
        assert conversation.pending_action["line1"] is None
        assert conversation.pending_action["pincode"] is None
    assert FakeTms.writes == []


def test_model_reattempt_invalid_dates_cannot_write_and_commit_revalidates(
    workflow_db, monkeypatch
):
    today = datetime.now(IST).date()
    sunday = today + timedelta(days=(6 - today.weekday()) % 7)
    if sunday == today or (sunday - today).days > 3:
        sunday = today + timedelta(days=(6 - today.weekday()) % 7 + 7)
    tomorrow = today + timedelta(days=1)
    if tomorrow.weekday() == 6:
        tomorrow += timedelta(days=1)
    out_of_range = (today + timedelta(days=5)).isoformat()
    sunday_iso = sunday.isoformat()
    provider = ScriptedProvider(
        "small-local",
        [
            llm.ProviderResult(
                _interpretation(
                    intent="reattempt",
                    confidence=0.96,
                    entities={"date": out_of_range, "slot": "morning", "pincode": None},
                )
            ),
            llm.ProviderResult(
                _interpretation(
                    intent="reattempt",
                    confidence=0.96,
                    entities={"date": sunday_iso, "slot": "morning", "pincode": None},
                )
            ),
        ],
    )
    monkeypatch.setattr(workflow.llm, "providers_from_settings", lambda: [provider])
    conversation, _ = workflow.start_conversation(
        workflow_db, _ndr("BAD-DATE", phone="9555555555"), "test-key"
    )
    for _ in range(2):
        reply = asyncio.run(
            workflow.handle_customer_message(
                workflow_db, conversation.id, "please choose whatever you think is best"
            )
        )
        assert "today through three days" in reply[0].lower()
        workflow_db.refresh(conversation)
        assert conversation.phase == "collecting"
    assert FakeTms.writes == []

    # Defense in depth: even a direct confirmed commit revalidates date/slot.
    client = FakeTms()
    bad_reply = asyncio.run(
        workflow._commit_action(
            workflow_db,
            conversation,
            conversation.shipment,
            client,
            "reattempt",
            {"date": out_of_range, "slot": "evening", "note": "test"},
        )
    )
    assert "today through three days" in bad_reply.lower()
    assert FakeTms.writes == []

    valid_reply = asyncio.run(
        workflow._commit_action(
            workflow_db,
            conversation,
            conversation.shipment,
            client,
            "reattempt",
            {"date": tomorrow.isoformat(), "slot": "evening", "note": "test"},
        )
    )
    assert "scheduled" in valid_reply.lower()
    assert len(FakeTms.writes) == 1


def test_transcript_revision_and_bound_semantic_consent(workflow_db, monkeypatch):
    from scripts.evaluate_samples import _FrozenDateTime

    monkeypatch.setattr(workflow, "datetime", _FrozenDateTime)
    monkeypatch.setattr(workflow.settings, "llm_provider", "gemini")
    conv, _ = workflow.start_conversation(workflow_db, _ndr("REVISION"), "test-key")
    provider = ScriptedProvider("gemini", [])
    monkeypatch.setattr(llm, "providers_from_settings", lambda: [provider])

    def send(message, **fields):
        provider.results.append(llm.ProviderResult(_interpretation(language="hinglish", **fields)))
        return asyncio.run(workflow.handle_customer_message(workflow_db, conv.id, message))[0]

    send("kal subah", entities={"date": "2026-01-06", "slot": "morning"})
    first = conv.pending_action["version"]
    assert "dopahar" in send(
        "12 bje ke bad karna", entities={"slot": "afternoon"}, dialogue_act="revise"
    )
    second = conv.pending_action["version"]
    assert second != first
    assert provider.calls[-1][1].recent_decisions[-1]["slot"] == "morning"
    assert not FakeTms.writes
    for message, version in [("wahi kar do", first), ("only if possible", second)]:
        send(
            message,
            proposal_version=version,
            customer_confirmation="confirmed",
            dialogue_act="accept",
        )
        assert not FakeTms.writes
    send(
        "wahi kar do bhai",
        proposal_version=second,
        customer_confirmation="confirmed",
        dialogue_act="accept",
    )
    assert len(FakeTms.writes) == 1
    assert FakeTms.writes[0]["payload"]["slot"] == "afternoon"


def test_clock_privacy_and_context():
    assert not llm.contains_address_like("12 bje ke bad karna")
    for value in (
        "Flat 12 bje ke bad",
        "12 bje ke bad Sharma hospital ke peeche",
        "mera naam Test hai",
        "12 Green Residency",
    ):
        assert llm.contains_address_like(value)
    assert "1234" not in llm.redact_for_model("call (1234) 567 891")


def test_restoring_prior_proposal_requires_new_consent(workflow_db, monkeypatch):
    conv, _ = workflow.start_conversation(workflow_db, _ndr("RESTORE"), "test-key")
    for turn in (f"{_valid_date()} morning", "evening"):
        asyncio.run(workflow.handle_customer_message(workflow_db, conv.id, turn))
    version = conv.pending_action["version"]
    monkeypatch.setattr(workflow.settings, "llm_provider", "gemini")
    provider = ScriptedProvider(
        "gemini", [llm.ProviderResult(_interpretation(dialogue_act="restore"))]
    )
    monkeypatch.setattr(llm, "providers_from_settings", lambda: [provider])
    asyncio.run(workflow.handle_customer_message(workflow_db, conv.id, "the previous one please"))
    assert conv.pending_action["version"] != version
    assert conv.pending_action["payload"]["slot"] == "morning"
    assert not FakeTms.writes


def test_sunday_correction_retains_slot_without_old_consent(workflow_db, monkeypatch):
    from scripts.evaluate_samples import _FrozenDateTime

    monkeypatch.setattr(workflow, "datetime", _FrozenDateTime)
    conv, _ = workflow.start_conversation(workflow_db, _ndr("INVALID-REVISE"), "test-key")

    def send(text):
        return asyncio.run(workflow.handle_customer_message(workflow_db, conv.id, text))[0]

    send("tomorrow morning")
    send("Sunday afternoon")
    assert conv.phase == "collecting"
    assert not conv.pending_action["payload"].get("date")
    send("yes")
    assert not FakeTms.writes
    send("2026-01-07")
    assert conv.pending_action["payload"]["slot"] == "afternoon"
    assert conv.phase == "confirming"
    send("haa theek hai")
    assert FakeTms.writes[0]["payload"]["date"] == "2026-01-07"


def test_gemini_429_pauses_the_next_call(monkeypatch):
    calls = []
    monkeypatch.setattr(llm.GeminiProvider, "_cooldown", {})

    def rate_limit(request):
        calls.append(1)
        return httpx.Response(429, headers={"Retry-After": "20"})

    provider = llm.GeminiProvider(api_key="fake", transport=httpx.MockTransport(rate_limit))
    context = llm.InterpretationContext(
        "en", "CUSTOMER_NOT_REACHABLE", "initial", None, datetime.now(IST).date()
    )
    for error in ("http_429", "cooldown"):
        with pytest.raises(llm.LLMProviderError, match=error):
            asyncio.run(provider.interpret("tomorrow", context))
    assert len(calls) == 1


def test_roman_tamil_and_fallback_day_labels(monkeypatch):
    from scripts.evaluate_samples import _FrozenDateTime

    monkeypatch.setattr(workflow, "datetime", _FrozenDateTime)
    assert workflow._date_slot("naalai maalai") == ("2026-01-06", "evening")
    assert workflow._date_slot("07 Jan afternoon") == ("2026-01-07", "afternoon")


@pytest.mark.parametrize(
    "act,confirmation", [("ask", "declined"), ("conditional", "not_yet"), ("ask", "confirmed")]
)
def test_eta_detour_cannot_cancel_or_confirm(workflow_db, monkeypatch, act, confirmation):
    c, _ = workflow.start_conversation(workflow_db, _ndr("ETA"), "test-key")
    asyncio.run(workflow.handle_customer_message(workflow_db, c.id, f"{_valid_date()} afternoon"))
    before = c.pending_action.copy()
    monkeypatch.setattr(workflow.settings, "llm_provider", "gemini")
    provider = ScriptedProvider(
        "gemini",
        [
            llm.ProviderResult(
                _interpretation(
                    intent="question",
                    question_topic="timing",
                    dialogue_act=act,
                    customer_confirmation=confirmation,
                )
            )
        ],
    )
    monkeypatch.setattr(llm, "providers_from_settings", lambda: [provider])
    reply = asyncio.run(workflow.handle_customer_message(workflow_db, c.id, "What time exactly?"))
    assert "exact time" in reply[0]
    assert c.pending_action == before and c.phase == "confirming"
    assert not FakeTms.writes


def test_consent_can_restate_current_slot_but_not_another_action():
    from app import dialogue

    pending = {"type": "reattempt", "version": 4, "payload": {"slot": "afternoon"}}
    yes = _interpretation(
        dialogue_act="accept",
        proposal_version=4,
        customer_confirmation="confirmed",
        entities={"slot": "afternoon"},
    )
    assert dialogue.semantic_consent("dopahar mein kar dijiye", yes, pending)
    assert not dialogue.semantic_consent("dopahar mein kar dijiye", yes, {**pending, "version": 5})
    assert not dialogue.semantic_consent("yes", yes, {**pending, "payload": {"slot": "morning"}})
    assert not dialogue.direct_consent_matches("yes return", pending)
    assert not workflow._is_affirmative("yes change")


def test_address_missing_landmark_can_be_answered_without_label(workflow_db):
    conv, _ = workflow.start_conversation(
        workflow_db, _ndr("LANDMARK", reason="ADDRESS_ISSUE"), "test-key"
    )

    def send(text):
        return asyncio.run(workflow.handle_customer_message(workflow_db, conv.id, text))[0]

    assert "landmark" in send("Flat 17 Sample Heights, PIN 411001")
    assert "confirm" in send("Test Library")
    assert conv.pending_action["pincode"] == "411001"
    assert not FakeTms.writes
    send("yes")
    assert FakeTms.writes[0]["payload"]["landmark"] == "Test Library"


@pytest.mark.parametrize(
    "question,lang",
    [
        ("konsa order?", "hinglish"),
        ("kaun sa parcel", "hinglish"),
        ("which order?", "en"),
        ("कौन सा ऑर्डर?", "hi"),
        ("எந்த ஆர்டர்?", "ta"),
    ],
)
def test_order_question_recognition_is_not_payment_consent(workflow_db, question, lang):
    ndr = _ndr("COD-FACTS", reason="COD_NOT_READY")
    ndr["customer"]["preferred_language"] = lang
    ndr["items"] = [{"name": "Kurta", "qty": 2, "sku": "SECRET-SKU"}, {"name": "Scarf", "qty": 1}]
    c, opening = workflow.start_conversation(workflow_db, ndr, "test-key")
    assert "Kurta" in opening and "Test brand" in opening

    def send(text):
        return asyncio.run(workflow.handle_customer_message(workflow_db, c.id, text))[0]

    send("prepaid")
    workflow_db.expire_all()
    reply = send(question)
    assert "Kurta × 2" in reply and "Scarf" in reply and "SECRET-SKU" not in reply
    assert c.phase == "recognizing"
    send("yes")
    assert not FakeTms.writes and c.phase == "confirming"
    send("yes")
    assert len(FakeTms.writes) == 1 and FakeTms.writes[0]["action"] == "prepaid"


@pytest.mark.parametrize(
    "question",
    [
        "kya order kia tha exactly?",
        "what did I order exactly?",
    ],
)
def test_order_identity_question_is_distinct_from_price_question(workflow_db, question):
    ndr = _ndr("COD-PRICE", reason="COD_NOT_READY")
    ndr["customer"]["preferred_language"] = "hinglish"
    ndr["items"] = [{"name": "Cotton Kurta", "qty": 1}]
    conversation, _ = workflow.start_conversation(workflow_db, ndr, "test-key")

    def send(text):
        return asyncio.run(workflow.handle_customer_message(workflow_db, conversation.id, text))[0]

    identity_reply = send(question)
    assert "Cotton Kurta" in identity_reply
    assert "yaad hai" in identity_reply
    assert conversation.phase == "recognizing"

    amount_reply = send("kitne pese dene hai?")
    assert "total amount nahi dikh raha" in amount_reply
    assert "order details check kar lijiye" in amount_reply
    assert "yaad hai" not in amount_reply
    assert conversation.phase == "recognizing"
    assert not FakeTms.writes


def test_payment_question_preserves_a_pending_confirmation(workflow_db):
    conversation, _ = workflow.start_conversation(
        workflow_db, _ndr("PRICE-PENDING", reason="COD_NOT_READY"), "test-key"
    )
    date = _valid_date()
    asyncio.run(workflow.handle_customer_message(workflow_db, conversation.id, f"{date} evening"))
    pending = dict(conversation.pending_action)

    reply = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "kitne paise dene hain?")
    )[0]

    assert "total amount nahi dikh raha" in reply
    assert "confirm" in reply.lower()
    assert conversation.phase == "confirming"
    assert conversation.pending_action == pending
    assert not FakeTms.writes


def test_model_order_guess_does_not_replace_a_delivery_preference(workflow_db, monkeypatch):
    ndr = _ndr("PRICE-FOLLOWUP", reason="COD_NOT_READY")
    ndr["items"] = [{"name": "Cotton Kurta", "qty": 1}]
    conversation, _ = workflow.start_conversation(workflow_db, ndr, "test-key")
    asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "kya order kia tha?")
    )
    asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "kitne pese dene hai?")
    )

    monkeypatch.setattr(workflow.settings, "llm_provider", "gemini")
    provider = ScriptedProvider(
        "gemini",
        [
            llm.ProviderResult(
                _interpretation(intent="question", question_topic="order", dialogue_act="ask")
            )
        ],
    )
    monkeypatch.setattr(llm, "providers_from_settings", lambda: [provider])
    next_delivery_day = datetime.strptime(_valid_date(), "%Y-%m-%d").strftime("%A")
    reply = asyncio.run(
        workflow.handle_customer_message(
            workflow_db, conversation.id, f"{next_delivery_day} evening"
        )
    )[0]

    assert "confirm" in reply.lower()
    assert conversation.phase == "confirming"
    assert len(provider.calls) == 1
    assert not FakeTms.writes


def test_model_payment_topic_does_not_repeat_order_identification(workflow_db, monkeypatch):
    ndr = _ndr("MODEL-PRICE", reason="COD_NOT_READY")
    ndr["items"] = [{"name": "Cotton Kurta", "qty": 1}]
    conversation, _ = workflow.start_conversation(workflow_db, ndr, "test-key")
    monkeypatch.setattr(workflow.settings, "llm_provider", "gemini")
    provider = ScriptedProvider(
        "gemini",
        [
            llm.ProviderResult(
                _interpretation(
                    intent="question",
                    question_topic="payment",
                    dialogue_act="ask",
                    customer_confirmation="not_yet",
                )
            )
        ],
    )
    monkeypatch.setattr(llm, "providers_from_settings", lambda: [provider])

    reply = asyncio.run(
        workflow.handle_customer_message(
            workflow_db, conversation.id, "Can you tell me what remains to settle?"
        )
    )[0]

    assert "delivery record" in reply
    assert "yaad hai" not in reply
    assert conversation.phase == "initial"
    assert not FakeTms.writes


def test_model_cannot_skip_refusal_clarification(workflow_db, monkeypatch):
    conversation, _ = workflow.start_conversation(
        workflow_db, _ndr("RTO-MODEL", reason="CUSTOMER_REFUSED"), "test-key"
    )
    monkeypatch.setattr(workflow.settings, "llm_provider", "gemini")
    provider = ScriptedProvider(
        "gemini",
        [
            llm.ProviderResult(
                _interpretation(intent="rto", question_topic="other", dialogue_act="unclear")
            )
        ],
    )
    monkeypatch.setattr(llm, "providers_from_settings", lambda: [provider])

    reply = asyncio.run(
        workflow.handle_customer_message(workflow_db, conversation.id, "what do you mean?")
    )[0]

    assert "schedule another delivery" in reply.lower()
    assert conversation.phase == "clarifying_refusal"
    assert provider.calls == []
    assert not FakeTms.writes


def test_missing_item_and_legacy_order_lookup(workflow_db, monkeypatch):
    ndr = _ndr("FACTS-1234", reason="COD_NOT_READY")
    c, _ = workflow.start_conversation(workflow_db, ndr, "test-key")

    async def lookup(self, awb):
        return {**ndr, "items": [{"name": "Wrong item"}], "ndr_id": "another"}

    monkeypatch.setattr(FakeTms, "get_ndr", lookup, raising=False)

    def send(text):
        return asyncio.run(workflow.handle_customer_message(workflow_db, c.id, text))[0]

    reply = send("which product?")
    assert "Wrong item" not in reply and "1234" in reply and "FACTS-" not in reply

    async def matching(self, awb):
        return {**ndr, "items": [{"name": "Verified item"}]}

    monkeypatch.setattr(FakeTms, "get_ndr", matching)
    assert "Verified item" in send("which product?")
    send("no")
    assert c.human_takeover and not FakeTms.writes
