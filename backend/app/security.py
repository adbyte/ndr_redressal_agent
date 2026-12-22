import hashlib
import hmac
import re
import secrets

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Header, HTTPException, status

from app.config import settings


def customer_key_hash(phone: str | None) -> str | None:
    if not phone or not settings.app_encryption_key:
        return None
    digits = re.sub(r"\D", "", phone)
    if not digits:
        return None
    return hmac.new(
        settings.app_encryption_key.encode("utf-8"),
        digits.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _fernet() -> Fernet:
    key = settings.app_encryption_key
    if not key:
        raise RuntimeError("APP_ENCRYPTION_KEY must be configured")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise RuntimeError("APP_ENCRYPTION_KEY must be a valid Fernet key") from exc


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeEncodeError) as exc:
        raise RuntimeError("Stored TMS credential could not be decrypted") from exc


def decrypt_sensitive_text(value: str) -> str:
    return decrypt_secret(value)


def mask_sensitive_text(text: str, sensitive_values: list[str] | None = None) -> str:
    for value in sorted(set(sensitive_values or []), key=len, reverse=True):
        if value and value.strip():
            text = re.sub(re.escape(value.strip()), "[ADDRESS]", text, flags=re.IGNORECASE)
    text = re.sub(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", "[EMAIL]", text)
    text = re.sub(
        r"(?<!\d)(?:\+?91[\s.-]?)?(?:[6-9]\d(?:[\s.-]?\d){8})(?!\d)",
        "[PHONE]",
        text,
    )
    text = re.sub(r"(?<!\d)\d{6}(?!\d)", "[PINCODE]", text)
    return text


async def require_ops_token(x_ops_token: str | None = Header(default=None)) -> None:
    expected = settings.ops_api_token
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OPS_API_TOKEN is not configured",
        )
    if not x_ops_token or not secrets.compare_digest(x_ops_token, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid ops token")
