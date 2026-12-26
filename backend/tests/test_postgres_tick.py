"""Requires the disposable CI PostgreSQL instance, never a live tenant database."""

import asyncio
import os

import pytest
from sqlalchemy import text

from app import main, worker
from app.db import engine


@pytest.mark.skipif(os.getenv("NDR_TEST_POSTGRES") != "1", reason="disposable PostgreSQL only")
def test_postgres_tick_exclusion_and_recovery(monkeypatch):
    assert engine.url.database == "ndr_ci"
    assert engine.url.host in {"127.0.0.1", "localhost"}

    async def fake_poll(db, key, *, scheduled):
        assert scheduled
        return {"fetched": 0}

    async def scenario():
        monkeypatch.setattr(main, "_sync_ndrs", fake_poll)
        with engine.begin() as other:
            other.execute(text("SELECT pg_advisory_xact_lock(7142201)"))
            assert await worker.run_tick("test") == {"status": "busy"}
        result = await worker.run_tick("test")
        assert result["status"] == "ok"
        assert result["reminders"] == 0

    asyncio.run(scenario())
