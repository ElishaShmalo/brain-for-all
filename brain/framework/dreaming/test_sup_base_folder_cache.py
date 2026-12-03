"""brain._sup_base reads supersession's frontmatter cache for the live memory folder, and answers only while that cache
describes exactly the folder's listing.

 1 the live folder's cache has the shared name and _sup_base answers from it; a file filed later gets no answer until
   the reader runs again and saves every file, the new one included
 2 no cache for the folder: no answer
 3 another small folder is read uncached and writes no cache file
"""
# Ported 30 Nov 2026: checks the 4 Nov design (the live folder keeps the shared cache name and is saved in full on any change), with a temp folder standing in as the live one.
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import brain  # noqa: E402
import supersession  # noqa: E402


def _write(d, name, target=""):
    fm = "---\nname: %s\ndescription: x\n%s---\n" % (name, "superseded_by: %s\n" % target if target else "")
    with open(os.path.join(d, name + ".md"), "w", encoding="utf-8") as fh:
        fh.write(fm + "body of %s, long enough to be a memory\n" % name)


class SupBaseFolderCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        # supersession calls ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/memory the live folder; home is pointed at the temp folder so a
        # temp memory folder is the live one and the cache it writes lands in the temp dreaming folder, never the real one
        self.home = os.path.join(self.tmp, "home")
        self.mem = os.path.join(self.home, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "memory")
        self.here = os.path.join(self.tmp, "dreaming")
        os.makedirs(self.mem)
        os.makedirs(self.here)
        self.saved = (brain.MEM, brain.SUPERSEDED_INDEX, supersession.HERE)
        self.saved_env = {k: os.environ.get(k) for k in ("HOME", "USERPROFILE")}
        os.environ["HOME"] = os.environ["USERPROFILE"] = self.home
        brain.MEM = self.mem
        brain.SUPERSEDED_INDEX = os.path.join(self.here, "superseded.tsv")
        open(brain.SUPERSEDED_INDEX, "w").close()
        supersession.HERE = self.here
        brain._SUPROWC.clear()

    def tearDown(self):
        brain.MEM, brain.SUPERSEDED_INDEX, supersession.HERE = self.saved
        for k, v in self.saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        brain._SUPROWC.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _base(self):
        rows, _now = brain._sup_rows(supersession)
        return brain._sup_base(supersession, rows)

    def test_reads_the_live_folder_cache_and_follows_a_new_file(self):
        _write(self.mem, "old_rule_2026_01_01", "new_rule_2026_01_02")
        _write(self.mem, "new_rule_2026_01_02")
        _write(self.mem, "plain_note_2026_01_03")
        supersession._frontmatter_targets(self.mem)
        path = supersession._fm_cache_path(self.mem, 3)
        self.assertEqual(path, os.path.join(self.here, supersession._FM_CACHE_NAME))
        self.assertTrue(os.path.exists(path))
        got = self._base()
        self.assertIsNotNone(got)
        ptr, inv = got
        self.assertEqual(ptr.get("old_rule_2026_01_01.md"), ("new_rule_2026_01_02", ""))
        self.assertNotIn("plain_note_2026_01_03.md", ptr)
        self.assertNotIn(os.path.normcase("plain_note_2026_01_03"), inv)
        # filed after the cache was written: the cache no longer describes the listing, so no answer from it ...
        _write(self.mem, "later_rule_2026_01_04", "plain_note_2026_01_03")
        self.assertIsNone(self._base())
        # ... until the reader runs again, which saves every file, the new one included
        supersession._frontmatter_targets(self.mem)
        got = self._base()
        self.assertIsNotNone(got)
        ptr, inv = got
        self.assertEqual(ptr.get("later_rule_2026_01_04.md"), ("plain_note_2026_01_03", ""))
        self.assertEqual(ptr.get("old_rule_2026_01_01.md"), ("new_rule_2026_01_02", ""))
        self.assertIn(os.path.normcase("plain_note_2026_01_03"), inv)

    def test_no_cache_for_this_folder_answers_none(self):
        _write(self.mem, "old_rule_2026_01_01", "new_rule_2026_01_02")
        self.assertIsNone(self._base())

    def test_another_small_folder_writes_no_cache(self):
        other = os.path.join(self.tmp, "scratch_memory")
        os.makedirs(other)
        _write(other, "old_rule_2026_01_01", "new_rule_2026_01_02")
        _write(other, "new_rule_2026_01_02")
        self.assertIsNone(supersession._fm_cache_path(other, 2))
        self.assertEqual(supersession._frontmatter_targets(other), {"old_rule_2026_01_01": "new_rule_2026_01_02"})
        self.assertEqual(os.listdir(self.here), ["superseded.tsv"])
        brain.MEM = other
        self.assertIsNone(self._base())


if __name__ == "__main__":
    unittest.main()
