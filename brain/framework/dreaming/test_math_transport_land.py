#!/usr/bin/env python3
"""Offline tests for math_transport_land.py. Every path the tool reads or writes points into a temp folder: a temp git
repository stands in for brain-data (with a local bare origin), another for the checks repository, and small stubs
stand in for the writer (remember_bundle.py), digest_bundle.py, the ingest launcher and bin/his. The real
scan_secrets.py beside this file runs over the temp repository. Nothing touches the real brain-data, store or ledgers.

    python3 test_math_transport_land.py            (MTL_TOOL=<path> tests another copy of the tool)
"""
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.environ.get("MTL_TOOL") or os.path.join(HERE, "math_transport_land.py")
SCAN = os.path.join(HERE, "scan_secrets.py")
PROJECT = "toy-project"
TODAY = time.strftime("%Y-%m-%d")
DAY = "2026-12-09"

# ---------------------------------------------------------------------------------------------------- stubs
COMMON = r'''
import hashlib, io, json, os, re, shutil, sys, time
STORE = os.environ["MATHBRAIN_STORE"]
LEDGER = os.path.join(os.path.dirname(STORE), "integration_ledger.jsonl")
def load(p, d):
    try:
        return json.load(io.open(p, encoding="utf-8"))
    except (OSError, ValueError):
        return d
def rows(p):
    out = []
    if os.path.exists(p):
        for l in io.open(p, encoding="utf-8"):
            try:
                out.append(json.loads(l))
            except ValueError:
                pass
    return out
def arg(a, name, default=None):
    return a[a.index(name) + 1] if name in a else default
'''

WRITER = COMMON + r'''
a = sys.argv[1:]
drafts, proj, unit, date = arg(a, "--drafts"), arg(a, "--project"), arg(a, "--unit"), arg(a, "--date")
inbox, bundles = arg(a, "--inbox"), arg(a, "--bundles")
name = "bundle_%s-research-%s-%s.json" % (date, proj, unit)          # the real writer's name since 10 Dec 2026
held = name[:-5] + "-claude.json.pending"
spent = {str(r.get("draft", "")).split("/")[-1] for r in rows(LEDGER)}
if any(os.path.exists(os.path.join(inbox, n)) for n in (name, held)) or name in spent or held[:-8] in spent:
    print("remember_bundle.py: REFUSED: %s is spent" % name, file=sys.stderr); sys.exit(2)
entries = []
for f in sorted(os.listdir(drafts)):
    if not f.endswith(".md"):
        continue
    t = io.open(os.path.join(drafts, f), encoding="utf-8").read()
    head, body = t.split("\n---\n", 1)
    meta = dict(l.split(": ", 1) for l in head.splitlines()[1:] if ": " in l)
    if meta.get("project") != proj:
        print("remember_bundle.py: REFUSED: project", file=sys.stderr); sys.exit(2)
    entries.append({"key": meta["id"], "namespace": "masters." + proj, "logical_name": meta["id"],
                    "kind": meta.get("kind", "result"), "title": meta["name"],
                    "statement": "Own-work draft; unaudited. " + meta["claim"] + "\n\n" + body.strip(),
                    "source": {"revision": "written %s; origin claude" % date}})
b = {"spec": "test", "author_agent": "test", "bundle_slug": name[7:-5], "entries": entries, "relations": []}
for d in (inbox, bundles):
    os.makedirs(d, exist_ok=True)
    json.dump(b, io.open(os.path.join(d, name), "w", encoding="utf-8"), indent=1)
print("wrote %s" % name)
'''

DIGEST = COMMON + r'''
LABEL = re.compile(r"STATUS: (checked|established|literature) \(Audited .+\)\.?\Z", re.S)
a = sys.argv[1:]
cmd = a[0]
def save(b, p):
    json.dump(b, io.open(p, "w", encoding="utf-8"), indent=1)
if cmd == "pass":
    f, key, label, bundles = a[1], arg(a, "--key"), arg(a, "--label"), arg(a, "--bundles")
    if not f.endswith(".json.pending") or not LABEL.match(label.strip()):
        print("REFUSED: label"); sys.exit(2)
    b = load(f, None)
    e = [e for e in b["entries"] if e["key"] == key][0]
    if e["statement"].count("Own-work draft; unaudited.") != 1:
        print("REFUSED: unaudited text not once"); sys.exit(2)
    e["statement"] = e["statement"].replace("Own-work draft; unaudited.", label.rstrip(".") + ".")
    save(b, f)
    shutil.copy(f, os.path.join(bundles, os.path.basename(f)))
    print("labelled %s" % key)
elif cmd == "check":
    for f in a[1:]:
        if f.startswith("--"):
            break
        b = load(f, None)
        ok = bool(b and b.get("entries"))     # since 10 Dec 2026 a .json may carry entries marked unaudited
        print("%s: %s" % (f, "OK" if ok else "1 error(s)"))
        if not ok:
            sys.exit(1)
elif cmd == "release":
    f, bundles = a[1], arg(a, "--bundles")
    b = load(f, None)
    if any("unaudited" in e["statement"].lower() for e in b["entries"]):
        print("REFUSED: still unaudited"); sys.exit(2)
    new = f[:-8]
    os.replace(f, new)
    shutil.copy(new, os.path.join(bundles, os.path.basename(new)))
    old = os.path.join(bundles, os.path.basename(f))
    if os.path.exists(old):
        os.remove(old)
    print("released %s" % new)
elif cmd == "landed":
    f, bundles = a[1], arg(a, "--bundles")
    name = "masters-brain/" + os.path.basename(f)
    hits = [r for r in rows(LEDGER) if r.get("draft") == name]
    if not hits or hits[-1].get("status") != "ingested":
        print("REFUSED: no ingested line"); sys.exit(2)
    out = os.path.join(bundles, "landed.jsonl")
    if any(r.get("draft") == name for r in rows(out)):
        print("REFUSED: in landed.jsonl already"); sys.exit(2)
    with io.open(out, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(hits[-1]) + "\n")
    print("landed.jsonl: + %s" % name)
elif cmd == "lookup":
    store = load(STORE, {})
    for t in a[1:]:
        if t.startswith("--"):
            break
        print("%s\t%s" % (t, "%s\t%s\t%s" % (t, store[t], "title") if t in store else "not in the store"))
elif cmd == "reads-missing":
    bundles = arg(a, "--bundles")
    done = set()
    rp = os.path.join(bundles, "reads.log")
    if os.path.exists(rp):
        for l in io.open(rp, encoding="utf-8"):
            m = re.match(r"^#\s*(math:\S+)", l)
            if m:
                done.add(m.group(1))
    miss = []
    for r in rows(os.path.join(bundles, "landed.jsonl")):
        name = r["draft"].split("/", 1)[1]
        p = os.path.join(bundles, name)
        if not os.path.exists(p):
            miss.append("%s: no copy in bundles/" % name)
            continue
        for e in load(p, {})["entries"]:
            lid = "math:%s:%s" % (e["namespace"], e["logical_name"])
            if lid not in done:
                miss.append("%s (%s): no record_review line in reads.log" % (lid, name))
    for m in miss:
        print(m)
    print("%d missing" % len(miss))
    sys.exit(1 if miss else 0)
'''

