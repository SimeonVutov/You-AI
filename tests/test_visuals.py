import json
import tempfile
import unittest
from pathlib import Path

from support import ROOT, fixture, profile

from youai.artifacts import Anchors, Store, page
from youai.config import build
from youai.contracts import RunError
from youai.localviz.brief import AUTHOR
from youai.localviz.compiler import SYSTEM

CASES = json.loads((ROOT / "examples/visuals.json").read_text())


class VisualTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.events = []
        self.models = fixture()
        self.config = profile()

    async def turn(self, text, history=None):
        self.events.clear()
        app = build(self.config, self.models)
        result = await app.engine.run(
            app.entry, {"text": text, "history": history or []}, self.events.append
        )
        self.assertTrue(result["text"])
        return [e["artifact"] for e in self.events if e["event"] == "artifact.ready"]

    async def test_v2_kinds(self):
        self.assertEqual(len({case["kind"] for case in CASES}), 16)
        for case in CASES:
            with self.subTest(case=case["kind"]):
                items = await self.turn("/visual " + json.dumps([case]))
                self.assertEqual(len(items), 1, self.events)
                self.assertIn(b"sha256-", page(items[0]))
                self.assertEqual(items[0]["spec"]["title"], case["title"])

    async def test_offline_map(self):
        (item,) = await self.turn("/map Delft=52.01,4.36; Sofia=42.7,23.32")
        self.assertIn(b"const land=", page(item))
        self.assertEqual(item["spec"]["points"][1], ["Sofia", 42.7, 23.32])
        for bad in ["Bad=nan,20", "X=1,181", "A=-91,3"]:
            self.assertFalse(await self.turn("/map " + bad))

    async def test_direct_and_bad_requests(self):
        panels = await self.turn("/visual plot sin(x); x^2 from -3 to 3")
        self.assertEqual(panels[0]["spec"]["functions"], ["sin(x)", "x^2"])
        for bad in [
            "plot __import__('os')",
            "rc 0 1 1",
            "@../../secret",
            '[{"kind":"html"}]',
            '[{"kind":"scene","title":"x","data":[["script","bad",1,2]]}]',
        ]:
            self.assertFalse(await self.turn("/visual " + bad), bad)
            self.assertEqual(self.events[-1]["event"], "turn.done")

    async def test_private_role_swap_and_automatic_dispatch(self):
        calls = []
        self.models.roles["specialist"] = self.models.roles["advanced"]

        async def fake(binding, messages, delta):
            calls.append((binding.model.name, messages))
            policy = messages[0]["content"]
            if policy.startswith("Evidence selection"):
                return '[{"tool":"visual","query":"replace the numbers"}]'
            if policy == AUTHOR:
                return json.dumps(CASES[:2])
            if policy == SYSTEM:
                return json.dumps(
                    {
                        "panels": [
                            dict(
                                view="v1",
                                layout="rotate",
                                focus="none",
                                palette="contrast",
                                annotation="note",
                            )
                        ]
                    }
                )
            delta("Final")
            return "Final"

        self.models.providers["demo"] = fake
        question = "Visualize a saddle surface and a line"
        items = await self.turn(
            question,
            [{"role": "user", "content": "private"}, {"role": "assistant", "content": "ok"}],
        )
        self.assertEqual([x[0] for x in calls], ["echo", "echo", "second", "echo"])
        self.assertEqual(items[0]["spec"]["viz"], "mesh")
        self.assertIn("Model-generated", items[0]["spec"]["caption"])
        brief = json.loads(calls[2][1][-1]["content"])
        self.assertEqual(brief["request"], question)
        self.assertNotIn("private", str(calls[2]))
        self.assertNotIn("formula", str(calls[-1]))
        self.assertEqual([e["text"] for e in self.events if e["event"] == "text.delta"], ["Final"])

    async def test_abstain_failure_and_budget(self):
        self.models.roles["specialist"] = self.models.roles["advanced"]
        response = '{"panels":[]}'

        async def fake(binding, messages, delta):
            if messages[0]["content"] == SYSTEM:
                return response
            return "ok"

        self.models.providers["demo"] = fake
        self.assertFalse(await self.turn("/visual rc"))
        response = '{"panels":[{"view":"invented"}]}'
        self.assertEqual(len(await self.turn("/visual rc")), 1)
        self.config["limits"]["model_calls"] = 1
        self.assertEqual(len(await self.turn("/visual " + json.dumps(CASES[:2]))), 2)
        self.assertEqual(self.events[-1]["counts"]["model_calls"], 1)

    async def test_trusted_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            node = self.config["pipelines"]["visual@2"]["nodes"]["prepare"]
            node["with"]["library"] = tmp
            data = {
                "brief": {
                    "request": "rc",
                    "goal": "rc",
                    "views": {
                        "circuit": dict(kind="rc", title="Test", voltage=3.3, r_kohm=1, c_uf=10)
                    },
                },
                "design": {
                    "panels": [
                        dict(
                            view="circuit",
                            focus="none",
                            layout="normal",
                            annotation="note",
                            palette="technical",
                        )
                    ]
                },
            }
            Path(tmp, "circuit.json").write_text(json.dumps(data))
            result = await self.turn("/visual @circuit")
            self.assertEqual(result[0]["spec"]["voltage"], 3.3)


class ArtifactTests(unittest.TestCase):
    def test_isolation(self):
        item = {"type": "localviz@2", "spec": {"viz": "scene", "title": "</script><script>leak()"}}
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            path = store.save(item)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(b"<script>leak()", store.load(path.stem))
            self.assertEqual(Store(tmp).load(path.stem), page(item))
            with self.assertRaises(RunError):
                store.load("../" + path.stem)
            with self.assertRaises(RunError):
                store.save({"type": "html", "spec": {}})
            with self.assertRaises(RunError):
                store.save({"type": "localviz@2", "spec": {"title": "a" * 650001, "viz": "rc"}})

    def test_anchor_chunk_parity(self):
        text = "~~~python\nfirst\n\nlast\n~~~\n\nnext\n\nend"

        def assemble(parts):
            anchors = Anchors()
            anchors.add("a" * 32)
            anchors.add("b" * 32)
            return "".join(anchors.feed(x) for x in parts) + anchors.finish()

        result = assemble(text)
        self.assertEqual(result, assemble([text]))
        self.assertLess(result.index("last"), result.index("a" * 32))
        self.assertLess(result.index("a" * 32), result.index("next"))
        self.assertLess(result.index("next"), result.index("b" * 32))
