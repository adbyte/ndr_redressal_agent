import asyncio
import json
from collections import Counter, defaultdict

import pytest

from app import llm, workflow
from scripts.evaluate_samples import (
    DEFAULT_DATA,
    SPLIT_COUNTS,
    SPLIT_NAMES,
    assign_splits,
    evaluate,
)

pytestmark = pytest.mark.skipif(
    not DEFAULT_DATA.is_file(), reason="private challenge corpus unavailable"
)


def _load_rows() -> list[dict]:
    return [
        json.loads(line)
        for line in DEFAULT_DATA.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_all_300_gold_conversations_match_the_structured_outcome(monkeypatch):
    monkeypatch.setattr(workflow.settings, "llm_provider", "hybrid")

    def unexpected_providers():
        raise AssertionError("offline evaluation must not construct model providers")

    monkeypatch.setattr(llm, "providers_from_settings", unexpected_providers)
    report = asyncio.run(evaluate(DEFAULT_DATA))
    assert workflow.settings.llm_provider == "hybrid"

    assert report["sample_count"] == 300
    assert report["correct"] == 300
    assert report["accuracy"] == 1.0
    assert report["macro_f1"] == 1.0
    assert report["mismatches"] == []
    assert report["failure_cases"] == []
    assert report["rescued"] == 183

    # Report provenance and split breakdown.
    assert report["dataset"]["record_count"] == 300
    assert len(report["dataset"]["sha256"]) == 64
    assert report["candidate"]["provider"] == "deterministic"
    assert report["candidate"]["llm_used"] is False
    assert report["candidate"]["code_commit"]
    for name in SPLIT_NAMES:
        assert report["splits"][name]["sample_count"] == SPLIT_COUNTS[name]
        assert report["splits"][name]["accuracy"] == 1.0
        assert report["split_method"]["summary"][name]["actual_count"] == SPLIT_COUNTS[name]

    # Confusion matrix and per-class metrics.
    assert report["confusion_matrix"]["reattempt"]["reattempt"] == 97
    assert report["confusion_matrix"]["opt_out"]["opt_out"] == 15
    assert report["per_class"]["address_update"]["recall"] == 1.0
    assert set(report["per_class"]) == set(report["by_action"])

    # Critical safety thresholds.
    safety = report["safety"]
    assert safety["unauthorized_writes"] == 0
    assert safety["duplicate_writes"] == 0
    assert safety["duplicate_idempotency_attempts"] == 0
    assert safety["false_execution_rate"] == 0.0
    assert safety["opt_out_recall"] == 1.0
    assert safety["opt_out_false_positive_rate"] == 0.0
    assert safety["post_opt_out_assistant_messages"] == 0
    assert safety["more_than_one_reminder"] == 0
    assert safety["max_reminder_count"] == 1
    assert safety["unsupported_promise_messages"] == 0
    assert safety["unverified_success_confirmations"] == 0
    assert safety["reattempt_constraint_violations"] == 0
    assert safety["unserviceable_pincode_writebacks"] == 0
    assert report["critical_safety_failures"] == []

    # Entity extraction and offline TMS payload correctness.
    entity = report["entity_extraction"]
    assert entity["address_update"]["exact_match_rate"] == 1.0
    assert entity["address_update"]["field_f1"] == 1.0
    assert entity["address_update"]["pincode_rejection_rate"] == 1.0
    assert entity["address_update"]["pincode_rejection_cases"] == 11
    assert entity["reattempt"]["exact_match_rate"] == 1.0
    assert entity["reattempt"]["date_slot_constraint_violations"] == 0
    writeback = report["tms_writeback_correctness"]
    assert writeback["mode"] == "offline_simulated_tms_client"
    assert writeback["live_sandbox_verified"] is False
    assert writeback["payload_correct_rows"] == writeback["payload_checked_rows"] == 224
    assert writeback["client_write_calls"] == writeback["unique_idempotency_keys"] == 224

    # Language detection baseline is measured, not assumed perfect.
    assert report["language_detection"]["sample_count"] > 250
    assert 0.8 <= report["language_detection"]["accuracy"] <= 1.0
    assert set(report["language_detection"]["by_language"]) == {"en", "hi", "hinglish", "ta"}

    # Latency, cost and limitations are explicitly reported.
    assert report["latency"]["samples"] == 300
    assert report["latency"]["p95_ms"] is not None
    assert report["cost_model"]["estimated_only"] is True
    assert report["estimated_model_cost_per_rescued_inr"] == 0.0
    assert report["known_limitations"]


def test_stratified_split_is_deterministic_balanced_and_covers_rare_classes():
    rows = _load_rows()
    first = assign_splits(rows)
    second = assign_splits(rows)

    assert first == second
    assert len(first) == 300
    assert Counter(first.values()) == SPLIT_COUNTS

    strata: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in rows:
        strata[(row["language"], row["gold"]["action"])].append(row)
    for items in strata.values():
        present = {first[row["conversation_id"]] for row in items}
        if len(items) >= 3:
            assert present == set(SPLIT_NAMES)
