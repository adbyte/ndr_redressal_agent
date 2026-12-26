"""Explicitly-triggered live sandbox smoke test.

This script performs REAL write-backs against the configured TMS sandbox on
fresh isolated AWBs. It must never be run in CI. Invoke it manually with
``--confirm-live`` and valid credentials in the environment / ``.env.local``:

    cd backend
    python -m scripts.smoke_live --confirm-live

It checks:
1. ``/health/ready`` (database migrated, encryption/TMS configured).
2. A live Demo Lab scenario creates a fresh sandbox NDR, performs a confirmed
   re-attempt write-back through the real TMS client, and verifies the action
   in the shipment timeline.
3. The evaluator contract (``EVALUATOR_ENABLED=true`` in-process only) creates
   a fresh sandbox NDR, starts a conversation with the per-conversation
   ``tms_api_key``, and synchronously completes a confirmed re-attempt write
   plus timeline verification.
4. None of the response payloads contain the configured secrets.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def _valid_day() -> str:
    day = datetime.now(IST).date() + timedelta(days=1)
    while day.weekday() == 6:
        day += timedelta(days=1)
    return day.isoformat()


def _find_verified_action(detail: dict[str, Any], action_type: str | None = None) -> dict[str, Any]:
    for action in detail.get("actions", []):
        if action.get("status") != "completed":
            continue
        if action_type is not None and action.get("action_type") != action_type:
            continue
        if action.get("timeline_verified") is True:
            return action
    raise AssertionError("No completed, timeline-verified action found")


async def _create_fresh_ndr(api_key: str) -> dict[str, Any]:
    from app import main

    client = main._client(api_key)
    return await client.create_sandbox_ndr(
        reason_code="CUSTOMER_NOT_REACHABLE",
        language="en",
        customer_name="Smoke Eval",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--confirm-live",
        action="store_true",
        help="Required acknowledgement that this performs real sandbox write-backs.",
    )
    parser.add_argument("--all-scenarios", action="store_true")
    args = parser.parse_args()
    if not args.confirm_live:
        print("Refusing to run without --confirm-live (this performs live sandbox writes).")
        return 2

    # Keep the smoke isolated: no background loops, evaluator enabled in-process.
    os.environ["INPROCESS_WORKERS"] = "false"
    os.environ["EVALUATOR_ENABLED"] = "true"

    from fastapi.testclient import TestClient

    from app import main
    from app.config import settings

    missing = [
        name
        for name in ("TMS_API_KEY", "APP_ENCRYPTION_KEY", "OPS_API_TOKEN")
        if not getattr(settings, name.lower(), None)
    ]
    if missing:
        print(f"Missing required configuration: {', '.join(missing)}")
        return 2

    secrets_to_check = [
        settings.tms_api_key or "",
        settings.app_encryption_key or "",
        settings.ops_api_token or "",
    ]
    bodies: list[str] = []

    def _call(client: TestClient, method: str, url: str, **kwargs: Any):
        response = client.request(method, url, **kwargs)
        bodies.append(response.text)
        return response

    ops_headers = {"X-Ops-Token": settings.ops_api_token or ""}
    summary: dict[str, Any] = {}

    # 1. Health readiness
    with TestClient(main.app) as client:
        ready = _call(client, "GET", "/health/ready")
        assert ready.status_code == 200, f"/health/ready returned {ready.status_code}: {ready.text}"
        ready_body = ready.json()
        assert ready_body["checks"]["database"]["status"] == "ok"
        assert ready_body["checks"]["encryption"]["configured"] is True
        assert ready_body["checks"]["tms"]["configured"] is True
        summary["ready"] = True

        # 2. Live Demo Lab scenario (fresh sandbox NDR + real write-back)
        demo = _call(
            client,
            "POST",
            "/api/ops/demo/run",
            headers=ops_headers,
            json={"scenario_id": "hinglish_reattempt"},
        )
        assert demo.status_code == 200, f"demo run returned {demo.status_code}: {demo.text}"
        demo_body = demo.json()
        assert demo_body["mode"] == "live_sandbox"
        demo_action = _find_verified_action(demo_body, "reattempt")
        summary["demo"] = {
            "awb": demo_body["awb"],
            "conversation_id": demo_body["conversation_id"],
            "action_id": demo_action["id"],
            "action_type": demo_action["action_type"],
            "status": demo_action["status"],
            "timeline_verified": demo_action["timeline_verified"],
            "final_status": demo_body["final_state"]["status"],
        }

        # 3. Evaluator contract with a separate fresh sandbox AWB
        ndr = asyncio.run(_create_fresh_ndr(settings.tms_api_key or ""))
        awb = str(ndr["awb"])
        started = _call(
            client,
            "POST",
            "/api/eval/conversations",
            json={"awb": awb, "tms_api_key": settings.tms_api_key},
        )
        assert started.status_code == 200, (
            f"eval start returned {started.status_code}: {started.text}"
        )
        started_body = started.json()
        conversation_id = started_body["conversation_id"]
        assert started_body["messages"] and started_body["messages"][0]["text"]

        day = _valid_day()
        first = _call(
            client,
            "POST",
            f"/api/eval/conversations/{conversation_id}/messages",
            json={"text": f"Please reattempt on {day} evening"},
        )
        assert first.status_code == 200, f"eval turn 1 returned {first.status_code}: {first.text}"
        first_body = first.json()
        assert first_body["messages"] and first_body["messages"][0]["text"]

        confirm = _call(
            client,
            "POST",
            f"/api/eval/conversations/{conversation_id}/messages",
            json={"text": "Yes, confirm"},
        )
        assert confirm.status_code == 200, (
            f"eval turn 2 returned {confirm.status_code}: {confirm.text}"
        )
        confirm_body = confirm.json()
        assert confirm_body["messages"] and confirm_body["messages"][0]["text"]

        detail = _call(
            client,
            "GET",
            f"/api/v1/conversations/{conversation_id}",
            headers=ops_headers,
        )
        assert detail.status_code == 200, f"conversation detail returned {detail.status_code}"
        detail_body = detail.json()
        action = _find_verified_action(detail_body, "reattempt")
        summary["eval"] = {
            "awb": awb,
            "conversation_id": conversation_id,
            "action_id": action["id"],
            "action_type": action["action_type"],
            "status": action["status"],
            "timeline_verified": action["timeline_verified"],
            "final_status": detail_body["status"],
        }

        if args.all_scenarios:
            for scenario in (
                "hindi_address",
                "tamil_future_delivery",
                "cod_prepaid",
                "refusal_rto",
                "stop_opt_out",
                "no_reply_reminder",
            ):
                response = _call(
                    client,
                    "POST",
                    "/api/ops/demo/run",
                    headers=ops_headers,
                    json={"scenario_id": scenario},
                )
                assert response.status_code == 200, (scenario, response.status_code)
                case = response.json()
                state = case["final_state"]
                if scenario == "no_reply_reminder":
                    assert state["reminder_count"] == 1, scenario
                else:
                    assert case["actions"], scenario
                    _find_verified_action(case)
                summary[scenario] = "passed"

    # 4. Secret-leak check over every response body
    combined = "\n".join(bodies)
    for secret in secrets_to_check:
        if secret:
            assert secret not in combined, "Configured secret leaked into an API response"
    summary["secret_leak_check"] = "passed"
    summary["status"] = "passed"
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
