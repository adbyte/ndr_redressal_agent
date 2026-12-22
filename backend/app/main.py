import asyncio
import logging
import statistics
from contextlib import asynccontextmanager, suppress
from datetime import timezone
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.db import SessionLocal, get_db, initialize_database
from app.models import ActionRecord, Conversation, Message, Shipment, TimelineEvent, utcnow
from app.schemas import CustomerMessageRequest, EvalStartRequest, OpsReplyRequest, TakeoverRequest
from app.security import decrypt_sensitive_text, require_ops_token
from app.tms import TmsClient, TmsError
from app.workflow import (
    ConversationNotFound,
    add_message,
    add_timeline,
    handle_customer_message,
    mark_reminders,
    start_conversation,
)


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("dellivery")


def _client(api_key: str) -> TmsClient:
    return TmsClient(api_key, settings.tms_base_url)


def _save_ndr(db: Session, ndr: dict[str, Any], api_key: str) -> tuple[bool, bool]:
    awb = str(ndr.get("awb", "")).strip()
    if not awb:
        return False, False
    customer = ndr.get("customer") if isinstance(ndr.get("customer"), dict) else {}
    address = ndr.get("address") if isinstance(ndr.get("address"), dict) else {}
    shipment = db.get(Shipment, awb)
    if shipment is None:
        shipment = Shipment(
            awb=awb,
            ndr_id=str(ndr.get("ndr_id", "")) or None,
            brand=str(ndr.get("brand", "")),
            reason_code=str(ndr.get("reason_code", "CUSTOMER_NOT_REACHABLE")),
            city=str(address.get("city", "")),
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
    existing_source_event = db.scalar(
        select(Conversation.id).where(
            Conversation.awb == awb,
            Conversation.source_ndr_id == event_id,
        )
    ) if event_id else None
    opted_out = db.scalar(
        select(Conversation.id).where(Conversation.awb == awb, Conversation.opted_out.is_(True))
    )
    if active is None and existing_source_event is None and not opted_out:
        start_conversation(db, ndr, api_key)
        conversation_created = True
    else:
        db.commit()
    return created, conversation_created


async def _poll_loop() -> None:
    while True:
        await asyncio.sleep(max(settings.poll_interval_seconds, 60))
        if not settings.tms_api_key or not settings.app_encryption_key:
            continue
        try:
            rows = await _client(settings.tms_api_key).list_ndrs(status="open", per_page=50)
            created = 0
            with SessionLocal() as db:
                for ndr in rows:
                    was_created, _ = _save_ndr(db, ndr, settings.tms_api_key)
                    created += int(was_created)
            logger.info("TMS poll completed: records=%d new_shipments=%d", len(rows), created)
        except (TmsError, ValueError):
            logger.exception("TMS polling failed; it will retry on the next interval")


async def _reminder_loop() -> None:
    while True:
        await asyncio.sleep(15)
        try:
            with SessionLocal() as db:
                count = mark_reminders(db)
            if count:
                logger.info("Reminder worker processed %d conversations", count)
        except Exception:
            logger.exception("Reminder worker failed")


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    reminder_task = asyncio.create_task(_reminder_loop())
    poll_task = asyncio.create_task(_poll_loop())
    try:
        yield
    finally:
        reminder_task.cancel()
        poll_task.cancel()
        with suppress(asyncio.CancelledError):
            await reminder_task
        with suppress(asyncio.CancelledError):
            await poll_task


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin, "http://localhost:3000"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-Ops-Token"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/eval/conversations")
async def eval_start(body: EvalStartRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    if not settings.eval_api_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        ndr = await _client(body.tms_api_key).get_ndr(body.awb)
        conversation, opening = start_conversation(db, ndr, body.tms_api_key)
    except TmsError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "conversation_id": conversation.id,
        "messages": [{"text": opening}] if opening else [],
    }


