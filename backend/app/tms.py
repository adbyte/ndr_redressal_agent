import asyncio
import hashlib
import random
import time
from collections import deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote

import httpx


class TmsError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class SlidingWindowLimiter:
    def __init__(self, limit: int = 24, period_seconds: float = 60.0):
        self.limit = limit
        self.period_seconds = period_seconds
        self._timestamps: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        while True:
            async with self._lock:
                now = time.monotonic()
                while self._timestamps and now - self._timestamps[0] >= self.period_seconds:
                    self._timestamps.popleft()
                if len(self._timestamps) < self.limit:
                    self._timestamps.append(now)
                    return
                wait_seconds = self.period_seconds - (now - self._timestamps[0])
            await asyncio.sleep(max(wait_seconds, 0.01))


_limiters: dict[str, SlidingWindowLimiter] = {}
_limiters_lock = asyncio.Lock()


async def _limiter_for(api_key: str) -> SlidingWindowLimiter:
    key_id = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
    async with _limiters_lock:
        if key_id not in _limiters:
            _limiters[key_id] = SlidingWindowLimiter()
        return _limiters[key_id]


def _retry_after_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(float(value), 0.0)
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return max((parsed - datetime.now(timezone.utc)).total_seconds(), 0.0)
        except (TypeError, ValueError, OverflowError):
            return None


class TmsClient:
    def __init__(
        self,
        api_key: str,
        base_url: str,
        *,
        timeout_seconds: float = 20.0,
        max_attempts: int = 4,
        sleep=asyncio.sleep,
        random_value=random.random,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if not api_key.strip():
            raise ValueError("TMS API key is required")
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_attempts = max_attempts
        self._sleep = sleep
        self._random_value = random_value
        self._transport = transport

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> Any:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        url = f"{self.base_url}/{path.lstrip('/')}"
        limiter = await _limiter_for(self.api_key)
        last_error: Exception | None = None

        for attempt in range(self.max_attempts):
            await limiter.acquire()
            try:
                async with httpx.AsyncClient(timeout=self.timeout_seconds, transport=self._transport) as client:
                    response = await client.request(
                        method,
                        url,
                        params=params,
                        json=json_body,
                        headers=headers,
                    )
            except httpx.RequestError as exc:
                last_error = exc
                if attempt + 1 == self.max_attempts:
                    break
                await self._sleep(self._backoff(attempt))
                continue

            if response.status_code == 429 or 500 <= response.status_code <= 599:
                if attempt + 1 == self.max_attempts:
                    break
                retry_after = _retry_after_seconds(response.headers.get("Retry-After"))
                await self._sleep(retry_after if response.status_code == 429 and retry_after is not None
                                  else self._backoff(attempt))
                continue

            if response.is_error:
                raise TmsError(
                    f"TMS request failed with HTTP {response.status_code}",
                    status_code=response.status_code,
                )
            if not response.content:
                return {}
            try:
                return response.json()
            except ValueError as exc:
                raise TmsError("TMS returned a non-JSON success response") from exc

        if last_error is not None:
            raise TmsError("TMS request failed after bounded retries") from last_error
        raise TmsError("TMS request failed after bounded retries", status_code=503)

    def _backoff(self, attempt: int) -> float:
        return min(0.5 * (2**attempt) + self._random_value() * 0.25, 8.0)

    async def list_ndrs(self, *, status: str = "open", per_page: int = 50) -> list[dict[str, Any]]:
        if status not in {"open", "closed"}:
            raise ValueError("status must be open or closed")
        page = 1
        seen_pages: set[int] = set()
        records: list[dict[str, Any]] = []
        while page is not None:
            if page in seen_pages:
                raise TmsError("TMS pagination returned a repeated page")
            seen_pages.add(page)
            payload = await self.request(
                "GET",
                "/v1/ndr",
                params={"status": status, "page": page, "per_page": min(max(per_page, 1), 50)},
            )
            if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
                raise TmsError("TMS NDR page did not contain a data array")
            records.extend(row for row in payload["data"] if isinstance(row, dict))
            next_page = payload.get("next_page")
            if next_page is None:
                break
            try:
                page = int(next_page)
            except (TypeError, ValueError) as exc:
                raise TmsError("TMS returned an invalid next_page value") from exc
        return records

    async def get_ndr(self, awb: str) -> dict[str, Any]:
        payload = await self.request("GET", "/v1/ndr", params={"awb": awb})
        if isinstance(payload, dict):
            data = payload.get("data")
            if isinstance(data, list):
                match = next((row for row in data if row.get("awb") == awb), None)
                if match:
                    return match
            if payload.get("awb") == awb:
                return payload
        raise TmsError("The requested AWB was not found in the NDR response", status_code=404)

    async def get_shipment(self, awb: str) -> dict[str, Any]:
        payload = await self.request("GET", f"/v1/shipments/{quote(awb, safe='')}")
        if not isinstance(payload, dict):
            raise TmsError("TMS shipment response was not an object")
        return payload

    async def check_pincode(self, pincode: str) -> dict[str, Any]:
        return await self.request("GET", f"/v1/pincodes/{quote(pincode, safe='')}")

    async def write_action(
        self,
        awb: str,
        action: str,
        payload: dict[str, Any],
        *,
        idempotency_key: str,
    ) -> Any:
        paths = {
            "reattempt": f"/v1/shipments/{quote(awb, safe='')}/reattempt",
            "address_update": f"/v1/shipments/{quote(awb, safe='')}/address",
            "prepaid": f"/v1/shipments/{quote(awb, safe='')}/payment-mode",
            "rto": f"/v1/shipments/{quote(awb, safe='')}/rto",
            "opt_out": f"/v1/shipments/{quote(awb, safe='')}/opt-out",
        }
        if action not in paths:
            raise ValueError(f"Unsupported TMS action: {action}")
        body = {"mode": "prepaid"} if action == "prepaid" else {} if action == "opt_out" else payload
        return await self.request(
            "POST",
            paths[action],
            json_body=body,
            idempotency_key=idempotency_key,
        )
