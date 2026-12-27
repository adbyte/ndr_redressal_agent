import asyncio
import logging
import secrets as py_secrets
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app import analytics, brand_policy, demo, llm, metrics, practice, workflow
from app.config import BrandPolicy, BrandPolicyUpdate, settings
from app.db import get_db
from app.integration_state import record_tms_failure, record_tms_success, tms_health
from app.models import (
    ActionRecord,
    Conversation,
    CustomerSuppression,
    Message,
    Shipment,
    TimelineEvent,
    utcnow,
)
from app.schemas import (
    ConversationMessageRequest,
    CustomerMessageRequest,
    DemoNdrRequest,
    DemoRunRequest,
    EvalStartRequest,
    OpsReplyRequest,
    ReleaseRequest,
    TakeoverRequest,
)
from app.security import (
    customer_key_hash,
    decrypt_secret,
    decrypt_sensitive_text,
    require_ops_token,
)
from app.serializers import (
    action_summary,
    conversation_detail,
    conversation_summary,
    iso,
    timeline_events,
)
from app.tms import TmsClient, TmsError
from app.worker import poll_loop, reconcile_loop, reminder_loop
from app.workflow import (
    ConversationNotFound,
    add_message,
    add_timeline,
    handle_customer_message,
    start_conversation,
)

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("dellivery")

RESCUE_ACTIONS = analytics.RESCUE_ACTIONS
SUPPORTED_REASONS = {
    "CUSTOMER_NOT_REACHABLE",
    "FUTURE_DELIVERY_REQUESTED",
    "ADDRESS_ISSUE",
    "COD_NOT_READY",
    "CUSTOMER_REFUSED",
}
SUPPORTED_LANGUAGES = {"en", "hi", "hinglish", "ta"}
_PUBLIC_RATE_WINDOWS: dict[str, deque[float]] = defaultdict(deque)


def _client(api_key: str) -> TmsClient:
    return TmsClient(
        api_key,
        settings.tms_base_url,
        timeout_seconds=settings.tms_timeout_seconds,
        max_attempts=max(settings.tms_max_retries + 1, 1),
        rate_limit_per_minute=settings.tms_max_requests_per_minute,
    )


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


def _attempt_no(ndr: dict[str, Any]) -> int | None:
    value = ndr.get("attempt_no")
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _save_ndr(db: Session, ndr: dict[str, Any], api_key: str) -> tuple[bool, bool]:
    awb = str(ndr.get("awb", "")).strip()
    if not awb:
        return False, False
    raw_customer = ndr.get("customer")
    raw_address = ndr.get("address")
    customer: dict[str, Any] = raw_customer if isinstance(raw_customer, dict) else {}
    address: dict[str, Any] = raw_address if isinstance(raw_address, dict) else {}
    customer_hash = customer_key_hash(str(customer.get("phone", "")))
    attempt_no = _attempt_no(ndr)
    attempted_at = _parse_attempted_at(ndr.get("attempted_at"))
    shipment = db.get(Shipment, awb)
    if shipment is None:
        shipment = Shipment(
            awb=awb,
            ndr_id=str(ndr.get("ndr_id", "")) or None,
            brand=str(ndr.get("brand", "")),
            reason_code=str(ndr.get("reason_code", "CUSTOMER_NOT_REACHABLE")),
            city=str(address.get("city", "")),
            attempt_no=attempt_no,
            attempted_at=attempted_at,
            customer_key_hash=customer_hash,
            language=str(customer.get("preferred_language") or "en"),
            status="open",
        )
        db.add(shipment)
        db.flush()
        created = True
    else:
        shipment.reason_code = str(ndr.get("reason_code", shipment.reason_code))
        shipment.brand = str(ndr.get("brand", shipment.brand))
        shipment.city = str(address.get("city", shipment.city))
        if customer_hash and not shipment.customer_key_hash:
            shipment.customer_key_hash = customer_hash
        if attempt_no is not None:
            shipment.attempt_no = attempt_no
        if attempted_at is not None:
            shipment.attempted_at = attempted_at
        if customer.get("preferred_language") in SUPPORTED_LANGUAGES:
            shipment.language = str(customer.get("preferred_language"))
        shipment.status = "open" if shipment.status == "open" else shipment.status
        created = False

    event_id = str(ndr.get("ndr_id", "")) or None
    active = db.scalar(
        select(Conversation.id).where(
            Conversation.awb == awb,
            Conversation.status.in_(("active", "needs_human")),
            Conversation.opted_out.is_(False),
        )
    )
    conversation_created = False
    existing_source_event = (
        db.scalar(
            select(Conversation.id).where(
                Conversation.awb == awb,
                Conversation.source_ndr_id == event_id,
            )
        )
        if event_id
        else None
    )
    opted_out = db.scalar(
        select(Conversation.id).where(Conversation.awb == awb, Conversation.opted_out.is_(True))
    )
    if active is None and existing_source_event is None and not opted_out:
        start_conversation(db, ndr, api_key)
        conversation_created = True
    else:
        db.commit()
    return created, conversation_created


async def _sync_ndrs(
    db: Session, api_key: str, *, per_page: int = 50, scheduled: bool = False
) -> dict[str, int]:
    cursor_detail: dict[str, Any] = {}
    try:
        client = _client(api_key)
        if scheduled:
            rows, first_next_page = await client.list_ndr_page(per_page=25)
            if first_next_page and first_next_page > 1:
                saved_page = tms_health(db)["detail"].get("scheduled_next_page")
                page = (
                    saved_page
                    if isinstance(saved_page, int) and saved_page > 1
                    else first_next_page
                )
                backlog, next_page = await client.list_ndr_page(page=page, per_page=25)
                rows.extend(backlog)
                cursor_detail["scheduled_next_page"] = (
                    next_page if next_page and next_page > page else None
                )
            else:
                cursor_detail["scheduled_next_page"] = None
        else:
            rows = await client.list_ndrs(status="open", per_page=per_page)
    except TmsError as exc:
        record_tms_failure(
            db,
            exc.code or "tms_error",
            detail={"status_code": exc.status_code, "operation": "list_ndrs"},
        )
        raise
    new_shipments = 0
    new_conversations = 0
    for ndr in rows:
        created, started = _save_ndr(db, ndr, api_key)
        new_shipments += int(created)
        new_conversations += int(started)
    metrics.increment("ndr_ingested_total", len(rows))
    metrics.increment("conversation_started_total", new_conversations)
    record_tms_success(
        db,
        detail={
            "operation": "list_ndrs",
            "last_poll_records": len(rows),
            "last_poll_new_shipments": new_shipments,
            "last_poll_new_conversations": new_conversations,
            **cursor_detail,
        },
    )
    return {
        "fetched": len(rows),
        "new_shipments": new_shipments,
        "new_conversations": new_conversations,
    }