@app.post("/api/eval/conversations/{conversation_id}/messages")
async def eval_message(
    conversation_id: str,
    body: CustomerMessageRequest,
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, str]]]:
    if not settings.eval_api_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        replies = await handle_customer_message(db, conversation_id, body.text)
    except ConversationNotFound as exc:
        raise HTTPException(status_code=404, detail="Conversation not found") from exc
    except (TmsError, RuntimeError) as exc:
        logger.exception("Conversation action failed")
        raise HTTPException(status_code=502, detail="Unable to complete conversation action") from exc
    return {"messages": [{"text": message} for message in replies]}


@app.get("/api/chat/{conversation_id}")
def get_chat(conversation_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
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
        "messages": [
            {
                "role": item.role,
                "actor": item.actor,
                "text": decrypt_sensitive_text(item.text_ciphertext) if item.text_ciphertext else item.text,
                "created_at": item.created_at.isoformat(),
            }
            for item in sorted(conversation.messages, key=lambda message: message.id)
        ],
    }


@app.post("/api/chat/{conversation_id}/messages")
async def chat_message(
    conversation_id: str,
    body: CustomerMessageRequest,
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, str]]]:
    try:
        replies = await handle_customer_message(db, conversation_id, body.text)
    except ConversationNotFound as exc:
        raise HTTPException(status_code=404, detail="Conversation not found") from exc
    except (TmsError, RuntimeError) as exc:
        logger.exception("Chat action failed")
        raise HTTPException(status_code=502, detail="Unable to complete conversation action") from exc
    return {"messages": [{"text": message} for message in replies]}


