import unittest

from support import fixture, graph, profile, step

from youai.config import build
from youai.contracts import ConfigError
from youai.processors import builtins


class ValidationTests(unittest.TestCase):
    def test_bad_edges(self):
        for ref in ["missing.text", "input.unknown", "input", "bad.ref.path", 42]:
            with self.subTest(ref=ref), self.assertRaises(ConfigError):
                graph({"a": step(ref=ref)}, "a.text")

    def test_type_mismatch(self):
        with self.assertRaisesRegex(ConfigError, "expected text, got bool"):
            graph(
                {
                    "route": step("text.contains@1", **{"with": {"terms": ["hi"]}}),
                    "a": step(ref="route.matched"),
                },
                "a.text",
            )

    def test_cycle(self):
        with self.assertRaisesRegex(ConfigError, "cycle"):
            graph({"a": step(ref="b.text"), "b": step(after=["a"])}, "a.text")

    def test_subpipeline_recursion(self):
        data = profile()
        data["pipelines"]["general@1"]["nodes"]["answer"]["use"] = "general@1"
        with self.assertRaisesRegex(ConfigError, "cycle"):
            build(data, fixture())

    def test_optional_edge_cannot_feed_required_input(self):
        with self.assertRaisesRegex(ConfigError, "may be absent"):
            graph({"a": step(on_error="continue"), "b": step(ref="a.text")}, "b.text")

    def test_unsafe_retry_and_invalid_role(self):
        for key in ["retries", "role", "stream"]:
            data = profile()
            node = data["pipelines"]["general@1"]["nodes"]["answer"]
            if key == "retries":
                node[key] = 1
            elif key == "role":
                node["with"][key] = "unknown"
            else:
                node["with"][key] = "true"
            with self.subTest(key=key), self.assertRaises(ConfigError):
                build(data, fixture())

    def test_reject_streaming_drafts(self):
        data = profile("routing")
        data["pipelines"]["route@1"]["nodes"]["answer"]["with"]["stream"] = True
        with self.assertRaisesRegex(ConfigError, "Stream only"):
            build(data, fixture())

    def test_bad_settings_or_limits(self):
        for setting in (
            {"after": ["unknown"]},
            {"timeout": True},
            {"when": "input.text"},
            {"on_error": "ignore"},
            {"with": {"typo": 1}},
            {"resource": "npu"},
            {"bad": 1},
        ):
            with self.subTest(setting=setting), self.assertRaises(ConfigError):
                graph({"a": step(**setting)}, "a.text")

    def test_speaker_validation(self):
        for bad in [
            {"default": "missing"},
            {"rules": [{"terms": [], "speaker": "fast"}]},
            {"rules": [{"terms": ["proof"], "speaker": "missing"}]},
        ]:
            data = profile()
            data["pipelines"]["general@1"]["nodes"]["speaker"]["with"].update(bad)
            with self.subTest(bad=bad), self.assertRaises(ConfigError):
                build(data, fixture())

        data = profile()
        data["pipelines"]["general@1"]["nodes"]["answer"]["in"]["role"] = "input.text"
        with self.assertRaisesRegex(ConfigError, "dynamic role"):
            build(data, fixture())

    def test_duplicate_registration(self):
        registry = builtins()
        with self.assertRaisesRegex(ConfigError, "Duplicate"):
            registry.add("text.stats@1", registry.processors["text.stats@1"])

    def test_tool_recursion(self):
        data = profile("tools")
        node = data["pipelines"]["tool_example@1"]["nodes"]["decide"]
        node["with"]["tools"]["stats"]["pipeline"] = "tool_example@1"
        with self.assertRaisesRegex(ConfigError, "nested tool"):
            build(data, fixture())
