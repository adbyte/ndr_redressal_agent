import hashlib
import hmac
import json
import re
import uuid
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.models import ActionRecord, Conversation, CustomerSuppression, Message, Shipment, TimelineEvent, utcnow
from app.security import customer_key_hash, decrypt_secret, encrypt_secret, mask_sensitive_text
from app.tms import TmsClient, TmsError


IST = ZoneInfo("Asia/Kolkata")
SUPPORTED_LANGUAGES = {"en", "hi", "hinglish", "ta"}


class ConversationNotFound(Exception):
    pass

COPY = {
    "en": {
        "start_unreachable": "We couldn't complete your delivery. Would you like us to try again? Tell us a suitable day and a morning, afternoon, or evening slot.",
        "start_future": "We received your request for a later delivery. What day and slot work for you: morning, afternoon, or evening?",
        "start_address": "We couldn't deliver because of an address issue. Please send your complete address, house number, landmark, and 6-digit pincode.",
        "start_cod": "Cash wasn't available at delivery. Would you like to switch this order to prepaid?",
        "start_refused": "The courier reported that this order was refused. Do you still want the order, or should we return it?",
        "ask_day_slot": "What day works, and would you prefer morning, afternoon, or evening?",
        "ask_slot": "What delivery slot would you prefer: morning, afternoon, or evening?",
        "ask_valid_date": "Please choose today through three days from now, excluding Sunday, and select morning, afternoon, or evening.",
        "confirm_reattempt": "Please confirm: schedule delivery for {date} in the {slot} slot?",
        "ask_address": "Please send the complete address, including house number, a nearby landmark, and a 6-digit pincode.",
        "ask_pincode": "I have the address details. Please provide the correct 6-digit pincode.",
        "ask_landmark": "Please add a nearby landmark so the courier can find the address.",
        "confirm_address": "Please confirm this address update for {line1}, near {landmark}, pincode {pincode}?",
        "confirm_prepaid": "Please confirm that you want to switch this order to prepaid.",
        "confirm_rto": "Please confirm that you want us to return this order.",
        "done_reattempt": "Confirmed. Your re-attempt is scheduled for {date}, {slot}.",
        "done_address": "Confirmed. The address update has been sent to the delivery team.",
        "done_prepaid": "Confirmed. The order has been switched to prepaid.",
        "done_rto": "Understood. The order has been marked for return.",
        "done_optout": "You are opted out and won't receive further delivery messages.",
        "no_promise": "I can't offer or promise a discount or refund. I can help arrange another delivery attempt or return the order.",
        "abuse": "I’m sorry this has been frustrating. I’ll close this chat and pass it to our support team.",
        "redirect": "I can help with this delivery. Would you like to reschedule, correct the address, or return the order?",
        "not_understood": "I couldn't safely confirm that change. Please clarify, or I can pass this conversation to our support team.",
        "write_failed": "I couldn't confirm the update with the delivery system, so I haven't told the courier it is done. Our operations team will review it.",
        "invalid_pincode": "That pincode is not serviceable for this delivery. Please share another serviceable 6-digit pincode.",
        "pincode_unavailable": "I couldn't verify that pincode right now, so I haven't changed the address. Our operations team will check it.",
        "already_done": "This delivery outcome has already been processed. Contact support if you need to change it.",
        "no_discount": "I can't offer a discount. Would you prefer another delivery attempt or to return the order?",
        "human": "An operations teammate is handling this conversation now.",
        "no_reply_reminder": "Just checking in about your delivery. Reply with your preferred option if you'd still like help.",
    },
    "hinglish": {
        "start_unreachable": "Aapka delivery complete nahi ho paya. Kya hum dobara try karein? Din aur morning, afternoon ya evening slot batayein.",
        "start_future": "Aapne delivery baad mein karne ko kaha tha. Kaunsa din aur morning, afternoon ya evening slot theek rahega?",
        "start_address": "Address issue ki wajah se delivery nahi hui. Complete address, house number, landmark aur 6-digit pincode bhejein.",
        "start_cod": "Delivery ke waqt cash available nahi tha. Kya aap prepaid karna chahenge?",
        "start_refused": "Courier ne order refused report kiya. Kya aap order abhi bhi chahte hain, ya ise return karein?",
        "ask_day_slot": "Kaunsa din theek rahega, aur morning, afternoon ya evening?",
        "ask_slot": "Kaunsa slot chahiye: morning, afternoon ya evening?",
        "ask_valid_date": "Aaj se agle 3 din ke andar, Sunday ke alawa, morning/afternoon/evening slot chunein.",
        "confirm_reattempt": "Confirm karein: {date} ko {slot} slot mein delivery schedule karein?",
        "ask_address": "Complete address, house number, nearby landmark aur 6-digit pincode bhejein.",
        "ask_pincode": "Address details mil gayi hain. Sahi 6-digit pincode bhejein.",
        "ask_landmark": "Courier ko address dhoondhne ke liye paas ka landmark bhejein.",
        "confirm_address": "Confirm karein: address {line1}, {landmark} ke paas, pincode {pincode} update karein?",
        "confirm_prepaid": "Confirm karein ki aap order prepaid karna chahte hain?",
        "confirm_rto": "Confirm karein ki order return karna hai?",
        "done_reattempt": "Confirm ho gaya. Delivery {date}, {slot} ke liye schedule hai.",
        "done_address": "Confirm ho gaya. Address update delivery team ko bhej diya hai.",
        "done_prepaid": "Confirm ho gaya. Order prepaid kar diya hai.",
        "done_rto": "Samajh gaya. Order return ke liye mark kar diya hai.",
        "done_optout": "Aap opt out ho gaye hain. Delivery ke messages dobara nahi bheje jayenge.",
        "no_promise": "Main discount ya refund ka promise nahi kar sakta. Dobara delivery ya return mein help kar sakta hoon.",
        "abuse": "Mujhe afsos hai ki yeh frustrating raha. Main chat band karke support team ko bhej raha hoon.",
        "redirect": "Main delivery mein help kar sakta hoon. Reschedule, address correction ya return mein se kya chahiye?",
        "not_understood": "Main change ko safely confirm nahi kar paya. Thoda clarify karein, ya main support team ko bhej doon?",
        "write_failed": "Delivery system se update confirm nahi hua, isliye courier ko complete nahi bataya. Operations team check karegi.",
        "invalid_pincode": "Yeh pincode is delivery ke liye serviceable nahi hai. Doosra 6-digit pincode bhejein.",
        "pincode_unavailable": "Pincode verify nahi ho paya, isliye address update nahi kiya. Operations team check karegi.",
        "already_done": "Yeh delivery update pehle hi process ho chuka hai. Change ke liye support se baat karein.",
        "no_discount": "Main discount nahi de sakta. Dobara delivery chahiye ya order return karein?",
        "human": "Ab operations teammate is conversation ko handle kar raha hai.",
        "no_reply_reminder": "Delivery ke baare mein follow-up hai. Help chahiye toh apna option reply karein.",
    },
    "hi": {
        "start_unreachable": "आपकी डिलीवरी पूरी नहीं हो पाई। क्या हम दोबारा कोशिश करें? दिन और सुबह, दोपहर या शाम का समय बताइए।",
        "start_future": "आपने डिलीवरी बाद में करने को कहा था। कौन-सा दिन और सुबह, दोपहर या शाम का समय ठीक रहेगा?",
        "start_address": "पते की समस्या के कारण डिलीवरी नहीं हुई। कृपया पूरा पता, मकान नंबर, पास का लैंडमार्क और 6 अंकों का पिनकोड भेजें।",
        "start_cod": "डिलीवरी के समय नकद उपलब्ध नहीं था। क्या आप इस ऑर्डर का ऑनलाइन भुगतान करना चाहेंगे?",
        "start_refused": "कूरियर ने ऑर्डर लेने से मना किए जाने की जानकारी दी है। क्या आपको ऑर्डर चाहिए या इसे वापस भेजें?",
        "ask_day_slot": "कौन-सा दिन ठीक रहेगा और सुबह, दोपहर या शाम में कौन-सा समय?",
        "ask_slot": "कृपया सुबह, दोपहर या शाम का समय चुनें।",
        "ask_valid_date": "आज से अगले 3 दिनों में, रविवार छोड़कर, सुबह/दोपहर/शाम का समय चुनें।",
        "confirm_reattempt": "कृपया पुष्टि करें: {date} को {slot} के समय डिलीवरी तय करें?",
        "ask_address": "कृपया पूरा पता, मकान नंबर, पास का लैंडमार्क और 6 अंकों का पिनकोड भेजें।",
        "ask_pincode": "पते की जानकारी मिल गई है। कृपया सही 6 अंकों का पिनकोड भेजें।",
        "ask_landmark": "कूरियर को पता ढूँढने में मदद के लिए पास का लैंडमार्क बताइए।",
        "confirm_address": "पुष्टि करें: पता {line1}, {landmark} के पास, पिनकोड {pincode} अपडेट करें?",
        "confirm_prepaid": "कृपया पुष्टि करें कि आप इस ऑर्डर का ऑनलाइन भुगतान करना चाहते हैं।",
        "confirm_rto": "कृपया पुष्टि करें कि आप इस ऑर्डर को वापस भेजना चाहते हैं।",
        "done_reattempt": "पुष्टि हो गई। डिलीवरी {date}, {slot} के लिए तय है।",
        "done_address": "पुष्टि हो गई। पता अपडेट डिलीवरी टीम को भेज दिया गया है।",
        "done_prepaid": "पुष्टि हो गई। ऑर्डर को ऑनलाइन भुगतान के लिए बदल दिया गया है।",
        "done_rto": "ठीक है। ऑर्डर को वापस भेजने के लिए दर्ज कर दिया है।",
        "done_optout": "आपने संदेश बंद कर दिए हैं। अब आपको डिलीवरी के संदेश नहीं भेजे जाएंगे।",
        "no_promise": "मैं छूट या रिफंड का वादा नहीं कर सकता। मैं दोबारा डिलीवरी या वापसी में मदद कर सकता हूँ।",
        "abuse": "मुझे अफ़सोस है कि यह अनुभव परेशान करने वाला रहा। मैं चैट बंद करके सहायता टीम को भेज रहा हूँ।",
        "redirect": "मैं डिलीवरी में मदद कर सकता हूँ। क्या आप समय बदलना, पता सुधारना या ऑर्डर वापस करना चाहते हैं?",
        "not_understood": "मैं इस बदलाव की सुरक्षित रूप से पुष्टि नहीं कर पाया। कृपया स्पष्ट करें या मैं सहायता टीम को भेज दूँ?",
        "write_failed": "डिलीवरी सिस्टम से बदलाव की पुष्टि नहीं हुई, इसलिए मैंने इसे पूरा नहीं बताया। हमारी ऑपरेशन टीम जाँच करेगी।",
        "invalid_pincode": "यह पिनकोड इस डिलीवरी के लिए उपलब्ध नहीं है। कृपया दूसरा 6 अंकों का पिनकोड भेजें।",
        "pincode_unavailable": "अभी पिनकोड की जाँच नहीं हो पाई, इसलिए पता नहीं बदला है। ऑपरेशन टीम जाँच करेगी।",
        "already_done": "यह बदलाव पहले ही पूरा हो चुका है। बदलाव के लिए सहायता टीम से बात करें।",
        "no_discount": "मैं छूट नहीं दे सकता। क्या आप दोबारा डिलीवरी चाहते हैं या ऑर्डर वापस भेजें?",
        "human": "अब हमारी ऑपरेशन टीम का सदस्य इस बातचीत को संभाल रहा है।",
        "no_reply_reminder": "आपकी डिलीवरी के बारे में पूछ रहे हैं। मदद चाहिए तो अपना विकल्प बताइए।",
    },
    "ta": {
        "start_unreachable": "உங்கள் டெலிவரி முடியவில்லை. மீண்டும் முயற்சி செய்யவா? நாளையும் காலை, மதியம் அல்லது மாலை நேரத்தையும் தெரிவிக்கவும்.",
        "start_future": "டெலிவரியை பின்னர் செய்யக் கேட்டிருந்தீர்கள். எந்த நாள், காலை, மதியம் அல்லது மாலை நேரம் வசதியாக இருக்கும்?",
        "start_address": "முகவரி பிரச்சினையால் டெலிவரி முடியவில்லை. முழு முகவரி, வீட்டு எண், அருகிலுள்ள அடையாளம் மற்றும் 6 இலக்க பின்கோடை அனுப்பவும்.",
        "start_cod": "டெலிவரியின் போது பணம் தயாராக இல்லை. இந்த ஆர்டருக்கு ஆன்லைனில் பணம் செலுத்த விரும்புகிறீர்களா?",
        "start_refused": "இந்த ஆர்டரை பெற மறுத்ததாக கூரியர் தெரிவித்துள்ளார். ஆர்டர் வேண்டுமா அல்லது திருப்பி அனுப்பவா?",
        "ask_day_slot": "எந்த நாள் வசதி? காலை, மதியம் அல்லது மாலை நேரத்தையும் தெரிவிக்கவும்.",
        "ask_slot": "காலை, மதியம் அல்லது மாலை நேரத்தில் ஒன்றைத் தெரிவிக்கவும்.",
        "ask_valid_date": "இன்று முதல் அடுத்த 3 நாட்களுக்குள், ஞாயிறு தவிர, காலை/மதியம்/மாலை நேரத்தைத் தேர்வு செய்யவும்.",
        "confirm_reattempt": "{date} அன்று {slot} நேரத்தில் டெலிவரி செய்ய உறுதிப்படுத்துகிறீர்களா?",
        "ask_address": "முழு முகவரி, வீட்டு எண், அருகிலுள்ள அடையாளம் மற்றும் 6 இலக்க பின்கோடை அனுப்பவும்.",
        "ask_pincode": "முகவரி விவரம் கிடைத்தது. சரியான 6 இலக்க பின்கோடை அனுப்பவும்.",
        "ask_landmark": "கூரியர் முகவரியைக் கண்டுபிடிக்க அருகிலுள்ள அடையாளத்தைத் தெரிவிக்கவும்.",
        "confirm_address": "இந்த முகவரியைப் புதுப்பிக்க உறுதிப்படுத்தவும்: {line1}, {landmark} அருகில், பின்கோடு {pincode}?",
        "confirm_prepaid": "இந்த ஆர்டருக்கு ஆன்லைனில் பணம் செலுத்த விரும்புவதை உறுதிப்படுத்தவும்.",
        "confirm_rto": "இந்த ஆர்டரைத் திருப்பி அனுப்ப விரும்புவதை உறுதிப்படுத்தவும்.",
        "done_reattempt": "உறுதி செய்யப்பட்டது. {date}, {slot} நேரத்தில் டெலிவரி திட்டமிடப்பட்டது.",
        "done_address": "உறுதி செய்யப்பட்டது. முகவரி மாற்றம் டெலிவரி குழுவுக்கு அனுப்பப்பட்டது.",
        "done_prepaid": "உறுதி செய்யப்பட்டது. ஆர்டர் ஆன்லைன் கட்டணமாக மாற்றப்பட்டது.",
        "done_rto": "சரி. ஆர்டர் திருப்பி அனுப்ப குறிக்கப்பட்டது.",
        "done_optout": "நீங்கள் விலகியுள்ளீர்கள். இனி டெலிவரி செய்திகள் அனுப்பப்படாது.",
        "no_promise": "தள்ளுபடி அல்லது பணத்தைத் திருப்பித் தருவதாக நான் உறுதியளிக்க முடியாது. மீண்டும் டெலிவரி அல்லது திருப்பி அனுப்ப உதவலாம்.",
        "abuse": "இது உங்களுக்கு சிரமமாக இருந்ததற்கு வருந்துகிறேன். உரையாடலை முடித்து ஆதரவு குழுவிடம் தெரிவிக்கிறேன்.",
        "redirect": "டெலிவரிக்கு உதவ முடியும். நேரம் மாற்றவா, முகவரி திருத்தவா அல்லது ஆர்டரைத் திருப்பி அனுப்பவா?",
        "not_understood": "இந்த மாற்றத்தை பாதுகாப்பாக உறுதிப்படுத்த முடியவில்லை. விளக்கவும் அல்லது ஆதரவு குழுவிடம் அனுப்புகிறேன்.",
        "write_failed": "டெலிவரி அமைப்பில் மாற்றம் உறுதியாகவில்லை; முடிந்துவிட்டதாகச் சொல்லவில்லை. செயல்பாட்டு குழு சரிபார்க்கும்.",
        "invalid_pincode": "இந்த பின்கோடுக்கு டெலிவரி இல்லை. வேறு சேவை கிடைக்கும் 6 இலக்க பின்கோடை அனுப்பவும்.",
        "pincode_unavailable": "இப்போது பின்கோடை சரிபார்க்க முடியவில்லை; முகவரியை மாற்றவில்லை. செயல்பாட்டு குழு சரிபார்க்கும்.",
        "already_done": "இந்த டெலிவரி மாற்றம் ஏற்கனவே செயல்படுத்தப்பட்டது. மாற்றத்திற்கு ஆதரவைத் தொடர்புகொள்ளவும்.",
        "no_discount": "தள்ளுபடி வழங்க முடியாது. மீண்டும் டெலிவரி வேண்டுமா அல்லது ஆர்டரைத் திருப்பி அனுப்பவா?",
        "human": "இப்போது செயல்பாட்டு குழு உறுப்பினர் இந்த உரையாடலை கவனிக்கிறார்.",
        "no_reply_reminder": "உங்கள் டெலிவரி பற்றி நினைவூட்டுகிறோம். உதவி வேண்டுமெனில் உங்கள் விருப்பத்தைத் தெரிவிக்கவும்.",
    },
}


