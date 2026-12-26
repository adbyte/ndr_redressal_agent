"""Disposable, isolated practice conversations. No courier credentials or shared database."""

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base


class PracticeCourier:
    async def check_pincode(self, pincode: str) -> dict:
        return {
            "serviceable": len(pincode) == 6
            and pincode.isdigit()
            and pincode not in {"999999", "000000"}
        }

    async def write_action(
        self, awb: str, action: str, payload: dict, *, idempotency_key: str
    ) -> dict:
        if not awb.startswith("PRACTICE-"):
            raise ValueError("Invalid practice shipment")
        return {"simulated": True, "action": action}


@dataclass
class Room:
    engine: Engine
    touched: float = field(default_factory=time.monotonic)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def session(self) -> Session:
        return Session(
            self.engine, expire_on_commit=False, autoflush=False, info={"practice": True}
        )


rooms: dict[str, Room] = {}


def room(key: str) -> Room:
    current = rooms.get(key)
    if current is None or time.monotonic() - current.touched > 3600:
        raise HTTPException(410, "Practice chat expired. Start another in Demo Lab.")
    current.touched = time.monotonic()
    return current


def create(reason: str, language: str) -> dict[str, Any]:
    from app.workflow import start_conversation

    for key in list(rooms):
        if time.monotonic() - rooms[key].touched > 3600 and not rooms[key].lock.locked():
            rooms.pop(key).engine.dispose()
    if len(rooms) >= 24:
        idle = [key for key, r in rooms.items() if not r.lock.locked()]
        if not idle:
            raise HTTPException(503, "Practice capacity reached")
        rooms.pop(min(idle, key=lambda k: rooms[k].touched)).engine.dispose()
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    practice = Room(engine)
    awb = "PRACTICE-" + uuid.uuid4().hex[:10]
    with practice.session() as db:
        conv, opening = start_conversation(
            db,
            {
                "awb": awb,
                "ndr_id": awb,
                "brand": "Practice Store",
                "items": [{"name": "Cotton Kurta", "qty": 1}],
                "reason_code": reason,
                "customer": {"preferred_language": language},
                "address": {"city": "Pune"},
            },
            "practice-only",
        )
        key = "practice-" + conv.id
        rooms[key] = practice
        return {"channel": "practice", "chat_url": "/chat/" + key, "initial_message": opening}
