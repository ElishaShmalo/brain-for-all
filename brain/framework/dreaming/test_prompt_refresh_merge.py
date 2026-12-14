"""Offline checks for the archive refresh and merge commands."""
from collections import Counter
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


def load_file(name):
    path = Path(__file__).with_name(name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    with patch.object(sys, "argv", [str(path)]):
        spec.loader.exec_module(mod)
    return mod


class MergeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.m = load_file("shard_prompt_archive")
        self.live = self.root / "ledger.jsonl"
        self.archive = self.root / "archive"
        self.archive.mkdir()
        self.m.LIVE = str(self.live)
        self.m.ARCHIVE = str(self.archive)

    def run_merge(self, lines, *options):
        self.live.write_text("".join(row + "\n" for row in lines), encoding="utf-8")
        with patch.object(sys, "argv", ["archive", *options]), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return self.m.main()

    def rows(self):
        return Counter(row for rows in self.m.existing_shards().values() for row in rows)

    def test_non_objects_are_undated(self):
        lines = ['"a"', 'null', '7', '[]', 'false', 'invalid']
        self.assertEqual(0, self.run_merge(lines))
        self.assertEqual(lines, self.m.existing_shards()["UNDATED"])

    def test_union_is_idempotent_and_check_stays_strict(self):
        old, shared, new = [json.dumps({"ts": "2026-05-15", "p": text}, ensure_ascii=False)
                            for text in ("old", "a\u2028b", "new")]
        previous = [old, old, shared, "undated"]
        current = [shared, new, shared]
        self.assertEqual(self.run_merge(previous), 0)
        self.assertEqual(self.run_merge(current, "--union-existing"), 0)
        self.assertEqual(self.rows(), Counter(previous) | Counter(current))
        before = {p: p.read_bytes() for p in self.archive.iterdir()}
        self.assertEqual(self.run_merge(current, "--union-existing"), 0)
        self.assertEqual(self.run_merge(current, "--union-existing", "--check"), 1)
        self.assertEqual(before, {p: p.read_bytes() for p in self.archive.iterdir()})

    def test_new_month_is_split_even_in_union_mode(self):
        self.m.PART_CAP = 84
        lines = [json.dumps({"ts": f"2026-03-{i:02d}", "item": "z" * 15}) for i in range(1, 8)]
        self.assertEqual(self.run_merge(lines, "--union-existing"), 0)
        self.assertGreater(len(self.m.existing_shards()), 1)
        self.assertEqual(self.rows(), Counter(lines))


@unittest.skipUnless(shutil.which("git"), "needs local Git")
class LocalRefreshTests(unittest.TestCase):
    """Build a local bare repository and an independent working tree. No external remote."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.m = load_file("fetch_prompt_shards")
        self.m.REPO = str(self.root / "client")
        self.publisher = self.root / "publisher"
        self.path = Path(self.m.REL) / "PROMPTS_2026-03.jsonl"
        self.client = Path(self.m.REPO)
        self.local = self.client / self.path
        self.remote = self.publisher / self.path
        repo = self.root / "local.git"
        dirs = (self.publisher, self.client, repo)
        for directory in dirs:
            directory.mkdir()
        clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        clean.update(GIT_ALLOW_PROTOCOL="file", GIT_CONFIG_NOSYSTEM="1",
                     GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
        env = patch.dict(os.environ, clean, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.git(repo, "init", "--bare", "-q")
        for directory in dirs[:2]:
            self.git(directory, "init", "-q")
            self.git(directory, "remote", "add", "origin", str(repo))
        self.git(self.publisher, "commit", "--allow-empty", "-m", "empty")
        self.publish()
        self.pull()
        self.remote.parent.mkdir(parents=True)
        self.remote.write_bytes(b"remote-one\n")
        self.publish_new()

    def git(self, where, *args):
        subprocess.run(["git", "-C", str(where), "-c", "user.name=Test",
                        "-c", "user.email=test@example.invalid", *args],
                       check=True, capture_output=True)

    def publish(self):
        self.git(self.publisher, "push", "origin", "HEAD:refs/heads/main")

    def publish_new(self):
        self.git(self.publisher, "add", "--", str(self.path))
        self.git(self.publisher, "commit", "-m", "sample")
        self.publish()

    def pull(self):
        self.git(self.client, "fetch", "origin", "main")
        self.git(self.client, "checkout", "--detach", "origin/main")

    def refresh(self):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
            return self.m.main(), stream.getvalue()

    def test_new_untracked_or_ignored_local_shard_is_preserved(self):
        self.local.parent.mkdir(parents=True)
        self.local.write_bytes(b"unsaved-local\n")
        for ignored in (False, True):
            with self.subTest(ignored=ignored):
                if ignored:
                    (self.client / ".gitignore").write_bytes(b"*.jsonl\n")
                status, output = self.refresh()
                self.assertEqual(self.local.read_bytes(), b"unsaved-local\n")
                self.assertNotEqual(status, 0)
                self.assertIn("local", output.lower())

    def test_refresh_adds_a_new_shard_and_is_repeatable(self):
        self.assertEqual(self.refresh()[0], 0)
        self.assertEqual(self.local.read_bytes(), self.remote.read_bytes())
        self.assertEqual(self.refresh()[0], 0)
        self.assertEqual(self.local.read_bytes(), self.remote.read_bytes())

    def test_narrow_fetch_uses_the_fetched_commit(self):
        self.pull()
        self.remote.write_bytes(b"newer\n")
        self.publish_new()
        self.git(self.client, "config", "remote.origin.fetch",
                 "+refs/heads/other:refs/remotes/origin/other")
        self.assertEqual(self.refresh()[0], 0)
        self.assertEqual(self.local.read_bytes(), b"newer\n")

    def test_dry_conflict_keeps_the_local_shard(self):
        self.local.parent.mkdir(parents=True)
        self.local.write_bytes(b"work-in-progress\n")
        self.m.DRY = True
        self.assertNotEqual(self.refresh()[0], 0)
        self.assertEqual(self.local.read_bytes(), b"work-in-progress\n")

    def test_tracked_local_edit_is_kept(self):
        self.pull()
        self.local.write_bytes(b"locally-modified\n")
        self.assertEqual(self.refresh()[0], 0)
        self.assertEqual(self.local.read_bytes(), b"locally-modified\n")

    def test_clean_tracked_update_keeps_neighboring_files(self):
        self.pull()
        self.remote.write_bytes(b"remote-two\n")
        self.publish_new()
        saved = self.local.with_name(self.local.name + ".fetch_tmp")
        saved.write_bytes(b"not-owned-by-this-run")
        self.assertEqual(self.refresh()[0], 0)
        self.assertEqual(self.local.read_bytes(), self.remote.read_bytes())
        self.assertEqual(saved.read_bytes(), b"not-owned-by-this-run")


if __name__ == "__main__":
    unittest.main()
