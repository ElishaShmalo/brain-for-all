"""Offline regression tests for the two literature commands and the integrator's glob."""
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent


class Inbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.inbox = self.base / "inbox for drafts"
        self.lit = self.base / "literature"

    def scripts(self, **overrides):
        env = dict(MATHBRAIN_INBOX="", MATH_BRAIN_INBOX="", MATH_BRAIN_BUILD="",
                   BRAIN_LITERATURE_DIR=str(self.lit), HOME=str(self.base), USERPROFILE=str(self.base))
        env.update({key: str(value) for key, value in overrides.items()})
        with patch.dict(os.environ, env):
            return [runpy.run_path(str(HERE / name)) for name in
                    ("literature_to_drafts.py", "literature_license.py")]

    def check_locations(self, expected, **env):
        for script in self.scripts(**env):
            self.assertEqual(Path(script["INBOX"]), expected)

    def test_same_default(self):
        self.check_locations(self.base / "math-brain-inbox" / "literature-lane")

    def test_custom_root(self):
        self.check_locations(self.inbox / "literature-lane", MATH_BRAIN_INBOX=self.inbox,
                             MATH_BRAIN_BUILD=self.base / "another" / "build")

    def test_build_sibling(self):
        self.check_locations(self.base / "builds" / "math-brain-inbox" / "literature-lane",
                             MATH_BRAIN_BUILD=str(self.base / "builds" / "checkout") + os.sep)

    def test_existing_exact_override(self):
        exact = self.inbox / "existing"
        self.check_locations(exact, MATHBRAIN_INBOX=exact)
        self.check_locations(exact, MATHBRAIN_INBOX=exact, MATH_BRAIN_INBOX=self.base)

    def test_brain_data_inbox(self):
        # the package's own layout: brain-data/inbox in the brain folder, where the integrator looks first
        build = self.base / "brain"
        (build / "brain-data" / "inbox").mkdir(parents=True)
        self.check_locations(build / "brain-data" / "inbox" / "literature-lane", MATH_BRAIN_BUILD=build)
        self.check_locations(self.inbox / "literature-lane", MATH_BRAIN_INBOX=self.inbox, MATH_BRAIN_BUILD=build)

    def test_writer_reader_and_glob_agree(self):
        writer, reader = self.scripts(MATH_BRAIN_INBOX=self.inbox)
        papers = self.lit / "text" / "mathematics"
        papers.mkdir(parents=True)
        licenses = []
        for name, license_name in (("sample", "CC0"), ("restricted", "CC-BY-NC")):
            (papers / ("arxiv_" + name + ".txt")).write_text(
                "Lemma 1. Every finite graph with at least two vertices contains two vertices of equal degree.",
                encoding="utf-8")
            licenses.append(json.dumps(dict(arxiv_id=name, license=license_name)))
        (self.lit / "licenses.jsonl").write_text("\n".join(licenses), encoding="utf-8")
        with patch.object(sys, "argv", ["literature_to_drafts.py"]), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(writer["main"](), 0)
        found = list(self.inbox.glob("*/bundle_*.json"))
        self.assertEqual(len(found), 1)
        bundle = json.loads(found[0].read_text(encoding="utf-8"))
        self.assertEqual(bundle["author_agent"], "literature-lane")
        self.assertEqual(len(bundle["entries"]), 1)
        self.assertEqual(reader["ids_from_bundles"](), ["sample"])


if __name__ == "__main__":
    unittest.main()
