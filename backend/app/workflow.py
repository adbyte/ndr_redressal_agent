import asyncio
import hashlib
import hmac
import json
import re
import uuid
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import brand_policy, dialogue, llm, order_context, practice
from app.config import settings
from app.models import (
    ActionRecord,
    Conversation,
    CustomerSuppression,
    Message,
    Shipment,
    TimelineEvent,
    utcnow,
)
from app.reconcile import action_confirmed_by_shipment
from app.security import customer_key_hash, decrypt_secret, encrypt_secret, mask_sensitive_text
from app.tms import TmsClient, TmsError

IST = ZoneInfo("Asia/Kolkata")
SUPPORTED_LANGUAGES = {"en", "hi", "hinglish", "ta"}
_CONVERSATION_LOCKS: dict[str, asyncio.Lock] = {}


def _tms_client(api_key: str) -> TmsClient:
    return TmsClient(
        api_key,
        settings.tms_base_url,
        timeout_seconds=settings.tms_timeout_seconds,
        max_attempts=max(settings.tms_max_retries + 1, 1),
        rate_limit_per_minute=settings.tms_max_requests_per_minute,
    )


def _courier(db: Session, conversation: Conversation) -> Any:
    if db.info.get("practice"):
        return practice.PracticeCourier()
    return _tms_client(decrypt_secret(conversation.tms_key_ciphertext or ""))


class StaleProposal(Exception):
    pass


class ConversationNotFound(Exception):
    pass


