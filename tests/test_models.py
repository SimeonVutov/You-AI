import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from support import ROOT, profile

from youai.config import build, read
from youai.contracts import ConfigError, RunError
from youai.launch import native_command, verify
from youai.models import Models
from youai.transport import completion, validate_endpoint


class DeploymentTests(unittest.TestCase):
    def test_exact_phone_arguments(self):
        models = Models(read(ROOT / "config/deployments/s24.toml"))
        for role, port, model, alias in [
            ("assistant", "8082", "qwen3.5-2b.gguf", "Balanced-Qwen3.5-2B"),
            ("advanced", "8082", "qwen3.5-4b.gguf", "Advanced-Qwen3.5-4B"),
            ("specialist", "8084", "qwen3.5-0.8b-q8.gguf", "LocalViz-0.8B"),
        ]:
            primary = role != "specialist"
            expected = [
                str(Path.home() / "bin/npu-run"),
                "llama-server",
                "--host",
                "127.0.0.1",
                "--port",
                port,
                "-m",
                str(Path.home() / "ai/models" / model),
                "--alias",
                alias,
                "--device",
                "HTP0",
                "-ngl",
                "99",
                "-c",
                "8192" if primary else "4096",
            ]
            expected += "-b 128 -ub 128 -t 4 -tb 4 -ctk f16 -ctv f16 --parallel 1 --jinja --reasoning off".split()
            expected += ("--reasoning-budget 0 -n 2048" if primary else "-n 1024").split()
            self.assertEqual(native_command(models.resolve(role)), expected)

    def test_launcher_refuses_overrides(self):
        data = read(ROOT / "config/deployments/linux.toml")
        data["models"]["study"]["args"] = ["--host", "0.0.0.0"]
        with self.assertRaisesRegex(ConfigError, "Unsupported"):
            native_command(Models(data).resolve("assistant"))

    def test_digest_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.gguf"
            path.write_bytes(b"GGUFfixture")
            data = read(ROOT / "config/deployments/linux.toml")
            data["models"]["study"].update(path=str(path), sha256="0" * 64)
            with self.assertRaisesRegex(ConfigError, "Checksum mismatch"):
                verify(Models(data).resolve("assistant"))

    def test_loopback_only(self):
        for url in [
            "http://localhost:9000",
            "http://example.org:8080",
            "http://127.0.0.1:8080/private",
            "http://127.0.0.1:invalid",
            "http://user@127.0.0.1:8080",
        ]:
            with self.subTest(url=url), self.assertRaises(ConfigError):
                validate_endpoint(url)


class LocalTransportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.payload = None
        self.requests = []
        self.closed = asyncio.Event()
        self.sent = asyncio.Event()
        self.mode = "stream"
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        self.url = "http://127.0.0.1:" + str(self.server.sockets[0].getsockname()[1])

    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()

    async def handle(self, reader, writer):
        try:
            head = (await reader.readuntil(b"\r\n\r\n")).decode()
            if head.startswith("GET /v1/models "):
                writer.write(
                    b'HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n{"data":[{"id":"study"}]}'
                )
                return
            self.assertTrue(head.startswith("POST /v1/chat/completions "))
            size = int(head.split("Content-Length: ")[1].split("\r")[0])
            self.payload = json.loads(await reader.readexactly(size))
            self.requests.append(self.payload)
            if self.mode == "json":
                reply = json.dumps({"choices": [{"message": {"content": "nonstream"}}]}).encode()
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n"
                    + reply
                )
                return
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n\r\n"
            )
            alias = "wrong" if self.mode == "wrong" else "study"
            content = "héllo 🌍"
            if self.mode == "evidence":
                content = '[{"tool":"calc","query":"4*8"}]' if len(self.requests) == 1 else "32"
            payload = json.dumps(
                {"model": alias, "choices": [{"delta": {"content": content}}]},
                ensure_ascii=False,
            )
            body = ("data: " + payload + "\n\n").encode()
            if self.mode in ("stream", "evidence"):
                body += b"data: [DONE]\n\n"
            for byte in body:
                writer.write(b"1\r\n" + bytes([byte]) + b"\r\n")
            if self.mode == "stall":
                self.sent.set()
                await reader.read()
            writer.write(b"0\r\n\r\n")
        finally:
            writer.close()
            self.closed.set()

    async def call(self):
        return await completion(
            self.url, "", "study", [{"role": "user", "content": "hello"}], 24, lambda _: None
        )

    async def test_only_route_to_advertised_optional_alias(self):
        config = read(ROOT / "config/deployments/linux.toml")
        config["targets"]["desktop"]["endpoint"] = self.url
        config["models"]["other"] = {"alias": "other"}
        config["roles"]["advanced"] = {"model": "other", "target": "desktop"}
        app = build(profile(), Models(config))
        data = {"text": "Prove the theorem", "history": []}
        events = []
        await app.engine.run(app.entry, data, events.append)
        self.assertIn("notice", [e["event"] for e in events])
        self.assertEqual(self.payload["model"], "study")

        self.payload = None
        with self.assertRaisesRegex(RunError, "unavailable"):
            await app.engine.run(app.entry, data, speaker="deliberate")
        self.assertIsNone(self.payload)

        config["roles"]["advanced"]["model"] = "study"
        app = build(profile(), Models(config))
        events.clear()
        await app.engine.run(app.entry, data, events.append)
        self.assertEqual([e["role"] for e in events if e["event"] == "model.started"], ["advanced"])

    async def test_private_selection_and_streamed_answer_over_http(self):
        self.mode = "evidence"
        config = read(ROOT / "config/deployments/linux.toml")
        config["targets"]["desktop"]["endpoint"] = self.url
        app = build(profile(), Models(config))
        events = []
        result = await app.engine.run(
            app.entry, {"text": "Calculate 4 times 8", "history": []}, events.append
        )
        self.assertEqual(result["text"], "32")
        self.assertEqual([e["text"] for e in events if e["event"] == "text.delta"], ["32"])
        self.assertEqual([req["model"] for req in self.requests], ["study", "study"])
        evidence = json.loads(self.requests[1]["messages"][-1]["content"])["evidence"]
        self.assertEqual(evidence, [{"tool": "calc", "query": "4*8", "value": "32"}])

    async def test_real_http_chunked_stream(self):
        config = read(ROOT / "config/deployments/linux.toml")
        config["targets"]["desktop"]["endpoint"] = self.url
        app = build(profile(), Models(config))
        events = []
        result = await app.engine.run(app.entry, {"text": "hello", "history": []}, events.append)
        self.assertEqual(result, {"text": "héllo 🌍"})
        self.assertEqual([e["text"] for e in events if e["event"] == "text.delta"], ["héllo 🌍"])
        self.assertEqual(self.payload["model"], "study")
        self.assertTrue(self.payload["stream"])

    async def test_json_response(self):
        self.mode = "json"
        self.assertEqual(await self.call(), "nonstream")

    async def test_wrong_model(self):
        self.mode = "wrong"
        with self.assertRaisesRegex(RunError, "Model mismatch"):
            await self.call()

    async def test_interrupted_stream(self):
        self.mode = "interrupt"
        with self.assertRaisesRegex(RunError, "Interrupted"):
            await self.call()

    async def test_cancel_stalled_server(self):
        self.mode = "stall"
        task = asyncio.create_task(self.call())
        await asyncio.wait_for(self.sent.wait(), 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(task, 2)
        await asyncio.wait_for(self.closed.wait(), 2)
