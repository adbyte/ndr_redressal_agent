"""Verify TMS writes against the shipment timeline.

A successful HTTP response is not proof of a recovered shipment. After every
write we fetch the shipment projection and check that the expected state or
timeline event is present before reporting success to the customer.
"""

from typing import Any


def _timeline(shipment: dict[str, Any]) -> list[dict[str, Any]]:
    timeline = shipment.get("timeline")
    if not isinstance(timeline, list):
        return []
    return [item for item in timeline if isinstance(item, dict)]


def _event_names(shipment: dict[str, Any]) -> set[str]:
    return {str(item.get("event", "")).upper() for item in _timeline(shipment)}


def _detail_text(shipment: dict[str, Any], event: str) -> str:
    parts = [
        str(item.get("detail", ""))
        for item in _timeline(shipment)
        if str(item.get("event", "")).upper() == event
    ]
    return " ".join(parts)


def action_confirmed_by_shipment(
    action: str,
    payload: dict[str, Any],
    shipment: dict[str, Any],
) -> bool:
    if not isinstance(shipment, dict):
        return False
    events = _event_names(shipment)

    if action == "reattempt":
        date = str(payload.get("date", ""))
        slot = str(payload.get("slot", ""))
        next_attempt = shipment.get("next_attempt")
        if (
            str(shipment.get("status", "")).upper() == "REATTEMPT_SCHEDULED"
            and isinstance(next_attempt, dict)
            and str(next_attempt.get("date", "")) == date
            and str(next_attempt.get("slot", "")) == slot
        ):
            return True
        detail = _detail_text(shipment, "REATTEMPT_SCHEDULED")
        return "REATTEMPT_SCHEDULED" in events and date in detail and slot in detail

    if action == "address_update":
        raw_address = shipment.get("address")
        address: dict[str, Any] = raw_address if isinstance(raw_address, dict) else {}
        line1 = str(payload.get("line1", "")).strip().lower()
        landmark = str(payload.get("landmark", "")).strip().lower()
        pincode = str(payload.get("pincode", "")).strip()
        address_matches = (
            str(address.get("line1", "")).strip().lower() == line1
            and str(address.get("landmark", "")).strip().lower() == landmark
            and str(address.get("pincode", "")).strip() == pincode
        )
        if address_matches:
            return True
        if "ADDRESS_UPDATED" not in events:
            return False
        detail = _detail_text(shipment, "ADDRESS_UPDATED").lower()
        return pincode in detail and (not line1 or line1 in detail)

    if action == "prepaid":
        mode = str(shipment.get("payment_mode", "")).upper()
        if mode in {"PREPAID", "PREPAID_PENDING"} or shipment.get("payment_link"):
            return True
        return "PAYMENT_LINK_SENT" in events or "PAYMENT_MODE_UPDATED" in events

    if action == "rto":
        return (
            str(shipment.get("status", "")).upper() == "RTO_CONFIRMED" or "RTO_CONFIRMED" in events
        )

    if action == "opt_out":
        return bool(shipment.get("opted_out")) or "CUSTOMER_OPTED_OUT" in events

    return False