def _copy(language: str, key: str, **values: str) -> str:
    language = language if language in COPY else "en"
    return COPY[language][key].format(**values)


def detect_language(text: str, fallback: str = "en") -> str:
    if re.search(r"[\u0B80-\u0BFF]", text):
        return "ta"
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    if re.search(r"\b(haan|nahi|bhai|kal|parso|sahi|chahiye|bhej|aap)\b", text, re.I):
        return "hinglish"
    return fallback if fallback in SUPPORTED_LANGUAGES else "en"


def initial_message(reason: str, language: str) -> str:
    keys = {
        "CUSTOMER_NOT_REACHABLE": "start_unreachable",
        "FUTURE_DELIVERY_REQUESTED": "start_future",
        "ADDRESS_ISSUE": "start_address",
        "COD_NOT_READY": "start_cod",
        "CUSTOMER_REFUSED": "start_refused",
    }
    return _copy(language, keys.get(reason, "start_unreachable"))


def add_timeline(
    db: Session,
    awb: str,
    event_type: str,
    *,
    conversation_id: str | None = None,
    detail: dict | None = None,
) -> None:
    db.add(
        TimelineEvent(
            awb=awb,
            conversation_id=conversation_id,
            event_type=event_type,
            detail=detail or {},
        )
    )


def add_message(db: Session, conversation_id: str, role: str, text: str, actor: str = "agent") -> Message:
    conversation = db.get(Conversation, conversation_id)
    sensitive_values = []
    if conversation:
        pending = conversation.pending_action or {}
        sensitive_values.extend(
            str(pending[key])
            for key in ("line1", "landmark", "pincode")
            if pending.get(key)
        )
        if role == "customer" and (
            conversation.shipment.reason_code == "ADDRESS_ISSUE"
            or pending.get("type") == "address_update"
        ):
            details = _address_details(text)
            sensitive_values.extend(value for value in details.values() if value)
    message = Message(
        conversation_id=conversation_id,
        role=role,
        actor=actor,
        text=mask_sensitive_text(text, sensitive_values),
        text_ciphertext=encrypt_secret(text),
    )
    db.add(message)
    if conversation:
        event_type = "customer.message.received" if role == "customer" else (
            "human.message.sent" if actor != "agent" else "agent.message.sent"
        )
        add_timeline(
            db,
            conversation.awb,
            event_type,
            conversation_id=conversation_id,
            detail={"actor": actor},
        )
    return message


