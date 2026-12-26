from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.models import IntegrationState, utcnow

TMS_SYNC = "tms_sync"


def _get_or_create(db: Session, name: str) -> IntegrationState:
    state = db.get(IntegrationState, name)
    if state is None:
        state = IntegrationState(name=name, status="unknown", detail={})
        db.add(state)
        db.flush()
    return state


def record_tms_success(db: Session, *, detail: dict[str, Any] | None = None) -> None:
    state = _get_or_create(db, TMS_SYNC)
    now = utcnow()
    state.status = "healthy"
    state.last_success_at = now
    state.last_attempt_at = now
    state.last_error = None
    state.detail = {**(state.detail or {}), **(detail or {})}
    db.commit()


def record_tms_failure(
    db: Session, error_code: str, *, detail: dict[str, Any] | None = None
) -> None:
    state = _get_or_create(db, TMS_SYNC)
    now = utcnow()
    state.status = "degraded"
    state.last_attempt_at = now
    state.last_error = str(error_code)[:200]
    state.detail = {**(state.detail or {}), **(detail or {})}
    db.commit()


def tms_health(db: Session) -> dict[str, Any]:
    state = db.get(IntegrationState, TMS_SYNC)
    if state is None:
        return {
            "service": "tms",
            "status": "unknown",
            "last_success_at": None,
            "last_attempt_at": None,
            "last_error": None,
            "detail": {},
        }
    return {
        "service": "tms",
        "status": state.status,
        "last_success_at": _iso(state.last_success_at),
        "last_attempt_at": _iso(state.last_attempt_at),
        "last_error": state.last_error,
        "detail": state.detail or {},
    }


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()
