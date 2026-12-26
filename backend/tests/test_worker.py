import asyncio
from types import SimpleNamespace

from app import main, worker


def test_scheduled_sync_rechecks_first_page_and_advances_backlog(monkeypatch):
    requested = []
    saved = []
    state = {}

    async def fetch_page(*, page=1, per_page):
        assert per_page == 25
        requested.append(page)
        return [{"awb": f"test-{page}"}], {1: 2, 2: 3, 3: None}[page]

    def save_ndr(_db, row, _key):
        saved.append(row["awb"])
        return True, True

    monkeypatch.setattr(main, "_client", lambda _: SimpleNamespace(list_ndr_page=fetch_page))
    monkeypatch.setattr(main, "_save_ndr", save_ndr)
    monkeypatch.setattr(main, "tms_health", lambda _: {"detail": state})
    monkeypatch.setattr(main, "record_tms_success", lambda _db, *, detail: state.update(detail))

    for expected_cursor in (3, None, 3):
        result = asyncio.run(main._sync_ndrs(None, "test-key", scheduled=True))
        assert result["fetched"] == 2
        assert state["scheduled_next_page"] == expected_cursor

    assert requested == [1, 2, 1, 3, 1, 2]
    assert saved == [f"test-{page}" for page in requested]


def test_worker_exposes_all_background_loops():
    for name in ("poll_loop", "reminder_loop", "reconcile_loop", "run_worker"):
        assert callable(getattr(worker, name))


def test_lifespan_skips_loops_when_dedicated_worker_is_used(monkeypatch):
    async def unexpected():
        raise AssertionError("in-process loop should not start when INPROCESS_WORKERS=false")

    async def scenario():
        monkeypatch.setattr(main.settings, "inprocess_workers", False)
        monkeypatch.setattr(main, "poll_loop", unexpected)
        monkeypatch.setattr(main, "reminder_loop", unexpected)
        monkeypatch.setattr(main, "reconcile_loop", unexpected)
        async with main.lifespan(main.app):
            pass

    asyncio.run(scenario())


def test_lifespan_starts_and_cancels_loops_when_inprocess_enabled(monkeypatch):
    calls: list[str] = []

    async def fake_loop(name: str):
        calls.append(name)
        await asyncio.sleep(3600)

    async def scenario():
        monkeypatch.setattr(main.settings, "inprocess_workers", True)
        monkeypatch.setattr(main, "poll_loop", lambda: fake_loop("poll"))
        monkeypatch.setattr(main, "reminder_loop", lambda: fake_loop("reminder"))
        monkeypatch.setattr(main, "reconcile_loop", lambda: fake_loop("reconcile"))
        async with main.lifespan(main.app):
            await asyncio.sleep(0)

    asyncio.run(scenario())
    assert sorted(calls) == ["poll", "reconcile", "reminder"]
