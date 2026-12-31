from typing import Any

import psutil

from dashb.probe.types import MetricMap

# metric -> (psutil reader, field, unit)
_SOURCES = {
    "memory.used": (psutil.virtual_memory, "used", "bytes"),
    "memory.available": (psutil.virtual_memory, "available", "bytes"),
    "memory.total": (psutil.virtual_memory, "total", "bytes"),
    "memory.utilization": (psutil.virtual_memory, "percent", "%"),
    "swap.used": (psutil.swap_memory, "used", "bytes"),
    "swap.total": (psutil.swap_memory, "total", "bytes"),
    "swap.utilization": (psutil.swap_memory, "percent", "%"),
}
METRICS: MetricMap = {name: {"unit": unit} for name, (_, _, unit) in _SOURCES.items()}


def get_supported_metrics() -> MetricMap:
    return METRICS.copy()


def supports_metric(metric: str) -> bool:
    return metric in METRICS


def unavailable_reason(metric: str) -> str:
    return "not_reported"


def collect_metric(metric: str) -> Any:
    read, field, _unit = _SOURCES[metric]
    return getattr(read(), field)