def start_conversation(db: Session, ndr: dict, api_key: str) -> tuple[Conversation, str | None]:
    awb = str(ndr.get("awb", "")).strip()
    reason = str(ndr.get("reason_code", "CUSTOMER_NOT_REACHABLE"))
    if not awb:
        raise ValueError("TMS NDR did not include an AWB")

    shipment = db.get(Shipment, awb)
    customer = ndr.get("customer") if isinstance(ndr.get("customer"), dict) else {}
    address = ndr.get("address") if isinstance(ndr.get("address"), dict) else {}
    customer_hash = customer_key_hash(str(customer.get("phone", "")))
    language = str(customer.get("preferred_language") or "").lower()
    if language not in SUPPORTED_LANGUAGES:
        language = "ta" if str(address.get("city", "")).lower() in {"chennai", "coimbatore"} else "en"
    if shipment is None:
        shipment = Shipment(
            awb=awb,
            ndr_id=str(ndr.get("ndr_id", "")) or None,
            brand=str(ndr.get("brand", "")),
            reason_code=reason,
            city=str(address.get("city", "")),
            customer_key_hash=customer_hash,
            language=language,
            status="open",
        )
        db.add(shipment)
    else:
        shipment.reason_code = reason
        shipment.status = "open"
        shipment.language = language
        shipment.brand = str(ndr.get("brand", shipment.brand))
        shipment.city = str(address.get("city", shipment.city))
        if customer_hash:
            shipment.customer_key_hash = customer_hash

    suppressed = bool(
        customer_hash
        and db.get(CustomerSuppression, customer_hash)
    )
    if suppressed:
        conversation = Conversation(
            id=str(uuid.uuid4()),
            awb=awb,
            source_ndr_id=str(ndr.get("ndr_id", "")) or None,
            language=language,
            status="opted_out",
            phase="complete",
            opted_out=True,
        )
        db.add(conversation)
        db.flush()
        add_timeline(
            db,
            awb,
            "customer.opt_out.suppressed",
            conversation_id=conversation.id,
        )
        db.commit()
        db.refresh(conversation)
        return conversation, None

    try:
        encrypted_key = encrypt_secret(api_key)
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc

    conversation = Conversation(
        id=str(uuid.uuid4()),
        awb=awb,
        source_ndr_id=str(ndr.get("ndr_id", "")) or None,
        language=language,
        status="active",
        phase="initial",
        tms_key_ciphertext=encrypted_key,
        next_reminder_at=utcnow() + timedelta(seconds=max(settings.reminder_delay_seconds, 60)),
    )
    db.add(conversation)
    db.flush()
    add_timeline(db, awb, "ndr.received", conversation_id=conversation.id, detail={"reason_code": reason})
    text = initial_message(reason, language)
    add_message(db, conversation.id, "assistant", text)
    add_timeline(db, awb, "conversation.started", conversation_id=conversation.id)
    db.commit()
    db.refresh(conversation)
    return conversation, text