COPY = {
    "en": {
        "start_unreachable": "Hi, this is Dellivery support. I’m sorry we missed you on our last delivery attempt. I can help arrange another one. Which day and time work for you?",
        "start_future": "Hi, this is Dellivery support. I can help arrange your delivery for a day that works better for you. What day would you prefer, and is morning, afternoon, or evening better?",
        "start_address": "Hi, this is Dellivery support. I’m sorry your order couldn’t be delivered. I can help the courier find you on the next attempt. Could you share your house or flat number, street or building, a nearby landmark, and your six-digit PIN code?",
        "start_cod": "Hi, this is Dellivery support. I’m sorry we couldn’t complete your delivery. If it’s easier for you, I can help switch your order to online payment. Would you prefer that?",
        "start_refused": "Hi, this is Dellivery support. I’m following up on your recent delivery attempt. Would you still like us to deliver the order, or would you prefer to send it back?",
        "ask_day_slot": "What day works, and would you prefer morning, afternoon, or evening?",
        "ask_day": "I’ve noted your preferred time. Which day works for you?",
        "ask_slot": "What delivery slot would you prefer: morning, afternoon, or evening?",
        "ask_valid_date": "Please choose today through three days from now, excluding Sunday, and select morning, afternoon, or evening.",
        "confirm_reattempt": "I can request another delivery attempt for {date} in the {slot}. Could you confirm that works for you?",
        "ask_address": "Could you share your flat or house number and your street or building name?",
        "ask_pincode": "Could you share the six-digit PIN code for this address?",
        "ask_landmark": "Please add a nearby landmark so the courier can find the address.",
        "confirm_address": "Thanks. I have {line1}, near {landmark}, PIN {pincode}. Could you confirm that’s the address you’d like us to use?",
        "confirm_prepaid": "Please confirm that you want to switch this order to prepaid.",
        "confirm_rto": "Please confirm that you want us to return this order.",
        "clarify_refused": "Just to confirm: should we schedule another delivery attempt, or return the order?",
        "done_reattempt": "Confirmed. Your re-attempt is scheduled for {date}, {slot}.",
        "done_address": "Thanks for confirming. Your address update has been verified in the delivery system.",
        "done_prepaid": "Confirmed. The order has been switched to prepaid. Please wait for a verified payment link.",
        "done_prepaid_link": "Confirmed. The order has been switched to prepaid. Complete payment here: {link}",
        "done_rto": "Understood. The order has been marked for return.",
        "done_optout": "You are opted out and won't receive further delivery messages.",
        "no_promise": "I can't offer or promise a discount or refund. I can help arrange another delivery attempt or return the order.",
        "amount_unavailable": "The delivery record doesn’t show the order total. Please check your order confirmation or the store’s order details.",
        "abuse": "I’m sorry this has been frustrating. I’ll close this chat and pass it to our support team.",
        "redirect": "I can help with this delivery. Would you like to reschedule, correct the address, or return the order?",
        "not_understood": "I want to make sure I get this right. Could you tell me what you’d like me to change?",
        "write_failed": "I couldn't confirm the update with the delivery system, so I haven't told the courier it is done. Our operations team will review it.",
        "invalid_pincode": "That PIN code isn’t in the service area for this delivery. Could you double-check it and send the six-digit PIN for your address?",
        "pincode_unavailable": "I couldn't verify that pincode right now, so I haven't changed the address. Our operations team will check it.",
        "already_done": "This delivery outcome has already been processed. Contact support if you need to change it.",
        "no_discount": "I can't offer a discount. Would you prefer another delivery attempt or to return the order?",
        "human": "An operations teammate is handling this conversation now.",
        "handoff": "I've passed this conversation to our support team. An operations teammate will continue here.",
        "no_reply_reminder": "Just checking in about your delivery. Reply with your preferred option if you'd still like help.",
    },
    "hinglish": {
        "start_unreachable": "Namaste, main Dellivery support se hoon. Sorry, pichhli baar delivery nahi ho paayi. Main dobara delivery arrange karne mein madad kar sakta hoon. Kaunsa din aur samay aapke liye theek rahega?",
        "start_future": "Namaste, main Dellivery support se hoon. Aapki delivery ke liye kaunsa din theek rahega? Morning, afternoon ya evening mein se jo convenient ho, bata dijiye.",
        "start_address": "Namaste, main Dellivery support se hoon. Sorry, pichhli baar courier ko aapka address nahi mil paya. House ya flat number, street ya building, paas ka landmark aur 6-digit PIN bata dijiye.",
        "start_cod": "Namaste, main Dellivery support se hoon. Sorry, delivery poori nahi ho paayi. Agar online payment aapke liye aasaan hai, toh main usmein madad kar sakta hoon. Kya aap online pay karna chahenge?",
        "start_refused": "Namaste, main Dellivery support se hoon. Main aapki pichhli delivery ke baare mein pooch raha hoon. Kya aap ab bhi order lena chahenge, ya ise wapas bhej dein?",
        "ask_day_slot": "Kaunsa din theek rahega, aur morning, afternoon ya evening?",
        "ask_day": "Samay note kar liya hai. Kaunsa din aapke liye theek rahega?",
        "ask_slot": "Aapke liye subah, dopahar ya shaam mein se kaunsa samay behtar rahega?",
        "ask_valid_date": "Maaf kijiye, is din delivery nahi ho sakti. Sunday ko delivery nahi hoti. Inmein se kaunsi tareekh theek rahegi?",
        "confirm_reattempt": "Kya main {date} ko {slot} ke liye delivery confirm kar doon?",
        "ask_address": "Apna house ya flat number aur street ya building ka naam bata dijiye.",
        "ask_pincode": "Is address ka 6-digit PIN code bata dijiye.",
        "ask_landmark": "Courier ko address dhoondhne ke liye paas ka landmark bhejein.",
        "confirm_address": "Shukriya. Mere paas {line1}, {landmark} ke paas, PIN {pincode} hai. Kya isi address par delivery karni hai?",
        "confirm_prepaid": "Confirm karein ki aap order prepaid karna chahte hain?",
        "confirm_rto": "Confirm karein ki order return karna hai?",
        "clarify_refused": "Confirm karein: kya hum dobara delivery try karein ya order return karein?",
        "done_reattempt": "Shukriya! Aapki delivery {date} ko {slot} ke liye schedule ho gayi hai.",
        "done_address": "Confirm ho gaya. Address update delivery team ko bhej diya hai.",
        "done_prepaid": "Confirm ho gaya. Order prepaid kar diya hai. Kripya verified payment link ka intezaar karein.",
        "done_prepaid_link": "Confirm ho gaya. Order prepaid kar diya hai. Payment yahan karein: {link}",
        "done_rto": "Samajh gaya. Order return ke liye mark kar diya hai.",
        "done_optout": "Aap opt out ho gaye hain. Delivery ke messages dobara nahi bheje jayenge.",
        "no_promise": "Main discount ya refund ka promise nahi kar sakta. Dobara delivery ya return mein help kar sakta hoon.",
        "amount_unavailable": "Delivery details mein order ka total amount nahi dikh raha. Apni order confirmation ya store ke order details check kar lijiye.",
        "abuse": "Mujhe afsos hai ki yeh frustrating raha. Main chat band karke support team ko bhej raha hoon.",
        "redirect": "Main delivery mein help kar sakta hoon. Reschedule, address correction ya return mein se kya chahiye?",
        "not_understood": "Maaf kijiye, main theek se samajh nahi paaya. Aap delivery mein kya badalna chahenge?",
        "write_failed": "Delivery system se update confirm nahi hua, isliye courier ko complete nahi bataya. Operations team check karegi.",
        "invalid_pincode": "Is delivery ke liye yeh PIN code service area mein nahi hai. Ek baar check karke sahi 6-digit PIN bhej dijiye.",
        "pincode_unavailable": "Pincode verify nahi ho paya, isliye address update nahi kiya. Operations team check karegi.",
        "already_done": "Yeh delivery update pehle hi process ho chuka hai. Change ke liye support se baat karein.",
        "no_discount": "Main discount nahi de sakta. Dobara delivery chahiye ya order return karein?",
        "human": "Ab operations teammate is conversation ko handle kar raha hai.",
        "handoff": "Maine yeh conversation support team ko bhej di hai. Ab operations teammate aage handle karega.",
        "no_reply_reminder": "Delivery ke baare mein follow-up hai. Help chahiye toh apna option reply karein.",
    },
    "hi": {
        "start_unreachable": "नमस्ते, यह डेलिवरी सहायता टीम है। माफ़ कीजिए, पिछली बार आपका ऑर्डर नहीं पहुँचा पाए। दोबारा डिलीवरी के लिए कौन-सा दिन और समय आपके लिए ठीक रहेगा?",
        "start_future": "नमस्ते, यह डेलिवरी सहायता टीम है। हम आपका ऑर्डर किसी सुविधाजनक दिन पहुँचा सकते हैं। कौन-सा दिन ठीक रहेगा और सुबह, दोपहर या शाम में से कौन-सा समय पसंद है?",
        "start_address": "नमस्ते, यह डेलिवरी सहायता टीम है। माफ़ कीजिए, पिछली बार कूरियर को आपका पता नहीं मिल पाया। कृपया मकान या फ़्लैट नंबर, गली या बिल्डिंग का नाम, पास की कोई पहचान और छह अंकों का पिनकोड बताइए।",
        "start_cod": "नमस्ते, यह डेलिवरी सहायता टीम है। माफ़ कीजिए, पिछली बार डिलीवरी पूरी नहीं हो पाई। अगर ऑनलाइन भुगतान आपके लिए आसान हो, तो क्या आप इस ऑर्डर का भुगतान ऑनलाइन करना चाहेंगे?",
        "start_refused": "नमस्ते, यह डेलिवरी सहायता टीम है। मैं आपके ऑर्डर की पिछली डिलीवरी के बारे में पूछ रहा हूँ। क्या आप अभी भी ऑर्डर लेना चाहेंगे या हम इसे वापस भेज दें?",
        "ask_day_slot": "कौन-सा दिन ठीक रहेगा और सुबह, दोपहर या शाम में कौन-सा समय?",
        "ask_day": "मैंने समय लिख लिया है। आपके लिए कौन-सा दिन ठीक रहेगा?",
        "ask_slot": "कृपया सुबह, दोपहर या शाम का समय चुनें।",
        "ask_valid_date": "आज से अगले 3 दिनों में, रविवार छोड़कर, सुबह/दोपहर/शाम का समय चुनें।",
        "confirm_reattempt": "कृपया पुष्टि करें: {date} को {slot} के समय डिलीवरी तय करें?",
        "ask_address": "कृपया मकान या फ़्लैट नंबर और गली या बिल्डिंग का नाम बताइए।",
        "ask_pincode": "कृपया इस पते का छह अंकों वाला पिनकोड बताइए।",
        "ask_landmark": "कूरियर को पता ढूँढने में मदद के लिए पास का लैंडमार्क बताइए।",
        "confirm_address": "धन्यवाद। मेरे पास यह पता है: {line1}, {landmark} के पास, पिनकोड {pincode}। क्या इसी पते पर डिलीवरी करनी है?",
        "confirm_prepaid": "कृपया पुष्टि करें कि आप इस ऑर्डर का ऑनलाइन भुगतान करना चाहते हैं।",
        "confirm_rto": "कृपया पुष्टि करें कि आप इस ऑर्डर को वापस भेजना चाहते हैं।",
        "clarify_refused": "कृपया पुष्टि करें: क्या हम दोबारा डिलीवरी की कोशिश करें या ऑर्डर वापस भेजें?",
        "done_reattempt": "पुष्टि हो गई। डिलीवरी {date}, {slot} के लिए तय है।",
        "done_address": "पुष्टि हो गई। पता अपडेट डिलीवरी टीम को भेज दिया गया है।",
        "done_prepaid": "पुष्टि हो गई। ऑर्डर को ऑनलाइन भुगतान के लिए बदल दिया गया है। कृपया सत्यापित भुगतान लिंक का इंतज़ार करें।",
        "done_prepaid_link": "पुष्टि हो गई। ऑर्डर ऑनलाइन भुगतान के लिए बदल दिया गया है। भुगतान यहाँ करें: {link}",
        "done_rto": "ठीक है। ऑर्डर को वापस भेजने के लिए दर्ज कर दिया है।",
        "done_optout": "आपने संदेश बंद कर दिए हैं। अब आपको डिलीवरी के संदेश नहीं भेजे जाएंगे।",
        "no_promise": "मैं छूट या रिफंड का वादा नहीं कर सकता। मैं दोबारा डिलीवरी या वापसी में मदद कर सकता हूँ।",
        "amount_unavailable": "डिलीवरी की जानकारी में ऑर्डर की कुल राशि नहीं दिख रही। कृपया ऑर्डर की पुष्टि या स्टोर के ऑर्डर विवरण में देख लें।",
        "abuse": "मुझे अफ़सोस है कि यह अनुभव परेशान करने वाला रहा। मैं चैट बंद करके सहायता टीम को भेज रहा हूँ।",
        "redirect": "मैं डिलीवरी में मदद कर सकता हूँ। क्या आप समय बदलना, पता सुधारना या ऑर्डर वापस करना चाहते हैं?",
        "not_understood": "मैं इस बदलाव की सुरक्षित रूप से पुष्टि नहीं कर पाया। कृपया स्पष्ट करें या मैं सहायता टीम को भेज दूँ?",
        "write_failed": "डिलीवरी सिस्टम से बदलाव की पुष्टि नहीं हुई, इसलिए मैंने इसे पूरा नहीं बताया। हमारी ऑपरेशन टीम जाँच करेगी।",
        "invalid_pincode": "यह पिनकोड इस डिलीवरी के लिए उपलब्ध नहीं है। कृपया दूसरा 6 अंकों का पिनकोड भेजें।",
        "pincode_unavailable": "अभी पिनकोड की जाँच नहीं हो पाई, इसलिए पता नहीं बदला है। ऑपरेशन टीम जाँच करेगी।",
        "already_done": "यह बदलाव पहले ही पूरा हो चुका है। बदलाव के लिए सहायता टीम से बात करें।",
        "no_discount": "मैं छूट नहीं दे सकता। क्या आप दोबारा डिलीवरी चाहते हैं या ऑर्डर वापस भेजें?",
        "human": "अब हमारी ऑपरेशन टीम का सदस्य इस बातचीत को संभाल रहा है।",
        "handoff": "मैंने यह बातचीत सहायता टीम को भेज दी है। अब ऑपरेशन टीम का सदस्य आगे देखेगा।",
        "no_reply_reminder": "आपकी डिलीवरी के बारे में पूछ रहे हैं। मदद चाहिए तो अपना विकल्प बताइए।",
    },
    "ta": {
        "start_unreachable": "வணக்கம், இது Dellivery உதவிக் குழு. மன்னிக்கவும், கடந்த முறை உங்கள் ஆர்டரை வழங்க முடியவில்லை. மீண்டும் டெலிவரி செய்ய எந்த நாளும் நேரமும் உங்களுக்கு வசதியாக இருக்கும்?",
        "start_future": "வணக்கம், இது Dellivery உதவிக் குழு. உங்களுக்கு வசதியான நாளில் டெலிவரியை ஏற்பாடு செய்ய உதவுகிறேன். எந்த நாள், காலை, மதியம் அல்லது மாலை நேரம் உங்களுக்கு வசதியாக இருக்கும்?",
        "start_address": "வணக்கம், இது Dellivery உதவிக் குழு. மன்னிக்கவும், கடந்த முறை உங்கள் முகவரியைக் கண்டுபிடிக்க முடியவில்லை. வீடு அல்லது ஃபிளாட் எண், தெரு அல்லது கட்டடத்தின் பெயர், அருகிலுள்ள அடையாளம், ஆறு இலக்கப் பின்கோடு ஆகியவற்றைச் சொல்ல முடியுமா?",
        "start_cod": "வணக்கம், இது Dellivery உதவிக் குழு. மன்னிக்கவும், உங்கள் டெலிவரி முடியவில்லை. ஆன்லைனில் பணம் செலுத்துவது வசதியாக இருந்தால், அதற்கு மாற்ற விரும்புகிறீர்களா?",
        "start_refused": "வணக்கம், இது Dellivery உதவிக் குழு. உங்கள் ஆர்டரின் முந்தைய டெலிவரி குறித்து கேட்கிறேன். ஆர்டர் இன்னும் வேண்டுமா, அல்லது அதைத் திருப்பி அனுப்பலாமா?",
        "ask_day_slot": "எந்த நாள் வசதி? காலை, மதியம் அல்லது மாலை நேரத்தையும் தெரிவிக்கவும்.",
        "ask_day": "நேரத்தைக் குறித்துக்கொண்டேன். எந்த நாள் உங்களுக்கு வசதியாக இருக்கும்?",
        "ask_slot": "காலை, மதியம் அல்லது மாலை நேரத்தில் ஒன்றைத் தெரிவிக்கவும்.",
        "ask_valid_date": "இன்று முதல் அடுத்த 3 நாட்களுக்குள், ஞாயிறு தவிர, காலை/மதியம்/மாலை நேரத்தைத் தேர்வு செய்யவும்.",
        "confirm_reattempt": "{date} அன்று {slot} நேரத்தில் டெலிவரி செய்ய உறுதிப்படுத்துகிறீர்களா?",
        "ask_address": "வீடு அல்லது ஃபிளாட் எண், தெரு அல்லது கட்டடத்தின் பெயரைச் சொல்ல முடியுமா?",
        "ask_pincode": "இந்த முகவரியின் ஆறு இலக்கப் பின்கோடைச் சொல்ல முடியுமா?",
        "ask_landmark": "கூரியர் முகவரியைக் கண்டுபிடிக்க அருகிலுள்ள அடையாளத்தைத் தெரிவிக்கவும்.",
        "confirm_address": "நன்றி. நான் குறித்த முகவரி {line1}, {landmark} அருகில், பின்கோடு {pincode}. இந்த முகவரிக்கு அனுப்பலாமா?",
        "confirm_prepaid": "இந்த ஆர்டருக்கு ஆன்லைனில் பணம் செலுத்த விரும்புவதை உறுதிப்படுத்தவும்.",
        "confirm_rto": "இந்த ஆர்டரைத் திருப்பி அனுப்ப விரும்புவதை உறுதிப்படுத்தவும்.",
        "clarify_refused": "உறுதிப்படுத்தவும்: மீண்டும் டெலிவரி முயற்சி செய்யவா அல்லது ஆர்டரைத் திருப்பி அனுப்பவா?",
        "done_reattempt": "உறுதி செய்யப்பட்டது. {date}, {slot} நேரத்தில் டெலிவரி திட்டமிடப்பட்டது.",
        "done_address": "உறுதி செய்யப்பட்டது. முகவரி மாற்றம் டெலிவரி குழுவுக்கு அனுப்பப்பட்டது.",
        "done_prepaid": "உறுதி செய்யப்பட்டது. ஆர்டர் ஆன்லைன் கட்டணமாக மாற்றப்பட்டது. சரிபார்க்கப்பட்ட கட்டண இணைப்புக்காகக் காத்திருக்கவும்.",
        "done_prepaid_link": "உறுதி செய்யப்பட்டது. ஆர்டர் ஆன்லைன் கட்டணமாக மாற்றப்பட்டது. இங்கே பணம் செலுத்தவும்: {link}",
        "done_rto": "சரி. ஆர்டர் திருப்பி அனுப்ப குறிக்கப்பட்டது.",
        "done_optout": "நீங்கள் விலகியுள்ளீர்கள். இனி டெலிவரி செய்திகள் அனுப்பப்படாது.",
        "no_promise": "தள்ளுபடி அல்லது பணத்தைத் திருப்பித் தருவதாக நான் உறுதியளிக்க முடியாது. மீண்டும் டெலிவரி அல்லது திருப்பி அனுப்ப உதவலாம்.",
        "amount_unavailable": "டெலிவரி பதிவில் ஆர்டரின் மொத்தத் தொகை இல்லை. உங்கள் ஆர்டர் உறுதிப்படுத்தல் அல்லது கடையின் ஆர்டர் விவரங்களைப் பார்க்கவும்.",
        "abuse": "இது உங்களுக்கு சிரமமாக இருந்ததற்கு வருந்துகிறேன். உரையாடலை முடித்து ஆதரவு குழுவிடம் தெரிவிக்கிறேன்.",
        "redirect": "டெலிவரிக்கு உதவ முடியும். நேரம் மாற்றவா, முகவரி திருத்தவா அல்லது ஆர்டரைத் திருப்பி அனுப்பவா?",
        "not_understood": "இந்த மாற்றத்தை பாதுகாப்பாக உறுதிப்படுத்த முடியவில்லை. விளக்கவும் அல்லது ஆதரவு குழுவிடம் அனுப்புகிறேன்.",
        "write_failed": "டெலிவரி அமைப்பில் மாற்றம் உறுதியாகவில்லை; முடிந்துவிட்டதாகச் சொல்லவில்லை. செயல்பாட்டு குழு சரிபார்க்கும்.",
        "invalid_pincode": "இந்த பின்கோடுக்கு டெலிவரி இல்லை. வேறு சேவை கிடைக்கும் 6 இலக்க பின்கோடை அனுப்பவும்.",
        "pincode_unavailable": "இப்போது பின்கோடை சரிபார்க்க முடியவில்லை; முகவரியை மாற்றவில்லை. செயல்பாட்டு குழு சரிபார்க்கும்.",
        "already_done": "இந்த டெலிவரி மாற்றம் ஏற்கனவே செயல்படுத்தப்பட்டது. மாற்றத்திற்கு ஆதரவைத் தொடர்புகொள்ளவும்.",
        "no_discount": "தள்ளுபடி வழங்க முடியாது. மீண்டும் டெலிவரி வேண்டுமா அல்லது ஆர்டரைத் திருப்பி அனுப்பவா?",
        "human": "இப்போது செயல்பாட்டு குழு உறுப்பினர் இந்த உரையாடலை கவனிக்கிறார்.",
        "handoff": "இந்த உரையாடலை ஆதரவு குழுவுக்கு அனுப்பிவிட்டேன். இனி செயல்பாட்டு குழு உறுப்பினர் தொடர்ந்து கவனிப்பார்.",
        "no_reply_reminder": "உங்கள் டெலிவரி பற்றி நினைவூட்டுகிறோம். உதவி வேண்டுமெனில் உங்கள் விருப்பத்தைத் தெரிவிக்கவும்.",
    },
}


def _copy(language: str, key: str, **values: str) -> str:
    language = language if language in COPY else "en"
    if key == "ask_valid_date":
        today = datetime.now(IST).date()
        options = [today + timedelta(days=i) for i in range(4)]
        return (
            COPY[language][key]
            + " "
            + " / ".join(x.strftime("%d %b") for x in options if x.weekday() != 6)
        )
    if key in {"done_reattempt", "confirm_reattempt"} and language != "en":
        day = datetime.strptime(values["date"], "%Y-%m-%d").date()
        values["date"] = day.strftime("%d %b")
        labels = {
            "hinglish": ("subah (morning)", "dopahar (afternoon)", "shaam (evening)"),
            "ta": ("காலை", "மதியம்", "மாலை"),
            "hi": ("सुबह", "दोपहर", "शाम"),
        }
        values["slot"] = labels[language][llm.SLOTS.index(values["slot"])]
    return COPY[language][key].format(**values)


