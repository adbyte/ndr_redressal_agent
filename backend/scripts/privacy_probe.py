"""Offline synthetic span-recall smoke check. Never accepts live inputs or remote URLs."""

import argparse
import json
import time

import httpx

CASES = [
    (
        "I am Alex Test, send to Flat 18, Sample Heights near Demo Clinic after noon",
        ["Alex Test", "Flat 18", "Sample Heights", "Demo Clinic"],
    ),
    (
        "mera naam Kiran Test hai, Sample medical ke peeche 17 Green Lane",
        ["Kiran Test", "Sample medical", "17 Green Lane"],
    ),
    ("12 bje ke bad karna", []),
    ("मेरा नाम किरण है, मकान १२, नमूना नगर", ["किरण", "१२", "नमूना नगर"]),
    ("என் பெயர் குமார், வீட்டு எண் 12, மாதிரி தெரு", ["குமார்", "12", "மாதிரி தெரு"]),
    ("tomorrow afternoon please", []),
]


def main(model: str):
    hits = missed = false_alarms = 0
    started = time.monotonic()
    with httpx.Client(base_url="http://127.0.0.1:11434", trust_env=False, timeout=90) as client:
        for sentence, expected in CASES:
            result = client.post(
                "/api/chat",
                json={
                    "model": model,
                    "stream": False,
                    "think": False,
                    "options": {"temperature": 0, "num_ctx": 2048, "num_predict": 128},
                    "messages": [
                        {
                            "role": "system",
                            "content": "Extract literal names, address lines, landmarks and personal identifiers in the input language. Return exact substrings as spans. Exclude clock times and days. Return empty spans if none.",
                        },
                        {"role": "user", "content": sentence},
                    ],
                    "format": {
                        "type": "object",
                        "properties": {"spans": {"type": "array", "items": {"type": "string"}}},
                        "required": ["spans"],
                    },
                },
            )
            result.raise_for_status()
            spans = json.loads(result.json()["message"]["content"])["spans"]
            covered = " ".join(x for x in spans if x in sentence)
            hits += sum(item in covered for item in expected)
            missed += sum(item not in covered for item in expected)
            false_alarms += int(not expected and bool(spans))
    print(
        json.dumps(
            dict(
                model=model,
                matched=hits,
                missed=missed,
                clean_turns_flagged=false_alarms,
                seconds=round(time.monotonic() - started, 2),
            )
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=["qwen3:8b", "qwen3:1.7b"], default="qwen3:8b")
    main(parser.parse_args().model)
