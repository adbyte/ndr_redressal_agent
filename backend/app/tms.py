import asyncio
import hashlib
import random
import time
import uuid
from collections import deque
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote

import httpx

from app import metrics


class TmsError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str = "tms_error",
    ):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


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


class _CircuitBreaker:
    def __init__(self, threshold: int = 5, cooldown_seconds: float = 30.0):
        self.threshold = threshold
        self.cooldown_seconds = cooldown_seconds
        self.failures = 0
        self.open_until = 0.0

    def allow(self) -> bool:
        return time.monotonic() >= self.open_until

    def success(self) -> None:
        self.failures = 0
        self.open_until = 0.0

    def failure(self) -> None:
        self.failures += 1
        if self.failures >= self.threshold:
            self.open_until = time.monotonic() + self.cooldown_seconds


_limiters: dict[str, SlidingWindowLimiter] = {}
_limiters_lock = asyncio.Lock()
_circuits: dict[str, _CircuitBreaker] = {}


async def _limiter_for(api_key: str, limit: int = 24) -> SlidingWindowLimiter:
    key_id = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
    async with _limiters_lock:
        if key_id not in _limiters:
            _limiters[key_id] = SlidingWindowLimiter(limit=min(max(limit, 1), 30))
        return _limiters[key_id]


def _circuit_for(api_key: str) -> _CircuitBreaker:
    key_id = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
    if key_id not in _circuits:
        _circuits[key_id] = _CircuitBreaker()
    return _circuits[key_id]


