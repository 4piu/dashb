"""Shared probe provider types and metric naming helpers."""

import re
from typing import Any, Protocol

MetricMeta = dict[str, Any]
MetricMap = dict[str, MetricMeta]


class ProbeProvider(Protocol):
    # Every metric the module defines, whether or not this machine has it.
    # Per-device variants are left out.
    METRICS: MetricMap

    def get_supported_metrics(self) -> MetricMap:
        ...

    def supports_metric(self, metric: str) -> bool:
        ...

    def unavailable_reason(self, metric: str) -> str:
        """Why a metric in METRICS is missing from get_supported_metrics():
        no_device, needs_helper, unsupported_os or not_reported."""
        ...

    def collect_metric(self, metric: str) -> Any:
        ...


# <component>[<device>].<quantity>. Device ids are opaque (Windows interface names
# contain spaces, and may contain brackets), so match the last "]." greedily.
_METRIC_PATTERN = re.compile(r"([a-z]+)(?:\[(.*)\])?\.([a-z0-9_.]+)", re.DOTALL)


def device_metric(component: str, device: str | int, quantity: str) -> str:
    return f"{component}[{device}].{quantity}"


def split_metric(metric: str) -> tuple[str, str | None, str]:
    """Split a metric name into (component, device or None, quantity)."""
    match = _METRIC_PATTERN.fullmatch(metric)
    if not match:
        raise KeyError(metric)
    return match[1], match[2], match[3]