INGEST = COMMON + r'''
inbox = os.path.join(os.getcwd(), "inbox", "masters-brain")
seen = {r.get("draft") for r in rows(LEDGER)}
store = load(STORE, {})
runs = os.path.join(os.path.dirname(STORE), "ingest_runs.log")
with io.open(runs, "a", encoding="utf-8") as fh:
    fh.write("run\n")
for f in sorted(os.listdir(inbox)):
    if not (f.startswith("bundle_") and f.endswith(".json")) or "masters-brain/" + f in seen:
        continue
    b = load(os.path.join(inbox, f), {})
    for e in b["entries"]:
        lid = "math:%s:%s" % (e["namespace"], e["logical_name"])
        store[lid] = "claim_" + hashlib.sha256(lid.encode()).hexdigest()
    json.dump(store, io.open(STORE, "w", encoding="utf-8"))
    with io.open(LEDGER, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": time.time(), "draft": "masters-brain/" + f, "status": "ingested",
                             "bundle_digest": "x", "entries": len(b["entries"]), "skipped": []}) + "\n")
    print("INGESTED masters-brain/%s: %d entries (0 skipped)" % (f, len(b["entries"])))
print("INDEX_REFRESH_PENDING")
'''

HIS = COMMON + r'''
a = sys.argv[1:]
assert a[0] == "tools/record_review.py", a
claim, rev, verdict, summ = arg(a, "--claim"), arg(a, "--reviewer"), arg(a, "--verdict"), arg(a, "--summary")
p = os.path.join(os.path.dirname(STORE), "reviews.jsonl")
key = [claim, rev, verdict, summ]
skipped = any(r.get("key") == key for r in rows(p))
if not skipped:
    with io.open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"key": key}) + "\n")
print(json.dumps({"claim": claim, "evidence": None if skipped else "ev_1", "role": "agent", "verdict": verdict,
                  "skipped": skipped}))
'''

SCAN_FAIL = "import sys\nprint('secret scan: 1 finding')\nsys.exit(1)\n"

TRANSPORT = r'''
import io, os, sys
with io.open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "transport_calls.log"), "a") as fh:
    fh.write(" ".join(sys.argv[1:3]) + "\n")
if sys.argv[1] == "hold":
    print("store held until %s by %s" % (sys.argv[2], sys.argv[3]))
elif sys.argv[1] == "release":
    print("hold released")
'''


def draft(key, claim, links=(), extra=""):
    lines = "".join("- %s: [[%s]]\n" % (rel, k) for rel, k in links)
    return ("---\nid: %s\nname: %s card\nclaim: %s\nkind: result\nstatus: provisional\norigin: claude\n"
            "project: %s\ncreated: %s\n---\n\nBody of %s. %s\n\n## Links\n%s" % (key, key, claim, PROJECT, DAY, key,
                                                                             extra, lines))


def label(what="reran the toy check", corrected=None, sha="<sha>"):
    tail = "; corrected: %s" % corrected if corrected else ""
    return ("STATUS: checked (Audited %s by an independent agent: %s; only read: nothing; check.py "
            "(checks commit %s)%s)." % (DAY, what, sha, tail))


