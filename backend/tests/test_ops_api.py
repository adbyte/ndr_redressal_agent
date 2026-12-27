import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app import main, workflow
from app.db import Base
from app.models import Conversation, Shipment
from app.tms import TmsError

IST = ZoneInfo("Asia/Kolkata")
OPS_HEADERS = {"X-Ops-Token": "test-ops-token"}


def _valid_date(offset: int = 1) -> str:
    day = datetime.now(IST).date() + timedelta(days=offset)
    while day.weekday() == 6:
        day += timedelta(days=1)
    return day.isoformat()


class FakeApiTmsClient:
    writes: list[tuple] = []
    mode: str = "ok"
    reason: str = "CUSTOMER_NOT_REACHABLE"
    language: str = "en"
    phone: str = "9876543210"

    def __init__(self, *_args, **_kwargs):
        pass

    async def get_ndr(self, awb: str):
        cls = type(self)
        if cls.mode == "not_found":
            raise TmsError("not found", status_code=404, code="not_found")
        if cls.mode == "auth":
            raise TmsError("invalid key", status_code=401, code="authentication_failed")
        if cls.mode == "rate_limited":
            raise TmsError("limited", status_code=429, code="rate_limited")
        return {
            "ndr_id": f"NDR-{awb}",
            "awb": awb,
            "brand": "Test brand",
            "reason_code": cls.reason,
            "attempt_no": 2,
            "attempted_at": datetime.now(IST).isoformat(),
            "payment_mode": "COD",
            "customer": {"preferred_language": cls.language, "phone": cls.phone},
            "address": {"city": "Pune", "pincode": "411001"},
        }

    async def check_pincode(self, pincode: str):
        return {"pincode": pincode, "valid": True, "serviceable": pincode != "999999"}

    async def write_action(self, awb, action, payload, *, idempotency_key):
        type(self).writes.append((awb, action, payload, idempotency_key))
        return {"ok": True, "action": action}

    async def create_sandbox_ndr(
        self, *, reason_code="CUSTOMER_NOT_REACHABLE", language="en", customer_name="Demo"
    ):
        return {
            "ndr_id": "NDR-DEMO-NEW",
            "awb": "DEMO-NEW-AWB",
            "brand": "Demo Brand",
            "reason_code": reason_code,
            "customer": {"preferred_language": language, "phone": "9123456789"},
            "address": {"city": "Pune", "pincode": "411001"},
        }


