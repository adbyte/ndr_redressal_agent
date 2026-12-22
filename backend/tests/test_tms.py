import asyncio

import httpx

from app.tms import SlidingWindowLimiter, TmsClient


def test_ndr_pages_follow_next_page_without_gaps():
    client = TmsClient("test-key", "https://tms.example")
    requested = []

    async def fake_request(method, path, *, params=None, json_body=None, idempotency_key=None):
        requested.append(params["page"])
        if params["page"] == 1:
            return {"data": [{"awb": "A"}], "next_page": 2}
        return {"data": [{"awb": "B"}], "next_page": None}

    client.request = fake_request
    result = asyncio.run(client.list_ndrs())

    assert requested == [1, 2]
    assert [row["awb"] for row in result] == ["A", "B"]


def test_transient_server_error_retries_with_same_idempotency_key():
    attempts = []

    async def handler(request):
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(500, json={"error": "temporary"})
        return httpx.Response(200, json={"status": "ok"})

    async def no_wait(_):
        return None

    transport = httpx.MockTransport(handler)
    client = TmsClient(
        "test-key",
        "https://tms.example",
        transport=transport,
        sleep=no_wait,
        random_value=lambda: 0,
    )
    result = asyncio.run(client.write_action(
        "awb-1",
        "reattempt",
        {"date": "2026-12-22", "slot": "morning", "note": "confirmed"},
        idempotency_key="stable-action-key",
    ))

    assert result == {"status": "ok"}
    assert len(attempts) == 2
    assert all(request.headers["Idempotency-Key"] == "stable-action-key" for request in attempts)


def test_lost_write_response_retries_same_key_without_duplicate_action():
    accepted_actions = {}
    attempts = []

    async def handler(request):
        key = request.headers["Idempotency-Key"]
        attempts.append(key)
        if key not in accepted_actions:
            accepted_actions[key] = request.content
            raise httpx.ReadError("response lost after server accepted write", request=request)
        return httpx.Response(200, json={"status": "scheduled"})

    async def no_wait(_):
        return None

    client = TmsClient(
        "test-key",
        "https://tms.example",
        transport=httpx.MockTransport(handler),
        sleep=no_wait,
        random_value=lambda: 0,
    )
    result = asyncio.run(client.write_action(
        "awb-1",
        "reattempt",
        {"date": "2026-12-22", "slot": "morning", "note": "confirmed"},
        idempotency_key="stable-action-key",
    ))

    assert result == {"status": "scheduled"}
    assert attempts == ["stable-action-key", "stable-action-key"]
    assert len(accepted_actions) == 1


def test_ndr_page_size_is_capped_at_fifty():
    client = TmsClient("test-key", "https://tms.example")
    requested = []

    async def fake_request(method, path, *, params=None, json_body=None, idempotency_key=None):
        requested.append(params["per_page"])
        return {"data": [], "next_page": None}

    client.request = fake_request
    asyncio.run(client.list_ndrs(per_page=500))

    assert requested == [50]


def test_rate_limit_response_honors_retry_after_and_retries():
    attempts = []
    delays = []

    async def handler(request):
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={"error": "limited"})
        return httpx.Response(200, json={"data": [], "next_page": None})

    async def record_wait(seconds):
        delays.append(seconds)

    client = TmsClient(
        "test-key",
        "https://tms.example",
        transport=httpx.MockTransport(handler),
        sleep=record_wait,
    )
    result = asyncio.run(client.request("GET", "/v1/ndr", params={"status": "open"}))

    assert result == {"data": [], "next_page": None}
    assert len(attempts) == 2
    assert delays == [0.0]


def test_default_rate_limit_stays_below_sandbox_cap():
    assert SlidingWindowLimiter().limit == 24
