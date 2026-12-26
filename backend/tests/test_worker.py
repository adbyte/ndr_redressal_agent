import asyncio

from app import main, worker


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
