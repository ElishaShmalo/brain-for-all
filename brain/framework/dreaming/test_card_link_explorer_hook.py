"""Tests for card_link_explorer_hook.py, in a temp folder (flag and record from the environment), with made-up ids.

    python test_card_link_explorer_hook.py
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "card_link_explorer_hook.py")
A = "claim_" + "a1" * 32
B = "claim_" + "b2" * 32
C = "claim_" + "c3" * 32


def out_for(*cards):
    return "math store walk, read-only\n" + "".join(
        "[card] %s  (id: %s; claim)\n    body\n    -> cites: other (id: claim_9999aaaa)\n" % (t, i) for i, t in cards)


def post_event(cmd, stdout, session="s1", **kw):
    d = {"hook_event_name": "PostToolUse", "session_id": session, "tool_name": "Bash",
         "tool_input": {"command": cmd}, "tool_response": {"stdout": stdout, "stderr": "", "interrupted": False}}
    d.update(kw)
    return d


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="clxh_")
        self.flag = os.path.join(self.d, "CARD_LINK_EXPLORER_ON")
        io.open(self.flag, "w").close()
        self.env = dict(os.environ, CARD_LINK_EXPLORER_FLAG=self.flag,
                        CARD_LINK_EXPLORER_DIR=os.path.join(self.d, "rec"), HOME=self.d)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def run_hook(self, mode, event):
        r = subprocess.run([sys.executable, "-B", HOOK, mode], input=json.dumps(event).encode(), capture_output=True,
                           env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        t = r.stdout.decode().strip()
        return json.loads(t) if t else None

    def ctx(self, out):
        return out["hookSpecificOutput"]["additionalContext"] if out else ""

    def test_offer_once_per_new_set(self):
        rc = "python3 ~/x/math_recall.py --id "
        self.assertIsNone(self.run_hook("post", post_event(rc + A[:14], out_for((A, "Card A")))))   # one card
        o = self.run_hook("post", post_event(rc + B[:12] + " 2>/dev/null | head", out_for((B, "Card B"))))
        c = self.ctx(o)
        self.assertIn("2 cards", c)
        self.assertIn('subagent_type="card-link-explorer"', c)
        self.assertIn(A[:22], c)
        self.assertIn("Card B", c)
        # the same cards again: no offer; the link lines' ids are not counted as reads
        self.assertIsNone(self.run_hook("post", post_event(rc + A[:14] + " " + B[:14],
                                                           out_for((A, "Card A"), (B, "Card B")))))
        rec = json.load(io.open(os.path.join(self.d, "rec", "s1.json")))
        self.assertEqual([x["id"] for x in rec["cards"]], [A, B])
        # a new card: a new offer with all three
        c3 = self.ctx(self.run_hook("post", post_event(rc + C[:14], out_for((C, "Card C")))))
        self.assertIn("3 cards", c3)

    def test_not_a_card_read(self):
        self.assertIsNone(self.run_hook("post", post_event("python3 math_recall.py 'ising model'", out_for((A, "x")))))
        self.assertIsNone(self.run_hook("post", post_event("ls " + A, "")))
        ev = post_event("python3 math_recall.py --id " + A, out_for((A, "x")))
        ev["tool_name"] = "Read"
        self.assertIsNone(self.run_hook("post", ev))

    def test_subagent_reads_do_not_offer(self):
        rc = "python3 math_recall.py --id "
        for i in (A, B, C):
            ev = post_event(rc + i, out_for((i, "t")), agent_id="sub1", agent_type="card-link-explorer")
            self.assertIsNone(self.run_hook("post", ev))
        self.assertFalse(os.path.exists(os.path.join(self.d, "rec", "s1.json")))

    def test_ids_not_printed_are_not_reads(self):
        # a read sent to a file, and ids written in a heredoc for another session: nothing printed, nothing counted
        rc = "python3 math_recall.py --id %s %s > /tmp/x.txt" % (A[:14], B[:14])
        self.assertIsNone(self.run_hook("post", post_event(rc, "")))
        hd = "cat > p.txt <<'X'\npython3 math_recall.py --id %s\npython3 math_recall.py --id %s\nX" % (A[:14], C[:14])
        self.assertIsNone(self.run_hook("post", post_event(hd, "")))
        self.assertFalse(os.path.exists(os.path.join(self.d, "rec", "s1.json")))

    def test_persisted_output_is_read(self):
        big = os.path.join(self.d, "saved.txt")
        io.open(big, "w").write(out_for((A, "Card A"), (B, "Card B")))
        stdout = "<persisted-output>\nOutput too large (59KB). Full output saved to: %s\n" % big
        c = self.ctx(self.run_hook("post", post_event("math_recall.py --id %s %s" % (A[:14], B[:14]), stdout)))
        self.assertIn("Card A", c)
        self.assertIn(B[:22], c)

    def test_start_hands_the_cards(self):
        rc = "python3 math_recall.py --id "
        self.run_hook("post", post_event(rc + A, out_for((A, "Card A"))))
        self.run_hook("post", post_event(rc + B, out_for((B, "Card B"))))
        self.assertIsNone(self.run_hook("start", {"session_id": "s1", "agent_id": "x", "agent_type": "Explore"}))
        o = self.run_hook("start", {"hook_event_name": "SubagentStart", "session_id": "s1", "agent_id": "x9",
                                    "agent_type": "card-link-explorer"})
        c = self.ctx(o)
        self.assertEqual(o["hookSpecificOutput"]["hookEventName"], "SubagentStart")
        self.assertIn(A, c)
        self.assertIn("Card B", c)
        self.assertIn("card_link_write.py", c)
        self.assertIsNone(self.run_hook("start", {"session_id": "other", "agent_type": "card-link-explorer"}))

    def test_flag_off_is_silent(self):
        os.remove(self.flag)
        rc = "python3 math_recall.py --id "
        self.run_hook("post", post_event(rc + A, out_for((A, "Card A"))))
        self.assertIsNone(self.run_hook("post", post_event(rc + B, out_for((B, "Card B")))))
        self.assertFalse(os.path.exists(os.path.join(self.d, "rec")))

    def test_bad_input_is_silent(self):
        r = subprocess.run([sys.executable, "-B", HOOK, "post"], input=b"not json", capture_output=True, env=self.env)
        self.assertEqual((r.returncode, r.stdout), (0, b""))


if __name__ == "__main__":
    unittest.main(verbosity=1)
