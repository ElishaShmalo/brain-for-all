#!/usr/bin/env python3
"""Tests for supersede_inbox_merge.py: the dream's section K verdicts reach supersede_judged.tsv, and
schema_supersede.load_judged reads them back. Temp folders only; nothing live is touched."""
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import supersede_inbox_merge as K  # noqa: E402


def memory(mem, slug, front=""):
    with io.open(os.path.join(mem, slug + ".md"), "w", encoding="utf-8") as fh:
        fh.write("---\nname: %s\ndescription: x\n%s---\n\nbody\n" % (slug, front))


class SupersedeInbox(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="kinbox_")
        self.mem = os.path.join(self.d, "memory")
        self.inbox = os.path.join(self.d, "inbox")
        os.makedirs(self.mem)
        os.makedirs(self.inbox)
        self.cands = os.path.join(self.d, "supersede_candidates.tsv")
        self.judged = os.path.join(self.d, "supersede_judged.tsv")
        with io.open(self.cands, "w", encoding="utf-8") as fh:
            fh.write("slug\tcorrection_phrase\nnew_a\twas wrong\nnew_b\tturned out\nnew_c\tcorrected\nnew_d\tx\n")
        for s in ("new_a", "new_b", "new_c", "new_d", "unlisted"):
            memory(self.mem, s)
        memory(self.mem, "old_a", "superseded_by: new_a\n")
        memory(self.mem, "old_d")                      # claimed stamped but carries no field

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def write(self, name, rows, raw=()):
        p = os.path.join(self.inbox, name)
        with io.open(p, "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r) + "\n")
            for ln in raw:
                fh.write(ln + "\n")
        return p

    def merge(self, **kw):
        return K.merge(inbox=self.inbox, judged=self.judged, candidates=self.cands, mem=self.mem, settle=0, **kw)

    def rows(self):
        with io.open(self.judged, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        self.assertEqual(lines[0] + "\n", K.HEADER)
        return [ln.split("\t") for ln in lines[1:]]

    def test_merge_checks_and_records(self):
        self.write("k_1.jsonl", [
            {"slug": "new_a", "verdict": "stamped", "older": "old_a.md", "why": "the earlier count"},
            {"slug": "new_b", "verdict": "not_stale", "why": "inline\tself-correction"},
            {"slug": "new_c", "verdict": "vague", "older": "ignored", "why": "two candidates"},
            {"slug": "new_d", "verdict": "stamped", "older": "old_d", "why": "says so"},
            {"slug": "unlisted", "verdict": "vague", "why": "x"},
            {"slug": "new_b", "verdict": "maybe", "why": "x"},
            {"slug": "new_c", "verdict": "vague", "why": " "},
        ], raw=["{half"])
        rc, out = self.merge()
        self.assertEqual(rc, 0, out)
        got = {r[0]: r for r in self.rows()}
        self.assertEqual(sorted(got), ["new_a", "new_b", "new_c"])
        self.assertEqual(got["new_a"][1:3], ["stamped", "old_a"])
        self.assertEqual(got["new_b"][1:4], ["not_stale", "", "inline self-correction"])
        self.assertEqual(got["new_c"][2], "")                     # older kept only for a stamp
        self.assertTrue(got["new_a"][5].endswith("k_1.jsonl"))
        self.assertFalse(os.path.exists(os.path.join(self.inbox, "k_1.jsonl")))
        why = open(os.path.join(self.inbox, "rejected", "k_1.jsonl.why")).read()
        for s in ("old_d carries no superseded_by naming new_d", "unlisted: not in the current candidate list",
                  "verdict 'maybe'", "empty why", "does not parse"):
            self.assertIn(s, why)

    def test_already_judged_skipped_and_clean_file_merged(self):
        self.write("k_1.jsonl", [{"slug": "new_b", "verdict": "not_stale", "why": "record"}])
        self.merge()
        self.write("k_2.jsonl", [{"slug": "new_b", "verdict": "vague", "why": "again"},
                                 {"slug": "new_c", "verdict": "vague", "why": "unsure"}])
        rc, out = self.merge()
        self.assertIn("1 verdict(s) appended", out[0])
        self.assertIn("1 already judged", out[0])
        self.assertEqual([r[0] for r in self.rows()], ["new_b", "new_c"])
        self.assertTrue(os.path.exists(os.path.join(self.inbox, "merged", "k_2.jsonl")))

    def test_dry_run_and_settle(self):
        self.write("k_1.jsonl", [{"slug": "new_b", "verdict": "not_stale", "why": "record"}])
        rc, out = self.merge(dry_run=True)
        self.assertFalse(os.path.exists(self.judged))
        self.assertTrue(os.path.exists(os.path.join(self.inbox, "k_1.jsonl")))
        rc, out = K.merge(inbox=self.inbox, judged=self.judged, candidates=self.cands, mem=self.mem, settle=600)
        self.assertIn("left for the next run", out[0])
        self.assertFalse(os.path.exists(self.judged))

    def test_empty_inbox_is_quiet(self):
        shutil.rmtree(self.inbox)
        self.assertEqual(self.merge(), (0, ["supersede_inbox_merge: nothing to merge"]))

    def test_schema_supersede_reads_the_rows(self):
        self.write("k_1.jsonl", [{"slug": "new_b", "verdict": "not_stale", "why": "record"}])
        self.merge()
        import schema_supersede
        old = schema_supersede.JUDGED
        try:
            schema_supersede.JUDGED = self.judged
            self.assertEqual(schema_supersede.load_judged(), {"new_b": "not_stale"})
        finally:
            schema_supersede.JUDGED = old


if __name__ == "__main__":
    unittest.main()
