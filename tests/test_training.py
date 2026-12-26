"""Lightweight tests for the CUDA launcher's offline safety checks."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from support import ROOT

sys.path.insert(0, str(ROOT / "training/localviz"))
try:
    from batches import example
    from recover import SOURCE, install, latest
    from resume import base_revision, plateau
finally:
    sys.path.pop(0)


class RecoveryTests(unittest.TestCase):
    def test_mask_and_no_truncation(self):
        self.assertEqual(example(2, [1, 2, 3, 4])["labels"], [-100, -100, 3, 4])
        for length in (3, 577):
            with self.assertRaises(ValueError):
                example(2, [1] * length)

    def test_history_is_carried_across_sessions(self):
        history = []
        for step, loss in enumerate([0.104, 0.085, 0.090, 0.099, 0.07414, 0.110, 0.116], start=1):
            history.append({"epoch": 100 * step / 373, "eval_loss": loss})
        self.assertFalse(plateau(history))
        self.assertTrue(plateau(history + [dict(epoch=2.14, eval_loss=0.073)]))
        self.assertFalse(plateau(history + [dict(epoch=2.14, eval_loss=0.071)]))
        with self.assertRaises(ValueError):
            plateau(history + [dict(epoch=2.14, eval_loss=float("nan"))])

    def test_missing_or_incomplete_state_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            with self.assertRaisesRegex(ValueError, "Fresh training"):
                latest(run)
            (run / "checkpoints/checkpoint-725").mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, "incomplete"):
                latest(run)

    def test_wrong_archive_never_imported(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            (source / SOURCE).write_bytes(b"bad")
            with self.assertRaisesRegex(ValueError, "Unexpected contents"):
                install(source, source / "run")
            self.assertFalse((source / "run").exists())

    def test_revision_is_pinned(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, LOCALVIZ_BASE_REVISION="a" * 40),
            patch("builtins.print"),
        ):
            self.assertEqual(base_revision(Path(tmp)), "a" * 40)
            os.environ["LOCALVIZ_BASE_REVISION"] = "b" * 40
            with self.assertRaisesRegex(ValueError, "pin differs"):
                base_revision(Path(tmp))
