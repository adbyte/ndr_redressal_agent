import asyncio

from scripts.evaluate_samples import DEFAULT_DATA, evaluate


def test_all_300_gold_conversations_match_the_structured_outcome():
    report = asyncio.run(evaluate(DEFAULT_DATA))

    assert report["sample_count"] == 300
    assert report["correct"] == 300
    assert report["mismatches"] == []
