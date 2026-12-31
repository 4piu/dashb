"""Shared probe scheduler for metrics.

Keeps one sampler per metric and fan-outs to subscribed clients.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

from dashb.probe import MetricCatalog
from dashb.server_constants import MIN_INTERVAL_MS, MAX_INTERVAL_MS

logger = logging.getLogger(__name__)

# Hands a sample to a client. Must not wait for the network: samplers are shared, so one
# slow client would hold up the others.
SendFn = Callable[[Dict[str, Any]], None]


@dataclass
class Subscriber:
    client_id: str
    send: SendFn
    interval_ms: int


@dataclass
class ProbeTask:
    metric: str
    catalog: MetricCatalog
    unit: Optional[str]
    subscribers: Dict[str, Subscriber] = field(default_factory=dict)
    interval_ms: int = MAX_INTERVAL_MS
    task: Optional[asyncio.Task] = None
    stopped: bool = False
    # Cuts the current sleep short, so someone who asks for a metric often doesn't
    # first wait out an interval of up to a minute set by someone else.
    wake: asyncio.Event = field(default_factory=asyncio.Event)

    async def _run(self):
        while not self.stopped and self.subscribers:
            self.wake.clear()
            started = time.time()
            try:
                value = await self.catalog.collect(self.metric)
            except asyncio.CancelledError:
                raise
            except Exception:
                # Previously an exception here silently ended this task, leaving
                # every subscriber of the metric with a stream that never updates.
                logger.exception(f"Collecting {self.metric} failed")
                value = None
            ts_ms = int(time.time() * 1000)
            payload = {
                "type": "sample",
                "ts_ms": ts_ms,
                "values": [
                    {
                        "metric": self.metric,
                        "value": value,
                        "unit": self.unit,
                    }
                ],
            }
            for subscriber in list(self.subscribers.values()):
                subscriber.send(payload)

            elapsed = (time.time() - started) * 1000
            sleep_ms = max(0, self.interval_ms - int(elapsed))
            try:
                await asyncio.wait_for(self.wake.wait(), sleep_ms / 1000)
            except TimeoutError:
                pass

    def update_interval(self):
        if not self.subscribers:
            self.interval_ms = MAX_INTERVAL_MS
            return
        self.interval_ms = max(
            MIN_INTERVAL_MS, min(sub.interval_ms for sub in self.subscribers.values())
        )

    def ensure_running(self):
        if self.task and not self.task.done():
            return
        self.stopped = False
        self.task = asyncio.create_task(self._run())

    def stop(self):
        self.stopped = True
        if self.task:
            self.task.cancel()


class ProbeRegistry:
    def __init__(self, catalog: MetricCatalog):
        self.catalog = catalog
        self.tasks: Dict[str, ProbeTask] = {}

    def subscribe(
        self,
        metric: str,
        interval_ms: int,
        client_id: str,
        send: SendFn,
    ):
        meta = self.catalog.meta(metric)
        task = self.tasks.get(metric)
        if not task:
            task = ProbeTask(
                metric=metric,
                catalog=self.catalog,
                unit=meta.get("unit"),
            )
            self.tasks[metric] = task
        is_new = client_id not in task.subscribers
        task.subscribers[client_id] = Subscriber(
            client_id=client_id, send=send, interval_ms=interval_ms
        )
        previous_interval = task.interval_ms
        task.update_interval()
        if is_new or task.interval_ms < previous_interval:
            task.wake.set()
        task.ensure_running()

    def unsubscribe_client(self, client_id: str):
        dead_keys = []
        for key, task in self.tasks.items():
            if client_id in task.subscribers:
                del task.subscribers[client_id]
                task.update_interval()
            if not task.subscribers:
                task.stop()
                dead_keys.append(key)
        for key in dead_keys:
            self.tasks.pop(key, None)

    def unsubscribe(self, metric: str, client_id: str):
        task = self.tasks.get(metric)
        if not task:
            return
        if client_id in task.subscribers:
            del task.subscribers[client_id]
            task.update_interval()
        if not task.subscribers:
            task.stop()
            self.tasks.pop(metric, None)

    def shutdown(self):
        for task in self.tasks.values():
            task.stop()
        self.tasks.clear()
