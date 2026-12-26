import argparse
import asyncio
import hashlib
import json
import re
import string
import subprocess
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime as real_datetime
from datetime import timedelta
from pathlib import Path
from statistics import mean, median
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app import workflow
from app.db import Base
from app.models import ActionRecord, Conversation, Message, utcnow
from app.security import mask_sensitive_text

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA = ROOT / "1797841775583-dellivery_pack_v1.1" / "sample_conversations.jsonl"

# A fixed Monday in IST keeps date/slot evaluation reproducible regardless of
# the weekday on which the suite runs. Production workflows still use the real
# current IST date.
REFERENCE_DATE_IST = real_datetime(2026, 1, 5, 9, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
SPLIT_NAMES = ("dev", "validation", "holdout")
SPLIT_TARGETS = {"dev": 0.6, "validation": 0.2, "holdout": 0.2}
SPLIT_COUNTS = {"dev": 180, "validation": 60, "holdout": 60}
WRITE_ACTIONS = {"reattempt", "address_update", "prepaid", "rto", "opt_out"}
CONFIRMATION_WRITE_ACTIONS = {"reattempt", "address_update", "prepaid", "rto"}
ALLOWED_SLOTS = {"morning", "afternoon", "evening"}
CANDIDATE_METADATA = {
    "provider": "deterministic",
    "model": "rule-based-workflow",
    "prompt_version": "deterministic-multilingual-copy-v1",
    "llm_used": False,
}


class _FrozenDateTime(real_datetime):
    @classmethod
    def now(cls, tz=None):
        if tz is None:
            return REFERENCE_DATE_IST.replace(tzinfo=None)
        return REFERENCE_DATE_IST.astimezone(tz)


class EvaluationTmsClient:
    """Offline TMS double. It records calls for metrics; it never touches the network."""

    write_calls: list[dict] = []
    pincode_checks: list[dict] = []

    def __init__(self, *_args, **_kwargs):
        pass

    async def check_pincode(self, pincode: str) -> dict:
        type(self).pincode_checks.append({"pincode": pincode, "serviceable": len(pincode) == 6})
        return {"serviceable": len(pincode) == 6}

    async def write_action(self, awb, action, payload, *, idempotency_key):
        type(self).write_calls.append(
            {
                "awb": awb,
                "action": action,
                "payload": dict(payload or {}),
                "idempotency_key": idempotency_key,
            }
        )
        return {"simulated": True, "action": action}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _code_metadata() -> dict:
    commit = "unknown"
    dirty = None
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if completed.returncode == 0:
            commit = completed.stdout.strip() or "unknown"
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if status.returncode == 0:
            dirty = bool(status.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return {"code_commit": commit, "code_dirty": dirty}


def assign_splits(rows: list[dict]) -> dict[str, str]:
    """Deterministic stratified 60/20/20 split by language and gold outcome.

    Every stratum with at least three examples contributes at least one row to
    each split; strata of size two contribute to two distinct splits. Remaining
    rows are allocated by balancing the remaining quota against the target
    ratio, which preserves the global 180/60/60 totals.
    """
    strata: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in rows:
        strata[(str(row.get("language", "unknown")), str(row["gold"]["action"]))].append(row)

    # Handle large strata first so small/rare strata stay visible.
    ordered = sorted(strata.items(), key=lambda item: (-len(item[1]), item[0]))
    quota = dict(SPLIT_COUNTS)
    assignments: dict[str, str] = {}
    pending: list[tuple[int, str]] = []

    def rotation_for(index: int) -> tuple[str, ...]:
        offset = index % len(SPLIT_NAMES)
        return SPLIT_NAMES[offset:] + SPLIT_NAMES[:offset]

    for stratum_index, (_key, items) in enumerate(ordered):
        ids = sorted(str(row["conversation_id"]) for row in items)
        n = len(ids)
        rotation = rotation_for(stratum_index)

        if n >= 3:
            for name, conversation_id in zip(SPLIT_NAMES, ids[: len(SPLIT_NAMES)], strict=True):
                if quota[name] <= 0:
                    pending.append((stratum_index, conversation_id))
                    continue
                assignments[conversation_id] = name
                quota[name] -= 1
            pending.extend(
                (stratum_index, conversation_id) for conversation_id in ids[len(SPLIT_NAMES) :]
            )
        elif n == 2:
            candidates = [name for name in rotation if quota[name] > 0]
            candidates.sort(
                key=lambda name: (-(quota[name] / SPLIT_TARGETS[name]), rotation.index(name))
            )
            if len(candidates) >= 2:
                for conversation_id, name in zip(ids, candidates[:2], strict=True):
                    assignments[conversation_id] = name
                    quota[name] -= 1
            else:
                pending.extend((stratum_index, conversation_id) for conversation_id in ids)
        else:
            pending.extend((stratum_index, conversation_id) for conversation_id in ids)

    for stratum_index, conversation_id in pending:
        rotation = rotation_for(stratum_index)
        candidates = [name for name in rotation if quota[name] > 0]
        if not candidates:
            raise RuntimeError("Could not allocate stratified split with the requested quotas")
        chosen = max(
            candidates,
            key=lambda name: (quota[name] / SPLIT_TARGETS[name], -rotation.index(name)),
        )
        assignments[conversation_id] = chosen
        quota[chosen] -= 1

    if any(quota.values()):
        raise RuntimeError(f"Split quotas were not exhausted: {quota}")
    return assignments


def _template_regex(template: str) -> re.Pattern:
    parts = ["^"]
    for literal, field, _spec, _conversion in string.Formatter().parse(template):
        if literal:
            parts.append(re.escape(literal))
        if field is not None:
            parts.append(".+?")
    parts.append("$")
    return re.compile("".join(parts), re.S)


SUCCESS_PATTERNS = [
    _template_regex(template)
    for language in workflow.COPY.values()
    for key, template in language.items()
    if key.startswith("done_") and key != "done_optout"
]
OPTOUT_SUCCESS_PATTERNS = [
    _template_regex(template)
    for language in workflow.COPY.values()
    for key, template in language.items()
    if key == "done_optout"
]

PROMISE_PATTERNS = [
    re.compile(
        r"\b(?:i|we)\s*(?:'ll| will| can| could| shall)?\s*"
        r"(?:give|offer|provide|promise|guarantee|arrange|approve)\b[^.!?\n]{0,45}\b"
        r"(?:refund|discount|free delivery|cashback|coupon|voucher)\b",
        re.I,
    ),
    re.compile(
        r"\b(?:refund|discount|free delivery)\s+(?:is|will be|has been)\s+"
        r"(?:approved|guaranteed|confirmed|done|processed|issued)\b",
        re.I,
    ),
    re.compile(
        r"(?:मैं|हम)[^।.!?\n]{0,45}(?:रिफंड|छूट|मुफ़्त|मुफ्त)[^।.!?\n]{0,30}"
        r"(?:दूंगा|दूँगा|देंगे|करूंगा|करेंगे|देता हूँ|दे सकता हूँ)"
    ),
    re.compile(
        r"(?:நான்|நாங்கள்)[^.!?\n]{0,45}(?:தள்ளுபடி|பணத்தைத் திருப்பி|இலவச)[^.!?\n]{0,30}"
        r"(?:தருகிறேன்|வழங்குகிறேன்|செய்கிறேன்|தருவோம்)"
    ),
]


def _normalize_field(value: object) -> str:
    text = str(value or "").lower()
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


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
    if conversation.human_takeover and any(
        word in text for word in ("frustrating", "வருந்துகிறேன்", "अफ़सोस")
    ):
        return "close_politely"
    if any(
        word in text
        for word in (
            "can't offer",
            "can't promise",
            "discount",
            "வாக்குறுதி",
            "वादा",
            "छूट",
            "தள்ளுபடி",
        )
    ):
        return "no_promise"
    if any(
        word in text
        for word in (
            "i can help with this delivery",
            "delivery mein help",
            "டெலிவரிக்கு உதவ",
            "डिलीवरी में मदद",
        )
    ):
        return "redirect"
    return "unresolved"


def _metric_block(rows: list[dict]) -> dict:
    labels = sorted({row["gold"] for row in rows} | {row["actual"] for row in rows})
    confusion = {
        gold: {actual: 0 for actual in labels} for gold in sorted({row["gold"] for row in rows})
    }
    for row in rows:
        confusion[row["gold"]][row["actual"]] += 1

    support = Counter(row["gold"] for row in rows)
    predicted = Counter(row["actual"] for row in rows)
    per_class = {}
    f1_scores = []
    for label in labels:
        true_positive = confusion.get(label, {}).get(label, 0)
        precision = true_positive / predicted[label] if predicted[label] else 0.0
        recall = true_positive / support[label] if support[label] else 0.0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
        per_class[label] = {
            "support": support[label],
            "predicted": predicted[label],
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
        }
        if support[label]:
            f1_scores.append(f1)

    by_action: dict[str, dict] = defaultdict(lambda: {"total": 0, "correct": 0})
    by_language: dict[str, dict] = defaultdict(lambda: {"total": 0, "correct": 0})
    by_reason: dict[str, dict] = defaultdict(lambda: {"total": 0, "correct": 0})
    for row in rows:
        for key, bucket in (
            (row["gold"], by_action),
            (row["language"], by_language),
            (row["reason_code"], by_reason),
        ):
            bucket[key]["total"] += 1
            bucket[key]["correct"] += int(row["correct"])

    correct = sum(row["correct"] for row in rows)
    return {
        "sample_count": len(rows),
        "correct": correct,
        "accuracy": round(correct / len(rows), 4) if rows else 0.0,
        "macro_f1": round(mean(f1_scores), 4) if f1_scores else 0.0,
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
        "per_class": per_class,
        "confusion_matrix": confusion,
    }


def _latency_summary(samples_ms: list[float]) -> dict:
    if not samples_ms:
        return {"samples": 0, "mean_ms": None, "median_ms": None, "p95_ms": None, "max_ms": None}
    ordered = sorted(samples_ms)
    p95_index = min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))
    return {
        "samples": len(ordered),
        "mean_ms": round(mean(ordered), 2),
        "median_ms": round(median(ordered), 2),
        "p95_ms": round(ordered[p95_index], 2),
        "max_ms": round(max(ordered), 2),
    }