@asynccontextmanager
async def lifespan(_: FastAPI):
    if not settings.inprocess_workers:
        logger.info("In-process background loops disabled; run `python -m app.worker`")
        yield
        return
    reminder_task = asyncio.create_task(reminder_loop())
    poll_task = asyncio.create_task(poll_loop())
    reconcile_task = asyncio.create_task(reconcile_loop())
    try:
        yield
    finally:
        for task in (reminder_task, poll_task, reconcile_task):
            task.cancel()
        with suppress(asyncio.CancelledError):
            await reminder_task
        with suppress(asyncio.CancelledError):
            await poll_task
        with suppress(asyncio.CancelledError):
            await reconcile_task


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin, "http://localhost:3000"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["X-Proposal-Version", "Content-Type", "X-Ops-Token", "X-Request-ID"],
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    content_length = request.headers.get("content-length")
    if content_length and request.method in {"POST", "PUT", "PATCH"}:
        try:
            if int(content_length) > 256 * 1024:
                return JSONResponse(
                    status_code=413,
                    content={
                        "detail": "Request payload too large",
                        "error": {
                            "code": "PAYLOAD_TOO_LARGE",
                            "message": "Request payload too large",
                            "request_id": request_id,
                            "details": {},
                        },
                    },
                )
        except ValueError:
            pass
    # Bound public chat/webhook traffic. Evaluator endpoints are flag-gated and
    # intentionally excluded so the official harness can run at full speed.
    if request.url.path.startswith(
        ("/api/chat/", "/api/preview", "/api/webhooks/", "/api/v1/webhooks/")
    ):
        now = time.monotonic()
        client_host = request.client.host if request.client else "unknown"
        bucket = _PUBLIC_RATE_WINDOWS[f"{client_host}:{request.url.path.split('/')[2]}"]
        while bucket and now - bucket[0] >= 60.0:
            bucket.popleft()
        if len(bucket) >= max(settings.ops_rate_limit_per_minute * 5, 600):
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": "60"},
                content={
                    "detail": "Too many requests",
                    "error": {
                        "code": "RATE_LIMITED",
                        "message": "Too many requests; retry shortly.",
                        "request_id": request_id,
                        "details": {},
                    },
                },
            )
        bucket.append(now)
    started = time.monotonic()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    duration_ms = round((time.monotonic() - started) * 1000, 2)
    logger.info(
        "request method=%s path=%s status=%d duration_ms=%.2f request_id=%s",
        request.method,
        getattr(request.scope.get("route"), "path", "unmatched"),
        response.status_code,
        duration_ms,
        request_id,
    )
    return response


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    message = exc.detail if isinstance(exc.detail, str) else "Request failed"
    code = {
        400: "VALIDATION_ERROR",
        401: "UNAUTHORIZED",
        403: "FORBIDDEN",
        404: "NOT_FOUND",
        409: "CONFLICT",
        429: "RATE_LIMITED",
        502: "UPSTREAM_ERROR",
        503: "SERVICE_UNAVAILABLE",
    }.get(exc.status_code, f"HTTP_{exc.status_code}")
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "detail": exc.detail,
            "error": {
                "code": code,
                "message": message,
                "request_id": request_id,
                "details": {},
            },
        },
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    return JSONResponse(
        status_code=422,
        content={
            "detail": "Invalid request payload",
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "Invalid request payload",
                "request_id": request_id,
                "details": {"errors": [{"type": e["type"], "loc": e["loc"]} for e in exc.errors()]},
            },
        },
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/live")
def health_live() -> dict[str, str]:
    return {"status": "alive", "service": settings.app_name, "version": "0.2.0"}


@app.get("/health/ready")
def health_ready(db: Session = Depends(get_db)) -> JSONResponse:
    checks: dict[str, Any] = {}
    db_ok = True
    tms_state = "unavailable"
    try:
        db.execute(text("SELECT 1"))
        # Verify the database has been migrated to the current ops schema.
        db.execute(text("SELECT 1 FROM integration_states LIMIT 1"))
        checks["database"] = {"status": "ok"}
        try:
            tms_state = tms_health(db)["status"]
        except Exception:  # pragma: no cover - defensive around health state reads
            tms_state = "unknown"
    except Exception as exc:  # pragma: no cover - only on infrastructure/schema failure
        db_ok = False
        checks["database"] = {"status": "failed", "error": type(exc).__name__}
    encryption_ok = bool(settings.app_encryption_key)
    checks["encryption"] = {
        "status": "ok" if encryption_ok else "missing",
        "configured": encryption_ok,
    }
    checks["tms"] = {
        "status": "configured" if settings.tms_api_key else "unconfigured",
        "configured": bool(settings.tms_api_key),
        "base_url": settings.tms_base_url,
        "state": tms_state,
    }
    ready = db_ok and encryption_ok
    return JSONResponse(
        status_code=200 if db_ok else 503,
        content={
            "status": "ready" if ready else "degraded",
            "checks": checks,
            "checked_at": utcnow().isoformat(),
        },
    )


def _shipment_recovery_status(actions: list[ActionRecord]) -> str:
    if not actions:
        return "no_action"
    latest = max(actions, key=lambda item: item.id)
    if latest.status == "completed":
        return "awaiting_delivery" if latest.action_type in RESCUE_ACTIONS else latest.action_type
    return {
        "pending": "action_pending",
        "unknown": "action_unknown",
        "failed": "action_failed",
        "rejected": "action_rejected",
    }.get(latest.status, latest.status)


def _action_map(db: Session, awbs: list[str]) -> dict[str, list[ActionRecord]]:
    if not awbs:
        return {}
    records = db.scalars(
        select(ActionRecord).where(ActionRecord.awb.in_(awbs)).order_by(ActionRecord.id.asc())
    ).all()
    grouped: dict[str, list[ActionRecord]] = defaultdict(list)
    for record in records:
        grouped[record.awb].append(record)
    return grouped


def _ndr_age_seconds(shipment: Shipment) -> int:
    reference = shipment.attempted_at or shipment.created_at
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=UTC)
    return max(int((utcnow() - reference).total_seconds()), 0)


def _mask_awb(awb: str) -> str:
    if len(awb) <= 8:
        return awb
    return f"{awb[:4]}…{awb[-4:]}"


