import asyncio
import json
import unittest
from unittest.mock import patch

from dashb.probe import MetricCatalog, lhm

# See test_auth.py: never launch the elevated helper from a test.
lhm._client, lhm._client_checked = None, True
from dashb import server  # noqa: E402
from dashb.scheduler import ProbeRegistry  # noqa: E402


class FakeSocket:
    """A client connection. While `frozen`, sending to it never finishes."""

    def __init__(self):
        self.incoming: asyncio.Queue[str] = asyncio.Queue()
        self.sent: list[dict] = []
        self.frozen = False

    async def receive(self):
        return await self.incoming.get()

    async def send(self, text):
        if self.frozen:
            await asyncio.Event().wait()
        self.sent.append(json.loads(text))

    def ask(self, **message):
        self.incoming.put_nowait(json.dumps(message))

    def types(self):
        return [message["type"] for message in self.sent]


class SlowCatalog(MetricCatalog):
    async def collect(self, metric):
        if metric == "slow":
            await asyncio.sleep(0.5)
        return 1


class SlowClientTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        catalog = SlowCatalog({"m": {"unit": "%"}, "slow": {"unit": "%"}})
        for name, value in (
            ("metric_catalog", catalog),
            ("probe_registry", ProbeRegistry(catalog)),
            ("active_client_ids", set()),
            ("SEND_TIMEOUT_S", 0.8),
        ):
            patcher = patch.object(server, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def connect(self):
        socket = FakeSocket()

        class Proxy:
            _get_current_object = staticmethod(lambda: socket)

        with patch.object(server, "websocket", Proxy):
            session = server.WebSocketSession()
        task = asyncio.create_task(session.run())
        self.addAsyncCleanup(asyncio.wait, [task])
        self.addCleanup(task.cancel)
        socket.ask(type="hello", api_version=1)
        return socket, task

    async def test_frozen_client_does_not_hold_up_others_and_is_dropped(self):
        (healthy, _), (frozen, frozen_task) = self.connect(), self.connect()
        for socket in (healthy, frozen):
            socket.ask(type="subscribe", subscriptions=[{"metric": "m", "interval_ms": 200}])
        await asyncio.sleep(0.1)
        frozen.frozen = True
        before = healthy.types().count("sample")
        await asyncio.sleep(0.7)
        self.assertGreaterEqual(healthy.types().count("sample") - before, 3)
        self.assertEqual(len(server.active_client_ids), 2)
        await asyncio.wait_for(asyncio.wait([frozen_task]), 2)
        self.assertEqual(len(server.active_client_ids), 1)

    async def test_pings_are_answered_during_a_slow_query(self):
        socket, _ = self.connect()
        socket.ask(type="query", id="q", metrics=["slow"])
        socket.ask(type="ping", id="p")
        await asyncio.sleep(0.2)
        self.assertEqual(socket.types()[-1], "pong")
        await asyncio.sleep(0.5)
        self.assertEqual(socket.sent[-1]["values"][0]["value"], 1)

    async def test_nonsense_does_not_end_the_session(self):
        socket, task = self.connect()
        socket.ask(type="subscribe", subscriptions=[None, 5, {"metric": ["x"]}])
        socket.ask(type="subscribe", subscriptions=[{"metric": "m", "interval_ms": float("nan")}])
        socket.ask(type="unsubscribe", metrics=[["x"], None])
        socket.ask(type="query", metrics=[None, {}])
        await asyncio.sleep(0.1)
        self.assertFalse(task.done())
        self.assertIn("query_result", socket.types())


if __name__ == "__main__":
    unittest.main()
