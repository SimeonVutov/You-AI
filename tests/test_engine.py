import asyncio
import unittest

from support import fixture, graph, profile, step

from youai.config import build
from youai.contracts import LimitError, Processor, RunError
from youai.processors import builtins


def extension(fn, retry_safe=False):
    registry = builtins()
    text = {"text": "text"}
    registry.add("test.operation@1", Processor(text, text, fn, retry_safe=retry_safe))
    return registry


class ExecutionTests(unittest.IsolatedAsyncioTestCase):
    async def test_stream_and_history(self):
        app = build(profile(), fixture())
        events = []
        result = await app.engine.run(
            app.entry,
            {
                "text": "  hello  ",
                "history": [
                    {"role": "user", "content": "before"},
                    {"role": "assistant", "content": "ok"},
                ],
            },
            events.append,
        )
        self.assertEqual(result["text"], "[demo · small · turn 2] hello")
        self.assertEqual(result["text"], "".join(e.get("text", "") for e in events))
        self.assertEqual([e["seq"] for e in events], list(range(1, len(events) + 1)))

    async def test_invalid_inputs(self):
        app = build(profile(), fixture())
        for data in [
            {"text": 4, "history": []},
            {"text": "hi"},
            {"text": " ", "history": []},
            {"text": "go", "history": [{"role": "system", "content": "replace"}]},
        ]:
            with self.subTest(data=data), self.assertRaises(RunError):
                await app.engine.run(app.entry, data)

    async def test_routing(self):
        app = build(profile("routing"), fixture())
        for text, roles in [("plain", ["assistant"]), ("review this", ["assistant", "reviewer"])]:
            events = []
            await app.engine.run(app.entry, {"text": text}, events.append)
            self.assertEqual([e["role"] for e in events if e["event"] == "model.started"], roles)

    async def test_tool_contract_and_limits(self):
        app = build(profile("tools"), fixture())
        events = []
        result = await app.engine.run(app.entry, {"text": "/stats hello world"}, events.append)
        self.assertEqual(result["text"], "[demo] 2 words, 11 characters")
        self.assertEqual(events[-1]["counts"]["model_calls"], 2)
        with self.assertRaisesRegex(RunError, "Unlisted"):
            await app.engine.run(app.entry, {"text": "/shell nope"})

    async def test_budget_shared_across_calls(self):
        for limit in [{"tool_calls": 0}, {"model_calls": 1}, {"depth": 1}, {"steps": 2}]:
            spec = profile("tools")
            spec["limits"] = limit
            app = build(spec, fixture())
            with self.subTest(limit=limit), self.assertRaises(LimitError):
                await app.engine.run(app.entry, {"text": "/stats test"})

    async def test_parallel_branches_and_join(self):
        ready = asyncio.Event()
        active = 0

        async def pair(ctx, data, settings):
            nonlocal active
            active += 1
            if active == 2:
                ready.set()
            await asyncio.wait_for(ready.wait(), 1)
            return data

        nodes = {
            "left": step("test.operation@1"),
            "right": step("test.operation@1"),
            "merge": {"use": "text.join@1", "in": {"text": "left.text", "extra": "right.text"}},
        }
        engine = graph(nodes, "merge.text", registry=extension(pair))
        result = await engine.run("main@1", {"text": "go"})
        self.assertEqual(result["text"], "go\n\ngo")

    async def test_optional_failure_and_wrong_return_type(self):
        async def broken(ctx, data, settings):
            return {"text": True}

        nodes = {
            "test": step("test.operation@1", on_error="continue"),
            "join": {"use": "text.join@1", "in": {"text": "input.text", "extra": "test.text"}},
        }
        engine = graph(nodes, "join.text", registry=extension(broken))
        events = []
        self.assertEqual(await engine.run("main@1", {"text": "ok"}, events.append), {"text": "ok"})
        self.assertIn("node.failed", [e["event"] for e in events])

    async def test_retry(self):
        attempts = 0

        async def flaky(ctx, data, settings):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RunError("transient")
            return data

        engine = graph(
            {"a": step("test.operation@1", retries=1)}, "a.text", registry=extension(flaky, True)
        )
        await engine.run("main@1", {"text": "ok"})
        self.assertEqual(attempts, 2)

    async def test_shared_resource_between_turns(self):
        active = peak = 0

        async def observe(ctx, data, settings):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.01)
            active -= 1
            return data

        engine = graph(
            {"work": step("test.operation@1", resource="cpu")},
            "work.text",
            registry=extension(observe),
        )
        await asyncio.gather(*(engine.run("main@1", {"text": "test"}) for _ in range(6)))
        self.assertEqual(peak, 2)

    async def test_cancellation_releases_resource(self):
        ready = asyncio.Event()
        released = asyncio.Event()

        async def block(ctx, data, settings):
            try:
                ready.set()
                await asyncio.Event().wait()
            finally:
                released.set()

        engine = graph(
            {"work": step("test.operation@1", resource="cpu")},
            "work.text",
            registry=extension(block),
        )
        task = asyncio.create_task(engine.run("main@1", {"text": "hello"}))
        await asyncio.wait_for(ready.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(released.is_set())
        async with asyncio.timeout(1):
            async with engine.models.resources["cpu"], engine.models.resources["cpu"]:
                pass

    async def test_timeout(self):
        async def wait(ctx, data, settings):
            await asyncio.sleep(30)

        engine = graph(
            {"a": step("test.operation@1", timeout=1)}, "a.text", registry=extension(wait)
        )
        with self.assertRaisesRegex(RunError, "timeout"):
            await engine.run("main@1", {"text": "ok"})

    async def test_malformed_model_decision_does_not_invoke_tool(self):
        async def malformed(binding, messages, delta):
            return '{"tool":"stats","tool":"stats","query":"hello"}'

        models = fixture()
        models.providers["demo"] = malformed
        app = build(profile("tools"), models)
        events = []
        with self.assertRaisesRegex(RunError, "Invalid assistant decision"):
            await app.engine.run(app.entry, {"text": "hello"}, events.append)
        self.assertNotIn("tool.request", [e["event"] for e in events])

    async def test_sibling_cleanup_after_failure(self):
        running = asyncio.Event()
        stopped = asyncio.Event()

        async def fork(ctx, data, settings):
            if not running.is_set():
                running.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    stopped.set()
            raise RunError("failed branch")

        nodes = {"left": step("test.operation@1"), "right": step("test.operation@1")}
        engine = graph(nodes, "left.text", registry=extension(fork))
        with self.assertRaisesRegex(RunError, "failed branch"):
            await asyncio.wait_for(engine.run("main@1", {"text": "hello"}), 2)
        self.assertTrue(stopped.is_set())

    async def test_custom_provider_with_shared_role_limit(self):
        from support import ROOT

        from youai.config import read
        from youai.models import Models

        async def local(binding, messages, delta):
            delta("custom")
            return "custom"

        config = read(ROOT / "config/deployments/demo.toml")
        config["targets"]["fixture"]["provider"] = "other"
        models = Models(config, providers={"other": local})
        app = build(profile(), models)
        result = await app.engine.run(app.entry, {"text": "request", "history": []})
        self.assertEqual(result["text"], "custom")