def _shipment_row(shipment: Shipment, actions: list[ActionRecord]) -> dict[str, Any]:
    latest = max(shipment.conversations, key=lambda conv: conv.created_at, default=None)
    return {
        "awb": shipment.awb,
        "awb_masked": _mask_awb(shipment.awb),
        "ndr_id": shipment.ndr_id,
        "brand": shipment.brand,
        "reason_code": shipment.reason_code,
        "city": shipment.city,
        "attempt_no": shipment.attempt_no,
        "language": latest.language if latest else shipment.language,
        "status": shipment.status,
        "ndr_age_seconds": _ndr_age_seconds(shipment),
        "conversation_id": latest.id if latest else None,
        "conversation_status": latest.status if latest else None,
        "needs_human": bool(latest and (latest.human_takeover or latest.status == "needs_human")),
        "human_takeover": bool(latest and latest.human_takeover),
        "opted_out": bool(latest and latest.opted_out),
        "assigned_operator": shipment.assigned_operator,
        "recovery_status": "rescued"
        if shipment.status == "delivered"
        else _shipment_recovery_status(actions),
        "outcome": (
            max(actions, key=lambda item: item.id).action_type
            if any(item.status == "completed" for item in actions)
            else None
        ),
        "action_status": (max(actions, key=lambda item: item.id).status if actions else None),
        "created_at": iso(shipment.created_at),
        "updated_at": iso(shipment.updated_at),
    }


def _list_shipments_impl(
    db: Session,
    *,
    status_filter: str | None = None,
    reason: str | None = None,
    brand: str | None = None,
    language: str | None = None,
    needs_human: bool | None = None,
    action_status: str | None = None,
    outcome: str | None = None,
    search: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    min_age_minutes: int | None = None,
    sort: Literal["recent", "oldest"] = "recent",
    page: int = 1,
    per_page: int = 50,
) -> dict[str, Any]:
    filters: list[Any] = []
    age_reference = func.coalesce(Shipment.attempted_at, Shipment.created_at)
    if min_age_minutes is not None:
        filters.append(age_reference <= utcnow() - timedelta(minutes=min_age_minutes))
    ordering = (
        (age_reference.asc(), Shipment.awb.asc())
        if sort == "oldest"
        else (Shipment.updated_at.desc(), Shipment.created_at.desc(), Shipment.awb.asc())
    )
    if status_filter:
        filters.append(Shipment.status == status_filter)
    if reason:
        filters.append(Shipment.reason_code == reason)
    if brand:
        filters.append(Shipment.brand == brand)
    if language:
        filters.append(Shipment.language == language)
    if search:
        filters.append(Shipment.awb.ilike(f"%{search.strip()}%"))
    if needs_human:
        filters.append(
            select(Conversation.id)
            .where(
                Conversation.awb == Shipment.awb,
                or_(Conversation.human_takeover.is_(True), Conversation.status == "needs_human"),
            )
            .exists()
        )
    if action_status:
        filters.append(
            select(ActionRecord.id)
            .where(ActionRecord.awb == Shipment.awb, ActionRecord.status == action_status)
            .exists()
        )
    if outcome:
        filters.append(
            select(ActionRecord.id)
            .where(
                ActionRecord.awb == Shipment.awb,
                ActionRecord.action_type == outcome,
                ActionRecord.status == "completed",
            )
            .exists()
        )
    if date_from or date_to:
        range_info = analytics.parse_range("all", date_from, date_to)
        if range_info["start_dt"] is not None:
            filters.append(Shipment.created_at >= range_info["start_dt"])
        if range_info["end_dt"] is not None:
            filters.append(Shipment.created_at <= range_info["end_dt"])
    total = db.scalar(select(func.count(Shipment.awb)).where(*filters)) or 0
    shipments = (
        db.scalars(
            select(Shipment)
            .options(selectinload(Shipment.conversations))
            .where(*filters)
            .order_by(*ordering)
            .offset((page - 1) * per_page)
            .limit(per_page)
        )
        .unique()
        .all()
    )
    action_map = _action_map(db, [shipment.awb for shipment in shipments])
    items = [_shipment_row(shipment, action_map.get(shipment.awb, [])) for shipment in shipments]
    return {
        "items": items,
        "count": len(items),
        "total": total,
        "page": page,
        "per_page": per_page,
        "total_pages": (total + per_page - 1) // per_page,
    }


def _shipment_detail_impl(db: Session, awb: str) -> dict[str, Any]:
    shipment = db.scalar(
        select(Shipment)
        .options(
            selectinload(Shipment.conversations).selectinload(Conversation.messages),
            selectinload(Shipment.timeline),
        )
        .where(Shipment.awb == awb)
    )
    if shipment is None:
        raise HTTPException(status_code=404, detail="Shipment not found")
    actions = db.scalars(
        select(ActionRecord).where(ActionRecord.awb == awb).order_by(ActionRecord.id.asc())
    ).all()
    conversations = sorted(shipment.conversations, key=lambda item: item.created_at)
    events = timeline_events(list(shipment.timeline))
    suppressed = bool(
        shipment.customer_key_hash and db.get(CustomerSuppression, shipment.customer_key_hash)
    )
    base_row = _shipment_row(shipment, list(actions))
    return {
        "shipment": {
            **base_row,
            "attempt_no": shipment.attempt_no,
            "attempted_at": iso(shipment.attempted_at),
            "language": shipment.language,
            "assigned_operator": shipment.assigned_operator,
            "suppressed": suppressed,
            "ndr_age_seconds": _ndr_age_seconds(shipment),
        },
        "recovery_status": base_row["recovery_status"],
        "conversations": [
            {
                **conversation_detail(db, conversation),
                "decision_trace": [
                    event
                    for event in events
                    if event["event_type"]
                    in {
                        "agent.decision",
                        "human.takeover",
                        "human.released",
                        "pincode.rejected",
                        "pincode.invalid_format",
                        "pincode.verification_failed",
                        "tms.write_failed",
                        "tms.write_unknown",
                        "tms.action.unverified",
                        "customer.opt_out.local_suppression",
                    }
                ],
            }
            for conversation in conversations
        ],
        "actions": [action_summary(record) for record in actions],
        "timeline": events,
    }


@app.post("/api/preview")
async def preview() -> dict[str, Any]:
    """Replay a lost response in a throwaway database without any tenant credentials."""
    from sqlalchemy import create_engine

    from app.db import Base

    engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(engine)
        with Session(engine, expire_on_commit=False) as session:
            result = await demo.run_scenario(session, "ambiguous_timeout", None, None)
            action = result["actions"][0]
            return {
                "opening": result["initial_message"],
                "reply": result["steps"][-1]["assistant_messages"][0],
                "status": action["status"],
                "events": len(result["timeline"]),
                "case": {
                    "shipment": result["shipment"],
                    "conversation_status": result["final_state"]["status"],
                    "messages": [
                        {"role": message["role"], "text": message["text"]}
                        for message in result["messages"]
                    ],
                    "action": {
                        "type": action["action_type"],
                        "status": action["status"],
                        "date": action["payload"].get("date"),
                        "slot": action["payload"].get("slot"),
                    },
                    "timeline": [event["event_type"] for event in result["timeline"]],
                },
            }
    finally:
        engine.dispose()