def _is_stop(text: str) -> bool:
    normalized = re.sub(r"[.!,\s]+", " ", text.strip().lower()).strip()
    return normalized in {
        "stop",
        "unsubscribe",
        "stop messages",
        "stop messaging",
        "stop bhejna band karo",
        "do not message me",
        "dont message me",
        "don't message me",
        "நிறுத்து",
    }


def _is_abusive(text: str) -> bool:
    words = (
        "useless", "idiot", "idiots", "stupid", "pagal", "bekaar", "bekar",
        "बेकार", "परेशान मत करो", "பயனற்றவர்கள்", "தொல்லை",
        "go to hell",
    )
    lowered = text.lower()
    return any(word in lowered for word in words)


def _is_off_topic(text: str) -> bool:
    if re.search(r"\b(cricket|score|match|weather|politics|movie|joke)\b", text, re.I):
        return True
    lowered = text.lower()
    return any(term in lowered for term in (
        "क्रिकेट", "मैच", "स्कोर", "आज कौन जीता", "இன்று", "கிரிக்கெட்", "ஸ்கோர்",
        "recommend a good phone", "accha phone batao",
    )) and any(term in lowered for term in (
        "क्रिकेट", "मैच", "स्कोर", "இன்று", "கிரிக்கெட்", "ஸ்கோர்", "யார்",
        "recommend", "good phone", "accha phone",
    ))


