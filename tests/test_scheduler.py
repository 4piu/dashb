import asyncio
import time
import unittest

from dashb.probe import MetricCatalog
from dashb.scheduler import ProbeRegistry


class FakeCatalog(MetricCatalog):
    async def collect(self, metric):
        return 1


class SharedSamplingTests(unittest.TestCase):
    def test_new_or_faster_subscriber_does_not_wait_out_a_slow_interval(self):
        async def scenario():
            registry = ProbeRegistry(FakeCatalog({"m": {"unit": "%"}}))
            received = {"slow": 0, "fast": 0}

            def subscribe(client, interval_ms):
                async def send(_message):
                    received[client] += 1

                registry.subscribe("m", interval_ms, client, send)

            subscribe("slow", 60_000)
            await asyncio.sleep(0.1)
            self.assertEqual(received["slow"], 1)

            subscribe("fast", 60_000)  # new client: gets a value right away
            await asyncio.sleep(0.1)
            self.assertEqual(received["fast"], 1)

            subscribe("fast", 200)  # same client, now faster
            started = time.monotonic()
            while received["fast"] < 4 and time.monotonic() - started < 3:
                await asyncio.sleep(0.02)
            self.assertGreaterEqual(received["fast"], 4)
            self.assertGreater(time.monotonic() - started, 0.3)  # but not a busy loop

            registry.shutdown()

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
