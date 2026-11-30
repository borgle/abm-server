"""Dependency-free Prometheus text metrics.

The exporter intentionally avoids a client library so the single-edition
deployment keeps zero extra dependencies. Counters, gauges and simple
sum/count histograms cover gateway connections, leases, MCP tool calls,
render latency and token usage.
"""

from __future__ import annotations

import ipaddress
import threading
from collections import defaultdict
from typing import Any

MetricKey = tuple[str, tuple[tuple[str, str], ...]]


def _key(name: str, labels: dict[str, str] | None) -> MetricKey:
    return name, tuple(sorted((str(k), str(v)) for k, v in (labels or {}).items()))


def _escape_value(value: str) -> str:
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace('"', '\\"')
    )


def _fmt_labels(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    body = ",".join(
        f'{key}="{_escape_value(value)}"' for key, value in labels
    )
    return "{" + body + "}"


class MetricsRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[MetricKey, float] = defaultdict(float)
        self._gauges: dict[MetricKey, float] = {}
        self._observations: dict[MetricKey, tuple[float, int]] = defaultdict(lambda: (0.0, 0))

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._gauges.clear()
            self._observations.clear()

    def inc(self, name: str, value: float = 1, labels: dict[str, str] | None = None) -> None:
        with self._lock:
            self._counters[_key(name, labels)] += value

    def set_gauge(self, name: str, value: float, labels: dict[str, str] | None = None) -> None:
        with self._lock:
            self._gauges[_key(name, labels)] = value

    def observe(self, name: str, value: float, labels: dict[str, str] | None = None) -> None:
        key = _key(name, labels)
        with self._lock:
            total, count = self._observations[key]
            self._observations[key] = (total + value, count + 1)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "counters": {
                    f"{name}{_fmt_labels(labels)}": value
                    for (name, labels), value in self._counters.items()
                },
                "gauges": {
                    f"{name}{_fmt_labels(labels)}": value
                    for (name, labels), value in self._gauges.items()
                },
            }

    def render(self) -> str:
        lines: list[str] = []
        with self._lock:
            counters = dict(self._counters)
            gauges = dict(self._gauges)
            observations = dict(self._observations)
        for (name, labels), value in sorted(counters.items()):
            lines.append(f"{name}_total{_fmt_labels(labels)} {value:g}")
        for (name, labels), value in sorted(gauges.items()):
            lines.append(f"{name}{_fmt_labels(labels)} {value:g}")
        for (name, labels), (total, count) in sorted(observations.items()):
            if count:
                lines.append(f"{name}_seconds_sum{_fmt_labels(labels)} {total:.6f}")
                lines.append(f"{name}_seconds_count{_fmt_labels(labels)} {count}")
        return "\n".join(lines) + ("\n" if lines else "")


METRICS = MetricsRegistry()


def metrics_host_allowed(host: str | None) -> bool:
    """Loopback, private and local test-client hosts may scrape metrics."""

    candidate = (host or "").strip().strip("[]").lower()
    if not candidate:
        return False
    if candidate in {"localhost", "testclient"}:
        return True
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError:
        return False
    if address.is_loopback or address.is_private or address.is_link_local:
        return True
    mapped = getattr(address, "ipv4_mapped", None)
    return bool(mapped and (mapped.is_loopback or mapped.is_private))


def metrics_payload() -> str:
    return METRICS.render()


def snapshot() -> dict[str, Any]:
    return METRICS.snapshot()
