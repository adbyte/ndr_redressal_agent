"""Small in-process metrics registry for operational visibility.

These counters are intentionally dependency-free. They expose runtime TMS
behaviour in the integration health view and can be replaced by Prometheus or
OpenTelemetry exporters without changing workflow code.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from typing import Any

_lock = threading.Lock()
_counters: dict[str, float] = defaultdict(float)
_labeled: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))


def increment(name: str, value: float = 1.0) -> None:
    with _lock:
        _counters[name] += value


def increment_labeled(name: str, label: str, value: float = 1.0) -> None:
    with _lock:
        _labeled[name][label] += value


def snapshot() -> dict[str, Any]:
    with _lock:
        return {
            "counters": {key: round(value, 4) for key, value in sorted(_counters.items())},
            "labeled": {
                key: {label: round(value, 4) for label, value in sorted(values.items())}
                for key, values in sorted(_labeled.items())
            },
        }


def reset() -> None:
    with _lock:
        _counters.clear()
        _labeled.clear()