@app.post("/internal/worker/tick")
async def worker_tick(request: Request) -> dict[str, Any]:
    token = settings.scheduler_token
    if not token or not py_secrets.compare_digest(
        request.headers.get("authorization", "").encode(), f"Bearer {token}".encode()
    ):
        raise HTTPException(status_code=404, detail="Not found")
    if settings.inprocess_workers or not settings.tms_api_key:
        raise HTTPException(status_code=503, detail="Scheduler configuration incomplete")
    from app.worker import run_tick

    return await run_tick(settings.tms_api_key)


@app.post("/api/eval/conversations")
async def eval_start(body: EvalStartRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    if not settings.eval_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        ndr = await _client(body.tms_api_key).get_ndr(body.awb)
    except TmsError as exc:
        record_tms_failure(
            db,
            exc.code or "tms_error",
            detail={"status_code": exc.status_code, "operation": "eval_get_ndr"},
        )
        if exc.status_code == 404:
            raise HTTPException(status_code=404, detail="AWB not found") from exc
        if exc.status_code in {401, 403}:
            raise HTTPException(status_code=502, detail="TMS authentication failed") from exc
        raise HTTPException(status_code=502, detail="TMS request failed") from exc
    if str(ndr.get("awb", "")) != body.awb:
        raise HTTPException(status_code=502, detail="TMS returned a different shipment")
    # Shipments are keyed by AWB. Fail closed on cross-tenant collisions.
    stored_key = db.scalar(
        select(Conversation.tms_key_ciphertext)
        .where(Conversation.awb == body.awb, Conversation.tms_key_ciphertext.is_not(None))
        .limit(1)
    )
    if stored_key and not py_secrets.compare_digest(
        decrypt_secret(stored_key).encode(), body.tms_api_key.encode()
    ):
        raise HTTPException(status_code=409, detail="Shipment context conflict")
    record_tms_success(db, detail={"operation": "eval_get_ndr"})
    source_ndr_id = str(ndr.get("ndr_id", "")) or None
    existing = db.scalar(
        select(Conversation)
        .options(
            selectinload(Conversation.messages),
            selectinload(Conversation.shipment),
        )
        .where(
            Conversation.awb == body.awb,
            Conversation.status == "active",
            Conversation.opted_out.is_(False),
        )
        .order_by(Conversation.created_at.desc())
    )
    if (
        existing is not None
        and existing.source_ndr_id == source_ndr_id
        and existing.phase != "complete"
    ):
        first = next(
            (
                item
                for item in sorted(existing.messages, key=lambda m: m.id)
                if item.role == "assistant"
            ),
            None,
        )
        opening = None
        if first is not None:
            opening = (
                decrypt_sensitive_text(first.text_ciphertext)
                if first.text_ciphertext
                else first.text
            )
        return {
            "conversation_id": existing.id,
            "messages": [{"text": opening}] if opening else [],
        }
    try:
        conversation, opening = start_conversation(db, ndr, body.tms_api_key)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    metrics.increment("conversation_started_total")
    return {
        "conversation_id": conversation.id,
        "messages": [{"text": opening}] if opening else [],
    }


@app.post("/api/eval/conversations/{id}/messages")
async def eval_message(
    conversation_id: Annotated[str, Path(alias="id")],
    body: CustomerMessageRequest,
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, str]]]:
    if not settings.eval_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        replies = await handle_customer_message(db, conversation_id, body.text)
    except ConversationNotFound as exc:
        raise HTTPException(status_code=404, detail="Conversation not found") from exc
    except (TmsError, RuntimeError) as exc:
        logger.exception("Conversation action failed request_id=%s", uuid.uuid4())
        raise HTTPException(
            status_code=502, detail="Unable to complete conversation action"
        ) from exc
    return {"messages": [{"text": message} for message in replies]}


@app.post("/api/ops/demo/practice", dependencies=[Depends(require_ops_token)])
async def start_practice(body: DemoNdrRequest) -> dict[str, Any]:
    if body.reason_code not in SUPPORTED_REASONS or body.language not in SUPPORTED_LANGUAGES:
        raise HTTPException(422, "Unsupported practice scenario")
    return practice.create(body.reason_code, body.language)


@app.get("/api/chat/{conversation_id}")
async def get_chat(conversation_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    if conversation_id.startswith("practice-"):
        room = practice.room(conversation_id)
        async with room.lock:
            with room.session() as isolated:
                view = _chat_view(conversation_id.removeprefix("practice-"), isolated)
                return {
                    **view,
                    "conversation_id": conversation_id,
                    "channel": "practice",
                    "channel_notice": "Practice only · Use fictional details. Courier actions and PIN checks are simulated.",
                }
    return await asyncio.to_thread(_chat_view, conversation_id, db)


def _chat_view(conversation_id: str, db: Session) -> dict[str, Any]:
    conversation = db.scalar(
        select(Conversation)
        .options(selectinload(Conversation.messages))
        .where(Conversation.id == conversation_id)
    )
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {
        "conversation_id": conversation.id,
        "status": conversation.status,
        "reply_options": workflow.chat_options(conversation),
        "proposal_version": (conversation.pending_action or {}).get("version", 0)
        if conversation.phase == "confirming"
        and conversation.status == "active"
        and not conversation.human_takeover
        else 0,
        "channel": "simulator",
        "channel_notice": "Web chat simulator — messages are not sent through WhatsApp.",
        "language": conversation.language,
        "human_takeover": conversation.human_takeover,
        "messages": [
            {
                "role": item.role,
                "actor": item.actor,
                "text": decrypt_sensitive_text(item.text_ciphertext)
                if item.text_ciphertext
                else item.text,
                "created_at": item.created_at.isoformat(),
            }
            for item in sorted(conversation.messages, key=lambda message: message.id)
        ],
    }


@app.post("/api/chat/{conversation_id}/messages")
async def chat_message(
    conversation_id: str,
    body: CustomerMessageRequest,
    x_proposal_version: int | None = Header(default=None, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, str]]]:
    try:
        if conversation_id.startswith("practice-"):
            room = practice.room(conversation_id)
            async with room.lock:
                with room.session() as isolated:
                    replies = await handle_customer_message(
                        isolated,
                        conversation_id.removeprefix("practice-"),
                        body.text,
                        x_proposal_version,
                    )
        else:
            replies = await handle_customer_message(
                db, conversation_id, body.text, x_proposal_version
            )
    except workflow.StaleProposal as exc:
        raise HTTPException(
            status_code=409,
            detail="The delivery options changed. Check the latest message before replying.",
        ) from exc
    except ConversationNotFound as exc:
        raise HTTPException(status_code=404, detail="Conversation not found") from exc
    except (TmsError, RuntimeError) as exc:
        logger.exception("Chat action failed request_id=%s", uuid.uuid4())
        raise HTTPException(
            status_code=502, detail="Unable to complete conversation action"
        ) from exc
    return {"messages": [{"text": message} for message in replies]}