@app.get("/api/ops/shipments", dependencies=[Depends(require_ops_token)])
def list_shipments(
    status_filter: str | None = Query(default=None, alias="status"),
    reason: str | None = None,
    brand: str | None = None,
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    filters = []
    if status_filter:
        filters.append(Shipment.status == status_filter)
    if reason:
        filters.append(Shipment.reason_code == reason)
    if brand:
        filters.append(Shipment.brand == brand)
    total = db.scalar(select(func.count(Shipment.awb)).where(*filters)) or 0
    query = (
        select(Shipment)
        .options(selectinload(Shipment.conversations))
        .where(*filters)
        .order_by(Shipment.updated_at.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
    )
    shipments = db.scalars(query).unique().all()
    items = []
    for shipment in shipments:
        latest = max(shipment.conversations, key=lambda conv: conv.created_at, default=None)
        items.append({
            "awb": shipment.awb,
            "brand": shipment.brand,
            "reason_code": shipment.reason_code,
            "city": shipment.city,
            "status": shipment.status,
            "conversation_id": latest.id if latest else None,
            "conversation_status": latest.status if latest else None,
            "created_at": shipment.created_at.isoformat(),
        })
    return {
        "items": items,
        "count": len(items),
        "total": total,
        "page": page,
        "per_page": per_page,
        "total_pages": (total + per_page - 1) // per_page,
    }


@app.get("/api/ops/shipments/{awb}", dependencies=[Depends(require_ops_token)])
def get_shipment_detail(awb: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    shipment = db.scalar(
        select(Shipment)
        .options(selectinload(Shipment.conversations).selectinload(Conversation.messages),
                 selectinload(Shipment.timeline))
        .where(Shipment.awb == awb)
    )
    if shipment is None:
        raise HTTPException(status_code=404, detail="Shipment not found")
    conversations = sorted(shipment.conversations, key=lambda item: item.created_at)
    return {
        "shipment": {
            "awb": shipment.awb,
            "brand": shipment.brand,
            "reason_code": shipment.reason_code,
            "city": shipment.city,
            "status": shipment.status,
        },
        "conversations": [
            {
                "id": conversation.id,
                "status": conversation.status,
                "language": conversation.language,
                "human_takeover": conversation.human_takeover,
                "messages": [
                    {"role": message.role, "actor": message.actor, "text": message.text,
                     "created_at": message.created_at.isoformat()}
                    for message in sorted(conversation.messages, key=lambda item: item.id)
                ],
            }
            for conversation in conversations
        ],
        "timeline": [
            {"event_type": event.event_type, "detail": event.detail, "created_at": event.created_at.isoformat()}
            for event in sorted(shipment.timeline, key=lambda item: item.created_at)
        ],
    }


@app.post("/api/ops/sync", dependencies=[Depends(require_ops_token)])
async def sync_tms(db: Session = Depends(get_db)) -> dict[str, int]:
    if not settings.tms_api_key:
        raise HTTPException(status_code=503, detail="TMS_API_KEY is not configured")
    if not settings.app_encryption_key:
        raise HTTPException(status_code=503, detail="APP_ENCRYPTION_KEY is not configured")
    try:
        rows = await _client(settings.tms_api_key).list_ndrs(status="open", per_page=50)
    except TmsError as exc:
        raise HTTPException(status_code=502, detail="TMS sync failed") from exc
    new_shipments = 0
    new_conversations = 0
    for ndr in rows:
        created, started = _save_ndr(db, ndr, settings.tms_api_key)
        new_shipments += int(created)
        new_conversations += int(started)
    return {"fetched": len(rows), "new_shipments": new_shipments, "new_conversations": new_conversations}


@app.post("/api/ops/conversations/{conversation_id}/takeover", dependencies=[Depends(require_ops_token)])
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
    conversation.human_takeover = True
    conversation.status = "needs_human"
    conversation.next_reminder_at = None
    add_timeline(
        db,
        conversation.awb,
        "human.takeover",
        conversation_id=conversation.id,
        detail={"operator": body.operator},
    )
    db.commit()
    return {"status": "needs_human", "conversation_id": conversation.id}


@app.post("/api/ops/conversations/{conversation_id}/messages", dependencies=[Depends(require_ops_token)])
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


@app.get("/api/ops/metrics", dependencies=[Depends(require_ops_token)])
def get_metrics(db: Session = Depends(get_db)) -> dict[str, Any]:
    total = db.scalar(select(func.count(Conversation.id))) or 0
    contacted = total
    resolved = db.scalar(select(func.count(Conversation.id)).where(Conversation.status == "resolved")) or 0
    rescued = db.scalar(
        select(func.count(func.distinct(ActionRecord.awb))).where(
            ActionRecord.status == "completed",
            ActionRecord.action_type.in_(("reattempt", "address_update", "prepaid")),
        )
    ) or 0
    resolved_times = db.execute(
        select(Conversation.created_at, Conversation.resolved_at)
        .where(Conversation.resolved_at.is_not(None))
    ).all()
    durations = [
        max((resolved_at.replace(tzinfo=timezone.utc) - created_at.replace(tzinfo=timezone.utc)).total_seconds(), 0)
        for created_at, resolved_at in resolved_times
        if resolved_at
    ]
    median_seconds = statistics.median(durations) if durations else None
    rescued_pct = round(rescued * 100 / contacted, 1) if contacted else 0
    cost_inr = settings.ai_cost_per_conversation_inr
    return {
        "contacted": contacted,
        "resolved": resolved,
        "rescued": rescued,
        "rescued_percent": rescued_pct,
        "median_time_to_resolve_seconds": round(median_seconds) if median_seconds is not None else None,
        "reattempt_success_percent": None,
        "cost_per_rescued_inr": round(cost_inr * contacted / rescued, 2)
        if cost_inr is not None and rescued else None,
        "pending_human": db.scalar(
            select(func.count(Conversation.id)).where(Conversation.status == "needs_human")
        ) or 0,
    }


@app.get("/api/ops/config", dependencies=[Depends(require_ops_token)])
def ops_config(db: Session = Depends(get_db)) -> dict[str, Any]:
    reasons = db.scalars(select(Shipment.reason_code).distinct()).all()
    brands = db.scalars(select(Shipment.brand).distinct()).all()
    return {"reasons": sorted(filter(None, reasons)), "brands": sorted(filter(None, brands))}


@app.post("/api/webhooks/tms")
def tms_webhook(payload: dict[str, Any], db: Session = Depends(get_db)) -> dict[str, str]:
    event = payload.get("data", payload)
    if not isinstance(event, dict) or not event.get("awb"):
        raise HTTPException(status_code=400, detail="Webhook payload must contain an NDR AWB")
    api_key = settings.tms_api_key
    if not api_key or not settings.app_encryption_key:
        raise HTTPException(status_code=503, detail="TMS polling credentials are not configured")
    _save_ndr(db, event, api_key)
    return {"status": "accepted"}
