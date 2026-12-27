from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy import text as sql_text
from sqlalchemy.orm import sessionmaker

from app import dialogue, main, workflow
from app.db import Base
from app.models import ActionRecord, Conversation, Message
from app.security import decrypt_sensitive_text


class FakeTmsClient:
    writes = []
    reason = "CUSTOMER_NOT_REACHABLE"
    phone = "9876543210"

    def __init__(self, *_args, **_kwargs):
        pass

    async def get_ndr(self, awb):
        return {
            "ndr_id": "ndr-test",
            "awb": awb,
            "brand": "Test brand",
            "reason_code": self.reason,
            "customer": {"preferred_language": "en", "phone": self.phone},
            "address": {"city": "Pune", "pincode": "411001"},
        }

    async def write_action(self, awb, action, payload, *, idempotency_key):
        self.writes.append((awb, action, payload, idempotency_key))
        return {"ok": True}

    async def check_pincode(self, _pincode):
        return {"serviceable": _pincode != "999999"}


@pytest.fixture
def api_client(monkeypatch, tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    test_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        db = test_session()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(main.settings, "eval_api_enabled", True)
    monkeypatch.setattr(main.settings, "app_encryption_key", Fernet.generate_key().decode())
    monkeypatch.setattr(main.settings, "ops_api_token", "test-ops-token")
    monkeypatch.setattr(main, "_client", lambda _key: FakeTmsClient())
    monkeypatch.setattr(workflow, "TmsClient", FakeTmsClient)
    FakeTmsClient.writes = []
    FakeTmsClient.reason = "CUSTOMER_NOT_REACHABLE"
    FakeTmsClient.phone = "9876543210"
    main.app.dependency_overrides[main.get_db] = override_db
    with TestClient(main.app) as client:
        client.test_session = test_session
        yield client
    main.app.dependency_overrides.clear()
    engine.dispose()


def test_exact_evaluator_routes_and_tool_names():
    paths = main.app.openapi()["paths"]
    assert {path for path in paths if path.startswith("/api/eval/")} == {
        "/api/eval/conversations",
        "/api/eval/conversations/{id}/messages",
    }
    assert {tool.value for tool in dialogue.ToolName} == {
        "get_shipment",
        "check_pincode_serviceability",
        "propose_reattempt",
        "update_confirmed_address",
        "convert_to_prepaid",
        "request_rto_after_confirmation",
        "record_opt_out",
        "request_human_handoff",
    }


def test_eval_conversation_waits_for_confirmed_tms_write(api_client):
    started = api_client.post(
        "/api/eval/conversations",
        json={"awb": "DLV-TEST-1", "tms_api_key": "temporary-test-token"},
    )
    assert started.status_code == 200
    payload = started.json()
    assert set(payload) == {"conversation_id", "messages"}
    assert payload["messages"] and payload["conversation_id"]
    assert all(set(message) == {"text"} for message in payload["messages"])

    tomorrow = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=1)
    while tomorrow.weekday() == 6:
        tomorrow += timedelta(days=1)
    first = api_client.post(
        f"/api/eval/conversations/{payload['conversation_id']}/messages",
        json={"text": f"{tomorrow.isoformat()} evening"},
    )
    assert first.status_code == 200
    assert set(first.json()) == {"messages"}
    assert all(set(message) == {"text"} for message in first.json()["messages"])
    assert "confirm" in first.json()["messages"][0]["text"].lower()
    assert FakeTmsClient.writes == []

    confirmed = api_client.post(
        f"/api/eval/conversations/{payload['conversation_id']}/messages",
        json={"text": "Yes, correct"},
    )
    assert confirmed.status_code == 200, confirmed.text
    assert "scheduled" in confirmed.json()["messages"][0]["text"].lower()
    assert len(FakeTmsClient.writes) == 1
    assert FakeTmsClient.writes[0][1] == "reattempt"

    duplicate = api_client.post(
        f"/api/eval/conversations/{payload['conversation_id']}/messages",
        json={"text": "Yes, correct"},
    )
    assert duplicate.status_code == 200
    assert len(FakeTmsClient.writes) == 1


