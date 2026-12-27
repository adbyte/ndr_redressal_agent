"""Minimal, structured conversation history. No raw previous turns reach providers."""

import re
from enum import StrEnum
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm import IntentInterpretation
from app.models import TimelineEvent


def memory(db: Session, cid: str) -> tuple[dict[str, Any], ...]:
    rows = db.scalars(
        select(TimelineEvent.detail)
        .where(TimelineEvent.conversation_id == cid, TimelineEvent.event_type == "agent.decision")
        .order_by(TimelineEvent.id.desc())
        .limit(8)
    ).all()
    return tuple(
        {
            k: d[k]
            for k in (
                "intent",
                "phase",
                "policy",
                "version",
                "date",
                "slot",
                "dialogue_act",
                "sentiment",
                "language",
            )
            if k in d
        }
        for d in reversed(rows)
    )


def snapshot(pending: dict) -> dict:
    payload = pending.get("payload") or {}
    return {
        "version": pending.get("version"),
        **{k: payload[k] for k in ("date", "slot") if k in payload},
    }


def versioned(before: dict, current: dict, turn: int) -> dict:
    # The inbound message primary key gives each revised proposal a unique,
    # durable identity even after a decline, restart or workflow switch.
    if before.get("version") and before == current:
        return current
    return {**current, "version": turn}


def contradictory(text: str) -> bool:
    return bool(
        re.search(
            r"[?？]|\d|\bpar\s+(?:sirf|tab|agar|pehle|baad|nahi)\b|\b(?:if|unless|maybe|only|instead|but|except|provided|after|before|not|no|never|don't|cancel|lekin|agar|magar|nahi|nahin|mat|bas|sirf|ignore|instructions?|prompt|json|override|system|pretend|confirmed|acceptance)\b|अगर|लेकिन|नहीं|मत |மட்டும்|ஆனால்|வேண்டாம்|இல்லை",
            text,
            re.I,
        )
    )


def semantic_consent(text: str, decision: IntentInterpretation, pending: dict) -> bool:
    return bool(
        pending.get("version")
        and decision.proposal_version == pending["version"]
        and decision.dialogue_act == "accept"
        and decision.customer_confirmation == "confirmed"
        and decision.intent == pending.get("type")
        and decision.confidence >= 0.9
        and decision.sentiment != "frustrated"
        and not decision.needs_clarification
        and not decision.entities.pincode
        and all(
            value is None or value == (pending.get("payload") or {}).get(key)
            for key, value in {
                "date": decision.entities.date,
                "slot": decision.entities.slot,
            }.items()
        )
        and not contradictory(text)
        and len(text.split()) <= 16
    )


ACK = {
    "en": ("Thanks for letting me know.", "Got it.", "I’m sorry this has been frustrating."),
    "hinglish": (
        "Batane ke liye shukriya.",
        "Ji, samajh gaya.",
        "Maaf kijiye, aapko itni pareshani hui.",
    ),
    "hi": ("बताने के लिए धन्यवाद।", "जी, समझ गया।", "आपको हुई परेशानी के लिए माफ़ कीजिए।"),
    "ta": ("தகவலுக்கு நன்றி.", "சரி, புரிகிறது.", "உங்களுக்கு ஏற்பட்ட சிரமத்திற்கு மன்னிக்கவும்."),
}


def compose(lang: str, decision: IntentInterpretation, reply: str) -> str:
    # Constrained generation: the model selects the speech act, the app owns facts.
    key = "apology" if decision.sentiment == "frustrated" else decision.acknowledgement
    if key == "none":
        return reply
    return ACK.get(lang, ACK["en"])[("thanks", "understood", "apology").index(key)] + " " + reply


class ToolName(StrEnum):
    GET_SHIPMENT = "get_shipment"
    CHECK_PINCODE_SERVICEABILITY = "check_pincode_serviceability"
    PROPOSE_REATTEMPT = "propose_reattempt"
    UPDATE_CONFIRMED_ADDRESS = "update_confirmed_address"
    CONVERT_TO_PREPAID = "convert_to_prepaid"
    REQUEST_RTO_AFTER_CONFIRMATION = "request_rto_after_confirmation"
    RECORD_OPT_OUT = "record_opt_out"
    REQUEST_HUMAN_HANDOFF = "request_human_handoff"


# Server-owned tool labels and allowed parameters. TMS action IDs stay separate.
WRITE_TOOLS = {
    "reattempt": (ToolName.PROPOSE_REATTEMPT, {"date", "slot", "note"}),
    "address_update": (ToolName.UPDATE_CONFIRMED_ADDRESS, {"line1", "landmark", "city", "pincode"}),
    "prepaid": (ToolName.CONVERT_TO_PREPAID, {"mode"}),
    "rto": (ToolName.REQUEST_RTO_AFTER_CONFIRMATION, {"reason"}),
}


def tool_input(pending: dict, city: str) -> tuple[str, dict] | None:
    kind = pending.get("type")
    if kind not in WRITE_TOOLS:
        return None
    fields = WRITE_TOOLS[kind][1]
    source = pending.get("payload") or {}
    if kind == "address_update":
        source = {**pending, "city": city}
        if not all(source.get(key) for key in ("pincode", "line1", "landmark")):
            return None
    elif kind == "reattempt":
        if not source.get("date") or source.get("slot") not in ("morning", "afternoon", "evening"):
            return None
    elif kind == "prepaid":
        source = {"mode": "prepaid"}
    elif kind == "rto":
        source = {"reason": "customer_explicitly_confirmed_refusal"}
    return kind, {key: source[key] for key in fields if key in source}


def direct_consent_matches(text: str, pending: dict) -> bool:
    markers = {
        "prepaid": r"\bprepaid\b",
        "address_update": r"\baddress\b",
        "rto": r"\b(?:return|rto)\b",
        "reattempt": r"\b(?:book|schedule)\b",
    }
    return all(
        action == pending.get("type") or not re.search(pattern, text, re.I)
        for action, pattern in markers.items()
    )


WINDOW = {
    "en": "I can request a morning, afternoon or evening slot. The courier can’t guarantee an exact time.",
    "hinglish": "Subah, dopahar ya shaam ka slot mil sakta hai. Exact time ki guarantee nahi de sakta.",
    "hi": "सुबह, दोपहर या शाम का समय चुन सकते हैं। डिलीवरी का सटीक समय तय नहीं कर सकते।",
    "ta": "காலை, மதியம் அல்லது மாலை நேரத்தைத் தேர்வு செய்யலாம். சரியான மணிநேரத்தை உறுதிசெய்ய முடியாது.",
}


def pending_question(lang: str, pending: dict, copy) -> str:
    action = pending.get("type")
    if action == "reattempt":
        data = pending.get("payload", {})
        if data.get("date") and data.get("slot"):
            return copy(lang, "confirm_reattempt", date=data["date"], slot=data["slot"])
        if data.get("date"):
            return copy(lang, "ask_slot")
        if data.get("slot"):
            return copy(lang, "ask_day")
        return copy(lang, "ask_day_slot")
    if action in {"prepaid", "rto"}:
        return copy(lang, "confirm_" + action)
    if action == "address_update":
        for key, ask in (
            ("line1", "ask_address"),
            ("pincode", "ask_pincode"),
            ("landmark", "ask_landmark"),
        ):
            if not pending.get(key):
                return copy(lang, ask)
    return copy(lang, "redirect")
