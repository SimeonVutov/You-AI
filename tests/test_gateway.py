import asyncio
import http.client
import json
import tempfile
import unittest

from support import profile
from test_worker import fixture_models

from youai.config import build
from youai.gateway import Gateway
from youai.webchat import Chat
from youai.worker import Worker


class WebSession:
    async def start(self, directory):
        self.models = fixture_models(directory)
        self.worker = Worker(timeout=5)
        self.chat = Chat(build(profile(), self.models), self.worker)
        self.gateway = Gateway(self.chat)
        self.server = await asyncio.start_server(self.gateway.handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        await self.worker.ensure(self.chat.base)

    async def close(self):
        self.server.close()
        await self.server.wait_closed()
        await self.gateway.shutdown()
        await self.worker.stop()


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.web = WebSession()
        self.addAsyncCleanup(self.web.close)
        await self.web.start(directory.name)

    async def request(self, path="/v1/chat/completions", data=None, choices=None, headers=None):
        def send():
            conn = http.client.HTTPConnection("127.0.0.1", self.web.port, timeout=10)
            options = {"Content-Type": "application/json", "X-You-AI": json.dumps(choices or {})}
            try:
                conn.request(
                    "GET" if data is None else "POST",
                    path,
                    None if data is None else json.dumps(data),
                    options | (headers or {}),
                )
                with conn.getresponse() as response:
                    return response.status, response.read().decode()
            finally:
                conn.close()

        return await asyncio.to_thread(send)

    async def test_native_assets_and_loopback_policy(self):
        status, body = await self.request("/")
        self.assertEqual(status, 200)
        self.assertIn("Native fixture", body)
        self.assertIn('src="/you-ai.js"', body)
        _, catalog = await self.request("/you-ai/catalog")
        self.assertEqual(set(json.loads(catalog)["speakers"]), {"fast", "main", "reasoning"})
        self.assertNotIn("specialist", catalog)
        for headers in [{"Origin": "https://test.invalid"}, {"Host": "evil.example"}]:
            status, _ = await self.request("/", headers=headers)
            self.assertEqual(status, 403)
        status, _ = await self.request("/models/load", {})
        self.assertEqual(status, 404)

    async def test_bindings_are_per_request_and_stream_the_selected_model(self):
        data = {
            "messages": [{"role": "user", "content": [{"type": "text", "text": "Explain PWM"}]}]
        }
        status, body = await self.request(data=data, choices={"bindings": {"main": "advanced"}})
        self.assertEqual(status, 200)
        self.assertIn("qwen4b", json.loads(body)["choices"][0]["message"]["content"])
        status, body = await self.request(data=data)
        self.assertIn("qwen2b", body)

        status, body = await self.request(data=data | {"stream": True}, choices={"mode": "fast"})
        self.assertEqual(status, 200)
        self.assertIn("qwen15b", body)
        self.assertTrue(body.endswith("data: [DONE]\n\n"))

    async def test_invalid_assignments_and_no_hidden_inference(self):
        data = {"messages": [{"role": "user", "content": "Hi"}]}
        before = self.web.worker.process
        for choice in [
            {"mode": "shell"},
            {"bindings": {"main": "specialist"}},
            {"bindings": {"fast": "/tmp/path"}},
            {"command": "arbitrary"},
        ]:
            status, _ = await self.request(data=data, choices=choice)
            self.assertEqual(status, 422)

        status, _ = await self.request(data=data | {"n_predict": 0, "stream": False})
        self.assertEqual(status, 200)
        self.assertIs(before, self.web.worker.process)
        status, _ = await self.request(
            data={"messages": [{"role": "user", "content": [{"type": "image_url"}]}]}
        )
        self.assertEqual(status, 422)
