"""Only the matching NDR supplies order facts. Do not put order contents into the LLM context."""

import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Conversation, TimelineEvent
from app.security import decrypt_secret, encrypt_secret


def asks_order(text: str) -> bool:
    return bool(
        re.search(
            r"\b(?:(?:which|what|kaun|kon|koun|kons|kauns|kouns)(?:'s|sa|si|a|i)?\s+(?:sa\s+|si\s+)?(?:order|parcel|product|package|item|shipment|brand|delivery)|what (?:did i order|is (?:in|inside) (?:the|my) (?:order|parcel|package))|(?:order|parcel|product|item|package) (?:details|kaunsa|konsa|kya|kis ka)|kya order ki(?:ya|a)|kis (?:cheez|chiz|order) (?:ka|ki)|enna (?:order|parcel)|entha order)\b"
            r"|(?:कौन\s*सा|किस|कौन\s*सी)\s*(?:ऑर्डर|आर्डर|पार्सल|सामान|चीज़|प्रोडक्ट)|क्या मंगाया|(?:எந்த|என்ன)\s*(?:ஆர்டர்|பொருள்|பார்சல்)",
            text,
            re.I,
        )
    )


def asks_payment_amount(text: str) -> bool:
    return bool(
        re.search(
            r"\b(?:how much (?:do i|would i|will i|should i)?\s*(?:have to\s*)?(?:pay|owe)|"
            r"how much is (?:the\s+)?(?:order|total|amount|price|cost)|"
            r"what(?:'s| is) (?:the\s+)?(?:order\s+)?(?:total|amount|price|cost)|"
            r"(?:order\s+)?(?:total|amount|price|cost)\s+(?:kitna|kitni|kya|how much)|"
            r"kitne\s+(?:paise|pese|rup(?:aye|ay))\s+(?:dene|dena|dunga|dungi)|"
            r"kitna\s+(?:paisa|paise|pese|rupaye)\s+(?:dena|dene|pay)|"
            r"kitna\s+pay\s+karna|(?:paisa|paise|pese)\s+kitne|kitna amount|price kya)\b"
            r"|(?:कितने\s*(?:पैसे|रुपये)\s*(?:देने|देना|चुकाने)|कितना\s*(?:पैसा|पैसे|रुपया|रुपये)\s*(?:देना|चुकाना)|"
            r"(?:कुल\s*)?(?:कीमत|राशि|दाम)\s*कितना|ऑर्डर\s*(?:की\s*)?(?:कीमत|राशि|दाम))"
            r"|(?:எவ்வளவு\s*(?:பணம்|செலுத்த)|எவ்வளவு\s*(?:ரூபாய்|தொகை))",
            text,
            re.I,
        )
    )


def _label(value: Any) -> str:
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 80:
        return ""
    if re.search(
        r"[\r\n@<>:/\\]|\d{6}|(?:\d[\s-]*){8}|www\.|\b(?:https?|otp|upi|password|pay now|click here)\b",
        value,
        re.I,
    ):
        return ""
    return " ".join(value.split())


def extract(ndr: dict) -> dict:
    items = ndr.get("items")
    names = []
    if isinstance(items, list):
        for item in items[:4]:
            if not isinstance(item, dict) or not (name := _label(item.get("name"))):
                continue
            qty = item.get("qty")
            names.append(f"{name} × {qty}" if type(qty) is int and 1 < qty < 1000 else name)
    return {
        "brand": _label(ndr.get("brand")),
        "items": names,
        "more": isinstance(items, list) and len(items) > 4,
    }


def save(db: Session, c: Conversation, facts: dict) -> None:
    db.add(
        TimelineEvent(
            awb=c.awb,
            conversation_id=c.id,
            event_type="order.context",
            detail={"order_ciphertext": encrypt_secret(json.dumps(facts, ensure_ascii=False))},
        )
    )


def load(db: Session, c: Conversation) -> dict | None:
    row = db.scalar(
        select(TimelineEvent.detail)
        .where(
            TimelineEvent.conversation_id == c.id,
            TimelineEvent.awb == c.awb,
            TimelineEvent.event_type == "order.context",
        )
        .order_by(TimelineEvent.id.desc())
        .limit(1)
    )
    return json.loads(decrypt_secret(row["order_ciphertext"])) if row else None


def describe(lang: str, facts: dict, awb: str, *, opening: bool = False) -> str:
    brand = facts["brand"]
    items = ", ".join(facts["items"])
    if items and facts["more"]:
        items += {
            "en": " and more",
            "hinglish": " aur bhi items",
            "hi": " और अन्य सामान",
            "ta": " மற்றும் பிற பொருட்கள்",
        }[lang]
    source = (
        {
            "en": f" from {brand}",
            "hinglish": f" {brand} se",
            "hi": f" {brand} से",
            "ta": f" {brand} நிறுவனத்திலிருந்து",
        }[lang]
        if brand
        else ""
    )
    if items:
        return {
            "en": f"This is about your order{source} for {items}.",
            "hinglish": f"Aapka{source} {items} ka order hai."
            if not brand
            else f"Yeh {brand} ka order hai. Ismein {items} hai.",
            "hi": f"यह {brand} का ऑर्डर है। इसमें {items} है।" if brand else f"यह {items} का ऑर्डर है।",
            "ta": f"இது{source} வந்த உங்கள் ஆர்டர். இதில் {items} உள்ளது.",
        }[lang]
    suffix = awb[-4:] if len(awb) > 4 and awb[-4:].isalnum() else ""
    if opening and not brand and not suffix:
        return ""
    ref = (
        {
            "en": f"Tracking number ending in {suffix}.",
            "hinglish": f"Tracking number ke aakhri 4 characters {suffix} hain.",
            "hi": f"ट्रैकिंग नंबर के आखिरी चार अंक या अक्षर {suffix} हैं।",
            "ta": f"கண்காணிப்பு எண்ணின் கடைசி நான்கு எழுத்துகள் {suffix}.",
        }[lang]
        if suffix
        else ""
    )
    label = (
        {
            "en": f"This is about your order from {brand}.",
            "hinglish": f"Yeh {brand} ka order hai.",
            "hi": f"यह {brand} का ऑर्डर है।",
            "ta": f"இது {brand} நிறுவனத்தின் ஆர்டர்.",
        }[lang]
        if brand
        else ""
    )
    missing = {
        "en": "I can’t see the product name in the delivery record.",
        "hinglish": "Delivery details mein product ka naam nahi dikh raha hai.",
        "hi": "डिलीवरी की जानकारी में सामान का नाम नहीं दिख रहा है।",
        "ta": "டெலிவரி விவரத்தில் பொருளின் பெயர் இல்லை.",
    }[lang]
    return " ".join(x for x in (label, ref, "" if opening else missing) if x)


RECOGNIZE = {
    "en": "Do you recognize this order?",
    "hinglish": "Kya aapko yeh order yaad hai?",
    "hi": "क्या आपको यह ऑर्डर याद है?",
    "ta": "இந்த ஆர்டர் உங்களுக்கு நினைவிருக்கிறதா?",
}
COD = {
    "en": "Would you prefer to pay online or try another delivery day?",
    "hinglish": "Aap online payment karna chahenge ya kisi aur din delivery lena pasand karenge?",
    "hi": "आप ऑनलाइन भुगतान करना चाहेंगे या किसी और दिन डिलीवरी लेना चाहेंगे?",
    "ta": "ஆன்லைனில் பணம் செலுத்த விரும்புகிறீர்களா அல்லது வேறு நாளில் டெலிவரி வேண்டுமா?",
}