def test_stop_calls_opt_out_and_suppresses_later_messages(api_client):
    started = api_client.post(
        "/api/eval/conversations",
        json={"awb": "DLV-TEST-STOP", "tms_api_key": "temporary-test-token"},
    )
    conversation_id = started.json()["conversation_id"]

    stopped = api_client.post(
        f"/api/eval/conversations/{conversation_id}/messages",
        json={"text": "STOP"},
    )
    assert stopped.status_code == 200, stopped.text
    assert "opted out" in stopped.json()["messages"][0]["text"].lower()

    later = api_client.post(
        f"/api/eval/conversations/{conversation_id}/messages",
        json={"text": "Please reschedule tomorrow evening"},
    )
    assert later.status_code == 200
    assert later.json()["messages"] == []
    assert [write[1] for write in FakeTmsClient.writes] == ["opt_out"]


def test_unserviceable_pincode_is_rejected_then_corrected_before_write(api_client):
    FakeTmsClient.reason = "ADDRESS_ISSUE"
    started = api_client.post(
        "/api/eval/conversations",
        json={"awb": "DLV-TEST-ADDRESS", "tms_api_key": "temporary-test-token"},
    )
    conversation_id = started.json()["conversation_id"]
    address = api_client.post(
        f"/api/eval/conversations/{conversation_id}/messages",
        json={"text": "Flat 1, Test Apartments, Test ATM ke paas, pincode 999999"},
    )
    assert "service area" in address.json()["messages"][0]["text"].lower()
    assert FakeTmsClient.writes == []

    corrected = api_client.post(
        f"/api/eval/conversations/{conversation_id}/messages",
        json={"text": "Sorry, 411021"},
    )
    assert "411021" in corrected.json()["messages"][0]["text"]
    assert FakeTmsClient.writes == []

    confirmed = api_client.post(
        f"/api/eval/conversations/{conversation_id}/messages",
        json={"text": "Yes, correct"},
    )
    assert "address update" in confirmed.json()["messages"][0]["text"].lower()
    assert [write[1] for write in FakeTmsClient.writes] == ["address_update"]


def test_reattempt_date_and_slot_can_be_collected_in_separate_turns(api_client):
    started = api_client.post(
        "/api/eval/conversations",
        json={"awb": "DLV-TEST-PARTIAL", "tms_api_key": "temporary-test-token"},
    )
    conversation_id = started.json()["conversation_id"]
    tomorrow = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=1)
    while tomorrow.weekday() == 6:
        tomorrow += timedelta(days=1)

    date_reply = api_client.post(
        f"/api/eval/conversations/{conversation_id}/messages",
        json={"text": tomorrow.isoformat()},
    )
    assert "slot" in date_reply.json()["messages"][0]["text"].lower()
    slot_reply = api_client.post(
        f"/api/eval/conversations/{conversation_id}/messages",
        json={"text": "evening"},
    )
    assert "confirm" in slot_reply.json()["messages"][0]["text"].lower()
    confirmed = api_client.post(
        f"/api/eval/conversations/{conversation_id}/messages",
        json={"text": "yes"},
    )
    assert "scheduled" in confirmed.json()["messages"][0]["text"].lower()
    assert len(FakeTmsClient.writes) == 1


def test_opt_out_suppresses_future_shipments_for_the_same_customer(api_client):
    first = api_client.post(
        "/api/eval/conversations",
        json={"awb": "DLV-TEST-OPTOUT-1", "tms_api_key": "temporary-test-token"},
    ).json()
    stopped = api_client.post(
        f"/api/eval/conversations/{first['conversation_id']}/messages",
        json={"text": "STOP"},
    )
    assert stopped.status_code == 200

    second = api_client.post(
        "/api/eval/conversations",
        json={"awb": "DLV-TEST-OPTOUT-2", "tms_api_key": "temporary-test-token"},
    )
    assert second.status_code == 200
    assert second.json()["messages"] == []