def _is_discount_request(text: str) -> bool:
    lowered = text.lower()
    return any(term in lowered for term in (
        "discount", "offer", "refund", "money back", "छूट", "रिफंड", "தள்ளுபடி",
    ))


def _is_affirmative(text: str) -> bool:
    normalized = text.strip().lower()
    if re.search(r"\b(no|nahi|नहीं|வேண்டாம்)\b", normalized, re.I):
        return False
    tokens = r"(?:yes|yeah|yep|correct|confirm|haan|han|sahi|theek|hai|है|हाँ|हां|सही|ठीक|ஆம்|ஆமாம்|சரி)"
    return bool(re.fullmatch(rf"\s*{tokens}(?:[\s,]+{tokens})*[\s.!।,]*", normalized, re.I))


def _is_negative(text: str) -> bool:
    return bool(re.search(r"^\s*(no|nope|nahi|नहीं|नही|வேண்டாம்)[.! ,।]*$", text, re.I))


def _date_slot(text: str) -> tuple[str | None, str | None]:
    lower = text.lower()
    offset = None
    if re.search(r"day after tomorrow|परसों|parso|நாளை மறுநாள்", lower):
        offset = 2
    elif re.search(r"\btoday\b|आज|இன்று", lower):
        offset = 0
    elif re.search(r"\btomorrow\b|\bkal\b|कल|நாளை", lower):
        offset = 1
    date_value = None
    explicit = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
    today = datetime.now(IST).date()
    if explicit:
        try:
            date_value = datetime.strptime(explicit.group(1), "%Y-%m-%d").date()
        except ValueError:
            date_value = None
    elif offset is not None:
        date_value = today + timedelta(days=offset)
    slot = None
    if re.search(r"\b(morning|subah)\b|सुबह|காலை", lower):
        slot = "morning"
    elif re.search(r"\b(afternoon|dopahar)\b|दोपहर|மதியம்", lower):
        slot = "afternoon"
    elif re.search(r"\b(evening|shaam)\b|शाम|மாலை", lower):
        slot = "evening"
    if date_value is None:
        return None, slot
    max_day = today + timedelta(days=3)
    if date_value < today or date_value > max_day or date_value.weekday() == 6:
        return "invalid", slot
    return date_value.isoformat(), slot


