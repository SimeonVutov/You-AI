import copy
import unittest

from support import ROOT, profile
from test_cli import command

from youai.config import build, read
from youai.contracts import ConfigError
from youai.models import Models


class PortableGeneral(unittest.TestCase):
    def test_graph_is_portable_and_profile_is_immutable(self):
        spec = profile()
        original = copy.deepcopy(spec)
        graphs = []
        for name in ("demo", "linux", "cuda", "s24"):
            config = read(ROOT / f"config/deployments/{name}.toml")
            config["paths"] = {"briefs": f"/local/{name}"}
            app = build(spec, Models(config))
            graphs.append(
                [
                    (key, n.use, n.inputs)
                    for key, p in app.engine.plans.items()
                    for n in p.nodes.values()
                ]
            )
            self.assertEqual(
                app.engine.plans["visual@2"].nodes["prepare"].settings["library"], f"/local/{name}"
            )
            self.assertEqual(
                app.engine.models.resolve("brief_author").target,
                app.engine.models.resolve("assistant").target,
            )
        self.assertTrue(all(g == graphs[0] for g in graphs))
        self.assertEqual(original, spec)

    def test_independent_override(self):
        launch = command(
            "--implementation",
            "cuda",
            "--bind",
            "brief_author=advanced",
            "plan",
            "--role",
            "brief_author",
        )
        self.assertIn("reasoning.gguf", launch)
        self.assertIn("CUDA0", launch)
        self.assertNotIn("HTP0", launch)
        self.assertIn("main.gguf", command("--implementation", "cuda", "plan"))
        self.assertIn(
            "qwen3.5-4b.gguf",
            command(
                "--deployment",
                "s24",
                "--bind",
                "assistant=advanced",
                "plan",
                "--role",
                "brief_author",
            ),
        )

    def test_reject_ambiguous_defaults(self):
        spec = profile()
        spec["role_defaults"] = {"a": "b", "b": "a"}
        with self.assertRaises(ConfigError):
            build(spec, Models(read(ROOT / "config/deployments/demo.toml")))
