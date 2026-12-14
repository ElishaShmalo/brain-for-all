"""Exercise the refresh command with an offline Git double and a temporary home."""
import contextlib
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


def load():
    path = Path(__file__).with_name("fetch_prompt_shards.py")
    spec = importlib.util.spec_from_file_location("shard_refresh", path)
    module = importlib.util.module_from_spec(spec)
    with patch.object(sys, "argv", [str(path)]):
        spec.loader.exec_module(module)
    return module


class PromptRefresh(unittest.TestCase):
    def setUp(self):
        self.module = load()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.module.REPO = tmp.name
        Path(tmp.name, ".git").mkdir()   # the package's copy refreshes only a git checkout
        self.rel = self.module.REL + "/PROMPTS_2026_01.jsonl"
        self.local = Path(tmp.name, self.rel)
        self.local.parent.mkdir(parents=True)
        self.local.write_bytes(b"original\n")

    def invoke(self, *outcomes):
        stream = io.StringIO()
        with patch.object(subprocess, "run", side_effect=outcomes) as git:
            with contextlib.redirect_stderr(stream), contextlib.redirect_stdout(stream):
                code = self.module.main()
        return code, stream.getvalue(), git.call_count

    @staticmethod
    def result(status=0, stdout="", stderr=""):
        return subprocess.CompletedProcess([], status, stdout, stderr)

    def test_not_a_checkout_is_left_alone(self):
        # a folder inside another repository is not a checkout: git -C there would reach the enclosing one
        Path(self.module.REPO, ".git").rmdir()
        code, output, count = self.invoke()
        self.assertEqual((code, count), (0, 0))
        self.assertIn("not a git checkout", output)
        self.assertEqual(self.local.read_bytes(), b"original\n")

    def test_blank_diagnostic_signal_and_missing_directory(self):
        for failure, label in ((self.result(128), "exit 128"), (self.result(-9), "signal 9"),
                               (FileNotFoundError(2, "missing"), "errno 2")):
            with self.subTest(label=label):
                code, output, count = self.invoke(failure)
                self.assertNotEqual(code, 0)
                self.assertIn(label, output)
                self.assertEqual(count, 1)
                self.assertEqual(self.local.read_bytes(), b"original\n")

    def test_private_detail_stays_out_of_output(self):
        self.module.DRY = True
        code, output, count = self.invoke(self.result(128, stderr="Authentication failed for sensitive-location"))
        self.assertNotEqual(code, 0)
        self.assertIn("authentication failed", output)
        self.assertNotIn("sensitive-location", output)
        self.assertEqual(count, 1)

    def plan(self, *tail):
        return (self.result(), self.result(stdout="a" * 40),
                self.result(stdout=self.rel + "\0"), self.result(stdout=self.rel + "\0"), *tail)

    def test_read_failure_returns_error_without_printing_location(self):
        failure = subprocess.CalledProcessError(128, ["git", "sensitive-location"])
        status, output, _ = self.invoke(self.result(), failure)
        self.assertNotEqual(status, 0)
        self.assertNotIn("sensitive-location", output)
        self.assertEqual(self.local.read_bytes(), b"original\n")

    def test_concurrent_creation_keeps_new_local_record(self):
        with self.assertRaises(FileExistsError):
            self.module._install(str(self.local), b"remote\n", None)
        self.assertEqual(self.local.read_bytes(), b"original\n")

    def test_edit_during_fetch_keeps_new_data(self):
        before = self.module._state(str(self.local))
        self.local.write_bytes(b"an unexpected change\n")
        with self.assertRaises(ValueError):
            self.module._install(str(self.local), b"remote\n", before)
        self.assertEqual(self.local.read_bytes(), b"an unexpected change\n")

    def test_clean_and_dry(self):
        for dry in (True, False):
            self.module.DRY = dry
            code, _, count = self.invoke(*self.plan(self.result(), self.result(stdout=b"current\n")))
            self.assertEqual((code, count), (0, 6))
            self.assertEqual(self.local.read_bytes(), b"original\n" if dry else b"current\n")

    def test_local_edit_is_preserved_but_diff_error_fails(self):
        for diff, expected in ((1, 0), (128, 1)):
            code, _, count = self.invoke(*self.plan(self.result(diff)))
            self.assertEqual((code, count), (expected, 5))
            self.assertEqual(self.local.read_bytes(), b"original\n")


if __name__ == "__main__":
    unittest.main()