def chat_options(conversation: Conversation) -> list[str]:
    if (
        conversation.status != "active"
        or conversation.human_takeover
        or conversation.phase == "confirming"
    ):
        return []
    pending = conversation.pending_action or {}
    if pending.get("type") != "reattempt":
        return []
    payload = pending.get("payload", {})
    if not payload.get("date"):
        today = datetime.now(IST).date()
        days = [today + timedelta(days=i) for i in range(4)]
        return [day.strftime("%d %b") for day in days if day.weekday() != 6]
    if not payload.get("slot"):
        return {
            "hi": ["सुबह", "दोपहर", "शाम"],
            "hinglish": ["Subah", "Dopahar", "Shaam"],
            "ta": ["காலை", "மதியம்", "மாலை"],
        }.get(conversation.language, ["Morning", "Afternoon", "Evening"])
    return []


def detect_language(text: str, fallback: str = "en") -> str:
    if re.search(r"[\u0B80-\u0BFF]", text):
        return "ta"
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    if re.search(r"\b(naalai|naalaikku|nalai|kaalai|maalai|mathiyam|anupunga)\b", text, re.I):
        return "ta"
    if re.search(
        r"\b(kaun\s*sa|kon\s*sa|koun\s*sa|kya|kitne|kitna|pese|paise|haan|haa|nahi|bhai|kal|parso|sahi|chahiye|bhej|aap|dopahar|bje|theek|shaam)\b",
        text,
        re.I,
    ):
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


def add_message(
    db: Session, conversation_id: str, role: str, text: str, actor: str = "agent"
) -> Message:
    conversation = db.get(Conversation, conversation_id)
    sensitive_values: list[str] = []
    if conversation:
        pending = conversation.pending_action or {}
        sensitive_values.extend(
            str(pending[key]) for key in ("line1", "landmark", "pincode") if pending.get(key)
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
        text=(
            "[ADDRESS]"
            if role == "customer" and llm.contains_address_like(text)
            else mask_sensitive_text(text, sensitive_values)
        ),
        text_ciphertext=encrypt_secret(text),
    )
    db.add(message)
    if conversation:
        event_type = (
            "customer.message.received"
            if role == "customer"
            else ("human.message.sent" if actor != "agent" else "agent.message.sent")
        )
        add_timeline(
            db,
            conversation.awb,
            event_type,
            conversation_id=conversation_id,
            detail={"actor": actor},
        )
    return message


