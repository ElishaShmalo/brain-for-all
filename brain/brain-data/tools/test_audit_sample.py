#!/usr/bin/env python3
"""Tests for audit_sample.py. Every root is a temporary folder set by environment variable; the only live files read
are the integration ledger and the bundles it names (read-only, for the label test), and that test is skipped when
they are absent. No real claude session runs: a fake binary is set by CLAUDE_BIN."""
import datetime as dt
import fcntl
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import audit_sample as A  # noqa: E402

LIVE_LEDGER = os.path.expanduser("~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/population/integration_ledger.jsonl")
LIVE_INBOX = os.path.expanduser("~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/inbox")
ENV_KEYS = [k for k in dir(A.Cfg) if not k.startswith("_")]

FAKE_CLAUDE = r'''#!/usr/bin/env python3
import json, os, re, signal, sys, time, uuid
plan = json.load(open(os.environ["FAKE_PLAN"]))
prompt = sys.stdin.read()
calls = plan["calls"]
n = int(open(calls).read()) + 1 if os.path.exists(calls) else 1
open(calls, "w").write(str(n))
with open(plan["argv_log"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
sid = str(uuid.uuid4())
proj = os.path.join(os.environ["AUDIT_PROJECTS_DIR"], re.sub(r"[^A-Za-z0-9]", "-", os.getcwd()))
os.makedirs(proj, exist_ok=True)
open(os.path.join(proj, sid + ".jsonl"), "w").write("{}\n")
os.makedirs(os.path.join(proj, "memory"), exist_ok=True)
os.makedirs(os.path.join(os.environ["AUDIT_SESSION_ENV_DIR"], sid), exist_ok=True)
if plan.get("idle_file_on_call") == n:
    open(plan["idle_file"], "w").write("5")
if plan.get("kill_parent_on_call") == n:
    os.kill(os.getppid(), signal.SIGKILL)
    time.sleep(1)
    sys.exit(1)
if plan.get("limit"):
    # the plan's weekly limit (W49, 4 Dec): refused before the first turn, api_error_status 429
    print(json.dumps({"session_id": sid, "num_turns": 1, "total_cost_usd": 0, "is_error": True, "api_error_status": 429,
                      "result": "You've hit your weekly limit - resets 5am"}))
    sys.exit(1)
if plan.get("fail") or n in plan.get("fail_calls", []):
    # a usage limit before the first turn: nothing done, nothing spent
    sys.stderr.write("usage limit\n")
    print(json.dumps({"session_id": sid, "num_turns": 0, "total_cost_usd": 0, "is_error": True,
                      "result": "usage limit"}))
    sys.exit(1)
if n in plan.get("error_calls", []):
    # worked, wrote a verdict, then ran out of budget: a real session that ended in error
    json.dump({"verdict": "FAIL", "why": "x", "witness": "p. 2 says 3"}, open("verdict.json", "w"))
    print(json.dumps({"session_id": sid, "num_turns": 30, "total_cost_usd": 6.01, "is_error": True,
                      "subtype": "error_max_budget_usd"}))
    sys.exit(1)
if plan.get("sleep"):
    time.sleep(plan["sleep"])
v = {"verdict": plan.get("default", "PASS"), "why": "fine", "witness": "", "source_read": ["p. 1"], "minutes": 3}
for r in plan.get("rules", []):
    if r["match"] in prompt:
        v.update(r["set"])
open("AUDIT.md", "w").write("checked\n")
json.dump(v, open("verdict.json", "w"))
print(json.dumps({"session_id": sid, "num_turns": 2, "total_cost_usd": 0.0, "is_error": False}))
'''

FAKE_IOREG = '''#!/bin/sh
v=$(cat "%s")
echo '    | |   "HIDIdleTime" = '"${v}"'000000000'
'''

STUB_BRAIN = '''#!/usr/bin/env python3
import json, os, sys
open(os.environ["STUB_BRAIN_LOG"], "a").write(json.dumps(sys.argv[1:]) + "\\n")
'''

LABEL = ("STATUS: checked (Audited 2026-11-26 by an independent agent: re-derived the bound on (0, 1] and "
         "checked (2.3); `~/research/masters_projects/checks/audits/x/check.py` (checks commit abc1234)).")


def entry(ns, name, statement, claude=False, title=None):
    return {"key": name, "namespace": ns, "logical_name": name, "kind": "concept", "title": title or name.upper(),
            "statement": statement, "proof_text": None, "assumptions": [], "domain": "testing",
            "source": {"source_id": "own-work:masters-brain:x" if claude else "rederived:masters-brain",
                       "url": "urn:masters-brain:book:fixture", "license": "owner-own-work (attributed, not reproduced)",
                       "revision": "written 2026-11-26; origin claude" if claude else "read 2026-11-26; citation given",
                       "excerpt": None}}


def page_stmt(i, extra=""):
    return ("Fixture page entry P%02d%s: the constant equals %d.75 at b = 12 (Ref [4], p. 17, Eq. (2.3), 1999)."
            % (i, extra, 3 + i))


