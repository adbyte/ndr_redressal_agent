"""Persistent background worker.

Runs the three pilot loops (TMS polling, one-shot reminders and action
reconciliation). The API can run these loops in-process for local development
(``INPROCESS_WORKERS=true``), or a deployment can run this module as a dedicated
process sharing the same database and configuration:

    python -m app.worker
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress

from app import metrics, workflow
from app.config import settings
from app.db import SessionLocal
from app.workflow import mark_reminders

logger = logging.getLogger("dellivery.worker")


async def refresh_deliveries(db, client_factory=None) -> int:
    """Rotate through a small batch without consuming the whole TMS budget."""
    from sqlalchemy import select

    from app.analytics import RESCUE_ACTIONS
    from app.models import ActionRecord, Conversation, Shipment, utcnow
    from app.security import decrypt_secret
    from app.tms import TmsError

    factory = client_factory or workflow._tms_client
    latest = (
        select(ActionRecord.id)
        .where(ActionRecord.awb == Shipment.awb, ActionRecord.status == "completed")
        .order_by(ActionRecord.id.desc())
        .limit(1)
        .correlate(Shipment)
        .scalar_subquery()
    )
    batch = db.execute(
        select(Shipment, Conversation)
        .select_from(Shipment)
        .join(ActionRecord, ActionRecord.id == latest)
        .join(Conversation, Conversation.id == ActionRecord.conversation_id)
        .where(Shipment.status == "closed", ActionRecord.action_type.in_(RESCUE_ACTIONS))
        .order_by(Shipment.updated_at, Shipment.awb)
        .limit(3)
    ).all()
    delivered = 0
    for shipment, conversation in batch:
        if not conversation.tms_key_ciphertext:
            continue
        try:
            snapshot = await factory(decrypt_secret(conversation.tms_key_ciphertext)).get_shipment(
                shipment.awb
            )
        except (TmsError, RuntimeError):
            metrics.increment("delivery_lookup_errors_total")
            snapshot = {}
        data = snapshot.get("data", snapshot)
        shipment.updated_at = utcnow()
        if (
            isinstance(data, dict)
            and data.get("awb") == shipment.awb
            and str(data.get("status", "")).upper() == "DELIVERED"
        ):
            shipment.status = "delivered"
            workflow.add_timeline(
                db, shipment.awb, "delivery.verified", conversation_id=conversation.id
            )
            delivered += 1
        db.commit()
    return delivered


async def run_tick(api_key: str) -> dict:
    """Claim one batch across cron deliveries, independent of workflow commits."""
    from sqlalchemy import text

    from app.db import engine
    from app.main import _sync_ndrs

    if engine.dialect.name != "postgresql":
        raise RuntimeError("Scheduled batches require PostgreSQL")
    with engine.begin() as claim:
        if not claim.scalar(text("SELECT pg_try_advisory_xact_lock(7142201)")):
            return {"status": "busy"}
        async with asyncio.timeout(110):
            with SessionLocal() as db:
                reminders = mark_reminders(db)
                metrics.increment("reminder_sent_total", reminders)
            with SessionLocal() as db:
                actions = await workflow.reconcile_pending_actions(db)
            with SessionLocal() as db:
                poll = await _sync_ndrs(db, api_key, scheduled=True)
                await refresh_deliveries(db)
        return {"status": "ok", "reminders": reminders, "actions": actions, "poll": poll}


async def poll_loop() -> None:
    while True:
        await asyncio.sleep(max(settings.poll_interval_seconds, 60))
        if not settings.tms_api_key or not settings.app_encryption_key:
            continue
        try:
            # Imported lazily so the worker can start without booting the API
            # module graph first, while sharing the same ingestion code path.
            from app.main import _sync_ndrs

            with SessionLocal() as db:
                result = await _sync_ndrs(db, settings.tms_api_key)
                await refresh_deliveries(db)
            logger.info(
                "TMS poll completed: records=%d new_shipments=%d new_conversations=%d",
                result["fetched"],
                result["new_shipments"],
                result["new_conversations"],
            )
        except Exception:
            logger.exception("TMS polling failed; it will retry on the next interval")


async def reminder_loop() -> None:
    while True:
        await asyncio.sleep(15)
        try:
            with SessionLocal() as db:
                count = mark_reminders(db)
            if count:
                metrics.increment("reminder_sent_total", count)
                logger.info("Reminder worker processed %d conversations", count)
        except Exception:
            logger.exception("Reminder worker failed")


async def reconcile_loop() -> None:
    while True:
        await asyncio.sleep(90)
        try:
            with SessionLocal() as db:
                result = await workflow.reconcile_pending_actions(db)
            if result["checked"]:
                logger.info(
                    "Reconciliation worker checked=%d reconciled=%d",
                    result["checked"],
                    result["reconciled"],
                )
        except Exception:
            logger.exception("Reconciliation worker failed")


async def run_worker() -> None:
    tasks = [
        asyncio.create_task(poll_loop()),
        asyncio.create_task(reminder_loop()),
        asyncio.create_task(reconcile_loop()),
    ]
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError):
                await task


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logger.info(
        "Starting background worker (poll=%ss reminder_delay=%ss)",
        settings.poll_interval_seconds,
        settings.reminder_delay_seconds,
    )
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        logger.info("Background worker stopped")


if __name__ == "__main__":
    main()