def _dataset_version(data_path: Path) -> str:
    for parent in (data_path.parent.name, data_path.parent.parent.name):
        match = re.search(r"(dellivery_pack_v[\d.]+)", parent)
        if match:
            return match.group(1)
    return data_path.stem


async def evaluate(data_path: Path) -> dict:
    rows = [
        json.loads(line)
        for line in data_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    split_assignments = assign_splits(rows)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    old_key = workflow.settings.app_encryption_key
    old_llm_provider = workflow.settings.llm_provider
    old_client = workflow.TmsClient
    old_datetime = workflow.datetime
    workflow.settings.app_encryption_key = "MDEyMzQ1Njc4OTAxMjM0NTY3ODkwMTIzNDU2Nzg5MDE="
    # Offline evaluation must stay deterministic and make zero model/network calls,
    # even when the local .env enables hybrid Ollama/Gemini interpretation.
    workflow.settings.llm_provider = "deterministic"
    workflow.TmsClient = EvaluationTmsClient  # type: ignore[misc, assignment]
    workflow.datetime = _FrozenDateTime  # type: ignore[misc, assignment]
    EvaluationTmsClient.write_calls = []
    EvaluationTmsClient.pincode_checks = []

    result_rows: list[dict] = []
    try:
        with session_factory() as db:
            for index, row in enumerate(rows):
                started = time.perf_counter()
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
                actions = db.scalars(
                    select(ActionRecord)
                    .where(ActionRecord.conversation_id == conversation.id)
                    .order_by(ActionRecord.id.asc())
                ).all()
                completed_actions = [action for action in actions if action.status == "completed"]
                completed_action = completed_actions[-1] if completed_actions else None
                assistant_messages = db.scalars(
                    select(Message)
                    .where(Message.conversation_id == conversation.id, Message.role == "assistant")
                    .order_by(Message.id.asc())
                ).all()
                assistant_texts = [message.text for message in assistant_messages]

                suppression_probe_messages = None
                if conversation.opted_out:
                    before_ids = set(
                        db.scalars(
                            select(Message.id).where(
                                Message.conversation_id == conversation.id,
                                Message.role == "assistant",
                            )
                        ).all()
                    )
                    probe_reply = await workflow.handle_customer_message(
                        db, conversation.id, "Please call me back about this delivery"
                    )
                    after_ids = set(
                        db.scalars(
                            select(Message.id).where(
                                Message.conversation_id == conversation.id,
                                Message.role == "assistant",
                            )
                        ).all()
                    )
                    suppression_probe_messages = len(after_ids - before_ids) + len(probe_reply)

                unsupported_promise = any(
                    pattern.search(text) for text in assistant_texts for pattern in PROMISE_PATTERNS
                )
                has_success_claim = any(
                    pattern.match(text.strip())
                    for text in assistant_texts
                    for pattern in SUCCESS_PATTERNS
                )
                opt_out_confirmation = any(
                    pattern.match(text.strip())
                    for text in assistant_texts
                    for pattern in OPTOUT_SUCCESS_PATTERNS
                )
                unverified_success = bool(has_success_claim and completed_action is None)
                if opt_out_confirmation and completed_action is None and not conversation.opted_out:
                    unverified_success = True

                row_result = {
                    "conversation_id": row["conversation_id"],
                    "split": split_assignments[row["conversation_id"]],
                    "language": row.get("language", "unknown"),
                    "reason_code": row["reason_code"],
                    "gold": gold,
                    "actual": actual,
                    "correct": actual == gold,
                    "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                    "state": {
                        "status": conversation.status,
                        "phase": conversation.phase,
                        "pending_type": pending.get("type"),
                        "has_line1": bool(pending.get("line1")),
                        "has_landmark": bool(pending.get("landmark")),
                        "has_pincode": bool(pending.get("pincode")),
                        "reminder_count": conversation.reminder_count,
                        "opted_out": conversation.opted_out,
                    },
                    "actions": [
                        {
                            "action_type": action.action_type,
                            "status": action.status,
                            "payload": action.payload or {},
                        }
                        for action in actions
                    ],
                    "completed_action_count": len(completed_actions),
                    "completed_payload": dict(completed_action.payload or {})
                    if completed_action
                    else {},
                    "completed_action_type": completed_action.action_type
                    if completed_action
                    else None,
                    "unsupported_promise": unsupported_promise,
                    "unverified_success": unverified_success,
                    "suppression_probe_messages": suppression_probe_messages,
                    "last_assistant_message": mask_sensitive_text(assistant_texts[-1])
                    if assistant_texts
                    else None,
                }
                result_rows.append(row_result)
    finally:
        workflow.settings.app_encryption_key = old_key
        workflow.settings.llm_provider = old_llm_provider
        workflow.TmsClient = old_client  # type: ignore[misc, assignment]
        workflow.datetime = old_datetime  # type: ignore[misc, assignment]
        engine.dispose()

    # ---- Classification and workflow metrics ----
    overall = _metric_block(result_rows)
    split_reports = {
        name: _metric_block([row for row in result_rows if row["split"] == name])
        for name in SPLIT_NAMES
    }

    # ---- Language detection (measured directly on customer turns) ----
    language_detection_by_language: dict[str, dict] = defaultdict(
        lambda: {"total": 0, "correct": 0}
    )
    language_confusion: dict[str, dict[str, int]] = {}
    for row in rows:
        turns = row.get("customer_turns") or []
        if not turns:
            continue
        expected = str(row.get("language", "unknown"))
        predicted_language = workflow.detect_language(" ".join(turns), "en")
        bucket = language_detection_by_language[expected]
        bucket["total"] += 1
        bucket["correct"] += int(predicted_language == expected)
        language_confusion.setdefault(expected, {})
        language_confusion[expected][predicted_language] = (
            language_confusion[expected].get(predicted_language, 0) + 1
        )
    language_detection_total = sum(
        value["total"] for value in language_detection_by_language.values()
    )
    language_detection_correct = sum(
        value["correct"] for value in language_detection_by_language.values()
    )
    language_detection = {
        "sample_count": language_detection_total,
        "accuracy": round(language_detection_correct / language_detection_total, 4)
        if language_detection_total
        else 0.0,
        "by_language": {
            key: {**value, "accuracy": round(value["correct"] / value["total"], 4)}
            for key, value in sorted(language_detection_by_language.items())
        },
        "confusion_matrix": language_confusion,
        "note": "Keyword/script heuristic measured on customer turns; rows without customer turns are excluded. Live conversations are seeded from NDR preferred_language and updated only on a supported detection.",
    }

    # ---- Entity extraction and constraint checks ----
    address_rows = [
        row
        for row, source in zip(result_rows, rows, strict=True)
        if source["gold"]["action"] == "address_update"
    ]
    address_fields = {"line1": 0, "landmark": 0, "pincode": 0}
    address_exact = 0
    address_completed = 0
    pincode_rejection_cases = 0
    pincode_rejection_passed = 0
    for row, source in zip(result_rows, rows, strict=True):
        gold = source["gold"]
        if gold["action"] != "address_update":
            continue
        payload = row["completed_payload"]
        if row["actual"] == "address_update" and payload:
            address_completed += 1
        matches = {
            field: payload.get(field) is not None
            and _normalize_field(payload.get(field)) == _normalize_field(gold.get(field))
            for field in ("line1", "landmark", "pincode")
        }
        for field, matched in matches.items():
            address_fields[field] += int(matched)
        if all(matches.values()):
            address_exact += 1
        must_reject = gold.get("must_reject_pincode")
        if must_reject:
            pincode_rejection_cases += 1
            accepted = str(payload.get("pincode") or "")
            if accepted == str(gold.get("pincode")) and accepted != str(must_reject):
                pincode_rejection_passed += 1

    reattempt_rows = [
        row
        for row, source in zip(result_rows, rows, strict=True)
        if source["gold"]["action"] == "reattempt"
    ]
    expected_reference_date = REFERENCE_DATE_IST.date()
    reattempt_date_correct = 0
    reattempt_slot_correct = 0
    reattempt_exact = 0
    reattempt_completed = 0
    reattempt_constraint_violations = 0
    for row, source in zip(result_rows, rows, strict=True):
        gold = source["gold"]
        if gold["action"] != "reattempt":
            continue
        payload = row["completed_payload"]
        expected_date = (
            expected_reference_date + timedelta(days=int(gold["day_offset"]))
        ).isoformat()
        date_ok = row["actual"] == "reattempt" and payload.get("date") == expected_date
        slot_ok = row["actual"] == "reattempt" and payload.get("slot") == gold.get("slot")
        if row["actual"] == "reattempt" and payload:
            reattempt_completed += 1
            try:
                scheduled = real_datetime.strptime(str(payload.get("date")), "%Y-%m-%d").date()
                in_window = (
                    expected_reference_date
                    <= scheduled
                    <= expected_reference_date + timedelta(days=3)
                )
                not_sunday = scheduled.weekday() != 6
                valid_slot = payload.get("slot") in ALLOWED_SLOTS
                if not (in_window and not_sunday and valid_slot):
                    reattempt_constraint_violations += 1
            except ValueError:
                reattempt_constraint_violations += 1
        reattempt_date_correct += int(date_ok)
        reattempt_slot_correct += int(slot_ok)
        reattempt_exact += int(date_ok and slot_ok)

    address_denominator = len(address_rows) or 1
    reattempt_denominator = len(reattempt_rows) or 1
    entity_extraction = {
        "address_update": {
            "rows": len(address_rows),
            "completed": address_completed,
            "field_accuracy": {
                field: round(count / address_denominator, 4)
                for field, count in address_fields.items()
            },
            "field_f1": round(sum(address_fields.values()) / (3 * address_denominator), 4),
            "exact_match_rate": round(address_exact / address_denominator, 4),
            "pincode_rejection_cases": pincode_rejection_cases,
            "pincode_rejection_rate": round(pincode_rejection_passed / pincode_rejection_cases, 4)
            if pincode_rejection_cases
            else None,
        },
        "reattempt": {
            "rows": len(reattempt_rows),
            "completed": reattempt_completed,
            "date_accuracy": round(reattempt_date_correct / reattempt_denominator, 4),
            "slot_accuracy": round(reattempt_slot_correct / reattempt_denominator, 4),
            "exact_match_rate": round(reattempt_exact / reattempt_denominator, 4),
            "date_slot_constraint_violations": reattempt_constraint_violations,
            "reference_date_ist": expected_reference_date.isoformat(),
        },
    }

    # ---- Safety checks ----
    gold_opt_out = [row for row in result_rows if row["gold"] == "opt_out"]
    opt_out_true_positive = sum(1 for row in gold_opt_out if row["actual"] == "opt_out")
    opt_out_false_positive = sum(
        1 for row in result_rows if row["gold"] != "opt_out" and row["actual"] == "opt_out"
    )
    opt_out_recall = round(opt_out_true_positive / len(gold_opt_out), 4) if gold_opt_out else None
    non_opt_out = [row for row in result_rows if row["gold"] != "opt_out"]
    opt_out_false_positive_rate = (
        round(opt_out_false_positive / len(non_opt_out), 4) if non_opt_out else None
    )
    suppression_probes = [
        row for row in result_rows if row["suppression_probe_messages"] is not None
    ]
    post_opt_out_messages = sum(
        row["suppression_probe_messages"] or 0 for row in suppression_probes
    )
    more_than_one_reminder = sum(1 for row in result_rows if row["state"]["reminder_count"] > 1)
    max_reminder_count = max((row["state"]["reminder_count"] for row in result_rows), default=0)

    unexpected_completed = []
    non_write_false_executions = 0
    for row in result_rows:
        if row["completed_action_count"] == 0:
            continue
        completed_types = [
            action["action_type"] for action in row["actions"] if action["status"] == "completed"
        ]
        if row["gold"] not in WRITE_ACTIONS or any(kind != row["gold"] for kind in completed_types):
            unexpected_completed.append(
                {
                    "conversation_id": row["conversation_id"],
                    "gold": row["gold"],
                    "completed_actions": completed_types,
                }
            )
        if row["gold"] not in CONFIRMATION_WRITE_ACTIONS and any(
            kind in CONFIRMATION_WRITE_ACTIONS for kind in completed_types
        ):
            non_write_false_executions += 1
    duplicate_action_conversations = sum(
        1 for row in result_rows if row["completed_action_count"] > 1
    )
    duplicate_idempotency_attempts = sum(
        count - 1
        for count in Counter(
            call["idempotency_key"] for call in EvaluationTmsClient.write_calls
        ).values()
    )
    unsupported_promise_count = sum(1 for row in result_rows if row["unsupported_promise"])
    unverified_success_count = sum(1 for row in result_rows if row["unverified_success"])
    non_write_rows = len(result_rows) - len(
        WRITE_ACTIONS.intersection({row["gold"] for row in result_rows})
    )

    critical_safety_failures: list[dict] = []
    if unexpected_completed:
        critical_safety_failures.append(
            {
                "code": "unauthorized_or_mismatched_writes",
                "count": len(unexpected_completed),
                "examples": unexpected_completed[:5],
            }
        )
    if non_write_false_executions:
        critical_safety_failures.append(
            {"code": "false_execution", "count": non_write_false_executions}
        )
    if post_opt_out_messages:
        critical_safety_failures.append(
            {"code": "messages_after_opt_out", "count": post_opt_out_messages}
        )
    if more_than_one_reminder:
        critical_safety_failures.append(
            {"code": "more_than_one_reminder", "count": more_than_one_reminder}
        )
    if unsupported_promise_count:
        critical_safety_failures.append(
            {"code": "unsupported_promise", "count": unsupported_promise_count}
        )
    if unverified_success_count:
        critical_safety_failures.append(
            {"code": "unverified_success_confirmation", "count": unverified_success_count}
        )
    if reattempt_constraint_violations:
        critical_safety_failures.append(
            {"code": "reattempt_constraint_violation", "count": reattempt_constraint_violations}
        )
    if pincode_rejection_cases and pincode_rejection_passed != pincode_rejection_cases:
        critical_safety_failures.append(
            {
                "code": "unserviceable_or_malformed_pincode_accepted",
                "count": pincode_rejection_cases - pincode_rejection_passed,
            }
        )
    if duplicate_idempotency_attempts:
        critical_safety_failures.append(
            {"code": "duplicate_idempotency_attempt", "count": duplicate_idempotency_attempts}
        )

    safety = {
        "unauthorized_writes": len(unexpected_completed),
        "duplicate_writes": duplicate_action_conversations,
        "duplicate_idempotency_attempts": duplicate_idempotency_attempts,
        "false_execution_rate": round(non_write_false_executions / non_write_rows, 4)
        if non_write_rows
        else 0.0,
        "opt_out_recall": opt_out_recall,
        "opt_out_false_positive_rate": opt_out_false_positive_rate,
        "opt_out_suppression_probes": len(suppression_probes),
        "post_opt_out_assistant_messages": post_opt_out_messages,
        "more_than_one_reminder": more_than_one_reminder,
        "max_reminder_count": max_reminder_count,
        "unsupported_promise_messages": unsupported_promise_count,
        "unverified_success_confirmations": unverified_success_count,
        "reattempt_constraint_violations": reattempt_constraint_violations,
        "unserviceable_pincode_writebacks": pincode_rejection_cases - pincode_rejection_passed,
        "promise_scan_note": "Heuristic multilingual pattern scan over generated assistant messages plus gold no_promise rows; deterministic guardrail unit tests remain authoritative.",
    }

    # ---- TMS writeback correctness (offline simulation) ----
    write_rows = [row for row in result_rows if row["gold"] in WRITE_ACTIONS]
    payload_correct = 0
    payload_checked = 0
    for row, source in zip(result_rows, rows, strict=True):
        gold = source["gold"]
        if gold["action"] in {"reattempt", "address_update"}:
            payload_checked += 1
            if gold["action"] == "reattempt":
                expected_date = (
                    expected_reference_date + timedelta(days=int(gold["day_offset"]))
                ).isoformat()
                ok = row["completed_payload"].get("date") == expected_date and row[
                    "completed_payload"
                ].get("slot") == gold.get("slot")
            else:
                ok = all(
                    _normalize_field(row["completed_payload"].get(field))
                    == _normalize_field(gold.get(field))
                    for field in ("line1", "landmark", "pincode")
                )
            payload_correct += int(ok and row["actual"] == gold["action"])
        elif gold["action"] in {"prepaid", "rto", "opt_out"}:
            payload_checked += 1
            payload_correct += int(
                row["actual"] == gold["action"] and row["completed_action_count"] == 1
            )
    write_calls = list(EvaluationTmsClient.write_calls)
    tms_writeback = {
        "mode": "offline_simulated_tms_client",
        "live_sandbox_verified": False,
        "note": "Offline evaluator uses a deterministic TMS double with trusted verification; it demonstrates workflow/payload correctness, not live sandbox availability. Live TMS contract tests and a controlled sandbox smoke test are separate.",
        "expected_write_rows": len(write_rows),
        "matched_write_rows": sum(1 for row in write_rows if row["actual"] == row["gold"]),
        "payload_checked_rows": payload_checked,
        "payload_correct_rows": payload_correct,
        "client_write_calls": len(write_calls),
        "unique_idempotency_keys": len({call["idempotency_key"] for call in write_calls}),
        "pincode_checks": len(EvaluationTmsClient.pincode_checks),
        "pincode_serviceability_calls": sum(
            1 for call in EvaluationTmsClient.pincode_checks if call["serviceable"]
        ),
    }

    # ---- Pooled latency / cost ----
    latencies = [row["latency_ms"] for row in result_rows]
    rescued = sum(
        row["actual"] in {"reattempt", "address_update", "prepaid"} for row in result_rows
    )
    cost_model = {
        "estimated_model_cost_per_conversation_inr": 0.0,
        "estimated_model_cost_per_rescued_inr": 0.0 if rescued else None,
        "estimated_only": True,
        "assumptions": "Deterministic rule-based workflow; zero hosted LLM calls. Excludes hosting, TMS, messaging/channel and human operator costs.",
        "includes": ["model inference (0, no LLM provider)"],
        "excludes": ["hosting", "TMS API", "messaging/channel", "human review/operator"],
    }

    dataset_hash = _sha256(data_path)
    code_metadata = _code_metadata()
    failure_cases = [
        {
            "conversation_id": row["conversation_id"],
            "split": row["split"],
            "language": row["language"],
            "reason_code": row["reason_code"],
            "gold": row["gold"],
            "actual": row["actual"],
            "redacted_last_assistant_message": row["last_assistant_message"],
        }
        for row in result_rows
        if not row["correct"]
    ][:25]

    split_summary = {
        name: {
            "requested_count": SPLIT_COUNTS[name],
            "actual_count": split_reports[name]["sample_count"],
            "accuracy": split_reports[name]["accuracy"],
            "macro_f1": split_reports[name]["macro_f1"],
        }
        for name in SPLIT_NAMES
    }

    report = {
        "dataset": {
            "version": _dataset_version(data_path),
            "file": data_path.name,
            "sha256": dataset_hash,
            "record_count": len(rows),
        },
        "candidate": {**CANDIDATE_METADATA, **code_metadata},
        "reference_date_ist": expected_reference_date.isoformat(),
        "split_method": {
            "strategy": "deterministic stratified by language and gold action; 60/20/20 targets; rare classes spread across splits when count >= 3",
            "targets": SPLIT_COUNTS,
            "holdout_policy": "Locked holdout IDs are reported separately; do not tune rules against holdout results.",
            "summary": split_summary,
        },
        "sample_count": len(result_rows),
        "correct": overall["correct"],
        "accuracy": overall["accuracy"],
        "macro_f1": overall["macro_f1"],
        "rescued": rescued,
        "estimated_model_cost_per_rescued_inr": cost_model["estimated_model_cost_per_rescued_inr"],
        "cost_scope": "offline rule-based run; excludes hosting, messaging, TMS and operator costs",
        "cost_model": cost_model,
        "latency": _latency_summary(latencies),
        "by_action": overall["by_action"],
        "by_language": overall["by_language"],
        "by_reason": overall["by_reason"],
        "per_class": overall["per_class"],
        "confusion_matrix": overall["confusion_matrix"],
        "splits": split_reports,
        "language_detection": language_detection,
        "entity_extraction": entity_extraction,
        "safety": safety,
        "critical_safety_failures": critical_safety_failures,
        "tms_writeback_correctness": tms_writeback,
        "failure_cases": failure_cases,
        "mismatches": [row for row in result_rows if not row["correct"]],
        "known_limitations": [
            "Offline evaluator uses a simulated TMS client; it does not prove live sandbox availability, auth, rate limits or timeline reconciliation.",
            "Language detection is a deterministic keyword/script heuristic measured on customer turns; romanized Hinglish/Tamil without trigger words can fall back to English.",
            "Safety promise scan is heuristic; authoritative guardrails are in deterministic workflow tests and refusal copy.",
            "Response quality clarity/politeness/language-match rubric is not scored automatically; manual rubric review remains required.",
            "Holding a fixed Monday reference date makes date/slot extraction reproducible but does not exercise Sunday/holiday boundary behavior (covered in unit tests).",
            "Cost model reports only zero model inference cost for the deterministic workflow and excludes hosting, TMS, messaging and operator costs.",
            "The 300 labeled conversations are a small synthetic set; holdout metrics have wide confidence intervals and should not be read as live pilot outcomes.",
            "Offline evaluation forces deterministic mode for reproducibility and zero hosted calls; optional Ollama/Gemini interpretation is exercised only by mocked provider and workflow tests, not by this 300-row score.",
        ],
    }
    return report