def _retry_after_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(float(value), 0.0)
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            return max((parsed - datetime.now(UTC)).total_seconds(), 0.0)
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
        rate_limit_per_minute: int = 24,
        sleep=asyncio.sleep,
        random_value=random.random,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if not api_key.strip():
            raise ValueError("TMS API key is required")
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_attempts = max(max_attempts, 1)
        self.rate_limit_per_minute = rate_limit_per_minute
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
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "X-Request-ID": str(uuid.uuid4()),
            "Accept": "application/json",
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        url = f"{self.base_url}/{path.lstrip('/')}"
        limiter = await _limiter_for(self.api_key, self.rate_limit_per_minute)
        circuit = _circuit_for(self.api_key)
        if not circuit.allow():
            metrics.increment_labeled("tms_requests_total", "circuit_open")
            raise TmsError(
                "TMS circuit breaker is open; upstream is unhealthy",
                status_code=503,
                code="circuit_open",
            )
        last_error: Exception | None = None
        endpoint_label = path.split("?")[0]

        for attempt in range(self.max_attempts):
            await limiter.acquire()
            started = time.monotonic()
            metrics.increment("tms_requests_inflight")
            try:
                async with httpx.AsyncClient(
                    timeout=self.timeout_seconds, transport=self._transport
                ) as client:
                    response = await client.request(
                        method,
                        url,
                        params=params,
                        json=json_body,
                        headers=headers,
                    )
            except httpx.TimeoutException as exc:
                last_error = exc
                circuit.failure()
                metrics.increment_labeled("tms_requests_total", "timeout")
                metrics.increment("tms_requests_errors_total")
                if attempt + 1 == self.max_attempts:
                    raise TmsError(
                        "TMS request timed out after bounded retries",
                        status_code=504,
                        code="timeout",
                    ) from exc
                metrics.increment("tms_retry_total")
                await self._sleep(self._backoff(attempt))
                continue
            except httpx.RequestError as exc:
                last_error = exc
                circuit.failure()
                metrics.increment_labeled("tms_requests_total", "transport_error")
                metrics.increment("tms_requests_errors_total")
                if attempt + 1 == self.max_attempts:
                    raise TmsError(
                        "TMS request failed after bounded retries", code="transport_error"
                    ) from exc
                metrics.increment("tms_retry_total")
                await self._sleep(self._backoff(attempt))
                continue
            finally:
                metrics.increment("tms_requests_inflight", -1)
                metrics.increment("tms_request_latency_seconds_total", time.monotonic() - started)

            if response.status_code == 429 or 500 <= response.status_code <= 599:
                circuit.failure()
                if response.status_code == 429:
                    metrics.increment("tms_rate_limit_events_total")
                    metrics.increment_labeled("tms_requests_total", f"{endpoint_label}:429")
                else:
                    metrics.increment_labeled(
                        "tms_requests_total", f"{endpoint_label}:{response.status_code}"
                    )
                if attempt + 1 == self.max_attempts:
                    code = (
                        "rate_limited" if response.status_code == 429 else "upstream_server_error"
                    )
                    raise TmsError(
                        f"TMS request failed with HTTP {response.status_code}",
                        status_code=response.status_code if response.status_code == 429 else 503,
                        code=code,
                    )
                metrics.increment("tms_retry_total")
                retry_after = _retry_after_seconds(response.headers.get("Retry-After"))
                await self._sleep(
                    retry_after
                    if response.status_code == 429 and retry_after is not None
                    else self._backoff(attempt)
                )
                continue

            if response.is_error:
                circuit.success()
                code = {
                    401: "authentication_failed",
                    403: "authentication_failed",
                    404: "not_found",
                    400: "validation_error",
                    422: "validation_error",
                }.get(response.status_code, "client_error")
                metrics.increment_labeled(
                    "tms_requests_total", f"{endpoint_label}:{response.status_code}"
                )
                raise TmsError(
                    f"TMS request failed with HTTP {response.status_code}",
                    status_code=response.status_code,
                    code=code,
                )
            circuit.success()
            metrics.increment_labeled(
                "tms_requests_total", f"{endpoint_label}:{response.status_code}"
            )
            if not response.content:
                return {}
            try:
                return response.json()
            except ValueError as exc:
                raise TmsError(
                    "TMS returned a non-JSON success response", code="invalid_response"
                ) from exc

        if last_error is not None:
            raise TmsError(
                "TMS request failed after bounded retries", code="transport_error"
            ) from last_error
        raise TmsError(
            "TMS request failed after bounded retries",
            status_code=503,
            code="upstream_server_error",
        )

    def _backoff(self, attempt: int) -> float:
        return min(0.5 * (2**attempt) + self._random_value() * 0.25, 8.0)

    async def list_ndr_page(
        self, *, status: str = "open", page: int = 1, per_page: int = 50
    ) -> tuple[list[dict[str, Any]], int | None]:
        if status not in {"open", "closed"}:
            raise ValueError("status must be open or closed")
        payload = await self.request(
            "GET",
            "/v1/ndr",
            params={"status": status, "page": page, "per_page": min(max(per_page, 1), 50)},
        )
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise TmsError("TMS NDR page did not contain a data array", code="invalid_response")
        next_page = payload.get("next_page")
        try:
            next_page = int(next_page) if next_page is not None else None
        except (TypeError, ValueError) as exc:
            raise TmsError(
                "TMS returned an invalid next_page value", code="invalid_response"
            ) from exc
        return [row for row in payload["data"] if isinstance(row, dict)], next_page

    async def list_ndrs(self, *, status: str = "open", per_page: int = 50) -> list[dict[str, Any]]:
        page: int | None = 1
        seen_pages: set[int] = set()
        records: list[dict[str, Any]] = []
        while page is not None:
            if page in seen_pages:
                raise TmsError("TMS pagination returned a repeated page", code="invalid_response")
            seen_pages.add(page)
            rows, page = await self.list_ndr_page(status=status, page=page, per_page=per_page)
            records.extend(rows)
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
        raise TmsError(
            "The requested AWB was not found in the NDR response", status_code=404, code="not_found"
        )

    async def get_shipment(self, awb: str) -> dict[str, Any]:
        payload = await self.request("GET", f"/v1/shipments/{quote(awb, safe='')}")
        if not isinstance(payload, dict):
            raise TmsError("TMS shipment response was not an object", code="invalid_response")
        return payload

    async def check_pincode(self, pincode: str) -> dict[str, Any]:
        return await self.request("GET", f"/v1/pincodes/{quote(pincode, safe='')}")

    async def create_sandbox_ndr(
        self,
        *,
        reason_code: str = "CUSTOMER_NOT_REACHABLE",
        language: str = "en",
        customer_name: str = "Demo Customer",
    ) -> dict[str, Any]:
        payload = await self.request(
            "POST",
            "/v1/sandbox/ndr",
            json_body={
                "reason_code": reason_code,
                "language": language,
                "customer_name": customer_name,
            },
        )
        if isinstance(payload, dict):
            data = payload.get("data")
            if isinstance(data, dict) and data.get("awb"):
                return data
            if payload.get("awb"):
                return payload
        raise TmsError("TMS did not return a fresh sandbox NDR", code="invalid_response")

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
        body = (
            {"mode": "prepaid"} if action == "prepaid" else {} if action == "opt_out" else payload
        )
        return await self.request(
            "POST",
            paths[action],
            json_body=body,
            idempotency_key=idempotency_key,
        )
