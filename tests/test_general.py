import asyncio
import json
import unittest

from support import fixture, profile

from youai.config import build
from youai.contracts import ConfigError, Processor
from youai.processors import builtins


class GeneralTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.spec = profile()
        self.options = self.spec["pipelines"]["general@1"]["nodes"]["evidence"]["with"]
        self.models = fixture()
        self.events = []
        self.calls = []
        self.registry = builtins()

    def record(self, decision):
        async def provider(binding, messages, delta):
            self.calls.append((binding.model.name, messages))
            result = decision if len(self.calls) == 1 else "final"
            delta(result)
            return result

        self.models.providers["demo"] = provider

    async def turn(self, text, history=None, speaker=None):
        self.events.clear()
        app = build(self.spec, self.models, self.registry)
        result = await app.engine.run(
            app.entry,
            {"text": text, "history": history or []},
            self.events.append,
            speaker=speaker,
        )
        return result["text"]

    def events_for(self, kind):
        return [event for event in self.events if event["event"] == kind]

    async def test_three_routes_and_precedence(self):
        for question, speaker in [
            ("Hi!", "fast"),
            ("Define PWM", "fast"),
            ("History of PWM", "main"),
            ("Hi, prove the identity", "reasoning"),
            ("Translate " + "word " * 13, "main"),
            ("Explain PWM", "main"),
        ]:
            with self.subTest(question=question):
                await self.turn(question)
                self.assertEqual(self.events_for("speaker.selected")[0]["speaker"], speaker)
        await self.turn("Hi", speaker="main")
        self.assertEqual(self.events_for("speaker.selected")[0]["role"], "assistant")

    async def test_plain_explicit_and_suggested_cost(self):
        for text, expected, models, tools in [
            ("hello", "turn 1] hello", 1, 0),
            ("/calc (24 + 8) * 2", "[demo] 64", 1, 1),
            ("/stats Hello world", "2 words, 11 characters", 1, 1),
            ("Calculate 3.2 * 5", "[demo] 16", 2, 1),
            ("Count words in abc def", "2 words, 7 characters", 2, 1),
        ]:
            with self.subTest(text=text):
                self.assertIn(expected, await self.turn(text))
                self.assertEqual(len(self.events_for("model.started")), models)
                self.assertEqual(len(self.events_for("tool.done")), tools)

    async def test_batch_is_private_deduplicated_and_keeps_one_speaker(self):
        self.record(
            json.dumps(
                [
                    {"tool": "calc", "query": "7*6"},
                    {"tool": "calc", "query": "7*6"},
                    {"tool": "stats", "query": "hello world"},
                ]
            )
        )
        history = [{"role": "user", "content": "private"}, {"role": "assistant", "content": "ok"}]
        text = "Calculate 7*6 and count words in hello world"
        result = await self.turn(text, history, speaker="deliberate")

        self.assertEqual(result, "final")
        self.assertEqual([m for m, _ in self.calls], ["second", "second"])
        self.assertEqual(len(self.calls[0][1]), 2)
        self.assertEqual(self.calls[0][1][-1]["content"], text)
        self.assertEqual(self.calls[1][1][1:3], history)
        evidence = json.loads(self.calls[1][1][-1]["content"])["evidence"]
        self.assertEqual([item["value"] for item in evidence], ["42", "2 words, 11 characters"])
        self.assertEqual([e["text"] for e in self.events_for("text.delta")], ["final"])
        self.assertNotIn("hello world", json.dumps(self.events))
        self.assertEqual(len(self.events_for("tool.request")), 2)

    async def test_malformed_or_unauthorized_batch_is_rejected_before_dispatch(self):
        self.spec["limits"]["tool_calls"] = 2
        for bad in [
            "not JSON",
            "{}",
            '[{"tool":"calc","tool":"calc","query":"4"}]',
            '[{"tool":"calc","query":"1"},{"tool":"stats","query":"x"}]',
            '[{"tool":"calc","query":42}]',
            '[{"tool":"calc","query":" "}]',
            '[{"tool":"calc","query":"2","extra":0}]',
            json.dumps([{"tool": "calc", "query": "x" * 2049}]),
            json.dumps([{"tool": "calc", "query": "1"}] * 3),
        ]:
            with self.subTest(bad=bad[:40]):
                self.calls.clear()
                self.record(bad)
                self.assertEqual(await self.turn("Calculate 2"), "final")
                self.assertFalse(self.events_for("tool.request"))
                self.assertTrue(self.events_for("notice"))

    async def test_disabled_and_command_only(self):
        self.options["tools"]["calc"]["enabled"] = False
        self.options["tools"]["stats"].pop("terms")
        await self.turn("/calc 2")
        self.assertTrue(self.events_for("notice"))
        self.assertFalse(self.events_for("tool.request"))
        await self.turn("Calculate 2 and count words")
        self.assertFalse(self.events_for("tools.offered"))
        self.assertIn("1 word,", await self.turn("/stats test"))

    async def test_failed_calculation_preserves_other_results(self):
        self.record('[{"tool":"calc","query":"1/0"},{"tool":"stats","query":"ok now"}]')
        self.assertEqual(await self.turn("Calculate 1/0 and count words in ok now"), "final")
        evidence = json.loads(self.calls[-1][1][-1]["content"])["evidence"]
        self.assertEqual(evidence[0]["status"], "failed")
        self.assertEqual(evidence[1]["value"], "2 words, 6 characters")
        self.assertTrue(self.events_for("notice"))

    async def test_budget_reserves_answer_even_for_model_backed_tools(self):
        self.spec["limits"]["model_calls"] = 1
        await self.turn("Calculate 1")
        self.assertTrue(self.events_for("notice"))
        self.assertEqual(len(self.events_for("model.started")), 1)

        async def specialist(ctx, data, settings):
            text = await ctx.chat("reviewer", [{"role": "user", "content": data["text"]}])
            return {"text": text}

        port = {"text": "text"}
        self.registry.add("test.specialist@1", Processor(port, port, specialist))
        self.spec["pipelines"]["arithmetic@1"]["nodes"]["result"]["use"] = "test.specialist@1"
        await self.turn("/calc hello")
        self.assertEqual([e["role"] for e in self.events_for("model.started")], ["assistant"])
        self.assertTrue(self.events_for("notice"))

    async def test_planner_timeout_and_cancellation(self):
        self.options["timeout"] = 1
        ready = asyncio.Event()

        async def slow(binding, messages, delta):
            if messages[0]["content"].startswith("Evidence selection"):
                ready.set()
                await asyncio.Event().wait()
            return "answer"

        self.models.providers["demo"] = slow
        task = asyncio.create_task(self.turn("Calculate 1"))
        await asyncio.wait_for(ready.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(self.events[-1]["event"], "turn.cancelled")

        self.assertEqual(await self.turn("Calculate 1"), "answer")
        self.assertIn("timeout", self.events_for("notice")[0]["message"])

    def test_validate_evidence_catalog(self):
        for update in [
            {"terms": [1]},
            {"enabled": "true"},
            {"pipeline": "missing@1"},
            {"anything": True},
        ]:
            with self.subTest(update=update), self.assertRaises(ConfigError):
                data = profile()
                options = data["pipelines"]["general@1"]["nodes"]["evidence"]["with"]
                options["tools"]["calc"].update(update)
                build(data, self.models)

        nodes = self.spec["pipelines"]["arithmetic@1"]["nodes"]
        nodes["context"] = {
            "use": "chat.prompt@1",
            "in": {"text": "input.text"},
            "with": {"system": "help"},
        }
        nodes["loop"] = {
            "use": "assistant.tools@1",
            "in": {"messages": "context.messages"},
            "with": {
                "role": "assistant",
                "tools": {"again": {"description": "cycle", "pipeline": "arithmetic@1"}},
            },
        }
        with self.assertRaisesRegex(ConfigError, "nested tool"):
            build(self.spec, self.models)
