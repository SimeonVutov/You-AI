import asyncio
import http.client
import json
import re
import tempfile
import unittest
from unittest.mock import patch

from support import profile
from test_worker import fixture_models

from youai.artifacts import Store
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
        self.gateway.store = Store(directory)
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

    async def test_localhost_only_redirects_homepage(self):
        headers = {"Host": f"localhost:{self.web.port}"}
        conn = http.client.HTTPConnection("127.0.0.1", self.web.port, timeout=5)
        try:
            conn.request("GET", "/", headers=headers)
            response = await asyncio.to_thread(conn.getresponse)
            self.assertEqual(response.status, 302)
            self.assertEqual(response.getheader("Location"), f"http://127.0.0.1:{self.web.port}/")
            response.close()
        finally:
            conn.close()

        for path, data, extra in [
            ("/v1/chat/completions", {}, {}),
            ("/props", None, {}),
            ("/", None, {"Origin": "https://example.org"}),
            ("/", None, {"Sec-Fetch-Site": "cross-site"}),
        ]:
            status, _ = await self.request(path, data, headers=headers | extra)
            self.assertEqual(status, 403)

    async def test_validated_specialist_logged(self):
        data = {"messages": [{"role": "user", "content": "/visual rc 10 100 5"}]}
        panel = dict(
            view="v0", layout="normal", focus="none", palette="technical", annotation="note"
        )
        original = Worker.__call__

        async def generate(worker, binding, *args, **kwargs):
            if binding.model.alias == "base08b":
                return json.dumps({"panels": [panel]})
            return await original(worker, binding, *args, **kwargs)

        with patch.object(Worker, "__call__", generate), patch("youai.webchat.print") as log:
            status, body = await self.request(data=data)
        self.assertEqual(status, 200)
        self.assertIn("/you-ai/artifacts/", body)
        log.assert_any_call("[visual.designed] base08b · 1 panel(s)", flush=True)

    async def test_reference_layout_logged(self):
        data = {"messages": [{"role": "user", "content": "/visual rc 10 100 5"}]}
        with patch("youai.webchat.print") as log:
            status, _ = await self.request(data=data, choices={"designer": "@reference"})
        self.assertEqual(status, 200)
        log.assert_called_once_with("[visual.fallback] Using the reference layout", flush=True)

    async def test_native_assets_and_loopback_policy(self):
        status, body = await self.request("/")
        self.assertEqual(status, 200)
        self.assertIn("Native fixture", body)
        self.assertIn('src="/you-ai.js"', body)
        _, catalog = await self.request("/you-ai/catalog")
        self.assertEqual(set(json.loads(catalog)["speakers"]), {"fast", "main", "reasoning"})
        self.assertNotIn("specialist", json.loads(catalog)["models"])
        self.assertIn("specialist", json.loads(catalog)["designers"])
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

    async def test_visual_designer_is_independent_and_request_local(self):
        chat = self.web.chat
        models, mode = chat.selection('{"designer":"advanced","bindings":{"main":"quick"}}')
        self.assertIsNone(mode)
        self.assertEqual(models.resolve("specialist").model.alias, "qwen4b")
        self.assertEqual(models.resolve("assistant").model.alias, "qwen15b")
        self.assertEqual(chat.models.resolve("specialist").model.alias, "base08b")
        status, _ = await self.request(data={"messages": []}, choices={"designer": "/tmp/invalid"})
        self.assertEqual(status, 422)

    async def test_visual_links_stream_restore_and_stay_out_of_context(self):
        for stream in (False, True):
            data = {
                "messages": [{"role": "user", "content": "/visual rc 10 100 5"}],
                "stream": stream,
            }
            status, body = await self.request(data=data, choices={"designer": "@reference"})
            self.assertEqual(status, 200)
            path = re.search(r"/you-ai/artifacts/[0-9a-f]{32}", body)[0]
            self.assertNotIn("r_kohm", body)
            status, page = await self.request(path)
            self.assertEqual(status, 200)
            self.assertIn("Resistance (kΩ)", page)
            self.assertIn("Content-Security-Policy", page)
            self.assertNotIn("unsafe-eval", page)
            self.assertEqual((await self.request(path))[1], page)
            data["messages"].extend(
                [
                    {
                        "role": "assistant",
                        "content": f"An RC circuit\n\n[Open interactive visual]({path})",
                    },
                    {"role": "user", "content": "What now?"},
                ]
            )
            from youai.webchat import chat_text

            _, inputs = chat_text(data["messages"])
            self.assertEqual(inputs["history"][-1]["content"], "An RC circuit")
        for path in ("/you-ai/artifacts/../readme", "/you-ai/artifacts/" + "f" * 32):
            self.assertEqual((await self.request(path))[0], 404)