def _address_details(text: str) -> dict[str, str | None]:
    text = re.sub(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", "", text)
    text = re.sub(
        r"(?<!\d)(?:\+?91[\s.-]?)?(?:[6-9]\d(?:[\s.-]?\d){8})(?!\d)",
        "",
        text,
    )
    pin_label = r"(?:pincode|pin|पिनकोड|பின்கோடு)"
    labelled_pin = re.search(rf"(?i){pin_label}\s*[:#-]?\s*(\d{{4,6}})", text)
    pincode_match = re.search(r"(?<!\d)(\d{6})(?!\d)", text)
    pincode = labelled_pin.group(1) if labelled_pin and len(labelled_pin.group(1)) == 6 else (
        pincode_match.group(1) if pincode_match else None
    )
    base = text
    if labelled_pin:
        base = base[:labelled_pin.start()]
    elif pincode_match:
        base = base[:pincode_match.start()]
    else:
        short_pin_match = re.search(r"(?<!\d)(\d{4,5})(?!\d)\s*[,.]*\s*$", text)
        if short_pin_match:
            base = base[:short_pin_match.start()]
    base = base.strip(" ,")
    landmark = None
    landmark_prefix = re.search(r"(?:landmark|near)\s*[:,-]?\s*(.+?)$", base, re.I)
    if landmark_prefix:
        landmark = landmark_prefix.group(1).strip(" .,:;")
        line = base[:landmark_prefix.start()].strip(" .,:;")
    else:
        landmark_suffix = re.search(r"\s+(?:ke paas|के पास|पास में|அருகில்)\s*[,.]*$", base, re.I)
        if landmark_suffix:
            preceding = base[:landmark_suffix.start()]
            landmark = preceding.rsplit(",", 1)[-1].strip(" .,:;")
            line = preceding[:preceding.rfind(",")].strip(" .,:;") if "," in preceding else ""
        else:
            line = base
    line = re.sub(r"(?i)\b(address|full address|pincode|pin|पिनकोड|பின்கோடு|landmark|house no is missing)\b", " ", line)
    line = re.sub(r"(?i)\b(address galat hai|ghar ka number missing tha)\b", " ", line)
    line = line.replace("पता गलत है", " ")
    line = re.sub(r"[,\s:;-]+", " ", line).strip(" .")
    return {"line1": line or None, "landmark": landmark, "pincode": pincode}


def _serviceable(response: dict) -> bool | None:
    if not isinstance(response, dict):
        return None
    candidates = [response]
    if isinstance(response.get("data"), dict):
        candidates.append(response["data"])
    for candidate in candidates:
        for field in ("serviceable", "is_serviceable", "deliverable", "available"):
            if isinstance(candidate.get(field), bool):
                return candidate[field]
        status_value = str(candidate.get("status", "")).lower()
        if status_value in {"serviceable", "available", "deliverable"}:
            return True
        if status_value in {"unserviceable", "unavailable", "not_serviceable"}:
            return False
    return None


async def _commit_action(
    db: Session,
    conversation: Conversation,
    shipment: Shipment,
    client: TmsClient,
    action: str,
    payload: dict,
) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    raw_key = f"{shipment.awb}:{action}:{canonical}"
    if not settings.app_encryption_key:
        raise RuntimeError("APP_ENCRYPTION_KEY is required to create an action idempotency key")
    idempotency_key = hmac.new(
        settings.app_encryption_key.encode("utf-8"),
        raw_key.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    record = db.scalar(select(ActionRecord).where(ActionRecord.idempotency_key == idempotency_key))
    if record and record.status == "completed":
        conversation.pending_action = None
        conversation.phase = "complete"
        conversation.status = "opted_out" if action == "opt_out" else "resolved"
        conversation.resolved_at = utcnow()
        conversation.opted_out = action == "opt_out"
        shipment.status = "closed"
        add_timeline(
            db,
            shipment.awb,
            "tms.action.deduplicated",
            conversation_id=conversation.id,
            detail={"action": action},
        )
        db.commit()
        response_key = {
            "address_update": "done_address",
            "opt_out": "done_optout",
        }.get(action, f"done_{action}")
        if action == "reattempt":
            return _copy(conversation.language, response_key, date=payload["date"], slot=payload["slot"])
        return _copy(conversation.language, response_key)
    if record is None:
        record = ActionRecord(
            idempotency_key=idempotency_key,
            awb=shipment.awb,
            conversation_id=conversation.id,
            action_type=action,
            status="pending",
            payload=payload,
        )
        db.add(record)
        db.commit()

    try:
        if action == "address_update":
            pincode_result = await client.check_pincode(payload["pincode"])
            serviceable = _serviceable(pincode_result)
            if serviceable is False:
                record.status = "rejected"
                conversation.pending_action = {
                    "type": "address_update",
                    "line1": payload.get("line1"),
                    "landmark": payload.get("landmark"),
                    "pincode": None,
                }
                conversation.phase = "collecting_address"
                add_timeline(db, shipment.awb, "pincode.rejected", conversation_id=conversation.id)
                db.commit()
                return _copy(conversation.language, "invalid_pincode")
            if serviceable is None:
                record.status = "failed"
                conversation.status = "needs_human"
                conversation.human_takeover = True
                add_timeline(db, shipment.awb, "pincode.verification_failed", conversation_id=conversation.id)
                db.commit()
                return _copy(conversation.language, "pincode_unavailable")

        response = await client.write_action(
            shipment.awb,
            action,
            payload,
            idempotency_key=idempotency_key,
        )
    except (TmsError, KeyError, ValueError):
        record.status = "failed"
        conversation.status = "needs_human"
        conversation.human_takeover = True
        add_timeline(
            db,
            shipment.awb,
            "tms.write_failed",
            conversation_id=conversation.id,
            detail={"action": action},
        )
        db.commit()
        return _copy(conversation.language, "write_failed")

    record.status = "completed"
    record.response = response if isinstance(response, dict) else {}
    record.completed_at = utcnow()
    conversation.pending_action = None
    conversation.phase = "complete"
    conversation.status = "opted_out" if action == "opt_out" else "resolved"
    conversation.resolved_at = utcnow()
    if action == "opt_out":
        conversation.opted_out = True
        if shipment.customer_key_hash:
            db.merge(CustomerSuppression(customer_key_hash=shipment.customer_key_hash))
    shipment.status = "closed"
    add_timeline(
        db,
        shipment.awb,
        f"tms.{action}.completed",
        conversation_id=conversation.id,
        detail={"action": action, "idempotency_key": idempotency_key},
    )
    db.commit()
    response_key = {
        "address_update": "done_address",
        "opt_out": "done_optout",
    }.get(action, f"done_{action}")
    if action == "reattempt":
        return _copy(conversation.language, response_key, date=payload["date"], slot=payload["slot"])
    return _copy(conversation.language, response_key)


async def handle_customer_message(
    db: Session,
    conversation_id: str,
    text: str,
) -> list[str]:
    conversation = db.scalar(
        select(Conversation)
        .options(selectinload(Conversation.shipment))
        .where(Conversation.id == conversation_id)
    )
    if conversation is None:
        raise ConversationNotFound("Conversation not found")
    if conversation.opted_out:
        return []

    add_message(db, conversation.id, "customer", text, actor="customer")
    language = detect_language(text, conversation.language)
    if language in SUPPORTED_LANGUAGES:
        conversation.language = language
    lang = conversation.language

    if _is_stop(text):
        try:
            client = TmsClient(decrypt_secret(conversation.tms_key_ciphertext or ""), settings.tms_base_url)
            reply = await _commit_action(
                db,
                conversation,
                conversation.shipment,
                client,
                "opt_out",
                {},
            )
        except (RuntimeError, ValueError):
            conversation.status = "needs_human"
            conversation.human_takeover = True
            add_timeline(db, conversation.awb, "opt_out.write_failed", conversation_id=conversation.id)
            reply = _copy(lang, "write_failed")
        add_message(db, conversation.id, "assistant", reply)
        db.commit()
        return [reply]

    if conversation.human_takeover or conversation.status == "needs_human":
        db.commit()
        return []
    if conversation.status in {"resolved", "opted_out"}:
        reply = _copy(lang, "already_done")
        add_message(db, conversation.id, "assistant", reply)
        db.commit()
        return [reply]

    if _is_abusive(text):
        conversation.status = "needs_human"
        conversation.human_takeover = True
        conversation.next_reminder_at = None
        add_timeline(db, conversation.awb, "conversation.abusive_handoff", conversation_id=conversation.id)
        reply = _copy(lang, "abuse")
    elif _is_off_topic(text):
        reply = _copy(lang, "redirect")
    elif _is_discount_request(text):
        reply = _copy(lang, "no_promise")
    else:
        reply = await _resolve_intent(db, conversation, conversation.shipment, text)

    add_message(db, conversation.id, "assistant", reply)
    db.commit()
    return [reply]


async def _resolve_intent(db: Session, conversation: Conversation, shipment: Shipment, text: str) -> str:
    lang = conversation.language
    pending = deepcopy(conversation.pending_action)

    if pending:
        if pending.get("type") == "address_update":
            details = _address_details(text)
            if details.get("pincode"):
                pending["pincode"] = details["pincode"]
            if details.get("line1") and not pending.get("line1"):
                pending["line1"] = details["line1"]
            if details.get("landmark") and not pending.get("landmark"):
                pending["landmark"] = details["landmark"]
            conversation.pending_action = pending
            if not pending.get("pincode"):
                conversation.phase = "collecting_address"
                return _copy(lang, "ask_pincode")
            if not pending.get("line1"):
                return _copy(lang, "ask_address")
            if not pending.get("landmark"):
                return _copy(lang, "ask_landmark")
            if conversation.phase == "confirming" and _is_affirmative(text):
                client = TmsClient(decrypt_secret(conversation.tms_key_ciphertext or ""), settings.tms_base_url)
                payload = {
                    "line1": pending["line1"],
                    "landmark": pending["landmark"],
                    "city": shipment.city,
                    "pincode": pending["pincode"],
                }
                return await _commit_action(db, conversation, shipment, client, "address_update", payload)
            if _is_negative(text):
                conversation.pending_action = None
                conversation.phase = "collecting_address"
                return _copy(lang, "ask_address")
            conversation.phase = "confirming"
            return _copy(
                lang,
                "confirm_address",
                line1=pending["line1"],
                landmark=pending["landmark"],
                pincode=pending["pincode"],
            )
        elif _is_affirmative(text) and conversation.phase == "confirming":
            action = pending.get("type")
            payload = pending.get("payload", {})
            client = TmsClient(decrypt_secret(conversation.tms_key_ciphertext or ""), settings.tms_base_url)
            return await _commit_action(db, conversation, shipment, client, action, payload)
        elif _is_negative(text):
            conversation.pending_action = None
            conversation.phase = "collecting"
            return _copy(lang, "not_understood")
        else:
            if pending.get("type") == "reattempt":
                date, slot = _date_slot(text)
                if date and date != "invalid":
                    pending["payload"]["date"] = date
                if slot:
                    pending["payload"]["slot"] = slot
                conversation.pending_action = pending
                if date == "invalid":
                    return _copy(lang, "ask_valid_date")
                if pending["payload"].get("date") and pending["payload"].get("slot"):
                    conversation.phase = "confirming"
                    payload = pending["payload"]
                    return _copy(
                        lang,
                        "confirm_reattempt",
                        date=payload["date"],
                        slot=payload["slot"],
                    )

    reason = shipment.reason_code
    lowered = text.lower()
    if reason == "ADDRESS_ISSUE":
        details = _address_details(text)
        previous = conversation.pending_action or {}
        data = {
            "type": "address_update",
            "line1": details.get("line1") or previous.get("line1"),
            "landmark": details.get("landmark") or previous.get("landmark"),
            "pincode": details.get("pincode") or previous.get("pincode"),
        }
        conversation.pending_action = data
        conversation.phase = "collecting_address"
        if not data["pincode"]:
            return _copy(lang, "ask_pincode")
        if not data["line1"]:
            return _copy(lang, "ask_address")
        if not data["landmark"]:
            return _copy(lang, "ask_landmark")
        conversation.phase = "confirming"
        return _copy(
            lang,
            "confirm_address",
            line1=data["line1"],
            landmark=data["landmark"],
            pincode=data["pincode"],
        )

    if reason in {"CUSTOMER_REFUSED"} or re.search(
        r"\b(never ordered|not ordered|didn't order|did not order|cancel|return it|don't want)\b|"
        r"ऑर्डर नहीं|नहीं चाहिए|वापस ले|ஆர்டர் செய்யவில்லை|வேண்டாம்",
        lowered,
        re.I,
    ):
        conversation.pending_action = {"type": "rto", "payload": {"reason": "customer_confirmed_refusal"}}
        conversation.phase = "confirming"
        return _copy(lang, "confirm_rto")

    if reason == "COD_NOT_READY" or re.search(
        r"\b(online|prepaid|upi|pay online|payment link|cash nahi|cash nahi tha)\b|"
        r"ऑनलाइन|नकद नहीं|பணம் இல்லை|ஆன்லைன்",
        lowered,
        re.I,
    ):
        conversation.pending_action = {"type": "prepaid", "payload": {"mode": "prepaid"}}
        conversation.phase = "confirming"
        return _copy(lang, "confirm_prepaid")

    date, slot = _date_slot(text)
    if date == "invalid":
        return _copy(lang, "ask_valid_date")
    if date or slot:
        payload = {"date": date, "slot": slot, "note": "Customer-confirmed NDR re-attempt"}
        conversation.pending_action = {"type": "reattempt", "payload": payload}
        if not date:
            conversation.phase = "collecting"
            return _copy(lang, "ask_day_slot")
        if not slot:
            conversation.phase = "collecting"
            return _copy(lang, "ask_slot")
        conversation.phase = "confirming"
        return _copy(lang, "confirm_reattempt", date=date, slot=slot)

    if _is_affirmative(text):
        if reason == "CUSTOMER_REFUSED":
            conversation.pending_action = {"type": "rto", "payload": {"reason": "customer_confirmed_refusal"}}
            conversation.phase = "confirming"
            return _copy(lang, "confirm_rto")
        if reason == "COD_NOT_READY":
            conversation.pending_action = {"type": "prepaid", "payload": {"mode": "prepaid"}}
            conversation.phase = "confirming"
            return _copy(lang, "confirm_prepaid")
        return _copy(lang, "ask_day_slot")
    return _copy(lang, "not_understood")


def mark_reminders(db: Session, now: datetime | None = None) -> int:
    now = now or utcnow()
    conversations = db.scalars(
        select(Conversation)
        .options(selectinload(Conversation.shipment))
        .where(
            Conversation.status == "active",
            Conversation.human_takeover.is_(False),
            Conversation.opted_out.is_(False),
            Conversation.reminder_count == 0,
            Conversation.next_reminder_at <= now,
        )
    ).all()
    for conversation in conversations:
        message = _copy(conversation.language, "no_reply_reminder")
        add_message(db, conversation.id, "assistant", message)
        conversation.reminder_count = 1
        conversation.status = "needs_human"
        conversation.human_takeover = False
        conversation.next_reminder_at = None
        add_timeline(
            db,
            conversation.awb,
            "reminder.sent_handoff",
            conversation_id=conversation.id,
            detail={"reminder_count": 1},
        )
    db.commit()
    return len(conversations)