def put(path, text, mode="w"):
    with io.open(path, mode, encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def get(path):
    with io.open(path, encoding="utf-8") as fh:
        return fh.read()


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    r = subprocess.run(["git", "-C", repo] + list(args), capture_output=True, text=True, env=env)
    if r.returncode:
        raise AssertionError("git %s: %s" % (" ".join(args), r.stdout + r.stderr))
    return r.stdout.strip()


class Lander(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mtl_test_")
        t = self.tmp
        self.brain = os.path.join(t, "brain")
        self.bd = os.path.join(self.brain, "brain-data")
        self.inbox = os.path.join(self.bd, "inbox", "masters-brain")
        self.bundles = os.path.join(self.bd, "bundles", "masters-brain")
        self.drafts = os.path.join(self.bd, "inbox", "remember-drafts")
        self.pop = os.path.join(self.brain, "local", "population")
        self.store = os.path.join(self.pop, "brain.sqlite3")
        self.state = os.path.join(t, "state")
        self.checks = os.path.join(t, "checks")
        self.stubs = os.path.join(t, "stubs")
        for d in (self.inbox, self.bundles, self.drafts, self.pop, self.state, self.checks, self.stubs,
                  os.path.join(self.bd, "tools"), os.path.join(t, "nohooks")):
            os.makedirs(d, exist_ok=True)
        for name, text in (("remember_bundle.py", WRITER), ("digest_bundle.py", DIGEST)):
            put(os.path.join(self.bd, "tools", name), text)
        for name, text in (("ingest.py", INGEST), ("his.py", HIS), ("scan_fail.py", SCAN_FAIL),
                           ("math_transport.py", TRANSPORT)):
            put(os.path.join(self.stubs, name), text)
        self.procs = os.path.join(self.state, "procs.txt")
        put(self.procs, "")
        # brain-data: a git repository with a bare origin, landed.jsonl and reads.log tracked
        git(t, "init", "-q", "--bare", "origin.git")
        git(self.bd, "init", "-q", "-b", "main")
        for k, v in (("user.name", "test"), ("user.email", "test@example.invalid"), ("commit.gpgsign", "false"),
                     ("core.hooksPath", os.path.join(t, "nohooks"))):
            git(self.bd, "config", k, v)
        put(os.path.join(self.bundles, "landed.jsonl"), "")
        put(os.path.join(self.bundles, "reads.log"), "# reads\n")
        put(os.path.join(self.bd, ".gitignore"), "inbox/\n")
        git(self.bd, "add", "-A")
        git(self.bd, "commit", "-q", "-m", "init")
        git(self.bd, "remote", "add", "origin", os.path.join(t, "origin.git"))
        git(self.bd, "push", "-q", "origin", "main")
        # checks: a git repository
        git(self.checks, "init", "-q", "-b", "main")
        for k, v in (("user.name", "test"), ("user.email", "test@example.invalid"), ("commit.gpgsign", "false"),
                     ("core.hooksPath", os.path.join(t, "nohooks"))):
            git(self.checks, "config", k, v)
        put(os.path.join(self.checks, "README"), "checks\n")
        git(self.checks, "add", "-A")
        git(self.checks, "commit", "-q", "-m", "init")
        self.draft_ledger = os.path.join(self.state, "math_transport_draft_ledger.jsonl")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "MATH_TRANSPORT_", "MTL_"))}
        self.env.update({
            "BRAIN_DATA_DIR": self.bd, "MATHBRAIN_STORE": self.store,
            "MATH_TRANSPORT_DRAFT_LEDGER": self.draft_ledger, "MATH_TRANSPORT_DRAFT_DRAFTS": self.drafts,
            "MATH_TRANSPORT_LAND_CHECKS": self.checks,
            "MATH_TRANSPORT_LAND_LEDGER": os.path.join(self.state, "land_ledger.jsonl"),
            "MATH_TRANSPORT_LAND_FOLLOWUPS": os.path.join(self.state, "followups.jsonl"),
            "MATH_TRANSPORT_LAND_FLAG": os.path.join(self.state, "MATH_TRANSPORT_LAND_ON"),
            "MATH_TRANSPORT_LAND_LOCK": os.path.join(self.state, "land.lock"),
            "MATH_TRANSPORT_LAND_WRITER": os.path.join(self.bd, "tools", "remember_bundle.py"),
            "MATH_TRANSPORT_LAND_DIGEST": os.path.join(self.bd, "tools", "digest_bundle.py"),
            "MATH_TRANSPORT_LAND_INGEST": os.path.join(self.stubs, "ingest.py"),
            "MATH_TRANSPORT_LAND_HIS": os.path.join(self.stubs, "his.py"),
            "MATH_TRANSPORT_LAND_SCAN": SCAN,
            "MATH_TRANSPORT_LAND_INTEGRATION_LEDGER": os.path.join(self.pop, "integration_ledger.jsonl"),
            "MATH_TRANSPORT_LAND_MESH": os.path.join(self.stubs, "no_mesh.py"),
            "MATH_TRANSPORT_LAND_PROCS": self.procs,
            "MATH_TRANSPORT_LAND_TRANSPORT": os.path.join(self.stubs, "math_transport.py"),
        })

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ------------------------------------------------------------------------------------------------ helpers
    def tool(self, *args):
        r = subprocess.run([sys.executable, "-B", TOOL] + list(args), capture_output=True, text=True, env=self.env,
                           cwd=self.tmp, timeout=300)
        return r.returncode, r.stdout + r.stderr

    def unit(self, slug, drafts, verdicts, followups=(), commit=True, audit=None):
        """Drafts written, the waiting bundle built by the stub writer, a drafted ledger row, and VERDICTS.json in an
        audit folder (committed unless commit is False). Returns (bundle name, audit folder, drafts folder name)."""
        u = "t-%s-abc123" % slug
        folder = "transport-%s-%s" % (DAY, u)
        d = os.path.join(self.drafts, folder)
        os.makedirs(d)
        for k, text in drafts.items():
            put(os.path.join(d, k + ".md"), text)
        r = subprocess.run([sys.executable, os.path.join(self.bd, "tools", "remember_bundle.py"), "--drafts", d,
                            "--project", PROJECT, "--unit", u, "--date", DAY, "--inbox", self.inbox,
                            "--bundles", self.bundles], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        name = "bundle_%s-research-%s-%s-claude.json.pending" % (DAY, PROJECT, u)
        built = "bundle_%s-research-%s-%s.json" % (DAY, PROJECT, u)
        for box in (self.inbox, self.bundles):            # held back for an audit by choice (the verdict route)
            os.replace(os.path.join(box, built), os.path.join(box, name))
        with io.open(self.draft_ledger, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"t": 1.0, "slug": slug + "_memory", "sha": "f" * 40, "project": PROJECT, "unit": u,
                                 "drafts_dir": d, "ids": [{"id": k, "claim": "c"} for k in drafts],
                                 "outcome": "drafted", "bundle": os.path.join(self.inbox, name)}) + "\n")
        audit = audit or os.path.join(self.checks, "audits", "audit-" + slug)
        os.makedirs(audit, exist_ok=True)
        doc = {"schema": "math-transport-verdicts/1", "reviewer": "test-auditor-%s" % DAY,
               "units": [{"bundle": name, "drafts": folder, "entries": verdicts}]}
        if followups:
            doc["followups"] = list(followups)
        self.write_verdicts(audit, doc, commit)
        return name, audit, folder

    def write_verdicts(self, audit, doc, commit=True):
        p = os.path.join(audit, "VERDICTS.json")
        put(p, json.dumps(doc, indent=1))
        if commit:
            git(self.checks, "add", "--", os.path.relpath(audit, self.checks))
            git(self.checks, "commit", "-q", "-m", "audit", "--", os.path.relpath(audit, self.checks))
        return p

    def rows(self, p):
        return [json.loads(l) for l in get(p).splitlines() if l.strip()] if os.path.exists(p) else []

    def jsonl(self, name):
        return self.rows(os.path.join(self.state, name))

    def pendings(self):
        return sorted(f for f in os.listdir(self.inbox) if f.endswith(".pending")) + \
            sorted("bundles/" + f for f in os.listdir(self.bundles) if f.endswith(".pending"))

    def ingest_runs(self):
        p = os.path.join(self.pop, "ingest_runs.log")
        return len(get(p).split()) if os.path.exists(p) else 0

    def pass_v(self, **kw):
        return dict({"verdict": "PASS", "label": label(), "checks_commit": "<sha>",
                     "summary": "Reran the toy check; every number matched."}, **kw)

    def transport_calls(self):
        p = os.path.join(self.stubs, "transport_calls.log")
        return [l.split()[0] for l in get(p).splitlines()] if os.path.exists(p) else []

    def built(self, slug, drafts):
        """Drafts built by the writer into a .json bundle as it lands since 10 Dec 2026, with a drafted ledger row."""
        u = "t-%s-abc123" % slug
        d = os.path.join(self.drafts, "transport-%s-%s" % (DAY, u))
        os.makedirs(d)
        for k, text in drafts.items():
            put(os.path.join(d, k + ".md"), text)
        r = subprocess.run([sys.executable, os.path.join(self.bd, "tools", "remember_bundle.py"), "--drafts", d,
                            "--project", PROJECT, "--unit", u, "--date", DAY, "--inbox", self.inbox,
                            "--bundles", self.bundles], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        name = "bundle_%s-research-%s-%s.json" % (DAY, PROJECT, u)
        with io.open(self.draft_ledger, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"t": 1.0, "slug": slug + "_memory", "sha": "f" * 40, "project": PROJECT, "unit": u,
                                 "drafts_dir": d, "ids": [{"id": k, "claim": "c"} for k in drafts],
                                 "outcome": "drafted", "bundle": os.path.join(self.inbox, name)}) + "\n")
        return name

    # ------------------------------------------------------------------------------------------------ tests
    def test_ingest_lands_a_bundle_as_it_is(self):
        name = self.built("now", {"toy-a": draft("toy-a", "A holds."), "toy-b": draft("toy-b", "B.")})
        rc, out = self.tool("ingest", os.path.join(self.inbox, name), "--push")
        self.assertEqual(rc, 0, out)
        self.assertIn("LANDED %s" % name, out)
        self.assertIn("secret scan: clean", out)
        self.assertEqual(self.transport_calls(), ["hold", "release"])
        b = json.loads(get(os.path.join(self.bundles, name)))
        for e in b["entries"]:
            self.assertIn("unaudited", e["statement"].lower())
        self.assertIn("note: INDEX_REFRESH_PENDING", out)
        self.assertEqual(git(self.bd, "rev-parse", "HEAD"), git(self.bd, "rev-parse", "origin/main"))
        self.assertIn("land cards: ", git(self.bd, "log", "-1", "--format=%s"))
        self.assertEqual(git(self.bd, "status", "--porcelain"), "")
        landed = [r for r in self.rows(self.draft_ledger) if r["outcome"] == "landed"]
        self.assertEqual([r["slug"] for r in landed], ["now_memory"])
        self.assertEqual(self.ingest_runs(), 1)
        rc, out = self.tool("ingest", os.path.join(self.inbox, name), "--push")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.ingest_runs(), 1)
        self.assertEqual(len([r for r in self.rows(self.draft_ledger) if r["outcome"] == "landed"]), 1)

    def test_ingest_on_a_brain_data_that_is_no_repository(self):
        name = self.built("norepo", {"toy-a": draft("toy-a", "A holds.")})
        shutil.rmtree(os.path.join(self.bd, ".git"))
        rc, out = self.tool("ingest", os.path.join(self.inbox, name))
        self.assertEqual(rc, 0, out)
        self.assertIn("LANDED %s" % name, out)
        self.assertIn("not committed: ", out)
        self.assertEqual(self.ingest_runs(), 1)

    def test_ingest_with_no_remote_commits_and_stops_there(self):
        name = self.built("noremote", {"toy-a": draft("toy-a", "A holds.")})
        git(self.bd, "remote", "remove", "origin")
        rc, out = self.tool("ingest", os.path.join(self.inbox, name))
        self.assertEqual(rc, 0, out)
        self.assertIn("not pushed: ", out)
        self.assertIn("land cards: ", git(self.bd, "log", "-1", "--format=%s"))

    def test_ingest_stops_while_a_transport_pass_runs(self):
        name = self.built("busy", {"toy-a": draft("toy-a", "A holds.")})
        put(self.procs, "python3 /x/local/runtime/dreaming/math_transport.py run\n")
        rc, out = self.tool("ingest", os.path.join(self.inbox, name))
        self.assertEqual(rc, 1, out)
        self.assertIn("STOPPED: ingest: a writer started", out)
        self.assertEqual(self.transport_calls(), [])
        self.assertEqual(self.ingest_runs(), 0)

    def test_ingest_keeps_a_hold_set_by_someone_else(self):
        name = self.built("held", {"toy-a": draft("toy-a", "A holds.")})
        until = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + 7200))
        put(os.path.join(self.stubs, "math_transport_HOLD.json"), json.dumps({"until": until, "by": "a-study"}))
        rc, out = self.tool("ingest", os.path.join(self.inbox, name))
        self.assertEqual(rc, 0, out)
        self.assertIn("held already", out)
        self.assertEqual(self.transport_calls(), [])
        self.assertTrue(os.path.exists(os.path.join(self.stubs, "math_transport_HOLD.json")))

    def test_ingest_refuses_a_pending_bundle(self):
        rc, out = self.tool("ingest", os.path.join(self.inbox, "bundle_x-claude.json.pending"))
        self.assertEqual(rc, 1, out)
        self.assertIn("give a bundle_<slug>.json", out)

    def test_ingest_all_lands_each_bundle_in_its_own_pass(self):
        a = self.built("first", {"toy-a": draft("toy-a", "A holds.")})
        b = self.built("second", {"toy-b": draft("toy-b", "B holds.")})
        os.utime(os.path.join(self.inbox, a), (1000, 1000))         # oldest first
        rc, out = self.tool("ingest", os.path.join(self.inbox, b))
        self.assertEqual(rc, 1, out)
        self.assertIn("ingest-all", out)
        rc, out = self.tool("ingest-all", "--push")
        self.assertEqual(rc, 0, out)
        self.assertLess(out.index("LANDED %s" % a), out.index("LANDED %s" % b))
        self.assertEqual(self.ingest_runs(), 2)
        self.assertEqual(self.transport_calls(), ["hold", "release", "hold", "release"])
        self.assertEqual([r["draft"] for r in self.rows(os.path.join(self.bundles, "landed.jsonl"))],
                         ["masters-brain/" + a, "masters-brain/" + b])
        self.assertFalse(os.path.exists(os.path.join(self.inbox, ".held")))
        self.assertEqual(git(self.bd, "rev-parse", "HEAD"), git(self.bd, "rev-parse", "origin/main"))
        rc, out = self.tool("ingest-all", "--push")
        self.assertEqual(rc, 0, out)
        self.assertIn("no bundle waits", out)
        self.assertEqual(self.ingest_runs(), 2)

    def test_ingest_all_stopped_puts_every_bundle_back(self):
        a = self.built("one", {"toy-a": draft("toy-a", "A holds.")})
        b = self.built("two", {"toy-b": draft("toy-b", "B holds.")})
        put(self.procs, "python3 /x/local/runtime/dreaming/math_transport.py run\n")
        rc, out = self.tool("ingest-all")
        self.assertEqual(rc, 1, out)
        self.assertIn("0 of 2 landed", out)
        self.assertEqual(sorted(f for f in os.listdir(self.inbox) if f.startswith("bundle_")), sorted([a, b]))
        self.assertFalse(os.path.exists(os.path.join(self.inbox, ".held")))
        self.assertEqual(self.ingest_runs(), 0)
        os.makedirs(os.path.join(self.inbox, ".held"))                 # a run killed mid-way leaves one parked
        os.replace(os.path.join(self.inbox, b), os.path.join(self.inbox, ".held", b))
        put(self.procs, "")
        rc, out = self.tool("ingest-all")
        self.assertEqual(rc, 0, out)
        self.assertIn("LANDED %s" % b, out)
        self.assertEqual(self.ingest_runs(), 2)

    def test_paths_stay_in_the_temp_folder(self):
        spec = importlib.util.spec_from_file_location("mtl_under_test", TOOL)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        old = dict(os.environ)
        try:
            os.environ.clear()
            os.environ.update(self.env)
            c = m.cfg()
        finally:
            os.environ.clear()
            os.environ.update(old)
        for k, v in c.items():
            if k in ("scan",) or not v:
                continue
            self.assertTrue(os.path.abspath(v).startswith(self.tmp + os.sep), "%s = %s" % (k, v))

    def test_pass_lands_commits_and_pushes(self):
        name, audit, folder = self.unit("pass", {"toy-a": draft("toy-a", "A holds."), "toy-b": draft("toy-b", "B.")},
                                        {"toy-a": self.pass_v(), "toy-b": self.pass_v()})
        sha = git(self.checks, "log", "-1", "--format=%h", "--abbrev=7")
        rc, out = self.tool("land", os.path.join(self.inbox, name), "--push")
        self.assertEqual(rc, 0, out)
        js = name[:-8]
        self.assertIn("LANDED %s" % js, out)
        self.assertIn("secret scan: clean", out)
        self.assertEqual(self.pendings(), [])
        b = json.loads(get(os.path.join(self.bundles, js)))
        for e in b["entries"]:
            self.assertIn("(checks commit %s)" % sha, e["statement"])
            self.assertNotIn("unaudited", e["statement"].lower())
        reads = get(os.path.join(self.bundles, "reads.log"))
        self.assertIn("# math:masters.%s:toy-a (%s)" % (PROJECT, js), reads)
        self.assertIn("checks audits/audit-pass (%s)." % sha, reads)
        reviews = self.rows(os.path.join(self.pop, "reviews.jsonl"))
        self.assertEqual(sorted(r["key"][2] for r in reviews), ["sound", "sound"])
        self.assertEqual(git(self.bd, "rev-parse", "HEAD"), git(self.bd, "rev-parse", "origin/main"))
        self.assertIn("land audited cards", git(self.bd, "log", "-1", "--format=%s"))
        self.assertEqual(git(self.bd, "status", "--porcelain"), "")
        landed = [r for r in self.rows(self.draft_ledger) if r["outcome"] == "landed"]
        self.assertEqual(len(landed), 1)
        self.assertEqual(landed[0]["slug"], "pass_memory")
        self.assertEqual(self.ingest_runs(), 1)
        rc, out = self.tool("land", os.path.join(self.inbox, name), "--push")
        self.assertEqual(rc, 0, out)
        self.assertIn("landed already", out)
        self.assertEqual(self.ingest_runs(), 1)

    def test_fix_rebuilds_under_a_new_unit(self):
        name, audit, folder = self.unit(
            "fix", {"toy-a": draft("toy-a", "A holds for all n.", extra="The bound is 0.34.")},
            {"toy-a": {"verdict": "FIX", "label": label(corrected="'for all n' to 'for n <= 8'"),
                       "checks_commit": "<sha>", "summary": "Reran n <= 8; corrected the range.",
                       "fix": [{"old": "A holds for all n.", "new": "A holds for n <= 8."},
                               {"old": "The bound is 0.34.", "new": "The bound is 0.3375."}]}})
        rc, out = self.tool("land", os.path.join(self.inbox, name))
        self.assertEqual(rc, 0, out)
        self.assertIn("not pushed (no --push)", out)
        new = "bundle_%s-research-%s-t-fix-abc123-2-claude.json" % (TODAY, PROJECT)
        self.assertTrue(os.path.exists(os.path.join(self.bundles, new)), os.listdir(self.bundles))
        self.assertTrue(os.path.isdir(os.path.join(self.drafts, folder + "-2")))
        st = json.loads(get(os.path.join(self.bundles, new)))["entries"][0]["statement"]
        self.assertIn("A holds for n <= 8.", st)
        self.assertIn("The bound is 0.3375.", st)
        self.assertIn("corrected: ", st)
        self.assertEqual(self.pendings(), [])
        self.assertEqual([r["key"][2] for r in self.rows(os.path.join(self.pop, "reviews.jsonl"))], ["corrected"])
        self.assertNotEqual(git(self.bd, "rev-parse", "HEAD"), git(self.bd, "rev-parse", "origin/main"))
        landed = [r for r in self.rows(self.draft_ledger) if r["outcome"] == "landed"]
        self.assertEqual(landed[0]["unit"], "t-fix-abc123-2")

    def test_fail_only_deletes_and_records(self):
        fu = [{"kind": "card", "source": "memory/toy.md", "what": "Lemma T.", "why": "no card has it"}]
        name, audit, folder = self.unit("fail", {"toy-a": draft("toy-a", "A.")},
                                        {"toy-a": {"verdict": "FAIL", "why": "progress only"}}, followups=fu)
        head = git(self.bd, "rev-parse", "HEAD")
        rc, out = self.tool("land", os.path.join(self.inbox, name))
        self.assertEqual(rc, 0, out)
        self.assertIn("nothing to land", out)
        self.assertEqual(self.pendings(), [])
        self.assertEqual(self.ingest_runs(), 0)
        self.assertEqual(git(self.bd, "rev-parse", "HEAD"), head)
        self.assertEqual([r["outcome"] for r in self.rows(self.draft_ledger)], ["drafted", "audit_failed"])
        self.assertEqual([r["what"] for r in self.jsonl("followups.jsonl")], ["Lemma T."])
        rc, out = self.tool("scan", "--land")
        self.assertEqual(rc, 0, out)
        self.assertIn("nothing to land", out)
        self.assertEqual(len(self.rows(self.draft_ledger)), 2)

    def test_mixed_unit_drops_the_failed_draft_and_its_links(self):
        fu = [{"kind": "link", "from": "claim_" + "a" * 64, "to": "math:masters.other:thing", "rel": "related",
               "why": "same bound"},
              {"kind": "card", "source": "memory/toy.md", "what": "Prop. thintube.", "why": "missing"}]
        drafts = {"toy-a": draft("toy-a", "A.", links=[("uses", "toy-c")]),
                  "toy-b": draft("toy-b", "B is 2.", links=[("related", "toy-a")]),
                  "toy-c": draft("toy-c", "C.")}
        verdicts = {"toy-a": self.pass_v(),
                    "toy-b": {"verdict": "FIX", "label": label(corrected="2 to 3"), "checks_commit": "<sha>",
                              "summary": "Corrected the value.", "fix": [{"old": "B is 2.", "new": "B is 3."}]},
                    "toy-c": {"verdict": "FAIL", "why": "duplicate of a store card"}}
        name, audit, folder = self.unit("mixed", drafts, verdicts, followups=fu)
        self.env["MATH_TRANSPORT_LAND_FLAG"] = os.path.join(self.state, "flag_on")
        put(self.env["MATH_TRANSPORT_LAND_FLAG"], "")
        rc, out = self.tool("scan", "--land")
        self.assertEqual(rc, 0, out)
        new = "bundle_%s-research-%s-t-mixed-abc123-2-claude.json" % (TODAY, PROJECT)
        b = json.loads(get(os.path.join(self.bundles, new)))
        self.assertEqual(sorted(e["key"] for e in b["entries"]), ["toy-a", "toy-b"])
        a = [e for e in b["entries"] if e["key"] == "toy-a"][0]
        self.assertNotIn("toy-c", a["statement"])
        self.assertIn("B is 3.", [e for e in b["entries"] if e["key"] == "toy-b"][0]["statement"])
        self.assertEqual(sorted(r["key"][2] for r in self.rows(os.path.join(self.pop, "reviews.jsonl"))),
                         ["corrected", "sound"])
        self.assertEqual(len(self.jsonl("followups.jsonl")), 2)
        rc, out = self.tool("scan", "--land")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.jsonl("followups.jsonl")), 2)
        self.assertEqual(self.ingest_runs(), 1)

    def test_bad_label_is_refused(self):
        bad = self.pass_v(label="STATUS: checked (looked at it; check.py (checks commit <sha>)).")
        name, audit, folder = self.unit("badlabel", {"toy-a": draft("toy-a", "A.")}, {"toy-a": bad})
        rc, out = self.tool("check", os.path.join(audit, "VERDICTS.json"))
        self.assertEqual(rc, 1, out)
        self.assertIn("label must match", out)
        rc, out = self.tool("land", os.path.join(self.inbox, name), "--audit", audit)
        self.assertEqual(rc, 1, out)
        self.assertIn("STOPPED: verdicts", out)
        rc, out = self.tool("scan")
        self.assertIn("skip audits/audit-badlabel/VERDICTS.json", out)
        self.assertEqual(len(self.pendings()), 2)
        self.assertEqual(self.ingest_runs(), 0)

    def test_wrong_types_and_an_unappliable_fix_do_not_stop_the_scan(self):
        odd = os.path.join(self.checks, "audits", "audit-odd")
        os.makedirs(odd)
        self.write_verdicts(odd, {"schema": "math-transport-verdicts/1", "reviewer": "test-auditor",
                                  "units": [{"bundle": ["x"], "drafts": {}, "entries": {"k": {"verdict": ["PASS"]}}}],
                                  "followups": [{"kind": ["card"]}]})
        rc, out = self.tool("check", os.path.join(odd, "VERDICTS.json"))
        self.assertEqual(rc, 1, out)
        self.assertNotIn("Traceback", out)
        bad_fix = {"verdict": "FIX", "label": label(corrected="x"), "checks_commit": "<sha>", "summary": "s",
                   "fix": [{"old": "text that is not in the draft", "new": "y"}]}
        n_fix, _, _ = self.unit("nofix", {"toy-a": draft("toy-a", "A.")}, {"toy-a": bad_fix})
        n_ok, _, _ = self.unit("good", {"toy-b": draft("toy-b", "B.")}, {"toy-b": self.pass_v()})
        put(self.env["MATH_TRANSPORT_LAND_FLAG"], "")
        rc, out = self.tool("scan", "--land")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("skip audits/audit-odd/VERDICTS.json", out)
        self.assertIn("skip %s: apply: toy-a.md: an old text occurs 0 times" % n_fix, out)
        self.assertIn("LANDED %s" % n_ok[:-8], out)
        self.assertTrue(os.path.exists(os.path.join(self.inbox, n_fix)))

    def test_incomplete_verdicts_are_skipped(self):
        name, audit, folder = self.unit("partial", {"toy-a": draft("toy-a", "A."), "toy-b": draft("toy-b", "B.")},
                                        {"toy-a": self.pass_v()})
        put(self.env["MATH_TRANSPORT_LAND_FLAG"], "")
        rc, out = self.tool("scan", "--land")
        self.assertEqual(rc, 0, out)
        self.assertIn("skip %s: the verdicts cover ['toy-a'], the bundle holds ['toy-a', 'toy-b']" % name, out)
        rc, out = self.tool("land", os.path.join(self.inbox, name))
        self.assertEqual(rc, 1, out)
        self.assertEqual(len(self.pendings()), 2)
        self.assertEqual(self.ingest_runs(), 0)

    def test_uncommitted_or_changed_verdicts_are_not_used(self):
        name, audit, folder = self.unit("uncommitted", {"toy-a": draft("toy-a", "A.")}, {"toy-a": self.pass_v()},
                                        commit=False)
        put(self.env["MATH_TRANSPORT_LAND_FLAG"], "")
        rc, out = self.tool("scan", "--land")
        self.assertEqual(rc, 0, out)
        self.assertIn("not committed", out)
        self.assertIn("nothing to land", out)
        rc, out = self.tool("land", os.path.join(self.inbox, name), "--audit", audit)
        self.assertEqual(rc, 1, out)
        self.assertIn("not committed", out)
        git(self.checks, "add", "--", os.path.relpath(audit, self.checks))
        git(self.checks, "commit", "-q", "-m", "audit")
        p = os.path.join(audit, "VERDICTS.json")
        put(p, "\n", "a")
        rc, out = self.tool("scan", "--land")
        self.assertIn("changed since its last commit", out)
        self.assertEqual(len(self.pendings()), 2)
        self.assertEqual(self.ingest_runs(), 0)

    def test_scan_is_idempotent_and_one_bundle_per_ingest(self):
        n1, _, _ = self.unit("one", {"toy-a": draft("toy-a", "A.")}, {"toy-a": self.pass_v()})
        n2, _, _ = self.unit("two", {"toy-b": draft("toy-b", "B.")}, {"toy-b": self.pass_v()})
        rc, out = self.tool("scan")
        self.assertIn("ready %s" % n1, out)
        self.assertIn("ready %s" % n2, out)
        put(self.env["MATH_TRANSPORT_LAND_FLAG"], "")
        rc, out = self.tool("scan", "--land")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.ingest_runs(), 2)
        led = self.rows(os.path.join(self.pop, "integration_ledger.jsonl"))
        self.assertEqual([r["draft"].split("/")[1] for r in led], [n1[:-8], n2[:-8]])
        head = git(self.bd, "rev-parse", "HEAD")
        nlog = len(git(self.bd, "log", "--format=%H").split())
        rc, out = self.tool("scan", "--land")
        self.assertEqual(rc, 0, out)
        self.assertIn("nothing to land", out)
        self.assertEqual(self.ingest_runs(), 2)
        self.assertEqual(git(self.bd, "rev-parse", "HEAD"), head)
        self.assertEqual(len(git(self.bd, "log", "--format=%H").split()), nlog)
        self.assertEqual(len([r for r in self.rows(self.draft_ledger) if r["outcome"] == "landed"]), 2)

    def test_pending_in_unpushed_range_blocks_push(self):
        name, audit, folder = self.unit("guard", {"toy-a": draft("toy-a", "A.")}, {"toy-a": self.pass_v()})
        stray = os.path.join(self.bundles, "bundle_stray-claude.json.pending")
        put(stray, "{}")
        git(self.bd, "add", "--", os.path.relpath(stray, self.bd))
        git(self.bd, "commit", "-q", "-m", "stray")
        before = git(self.bd, "rev-parse", "origin/main")
        rc, out = self.tool("land", os.path.join(self.inbox, name), "--push")
        self.assertEqual(rc, 1, out)
        self.assertIn("STOPPED: guard: a .pending file", out)
        self.assertEqual(git(self.bd, "ls-remote", os.path.join(self.tmp, "origin.git"), "main")
                         .split()[0], before)

    def test_secret_scan_exit_code_blocks_push(self):
        name, audit, folder = self.unit("scan", {"toy-a": draft("toy-a", "A.")}, {"toy-a": self.pass_v()})
        self.env["MATH_TRANSPORT_LAND_SCAN"] = os.path.join(self.stubs, "scan_fail.py")
        before = git(self.bd, "rev-parse", "origin/main")
        rc, out = self.tool("land", os.path.join(self.inbox, name), "--push")
        self.assertEqual(rc, 1, out)
        self.assertIn("STOPPED: secret scan: exit 1", out)
        self.assertEqual(git(self.bd, "ls-remote", os.path.join(self.tmp, "origin.git"), "main").split()[0], before)

    def test_flag_off_scan_only_reports(self):
        name, audit, folder = self.unit("flag", {"toy-a": draft("toy-a", "A.")}, {"toy-a": self.pass_v()})
        head = git(self.bd, "rev-parse", "HEAD")
        rc, out = self.tool("scan", "--land")
        self.assertEqual(rc, 0, out)
        self.assertIn("ready %s" % name, out)
        self.assertIn("absent; report only", out)
        self.assertEqual(len(self.pendings()), 2)
        self.assertEqual(self.ingest_runs(), 0)
        self.assertEqual(git(self.bd, "rev-parse", "HEAD"), head)
        self.assertFalse(os.path.exists(os.path.join(self.state, "land_ledger.jsonl")))

    def test_agent_claims_are_asserted_first(self):
        name, audit, folder = self.unit("claims", {"toy-a": draft("toy-a", "A.")}, {"toy-a": self.pass_v()})
        log = os.path.join(self.state, "mesh.log")
        put(self.env["MATH_TRANSPORT_LAND_MESH"],
            "import sys\nopen(%r, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
            "sys.exit(3 if sys.argv[-1] == %r else 0)\n" % (log, self.store))
        rc, out = self.tool("land", os.path.join(self.inbox, name), "--agent", "test-agent")
        self.assertEqual(rc, 1, out)
        self.assertIn("STOPPED: claims: test-agent holds no live claim on %s" % self.store, out)
        self.assertEqual(len(self.pendings()), 2)
        self.assertFalse(os.path.exists(os.path.join(self.state, "land_ledger.jsonl")))
        put(self.env["MATH_TRANSPORT_LAND_MESH"], "import sys\nsys.exit(0)\n")
        rc, out = self.tool("land", os.path.join(self.inbox, name), "--agent", "test-agent")
        self.assertEqual(rc, 0, out)
        self.assertTrue(get(log).startswith("assert --agent test-agent --resource "))

    def test_a_running_writer_stops_before_release_and_the_rerun_lands(self):
        name, audit, folder = self.unit("busy", {"toy-a": draft("toy-a", "A.")}, {"toy-a": self.pass_v()})
        put(self.procs, "/usr/bin/python3 /x/tools/record_review.py --claim c\n")
        rc, out = self.tool("land", os.path.join(self.inbox, name))
        self.assertEqual(rc, 1, out)
        self.assertIn("STOPPED: release", out)
        self.assertTrue(os.path.exists(os.path.join(self.inbox, name)))
        put(self.procs, "")
        rc, out = self.tool("scan")
        self.assertIn("resume %s" % name, out)
        rc, out = self.tool("land", os.path.join(self.inbox, name))
        self.assertEqual(rc, 0, out)
        self.assertIn("LANDED", out)


