import asyncio
import json

import httpx
import pytest

from app.tms import SlidingWindowLimiter, TmsClient, TmsError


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
    result = asyncio.run(
        client.write_action(
            "awb-1",
            "reattempt",
            {"date": "2026-12-22", "slot": "morning", "note": "confirmed"},
            idempotency_key="stable-action-key",
        )
    )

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
    result = asyncio.run(
        client.write_action(
            "awb-1",
            "reattempt",
            {"date": "2026-12-22", "slot": "morning", "note": "confirmed"},
            idempotency_key="stable-action-key",
        )
    )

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


def test_exhausted_server_errors_surface_bounded_failure():
    attempts = []

    async def handler(request):
        attempts.append(request)
        return httpx.Response(503, json={"error": "down"})

    async def no_wait(_):
        return None

    client = TmsClient(
        "retry-exhausted-key",
        "https://tms.example",
        max_attempts=3,
        transport=httpx.MockTransport(handler),
        sleep=no_wait,
        random_value=lambda: 0,
    )
    with pytest.raises(TmsError) as caught:
        asyncio.run(client.request("GET", "/v1/ndr", params={"status": "open"}))
    assert len(attempts) == 3
    assert caught.value.code == "upstream_server_error"
    assert caught.value.status_code == 503


def test_exhausted_rate_limit_surfaces_429_and_retries_bounded():
    attempts = []

    async def handler(request):
        attempts.append(request)
        return httpx.Response(429, headers={"Retry-After": "0"}, json={"error": "limited"})

    delays = []

    async def record_wait(seconds):
        delays.append(seconds)

    client = TmsClient(
        "rate-exhausted-key",
        "https://tms.example",
        max_attempts=2,
        transport=httpx.MockTransport(handler),
        sleep=record_wait,
        random_value=lambda: 0,
    )
    with pytest.raises(TmsError) as caught:
        asyncio.run(client.request("GET", "/v1/ndr", params={"status": "open"}))
    assert len(attempts) == 2
    assert delays == [0.0]
    assert caught.value.code == "rate_limited"
    assert caught.value.status_code == 429


def test_unknown_awb_lookup_maps_to_not_found():
    async def handler(request):
        assert request.url.path == "/v1/ndr"
        assert request.url.params["awb"] == "MISSING-AWB"
        return httpx.Response(200, json={"data": []})

    client = TmsClient(
        "lookup-missing-key",
        "https://tms.example",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(TmsError) as caught:
        asyncio.run(client.get_ndr("MISSING-AWB"))
    assert caught.value.code == "not_found"
    assert caught.value.status_code == 404


def test_each_write_endpoint_uses_expected_path_and_body_shape():
    seen = []

    async def handler(request):
        seen.append(
            (
                request.method,
                request.url.raw_path.decode("ascii").split("?")[0],
                json.loads(request.content or b"{}"),
                request.headers.get("Idempotency-Key"),
            )
        )
        return httpx.Response(200, json={"ok": True})

    client = TmsClient(
        "write-paths-key",
        "https://tms.example",
        transport=httpx.MockTransport(handler),
    )

    async def run():
        await client.write_action(
            "AWB/1",
            "reattempt",
            {"date": "2026-12-23", "slot": "morning", "note": "ok"},
            idempotency_key="k1",
        )
        await client.write_action(
            "AWB1",
            "address_update",
            {"line1": "L", "landmark": "M", "city": "Pune", "pincode": "411001"},
            idempotency_key="k2",
        )
        await client.write_action("AWB1", "prepaid", {"ignored": True}, idempotency_key="k3")
        await client.write_action("AWB1", "rto", {"reason": "refused"}, idempotency_key="k4")
        await client.write_action("AWB1", "opt_out", {}, idempotency_key="k5")

    asyncio.run(run())
    by_key = {item[3]: item for item in seen}
    assert seen[0][1] == "/v1/shipments/AWB%2F1/reattempt"
    assert by_key["k1"][2]["slot"] == "morning"
    assert by_key["k2"][1] == "/v1/shipments/AWB1/address"
    assert by_key["k2"][2]["pincode"] == "411001"
    assert by_key["k3"][1] == "/v1/shipments/AWB1/payment-mode"
    assert by_key["k3"][2] == {"mode": "prepaid"}
    assert by_key["k4"][1] == "/v1/shipments/AWB1/rto"
    assert by_key["k4"][2] == {"reason": "refused"}
    assert by_key["k5"][1] == "/v1/shipments/AWB1/opt-out"
    assert by_key["k5"][2] == {}


def test_repeated_pagination_page_is_rejected():
    client = TmsClient("pagination-loop-key", "https://tms.example")

    async def fake_request(method, path, *, params=None, json_body=None, idempotency_key=None):
        return {"data": [{"awb": "A"}], "next_page": 1}

    client.request = fake_request
    with pytest.raises(TmsError) as caught:
        asyncio.run(client.list_ndrs())
    assert caught.value.code == "invalid_response"