@pytest.fixture
def api_client(monkeypatch, tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'ops.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    test_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        db = test_session()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(main.settings, "eval_api_enabled", True)
    monkeypatch.setattr(main.settings, "evaluator_enabled", False)
    monkeypatch.setattr(main.settings, "app_encryption_key", Fernet.generate_key().decode())
    monkeypatch.setattr(main.settings, "ops_api_token", "test-ops-token")
    monkeypatch.setattr(main.settings, "tms_api_key", "configured-test-key")
    monkeypatch.setattr(main.settings, "webhook_secret", None)
    monkeypatch.setattr(main.settings, "tms_webhook_secret", None)
    monkeypatch.setattr(main, "_client", lambda _key: FakeApiTmsClient())
    monkeypatch.setattr(workflow, "TmsClient", FakeApiTmsClient)
    FakeApiTmsClient.writes = []
    FakeApiTmsClient.mode = "ok"
    FakeApiTmsClient.reason = "CUSTOMER_NOT_REACHABLE"
    FakeApiTmsClient.language = "en"
    FakeApiTmsClient.phone = "9876543210"
    main.app.dependency_overrides[main.get_db] = override_db
    with TestClient(main.app) as client:
        client.test_session = test_session
        yield client
    main.app.dependency_overrides.clear()
    engine.dispose()


def _start(api_client, awb: str) -> str:
    response = api_client.post(
        "/api/eval/conversations",
        json={"awb": awb, "tms_api_key": "temporary-test-token"},
    )
    assert response.status_code == 200, response.text
    return response.json()["conversation_id"]


def test_saved_brand_policy_controls_new_conversations_and_confirmed_writes(api_client):
    route = "/api/ops/brand-policies"
    headers = {"X-Ops-Token": "test-ops-token"}
    query = {"brand": "Test brand"}
    policy = {"tone": "warm", "languages": ["en"], "actions": ["reattempt"]}
    assert api_client.get(route).status_code == 401
    assert api_client.put(route, params=query, json=policy).status_code == 401
    assert (
        api_client.put(route, headers=headers, params=query, json={"tone": "warm"}).status_code
        == 422
    )
    assert (
        api_client.put(
            route, headers=headers, params=query, json={**policy, "languages": []}
        ).status_code
        == 422
    )
    assert api_client.put(route, headers=headers, params=query, json=policy).status_code == 200
    stored = api_client.get(route, headers=headers).json()["overrides"]["Test brand"]
    assert stored == {"source": "saved", "policy": policy}

    FakeApiTmsClient.language = "ta"
    unsupported = _start(api_client, "BRAND-LANGUAGE")
    assert api_client.get(f"/api/chat/{unsupported}").json()["status"] == "needs_human"
    FakeApiTmsClient.language = "en"
    started = api_client.post(
        "/api/eval/conversations", json={"awb": "BRAND-ACTION", "tms_api_key": "test-key"}
    ).json()
    assert started["messages"][0]["text"].startswith("Hello!")
    message_route = f"/api/eval/conversations/{started['conversation_id']}/messages"
    assert (
        api_client.post(message_route, json={"text": f"{_valid_date()} morning"}).status_code == 200
    )
    assert (
        api_client.put(
            route, headers=headers, params=query, json={**policy, "actions": []}
        ).status_code
        == 200
    )
    assert api_client.post(message_route, json={"text": "Yes, correct"}).status_code == 200
    assert not FakeApiTmsClient.writes
    assert api_client.post(message_route, json={"text": "STOP"}).status_code == 200
    assert [write[1] for write in FakeApiTmsClient.writes] == ["opt_out"]

    assert api_client.delete(route, params=query).status_code == 401
    reset = api_client.delete(route, headers=headers, params=query)
    assert reset.status_code == 200 and "Test brand" not in reset.json()["overrides"]


def test_queue_age_and_due_operator_reminder(api_client):
    first = _start(api_client, "AGE-FIRST")
    replied = _start(api_client, "AGE-SECOND")
    _start(api_client, "AGE-RECENT")
    with api_client.test_session() as db:
        db.get(Shipment, "AGE-FIRST").attempted_at = workflow.utcnow() - timedelta(hours=4)
        second = db.get(Shipment, "AGE-SECOND")
        second.attempted_at = None
        second.created_at = workflow.utcnow() - timedelta(hours=3)
        db.commit()
    result = api_client.get("/api/v1/ndrs?min_age_minutes=120&sort=oldest", headers=OPS_HEADERS)
    assert [row["awb"] for row in result.json()["items"]] == ["AGE-FIRST", "AGE-SECOND"]

    route = f"/api/ops/conversations/{first}/reminder"
    assert api_client.post(route).status_code == 401
    assert api_client.post(route, headers=OPS_HEADERS).status_code == 409
    api_client.post(f"/api/eval/conversations/{replied}/messages", json={"text": "hello"})
    with api_client.test_session() as db:
        for key in (first, replied):
            db.get(Conversation, key).next_reminder_at = workflow.utcnow() - timedelta(seconds=1)
        db.commit()
    assert (
        api_client.post(
            f"/api/ops/conversations/{replied}/reminder", headers=OPS_HEADERS
        ).status_code
        == 409
    )
    sent = api_client.post(route, headers=OPS_HEADERS)
    assert sent.json() == {"status": "recorded", "channel": "simulator"}
    assert api_client.post(route, headers=OPS_HEADERS).status_code == 409
    detail = api_client.get(f"/api/v1/conversations/{first}", headers=OPS_HEADERS).json()
    assert detail["reminder_count"] == 1
    assert detail["status"] == "needs_human"
    assert not FakeApiTmsClient.writes
    with api_client.test_session() as db:
        assert workflow.mark_reminders(db) == 0


def test_health_liveness_and_readiness(api_client):
    live = api_client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"
    ready = api_client.get("/health/ready")
    assert ready.status_code == 200
    body = ready.json()
    assert body["checks"]["database"]["status"] == "ok"
    assert body["checks"]["encryption"]["configured"] is True
    assert body["checks"]["tms"]["configured"] is True


def test_eval_error_mapping_and_feature_flag(api_client, monkeypatch):
    FakeApiTmsClient.mode = "not_found"
    missing = api_client.post("/api/eval/conversations", json={"awb": "NOPE", "tms_api_key": "k"})
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"

    FakeApiTmsClient.mode = "auth"
    invalid = api_client.post("/api/eval/conversations", json={"awb": "NOPE", "tms_api_key": "bad"})
    assert invalid.status_code == 502
    assert "authentication" in invalid.json()["detail"].lower()

    FakeApiTmsClient.mode = "rate_limited"
    limited = api_client.post("/api/eval/conversations", json={"awb": "NOPE", "tms_api_key": "k"})
    assert limited.status_code == 502

    malformed = api_client.post("/api/eval/conversations", json={"awb": "NOPE"})
    assert malformed.status_code == 422
    assert malformed.json()["error"]["code"] == "VALIDATION_ERROR"

    malformed_message = api_client.post(
        "/api/eval/conversations/missing/messages", json={"text": ""}
    )
    assert malformed_message.status_code == 422

    monkeypatch.setattr(main.settings, "eval_api_enabled", False)
    monkeypatch.setattr(main.settings, "evaluator_enabled", False)
    disabled = api_client.post("/api/eval/conversations", json={"awb": "NOPE", "tms_api_key": "k"})
    assert disabled.status_code == 404


def test_operator_endpoints_require_token_and_return_expected_contracts(api_client):
    assert api_client.get("/api/v1/ndrs").status_code == 401
    assert api_client.get("/api/v1/analytics/overview").status_code == 401
    assert api_client.get("/api/v1/integrations/tms/health").status_code == 401

    _start(api_client, "OPS-1")
    listing = api_client.get("/api/v1/ndrs", headers=OPS_HEADERS)
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["awb"] == "OPS-1"
    assert item["attempt_no"] == 2
    assert "awb_masked" in item and "ndr_age_seconds" in item

    filtered = api_client.get(
        "/api/v1/ndrs",
        params={
            "status": "open",
            "reason": "CUSTOMER_NOT_REACHABLE",
            "language": "en",
            "brand": "Test brand",
        },
        headers=OPS_HEADERS,
    )
    assert filtered.status_code == 200 and filtered.json()["total"] == 1
    filtered_out = api_client.get(
        "/api/v1/ndrs", params={"reason": "ADDRESS_ISSUE"}, headers=OPS_HEADERS
    )
    assert filtered_out.status_code == 200 and filtered_out.json()["total"] == 0

    detail = api_client.get("/api/v1/ndrs/OPS-1", headers=OPS_HEADERS)
    assert detail.status_code == 200
    assert detail.json()["shipment"]["awb"] == "OPS-1"
    assert detail.json()["conversations"]

    conversations = api_client.get("/api/v1/conversations", headers=OPS_HEADERS)
    assert conversations.status_code == 200
    assert conversations.json()["total"] == 1
    conversation_id = conversations.json()["items"][0]["id"]
    conversation = api_client.get(f"/api/v1/conversations/{conversation_id}", headers=OPS_HEADERS)
    assert conversation.status_code == 200
    assert "decision_trace" in conversation.json()
    assert "workflow" in conversation.json()

    overview = api_client.get("/api/v1/analytics/overview", headers=OPS_HEADERS)
    assert overview.status_code == 200
    overview_body = overview.json()
    assert overview_body["contacted"] == 1
    assert "definitions" in overview_body and "metric_metadata" in overview_body
    assert overview_body["metric_metadata"]["verified_rescued"]["status"] == "actual"
    assert (
        overview_body["metric_metadata"]["cost_per_verified_rescue_inr"]["status"] == "unavailable"
    )
    assert overview_body["metric_metadata"]["reattempt_success_percent"]["status"] == "unavailable"

    for path in ("reasons", "outcomes", "costs"):
        response = api_client.get(f"/api/v1/analytics/{path}", headers=OPS_HEADERS)
        assert response.status_code == 200, path

    health = api_client.get("/api/v1/integrations/tms/health", headers=OPS_HEADERS)
    assert health.status_code == 200
    assert health.json()["configured"] is True
    assert "runtime_metrics" in health.json()

    config = api_client.get("/api/ops/config", headers=OPS_HEADERS)
    assert config.status_code == 200
    assert config.json()["channel_mode"] == "simulator"
    assert "reattempt" in config.json()["actions"]
    llm_status = config.json()["llm"]
    assert llm_status["mode"] in {"deterministic", "ollama", "gemini", "hybrid"}
    assert "pii_boundary" in llm_status
    assert "api_key" not in json.dumps(llm_status).lower()
    for secret in (
        main.settings.gemini_api_key,
        main.settings.ops_api_token,
        main.settings.tms_api_key,
    ):
        if secret:
            assert secret not in config.text


def test_takeover_suppresses_automation_and_release_resumes(api_client):
    conversation_id = _start(api_client, "TAKEOVER-1")
    takeover = api_client.post(
        f"/api/v1/conversations/{conversation_id}/takeover",
        json={"operator": "Asha", "reason": "customer asked for a human"},
        headers=OPS_HEADERS,
    )
    assert takeover.status_code == 200
    assert takeover.json()["status"] == "needs_human"

    # Automated agent must stay silent while a human owns the conversation.

    paused = api_client.post(
        f"/api/eval/conversations/{conversation_id}/messages",
        json={"text": f"{_valid_date()} morning"},
    )
    assert paused.status_code == 200
    assert paused.json()["messages"] == []

    reply = api_client.post(
        f"/api/ops/conversations/{conversation_id}/messages",
        json={"text": "Hi, I am Asha from support.", "operator": "Asha"},
        headers=OPS_HEADERS,
    )
    assert reply.status_code == 200
    assert reply.json()["status"] == "sent"

    with api_client.test_session() as db:
        shipment = db.get(Shipment, "TAKEOVER-1")
        assert shipment.assigned_operator == "Asha"

    release = api_client.post(
        f"/api/v1/conversations/{conversation_id}/release",
        json={"operator": "Asha", "reason": "handled"},
        headers=OPS_HEADERS,
    )
    assert release.status_code == 200
    assert release.json()["status"] == "active"

    resumed = api_client.post(
        f"/api/eval/conversations/{conversation_id}/messages",
        json={"text": f"{_valid_date()} evening"},
    )
    assert resumed.status_code == 200
    assert "confirm" in resumed.json()["messages"][0]["text"].lower()


def test_action_ledger_masks_idempotency_and_payload_pii(api_client):
    FakeApiTmsClient.reason = "ADDRESS_ISSUE"
    conversation_id = _start(api_client, "LEDGER-1")
    api_client.post(
        f"/api/eval/conversations/{conversation_id}/messages",
        json={"text": "Flat 5, Rose Apartments, near Temple, pincode 411001"},
    )
    confirmed = api_client.post(
        f"/api/eval/conversations/{conversation_id}/messages",
        json={"text": "Yes, correct"},
    )
    assert confirmed.status_code == 200
    actions = api_client.get("/api/v1/actions", headers=OPS_HEADERS)
    assert actions.status_code == 200
    assert actions.json()["total"] == 1
    action = actions.json()["items"][0]
    assert action["action_type"] == "address_update"
    assert action["status"] == "completed"
    assert action["status_label"] == "succeeded"
    assert action["tms_response_status"] == "verified"
    assert action["timeline_verified"] is True
    assert action["reconciliation"] == "verified"
    assert "…" in action["idempotency_key_masked"]
    assert len(action["idempotency_key_masked"]) < 20
    rendered = str(action)
    assert "411001" not in rendered
    assert "Rose Apartments" not in rendered
    assert action["payload"]["pincode"] == "[PINCODE]"
    assert action["payload"]["line1"] == "[REDACTED]"

    detail = api_client.get(f"/api/v1/actions/{action['id']}", headers=OPS_HEADERS)
    assert detail.status_code == 200
    assert detail.json()["id"] == action["id"]

    overview = api_client.get("/api/v1/analytics/overview", headers=OPS_HEADERS).json()
    assert overview["recovery_actions_completed"] == 1
    assert overview["verified_rescued"] == 0
    assert overview["rescued"] == 0
    assert overview["cost_per_verified_rescue_inr"] is None
    assert overview["cost"]["status"] == "unavailable"
    assert len(overview["cost"]["components"]) >= 6

    reasons = api_client.get("/api/v1/analytics/reasons", headers=OPS_HEADERS).json()
    by_reason = {row["reason_code"]: row for row in reasons["reasons"]}
    assert by_reason["ADDRESS_ISSUE"]["verified_rescued"] == 0

    outcomes = api_client.get("/api/v1/analytics/outcomes", headers=OPS_HEADERS).json()
    assert any(
        row["action_type"] == "address_update" and row["count"] == 1
        for row in outcomes["action_outcomes"]
    )
    assert any(
        row["stage"] == "Verified rescued" and row["value"] == 0 for row in outcomes["funnel"]
    )


def test_cost_report_uses_configured_rates_and_verified_rescues(api_client, monkeypatch):
    monkeypatch.setattr(main.settings, "messaging_cost_per_message_inr", 0.25)
    monkeypatch.setattr(main.settings, "hosting_cost_per_month_inr", 50.0)
    monkeypatch.setattr(main.settings, "ai_cost_per_conversation_inr", 0.05)
    conversation_id = _start(api_client, "COST-1")
    api_client.post(
        f"/api/eval/conversations/{conversation_id}/messages",
        json={"text": f"{_valid_date()} morning"},
    )
    api_client.post(
        f"/api/eval/conversations/{conversation_id}/messages",
        json={"text": "yes"},
    )
    import asyncio

    from app.worker import refresh_deliveries

    class Snapshot:
        async def get_shipment(self, awb):
            return {"awb": awb, "status": "DELIVERED"}

    with api_client.test_session() as db:
        assert asyncio.run(refresh_deliveries(db, lambda _: Snapshot())) == 1
        assert asyncio.run(refresh_deliveries(db, lambda _: Snapshot())) == 0
    costs = api_client.get("/api/v1/analytics/costs", headers=OPS_HEADERS).json()
    assert costs["verified_rescued"] == 1
    assert costs["status"] == "estimated"
    assert costs["configured_components"] >= 3
    assert costs["total_cost_inr"] > 0
    assert costs["cost_per_verified_rescue_inr"] == round(costs["total_cost_inr"], 2)
    assert costs["benchmark"]["is_review_benchmark"] is True
    assert any(component["key"] == "hosting" for component in costs["components"])


def test_webhook_verification_and_duplicate_acknowledgement(api_client, monkeypatch):
    monkeypatch.setattr(main.settings, "webhook_secret", "hook-secret")
    payload = {
        "data": {
            "ndr_id": "NDR-HOOK-1",
            "awb": "HOOK-1",
            "brand": "Test brand",
            "reason_code": "CUSTOMER_NOT_REACHABLE",
            "customer": {"preferred_language": "en", "phone": "9811111111"},
            "address": {"city": "Pune"},
        }
    }
    unauthorized = api_client.post("/api/v1/webhooks/tms/ndr", json=payload)
    assert unauthorized.status_code == 401

    first = api_client.post(
        "/api/v1/webhooks/tms/ndr", json=payload, headers={"X-Webhook-Secret": "hook-secret"}
    )
    assert first.status_code == 200
    assert first.json()["new_shipment"] is True
    assert first.json()["new_conversation"] is True
    duplicate = api_client.post(
        "/api/v1/webhooks/tms/ndr", json=payload, headers={"X-Webhook-Secret": "hook-secret"}
    )
    assert duplicate.status_code == 200
    assert duplicate.json()["duplicate"] is True
    with api_client.test_session() as db:
        assert db.scalar(select(func.count(Conversation.id))) == 1


def test_demo_inbox_creates_five_openings_without_acting_for_customers(api_client, monkeypatch):
    create = FakeApiTmsClient.create_sandbox_ndr
    created = []

    async def fresh(self, **kwargs):
        ndr = await create(self, **kwargs)
        ndr["awb"] = f"INBOX-{len(created)}"
        created.append(ndr["awb"])
        return ndr

    monkeypatch.setattr(FakeApiTmsClient, "create_sandbox_ndr", fresh)
    path = "/api/ops/demo/inbox"
    assert api_client.post(path).status_code == 401
    prepared = api_client.post(path, headers=OPS_HEADERS)
    assert prepared.status_code == 200
    items = prepared.json()["items"]
    assert {item["language"] for item in items} == {"en", "hi", "hinglish", "ta"}
    assert len(items) == 5 and all(item["initial_message"] for item in items)
    assert all(item["status"] == "active" for item in items)
    assert FakeApiTmsClient.writes == []
    assert api_client.get(path, headers=OPS_HEADERS).json()["items"] == items
    assert api_client.post(path, headers=OPS_HEADERS).json()["items"] == items
    assert len(created) == 5
    with api_client.test_session() as db:
        cases = [db.get(Conversation, item["conversation_id"]) for item in items]
        cases[0].status = "resolved"
        cases[1].status = "needs_human"
        cases[2].human_takeover = True
        cases[3].opted_out = True
        db.commit()
    assert api_client.get(path, headers=OPS_HEADERS).json()["items"] == items[4:]
    refreshed = api_client.post(path, headers=OPS_HEADERS).json()["items"]
    assert len(created) == 9 and len(refreshed) == 5 and items[4] in refreshed
    assert not {x["conversation_id"] for x in refreshed}.intersection(
        x["conversation_id"] for x in items[:4]
    )
    with api_client.test_session() as db:
        assert all(db.get(Conversation, item["conversation_id"]) for item in items)
    assert not FakeApiTmsClient.writes


def test_demo_lab_fixture_scenario_and_safe_creation(api_client):
    scenarios = api_client.get("/api/ops/demo/scenarios", headers=OPS_HEADERS)
    assert scenarios.status_code == 200
    catalog = scenarios.json()["scenarios"]
    assert len(catalog) == 8
    assert {item["id"] for item in catalog} >= {
        "hinglish_reattempt",
        "hindi_address",
        "tamil_future_delivery",
        "cod_prepaid",
        "refusal_rto",
        "stop_opt_out",
        "no_reply_reminder",
        "ambiguous_timeout",
    }

    ambiguous = api_client.post(
        "/api/ops/demo/run",
        json={"scenario_id": "ambiguous_timeout"},
        headers=OPS_HEADERS,
    )
    assert ambiguous.status_code == 200, ambiguous.text
    body = ambiguous.json()
    assert body["mode"] == "fixture_simulated"
    assert body["label"].startswith("Local fixture simulation")
    assert body["final_state"]["status"] == "needs_human"
    assert body["actions"][0]["status"] == "unknown"
    assert any(event["event_type"] == "tms.write_unknown" for event in body["timeline"])

    created = api_client.post(
        "/api/ops/demo/ndr",
        json={"reason_code": "ADDRESS_ISSUE", "language": "hi", "customer_name": "Demo Customer"},
        headers=OPS_HEADERS,
    )
    assert created.status_code == 200
    assert created.json()["mode"] == "live_sandbox"
    assert created.json()["label"].startswith("Real sandbox AWB")
    assert created.json()["conversation_id"]

    simulated = api_client.post(
        "/api/ops/demo/run",
        json={"scenario_id": "cod_prepaid"},
        headers=OPS_HEADERS,
    )
    assert simulated.status_code == 200, simulated.text
    simulated_body = simulated.json()
    assert simulated_body["mode"] == "live_sandbox"
    assert simulated_body["actions"][0]["action_type"] == "prepaid"
    assert simulated_body["final_state"]["status"] == "resolved"
    assert any(action["action_type"] == "prepaid" for action in simulated_body["actions"])


def test_practice_is_isolated_from_live_courier_and_ops(api_client):
    path = "/api/ops/demo/practice"
    body = {"reason_code": "COD_NOT_READY", "language": "hinglish"}
    assert api_client.post(path, json=body).status_code == 401
    result = api_client.post(path, json=body, headers=OPS_HEADERS)
    assert result.status_code == 200
    chat = "/api" + result.json()["chat_url"]
    assert api_client.get(chat).json()["channel"] == "practice"
    assert api_client.post(chat + "/messages", json={"text": "prepaid"}).status_code == 200
    assert api_client.post(chat + "/messages", json={"text": "haa theek hai"}).status_code == 200
    assert api_client.get(chat).json()["status"] == "resolved"
    assert not FakeApiTmsClient.writes
    assert not api_client.get("/api/ops/demo/inbox", headers=OPS_HEADERS).json()["items"]
    assert api_client.get("/api/chat/practice-invalid").status_code == 410