MUTATIONS = (
    ("the .pending guard removed", 'pend = [l for l in out.splitlines() if l.endswith(".pending")]', "pend = []",
     "test_pending_in_unpushed_range_blocks_push"),
    ("an uncommitted VERDICTS.json accepted", "    if why:\n        errs.insert(0, why)\n", "",
     "test_uncommitted_or_changed_verdicts_are_not_used"),
)


@unittest.skipIf(os.environ.get("MTL_TOOL"), "the mutants run the other tests, not this one")
class Mutations(unittest.TestCase):
    def test_each_mutation_fails_a_test(self):
        with io.open(TOOL, encoding="utf-8") as fh:
            src = fh.read()
        tmp = tempfile.mkdtemp(prefix="mtl_mut_")
        try:
            for what, old, new, test in MUTATIONS:
                self.assertEqual(src.count(old), 1, "mutation site moved: %s" % what)
                mut = os.path.join(tmp, "math_transport_land.py")
                put(mut, src.replace(old, new))
                env = dict(os.environ, MTL_TOOL=mut)
                r = subprocess.run([sys.executable, "-B", os.path.abspath(__file__), "Lander." + test],
                                   capture_output=True, text=True, env=env, timeout=600)
                self.assertNotEqual(r.returncode, 0, "mutation not caught (%s):\n%s" % (what, r.stderr[-800:]))
                self.assertIn("FAILED (failures=1)", r.stderr, "the mutant broke the test some other way (%s):\n%s"
                              % (what, r.stderr[-800:]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