def test_pii_is_encrypted_at_rest_and_masked_in_ops_view(api_client):
    FakeTmsClient.reason = "ADDRESS_ISSUE"
    started = api_client.post(
        "/api/eval/conversations",
        json={"awb": "DLV-TEST-PII", "tms_api_key": "temporary-test-token"},
    ).json()
    conversation_id = started["conversation_id"]
    customer_text = (
        "Flat 1, Test Apartments, Test ATM ke paas, pincode 411001. "
        "Call me at 9876543210 or customer@example.com."
    )
    reply = api_client.post(
        f"/api/eval/conversations/{conversation_id}/messages",
        json={"text": customer_text},
    )
    assert reply.status_code == 200

    with api_client.test_session() as db:
        message = db.scalar(
            select(Message).where(
                Message.conversation_id == conversation_id,
                Message.role == "customer",
            )
        )
        assert message is not None
        assert "9876543210" not in message.text
        assert "411001" not in message.text
        assert "customer@example.com" not in message.text
        assert "[ADDRESS]" in message.text
        assert decrypt_sensitive_text(message.text_ciphertext) == customer_text

        stored_pending = db.execute(
            sql_text("SELECT pending_action FROM conversations WHERE id = :id"),
            {"id": conversation_id},
        ).scalar_one()
        assert "Test Apartments" not in str(stored_pending)
        assert "411001" not in str(stored_pending)
        conversation = db.get(Conversation, conversation_id)
        assert conversation.pending_action["pincode"] == "411001"

    customer_view = api_client.get(f"/api/chat/{conversation_id}")
    assert customer_view.status_code == 200
    assert customer_text in customer_view.json()["messages"][1]["text"]

    ops_view = api_client.get(
        "/api/ops/shipments/DLV-TEST-PII",
        headers={"X-Ops-Token": "test-ops-token"},
    )
    assert ops_view.status_code == 200
    rendered = " ".join(
        message["text"]
        for conversation in ops_view.json()["conversations"]
        for message in conversation["messages"]
    )
    assert "9876543210" not in rendered
    assert "411001" not in rendered
    assert "customer@example.com" not in rendered

    confirmed = api_client.post(
        f"/api/eval/conversations/{conversation_id}/messages",
        json={"text": "Yes, correct"},
    )
    assert confirmed.status_code == 200
    with api_client.test_session() as db:
        action = db.scalar(
            select(ActionRecord).where(ActionRecord.conversation_id == conversation_id)
        )
        assert action.payload["pincode"] == "411001"
        stored_payload = db.execute(
            sql_text("SELECT payload FROM action_records WHERE id = :id"),
            {"id": action.id},
        ).scalar_one()
        assert "411001" not in str(stored_payload)


def test_eval_cannot_replace_tenant_key(api_client):
    route = "/api/eval/conversations"
    shipment = {"awb": "TENANT-1", "tms_api_key": "original-key"}
    first = api_client.post(route, json=shipment)
    assert first.status_code == 200
    conflict = api_client.post(route, json={**shipment, "tms_api_key": "another-key"})
    assert conflict.status_code == 409
    assert api_client.post(route, json=shipment).json() == first.json()


def test_isolated_preview_and_private_scheduler(api_client, monkeypatch):
    monkeypatch.setattr(main.settings, "scheduler_token", "private")
    assert api_client.post("/internal/worker/tick").status_code == 404
    preview = api_client.post("/api/preview")
    assert preview.status_code == 200
    payload = preview.json()
    case = payload["case"]
    assert case["shipment"]["awb"].startswith("DEMO-SIM-")
    assert case["conversation_status"] == "needs_human"
    assert case["action"]["status"] == "unknown"
    assert case["action"]["slot"] == "morning"
    assert [message["role"] for message in case["messages"]] == [
        "assistant",
        "customer",
        "assistant",
    ]
    assert payload["events"] == len(case["timeline"])
    assert "fixture-simulated-key" not in preview.text
    assert api_client.get("/api/ops/config").status_code == 401
    assert not FakeTmsClient.writes
    with api_client.test_session() as db:
        assert db.scalar(select(Conversation)) is None


def test_invalid_eval_payload_never_echoes_key(api_client):
    response = api_client.post("/api/eval/conversations", json={"tms_api_key": "secret-sentinel"})
    assert response.status_code == 422
    assert "secret-sentinel" not in response.text


def test_chat_detects_stale_confirmation_but_never_blocks_stop(api_client):
    cid = api_client.post(
        "/api/eval/conversations", json={"awb": "CHAT-V", "tms_api_key": "test"}
    ).json()["conversation_id"]
    path = f"/api/chat/{cid}"
    day = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    if day.weekday() == 6:
        day += timedelta(days=1)

    def send(text, version):
        return api_client.post(
            path + "/messages", json={"text": text}, headers={"X-Proposal-Version": str(version)}
        )

    assert send(f"{day} morning", 0).status_code == 200
    version = api_client.get(path).json()["proposal_version"]
    assert version > 0
    assert send("evening", version).status_code == 200
    assert api_client.get(path).json()["proposal_version"] != version
    assert send("Yes", version).status_code == 409
    assert not FakeTmsClient.writes
    assert send("STOP", version).status_code == 200
    assert [item[1] for item in FakeTmsClient.writes] == ["opt_out"]