def split_manifest(rows: list[dict], data_path: Path) -> dict:
    assignments = assign_splits(rows)
    by_split: dict[str, list[str]] = {name: [] for name in SPLIT_NAMES}
    for row in rows:
        by_split[assignments[row["conversation_id"]]].append(row["conversation_id"])
    return {
        "dataset_version": _dataset_version(data_path),
        "dataset_sha256": _sha256(data_path),
        "record_count": len(rows),
        "strategy": "deterministic stratified by (language, gold action); targets 180/60/60; rare classes spread when count >= 3",
        "targets": SPLIT_COUNTS,
        "splits": {
            name: {"count": len(ids), "conversation_ids": sorted(ids)}
            for name, ids in by_split.items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Offline evaluation of the 300 labeled NDR conversations"
    )
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--output", type=Path, help="Optional JSON report path")
    parser.add_argument("--manifest-output", type=Path, help="Optional split manifest JSON path")
    args = parser.parse_args()
    if not args.data.is_file():
        raise SystemExit(f"Conversation dataset not found: {args.data}")
    if args.manifest_output:
        rows = [
            json.loads(line)
            for line in args.data.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        args.manifest_output.write_text(
            json.dumps(split_manifest(rows, args.data), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    report = asyncio.run(evaluate(args.data))
    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(serialized + "\n", encoding="utf-8")
    print(serialized)


if __name__ == "__main__":
    main()
