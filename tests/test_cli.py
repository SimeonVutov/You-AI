import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import ROOT


def command(*args, stdin="", expected=0):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    proc = subprocess.run(
        [sys.executable, "-P", "-m", "youai", *args],
        capture_output=True,
        env=env,
        cwd=ROOT,
        text=True,
        input=stdin,
        timeout=10,
    )
    if proc.returncode != expected:
        raise AssertionError(f"status {proc.returncode}: {proc.stderr}")
    return proc.stdout


class CliTests(unittest.TestCase):
    def test_external_plugin(self):
        base = ["--profile", "examples/extension/profile.toml"]
        command(*base, "validate", expected=2)
        args = base + ["--plugin", "examples/extension/custom.py"]
        self.assertIn("You-AI · ask stats | 2 words", command(*args, "run", "ask stats"))
        self.assertEqual(command(*args, "run", "hi").strip(), "You-AI · hi")
        self.assertIn("when matched", command(*args, "graph"))

    def test_untrusted_files_are_never_auto_loaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            location = Path(tmp) / "plugin.py"
            location.write_text("API_VERSION=2")
            command("--plugin", str(location), "validate", expected=2)
            profile = Path(tmp) / "bad.toml"
            profile.write_text('schema=1\nplugin="plugin.py"')
            command("--profile", str(profile), "validate", expected=2)

    def test_cli_trace(self):
        raw = command("--profile", "examples/tools.toml", "run", "--events", "/stats sample")
        events = [json.loads(line) for line in raw.splitlines()]
        self.assertEqual(events[-1]["event"], "output")
        self.assertIn("tool.request", [entry["event"] for entry in events])

    def test_explicit_rebinding(self):
        self.assertIn("second", command("--bind", "assistant=reviewer", "run", "test"))
        command("--bind", "assistant=missing", "validate", expected=2)
        command("plan", expected=2)

    def test_json_input(self):
        self.assertIn(
            "example", command("run", "--input", "-", stdin='{"text":"example","history":[]}')
        )
        command("run", "--input", "not-json", expected=2)

    def test_clear_history(self):
        output = command("chat", stdin="one\ntwo\n/clear\nthree\n/quit\n")
        self.assertIn("turn 2] two", output)
        self.assertIn("turn 1] three", output)

    def test_one_turn_override_and_pin(self):
        output = command(
            "chat",
            stdin="/pin deliberate\none\n/as fast two\nthree\n/pin auto\nfour\n/quit\n",
        )
        for expected in [
            "second · turn 1] one",
            "echo · turn 2] two",
            "second · turn 3] three",
            "echo · turn 4] four",
        ]:
            self.assertIn(expected, output)
        command("run", "--speaker", "missing", "hello", expected=2)

    def test_strip_terminal_controls(self):
        self.assertNotIn("\x1b", command("run", "test\x1b[34m"))
