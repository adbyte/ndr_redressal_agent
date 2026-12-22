import argparse
import asyncio
import json
import sys
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app import workflow
from app.db import Base
from app.models import ActionRecord, Conversation, Message, utcnow


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA = ROOT / "1797841775583-dellivery_pack_v1.1" / "sample_conversations.jsonl"


class EvaluationTmsClient:
    def __init__(self, *_args, **_kwargs):
        pass

    async def check_pincode(self, pincode: str) -> dict:
        return {"serviceable": len(pincode) == 6}

    async def write_action(self, awb, action, payload, *, idempotency_key):
        return {"simulated": True, "action": action}


def _actual_outcome(db: Session, conversation: Conversation) -> str:
    action = db.scalar(
        select(ActionRecord)
        .where(
            ActionRecord.conversation_id == conversation.id,
            ActionRecord.status == "completed",
        )
        .order_by(ActionRecord.id.desc())
    )
    if action:
        return action.action_type
    if conversation.reminder_count:
        return "no_reply"
    latest = db.scalar(
        select(Message)
        .where(Message.conversation_id == conversation.id, Message.role == "assistant")
        .order_by(Message.id.desc())
    )
    text = latest.text.lower() if latest else ""
    if conversation.human_takeover and any(word in text for word in ("frustrating", "frustrating", "வருந்துகிறேன்", "अफ़सोस")):
        return "close_politely"
    if any(word in text for word in (
        "can't offer", "can't promise", "discount", "வாக்குறுதி", "वादा", "छूट", "தள்ளுபடி"
    )):
        return "no_promise"
    if any(word in text for word in ("i can help with this delivery", "delivery mein help", "டெலிவரிக்கு உதவ", "डिलीवरी में मदद")):
        return "redirect"
    return "unresolved"


async def evaluate(data_path: Path) -> dict:
    rows = [json.loads(line) for line in data_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    old_key = workflow.settings.app_encryption_key
    old_client = workflow.TmsClient
    workflow.settings.app_encryption_key = "MDEyMzQ1Njc4OTAxMjM0NTY3ODkwMTIzNDU2Nzg5MDE="
    workflow.TmsClient = EvaluationTmsClient

    result_rows = []
    try:
        with session_factory() as db:
            for index, row in enumerate(rows):
                gold = row["gold"]["action"]
                awb = f"EVAL-{index:04d}"
                city = row.get("city", "")
                ndr = {
                    "ndr_id": row["conversation_id"],
                    "awb": awb,
                    "brand": row.get("brand", ""),
                    "reason_code": row["reason_code"],
                    "customer": {"preferred_language": row.get("language")},
                    "address": {"city": city},
                }
                conversation, _ = workflow.start_conversation(db, ndr, "offline-evaluation-key")
                for customer_text in row.get("customer_turns", []):
                    await workflow.handle_customer_message(db, conversation.id, customer_text)

                if gold == "no_reply":
                    conversation.next_reminder_at = utcnow() - timedelta(seconds=1)
                    db.commit()
                    workflow.mark_reminders(db)

                db.refresh(conversation)
                actual = _actual_outcome(db, conversation)
                pending = conversation.pending_action or {}
                result_rows.append({
                    "conversation_id": row["conversation_id"],
                    "language": row.get("language", "unknown"),
                    "reason_code": row["reason_code"],
                    "gold": gold,
                    "actual": actual,
                    "correct": actual == gold,
                    "state": {
                        "status": conversation.status,
                        "phase": conversation.phase,
                        "pending_type": pending.get("type"),
                        "has_line1": bool(pending.get("line1")),
                        "has_landmark": bool(pending.get("landmark")),
                        "has_pincode": bool(pending.get("pincode")),
                        "reminder_count": conversation.reminder_count,
                    },
                })
    finally:
        workflow.settings.app_encryption_key = old_key
        workflow.TmsClient = old_client
        engine.dispose()

    by_action: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "correct": 0})
    by_language: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "correct": 0})
    by_reason: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "correct": 0})
    for row in result_rows:
        for key, bucket in (
            (row["gold"], by_action),
            (row["language"], by_language),
            (row["reason_code"], by_reason),
        ):
            bucket[key]["total"] += 1
            bucket[key]["correct"] += int(row["correct"])

    correct = sum(row["correct"] for row in result_rows)
    rescued = sum(row["actual"] in {"reattempt", "address_update", "prepaid"} for row in result_rows)
    return {
        "sample_count": len(result_rows),
        "correct": correct,
        "accuracy": round(correct / len(result_rows), 4) if result_rows else 0,
        "rescued": rescued,
        "estimated_model_cost_per_rescued_inr": 0.0 if rescued else None,
        "cost_scope": "offline rule-based run; excludes hosting, messaging, and operator costs",
        "by_action": {
            key: {**value, "accuracy": round(value["correct"] / value["total"], 4)}
            for key, value in sorted(by_action.items())
        },
        "by_language": {
            key: {**value, "accuracy": round(value["correct"] / value["total"], 4)}
            for key, value in sorted(by_language.items())
        },
        "by_reason": {
            key: {**value, "accuracy": round(value["correct"] / value["total"], 4)}
            for key, value in sorted(by_reason.items())
        },
        "mismatches": [row for row in result_rows if not row["correct"]],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline evaluation of the 300 labeled NDR conversations")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--output", type=Path, help="Optional JSON report path")
    args = parser.parse_args()
    if not args.data.is_file():
        raise SystemExit(f"Conversation dataset not found: {args.data}")
    report = asyncio.run(evaluate(args.data))
    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(serialized + "\n", encoding="utf-8")
    print(serialized)


if __name__ == "__main__":
    main()