# ---------------------------------------------------------------------------
# Operator NDR queue and shipment detail (legacy /api/ops plus /api/v1 aliases)
# ---------------------------------------------------------------------------


@app.get("/api/ops/shipments", dependencies=[Depends(require_ops_token)])
@app.get("/api/v1/ndrs", dependencies=[Depends(require_ops_token)])
def list_shipments(
    status_filter: str | None = Query(default=None, alias="status"),
    reason: str | None = None,
    brand: str | None = None,
    language: str | None = None,
    needs_human: bool | None = None,
    action_status: str | None = None,
    outcome: str | None = None,
    search: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    min_age_minutes: int | None = Query(default=None, ge=1, le=525600),
    sort: Literal["recent", "oldest"] = "recent",
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return _list_shipments_impl(
        db,
        status_filter=status_filter,
        reason=reason,
        brand=brand,
        language=language,
        needs_human=needs_human,
        action_status=action_status,
        outcome=outcome,
        search=search,
        date_from=date_from,
        date_to=date_to,
        min_age_minutes=min_age_minutes,
        sort=sort,
        page=page,
        per_page=per_page,
    )


@app.get("/api/ops/shipments/{awb}", dependencies=[Depends(require_ops_token)])
def get_shipment_detail(awb: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    return _shipment_detail_impl(db, awb)


@app.get("/api/v1/ndrs/{identifier}", dependencies=[Depends(require_ops_token)])
def get_ndr_detail(identifier: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    shipment = db.get(Shipment, identifier)
    if shipment is None:
        shipment = db.scalar(select(Shipment).where(Shipment.ndr_id == identifier))
    if shipment is None:
        raise HTTPException(status_code=404, detail="NDR not found")
    return _shipment_detail_impl(db, shipment.awb)


@app.post("/api/ops/sync", dependencies=[Depends(require_ops_token)])
async def sync_tms(db: Session = Depends(get_db)) -> dict[str, int]:
    if not settings.tms_api_key:
        raise HTTPException(status_code=503, detail="TMS_API_KEY is not configured")
    if not settings.app_encryption_key:
        raise HTTPException(status_code=503, detail="APP_ENCRYPTION_KEY is not configured")
    try:
        return await _sync_ndrs(db, settings.tms_api_key)
    except (TmsError, ValueError) as exc:
        logger.warning("TMS sync failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="TMS sync failed") from exc


# ---------------------------------------------------------------------------
# Conversations, takeover, operator reply, release
# ---------------------------------------------------------------------------


def _load_conversation_for_ops(db: Session, conversation_id: str) -> Conversation:
    conversation = db.scalar(
        select(Conversation)
        .options(
            selectinload(Conversation.messages),
            selectinload(Conversation.shipment),
        )
        .where(Conversation.id == conversation_id)
    )
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conversation


@app.get("/api/v1/conversations", dependencies=[Depends(require_ops_token)])
def list_conversations(
    conversation_status: str | None = Query(default=None, alias="status"),
    language: str | None = None,
    needs_human: bool | None = None,
    human_takeover: bool | None = None,
    awb: str | None = None,
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    filters: list[Any] = []
    if conversation_status:
        filters.append(Conversation.status == conversation_status)
    if language:
        filters.append(Conversation.language == language)
    if needs_human:
        filters.append(
            or_(Conversation.status == "needs_human", Conversation.human_takeover.is_(True))
        )
    if human_takeover is not None:
        filters.append(Conversation.human_takeover.is_(human_takeover))
    if awb:
        filters.append(Conversation.awb == awb)
    total = db.scalar(select(func.count(Conversation.id)).where(*filters)) or 0
    conversations = (
        db.scalars(
            select(Conversation)
            .options(selectinload(Conversation.messages))
            .where(*filters)
            .order_by(Conversation.created_at.desc())
            .offset((page - 1) * per_page)
            .limit(per_page)
        )
        .unique()
        .all()
    )
    return {
        "items": [conversation_summary(conversation) for conversation in conversations],
        "count": len(conversations),
        "total": total,
        "page": page,
        "per_page": per_page,
        "total_pages": (total + per_page - 1) // per_page,
    }


def _conversation_full_detail(db: Session, conversation_id: str) -> dict[str, Any]:
    conversation = _load_conversation_for_ops(db, conversation_id)
    detail = conversation_detail(db, conversation)
    shipment = conversation.shipment
    events = db.scalars(
        select(TimelineEvent)
        .where(TimelineEvent.awb == conversation.awb)
        .order_by(TimelineEvent.created_at.asc(), TimelineEvent.id.asc())
    ).all()
    serialized_timeline = timeline_events(list(events))
    detail["shipment"] = {
        "awb": shipment.awb,
        "ndr_id": shipment.ndr_id,
        "brand": shipment.brand,
        "reason_code": shipment.reason_code,
        "city": shipment.city,
        "attempt_no": shipment.attempt_no,
        "attempted_at": iso(shipment.attempted_at),
        "language": shipment.language,
        "status": shipment.status,
        "assigned_operator": shipment.assigned_operator,
        "ndr_age_seconds": _ndr_age_seconds(shipment),
    }
    detail["timeline"] = serialized_timeline
    detail["decision_trace"] = [
        event
        for event in serialized_timeline
        if event["event_type"]
        in {
            "agent.decision",
            "agent.consent",
            "conversation.started",
            "human.takeover",
            "human.released",
            "pincode.rejected",
            "pincode.invalid_format",
            "pincode.verification_failed",
            "tms.write_failed",
            "tms.write_unknown",
            "tms.action.unverified",
            "reminder.sent_handoff",
            "customer.opt_out.local_suppression",
            "opt_out.write_failed",
            "opt_out.write_unknown",
            "opt_out.verification_pending",
        }
    ]
    return detail


@app.get("/api/v1/conversations/{conversation_id}", dependencies=[Depends(require_ops_token)])
@app.get("/api/ops/conversations/{conversation_id}", dependencies=[Depends(require_ops_token)])
def get_conversation_detail(conversation_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    return _conversation_full_detail(db, conversation_id)


@app.post(
    "/api/v1/conversations/{conversation_id}/messages", dependencies=[Depends(require_ops_token)]
)
async def process_conversation_message(
    conversation_id: str,
    body: ConversationMessageRequest,
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, str]]]:
    if body.as_operator or body.operator:
        conversation = _load_conversation_for_ops(db, conversation_id)
        if conversation.opted_out:
            raise HTTPException(status_code=409, detail="Cannot message an opted-out customer")
        if not conversation.human_takeover:
            raise HTTPException(
                status_code=409, detail="Take over the conversation before replying"
            )
        operator = body.operator or "ops"
        add_message(db, conversation.id, "assistant", body.text, actor=operator)
        db.commit()
        return {"messages": [{"text": "sent"}]}
    try:
        replies = await handle_customer_message(db, conversation_id, body.text)
    except ConversationNotFound as exc:
        raise HTTPException(status_code=404, detail="Conversation not found") from exc
    except (TmsError, RuntimeError) as exc:
        logger.exception("Conversation message failed")
        raise HTTPException(
            status_code=502, detail="Unable to complete conversation action"
        ) from exc
    return {"messages": [{"text": message} for message in replies]}


@app.post(
    "/api/ops/conversations/{conversation_id}/takeover", dependencies=[Depends(require_ops_token)]
)
@app.post(
    "/api/v1/conversations/{conversation_id}/takeover", dependencies=[Depends(require_ops_token)]
)
def takeover(
    conversation_id: str,
    body: TakeoverRequest,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if conversation.opted_out:
        raise HTTPException(status_code=409, detail="An opted-out conversation cannot be resumed")
    if conversation.status == "resolved":
        raise HTTPException(status_code=409, detail="Conversation is already resolved")
    conversation.human_takeover = True
    conversation.status = "needs_human"
    conversation.next_reminder_at = None
    conversation.shipment.assigned_operator = body.operator.strip()
    add_timeline(
        db,
        conversation.awb,
        "human.takeover",
        conversation_id=conversation.id,
        detail={"operator": body.operator, "reason": body.reason},
    )
    metrics.increment("human_handoff_total")
    db.commit()
    return {
        "status": "needs_human",
        "conversation_id": conversation.id,
        "operator": body.operator,
    }


@app.post(
    "/api/v1/conversations/{conversation_id}/release", dependencies=[Depends(require_ops_token)]
)
@app.post(
    "/api/ops/conversations/{conversation_id}/release", dependencies=[Depends(require_ops_token)]
)
def release_conversation(
    conversation_id: str,
    body: ReleaseRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if conversation.opted_out:
        raise HTTPException(
            status_code=409, detail="An opted-out conversation cannot be released to automation"
        )
    if conversation.status in {"resolved", "opted_out"}:
        raise HTTPException(status_code=409, detail="Conversation already has a final outcome")
    previous_operator = conversation.shipment.assigned_operator or body.operator
    conversation.human_takeover = False
    conversation.status = "active"
    conversation.clarification_attempts = 0
    conversation.shipment.assigned_operator = None
    replied = db.scalar(
        select(Message.id)
        .where(Message.conversation_id == conversation_id, Message.role == "customer")
        .limit(1)
    )
    if conversation.reminder_count == 0 and replied is None:
        conversation.next_reminder_at = utcnow() + timedelta(
            seconds=max(settings.reminder_delay_seconds, 60)
        )
    else:
        conversation.next_reminder_at = None
    add_timeline(
        db,
        conversation.awb,
        "human.released",
        conversation_id=conversation.id,
        detail={
            "operator": body.operator,
            "previous_operator": previous_operator,
            "reason": body.reason,
        },
    )
    db.commit()
    return {
        "status": conversation.status,
        "conversation_id": conversation.id,
        "human_takeover": False,
    }


@app.post(
    "/api/ops/conversations/{conversation_id}/reminder", dependencies=[Depends(require_ops_token)]
)
def send_due_reminder(conversation_id: str, db: Session = Depends(get_db)) -> dict[str, str]:
    if db.get(Conversation, conversation_id) is None:
        raise HTTPException(404, "Conversation not found")
    if not workflow.mark_reminders(db, conversation_id=conversation_id, source="operator"):
        raise HTTPException(
            409, "This conversation has no eligible reminder due. Refresh to check its state."
        )
    metrics.increment("reminder_sent_total")
    return {"status": "recorded", "channel": "simulator"}


@app.post(
    "/api/ops/conversations/{conversation_id}/messages", dependencies=[Depends(require_ops_token)]
)
def operator_reply(
    conversation_id: str,
    body: OpsReplyRequest,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if conversation.opted_out:
        raise HTTPException(status_code=409, detail="Cannot message an opted-out customer")
    if not conversation.human_takeover:
        raise HTTPException(status_code=409, detail="Take over the conversation before replying")
    add_message(db, conversation.id, "assistant", body.text, actor=body.operator)
    db.commit()
    return {"status": "sent", "conversation_id": conversation.id}


# ---------------------------------------------------------------------------
# Action ledger
# ---------------------------------------------------------------------------


@app.get("/api/v1/actions", dependencies=[Depends(require_ops_token)])
@app.get("/api/ops/actions", dependencies=[Depends(require_ops_token)])
def list_actions(
    action_status: str | None = Query(default=None, alias="status"),
    action_type: str | None = None,
    awb: str | None = None,
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    filters: list[Any] = []
    if action_status:
        filters.append(ActionRecord.status == action_status)
    if action_type:
        filters.append(ActionRecord.action_type == action_type)
    if awb:
        filters.append(ActionRecord.awb == awb)
    total = db.scalar(select(func.count(ActionRecord.id)).where(*filters)) or 0
    records = db.scalars(
        select(ActionRecord)
        .where(*filters)
        .order_by(ActionRecord.id.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
    ).all()
    return {
        "items": [action_summary(record) for record in records],
        "count": len(records),
        "total": total,
        "page": page,
        "per_page": per_page,
        "total_pages": (total + per_page - 1) // per_page,
    }


@app.get("/api/v1/actions/{action_id}", dependencies=[Depends(require_ops_token)])
@app.get("/api/ops/actions/{action_id}", dependencies=[Depends(require_ops_token)])
def get_action(action_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    record = db.get(ActionRecord, action_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Action not found")
    return action_summary(record)


@app.post("/api/v1/actions/{action_id}/reconcile", dependencies=[Depends(require_ops_token)])
@app.post("/api/ops/actions/{action_id}/reconcile", dependencies=[Depends(require_ops_token)])
async def reconcile_action_endpoint(
    action_id: int, db: Session = Depends(get_db)
) -> dict[str, Any]:
    record = db.get(ActionRecord, action_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Action not found")
    if record.status == "completed":
        return {"reconciled": True, "action": action_summary(record)}
    if record.status not in {"pending", "unknown"}:
        raise HTTPException(
            status_code=409, detail="Only pending or unknown actions can be reconciled"
        )
    reconciled = await workflow.reconcile_action(db, record)
    db.refresh(record)
    return {"reconciled": reconciled, "action": action_summary(record)}


# ---------------------------------------------------------------------------
# Metrics, config, analytics, integration health
# ---------------------------------------------------------------------------


def _range_from_query(
    range_key: str = "all",
    time_range: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    return analytics.parse_range(time_range or range_key, date_from, date_to)


@app.get("/api/ops/metrics", dependencies=[Depends(require_ops_token)])
def get_metrics(db: Session = Depends(get_db)) -> dict[str, Any]:
    range_info = analytics.parse_range("all")
    overview = analytics.overview(db, range_info)
    return {
        "contacted": overview["contacted"],
        "resolved": overview["resolved"],
        "rescued": overview["verified_rescued"],
        "rescued_percent": overview["rescued_percent"],
        "median_time_to_resolve_seconds": overview["median_time_to_resolve_seconds"],
        "reattempt_success_percent": overview["reattempt_success_percent"],
        "cost_per_rescued_inr": overview["cost_per_rescued_inr"],
        "cost_per_verified_rescue_inr": overview["cost_per_verified_rescue_inr"],
        "pending_human": overview["pending_human"],
        "human_handoffs": overview["human_handoffs"],
        "customer_response_rate": overview["customer_response_rate"],
        "verified_rescued": overview["verified_rescued"],
        "recovery_actions_completed": overview["recovery_actions_completed"],
        "total_open_ndrs": overview["total_open_ndrs"],
        "range": overview["range"],
        "definitions": overview["definitions"],
        "metric_metadata": overview["metric_metadata"],
    }


@app.get("/api/v1/analytics/overview", dependencies=[Depends(require_ops_token)])
@app.get("/api/ops/analytics/overview", dependencies=[Depends(require_ops_token)])
def analytics_overview(
    range_key: str = Query(default="all", alias="range"),
    time_range: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    range_info = _range_from_query(range_key, time_range, date_from, date_to)
    return analytics.overview(db, range_info)


@app.get("/api/v1/analytics/reasons", dependencies=[Depends(require_ops_token)])
@app.get("/api/ops/analytics/reasons", dependencies=[Depends(require_ops_token)])
def analytics_reasons(
    range_key: str = Query(default="all", alias="range"),
    time_range: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return analytics.reason_distribution(
        db, _range_from_query(range_key, time_range, date_from, date_to)
    )


@app.get("/api/v1/analytics/outcomes", dependencies=[Depends(require_ops_token)])
@app.get("/api/ops/analytics/outcomes", dependencies=[Depends(require_ops_token)])
def analytics_outcomes(
    range_key: str = Query(default="all", alias="range"),
    time_range: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return analytics.outcomes(db, _range_from_query(range_key, time_range, date_from, date_to))


@app.get("/api/v1/analytics/costs", dependencies=[Depends(require_ops_token)])
@app.get("/api/ops/analytics/costs", dependencies=[Depends(require_ops_token)])
def analytics_costs(
    range_key: str = Query(default="all", alias="range"),
    time_range: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return analytics.cost_report(db, _range_from_query(range_key, time_range, date_from, date_to))


@app.get("/api/ops/config", dependencies=[Depends(require_ops_token)])
def ops_config(db: Session = Depends(get_db)) -> dict[str, Any]:
    reasons = db.scalars(select(Shipment.reason_code).distinct()).all()
    brands = db.scalars(select(Shipment.brand).distinct()).all()
    languages = db.scalars(select(Conversation.language).distinct()).all()
    return {
        "reasons": sorted(filter(None, set(reasons) | SUPPORTED_REASONS)),
        "brands": sorted(filter(None, brands)),
        "languages": sorted(filter(None, set(languages) | SUPPORTED_LANGUAGES)),
        "statuses": ["open", "closed"],
        "conversation_statuses": ["active", "needs_human", "resolved", "opted_out"],
        "outcomes": sorted(RESCUE_ACTIONS) + ["rto", "opt_out"],
        "actions": ["reattempt", "address_update", "prepaid", "rto", "opt_out"],
        "action_statuses": ["pending", "completed", "failed", "rejected", "unknown"],
        "cost_rates": {
            "ai_cost_per_conversation_inr": settings.ai_cost_per_conversation_inr,
            "messaging_cost_per_message_inr": settings.messaging_cost_per_message_inr,
            "hosting_cost_per_month_inr": settings.hosting_cost_per_month_inr,
            "tms_cost_per_request_inr": settings.tms_cost_per_request_inr,
            "human_review_cost_per_conversation_inr": settings.human_review_cost_per_conversation_inr,
            "retry_cost_per_action_inr": settings.retry_cost_per_action_inr,
            "cost_review_benchmark_inr": settings.cost_review_benchmark_inr,
        },
        "channel_mode": "simulator",
        "eval_enabled": settings.eval_enabled,
        "tms_base_url": settings.tms_base_url,
        "environment": settings.app_env,
        "llm": llm.configuration_status(),
    }


@app.get("/api/ops/brand-policies", dependencies=[Depends(require_ops_token)])
def get_brand_policies(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {
        "defaults": BrandPolicy().model_dump(mode="json"),
        "overrides": brand_policy.list_overrides(db),
    }


def _brand_policy_name(brand: str) -> str:
    if not brand.strip() or brand != brand.strip() or not brand.isprintable():
        raise HTTPException(
            422, "Enter the exact brand name without leading or trailing whitespace"
        )
    return brand


@app.put("/api/ops/brand-policies", dependencies=[Depends(require_ops_token)])
def put_brand_policy(
    body: BrandPolicyUpdate,
    brand: str = Query(min_length=1, max_length=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    brand = _brand_policy_name(brand)
    try:
        brand_policy.save(db, brand, body)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Policy changed concurrently. Refresh and try again.") from exc
    return get_brand_policies(db)


@app.delete("/api/ops/brand-policies", dependencies=[Depends(require_ops_token)])
def delete_brand_policy(
    brand: str = Query(min_length=1, max_length=200), db: Session = Depends(get_db)
) -> dict[str, Any]:
    brand_policy.reset(db, _brand_policy_name(brand))
    return get_brand_policies(db)


def _tms_integration_health(db: Session) -> dict[str, Any]:
    state = tms_health(db)
    configured = bool(settings.tms_api_key)
    if state["status"] == "unknown" and not configured:
        state["status"] = "unconfigured"
    return {
        **state,
        "configured": configured,
        "encryption_configured": bool(settings.app_encryption_key),
        "base_url": settings.tms_base_url,
        "rate_limit_per_minute": settings.tms_max_requests_per_minute,
        "max_retries": settings.tms_max_retries,
        "timeout_seconds": settings.tms_timeout_seconds,
        "webhook_secret_configured": bool(settings.effective_webhook_secret),
        "runtime_metrics": metrics.snapshot(),
        "checked_at": utcnow().isoformat(),
    }


@app.get("/api/v1/integrations/tms/health", dependencies=[Depends(require_ops_token)])
@app.get("/api/ops/integrations/tms/health", dependencies=[Depends(require_ops_token)])
def integration_tms_health(db: Session = Depends(get_db)) -> dict[str, Any]:
    return _tms_integration_health(db)


# ---------------------------------------------------------------------------
# Demo Lab (real sandbox integration; fixture path clearly labelled)
# ---------------------------------------------------------------------------


@app.get("/api/ops/demo/scenarios", dependencies=[Depends(require_ops_token)])
def demo_scenarios() -> dict[str, Any]:
    return {
        "scenarios": demo.scenario_catalog(),
        "live_enabled": bool(settings.tms_api_key and settings.app_encryption_key),
    }


@app.post("/api/ops/demo/ndr", dependencies=[Depends(require_ops_token)])
async def create_demo_ndr(body: DemoNdrRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    if not settings.tms_api_key or not settings.app_encryption_key:
        raise HTTPException(
            status_code=503, detail="TMS_API_KEY and APP_ENCRYPTION_KEY are required"
        )
    reason = body.reason_code.upper().strip()
    if reason not in SUPPORTED_REASONS:
        raise HTTPException(status_code=422, detail="Unsupported NDR reason code")
    language = body.language.lower().strip()
    if language not in SUPPORTED_LANGUAGES:
        raise HTTPException(status_code=422, detail="Unsupported language")
    try:
        ndr = await _client(settings.tms_api_key).create_sandbox_ndr(
            reason_code=reason,
            language=language,
            customer_name=body.customer_name or "Demo Customer",
        )
    except TmsError as exc:
        record_tms_failure(db, exc.code or "tms_error", detail={"operation": "create_sandbox_ndr"})
        raise HTTPException(status_code=502, detail="Could not create fresh sandbox NDR") from exc
    record_tms_success(db, detail={"operation": "create_sandbox_ndr"})
    ndr = demo.isolate_demo_customer(ndr, language)
    conversation, opening = start_conversation(db, ndr, settings.tms_api_key)
    add_timeline(db, conversation.awb, "demo.inbox.opened", conversation_id=conversation.id)
    db.commit()
    return {
        "mode": "live_sandbox",
        "label": "Real sandbox AWB · simulated customer turns",
        "awb": ndr.get("awb"),
        "ndr_id": ndr.get("ndr_id"),
        "reason_code": reason,
        "language": language,
        "conversation_id": conversation.id,
        "initial_message": opening,
        "chat_url": f"/chat/{conversation.id}",
    }


@app.get("/api/ops/demo/inbox", dependencies=[Depends(require_ops_token)])
def demo_inbox(db: Session = Depends(get_db)) -> dict[str, Any]:
    # Select only replyable cases, before pagination, without loading transcripts or credentials.
    opening = (
        select(Message.text)
        .where(Message.conversation_id == Conversation.id, Message.role == "assistant")
        .order_by(Message.id)
        .limit(1)
        .scalar_subquery()
    )
    cases = db.execute(
        select(
            Conversation.id,
            Conversation.awb,
            Conversation.language,
            Shipment.reason_code,
            opening.label("opening"),
        )
        .join(Shipment, Shipment.awb == Conversation.awb)
        .where(
            Conversation.status == "active",
            Conversation.human_takeover.is_(False),
            Conversation.opted_out.is_(False),
            Conversation.phase != "complete",
            Shipment.status == "open",
            select(TimelineEvent.id)
            .where(
                TimelineEvent.conversation_id == Conversation.id,
                TimelineEvent.event_type == "demo.inbox.opened",
            )
            .exists(),
        )
        .order_by(Conversation.created_at.desc(), Conversation.id.desc())
    )
    return {
        "items": [
            {
                "awb": case.awb,
                "reason_code": case.reason_code,
                "language": case.language,
                "status": "active",
                "conversation_id": case.id,
                "initial_message": case.opening,
                "chat_url": f"/chat/{case.id}",
            }
            for case in cases
        ],
        "sandbox_enabled": bool(settings.tms_api_key and settings.app_encryption_key),
    }


@app.post("/api/ops/demo/inbox", dependencies=[Depends(require_ops_token)])
async def prepare_demo_inbox(db: Session = Depends(get_db)) -> dict[str, Any]:
    if not settings.tms_api_key or not settings.app_encryption_key:
        raise HTTPException(status_code=503, detail="Sandbox demo configuration is incomplete")
    presets = (
        ("CUSTOMER_NOT_REACHABLE", "en"),
        ("ADDRESS_ISSUE", "hi"),
        ("COD_NOT_READY", "hinglish"),
        ("FUTURE_DELIVERY_REQUESTED", "ta"),
        ("CUSTOMER_REFUSED", "hinglish"),
    )
    failed = []
    if _demo_inbox_lock.locked():
        raise HTTPException(status_code=409, detail="The demo inbox is already being prepared")
    async with _demo_inbox_lock:
        open_cases = {(case["reason_code"], case["language"]) for case in demo_inbox(db)["items"]}
        for reason, language in presets:
            if (reason, language) in open_cases:
                continue
            try:
                await create_demo_ndr(DemoNdrRequest(reason_code=reason, language=language), db)
            except HTTPException as exc:
                if exc.status_code != 502:
                    raise
                failed.append({"reason_code": reason, "language": language})
    return {**demo_inbox(db), "failed": failed}


_demo_inbox_lock = asyncio.Lock()


@app.post("/api/ops/demo/run", dependencies=[Depends(require_ops_token)])
async def run_demo(body: DemoRunRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return await demo.run_scenario(
            db,
            body.scenario_id,
            settings.tms_api_key,
            _client,
        )
    except ValueError as exc:
        message = str(exc)
        if "Unknown demo scenario" in message:
            raise HTTPException(status_code=404, detail=message) from exc
        raise HTTPException(status_code=503, detail=message) from exc
    except TmsError as exc:
        record_tms_failure(db, exc.code or "tms_error", detail={"operation": "demo_scenario"})
        raise HTTPException(
            status_code=502, detail="Live sandbox TMS call failed for this demo scenario"
        ) from exc


# ---------------------------------------------------------------------------
# Webhooks
# ---------------------------------------------------------------------------


def _verify_webhook_secret(request: Request) -> None:
    expected = settings.effective_webhook_secret
    if not expected:
        return
    supplied = request.headers.get("X-Webhook-Secret") or request.headers.get("X-TMS-Signature")
    if not supplied or not py_secrets.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")


@app.post("/api/webhooks/tms")
@app.post("/api/v1/webhooks/tms/ndr")
async def tms_webhook(
    request: Request, payload: dict[str, Any], db: Session = Depends(get_db)
) -> dict[str, Any]:
    if not settings.webhook_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    _verify_webhook_secret(request)
    event = payload.get("data", payload)
    if not isinstance(event, dict) or not event.get("awb"):
        raise HTTPException(status_code=400, detail="Webhook payload must contain an NDR AWB")
    api_key = settings.tms_api_key
    if not api_key or not settings.app_encryption_key:
        raise HTTPException(status_code=503, detail="TMS polling credentials are not configured")
    created, started = _save_ndr(db, event, api_key)
    return {
        "status": "accepted",
        "duplicate": not created and not started,
        "new_shipment": created,
        "new_conversation": started,
    }
