import asyncio
import json
import unittest

from quart.testing.connections import WebsocketDisconnectError

from dashb.probe import lhm

# See test_auth.py: keep importing dashb.server from launching the elevated helper.
lhm._client, lhm._client_checked = None, True
from dashb import server  # noqa: E402
from dashb.server_constants import DEFAULT_MAX_CLIENTS, MAX_CLIENTS_LIMIT  # noqa: E402


class ClientLimitTests(unittest.TestCase):
    def tearDown(self):
        server.configure_max_clients(None)
        server.active_client_ids.clear()

    def test_configured_value(self):
        server.configure_max_clients("12")
        self.assertEqual(server.max_clients, 12)

    def test_missing_or_invalid_value_uses_default(self):
        for value in (None, "", "abc", "0", "-1", str(MAX_CLIENTS_LIMIT + 1)):
            with self.subTest(value=value):
                server.configure_max_clients("12")
                server.configure_max_clients(value)
                self.assertEqual(server.max_clients, DEFAULT_MAX_CLIENTS)

    def test_client_over_the_limit_is_told_why_and_closed(self):
        server.configure_max_clients("1")

        async def scenario():
            client = server.app.test_client()
            async with client.websocket("/ws") as first:
                await first.send(json.dumps({"type": "hello", "api_version": 1}))
                self.assertEqual(json.loads(await first.receive())["type"], "welcome")
                async with client.websocket("/ws") as second:
                    refused = json.loads(await second.receive())
                    with self.assertRaises(WebsocketDisconnectError) as closed:
                        await second.receive()
            return refused, closed.exception.args[0]

        refused, code = asyncio.run(asyncio.wait_for(scenario(), 10))
        self.assertEqual(refused["type"], "refused")
        self.assertEqual(refused["code"], "too_many_clients")
        self.assertIn("limit: 1", refused["message"])
        self.assertEqual(code, 1013)


class HelloTests(unittest.TestCase):
    def tearDown(self):
        server.active_client_ids.clear()

    def exchange(self, *messages, replies):
        async def scenario():
            async with server.app.test_client().websocket("/ws") as ws:
                for message in messages:
                    await ws.send(json.dumps(message))
                return [json.loads(await ws.receive()) for _ in range(replies)]

        return asyncio.run(asyncio.wait_for(scenario(), 10))

    def test_unsupported_api_version_is_refused(self):
        for hello in ({"type": "hello", "api_version": 99}, {"type": "hello"}):
            with self.subTest(hello=hello):
                (reply,) = self.exchange(hello, replies=1)
                self.assertEqual(reply["type"], "refused")
                self.assertEqual(reply["code"], "unsupported_api")

    def test_hello_must_come_first(self):
        early, bad, welcome, info = self.exchange(
            {"type": "ping", "id": "p"}, [1], {"type": "hello", "api_version": 1}, replies=4
        )
        self.assertEqual((early["code"], early["id"]), ("hello_required", "p"))
        self.assertEqual(bad["code"], "invalid_json")
        self.assertEqual(welcome["api_version"], 1)
        self.assertIn("unavailable", info)


if __name__ == "__main__":
    unittest.main()