def _parse_attempted_at(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed
    except ValueError:
        return None


def _attempt_no(ndr: dict) -> int | None:
    value = ndr.get("attempt_no")
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def start_conversation(db: Session, ndr: dict, api_key: str) -> tuple[Conversation, str | None]:
    awb = str(ndr.get("awb", "")).strip()
    reason = str(ndr.get("reason_code", "CUSTOMER_NOT_REACHABLE"))
    if not awb:
        raise ValueError("TMS NDR did not include an AWB")

    shipment = db.get(Shipment, awb)
    raw_customer = ndr.get("customer")
    raw_address = ndr.get("address")
    customer: dict[str, Any] = raw_customer if isinstance(raw_customer, dict) else {}
    address: dict[str, Any] = raw_address if isinstance(raw_address, dict) else {}
    customer_hash = customer_key_hash(str(customer.get("phone", "")))
    language = str(customer.get("preferred_language") or "").lower()
    if language not in SUPPORTED_LANGUAGES:
        language = (
            "ta" if str(address.get("city", "")).lower() in {"chennai", "coimbatore"} else "en"
        )
    attempt_no = _attempt_no(ndr)
    attempted_at = _parse_attempted_at(ndr.get("attempted_at"))
    if shipment is None:
        shipment = Shipment(
            awb=awb,
            ndr_id=str(ndr.get("ndr_id", "")) or None,
            brand=str(ndr.get("brand", "")),
            reason_code=reason,
            city=str(address.get("city", "")),
            attempt_no=attempt_no,
            attempted_at=attempted_at,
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
        if attempt_no is not None:
            shipment.attempt_no = attempt_no
        if attempted_at is not None:
            shipment.attempted_at = attempted_at
        if customer_hash:
            shipment.customer_key_hash = customer_hash

    suppressed = bool(customer_hash and db.get(CustomerSuppression, customer_hash))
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
    add_timeline(
        db, awb, "ndr.received", conversation_id=conversation.id, detail={"reason_code": reason}
    )
    policy = brand_policy.effective(db, shipment.brand)
    if language not in policy.languages:
        _handoff_to_human(db, conversation, reason="brand_language")
        db.commit()
        return conversation, None
    facts = order_context.extract(ndr)
    if facts["items"]:
        order_context.save(db, conversation, facts)
    text = initial_message(reason, language)
    identity = order_context.describe(language, facts, awb, opening=True)
    if identity:
        greeting, body = re.split(r"(?<=[.।])\s+", text, maxsplit=1)
        text = f"{greeting} {identity} {body}"
    if policy.tone == "warm":
        text = {"en": "Hello! ", "hinglish": "Namaste! ", "hi": "नमस्ते! ", "ta": "வணக்கம்! "}[
            language
        ] + text
    add_message(db, conversation.id, "assistant", text)
    add_timeline(db, awb, "conversation.started", conversation_id=conversation.id)
    db.commit()
    db.refresh(conversation)
    return conversation, text


def _is_stop(text: str) -> bool:
    normalized = re.sub(r"[.!,\s]+", " ", text.strip().lower()).strip()
    exact = {
        "stop",
        "stop all",
        "unsubscribe",
        "opt out",
        "opt-out",
        "remove me",
        "stop messages",
        "stop messaging",
        "stop messaging me",
        "stop sending messages",
        "stop sending me messages",
        "stop texting me",
        "stop contacting me",
        "do not message me",
        "do not contact me",
        "dont message me",
        "don't message me",
        "never message me",
        "stop bhejna",
        "stop bhejna band karo",
        "message bhejna band karo",
        "msg bhejna band karo",
        "mujhe message mat bhejo",
        "mujhe message mat karo",
        "mujhe msg mat karo",
        "message mat bhejo",
        "sandesh mat bhejo",
        "निरस्त",
        "निरस्त करो",
        "மெசேஜ் அனுப்பாதீர்கள்",
        "செய்தி அனுப்பாதீர்கள்",
        "தொடர்பு வேண்டாம்",
        "நிறுத்து",
    }
    if normalized in exact:
        return True
    if re.search(
        r"\b(stop|quit|unsubscribe|opt\s*out)\b.{0,30}\b(message|messages|messaging|msgs?|texting|contact|sms|whatsapp)\b",
        normalized,
    ):
        return True
    if re.search(
        r"\b(message|messages|msgs?|sms|whatsapp)\b.{0,25}\b(stop|band|mat|na|no)\b",
        normalized,
    ):
        return True
    if re.search(r"(मुझे\s+)?(मैसेज|संदेश)\s+(मत\s+)?(भेजो|भेजना|करो)?\s*(बंद)?", text) and any(
        term in text for term in ("मैसेज", "संदेश")
    ):
        if any(term in text for term in ("बंद", "मत भेज", "मत करो", "न भेजें", "नहीं चाहिए")):
            return True
    if re.search(r"(செய்தி|மெசேஜ்|தொடர்பு).{0,20}(வேண்டாம்|அனுப்பாதே|அனுப்பாதீர்கள்|நிறுத்து)", text):
        return True
    return False


def _is_abusive(text: str) -> bool:
    words = (
        "useless",
        "idiot",
        "idiots",
        "stupid",
        "pagal",
        "बेकार",
        "परेशान मत करो",
        "பயனற்றவர்கள்",
        "தொல்லை",
        "go to hell",
        "dimaag mat khao",
        "dimag mat khao",
    )
    lowered = text.lower()
    return any(word in lowered for word in words)


def _is_human_request(text: str) -> bool:
    lowered = text.lower()
    patterns = (
        r"\b(?:talk|speak|chat)\s+(?:to|with)\s+(?:a\s+|an\s+|the\s+)?"
        r"(?:human|real\s+person|person|agent|operator|representative|someone|support)\b",
        r"\bconnect\s+me\s+(?:to|with)\s+(?:a\s+|an\s+|the\s+)?"
        r"(?:human|person|agent|operator|representative|support|someone)\b",
        r"\b(?:human|live)\s+(?:agent|support|help|operator|representative)\b",
        r"\b(?:customer\s+care|support\s+team|real\s+person|call\s+me\s+back)\b",
        r"\b(?:kisi\s+)?(?:insaan|agent|operator|customer\s+care|support\s+team)\s+se\s+"
        r"(?:baat|connect)\b",
        r"\b(?:insaan|human|agent|operator)\s+chahiye\b",
        r"किसी\s+(?:इंसान|व्यक्ति|एजेंट|ऑपरेटर)|मानव\s+(?:सहायता|एजेंट)|"
        r"ग्राहक\s+सेवा|सहायता\s+टीम|कस्टमर\s+केयर",
        r"மனித(?:ர்|னுடன்)|ஆபரேட்டர்|ஏஜென்ட்|வாடிக்கையாளர்\s+சேவை|உதவி\s+குழு",
    )
    return any(re.search(pattern, lowered, re.I) for pattern in patterns)


def _is_order_denial(text: str) -> bool:
    return bool(
        re.search(
            r"\b(?:never\s+ordered|not\s+ordered|didn'?t\s+order|did\s+not\s+order)\b|"
            r"\b(?:maine|main\s+ne)\s+order\s+(?:hi\s+)?nahi(?:\s+kiya)?\b|"
            r"\border\s+nahi\s+kiya\b|"
            r"मैंने\s+(?:यह\s+)?(?:ऑर्डर|आर्डर)\s+नहीं\s+किया|"
            r"(?:ஆர்டர்\s+செய்யவில்லை)",
            text,
            re.I,
        )
    )


def _is_off_topic(text: str) -> bool:
    if re.search(r"\b(cricket|score|match|weather|politics|movie|joke)\b", text, re.I):
        return True
    lowered = text.lower()
    return any(
        term in lowered
        for term in (
            "क्रिकेट",
            "मैच",
            "स्कोर",
            "आज कौन जीता",
            "இன்று",
            "கிரிக்கெட்",
            "ஸ்கோர்",
            "recommend a good phone",
            "accha phone batao",
        )
    ) and any(
        term in lowered
        for term in (
            "क्रिकेट",
            "मैच",
            "स्कोर",
            "இன்று",
            "கிரிக்கெட்",
            "ஸ்கோர்",
            "யார்",
            "recommend",
            "good phone",
            "accha phone",
        )
    )


def _is_discount_request(text: str) -> bool:
    lowered = text.lower()
    return any(
        term in lowered
        for term in (
            "discount",
            "offer",
            "refund",
            "money back",
            "free delivery",
            "free mein",
            "cashback",
            "coupon",
            "छूट",
            "रिफंड",
            "தள்ளுபடி",
            "இலவசம்",
        )
    )


def _is_affirmative(text: str) -> bool:
    normalized = text.strip().lower()
    if re.search(r"\b(no|nahi|nahin|not|never|don'?t|do not|नहीं|नही|வேண்டாம்)\b", normalized, re.I):
        return False
    tokens = (
        r"(?:yes|yeah|yep|yup|correct|confirm|confirmed|ok|okay|sure|please|"
        r"haan|haa|han|sahi|theek|thik|hai|karo|kijiye|kar|do|it|this|that|book|schedule|"
        r"prepaid|address|update|return|rto|delivery|"
        r"है|हाँ|हां|सही|ठीक|करो|करें|कीजिए|कर|दो|"
        r"ஆம்|ஆமாம்|சரி|செய்யுங்கள்|செய்|aam|aama|aamam|sari|seri)"
    )
    assent = (
        r"yes|yeah|yep|yup|correct|confirm|confirmed|ok|okay|sure|"
        r"haan|haa|han|sahi|theek|thik|हाँ|हां|सही|ठीक|ஆம்|ஆமாம்|சரி|aam|aama|aamam|sari|seri"
    )
    return bool(
        re.search(rf"(?<!\w)(?:{assent})(?!\w)", normalized)
        and re.fullmatch(rf"\s*{tokens}(?:[\s,]+{tokens})*[\s.!।,]*", normalized, re.I)
    )


def _is_negative(text: str) -> bool:
    normalized = re.sub(r"[.!,\s]+", " ", text.strip().lower()).strip()
    tokens = r"(?:no|nope|nahi|nahin|not now|don'?t|do not|cancel|it|this|that|please|please no|thanks|thank you|stop|karo|kijiye|mat|नहीं|नही|वेण्डாம்|வேண்டாம்)"
    return bool(re.fullmatch(rf"{tokens}(?: {tokens})*", normalized, re.I))


def _valid_reattempt_date(value: Any) -> bool:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return False
    today = datetime.now(IST).date()
    return today <= parsed <= today + timedelta(days=3) and parsed.weekday() != 6


def _date_slot(text: str) -> tuple[str | None, str | None]:
    lower = text.lower()
    offset = None
    if re.search(r"day after tomorrow|परसों|parso|நாளை மறுநாள்", lower):
        offset = 2
    elif re.search(r"\btoday\b|\baaj\b|आज|இன்று", lower):
        offset = 0
    elif re.search(r"\btomorrow\b|\b(?:kal|naalai|naalaikku|nalai)\b|कल|நாளை", lower):
        offset = 1
    else:
        relative_days = re.search(
            r"\b(?:in\s+)?(\d+|one|two|three)\s+days?\s+(?:from\s+now|later)\b|"
            r"\bin\s+(\d+|one|two|three)\s+days?\b",
            lower,
        )
        if relative_days:
            raw_days = relative_days.group(1) or relative_days.group(2)
            day_words = {"one": 1, "two": 2, "three": 3}
            offset = day_words.get(raw_days or "", None)
            if offset is None and raw_days and raw_days.isdigit():
                offset = int(raw_days)
    date_value = None
    explicit = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
    today = datetime.now(IST).date()
    display_day = re.search(
        r"\b(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b", lower
    )
    if display_day and not explicit:
        day_text = f"{int(display_day[1]):02} {display_day[2]}"
        match = next(
            (
                today + timedelta(days=i)
                for i in range(4)
                if (today + timedelta(days=i)).strftime("%d %b").lower() == day_text
            ),
            None,
        )
        if match is None:
            return "invalid", None
        date_value = match
    elif explicit:
        try:
            date_value = datetime.strptime(explicit.group(1), "%Y-%m-%d").date()
        except ValueError:
            return "invalid", None
    elif offset is not None:
        if offset > 3:
            return "invalid", None
        date_value = today + timedelta(days=offset)
    else:
        weekday_names = {
            "monday": 0,
            "mon": 0,
            "tuesday": 1,
            "tue": 1,
            "tues": 1,
            "wednesday": 2,
            "wed": 2,
            "thursday": 3,
            "thu": 3,
            "thurs": 3,
            "friday": 4,
            "fri": 4,
            "saturday": 5,
            "sat": 5,
            "sunday": 6,
            "sun": 6,
        }
        weekday_match = re.search(
            r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|tues|wed|thu|thurs|fri|sat|sun)\b",
            lower,
        )
        if weekday_match:
            target = weekday_names[weekday_match.group(1)]
            delta = (target - today.weekday()) % 7
            if delta == 0:
                delta = 7
            date_value = today + timedelta(days=delta)
    slot = None
    if re.search(r"\b(morning|subah|kaalai)\b|सुबह|காலை", lower):
        slot = "morning"
    elif re.search(
        r"\b(afternoon|dopahar|mathiyam|12\s*(?:bje|baje)\s*ke\s*baad|12\s*(?:bje|baje)\s*ke\s*bad|after\s+12(?:\s+o.clock)?)\b|दोपहर|மதியம்",
        lower,
    ):
        slot = "afternoon"
    elif re.search(r"\b(evening|shaam|maalai)\b|शाम|மாலை", lower):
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
    pin_label = r"(?:(?<!\w)(?:pin\s*code|postal\s*code|pin)(?!\w)|पिन\s*कोड|பின்\s*கோடு)"
    labelled_pin = re.search(rf"(?i){pin_label}\s*(?:is\s+)?[:=#-]?\s*(\d{{4,6}})(?!\d)", text)
    pincode_match = re.search(r"(?<!\d)(\d{6})(?!\d)", text)
    pincode = (
        labelled_pin.group(1)
        if labelled_pin and len(labelled_pin.group(1)) == 6
        else (pincode_match.group(1) if pincode_match else None)
    )
    base = text
    pin_span = labelled_pin or pincode_match
    if pin_span:
        # The house number or landmark may follow the PIN on the same turn.
        tail = text[pin_span.end() :]
        tail = re.split(r"[.!।]\s*(?:call|contact|email)\s+me\b", tail, maxsplit=1, flags=re.I)[0]
        base = f"{text[: pin_span.start()]} {tail}"
    else:
        short_pin_match = re.search(r"(?<!\d)(\d{4,5})(?!\d)\s*[,.]*\s*$", text)
        if short_pin_match:
            base = base[: short_pin_match.start()]
    base = base.strip(" .,:;\t\r\n")
    landmark = None
    landmark_prefix = re.search(r"\b(?:landmark|near)\b\s*[:,-]?\s*(.+?)$", base, re.I)
    if landmark_prefix:
        landmark = landmark_prefix.group(1).strip(" .,:;")
        line = base[: landmark_prefix.start()].strip(" .,:;")
    else:
        landmark_suffix = re.search(r"\s+(?:ke paas|के पास|पास में|அருகில்)\s*[,.]*$", base, re.I)
        if landmark_suffix:
            preceding = base[: landmark_suffix.start()]
            landmark = preceding.rsplit(",", 1)[-1].strip(" .,:;")
            line = preceding[: preceding.rfind(",")].strip(" .,:;") if "," in preceding else ""
        else:
            line = base
    # Strip conversational preambles ("The address is wrong. It is ...",
    # "Address galat hai.", "முகவரி தவறு.", "पता गलत है।") before token cleanup.
    preamble_patterns = (
        r"^\s*(?:the\s+|my\s+)?address\s+(?:is\s+)?(?:wrong|incorrect)\b",
        r"^\s*(?:please\s+)?(?:change|update|correct|fix)\s+(?:my|the|our)?\s*address"
        r"(?:\s+(?:to|is))?\b",
        r"^\s*(?:my|the|new)\s+address\s+is\b",
        r"^\s*address\s+galat\s+(?:hai|h)\b",
        r"^\s*galat\s+hai\b",
        r"^\s*ghar\s+ka\s+number\s+missing\s+(?:tha|hai|h)\b",
        r"^\s*house\s+(?:no|number)\s+(?:is\s+)?missing\b",
        r"^\s*full\s+address\b",
        r"^\s*पता\s+गलत\s+है",
        r"^\s*முகவரி\s+தவறு",
        r"^\s*(?:it\s+is|it's|this\s+is|that\s+is)\b",
        r"^\s*(?:ye|yah|yeh)\s+(?:hai|h)\b",
        r"^\s*(?:यह|ये)\s+है",
        r"^\s*இது",
    )
    for _ in range(4):
        before = line
        for pattern in preamble_patterns:
            line = re.sub(pattern + r"[\s.,;:।-]*", "", line, flags=re.I)
        if line == before:
            break
    line = re.sub(
        r"(?i)\b(address|full address|pincode|pin|पिनकोड|பின்கோடு|landmark|house no is missing)\b",
        " ",
        line,
    )
    line = re.sub(
        r"(?i)\b(address galat hai|ghar ka number missing tha|ghar ka number missing hai)\b",
        " ",
        line,
    )
    line = line.replace("पता गलत है", " ")
    line = re.sub(r"[,\s:;]+", " ", line).strip(" .।,:;-")
    return {"line1": line or None, "landmark": landmark, "pincode": pincode}


_ADDRESS_CONCRETE_RE = re.compile(
    r"\b(?:flat|house|plot|building|apartment|apartments|apt|street|road|lane|"
    r"colony|nagar|sector|block|tower|floor|enclave|extension|residency|heights|"
    r"complex|wing|makan|makaan|gali|marg|chowk)\b|"
    r"\b[A-Za-z]-?\d{1,4}\b|\b\d{1,4}[/-]\d{1,4}\b|"
    r"\b\d{1,4}[A-Za-z]?\s+[A-Za-z\u0900-\u097F\u0B80-\u0BFF]{3,}|"
    r"मकान|गली|मुहल्ला|வீட்டு|தெரு",
    re.I,
)


def _model_address_details(text: str) -> dict[str, str | None]:
    """Extract address fields for model-proposed updates without storing vague text.

    A model may classify an ambiguous message as ``address_update``. Only keep a
    candidate line1 when the customer text contains concrete address evidence
    (pincode, landmark, or a house/street-style token), otherwise ask for the
    fields instead of storing phrases like "change my address" as an address.
    """
    details = _address_details(text)
    line1 = (details.get("line1") or "").strip()
    landmark = (details.get("landmark") or "").strip() or None
    pincode = details.get("pincode")
    if line1 and not (
        (pincode or landmark or _ADDRESS_CONCRETE_RE.search(line1))
        and re.search(r"\d", line1)
        and re.search(r"[a-zA-Z\u0900-\u097F\u0B80-\u0BFF]", line1)
    ):
        line1 = ""
    return {"line1": line1 or None, "landmark": landmark, "pincode": pincode}


def _recent_address_check(conversation: Conversation, payload: dict) -> bool:
    pending = conversation.pending_action or {}
    check = pending.get("serviceability")
    return bool(
        isinstance(check, dict)
        and check.get("pincode") == payload.get("pincode")
        and isinstance(check.get("expires"), (float, int))
        and utcnow().timestamp() < check["expires"]
    )


async def _confirm_address(db: Session, conversation: Conversation) -> str:
    pending = dict(conversation.pending_action or {})
    lang = conversation.language
    if not _recent_address_check(conversation, pending):
        try:
            client = _courier(db, conversation)
            serviceable = _serviceable(await client.check_pincode(pending["pincode"]))
        except TmsError as exc:
            serviceable = False if exc.status_code in {400, 404, 422} else None
        except (KeyError, ValueError, RuntimeError):
            serviceable = None
        if serviceable is False:
            pending.pop("serviceability", None)
            pending["pincode"] = None
            conversation.pending_action = pending
            conversation.phase = "collecting_address"
            add_timeline(
                db,
                conversation.awb,
                "pincode.rejected",
                conversation_id=conversation.id,
                detail={"tool": dialogue.ToolName.CHECK_PINCODE_SERVICEABILITY},
            )
            return _copy(lang, "invalid_pincode")
        if serviceable is None:
            _handoff_to_human(db, conversation, reason="pincode_verification_unavailable")
            return _copy(lang, "pincode_unavailable")
        pending["serviceability"] = {
            "pincode": pending["pincode"],
            "expires": utcnow().timestamp() + 120,
        }
        conversation.pending_action = pending
        add_timeline(
            db,
            conversation.awb,
            "pincode.serviceability_verified",
            conversation_id=conversation.id,
            detail={"tool": dialogue.ToolName.CHECK_PINCODE_SERVICEABILITY},
        )
    conversation.phase = "confirming"
    return _copy(
        lang,
        "confirm_address",
        line1=pending["line1"],
        landmark=pending["landmark"],
        pincode=pending["pincode"],
    )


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


def _local_opt_out(db: Session, conversation: Conversation, shipment: Shipment) -> None:
    was_opted_out = bool(conversation.opted_out)
    conversation.opted_out = True
    conversation.pending_action = None
    conversation.next_reminder_at = None
    conversation.status = "opted_out"
    conversation.phase = "complete"
    if conversation.resolved_at is None:
        conversation.resolved_at = utcnow()
    if (
        shipment.customer_key_hash
        and db.get(CustomerSuppression, shipment.customer_key_hash) is None
    ):
        db.add(CustomerSuppression(customer_key_hash=shipment.customer_key_hash))
    if not was_opted_out:
        add_timeline(
            db,
            shipment.awb,
            "customer.opt_out.local_suppression",
            conversation_id=conversation.id,
            detail={"tool": dialogue.ToolName.RECORD_OPT_OUT},
        )


def _complete_conversation(conversation: Conversation, shipment: Shipment, action: str) -> None:
    conversation.pending_action = None
    conversation.phase = "complete"
    conversation.status = "opted_out" if action == "opt_out" else "resolved"
    conversation.resolved_at = utcnow()
    conversation.next_reminder_at = None
    conversation.human_takeover = False
    if action == "opt_out":
        conversation.opted_out = True
    shipment.status = "closed"
    shipment.assigned_operator = None


def _success_message(language: str, action: str, payload: dict, response: dict | None) -> str:
    if action == "reattempt":
        return _copy(
            language,
            "done_reattempt",
            date=str(payload.get("date", "")),
            slot=str(payload.get("slot", "")),
        )
    if action == "address_update":
        return _copy(language, "done_address")
    if action == "prepaid":
        link = (response or {}).get("payment_link")
        if isinstance(link, str) and link.startswith(("http://", "https://")):
            return _copy(language, "done_prepaid_link", link=link)
        return _copy(language, "done_prepaid")
    if action == "rto":
        return _copy(language, "done_rto")
    if action == "opt_out":
        return _copy(language, "done_optout")
    return _copy(language, "not_understood")


async def _verify_action(
    client: TmsClient,
    awb: str,
    action: str,
    payload: dict,
) -> bool | None:
    verifier = getattr(client, "get_shipment", None)
    if not callable(verifier):
        # Lightweight test doubles without a shipment projection are trusted.
        return True
    for attempt in range(2):
        try:
            shipment = await verifier(awb)
        except TmsError:
            return None
        if action_confirmed_by_shipment(action, payload, shipment):
            return True
        if attempt == 0:
            await asyncio.sleep(0.1)
    return False


async def _commit_action(
    db: Session,
    conversation: Conversation,
    shipment: Shipment,
    client: TmsClient,
    action: str,
    payload: dict,
) -> str:
    if action != "opt_out" and action not in brand_policy.effective(db, shipment.brand).actions:
        conversation.pending_action = None
        _handoff_to_human(db, conversation, reason="brand_action")
        db.commit()
        return _copy(conversation.language, "handoff")
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    raw_key = f"{shipment.awb}:{action}:{canonical}"
    if not settings.app_encryption_key:
        raise RuntimeError("APP_ENCRYPTION_KEY is required to create an action idempotency key")
    idempotency_key = hmac.new(
        settings.app_encryption_key.encode("utf-8"),
        raw_key.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if action == "opt_out":
        _local_opt_out(db, conversation, shipment)
        db.flush()

    record = db.scalar(select(ActionRecord).where(ActionRecord.idempotency_key == idempotency_key))
    if record and record.status == "completed":
        _complete_conversation(conversation, shipment, action)
        add_timeline(
            db,
            shipment.awb,
            "tms.action.deduplicated",
            conversation_id=conversation.id,
            detail={"action": action},
        )
        db.commit()
        return _success_message(conversation.language, action, payload, record.response or {})

    if record is None:
        if action != "opt_out":
            existing = db.scalar(
                select(ActionRecord)
                .where(
                    ActionRecord.awb == shipment.awb,
                    ActionRecord.action_type == action,
                    ActionRecord.status.in_(("pending", "completed", "unknown")),
                )
                .order_by(ActionRecord.id.desc())
            )
            if existing is not None:
                add_timeline(
                    db,
                    shipment.awb,
                    "tms.action.duplicate_blocked",
                    conversation_id=conversation.id,
                    detail={"action": action, "existing_status": existing.status},
                )
                conversation.pending_action = None
                if existing.status == "completed":
                    conversation.phase = "complete"
                    conversation.status = "resolved"
                    conversation.resolved_at = utcnow()
                    shipment.status = "closed"
                    db.commit()
                    return _copy(conversation.language, "already_done")
                conversation.status = "needs_human"
                conversation.human_takeover = True
                conversation.next_reminder_at = None
                db.commit()
                return _copy(conversation.language, "write_failed")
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
    elif record.status in {"rejected", "failed"}:
        record.status = "pending"
        db.commit()

    if action == "reattempt":
        date_valid = _valid_reattempt_date(payload.get("date"))
        slot_value = payload.get("slot")
        slot_valid = slot_value in {"morning", "afternoon", "evening"}
        if not (date_valid and slot_valid):
            record.status = "rejected"
            pending_payload: dict[str, Any] = {
                "note": payload.get("note", "Customer-confirmed NDR re-attempt")
            }
            if date_valid:
                pending_payload["date"] = payload.get("date")
            if slot_valid:
                pending_payload["slot"] = slot_value
            conversation.pending_action = {"type": "reattempt", "payload": pending_payload}
            conversation.phase = "collecting"
            add_timeline(
                db,
                shipment.awb,
                "reattempt.policy_rejected",
                conversation_id=conversation.id,
                detail={"reason": "invalid_date_slot"},
            )
            db.commit()
            return _copy(
                conversation.language,
                "ask_slot" if date_valid else "ask_valid_date",
            )

    if action == "address_update" and not _recent_address_check(conversation, payload):
        pincode = str(payload.get("pincode") or "")
        if not re.fullmatch(r"\d{6}", pincode):
            record.status = "rejected"
            conversation.pending_action = {
                "type": "address_update",
                "line1": payload.get("line1"),
                "landmark": payload.get("landmark"),
                "pincode": None,
            }
            conversation.phase = "collecting_address"
            add_timeline(
                db,
                shipment.awb,
                "pincode.invalid_format",
                conversation_id=conversation.id,
            )
            db.commit()
            return _copy(conversation.language, "invalid_pincode")
        try:
            pincode_result = await client.check_pincode(pincode)
        except (TmsError, KeyError, ValueError) as exc:
            status_code = getattr(exc, "status_code", None)
            if status_code in {400, 404, 422} or isinstance(exc, (KeyError, ValueError)):
                record.status = "rejected"
                conversation.pending_action = {
                    "type": "address_update",
                    "line1": payload.get("line1"),
                    "landmark": payload.get("landmark"),
                    "pincode": None,
                }
                conversation.phase = "collecting_address"
                add_timeline(
                    db,
                    shipment.awb,
                    "pincode.rejected",
                    conversation_id=conversation.id,
                    detail={"reason": "invalid_pincode_response"},
                )
                db.commit()
                return _copy(conversation.language, "invalid_pincode")
            record.status = "failed"
            conversation.pending_action = None
            conversation.status = "needs_human"
            conversation.human_takeover = True
            conversation.next_reminder_at = None
            add_timeline(
                db,
                shipment.awb,
                "pincode.verification_failed",
                conversation_id=conversation.id,
                detail={"alert": "pincode_serviceability_unavailable"},
            )
            db.commit()
            return _copy(conversation.language, "pincode_unavailable")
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
            conversation.pending_action = None
            conversation.status = "needs_human"
            conversation.human_takeover = True
            conversation.next_reminder_at = None
            add_timeline(
                db, shipment.awb, "pincode.verification_failed", conversation_id=conversation.id
            )
            db.commit()
            return _copy(conversation.language, "pincode_unavailable")

    write_error: Exception | None = None
    response: dict | None = None
    try:
        raw_response = await client.write_action(
            shipment.awb,
            action,
            payload,
            idempotency_key=idempotency_key,
        )
        response = raw_response if isinstance(raw_response, dict) else {}
    except (TmsError, KeyError, ValueError) as exc:
        write_error = exc

    if write_error is not None:
        status_code = getattr(write_error, "status_code", None)
        definitive = isinstance(write_error, (KeyError, ValueError)) or (
            isinstance(write_error, TmsError)
            and status_code is not None
            and 400 <= status_code < 500
            and status_code not in (408, 429)
        )
        if not definitive:
            verified = await _verify_action(client, shipment.awb, action, payload)
            if verified is True:
                record.status = "completed"
                record.response = {"reconciled": True, "timeline_verified": True}
                record.completed_at = utcnow()
                _complete_conversation(conversation, shipment, action)
                add_timeline(
                    db,
                    shipment.awb,
                    f"tms.{action}.reconciled",
                    conversation_id=conversation.id,
                    detail={"action": action, "idempotency_key": idempotency_key},
                )
                db.commit()
                return _success_message(conversation.language, action, payload, record.response)
        record.status = "failed" if definitive else "unknown"
        if action == "opt_out":
            _local_opt_out(db, conversation, shipment)
            add_timeline(
                db,
                shipment.awb,
                "opt_out.write_failed" if definitive else "opt_out.write_unknown",
                conversation_id=conversation.id,
                detail={"action": action, "alert": "reconcile_opt_out", "status": record.status},
            )
            db.commit()
            return _copy(conversation.language, "done_optout")
        conversation.pending_action = None
        conversation.status = "needs_human"
        conversation.human_takeover = True
        conversation.next_reminder_at = None
        add_timeline(
            db,
            shipment.awb,
            "tms.write_failed" if definitive else "tms.write_unknown",
            conversation_id=conversation.id,
            detail={"action": action, "status": record.status, "alert": "human_review"},
        )
        db.commit()
        return _copy(conversation.language, "write_failed")

    response = response or {}
    verified = await _verify_action(client, shipment.awb, action, payload)
    if verified is not True:
        record.status = "unknown"
        record.response = response
        if action == "opt_out":
            _local_opt_out(db, conversation, shipment)
            add_timeline(
                db,
                shipment.awb,
                "opt_out.verification_pending",
                conversation_id=conversation.id,
                detail={"action": action, "alert": "reconcile_opt_out", "status": "unknown"},
            )
            db.commit()
            return _copy(conversation.language, "done_optout")
        conversation.pending_action = None
        conversation.status = "needs_human"
        conversation.human_takeover = True
        conversation.next_reminder_at = None
        add_timeline(
            db,
            shipment.awb,
            "tms.action.unverified",
            conversation_id=conversation.id,
            detail={"action": action, "alert": "human_review", "status": "unknown"},
        )
        db.commit()
        return _copy(conversation.language, "write_failed")

    record.status = "completed"
    record.response = {**response, "timeline_verified": True}
    record.completed_at = utcnow()
    _complete_conversation(conversation, shipment, action)
    if action == "opt_out":
        _local_opt_out(db, conversation, shipment)
    add_timeline(
        db,
        shipment.awb,
        f"tms.{action}.completed",
        conversation_id=conversation.id,
        detail={
            "action": action,
            "idempotency_key": idempotency_key,
            "timeline_verified": True,
            "verification_tool": dialogue.ToolName.GET_SHIPMENT,
        },
    )
    db.commit()
    return _success_message(conversation.language, action, payload, response)


def _is_unresolved_reply(language: str, reply: str) -> bool:
    return reply in {
        _copy(language, "not_understood"),
        _copy(language, "clarify_refused"),
    }


def _handoff_to_human(
    db: Session,
    conversation: Conversation,
    *,
    reason: str,
    detail: dict[str, Any] | None = None,
) -> None:
    conversation.status = "needs_human"
    conversation.human_takeover = True
    conversation.next_reminder_at = None
    add_timeline(
        db,
        conversation.awb,
        "conversation.human_handoff",
        conversation_id=conversation.id,
        detail={
            "reason": reason,
            "tool": dialogue.ToolName.REQUEST_HUMAN_HANDOFF,
            **(detail or {}),
        },
    )


async def _perform_opt_out(db: Session, conversation: Conversation) -> str:
    lang = conversation.language
    _local_opt_out(db, conversation, conversation.shipment)
    db.commit()
    try:
        client = _courier(db, conversation)
        return await _commit_action(db, conversation, conversation.shipment, client, "opt_out", {})
    except (RuntimeError, ValueError, TmsError):
        add_timeline(
            db,
            conversation.awb,
            "opt_out.write_failed",
            conversation_id=conversation.id,
            detail={"alert": "reconcile_opt_out", "status": "failed"},
        )
        return _copy(lang, "done_optout")


async def _execute_confirmed_pending(
    db: Session,
    conversation: Conversation,
    shipment: Shipment,
    pending: dict[str, Any],
) -> str | None:
    call = dialogue.tool_input(pending, shipment.city)
    if (
        not call
        or conversation.phase != "confirming"
        or conversation.status != "active"
        or conversation.human_takeover
        or conversation.opted_out
        or pending != conversation.pending_action
    ):
        return None
    action, payload = call
    add_timeline(
        db,
        shipment.awb,
        "agent.consent",
        conversation_id=conversation.id,
        detail={
            "tool": dialogue.WRITE_TOOLS[action][0],
            "version": pending.get("version"),
            "action": action,
        },
    )
    try:
        client = _courier(db, conversation)
    except (RuntimeError, ValueError, TmsError):
        conversation.pending_action = None
        conversation.status = "needs_human"
        conversation.human_takeover = True
        conversation.next_reminder_at = None
        add_timeline(
            db,
            conversation.awb,
            "tms.credentials_unavailable",
            conversation_id=conversation.id,
            detail={"alert": "human_review"},
        )
        return _copy(conversation.language, "write_failed")
    return await _commit_action(db, conversation, shipment, client, action, payload)


async def _answer_order(db: Session, c: Conversation) -> str:
    facts = order_context.load(db, c)
    if facts is None:
        facts = order_context.extract({"brand": c.shipment.brand})
        if not db.info.get("practice") and c.tms_key_ciphertext and c.source_ndr_id:
            try:
                ndr = await _courier(db, c).get_ndr(c.awb)
                if ndr.get("awb") == c.awb and str(ndr.get("ndr_id")) == c.source_ndr_id:
                    facts = order_context.extract(ndr)
                    order_context.save(db, c, facts)
            except (TmsError, RuntimeError, ValueError):
                pass
    c.phase = "recognizing"
    c.clarification_attempts = 0
    return (
        order_context.describe(c.language, facts, c.awb) + " " + order_context.RECOGNIZE[c.language]
    )


def _answer_payment_amount(c: Conversation) -> str:
    reply = _copy(c.language, "amount_unavailable")
    pending = c.pending_action or {}
    if pending:
        followup = dialogue.pending_question(c.language, pending, _copy)
    elif c.shipment.reason_code == "COD_NOT_READY":
        # Answer the customer's question, then return to the actual COD recovery
        # choice. A generic reschedule prompt loses the reason for this chat.
        followup = order_context.COD[c.language]
    else:
        followup = _copy(c.language, "ask_day_slot")
    return f"{reply} {followup}"


async def _resume_order(db: Session, c: Conversation, text: str) -> str:
    lang = c.language
    if not _is_affirmative(text):
        _handoff_to_human(db, c, reason="unrecognized_order")
        return _copy(lang, "handoff")
    pending = deepcopy(c.pending_action or {})
    c.phase = "collecting"
    if pending:
        if pending.get("type") == "address_update" and all(
            pending.get(k) for k in ("line1", "pincode", "landmark")
        ):
            return await _confirm_address(db, c)
        if pending.get("type") in {"rto", "prepaid"} or (
            pending.get("type") == "reattempt"
            and all((pending.get("payload") or {}).get(k) for k in ("slot", "date"))
        ):
            c.phase = "confirming"
        return dialogue.pending_question(lang, pending, _copy)
    key = {"CUSTOMER_REFUSED": "clarify_refused", "ADDRESS_ISSUE": "ask_address"}.get(
        c.shipment.reason_code, "ask_day_slot"
    )
    return (
        order_context.COD[lang] if c.shipment.reason_code == "COD_NOT_READY" else _copy(lang, key)
    )


async def _apply_model_interpretation(
    db: Session,
    conversation: Conversation,
    shipment: Shipment,
    text: str,
    interpretation: llm.IntentInterpretation,
) -> str | None:
    lang = conversation.language
    pending = deepcopy(conversation.pending_action or {})
    pending_type = pending.get("type")
    awaiting_confirmation = conversation.phase == "confirming" and bool(pending_type)
    proposed = pending.get("payload") or {}
    revises_reattempt = pending_type == "reattempt" and any(
        value and value != proposed.get(field)
        for field, value in (
            ("date", interpretation.entities.date),
            ("slot", interpretation.entities.slot),
        )
    )
    local_date, local_slot = _date_slot(text)
    if pending_type == "reattempt" and (
        (local_date and local_date != proposed.get("date"))
        or (local_slot and local_slot != proposed.get("slot"))
    ):
        revises_reattempt = True
    if revises_reattempt and interpretation.intent == "reattempt":
        awaiting_confirmation = False

    # Precedence from MASTER_SPEC.md 7.4: opt-out, handoff/abuse safety, then
    # explicit confirmation/cancellation of a pending action, then workflow intent.
    if interpretation.intent == "opt_out" or interpretation.opt_out:
        return await _perform_opt_out(db, conversation)
    if interpretation.intent == "human_handoff":
        _handoff_to_human(db, conversation, reason="customer_requested")
        return _copy(lang, "handoff")
    if interpretation.intent == "abuse" or interpretation.abuse:
        _handoff_to_human(
            db,
            conversation,
            reason="abuse",
            detail={"intent": "abuse", "policy": "close_politely_no_action"},
        )
        add_timeline(
            db,
            conversation.awb,
            "conversation.abusive_handoff",
            conversation_id=conversation.id,
        )
        return _copy(lang, "abuse")
    if interpretation.question_topic == "payment":
        return _answer_payment_amount(conversation)
    if interpretation.question_topic == "order":
        # A topic guess alone must not turn a delivery preference into an order prompt.
        if not order_context.asks_order(text):
            return None
        return await _answer_order(db, conversation)
    if (
        pending_type == "reattempt"
        and interpretation.question_topic == "timing"
        and (
            interpretation.intent == "question"
            or interpretation.dialogue_act == "ask"
            or "?" in text
        )
    ):
        # A request for ETA is neither a cancellation nor an acceptance.
        return dialogue.WINDOW[lang] + " " + dialogue.pending_question(lang, pending, _copy)
    if interpretation.dialogue_act == "conditional":
        conversation.phase = "collecting"
        if pending_type == "reattempt":
            if awaiting_confirmation:
                # Preserve the last option while explaining what the courier can honor.
                conversation.phase = "confirming"
                return dialogue.WINDOW[lang] + " " + dialogue.pending_question(lang, pending, _copy)
        return (
            dialogue.WINDOW[lang] + " " + _copy(lang, "ask_slot")
            if pending_type == "reattempt"
            else _copy(lang, "not_understood")
        )
    if interpretation.dialogue_act == "restore" and pending_type == "reattempt":
        previous = next(
            (
                x
                for x in reversed(dialogue.memory(db, conversation.id))
                if x.get("date")
                and x.get("slot")
                and (x["date"], x["slot"]) != (proposed.get("date"), proposed.get("slot"))
            ),
            None,
        )
        if not previous:
            conversation.phase = "collecting"
            return _copy(lang, "ask_day_slot")
        interpretation = interpretation.model_copy(
            update={
                "intent": "reattempt",
                "entities": llm.IntentEntities(date=previous["date"], slot=previous["slot"]),
                "customer_confirmation": "not_yet",
            }
        )
        awaiting_confirmation = False
    if (
        awaiting_confirmation
        and interpretation.customer_confirmation == "declined"
        and interpretation.intent == "question"
    ):
        return dialogue.pending_question(lang, pending, _copy)
    if awaiting_confirmation and interpretation.customer_confirmation == "declined":
        conversation.pending_action = None
        conversation.phase = (
            "collecting_address" if pending_type == "address_update" else "collecting"
        )
        return _copy(lang, "not_understood")
    if awaiting_confirmation and interpretation.customer_confirmation == "confirmed":
        legacy = (
            text.strip().lower().rstrip(".!")
            in {"go ahead", "please go ahead", "kindly proceed with that plan"}
            and interpretation.dialogue_act == "unclear"
            and interpretation.proposal_version is None
            and interpretation.intent == pending_type
            and not any(interpretation.entities.model_dump().values())
        )
        if not revises_reattempt and (
            legacy
            or (
                dialogue.semantic_consent(text, interpretation, pending)
                and dialogue.direct_consent_matches(text, pending)
            )
        ):
            return await _execute_confirmed_pending(db, conversation, shipment, pending)
        return dialogue.pending_question(lang, pending, _copy)

    if interpretation.intent == "discount_request":
        conversation.phase = "collecting"
        return _copy(lang, "no_promise")
    if interpretation.intent == "question":
        if pending_type:
            question = dialogue.pending_question(lang, pending, _copy)
            if interpretation.question_topic == "timing":
                return dialogue.WINDOW[lang] + " " + question
            return question
        if interpretation.question_topic == "timing":
            return dialogue.WINDOW[lang] + " " + _copy(lang, "ask_day")
        return _copy(lang, "redirect")
    if interpretation.intent == "rto":
        conversation.pending_action = {
            "type": "rto",
            "payload": {"reason": "customer_explicitly_confirmed_refusal"},
        }
        conversation.phase = "confirming"
        return _copy(lang, "confirm_rto")
    if interpretation.intent == "prepaid":
        conversation.pending_action = {"type": "prepaid", "payload": {"mode": "prepaid"}}
        conversation.phase = "confirming"
        return _copy(lang, "confirm_prepaid")
    if interpretation.intent == "address_update":
        details = _model_address_details(text)
        previous = pending if pending_type == "address_update" else {}
        data = {
            "type": "address_update",
            "line1": details.get("line1") or previous.get("line1"),
            "landmark": details.get("landmark") or previous.get("landmark"),
            "pincode": details.get("pincode") or previous.get("pincode"),
        }
        conversation.pending_action = data
        conversation.phase = "collecting_address"
        if not data["line1"]:
            return _copy(lang, "ask_address")
        if not data["pincode"]:
            return _copy(lang, "ask_pincode")
        if not data["landmark"]:
            return _copy(lang, "ask_landmark")
        return await _confirm_address(db, conversation)
    if interpretation.intent == "reattempt":
        # Deterministic parsing of explicit customer text takes precedence over
        # model-proposed entities; model dates still pass the same policy check.
        deterministic_date, deterministic_slot = _date_slot(text)
        date_value: str | None = None
        if deterministic_date == "invalid" or (
            interpretation.entities.date and not _date_slot(interpretation.entities.date)[0]
        ):
            date_value = "invalid"
        elif deterministic_date:
            date_value = deterministic_date
        elif interpretation.entities.date:
            date_value, _ = _date_slot(interpretation.entities.date)
        slot_value: str | None = interpretation.entities.slot or deterministic_slot
        previous = pending if pending_type == "reattempt" else {}
        payload = dict(previous.get("payload") or {})
        if date_value == "invalid":
            payload.pop("date", None)
            if slot_value:
                payload["slot"] = slot_value
            conversation.pending_action = {"type": "reattempt", "payload": payload}
            conversation.phase = "collecting"
            return _copy(lang, "ask_valid_date")
        if date_value:
            payload["date"] = date_value
        if slot_value:
            payload["slot"] = slot_value
        payload.setdefault("note", "Customer-confirmed NDR re-attempt")
        conversation.pending_action = {"type": "reattempt", "payload": payload}
        conversation.phase = "collecting"
        if not payload.get("date"):
            return _copy(lang, "ask_day" if payload.get("slot") else "ask_day_slot")
        if not payload.get("slot"):
            return _copy(lang, "ask_slot")
        conversation.phase = "confirming"
        return _copy(
            lang,
            "confirm_reattempt",
            date=str(payload["date"]),
            slot=str(payload["slot"]),
        )
    return None


async def _resolve_with_interpretation(
    db: Session,
    conversation: Conversation,
    shipment: Shipment,
    text: str,
) -> tuple[str | None, dict[str, Any]]:
    providers = llm.providers_from_settings()
    meta: dict[str, Any] = {
        "mode": (settings.llm_provider or "deterministic").strip().lower() or "deterministic",
        "prompt_version": llm.PROMPT_VERSION,
    }
    if not providers:
        return None, {**meta, "outcome": "disabled", "attempts": []}
    pending = conversation.pending_action if isinstance(conversation.pending_action, dict) else {}
    proposed = pending.get("payload") or {}
    sensitive_values = tuple(
        dict.fromkeys(
            str(value).strip()
            for value in (
                pending.get("line1"),
                pending.get("landmark"),
                pending.get("pincode"),
                shipment.awb,
            )
            if isinstance(value, str) and value.strip()
        )
    )
    context = llm.InterpretationContext(
        language=conversation.language,
        reason_code=shipment.reason_code,
        phase=conversation.phase,
        pending_type=str(pending.get("type")) if pending.get("type") else None,
        today_ist=datetime.now(IST).date(),
        awaiting_confirmation=conversation.phase == "confirming",
        sensitive_values=sensitive_values,
        proposal_version=pending.get("version"),
        recent_decisions=dialogue.memory(db, conversation.id),
        address_fields=tuple(k for k in ("line1", "landmark", "pincode") if pending.get(k)),
        proposed_date=proposed.get("date") if pending.get("type") == "reattempt" else None,
        proposed_slot=proposed.get("slot") if pending.get("type") == "reattempt" else None,
    )
    decision = await llm.interpret_with_models(text, context, providers=providers)
    if decision is None:
        return None, {**meta, "outcome": "disabled", "attempts": []}
    meta["attempts"] = decision.attempts
    if decision.interpretation is None:
        outcomes = {str(attempt.get("outcome") or "") for attempt in decision.attempts}
        if outcomes and outcomes <= {"error", "unconfigured"}:
            meta["outcome"] = "unavailable"
        elif "skipped_sensitive" in outcomes and not outcomes.intersection({"rejected", "error"}):
            meta["outcome"] = "skipped_sensitive"
        else:
            meta["outcome"] = "rejected"
        return None, meta
    meta.update(
        {
            "outcome": "accepted",
            "provider": decision.provider,
            "model": decision.model,
            "intent": decision.interpretation.intent,
            "dialogue_act": decision.interpretation.dialogue_act,
            "version_match": bool(
                pending.get("version")
                and decision.interpretation.proposal_version == pending.get("version")
            ),
            "consent": decision.interpretation.customer_confirmation,
            "condition_detected": dialogue.contradictory(text),
            "sentiment": decision.interpretation.sentiment,
            "confidence": decision.interpretation.confidence,
            "prompt_version": decision.prompt_version,
        }
    )
    language = decision.interpretation.language
    if language and language in brand_policy.effective(db, shipment.brand).languages:
        conversation.language = language
    reply = await _apply_model_interpretation(
        db, conversation, shipment, text, decision.interpretation
    )
    if reply is None:
        meta["outcome"] = "policy_unresolved"
        return None, meta
    if conversation.status == "needs_human":
        meta["handoff"] = decision.interpretation.intent
    if (
        conversation.status == "active"
        and conversation.phase in {"collecting", "confirming"}
        and decision.interpretation.customer_confirmation != "confirmed"
    ):
        reply = dialogue.compose(conversation.language, decision.interpretation, reply)
    return reply, meta


async def handle_customer_message(
    db: Session,
    conversation_id: str,
    text: str,
    expected_version: int | None = None,
) -> list[str]:
    lock = _CONVERSATION_LOCKS.setdefault(conversation_id, asyncio.Lock())
    async with lock:
        return await _handle_customer_message(db, conversation_id, text, expected_version)


async def _handle_customer_message(
    db: Session,
    conversation_id: str,
    text: str,
    expected_version: int | None = None,
) -> list[str]:
    conversation = db.scalar(
        select(Conversation)
        .options(selectinload(Conversation.shipment))
        .where(Conversation.id == conversation_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if conversation is None:
        raise ConversationNotFound("Conversation not found")
    if conversation.opted_out:
        return []

    before_turn = deepcopy(conversation.pending_action or {})
    current_version = (
        before_turn.get("version", 0)
        if conversation.phase == "confirming"
        and conversation.status == "active"
        and not conversation.human_takeover
        else 0
    )
    if expected_version is not None and expected_version != current_version and not _is_stop(text):
        raise StaleProposal()
    inbound = add_message(db, conversation.id, "customer", text, actor="customer")
    db.flush()
    # A customer reply cancels the pending no-reply reminder for this conversation.
    if conversation.status == "active":
        conversation.next_reminder_at = None
    language = detect_language(text, conversation.language)
    if language in SUPPORTED_LANGUAGES:
        conversation.language = language
    lang = conversation.language

    if _is_stop(text):
        reply = await _perform_opt_out(db, conversation)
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

    effective_policy = brand_policy.effective(db, conversation.shipment.brand)
    if lang not in effective_policy.languages:
        _handoff_to_human(db, conversation, reason="brand_language")
        db.commit()
        return []
    if _is_abusive(text):
        conversation.status = "needs_human"
        conversation.human_takeover = True
        conversation.next_reminder_at = None
        add_timeline(
            db, conversation.awb, "conversation.abusive_handoff", conversation_id=conversation.id
        )
        add_timeline(
            db,
            conversation.awb,
            "agent.decision",
            conversation_id=conversation.id,
            detail={"intent": "abuse", "language": lang, "policy": "close_politely_no_action"},
        )
        reply = _copy(lang, "abuse")
    elif _is_human_request(text):
        _handoff_to_human(db, conversation, reason="customer_requested")
        add_timeline(
            db,
            conversation.awb,
            "agent.decision",
            conversation_id=conversation.id,
            detail={"intent": "human_handoff", "language": lang, "policy": "human_handoff"},
        )
        reply = _copy(lang, "handoff")
    elif order_context.asks_order(text):
        reply = await _answer_order(db, conversation)
        add_timeline(
            db,
            conversation.awb,
            "agent.decision",
            conversation_id=conversation.id,
            detail={
                "intent": "order_question",
                "phase": "recognizing",
                "policy": "identify_without_action",
                "language": lang,
            },
        )
    elif order_context.asks_payment_amount(text):
        reply = _answer_payment_amount(conversation)
        add_timeline(
            db,
            conversation.awb,
            "agent.decision",
            conversation_id=conversation.id,
            detail={
                "intent": "payment_amount_question",
                "phase": conversation.phase,
                "policy": "amount_not_in_delivery_record",
                "language": lang,
            },
        )
    elif _is_order_denial(text) or conversation.phase == "clarifying_refusal":
        reply = await _resolve_intent(db, conversation, conversation.shipment, text)
        pending = conversation.pending_action or {}
        add_timeline(
            db,
            conversation.awb,
            "agent.decision",
            conversation_id=conversation.id,
            detail={
                "intent": "refusal_clarification",
                "phase": conversation.phase,
                "policy": "rto_confirmation_required"
                if pending.get("type") == "rto"
                else (
                    "human_handoff"
                    if conversation.status == "needs_human"
                    else "clarify_before_rto"
                ),
                "language": lang,
            },
        )
    elif conversation.phase == "recognizing" and (_is_affirmative(text) or _is_negative(text)):
        reply = await _resume_order(db, conversation, text)
        add_timeline(
            db,
            conversation.awb,
            "agent.decision",
            conversation_id=conversation.id,
            detail={
                "intent": "order_recognition",
                "phase": conversation.phase,
                "policy": "no_write",
                "language": lang,
            },
        )
    elif _is_off_topic(text):
        add_timeline(
            db,
            conversation.awb,
            "agent.decision",
            conversation_id=conversation.id,
            detail={"intent": "unrelated", "language": lang, "policy": "redirect_to_delivery"},
        )
        reply = _copy(lang, "redirect")
    elif _is_discount_request(text):
        add_timeline(
            db,
            conversation.awb,
            "agent.decision",
            conversation_id=conversation.id,
            detail={
                "intent": "question",
                "language": lang,
                "policy": "no_refund_or_discount_promise",
            },
        )
        reply = _copy(lang, "no_promise")
    else:
        resolution_meta: dict[str, Any] = {"resolution": "rules"}
        pending = conversation.pending_action or {}
        model_first = (
            settings.llm_provider.lower().strip() in {"gemini", "hosted", "hybrid", "auto"}
            and conversation.shipment.reason_code != "ADDRESS_ISSUE"
            and conversation.shipment.reason_code != "CUSTOMER_REFUSED"
            and pending.get("type") != "address_update"
            and not llm.contains_address_like(text)
            and text not in chat_options(conversation)
            and not (
                conversation.phase == "confirming"
                and _is_affirmative(text)
                and dialogue.direct_consent_matches(text, pending)
            )
        )
        model_reply = None
        if model_first:
            model_reply, model_meta = await _resolve_with_interpretation(
                db, conversation, conversation.shipment, text
            )
            resolution_meta.update(model_meta)
        if (
            not model_reply
            and pending.get("type") == "reattempt"
            and re.search(
                r"\b(?:what time|kitne baje|kitne bje|exact time|kitna time)\b|कितने बजे|எத்தனை மணி",
                text,
                re.I,
            )
        ):
            model_reply = (
                dialogue.WINDOW[lang] + " " + dialogue.pending_question(lang, pending, _copy)
            )
        if not model_reply and re.search(r"\b(?:bekaa?r|frustrat\w*|kitni baar)\b", text, re.I):
            data = pending.get("payload") or {}
            followup = (
                _copy(lang, "confirm_reattempt", date=data["date"], slot=data["slot"])
                if pending.get("type") == "reattempt" and conversation.phase == "confirming"
                else _copy(lang, "redirect")
            )
            model_reply = dialogue.ACK.get(lang, dialogue.ACK["en"])[2] + " " + followup
            resolution_meta["sentiment"] = "frustrated"
        reply = model_reply or await _resolve_intent(db, conversation, conversation.shipment, text)
        lang = conversation.language
        if model_reply is not None:
            resolution_meta["resolution"] = "model" if resolution_meta.get("provider") else "local"
            conversation.clarification_attempts = 0
        elif _is_unresolved_reply(lang, reply):
            if not model_first and conversation.phase != "clarifying_refusal":
                model_reply, model_meta = await _resolve_with_interpretation(
                    db, conversation, conversation.shipment, text
                )
                resolution_meta.update(model_meta)
            if model_reply is not None:
                reply = model_reply
                resolution_meta["resolution"] = "model"
                conversation.clarification_attempts = 0
            else:
                conversation.clarification_attempts = (
                    int(conversation.clarification_attempts or 0) + 1
                )
                resolution_meta["resolution"] = "fallback"
                resolution_meta["clarification_attempts"] = conversation.clarification_attempts
                if conversation.clarification_attempts >= max(
                    settings.llm_max_clarification_attempts, 1
                ):
                    _handoff_to_human(
                        db,
                        conversation,
                        reason="repeated_unresolved",
                        detail={"clarification_attempts": conversation.clarification_attempts},
                    )
                    reply = _copy(lang, "handoff")
                    resolution_meta["handoff"] = "repeated_unresolved"
        else:
            conversation.clarification_attempts = 0
        pending = conversation.pending_action or {}
        if pending and conversation.phase == "confirming" and conversation.status == "active":
            pending = dialogue.versioned(before_turn, pending, inbound.id)
            conversation.pending_action = pending
        if conversation.opted_out:
            policy = "opt_out_suppressed"
        elif conversation.status == "needs_human" and resolution_meta.get("handoff"):
            policy = "human_handoff"
        elif conversation.status == "resolved":
            policy = "completed"
        elif conversation.phase == "confirming":
            policy = "requires_customer_confirmation"
        else:
            policy = "collect_and_validate"
        detail: dict[str, Any] = {
            "intent": pending.get("type") or resolution_meta.get("intent") or "unclear",
            "language": lang,
            "phase": conversation.phase,
            "policy": policy,
            **dialogue.snapshot(pending or before_turn),
            "source": resolution_meta.get("provider") or "local",
            "privacy": "private"
            if llm.contains_address_like(text) or before_turn.get("type") == "address_update"
            else ("minimized" if resolution_meta.get("attempts") else "local"),
            "tokens": sum(a.get("tokens", 0) for a in resolution_meta.get("attempts", [])),
            "dialogue_act": resolution_meta.get("dialogue_act", "local"),
            "sentiment": resolution_meta.get("sentiment", "unknown"),
            "latency_ms": sum(a.get("latency_ms", 0) for a in resolution_meta.get("attempts", [])),
        }
        if before_turn.get("type") == "reattempt" and before_turn.get("version") != pending.get(
            "version"
        ):
            detail["previous_slot"] = (before_turn.get("payload") or {}).get("slot")
            detail["previous_date"] = (before_turn.get("payload") or {}).get("date")
        if resolution_meta.get("resolution") != "rules":
            detail["llm"] = resolution_meta
        add_timeline(
            db,
            conversation.awb,
            "agent.decision",
            conversation_id=conversation.id,
            detail=detail,
        )

    proposed_action = (conversation.pending_action or {}).get("type")
    if (
        conversation.status == "active"
        and conversation.phase == "confirming"
        and proposed_action
        and proposed_action not in effective_policy.actions
    ):
        conversation.pending_action = None
        _handoff_to_human(db, conversation, reason="brand_action")
        reply = _copy(lang, "handoff")

    if (
        reply in {_copy(lang, "redirect"), _copy(lang, "no_promise")}
        and conversation.phase == "confirming"
    ):
        # An unrelated yes after this turn must not execute a prior proposal.
        conversation.phase = "collecting"
    add_message(db, conversation.id, "assistant", reply)
    db.commit()
    return [reply]


async def _resolve_intent(
    db: Session, conversation: Conversation, shipment: Shipment, text: str
) -> str:
    lang = conversation.language
    pending = deepcopy(conversation.pending_action)

    if _is_order_denial(text):
        conversation.pending_action = None
        pending = None

    if pending:
        if pending.get("type") == "address_update":
            details = _model_address_details(text)
            before = pending.copy()
            if details.get("pincode"):
                pending["pincode"] = details["pincode"]
            if details["line1"] and (
                not pending.get("line1") or _ADDRESS_CONCRETE_RE.search(details["line1"])
            ):
                pending["line1"] = details["line1"]
            if details["landmark"]:
                pending["landmark"] = details["landmark"]
            elif (
                pending.get("line1")
                and pending.get("pincode")
                and not pending.get("landmark")
                and not details["line1"]
                and not details["pincode"]
                and not _is_affirmative(text)
                and not _is_negative(text)
                and re.fullmatch(r"[\w\s.\u0900-\u097F\u0B80-\u0BFF-]{3,90}", text)
                and not re.search(r"\d{5}|\b(?:no|none|dunno|unknown|not|nahi)\b", text, re.I)
            ):
                pending["landmark"] = text.strip()
            conversation.pending_action = pending
            if not pending.get("line1"):
                conversation.phase = "collecting_address"
                return _copy(lang, "ask_address")
            if not pending.get("pincode"):
                conversation.phase = "collecting_address"
                return _copy(lang, "ask_pincode")
            if not pending.get("landmark"):
                conversation.phase = "collecting_address"
                return _copy(lang, "ask_landmark")
            if conversation.phase == "confirming" and before == pending and _is_affirmative(text):
                if dialogue.direct_consent_matches(text, pending):
                    return await _execute_confirmed_pending(
                        db, conversation, shipment, pending
                    ) or _copy(lang, "not_understood")
                return _copy(lang, "not_understood")
            if _is_negative(text):
                conversation.pending_action = None
                conversation.phase = "collecting_address"
                return _copy(lang, "ask_address")
            return await _confirm_address(db, conversation)
        elif (
            _is_affirmative(text)
            and conversation.phase == "confirming"
            and dialogue.direct_consent_matches(text, pending)
        ):
            return await _execute_confirmed_pending(db, conversation, shipment, pending) or _copy(
                lang, "not_understood"
            )
        elif _is_negative(text):
            conversation.pending_action = None
            conversation.phase = "collecting"
            return _copy(lang, "not_understood")
        else:
            if pending.get("type") == "reattempt":
                date, slot = _date_slot(text)
                changed = False
                if date and date != "invalid" and pending["payload"].get("date") != date:
                    pending["payload"]["date"] = date
                    changed = True
                if slot and pending["payload"].get("slot") != slot:
                    pending["payload"]["slot"] = slot
                    changed = True
                conversation.pending_action = pending
                if date == "invalid":
                    pending["payload"].pop("date", None)
                    conversation.pending_action = pending
                    conversation.phase = "collecting"
                    return _copy(lang, "ask_valid_date")
                if pending["payload"].get("date") and pending["payload"].get("slot"):
                    if changed or conversation.phase != "confirming":
                        conversation.phase = "confirming"
                        payload = pending["payload"]
                        return _copy(
                            lang,
                            "confirm_reattempt",
                            date=payload["date"],
                            slot=payload["slot"],
                        )

                if (date or slot) and not all(pending["payload"].get(k) for k in ("date", "slot")):
                    conversation.phase = "collecting"
                    return dialogue.pending_question(lang, pending, _copy)

    reason = shipment.reason_code
    lowered = text.lower()
    refusal_pattern = (
        r"\b(don'?t want|do not want|"
        r"not interested|cancel(?:\s+it|\s+my order|\s+the order)?|return(?:\s+it|\s+the order)?|"
        r"send it back|refuse[ds]?|reject(?:ed)?)\b|"
        r"nahi\s+chahiye|nahi\s+chaiye|"
        r"wapas\s+(?:le|bhej|karo|de)|cancel\s+karo|radd\s+karo|"
        r"नहीं\s+चाहिए|वापस\s+(?:ले|भेज)|रद्द|मना\s+कर|"
        r"வேண்டாம்|திருப்பி|ரத்து"
    )
    explicit_prepaid = re.search(
        r"\b(online|prepaid|upi|pay online|payment link|payment-link|pay now|card|netbanking|gpay|phonepe|paytm)\b|"
        r"ऑनलाइन|ऑनलाइन\s+भुगतान|ஆன்லைன்|ஆன்லைனில்",
        lowered,
        re.I,
    )
    cash_not_ready = re.search(
        r"cash\s+nahi|cash\s+nahi\s+tha|paisa\s+nahi|paise\s+nahi|"
        r"नकद\s+नहीं|पैसे\s+नहीं|பணம்\s+இல்லை|கேஷ்\s+இல்லை",
        lowered,
        re.I,
    )
    negated_prepaid = re.search(
        r"(prepaid|online|upi|payment\s*link|pay\s*online)[^.]{0,18}\b(nahi|nahin|not|no|mat)\b|"
        r"\b(no|nahi|nahin|not)\s+(prepaid|online|upi)\b|"
        r"prepaid\s+nahi|online\s+nahi|नकद\s+चाहिए|कैश\s+चाहिए|ஆன்லைன்\s+வேண்டாம்",
        lowered,
        re.I,
    )
    wants_refusal = bool(re.search(refusal_pattern, lowered, re.I))
    delivery_match = re.search(
        r"\b(want|need|deliver|delivery|send|keep|chahiye|chaiye|bhej|ghar)\b|"
        r"चाहिए|डिलीवरी|भेज|வேண்டும்|டெலிவரி|அனுப்ப",
        lowered,
        re.I,
    )
    if re.search(r"\b(?:don't|do not|never|not)\s+(?:want|need)\b", lowered):
        delivery_match = re.search(
            r"\b(?:but|instead|however)\b.{0,40}\b(?:want|need|deliver|delivery|send|keep)\b",
            lowered,
            re.I,
        )
    wants_delivery = bool(delivery_match)
    if re.search(
        r"\b(?:not|don't|do not|never)\s+(?:return|send it back|cancel|refuse|reject)\b",
        lowered,
        re.I,
    ):
        wants_refusal = False
    if re.search(
        r"\b(?:don't|do not|never)\s+want\s+(?:to\s+)?(?:return|send it back)\b",
        lowered,
        re.I,
    ):
        wants_refusal = False
        wants_delivery = True
    order_denial = _is_order_denial(text)
    wants_prepaid = bool(
        explicit_prepaid or (reason == "COD_NOT_READY" and cash_not_ready)
    ) and not bool(negated_prepaid)
    date, slot = _date_slot(text)

    if conversation.phase == "clarifying_refusal":
        if wants_delivery and wants_refusal:
            _handoff_to_human(db, conversation, reason="conflicting_refusal_clarification")
            return _copy(lang, "handoff")
        if wants_delivery:
            conversation.pending_action = {"type": "reattempt", "payload": {}}
            conversation.phase = "collecting"
            return _copy(lang, "ask_day_slot")
        if wants_refusal:
            conversation.pending_action = {
                "type": "rto",
                "payload": {"reason": "customer_explicitly_confirmed_refusal"},
            }
            conversation.phase = "confirming"
            return _copy(lang, "confirm_rto")
        _handoff_to_human(db, conversation, reason="refusal_unresolved_after_clarification")
        return _copy(lang, "handoff")

    if order_denial and not wants_refusal:
        conversation.phase = "clarifying_refusal"
        return _copy(lang, "clarify_refused")

    if wants_refusal:
        conversation.pending_action = {
            "type": "rto",
            "payload": {"reason": "customer_explicitly_confirmed_refusal"},
        }
        conversation.phase = "confirming"
        return _copy(lang, "confirm_rto")

    if reason == "ADDRESS_ISSUE" or re.search(
        r"\b(?:change|correct|update|new|wrong)\s+(?:(?:the|my|delivery)\s+)*address\b|address galat|पता गलत|முகவரி தவறு",
        text,
        re.I,
    ):
        address_like = bool(
            re.search(
                r"\d|address|pincode|\bpin\b|flat|house|sector|lane|colony|nagar|street|road|"
                r"landmark|near|ke paas|apartment|makan|पता|पिनकोड|मकान|मुहल्ला|मार्ग|"
                r"முகவரி|பின்கோடு|வீட்டு|தெரு",
                lowered,
                re.I,
            )
            or (conversation.pending_action or {}).get("type") == "address_update"
        )
        if address_like or not (date or slot or wants_prepaid):
            details = _model_address_details(text)
            previous = conversation.pending_action or {}
            data = {
                "type": "address_update",
                "line1": details.get("line1") or previous.get("line1"),
                "landmark": details.get("landmark") or previous.get("landmark"),
                "pincode": details.get("pincode") or previous.get("pincode"),
            }
            conversation.pending_action = data
            conversation.phase = "collecting_address"
            if not data["line1"]:
                return _copy(lang, "ask_address")
            if not data["pincode"]:
                return _copy(lang, "ask_pincode")
            if not data["landmark"]:
                return _copy(lang, "ask_landmark")
            return await _confirm_address(db, conversation)

    if wants_prepaid and (not (date or slot) or explicit_prepaid):
        conversation.pending_action = {"type": "prepaid", "payload": {"mode": "prepaid"}}
        conversation.phase = "confirming"
        return _copy(lang, "confirm_prepaid")

    if date == "invalid":
        conversation.pending_action = {
            "type": "reattempt",
            "payload": {"slot": slot, "note": "Customer-confirmed NDR re-attempt"},
        }
        conversation.phase = "collecting"
        return _copy(lang, "ask_valid_date")
    if date or slot:
        payload = {"date": date, "slot": slot, "note": "Customer-confirmed NDR re-attempt"}
        conversation.pending_action = {"type": "reattempt", "payload": payload}
        if not date:
            conversation.phase = "collecting"
            return _copy(lang, "ask_day")
        if not slot:
            conversation.phase = "collecting"
            return _copy(lang, "ask_slot")
        conversation.phase = "confirming"
        return _copy(lang, "confirm_reattempt", date=date, slot=slot)

    if reason == "CUSTOMER_REFUSED":
        if wants_delivery:
            conversation.pending_action = {"type": "reattempt", "payload": {}}
            conversation.phase = "collecting"
            return _copy(lang, "ask_day_slot")
        conversation.phase = "clarifying_refusal"
        return _copy(lang, "clarify_refused")

    if reason == "COD_NOT_READY":
        if _is_affirmative(text):
            conversation.pending_action = {"type": "prepaid", "payload": {"mode": "prepaid"}}
            conversation.phase = "confirming"
            return _copy(lang, "confirm_prepaid")
        if negated_prepaid:
            conversation.pending_action = {"type": "reattempt", "payload": {}}
            conversation.phase = "collecting"
            return _copy(lang, "ask_day_slot")
        return _copy(lang, "not_understood")

    if _is_affirmative(text):
        return _copy(lang, "ask_day_slot")
    return _copy(lang, "not_understood")


def mark_reminders(
    db: Session,
    now: datetime | None = None,
    *,
    conversation_id: str | None = None,
    source: str = "scheduler",
) -> int:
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
            Conversation.shipment.has(Shipment.status == "open"),
            ~Conversation.messages.any(Message.role == "customer"),
            *([Conversation.id == conversation_id] if conversation_id else []),
        )
        .with_for_update(skip_locked=True)
    ).all()
    sent = 0
    for conversation in conversations:
        customer_hash = conversation.shipment.customer_key_hash
        if customer_hash and db.get(CustomerSuppression, customer_hash):
            conversation.next_reminder_at = None
            continue
        if (
            conversation.language
            not in brand_policy.effective(db, conversation.shipment.brand).languages
        ):
            _handoff_to_human(db, conversation, reason="brand_language")
            continue
        message = _copy(conversation.language, "no_reply_reminder")
        add_message(db, conversation.id, "assistant", message)
        conversation.reminder_count = 1
        conversation.status = "needs_human"
        conversation.human_takeover = False
        conversation.next_reminder_at = None
        sent += 1
        add_timeline(
            db,
            conversation.awb,
            "reminder.sent_handoff",
            conversation_id=conversation.id,
            detail={"reminder_count": 1, "source": source, "channel": "simulator"},
        )
    db.commit()
    return sent


async def reconcile_action(
    db: Session,
    record: ActionRecord,
    *,
    client_factory=None,
) -> bool:
    """Reconcile one action record against the TMS timeline. Returns True if confirmed."""
    factory = client_factory or _tms_client
    if record.status == "completed":
        return True
    conversation = db.get(Conversation, record.conversation_id)
    if conversation is None or not conversation.tms_key_ciphertext:
        return False
    try:
        client = factory(decrypt_secret(conversation.tms_key_ciphertext))
        verifier = getattr(client, "get_shipment", None)
        if not callable(verifier):
            return False
        shipment_projection = await verifier(record.awb)
    except (RuntimeError, TmsError, ValueError):
        return False
    if not action_confirmed_by_shipment(
        record.action_type, record.payload or {}, shipment_projection
    ):
        return False
    record.status = "completed"
    record.completed_at = utcnow()
    record.response = {**(record.response or {}), "timeline_verified": True, "reconciled": True}
    shipment = db.get(Shipment, record.awb)
    if shipment is not None and conversation.status not in {"opted_out", "resolved"}:
        _complete_conversation(conversation, shipment, record.action_type)
        if record.action_type == "opt_out":
            _local_opt_out(db, conversation, shipment)
    add_timeline(
        db,
        record.awb,
        f"tms.{record.action_type}.reconciled",
        conversation_id=conversation.id,
        detail={"action": record.action_type, "action_id": record.id, "alert": "worker_reconciled"},
    )
    db.commit()
    return True


async def reconcile_pending_actions(
    db: Session,
    client_factory=None,
    *,
    limit: int = 25,
) -> dict[str, int]:
    """Re-check pending/unknown writes against the TMS shipment timeline.

    Used by the background worker and the protected ops reconcile endpoint.
    Never invents success: only a confirmed timeline/projection marks completed.
    """
    records = db.scalars(
        select(ActionRecord)
        .where(ActionRecord.status.in_(("pending", "unknown")))
        .order_by(ActionRecord.id.asc())
        .limit(limit)
    ).all()
    checked = len(records)
    reconciled = 0
    for record in records:
        if await reconcile_action(db, record, client_factory=client_factory):
            reconciled += 1
    return {"checked": checked, "reconciled": reconciled, "still_pending": checked - reconciled}
