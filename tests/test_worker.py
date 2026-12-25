import asyncio
import socket
import sys
import tempfile
import unittest
from pathlib import Path

from support import ROOT, profile

from youai.config import build, read
from youai.contracts import RunError
from youai.models import Models
from youai.worker import Worker


def fixture_models(directory):
    config = read(ROOT / "config/deployments/s24.toml")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    config["targets"]["phone"].update(
        endpoint=f"http://127.0.0.1:{port}",
        command=[sys.executable, str(ROOT / "tests/fake_server.py")],
    )
    for name, row in config["models"].items():
        file = Path(directory) / (name + ".gguf")
        file.write_bytes(b"GGUFfixture")
        row.update(path=str(file), alias=name)
    return Models(config)


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.models = fixture_models(directory.name)
        self.worker = Worker(timeout=5)
        self.addAsyncCleanup(self.worker.stop)
        self.models.providers["local_chat"] = self.worker
        self.app = build(profile(), self.models)

    async def turn(self, text):
        output = await self.app.engine.run(self.app.entry, {"text": text, "history": []})
        return output["text"]

    async def test_switch_reuse_cleanup_and_missing_model(self):
        self.assertIn("qwen2b", await self.turn("Explain PWM"))
        first = self.worker.process
        await self.turn("Another question")
        self.assertIs(first, self.worker.process)
        self.assertIn("qwen15b", await self.turn("Hi!"))
        self.assertIsNotNone(first.returncode)
        self.assertIn("qwen4b", await self.turn("Prove this"))
        last = self.worker.process
        Path(self.models.resolve("assistant").model.path).unlink()
        with self.assertRaisesRegex(RunError, "Missing model"):
            await self.turn("ordinary")
        self.assertIsNone(last.returncode)
        await self.worker.stop()
        self.assertIsNotNone(last.returncode)

    async def test_busy_port_is_left_alone(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", int(self.models.targets["phone"].endpoint.split(":")[-1])))
            sock.listen()
            with self.assertRaisesRegex(RunError, "unavailable"):
                await self.turn("ordinary")
            self.assertIsNone(self.worker.process)
            self.assertTrue(sock.getsockname())

    async def test_cancel_during_startup(self):
        from unittest.mock import patch

        started = asyncio.Event()

        async def stall(*_):
            started.set()
            await asyncio.Event().wait()

        with patch("youai.worker.advertises_model", stall):
            task = asyncio.create_task(self.turn("ordinary"))
            await asyncio.wait_for(started.wait(), 3)
            process = self.worker.process
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertIsNotNone(process.returncode)