def claude_stmt(i):
    return "Fixture claude entry C%02d holds for n = 41.\n\n%s\n\nBody of C%02d." % (i, LABEL, i)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="auditsample_test_")
        self.saved = dict(os.environ)
        self.root = os.path.join(self.tmp, "audit-sample")
        self.inbox = os.path.join(self.tmp, "inbox")
        self.ledger_in = os.path.join(self.tmp, "integration_ledger.jsonl")
        self.idle_file = os.path.join(self.tmp, "idle")
        open(self.idle_file, "w").write("4000")
        self.ioreg = self._script("ioreg", FAKE_IOREG % self.idle_file)
        self.claude = self._script("claude", FAKE_CLAUDE)
        self.brain = self._script("brain.py", STUB_BRAIN)
        self.plan_path = os.path.join(self.tmp, "plan.json")
        self.calls = os.path.join(self.tmp, "calls")
        self.argv_log = os.path.join(self.tmp, "argv.log")
        self.plan({})
        os.environ.update({
            "AUDIT_SAMPLE_ROOT": self.root, "AUDIT_INTEGRATION_LEDGER": self.ledger_in, "AUDIT_INBOX": self.inbox,
            "AUDIT_DREAM_LOCK": os.path.join(self.tmp, "dream.lock"),
            "AUDIT_PROJECTS_DIR": os.path.join(self.tmp, "projects"), "AUDIT_BRAIN_PY": self.brain,
            "STUB_BRAIN_LOG": os.path.join(self.tmp, "brain.log"), "AUDIT_IOREG": self.ioreg,
            "CLAUDE_BIN": self.claude, "FAKE_PLAN": self.plan_path, "AUDIT_PY": sys.executable,
            "AUDIT_SOURCE_DIRS": os.path.join(self.tmp, "library"),
            "AUDIT_LIBRARY_PY": os.path.join(self.tmp, "library.py"),
            "AUDIT_SESSION_ENV_DIR": os.path.join(self.tmp, "session-env"),
            "AUDIT_FRAME_START": "2000-01-01T00:00:00"})
        os.environ.pop("AUDIT_EXTRA_DENY", None)
        os.environ.pop("AUDIT_KILL_MIN", None)
        os.environ.pop("AUDIT_NO_MEMORY", None)
        os.environ.pop("AUDIT_READ_ANYWHERE", None)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.saved)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _script(self, name, text):
        p = os.path.join(self.tmp, "bin", name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write(text)
        os.chmod(p, 0o755)
        return p

    def plan(self, d):
        d = dict({"calls": self.calls, "argv_log": self.argv_log, "idle_file": self.idle_file}, **d)
        json.dump(d, open(self.plan_path, "w"))

    def bundle(self, name, entries, t, skipped=(), status="ingested"):
        os.makedirs(os.path.join(self.inbox, "masters-brain"), exist_ok=True)
        json.dump({"spec": "mathbrain-draft-v1", "entries": entries, "relations": []},
                  open(os.path.join(self.inbox, "masters-brain", name), "w"))
        with open(self.ledger_in, "a") as f:
            f.write(json.dumps({"ts": t.strftime("%Y-%m-%dT%H:%M:%S"), "draft": "masters-brain/" + name,
                                "status": status, "entries": len(entries), "skipped": list(skipped)}) + "\n")

    def fixture(self, n_claude, n_page, days_ago=2):
        t = A.now() - dt.timedelta(days=days_ago)
        self.bundle("bundle_claude.json", [entry("ns", "c%02d" % i, claude_stmt(i), True) for i in range(n_claude)], t)
        self.bundle("bundle_page.json", [entry("ns", "p%02d" % i, page_stmt(i)) for i in range(n_page)], t)

    def rows(self):
        return A.ledger_rows()

    def sh(self, *args, env=None):
        return subprocess.run(["/bin/zsh", os.path.join(HERE, "audit_sample.sh")] + list(args),
                              capture_output=True, text=True, env=dict(os.environ, **(env or {})), timeout=300)

    def py(self, *args, timeout=300):
        return subprocess.run([sys.executable, os.path.join(HERE, "audit_sample.py")] + list(args),
                              capture_output=True, text=True, timeout=timeout)

    def shell_log(self):
        try:
            return open(os.path.join(self.root, "logs", "audit_sample.log")).read()
        except OSError:
            return ""


class TestFrame(Base):
    def test_frame_rules(self):
        now = A.now()
        self.bundle("bundle_old.json", [entry("ns", "old", page_stmt(90))], now - dt.timedelta(days=9))
        self.bundle("bundle_a.json", [entry("ns", "p01", page_stmt(1, " v1")), entry("ns", "p02", page_stmt(2, " v1")),
                                      entry("ns", "p03", page_stmt(3)), entry("ns", "c01", claude_stmt(1), True),
                                      entry("ns", "pub", "Publication record. Someone (1999): A book.")],
                    now - dt.timedelta(days=3))
        self.bundle("bundle_a-fix1.json", [entry("ns", "p01", page_stmt(1, " v2")),
                                           entry("ns", "p02", page_stmt(2, " vbad"))], now - dt.timedelta(days=2),
                    skipped=["CONFLICT math:ns:p02 (statement differs from stored; left for QA)"])
        self.bundle("bundle_rej.json", [entry("ns", "rej", page_stmt(7))], now - dt.timedelta(days=1), status="rejected")
        A.append({"run": "2026-W40", "stage": "sampled", "card": "c01", "lid": "math:ns:p03", "stratum": "page"})
        A.append({"run": "2026-W40", "stage": "selected"})
        frame, left = A.build_frame(now, 7, A.prior_lids())
        lids = {c["lid"]: c for c in frame}
        self.assertEqual(sorted(lids), ["math:ns:c01", "math:ns:p01", "math:ns:p02"])
        self.assertIn(" v2", lids["math:ns:p01"]["entry"]["statement"])          # latest landed revision
        self.assertEqual(lids["math:ns:p01"]["draft"], "masters-brain/bundle_a-fix1.json")
        self.assertIn(" v1", lids["math:ns:p02"]["entry"]["statement"])          # skipped there: the old one stands
        self.assertEqual(lids["math:ns:c01"]["stratum"], "claude")
        self.assertEqual(lids["math:ns:p01"]["stratum"], "page")
        self.assertEqual(left, {"publication_record": 1, "sampled_before": 1, "before_frame_start": 0})

    def test_frame_start(self):
        now = A.now()
        self.bundle("bundle_mig.json", [entry("ns", "m%d" % i, page_stmt(i)) for i in range(4)],
                    now - dt.timedelta(days=5))
        self.bundle("bundle_new.json", [entry("ns", "n1", page_stmt(1))], now - dt.timedelta(days=1))
        os.environ["AUDIT_FRAME_START"] = A.stamp(now - dt.timedelta(days=3))
        frame, left = A.build_frame(now, 7)
        self.assertEqual([c["lid"] for c in frame], ["math:ns:n1"])
        self.assertEqual(left["before_frame_start"], 4)
        run = A.select(seed="x")
        self.assertEqual(A.load_sample(run)["left_out"]["before_frame_start"], 4)
        self.assertEqual(A.Cfg().frame_start, os.environ["AUDIT_FRAME_START"])
        os.environ.pop("AUDIT_FRAME_START")
        self.assertEqual(A.CFG.frame_start, "2026-11-25T00:00:00")     # the default: after the 22 Nov migration

    def test_short_stratum_filled_and_logged(self):
        self.fixture(2, 12)
        run = A.select(seed="2026-W48")
        smp = A.load_sample(run)
        st = [c["stratum"] for c in smp["cards"]]
        self.assertEqual((st.count("claude"), st.count("page")), (2, 8))
        self.assertEqual(len(smp["plants"]), 2)                                   # 10 cards -> 2 plants
        self.assertTrue(any("claude short by 3; filled 3 from page" in n for n in smp["notes"]))
        self.assertTrue(any(r.get("stage") == "note" and "filled 3" in r.get("text", "") for r in self.rows()))
        lids = [c["lid"] for c in smp["cards"]]
        self.assertTrue(all(p["lid"] not in lids for p in smp["plants"]))
        self.assertEqual(sorted(c["n"] for c in smp["cards"] + smp["plants"]), list(range(1, 13)))
        self.assertEqual(sum(1 for r in self.rows() if r.get("stage") == "sampled"), 10)
        self.assertEqual(sum(1 for r in self.rows() if r.get("stage") == "planted"), 2)

    def test_seeded_and_never_resampled(self):
        self.fixture(6, 6)
        r1 = A.select(seed="2026-W48")
        first = sorted(c["lid"] for c in A.load_sample(r1)["cards"])
        r2 = A.select(seed="2026-W48")                  # same seed, new run id: nothing drawn twice
        self.assertEqual(r2, "2026-W48-b")
        second = [c["lid"] for c in A.load_sample(r2)["cards"]]
        self.assertFalse(set(first) & set(second))
        # the draw is fixed by the seed
        shutil.rmtree(self.root)
        r3 = A.select(seed="2026-W48")
        self.assertEqual(sorted(c["lid"] for c in A.load_sample(r3)["cards"]), first)

    def test_one_plant_under_ten(self):
        self.fixture(3, 6)                              # 3 + 5 drawn, the one page entry left is the plant
        smp = A.load_sample(A.select(seed="x"))
        self.assertEqual(len(smp["cards"]), 8)
        self.assertEqual(len(smp["plants"]), 1)
        self.assertTrue(any("claude short by 2; nothing left" in n for n in smp["notes"]))


class TestLabel(Base):
    def test_forms(self):
        cases = {
            "Claim.\n\n" + LABEL + "\n\nBody.": "Claim.\n\nBody.",
            "TECHNIQUE CARD (" + LABEL[:-1] + ").\n\nHow.": "TECHNIQUE CARD.\n\nHow.",
            "ATTEMPT RECORD (" + LABEL[:-1] + "). Method: tried. Result: no.": "ATTEMPT RECORD. Method: tried. Result: no.",
            "Measured 2026-11-26 on x.py (" + LABEL[:-1] + "):\n\nData.": "Measured 2026-11-26 on x.py:\n\nData.",
            "QUESTION (masters brain; " + LABEL[:-1] + ").\n\nQ?": "QUESTION (masters brain).\n\nQ?",
            "A.\n\n" + LABEL + "\n\nB.\n\n" + LABEL.replace("checked", "literature") + "\n\nC.": "A.\n\nB.\n\nC.",
            "No label here (Audited is a word).": "No label here (Audited is a word).",
        }
        for src, want in cases.items():
            self.assertEqual(A.strip_label(src), want, src[:40])

    def test_unclosed_label_runs_to_paragraph_end(self):
        s = "Claim.\n\nSTATUS: checked (Audited 2026-11-26 by an independent agent: an unclosed ( here.\n\nBody."
        self.assertEqual(A.strip_label(s), "Claim.\n\nBody.")

    def test_origin_dropped(self):
        self.assertEqual(A.strip_origin("written 2026-11-26; origin claude"), "written 2026-11-26")
        self.assertEqual(A.strip_origin("written 2026-10-24; origin unrecorded"), "written 2026-10-24")
        self.assertEqual(A.strip_origin("read 2026-11-08"), "read 2026-11-08")

    def test_prompt_is_blind(self):
        e = entry("masters.x", "secret-logical-name", claude_stmt(1), True)
        t = A.build_prompt(A.render_card(e), "/x/audit-sample/2026-W48/3fa9c0d1")
        for w in ("Audited", "independent agent", "origin claude", "secret-logical-name", "masters.x", "bundle_",
                  "second", "stratum", "planted", "first audit", "checks/audits", "license", "revision", "written 20",
                  "masters brain research"):
            self.assertNotIn(w, t)
        self.assertIn("Fixture claude entry C01 holds for n = 41.", t)

    def test_shown_path(self):
        self.fixture(2, 2)
        A.do_run(gates=False)
        run = A.runs()[0]
        for r in self.rows():
            if r.get("stage") == "started":
                self.assertRegex(r["folder"], r"\A[0-9a-f]{8}\Z")
                prompt = open(os.path.join(self.root, run, r["folder"], "PROMPT.md")).read()
                paths = set(re.findall(re.escape(self.root) + r"[^\s`'\"]*", prompt))
                self.assertEqual(paths, {os.path.join(self.root, run, r["folder"]) + p for p in ("", ".")} & paths)
                self.assertTrue(paths)

    @unittest.skipUnless(os.path.exists(LIVE_LEDGER), "no live integration ledger")
    def test_live_claude_entries(self):
        """Read-only: the 76 Claude entries landed 26 Nov 00:00 to 27 Nov 15:00:24 show no audit words."""
        os.environ["AUDIT_INTEGRATION_LEDGER"] = LIVE_LEDGER
        os.environ["AUDIT_INBOX"] = LIVE_INBOX
        rows = A.landed_rows(dt.datetime(2026, 11, 26), dt.datetime(2026, 11, 27, 15, 0, 24))
        rows = [r for r in rows if os.path.exists(os.path.join(LIVE_INBOX, r["draft"]))]
        if not rows:     # the counts below are the original brain's; another install's ledger has none of these days
            self.skipTest("the ledger holds no bundle landed 26-27 Nov 2026 that its inbox still has")
        n = 0
        for r in rows:
            b = json.load(open(os.path.join(LIVE_INBOX, r["draft"]), encoding="utf-8"))
            for e in b["entries"]:
                if A.stratum_of(e) != "claude":
                    continue
                n += 1
                t = A.build_prompt(A.render_card(e), "/x/1")
                self.assertNotIn("Audited", t, r["draft"])
                self.assertNotIn("independent agent", t, r["draft"])
                self.assertNotIn("origin claude", t, r["draft"])
                card = t.split("---- the card ----", 1)[1]       # the fixed instructions name AUDIT.md
                self.assertIsNone(re.search(r"(?i)audit", card), r["draft"])
        self.assertEqual(n, 76)

    @unittest.skipUnless(os.path.exists(LIVE_LEDGER), "no live integration ledger")
    def test_live_all_labels_go(self):
        """Read-only: in every landed entry, no 'STATUS: ... (Audited' survives the stripper."""
        os.environ["AUDIT_INTEGRATION_LEDGER"] = LIVE_LEDGER
        os.environ["AUDIT_INBOX"] = LIVE_INBOX
        rows = A.landed_rows(dt.datetime(2000, 1, 1), dt.datetime(2026, 11, 27, 15, 0, 24))
        rows = [r for r in rows if os.path.exists(os.path.join(LIVE_INBOX, r["draft"]))]
        if not rows:     # as above: only the original brain's ledger reaches back before 27 Nov 2026
            self.skipTest("the ledger holds no bundle landed before 27 Nov 2026 that its inbox still has")
        total = 0
        for r in rows:
            b = json.load(open(os.path.join(LIVE_INBOX, r["draft"]), encoding="utf-8"))
            for e in b["entries"]:
                total += 1
                card = A.render_card(e)
                self.assertIsNone(A.LABEL_HEAD.search(card), r["draft"])
                # no mention of an audit is left in either stratum (no legitimate math use of the word was found)
                self.assertIsNone(re.search(r"(?i)audit|independent agent", card), r["draft"])
        self.assertGreater(total, 1000)


class TestRedact(Base):
    def test_sentences_parens_items(self):
        s = ("The bound is 3/4 for b = 2. The independent audit (checks commit abc) re-derived it. "
             "It holds on (0, 1] (the audit found eq. (16), p. 6) for all q.\n"
             "Evidence.\n- Audited 2026-11-08 by an independent agent: fine.\n- Numerics at L = 8 agree.\n"
             "Script: `~/research/masters_projects/checks/audits/x/c.py`.")
        want = ("The bound is 3/4 for b = 2. [...] It holds on (0, 1] [...] for all q.\n"
                "Evidence.\n- [...]\n- Numerics at L = 8 agree.\n[...]")
        self.assertEqual(A.redact(s, claim=True), want)

    def test_claim_is_kept(self):
        s = "Combining c = 4^g with the audited genus bounds, c is not rational (see the audit). Next an auditor did it."
        self.assertEqual(A.redact(s, claim=True), "Combining c = 4^g with the genus bounds, c is not rational [...]. [...]")
        self.assertEqual(A.redact("A and the auditor's rerun shows B.", claim=True), "A and the [...] rerun shows B.")
        self.assertEqual(A.redact("Own-work draft; unaudited.\n\nClaim.", claim=True), "\n\nClaim.")

    def test_same_in_both_strata_and_logged(self):
        body = "Claim 7.\n\nThe audit reproduced it.\n\nMore."
        a = A.render_card(entry("ns", "a", body, claude=True))
        b = A.render_card(entry("ns", "a", body, claude=False))
        self.assertIn("Claim 7.\n\n[...]\n\nMore.", a)
        self.assertIn("Claim 7.\n\n[...]\n\nMore.", b)
        st = {}
        A.render_card(entry("ns", "a", body), None, st)
        self.assertEqual(st["redacted_chars"], len("The audit reproduced it.") - len("[...]"))
        self.assertEqual(A.redact("No mention here (0, 1]."), "No mention here (0, 1].")

    def test_ledger_rows_carry_the_count(self):
        self.fixture(3, 6)
        run = A.select(seed="x")
        rows = [r for r in self.rows() if r.get("stage") in ("sampled", "planted")]
        self.assertTrue(all("redacted_chars" in r for r in rows))
        self.assertTrue(all(isinstance(r["redacted_chars"], int) and r["redacted_chars"] >= 0 for r in rows))
        self.assertIn("Known limit", A.write_report(run))


class TestPlant(Base):
    S = ("By Thm 4.2 on p. 17 and Eq. (11.7.17), see [3, Sec. 2] and arXiv:0705.1045 (2007-05-08, Baxter 1982), "
         "`check_7.py` at commit e6477c9: the gap is 0.6931 for T_3 in 3D.")

    def test_only_the_number(self):
        t = [m.group(0) for m in A.plant_targets(self.S)]
        self.assertEqual(t, ["0.6931"])
        new, ch = A.plant(self.S, random.Random(1))
        self.assertEqual(ch["old"], "0.6931")
        self.assertNotEqual(ch["new"], ch["old"])
        self.assertEqual(len(ch["new"]), len(ch["old"]))
        self.assertEqual(sum(a != b for a, b in zip(ch["old"], ch["new"])), 1)
        self.assertEqual(new.replace(ch["new"], ch["old"]), self.S)
        self.assertIn(ch["new"], ch["context"])

    def test_page_ranges_and_lists(self):
        s = "read pp. 14-15, 31 and Theorems 1.5-1.6, Lemma 6.2, Sections 3 and 4; at b = 3 the bound is 9/8."
        self.assertEqual([m.group(0) for m in A.plant_targets(s)], ["3", "9", "8"])

    def test_nothing_to_change(self):
        self.assertEqual(A.plant("See p. 4 and (2.1) of [7], 1999.", random.Random(0)), (None, None))

    def test_seeded(self):
        a = A.plant("x = 12.5, y = 7, z = 1001", random.Random("s"))
        b = A.plant("x = 12.5, y = 7, z = 1001", random.Random("s"))
        self.assertEqual(a, b)

    def test_planted_card_in_sample_folder_only(self):
        self.fixture(3, 6)
        run = A.select(seed="x")
        p = A.load_sample(run)["plants"][0]
        text = open(os.path.join(A.runner_dir(run), "cards", p["card"] + ".md")).read()
        self.assertIn(p["change"]["new"], text)
        self.assertNotIn("planted", text.lower())
        # the bundle on disk is unchanged
        b = json.load(open(os.path.join(self.inbox, "masters-brain", "bundle_page.json")))
        self.assertFalse(any(p["change"]["context"] in e["statement"] for e in b["entries"]))


class TestRun(Base):
    def test_full_run_and_command(self):
        self.fixture(3, 3)
        self.assertEqual(A.do_run(gates=False), 0)
        rows = self.rows()
        smp = A.load_sample(A.runs()[0])
        cards = smp["cards"] + smp["plants"]
        self.assertEqual(sum(1 for r in rows if r.get("stage") == "verdict"), len(cards))
        self.assertTrue(any(r.get("stage") == "finished" for r in rows))
        self.assertTrue(os.path.exists(os.path.join(self.root, smp["run"], "REPORT.md")))
        self.assertTrue(os.path.exists(os.path.join(self.root, "SUMMARY.md")))
        argv = json.loads(open(self.argv_log).readline())
        for flag in ("-p", "--output-format", "json", "--permission-mode", "dontAsk", "--model", "claude-opus-5-5",
                     "--effort", "high", "--setting-sources", "project", "--strict-mcp-config", "--max-budget-usd"):
            self.assertIn(flag, argv)
        self.assertNotIn("Read", argv)                  # reads are scoped, not open
        # transcripts left the projects folder
        self.assertEqual(os.listdir(os.environ["AUDIT_PROJECTS_DIR"]), [])
        self.assertEqual(os.listdir(os.environ["AUDIT_SESSION_ENV_DIR"]), [])      # session-env cleaned too
        self.assertTrue(glob_any(os.path.join(self.root, smp["run"], "_runner", "*.transcript", "*.jsonl")))
        mem = json.loads(open(os.environ["STUB_BRAIN_LOG"]).readline())
        self.assertEqual(mem[:5], ["remember", "--type", "project", "--desc", mem[4]])
        self.assertIn("provisional", mem)
        self.assertTrue(mem[-1].startswith("audit_sample_"))

    def test_flags_go_to_confirmation(self):
        self.fixture(3, 3)
        self.plan({"rules": [{"match": "C01 holds", "set": {"verdict": "FIX n = 42", "witness": "p. 3: 'n = 42'"}},
                             {"match": "C02 holds", "set": {"verdict": "FAIL", "witness": ""}}]})
        self.assertEqual(A.do_run(gates=False), 0)
        run = A.runs()[0]
        conf = [r for r in self.rows() if r.get("stage") == "confirm"]
        self.assertEqual(len(conf), 1)                  # C02 has no witness: not a flag
        t, pl, errors, disputed = A.tally(run)
        self.assertEqual(t["claude"]["error"], 1)       # the second auditor (same fake) flags it too
        self.assertEqual(t["claude"]["UNSURE"], 1)
        self.assertEqual(errors[0]["lid"], "math:ns:c01")
        f1 = [r["folder"] for r in self.rows() if r.get("stage") == "verdict" and r["card"] == conf[0]["card"]][0]
        self.assertNotEqual(conf[0]["folder"], f1)       # a fresh folder, named like any other
        self.assertRegex(conf[0]["folder"], r"\A[0-9a-f]{8}\Z")

    def test_resume_after_kill(self):
        self.fixture(3, 3)
        self.plan({"kill_parent_on_call": 3})
        r = self.py("run", "--no-gates")
        self.assertEqual(r.returncode, -9)
        rows = self.rows()
        self.assertEqual(sum(1 for x in rows if x.get("stage") == "verdict"), 2)
        self.assertFalse(any(x.get("stage") == "finished" for x in rows))
        r = self.py("run", "--no-gates")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rows = self.rows()
        run = A.runs()[0]
        smp = A.load_sample(run)
        ids = [c["card"] for c in smp["cards"] + smp["plants"]]
        v = [x["card"] for x in rows if x.get("stage") == "verdict"]
        self.assertEqual(sorted(v), sorted(ids))        # each card once
        started = {}
        for x in rows:
            if x.get("stage") == "started":
                started.setdefault(x["card"], []).append(x["folder"])
        twice = [c for c, ns in started.items() if len(ns) > 1]
        self.assertEqual(len(twice), 1)                 # the killed card got a fresh folder
        self.assertNotEqual(*started[twice[0]][:2])
        self.assertEqual(sum(1 for x in rows if x.get("stage") == "finished"), 1)
        self.assertFalse(glob_any(os.path.join(self.root, run, "_runner", "*.pid")))

    def test_recovers_verdict_written_before_kill(self):
        self.fixture(2, 2)
        run = A.select(seed="x")
        cards = sorted(A.load_sample(run)["cards"], key=lambda c: c["n"])
        for c, ended in ((cards[0], True), (cards[1], False)):
            A.append({"run": run, "card": c["card"], "stage": "started", "step": "audit", "folder": "ab%06d" % c["n"]})
            d = os.path.join(self.root, run, "ab%06d" % c["n"])
            os.makedirs(d)
            json.dump({"verdict": "FAIL", "why": "early", "witness": "w", "source_read": [], "minutes": 2},
                      open(os.path.join(d, "verdict.json"), "w"))
            if ended:                                   # the session printed its result before the runner died
                os.makedirs(A.runner_dir(run), exist_ok=True)
                json.dump({"session_id": "s", "num_turns": 4, "is_error": False},
                          open(os.path.join(A.runner_dir(run), "ab%06d.out.json" % c["n"]), "w"))
        self.assertEqual(A.do_run(gates=False), 0)
        rec = [r for r in self.rows() if r.get("stage") == "verdict" and r["card"] == cards[0]["card"]]
        self.assertEqual(len(rec), 1)
        self.assertTrue(rec[0].get("recovered"))
        self.assertEqual(rec[0]["verdict"], "FAIL")
        # no result from the second: its verdict.json is not taken; the card got a fresh session (the fake's PASS)
        rec = [r for r in self.rows() if r.get("stage") == "verdict" and r["card"] == cards[1]["card"]]
        self.assertEqual([(r["verdict"], bool(r.get("recovered"))) for r in rec], [("PASS", False)])

    def test_timeout_is_no_verdict(self):
        self.fixture(1, 0)
        os.environ["AUDIT_KILL_MIN"] = "0.03"
        self.plan({"sleep": 60})
        run = A.select(seed="x")
        t0 = time.time()
        A.do_run(run, max_cards=1, gates=False)
        self.assertLess(time.time() - t0, 40)
        v = [r for r in self.rows() if r.get("stage") == "session_error"][0]
        self.assertEqual(v["verdict"], "NO_VERDICT")
        self.assertTrue(v["session"]["timed_out"])
        self.assertEqual(A.tally(run)[0]["claude"]["NO_VERDICT"], 1)

    def test_placeholder_from_a_cut_session_is_not_a_verdict(self):
        self.fixture(1, 0)
        os.environ["AUDIT_KILL_MIN"] = "0.03"
        fake = self._script("claude_slow", "#!/usr/bin/env python3\nimport sys, json, time\nsys.stdin.read()\n"
                            "json.dump({'verdict': 'PASS', 'why': 'early'}, open('verdict.json', 'w'))\n"
                            "time.sleep(60)\n")
        os.environ["CLAUDE_BIN"] = fake
        run = A.select(seed="x")
        A.do_run(run, max_cards=1, gates=False)
        v = [r for r in self.rows() if r.get("stage") == "session_error"][0]
        self.assertEqual((v["verdict"], v["cut_verdict"]["verdict"]), ("NO_VERDICT", "PASS"))

    def test_usage_limit_is_not_a_try(self):
        self.fixture(2, 2)
        self.plan({"limit": True})
        run = A.select(seed="x")
        for k in range(1, 6):                           # more hours than MAX_TRIES: the limit never caps the run
            self.assertEqual(A.do_run(gates=False), 3)
            self.assertEqual(sum(1 for r in self.rows() if r.get("stage") == "limited"), k)
        self.assertFalse(A.capped(run))
        self.assertEqual(A.launches(run), 0)
        self.assertEqual(A.unfinished_run(), run)
        self.plan({})                                   # the limit resets: the run goes on and finishes
        for _ in range(10):
            if A.do_run(gates=False) == 0:
                break
        self.assertTrue(A.finished(run))

    def test_session_that_never_ran(self):
        self.fixture(2, 2)
        self.plan({"fail": True})                       # exits at once: no turns, no cost
        run = A.select(seed="x")
        for k in range(1, 4):                           # retried, one launch an hour, nothing spent
            self.assertEqual(A.do_run(gates=False), 3)
            self.assertEqual(sum(1 for r in self.rows() if r.get("stage") == "session_failed"), k)
        self.assertEqual(A.do_run(gates=False), 3)      # card cap reached and nothing ever ran: the run is capped
        self.assertTrue(A.capped(run))
        self.assertEqual(int(open(self.calls).read()), 3)
        self.assertFalse(any(r.get("stage") in ("verdict", "finished") for r in self.rows()))
        self.assertFalse(os.path.exists(os.environ["STUB_BRAIN_LOG"]))     # no memory
        rep = open(os.path.join(self.root, run, "REPORT.md")).read()          # but not silent (F2)
        self.assertIn("STOPPED: no session of the run has run", rep)
        self.assertRegex(open(os.path.join(self.root, "SUMMARY.md")).read(),
                         r"- \d{4}-\d\d-\d\d run %s STOPPED: no session of the run has run.*, 3 sessions, \$0\.00" % run)
        A.write_report(run)                             # a report by hand keeps the STOPPED text
        self.assertIn("STOPPED: no session of the run has run", open(os.path.join(self.root, run, "REPORT.md")).read())
        self.assertEqual(A.due()[0], False)             # and not relaunched until a new week
        self.assertIsNone(A.unfinished_run())
        self.assertEqual(A.do_run(gates=False), 0)
        self.assertEqual(int(open(self.calls).read()), 3)

    def test_give_up_after_real_sessions(self):
        self.fixture(3, 3)
        self.plan({"fail_calls": [2, 3, 4]})            # card 2 fails to start three times after card 1 really ran
        run = A.select(seed="x")
        for _ in range(3):
            self.assertEqual(A.do_run(gates=False), 3)
        self.assertEqual(A.do_run(gates=False), 0)
        v = [r for r in self.rows() if r.get("stage") == "verdict" and r.get("gave_up")]
        self.assertEqual(len(v), 1)
        self.assertEqual(v[0]["verdict"], "NO_VERDICT")
        self.assertFalse(A.void(run))

    def test_real_error_is_closed_not_retried(self):
        self.fixture(3, 3)
        self.plan({"error_calls": [1]})                 # the first session spends its budget and errors
        run = A.select(seed="x")
        self.assertEqual(A.do_run(gates=False), 0)
        e = [r for r in self.rows() if r.get("stage") == "session_error"]
        self.assertEqual(len(e), 1)
        self.assertEqual((e[0]["verdict"], e[0]["cut_verdict"]["verdict"]), ("NO_VERDICT", "FAIL"))
        self.assertIn("error_max_budget_usd", e[0]["reason"])
        smp = A.load_sample(run)
        self.assertEqual(int(open(self.calls).read()), len(smp["cards"]) + len(smp["plants"]))  # one session each
        self.assertEqual(A.launches(run, e[0]["card"]), 1)                                      # not retried
        self.assertTrue(A.finished(run))

    def test_error_streak_caps_the_run(self):
        self.fixture(3, 3)
        self.plan({"error_calls": [2, 3, 4]})
        run = A.select(seed="x")
        self.assertEqual(A.do_run(gates=False), 3)
        self.assertTrue(A.capped(run))
        self.assertEqual(int(open(self.calls).read()), 4)
        self.assertEqual(A.do_run(gates=False), 0)      # nothing more this week
        self.assertEqual(int(open(self.calls).read()), 4)

    def test_turns_alone_are_not_real(self):
        self.assertFalse(A.is_real({"turns": 3, "cost_usd": 0, "input_tokens": 0}))
        self.assertTrue(A.is_real({"turns": 0, "cost_usd": 0.01}))
        self.assertTrue(A.is_real({"turns": 0, "cost_usd": 0, "input_tokens": 12}))
        self.assertTrue(A.is_real({"timed_out": True}))

    def test_verdict_words_block_the_clause_exception(self):
        for st in ["Every step checks out, as the audit found.", "Lemma 2 is fine, per the audit.",
                   "The bound holds for all n, the audit says.", "It is exact to 12 digits, as the audit showed.",
                   "The identity is true as stated, the auditor reports.", "No issues, independent agent.",
                   "No errors, the audit says.", "All OK, per the audit."]:
            self.assertEqual(A.redact("Claim. " + st), "Claim. [...]", st)
        self.assertEqual(A.redact("Claim. The slope is 0.826, 0.848, recomputed by the audit."),
                         "Claim. The slope is 0.826, 0.848, [...].")

    def test_error_streak_stop_is_reported(self):
        self.fixture(3, 3)
        self.plan({"error_calls": [1, 2, 3]})
        run = A.select(seed="x")
        A.do_run(gates=False)
        self.assertIn("STOPPED: 3 sessions in a row ended in error", open(os.path.join(self.root, run, "REPORT.md")).read())
        self.assertIn("run %s STOPPED: 3 sessions in a row ended in error" % run,
                      open(os.path.join(self.root, "SUMMARY.md")).read())
        self.assertIn(", 3 sessions, $18.03", open(os.path.join(self.root, "SUMMARY.md")).read())
        self.assertFalse(os.path.exists(os.environ["STUB_BRAIN_LOG"]))

    def test_run_launch_cap(self):
        self.fixture(1, 1)                              # 2 cards + 1 plant: cap 2 x 3 + 4 = 10 launches
        run = A.select(seed="x")
        n = len(A.load_sample(run)["cards"]) + len(A.load_sample(run)["plants"])
        self.assertEqual(A.run_cap(run), 2 * n + 4)
        for k in range(A.run_cap(run)):
            A.append({"run": run, "card": "zz", "stage": "started", "step": "audit", "folder": "%08x" % k})
        self.assertEqual(A.do_run(gates=False), 3)
        self.assertTrue(A.capped(run))
        self.assertFalse(os.path.exists(self.calls))

    def test_memory_slug_per_run(self):
        self.fixture(1, 1)
        A.do_run(gates=False)
        slug = json.loads(open(os.environ["STUB_BRAIN_LOG"]).readline())[-1]
        self.assertRegex(slug, r"\Aaudit_sample_\d{4}_\d\d_\d\d_" + A.runs()[0].lower().replace("-", "-") + r"\Z")

    def test_stale_checks_the_process(self):
        card = os.path.join(self.root, "r", "4")
        os.makedirs(card)
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
        ours = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
        try:
            pf = os.path.join(self.tmp, "x.pid")
            # the pid is right but the start time is not: a reused number after a reboot
            open(pf, "w").write("%d\tMon Jan  1 00:00:00 2024\n" % other.pid)
            A.stale(pf, card)
            self.assertIsNone(other.poll())             # not ours: left alone
            self.assertFalse(os.path.exists(pf))
            open(pf, "w").write(A.pid_record(ours.pid))
            A.stale(pf, card)
            self.assertIsNotNone(ours.wait(timeout=10))
        finally:
            for p in (other, ours):
                if p.poll() is None:
                    p.kill()
                    p.wait()

    def test_cut_during_select(self):
        self.fixture(2, 2)
        run = A.select(seed="x")
        rows = [r for r in self.rows() if r.get("stage") == "selected"]
        with open(A.ledger_path(), "w") as f:             # as if killed after SAMPLE.json and the first row
            f.write(json.dumps(rows[0]) + "\n")
        self.assertEqual(A.do_run(gates=False), 0)
        smp = A.load_sample(run)
        self.assertEqual(sum(1 for r in self.rows() if r.get("stage") in ("sampled", "planted")),
                         len(smp["cards"]) + len(smp["plants"]))
        # a run with a ledger row but no SAMPLE.json is closed as void and does not count as the week's run
        A.append({"run": "y", "stage": "selected"})
        self.assertEqual(A.do_run(gates=False), 3)
        self.assertTrue(A.void("y"))
        self.assertEqual(A.last_finished()[0], run)

    def test_bad_verdict_file(self):
        d = os.path.join(self.tmp, "card")
        os.makedirs(d)
        self.assertEqual(A.read_verdict(d)["verdict"], "NO_VERDICT")
        open(os.path.join(d, "verdict.json"), "w").write("{not json")
        self.assertEqual(A.read_verdict(d)["verdict"], "NO_VERDICT")
        json.dump({"verdict": "MAYBE"}, open(os.path.join(d, "verdict.json"), "w"))
        self.assertEqual(A.read_verdict(d)["verdict"], "NO_VERDICT")
        json.dump({"verdict": "fix: n should be 4", "witness": "p. 2"}, open(os.path.join(d, "verdict.json"), "w"))
        v = A.read_verdict(d)
        self.assertEqual((v["verdict"], v["detail"]), ("FIX", "n should be 4"))
        self.assertTrue(A.is_flag(v))


class TestGates(Base):
    def test_off_switch(self):
        self.fixture(2, 2)
        os.makedirs(self.root)
        open(os.path.join(self.root, "OFF"), "w").close()
        r = self.sh()
        self.assertEqual(r.returncode, 0)
        self.assertIn("skip: OFF present", self.shell_log())
        self.assertEqual(A.do_run(gates=False), 3)
        self.assertFalse(os.path.exists(self.calls))
        self.assertEqual(A.cmd_gate(None), 1)

    def test_idle_gate_shell(self):
        self.fixture(2, 2)
        open(self.idle_file, "w").write("5")
        self.sh()
        self.assertIn("skip: owner active (idle 5 s)", self.shell_log())
        self.assertFalse(os.path.exists(self.calls))
        open(self.idle_file, "w").write("4000")
        self.sh()
        self.assertIn("run start (idle 4000 s)", self.shell_log())
        self.assertIn("run end rc=0", self.shell_log())
        self.assertTrue(any(r.get("stage") == "finished" for r in self.rows()))

    def test_owner_back_between_cards(self):
        self.fixture(3, 3)
        self.plan({"idle_file_on_call": 1})              # the owner comes back during the first card
        self.assertEqual(A.do_run(gates=True), 3)
        self.assertEqual(sum(1 for r in self.rows() if r.get("stage") == "verdict"), 1)
        open(self.idle_file, "w").write("4000")
        self.assertEqual(A.do_run(gates=True), 0)        # and the next hour it resumes
        self.assertEqual(sum(1 for r in self.rows() if r.get("stage") == "finished"), 1)

    def test_dream_lock(self):
        self.fixture(2, 2)
        lock = open(os.environ["AUDIT_DREAM_LOCK"], "a+")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            self.assertTrue(A.dream_running())
            self.sh()
            self.assertIn("skip: a dream is running", self.shell_log())
            self.assertEqual(A.do_run(gates=True), 3)
            self.assertFalse(os.path.exists(self.calls))
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
            lock.close()
        self.assertFalse(A.dream_running())
        os.remove(os.environ["AUDIT_DREAM_LOCK"])
        self.assertFalse(A.dream_running())             # a missing lock file is not held, and is not created
        self.assertFalse(os.path.exists(os.environ["AUDIT_DREAM_LOCK"]))

    def test_run_lock(self):
        self.fixture(2, 2)
        os.makedirs(self.root)
        lock = open(os.path.join(self.root, "run.lock"), "a+")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            r = self.py("run", "--no-gates")
            self.assertEqual(r.returncode, 0)
            self.assertIn("a run is in progress", r.stdout)
            self.assertFalse(os.path.exists(self.calls))
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
            lock.close()

    def test_weekly_due(self):
        self.fixture(2, 2)
        A.append({"run": "old", "stage": "selected"})
        A.append({"run": "old", "stage": "finished", "ts": A.stamp(A.now() - dt.timedelta(days=2))})
        self.assertEqual(A.due()[0], False)
        self.sh()
        self.assertIn("skip: last run old finished", self.shell_log())
        self.assertFalse(os.path.exists(self.calls))
        with open(A.ledger_path(), "w") as f:
            f.write(json.dumps({"run": "old", "stage": "selected"}) + "\n")
            f.write(json.dumps({"run": "old", "stage": "finished",
                                "ts": A.stamp(A.now() - dt.timedelta(days=8))}) + "\n")
        self.assertEqual(A.due()[0], True)
        A.append({"run": "new", "stage": "selected"})     # an unfinished run is always due
        self.assertEqual(A.due(), (True, "run new is unfinished"))

    def test_help_runs_nothing(self):
        r = self.py("--help")
        self.assertEqual(r.returncode, 0)
        self.assertIn("select", r.stdout)
        self.assertFalse(os.path.exists(self.root))


class TestPermissions(Base):
    def test_deny_and_allow(self):
        os.environ["AUDIT_SOURCE_DIRS"] = os.path.expanduser("~/research/somewhere/library")
        run = os.path.join(self.root, "2026-W48")
        for d in ("1", "2", "_runner"):
            os.makedirs(os.path.join(run, d))
        os.makedirs(os.path.join(self.root, "2026-W47"))
        open(os.path.join(run, "SAMPLE.json"), "w").close()
        card = os.path.join(run, "1")
        deny = A.deny_paths(card)
        for p in (os.path.join(run, "2"), os.path.join(run, "_runner"), os.path.join(run, "SAMPLE.json"),
                  os.path.join(self.root, "2026-W47"), os.path.join(self.root, "ledger.jsonl"),
                  os.path.expanduser("~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/inbox"), os.path.expanduser("~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/prompts"),
                  os.path.expanduser("~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local"), os.path.expanduser("~/.claude/projects"),
                  os.path.expanduser("~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/bundles"),
                  os.path.expanduser("~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/cards"),
                  os.path.expanduser("~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/library/digest"),
                  os.path.expanduser("~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/memory")):
            self.assertIn(p, deny)
        self.assertFalse(any(A._under(card, p) for p in deny))
        self.assertNotIn(os.path.expanduser("~/research"), deny)          # it holds a source folder
        allow = A.allowed_tools(card)
        self.assertIn("Write(/%s/**)" % card, allow)
        self.assertIn("Read(/%s/**)" % os.path.expanduser("~/research/somewhere/library"), allow)
        self.assertNotIn("Read", allow)
        self.assertTrue(any(a.startswith("Bash(python3 ") and a.endswith(" search:*)") for a in allow))
        self.assertFalse(any(a.startswith("Bash(") and "brain.py" in a for a in allow))
        dis = A.disallowed(card)
        self.assertIn("Agent", dis)
        self.assertIn("Read(/%s/**)" % os.path.join(run, "2"), dis)
        # the default library sits inside the brain folder: the folder itself is dropped, its parts still denied
        os.environ.pop("AUDIT_SOURCE_DIRS", None)
        deny = A.deny_paths(card)
        brain = os.path.expanduser("~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}")
        self.assertNotIn(brain, deny)
        for n in ("brain-data/inbox", "brain-data/bundles", "brain-data/prompts", "brain-data/cards", "memory"):
            self.assertIn(os.path.join(brain, n), deny)

    def test_bash_gate(self):
        lib = os.environ["AUDIT_LIBRARY_PY"]
        ok = ["date", "date +%H:%M", "python3 %s list" % lib, "python3 %s search Kesten Stigum --top 3" % lib,
              "python3 %s search 'star triangle' --book baxter" % lib, "%s %s pages baxter 110-112" % (A.PY3, lib)]
        no = ["whoami", "ls", "cat %s" % lib, "date && whoami", "date; ls", "python3 %s search x | head" % lib,
              "python3 %s search $(cat /etc/passwd)" % lib, "python3 %s search `id`" % lib,
              "python3 %s add /tmp/x.pdf" % lib, "python3 %s pages b 1 > out.txt" % lib, "python3 other.py list",
              "python3 %s search x\nwhoami" % lib, "", "   "]
        for c in ok:
            self.assertTrue(A.bash_allowed(c), c)
        for c in no:
            self.assertFalse(A.bash_allowed(c), c)
        # the hook as Claude Code runs it: the event on stdin, exit 2 refuses
        hook = A.gate_settings()["hooks"]["PreToolUse"][0]
        self.assertEqual(hook["matcher"], "Bash")
        for c, rc in (("whoami", 2), ("date", 0), ("python3 %s list" % lib, 0)):
            r = subprocess.run(hook["hooks"][0]["command"], shell=True, text=True, capture_output=True,
                               input=json.dumps({"tool_name": "Bash", "tool_input": {"command": c}}))
            self.assertEqual(r.returncode, rc, c + r.stderr)
        cmd = A.session_cmd("claude", os.path.join(self.root, "r", "1"))
        self.assertEqual(json.loads(cmd[cmd.index("--settings") + 1]), A.gate_settings())


class TestReport(Base):
    def test_wilson(self):
        lo, hi = A.wilson(1, 10)
        self.assertAlmostEqual(lo, 0.0179, places=4)
        self.assertAlmostEqual(hi, 0.4042, places=4)
        lo, hi = A.wilson(0, 5)
        self.assertEqual(lo, 0.0)
        self.assertAlmostEqual(hi, 0.4345, places=4)
        lo, hi = A.wilson(5, 5)
        self.assertAlmostEqual(lo, 0.5655, places=4)
        self.assertIsNone(A.wilson(0, 0))

    def test_numbers(self):
        run = "R"
        os.makedirs(os.path.join(self.root, run))
        cards = [("c1", "claude", {"verdict": "PASS"}, None),
                 ("c2", "claude", {"verdict": "FIX", "detail": "n = 42", "witness": "p. 3 says 42", "why": "typo"},
                  {"verdict": "FAIL", "witness": "derivation", "why": "wrong"}),
                 ("c3", "claude", {"verdict": "FAIL", "witness": "w", "why": "x"}, {"verdict": "PASS"}),
                 ("c4", "claude", {"verdict": "UNSURE"}, None),
                 ("c5", "claude", {"verdict": "NO_VERDICT"}, None),
                 ("c6", "claude", {"verdict": "FIX", "witness": ""}, None),
                 ("c10", "claude", {"verdict": "FAIL", "witness": "w"}, {"verdict": "NO_VERDICT"}),
                 ("c7", "page", {"verdict": "PASS"}, None),
                 ("c8", "page", {"verdict": "PASS"}, None)]
        A.append({"run": run, "stage": "selected"})
        for cid, s, v, c in cards:
            A.append({"run": run, "stage": "sampled", "card": cid, "lid": "math:ns:" + cid, "stratum": s})
            A.append(dict({"run": run, "stage": "verdict", "card": cid, "step": "audit"}, **v))
            if c:
                A.append(dict({"run": run, "stage": "confirm", "card": cid, "step": "confirm"}, **c))
        A.append({"run": run, "stage": "planted", "card": "c9", "lid": "math:ns:c9", "stratum": "planted",
                  "change": {"old": "3.75", "new": "3.95"}})
        A.append({"run": run, "stage": "verdict", "card": "c9", "verdict": "FIX", "witness": "p. 17 prints 3.75"})
        json.dump({"run": run, "seed": "s", "drawn": "d", "window": ["a", "b"], "frame": {"claude": 6, "page": 2},
                   "notes": [], "cards": [], "plants": []}, open(os.path.join(self.root, run, "SAMPLE.json"), "w"))
        t, pl, errors, disputed = A.tally(run)
        self.assertEqual(t["claude"], {"n": 7, "PASS": 1, "error": 1, "disputed": 1, "unconfirmed": 1, "UNSURE": 2,
                                       "NO_VERDICT": 1, "pending": 0})
        self.assertEqual(t["page"]["PASS"], 2)
        self.assertEqual(pl, {"planted": 1, "caught": 1, "on_digit": 1})
        self.assertEqual([e["lid"] for e in errors], ["math:ns:c2"])
        self.assertEqual([e["lid"] for e in disputed], ["math:ns:c3"])
        self.assertEqual(A.cumulative(upto=run), {"claude": (1, 3), "page": (0, 2)})
        text = A.write_report(run)
        self.assertIn("| claude | 7 | 1 | 1 | 1 | 1 | 2 | 1 | 0 |", text)
        self.assertIn("Planted caught 1 of 1", text)
        self.assertIn("math:ns:c2", text)
        self.assertIn("p. 3 says 42", text)
        self.assertIn("claude 1/3 = 33.3% (95% Wilson", text)
        A.append({"run": run, "stage": "finished"})
        A.write_summary()
        s = open(os.path.join(self.root, "SUMMARY.md")).read()
        self.assertIn("- R: claude n 7 PASS 1 errors 1 disputed 1 unconfirmed 1 UNSURE 2 NO_VERDICT 1", s)
        self.assertIn("planted caught 1 of 1", s)


def glob_any(pattern):
    import glob
    return bool(glob.glob(pattern))


if __name__ == "__main__":
    import warnings
    warnings.simplefilter("ignore", ResourceWarning)
    unittest.main(verbosity=2)
