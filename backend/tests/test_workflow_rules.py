from app.security import mask_sensitive_text
from app.workflow import (
    _address_details,
    _is_abusive,
    _is_affirmative,
    _is_stop,
    detect_language,
)


def test_affirmative_phrases_accept_confirmation_in_sample_languages():
    assert _is_affirmative("Yes, correct")
    assert _is_affirmative("Haan sahi hai")
    assert _is_affirmative("हाँ, सही है")
    assert _is_affirmative("ஆம், சரி")


def test_stop_and_abuse_are_distinguished():
    assert _is_stop("STOP")
    assert not _is_stop("stop wasting my time")
    assert _is_abusive("You people are useless idiots")


def test_language_detection_handles_hindi_tamil_and_hinglish():
    assert detect_language("हाँ, कल शाम")
    assert detect_language("நாளை மாலை") == "ta"
    assert detect_language("Haan sahi hai") == "hinglish"
    assert detect_language("kitne pese dene hai?") == "hinglish"
    assert detect_language("kya order kia tha exactly?") == "hinglish"


def test_address_extraction_does_not_keep_invalid_short_pincode_in_line1():
    result = _address_details(
        "Address galat hai. Flat 302, Shanti Apartments, Sector 21, SBI ATM ke paas, pincode 41102"
    )
    assert result["pincode"] is None
    assert "41102" not in (result["line1"] or "")
    assert result["landmark"] == "SBI ATM"

    unlabelled = _address_details("Flat 302, Shanti Apartments, SBI ATM ke paas, 41102")
    assert "41102" not in (unlabelled["line1"] or "")
    assert unlabelled["landmark"] == "SBI ATM"


def test_address_extraction_strips_multilingual_conversational_preambles():
    cases = [
        (
            "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038",
            "SBI ATM",
            "560038",
        ),
        (
            "Address galat hai. Flat 302, Shanti Apartments, Sector 21, SBI ATM ke paas, pincode 411021",
            "SBI ATM",
            "411021",
        ),
        (
            "முகவரி தவறு. B-17, Green Park Extension, Hanuman temple அருகில், பின்கோடு 600020",
            "Hanuman temple",
            "600020",
        ),
        (
            "पता गलत है। Plot 9, Lane 4, Shivaji Colony, Reliance Fresh के पास, पिनकोड 110016",
            "Reliance Fresh",
            "110016",
        ),
    ]
    for text, landmark, pincode in cases:
        result = _address_details(text)
        assert result["pincode"] == pincode
        assert result["landmark"] == landmark
        line1 = result["line1"] or ""
        for preamble in ("address", "wrong", "It is", "galat", "முகவரி", "पता"):
            assert preamble not in line1


def test_pii_redaction_masks_contact_details_and_known_address_values():
    masked = mask_sensitive_text(
        "Flat 1 Test Apartments, 411001. Call +91 98765-43210 or customer@example.com.",
        ["Flat 1 Test Apartments"],
    )

    assert "Flat 1 Test Apartments" not in masked
    assert "411001" not in masked
    assert "98765-43210" not in masked
    assert "customer@example.com" not in masked
