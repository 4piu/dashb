"""Network probe helpers."""

import time
from typing import Any, Dict, Optional

import psutil

from dashb.probe.types import MetricMap, device_metric, split_metric

NETWORK_FIELDS = ("send_rate", "receive_rate")
RATE_META = {"unit": "bytes/s"}
METRICS: MetricMap = {
    "network.devices": {"unit": "list"},
    **{f"network.{field}": RATE_META for field in NETWORK_FIELDS},
}


class NetworkDelta:
    """Per-interface and total send/receive rates.

    Every interface is computed from the same pair of snapshots so subscribing to
    several interfaces (or the total plus one interface) doesn't reset each other's
    baseline.
    """

    CACHE_WINDOW_S = 0.1

    def __init__(self):
        self.last_ts: Optional[float] = None
        self.last_counters: Dict[str, Any] = {}
        self.cached_ts: Optional[float] = None
        self.cached_deltas: Dict[Optional[str], Dict[str, float]] = {}

    def bytes_per_second(self, iface: Optional[str] = None) -> Dict[str, float]:
        now = time.time()
        if self.cached_ts is not None and (now - self.cached_ts) < self.CACHE_WINDOW_S:
            return self.cached_deltas.get(iface, _zero_rate())

        counters = psutil.net_io_counters(pernic=True)
        if self.last_ts is None:
            deltas: Dict[Optional[str], Dict[str, float]] = {
                None: _zero_rate(),
                **{name: _zero_rate() for name in counters},
            }
        else:
            elapsed = now - self.last_ts
            if elapsed <= 0:
                return self.cached_deltas.get(iface, _zero_rate())
            deltas = {
                name: _counter_rate(current, self.last_counters.get(name), elapsed)
                for name, current in counters.items()
            }
            deltas[None] = {
                field: sum(rate[field] for rate in deltas.values())
                for field in NETWORK_FIELDS
            }

        self.last_ts = now
        self.last_counters = counters
        self.cached_ts = now
        self.cached_deltas = deltas
        return deltas.get(iface, _zero_rate())


def _zero_rate() -> Dict[str, float]:
    return {"send_rate": 0.0, "receive_rate": 0.0}


def _counter_rate(current: Any, previous: Any, elapsed: float) -> Dict[str, float]:
    if not current or not previous:
        return _zero_rate()
    # Counters reset when an adapter is disabled/re-enabled; clamp rather than
    # report a huge negative rate.
    return {
        "send_rate": max(0.0, (current.bytes_sent - previous.bytes_sent) / elapsed),
        "receive_rate": max(0.0, (current.bytes_recv - previous.bytes_recv) / elapsed),
    }


_delta = NetworkDelta()


def get_network_bytes_per_second(iface: Optional[str] = None) -> Dict[str, float]:
    """Return bytes sent/recv per second, optionally for a specific interface."""
    return _delta.bytes_per_second(iface)


def get_supported_metrics() -> MetricMap:
    metrics = METRICS.copy()
    for device in _network_devices():
        for field in NETWORK_FIELDS:
            metrics[device_metric("network", device["id"], field)] = RATE_META
    return metrics


def supports_metric(metric: str) -> bool:
    return metric.startswith(("network.", "network["))


def unavailable_reason(metric: str) -> str:
    return "not_reported"


def _network_devices() -> list[dict[str, str]]:
    return [
        {"id": name, "name": name} for name in psutil.net_io_counters(pernic=True)
    ]


def collect_metric(metric: str) -> Any:
    if metric == "network.devices":
        return _network_devices()
    _component, device, field = split_metric(metric)
    return get_network_bytes_per_second(device)[field]


__all__ = [
    "collect_metric",
    "get_network_bytes_per_second",
    "get_supported_metrics",
    "supports_metric",
]
