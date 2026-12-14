#!/usr/bin/env python3
"""math_transport_land.py - land a card bundle in the math store: as it is (ingest), or after an audit of a bundle
held back for one (the verdict route: apply, land, scan). The landing route of /remember and /digest, made one tool.

Since the owner's ruling of 10 Dec 2026 Claude's cards land at once, marked unaudited, as the creator's land unverified:
the writers (math_transport_draft.py, /remember, /digest) build bundle_<slug>.json, and `ingest` lands it. Every
ingest runs inside an hour's hold on the memory transport (math_transport.py hold), the creator's write lease: the
transport is the one writer of the store on its own clock, and a second writer during an ingest gets the bundle
rejected with its name spent.

    math_transport_land.py ingest <bundle_....json> [--agent ID] [--push]
        check, the lock, the one-writer check, the hold, one ingest through the launcher, the hold released, the ledger
        line read (an INDEX_REFRESH_PENDING line gets a note: which index stopped, and how to rebuild the prefilter),
        landed.jsonl, the drafter ledger's landed row for a transport bundle, commit by path, the guard and the
        secret scan, and with --push only the push. A stopped run is run again: a stage already done is skipped.

    math_transport_land.py ingest-all [--agent ID] [--push]
        every bundle_*.json waiting in the inbox (not yet seen by the integrator), oldest first, each landed as ingest
        lands one and in its own integrator pass: the others wait in the inbox's .held folder, which the integrator
        does not read, and go back to the inbox when the run ends or stops. Stops at the first failure; run it again.
        A session runs this when the nightly drafter's bundles wait (transport_backlog_hook.py says so when /remember
        or /digest starts). Nothing lands on its own clock: MATH_TRANSPORT_LAND_ON is not read here.

The verdict route below is for a bundle someone held back as ...-claude.json.pending for an audit before it lands;
nothing builds one by default. An independent auditor checks them and writes VERDICTS.json beside VERDICTS.md in its audit folder (checks repository,
audits/<folder>/), then commits it. math_transport_land_audit_brief.txt beside this file is the brief that tells an
auditor how; the schema:

    {"schema": "math-transport-verdicts/1",
     "reviewer": "opus-independent-auditor-2026-12-09",          the record_review --reviewer label
     "units": [{"bundle": "bundle_<date>-research-<project>-<unit>-claude.json.pending",
                "drafts": "<the drafts folder it was built from, a name under inbox/remember-drafts/>",
                "entries": {"<entry key>": {"verdict": "PASS", "label": "STATUS: checked (Audited ...).",
                                            "checks_commit": "<sha>", "summary": "..."},
                            "<entry key>": {"verdict": "FIX", "label": "...; corrected: ...).", "checks_commit": "<sha>",
                                            "summary": "...", "fix": [{"old": "<exact text>", "new": "<text>"}]},
                            "<entry key>": {"verdict": "FAIL", "why": "..."}}}],
     "followups": [{"kind": "card", "source": "<file or memory>", "what": "...", "why": "..."},
                   {"kind": "link", "from": "<claim id or math: id>", "to": "<claim id or math: id>", "rel": "related",
                    "why": "..."}]}

A label is STATUS: (checked|established|literature) (Audited ...) and names "(checks commit X)" with X its
checks_commit: a commit of the checks repository, or the literal <sha>, which becomes the commit that last changed
VERDICTS.json. A unit's entries must be exactly the bundle's entry keys (and the drafts folder's files, when a FIX or
FAIL rebuilds it). A unit the auditor is not sure of stays out of the file.

    math_transport_land.py check VERDICTS.json             validate the file (and against the inbox, when the bundles are there)
    math_transport_land.py apply <pending> [--audit DIR] [--agent ID]
        FIX pairs applied and FAIL drafts dropped into a new drafts folder <folder>-N, rebuilt by the writer under the
        unit <unit>-N; the superseded .pending (inbox and its copy in bundles/) deleted. A unit with every entry FAIL:
        nothing is built, the .pending is deleted, the drafter ledger gets an audit_failed row. All PASS: nothing to do.
    math_transport_land.py land <pending> [--audit DIR] [--agent ID] [--push]
        apply when needed, then: pass each label, check, release, the one-writer check, one ingest through the
        launcher, the integration ledger line, landed, record_review per entry (reads.log), follow-ups, the drafter
        ledger's landed row, commit by path, the guard against a .pending added in origin/main..HEAD, the secret scan
        (scan_secrets.py --range origin/main..HEAD, its exit code decides), and with --push only: git push origin main
        (never forced). Every stage is skipped when already done, so a stopped landing resumes where it stopped.
    math_transport_land.py scan [--land] [--push] [--agent ID]
        every committed VERDICTS.json under the checks repository's audits/, the .pending files it covers, and the
        landings this tool started and did not finish. With --land: each in turn, one bundle per ingest run, stopping at
        the first failure; only while the flag file MATH_TRANSPORT_LAND_ON sits beside this file (absent: report only).

Stops at the first failure with "STOPPED: <stage>: <why>" and exit 1. --agent ID asserts the agent's mesh claims on
the inbox, bundles/, the drafter ledger, the store and git:<brain-data> before anything is changed. The launcher is bin/ingest and
bin/his where they run (macOS), brain.py ingest and brain.py his otherwise (Windows); the ingest runs at low priority.
Follow-ups go to math_transport_followups.jsonl beside the drafter ledger (once per content); this tool drafts nothing.
State: math_transport_land_ledger.jsonl beside the drafter ledger (a unit applied, failed or landed).

Paths (tests set every one): BRAIN_DATA_DIR, MATHBRAIN_STORE, MATH_TRANSPORT_DRAFT_LEDGER, MATH_TRANSPORT_DRAFT_DRAFTS,
MATH_TRANSPORT_LAND_{CHECKS, LEDGER, FOLLOWUPS, FLAG, LOCK, WRITER, DIGEST, INGEST, HIS, SCAN, INTEGRATION_LEDGER,
MESH, PROCS}. INGEST and HIS may name a .py file (run with this Python); PROCS names a file of process command lines
that stands in for the process table.
"""
import glob
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser("~")
CHECKS_DEFAULT = os.path.join(HOME, "{{PROJECTS_DIR}}", "checks")
CONTRIBUTOR = "masters-brain"
SCHEMA = "math-transport-verdicts/1"
LABEL_RE = re.compile(r"STATUS: (checked|established|literature) \(Audited .+\)\.?\Z")
SHA_RE = re.compile(r"[0-9a-f]{7,40}\Z")
CLAIM_RE = re.compile(r"claim_[0-9a-f]{64}\Z")
LOGICAL_RE = re.compile(r"math:[a-z0-9._/\-]+:[a-z0-9._/\-]+\Z")
KEY_RE = re.compile(r"[a-z0-9][a-z0-9.\-]{0,255}\Z")
REVIEWER_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\-]{2,79}\Z")
PENDING_RE = re.compile(r"bundle_[^/\\]+-claude\.json\.pending\Z")
NAME_RE = re.compile(r"bundle_(\d{4}-\d{2}-\d{2})-research-(.+)-claude\.json\.pending\Z")
UNAUDITED = "own-work draft; unaudited"
RELATIONS = ("uses", "used_by", "cites", "derives", "refutes", "generalizes", "special_case_of", "analogous_to",
             "related", "distinct_from", "fails_under", "contradicts", "supports", "part_of", "has_part", "about",
             "subject_of", "reduces_to", "answers")
FIELDS = {"PASS": {"verdict", "label", "checks_commit", "summary"},
          "FIX": {"verdict", "label", "checks_commit", "summary", "fix"},
          "FAIL": {"verdict", "why"}}
LOCK_STALE_S = 3 * 3600


class Stop(Exception):
    """A stage failed: the message says which and why."""


def cfg():
    """Every path, read from the environment at call time (tests point each one into a temp folder)."""
    e = os.environ.get
    up = 3 if os.path.basename(os.path.dirname(HERE)) == "runtime" else 2     # local/runtime/dreaming or framework/dreaming
    root = os.path.abspath(os.path.join(HERE, *[".."] * up))
    bd = os.path.abspath(e("BRAIN_DATA_DIR") or os.path.join(root, "brain-data"))
    brain = os.path.dirname(bd)
    store = e("MATHBRAIN_STORE") or os.path.join(brain, "local", "population", "brain.sqlite3")
    led = e("MATH_TRANSPORT_DRAFT_LEDGER") or os.path.join(HERE, "math_transport_draft_ledger.jsonl")
    sd = os.path.dirname(os.path.abspath(led))
    mesh = e("MATH_TRANSPORT_LAND_MESH") or next(
        (p for p in (os.path.join(brain, "framework", "mesh", "agent_mesh.py"),
                     os.path.join(brain, "local", "framework-tree", "mesh", "agent_mesh.py")) if os.path.isfile(p)), "")
    return {
        "brain": brain, "bd": bd, "store": store,
        "inbox": os.path.join(bd, "inbox", CONTRIBUTOR),
        "bundles": os.path.join(bd, "bundles", CONTRIBUTOR),
        "drafts": e("MATH_TRANSPORT_DRAFT_DRAFTS") or os.path.join(bd, "inbox", "remember-drafts"),
        "writer": e("MATH_TRANSPORT_LAND_WRITER") or os.path.join(bd, "tools", "remember_bundle.py"),
        "digest": e("MATH_TRANSPORT_LAND_DIGEST") or os.path.join(bd, "tools", "digest_bundle.py"),
        "ingest": e("MATH_TRANSPORT_LAND_INGEST") or "",
        "his": e("MATH_TRANSPORT_LAND_HIS") or "",
        "scan": e("MATH_TRANSPORT_LAND_SCAN") or os.path.join(HERE, "scan_secrets.py"),
        "int_ledger": e("MATH_TRANSPORT_LAND_INTEGRATION_LEDGER") or os.path.join(os.path.dirname(store),
                                                                                   "integration_ledger.jsonl"),
        "objects": os.path.join(os.path.dirname(store), "objects"),
        "draft_ledger": led,
        "land_ledger": e("MATH_TRANSPORT_LAND_LEDGER") or os.path.join(sd, "math_transport_land_ledger.jsonl"),
        "followups": e("MATH_TRANSPORT_LAND_FOLLOWUPS") or os.path.join(sd, "math_transport_followups.jsonl"),
        "flag": e("MATH_TRANSPORT_LAND_FLAG") or os.path.join(HERE, "MATH_TRANSPORT_LAND_ON"),
        "lock": e("MATH_TRANSPORT_LAND_LOCK") or os.path.join(sd, "math_transport_land.lock"),
        "checks": e("MATH_TRANSPORT_LAND_CHECKS") or CHECKS_DEFAULT,
        "mesh": mesh,
        "procs": e("MATH_TRANSPORT_LAND_PROCS") or "",
        # the installed transport, the copy the 15-minute job runs: its hold file sits beside it
        "transport": e("MATH_TRANSPORT_LAND_TRANSPORT") or next(
            (p for p in (os.path.join(brain, "local", "runtime", "dreaming", "math_transport.py"),) if os.path.isfile(p)), ""),
    }


# ------------------------------------------------------------------------------------------------ small helpers
def _env(git_locks=True):
    """The environment for a child: no inherited GIT_* (a git hook sets GIT_DIR; scan_secrets refuses overrides), no
    MATH_RECALL_* (a debug variable spawns a shared recall server), UTF-8."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "MATH_RECALL_"))}
    env["PYTHONUTF8"] = "1"
    if not git_locks:
        env["GIT_OPTIONAL_LOCKS"] = "0"
    return env


def run(cmd, cwd=None, low=False, git_locks=True, timeout=3600):
    """(rc, stdout + stderr). low: nice 10 on macOS, below-normal priority on Windows."""
    kw = {}
    if os.name == "nt":                           # CREATE_NO_WINDOW: no console flashes up; below normal when low
        kw["creationflags"] = 0x08000000 | (0x00004000 if low else 0)
    elif low and shutil.which("nice"):
        cmd = ["nice", "-n", "10"] + list(cmd)
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=timeout, env=_env(git_locks), **kw)
    except (OSError, subprocess.TimeoutExpired) as ex:
        return 127, "could not run %s: %r" % (cmd[0], ex)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace").strip()


def git(repo, *args, locks=True):
    return run(["git", "-C", repo] + list(args), git_locks=locks, timeout=600)


def py(path, *args, cwd=None, low=False):
    return run([sys.executable, "-s", "-B", path] + [str(a) for a in args], cwd=cwd or os.path.dirname(path), low=low)


def read(path):
    with io.open(path, encoding="utf-8") as fh:
        return fh.read()


def rows(path):
    out = []
    try:
        with io.open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if isinstance(o, dict):
                    out.append(o)
    except OSError:
        pass
    return out


def append(path, row):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, (json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8"))
    finally:
        os.close(fd)


def same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def remove_pending(c, path):
    """Delete a waiting bundle; only a *-claude.json.pending directly in the inbox or bundles/ store folder."""
    if not (os.path.basename(path).endswith("-claude.json.pending")
            and any(same(os.path.dirname(path), d) for d in (c["inbox"], c["bundles"]))):
        raise Stop("delete: refused %s (only a .json.pending in %s or %s)" % (path, c["inbox"], c["bundles"]))
    if os.path.exists(path):
        os.remove(path)


def front(text, key):
    head = text.split("\n---", 2)[0] if text.startswith("---") else ""
    m = re.search(r"^%s:\s*(.+)$" % re.escape(key), head, re.M)
    return m.group(1).strip() if m else ""


def say(msg):
    print(msg)
    sys.stdout.flush()


# ------------------------------------------------------------------------------------------------ the verdict file
def validate(doc):
    """[errors] for a parsed VERDICTS.json; [] when it keeps the schema."""
    errs = []
    if not isinstance(doc, dict):
        return ["the file is not a JSON object"]
    extra = set(doc) - {"schema", "reviewer", "units", "followups"}
    if extra:
        errs.append("unknown top-level keys %s" % sorted(extra))
    if doc.get("schema") != SCHEMA:
        errs.append("schema must be %r" % SCHEMA)
    if not isinstance(doc.get("reviewer"), str) or not REVIEWER_RE.match(doc.get("reviewer") or ""):
        errs.append("reviewer: a label of 3-80 letters, digits, '.', '_', ':' or '-' (opus-independent-auditor-<date>)")
    units = doc.get("units")
    if not isinstance(units, list) or not units:
        errs.append("units: a non-empty list")
        units = []
    seen = set()
    for i, u in enumerate(units):
        at = "units[%d]" % i
        if not isinstance(u, dict) or set(u) != {"bundle", "drafts", "entries"}:
            errs.append("%s: exactly the keys bundle, drafts, entries" % at)
            continue
        b, d, ents = u["bundle"], u["drafts"], u["entries"]
        if not isinstance(b, str) or not PENDING_RE.match(b):
            errs.append("%s: bundle must be a file name bundle_...-claude.json.pending" % at)
        elif b in seen:
            errs.append("%s: bundle %s named twice" % (at, b))
        else:
            seen.add(b)
        if not isinstance(d, str) or not d or d in (".", "..") or re.search(r"[/\\]", d):
            errs.append("%s: drafts must be a folder name under inbox/remember-drafts (no path)" % at)
        if not isinstance(ents, dict) or not ents:
            errs.append("%s: entries must be a non-empty object" % at)
            continue
        for k, v in ents.items():
            ea = "%s.entries[%s]" % (at, k)
            if not KEY_RE.match(k):
                errs.append("%s: not an entry key" % ea)
            if not isinstance(v, dict) or not isinstance(v.get("verdict"), str) or v["verdict"] not in FIELDS:
                errs.append("%s: verdict must be PASS, FIX or FAIL" % ea)
                continue
            want = FIELDS[v["verdict"]]
            if set(v) != want:
                errs.append("%s: a %s takes exactly %s" % (ea, v["verdict"], sorted(want)))
                continue
            if v["verdict"] == "FAIL":
                if not isinstance(v["why"], str) or not v["why"].strip():
                    errs.append("%s: why is empty" % ea)
                continue
            lab, sha = v["label"], v["checks_commit"]
            if not isinstance(lab, str) or not LABEL_RE.match(lab):
                errs.append("%s: label must match STATUS: (checked|established|literature) (Audited ...)" % ea)
            elif not isinstance(sha, str) or not (sha == "<sha>" or SHA_RE.match(sha)):
                errs.append("%s: checks_commit must be a commit (7-40 hex) or <sha>" % ea)
            elif lab.count("(checks commit %s)" % sha) != 1:
                errs.append("%s: label must name (checks commit %s) once" % (ea, sha))
            if not isinstance(v["summary"], str) or not v["summary"].strip():
                errs.append("%s: summary is empty" % ea)
            if v["verdict"] == "FIX":
                if isinstance(lab, str) and "; corrected: " not in lab:
                    errs.append("%s: a FIX label says '; corrected: <what>' before its last bracket" % ea)
                fx = v["fix"]
                if not isinstance(fx, list) or not fx:
                    errs.append("%s: fix must be a non-empty list" % ea)
                    continue
                for j, p in enumerate(fx):
                    if not (isinstance(p, dict) and set(p) == {"old", "new"} and isinstance(p["old"], str)
                            and p["old"] and isinstance(p["new"], str) and p["old"] != p["new"]):
                        errs.append("%s.fix[%d]: {\"old\": <exact text>, \"new\": <text>}, old non-empty and changed" % (ea, j))
    fus = doc.get("followups", [])
    if not isinstance(fus, list):
        errs.append("followups must be a list")
        fus = []
    for i, f in enumerate(fus):
        at = "followups[%d]" % i
        kind = f.get("kind") if isinstance(f, dict) else None
        want = {"card": {"kind", "source", "what", "why"},
                "link": {"kind", "from", "to", "rel", "why"}}.get(kind) if isinstance(kind, str) else None
        if not want or set(f) != want:
            errs.append("%s: a card takes kind, source, what, why; a link takes kind, from, to, rel, why" % at)
            continue
        if any(not isinstance(f[k], str) or not f[k].strip() for k in want):
            errs.append("%s: every field is a non-empty string" % at)
            continue
        if kind == "link":
            for k in ("from", "to"):
                if not (CLAIM_RE.match(f[k]) or LOGICAL_RE.match(f[k])):
                    errs.append("%s: %s must be a full claim id or a math: logical id" % (at, k))
            if f["rel"] not in RELATIONS:
                errs.append("%s: rel must be one of %s" % (at, ", ".join(RELATIONS)))
            if f["from"] == f["to"]:
                errs.append("%s: from and to are the same" % at)
    return errs


def committed(c, path):
    """(full sha of the commit that last changed path, None) or (None, why): tracked and clean in the checks repo."""
    repo = c["checks"]
    rel = os.path.relpath(path, repo)
    rc, out = git(repo, "ls-files", "--error-unmatch", "--", rel, locks=False)
    if rc:
        return None, "not committed (untracked)"
    rc, out = git(repo, "status", "--porcelain", "--", rel, locks=False)
    if rc or out.strip():
        return None, "not committed (changed since its last commit)"
    rc, out = git(repo, "log", "-1", "--format=%H", "--", rel, locks=False)
    if rc or not re.match(r"[0-9a-f]{40,64}$", out.strip()):
        return None, "no commit found"
    return out.strip(), None


def load_verdicts(c, path):
    """(doc, commit, short, errors). Read the committed file; errors stop its use."""
    sha, why = committed(c, path)
    try:
        doc = json.loads(read(path))
    except (OSError, ValueError) as ex:
        return None, sha, "", ["cannot read: %s" % ex]
    try:
        errs = validate(doc)
    except Exception as ex:                       # a shape validate() did not foresee is an error, not a crash
        errs = ["cannot validate: %r" % ex]
    if why:
        errs.insert(0, why)
    short = ""
    if sha:
        rc, out = git(c["checks"], "rev-parse", "--short=7", sha, locks=False)
        short = out.strip() if not rc else sha[:7]
        for u in doc.get("units", []) if not errs else []:
            for k, v in u["entries"].items():
                s = v.get("checks_commit")
                if s and s != "<sha>":
                    rc, _ = git(c["checks"], "cat-file", "-e", s + "^{commit}", locks=False)
                    if rc:
                        errs.append("%s %s: checks commit %s is not a commit of %s" % (u["bundle"], k, s, c["checks"]))
    return doc, sha, short, errs


def final_label(v, short):
    lab = v["label"]
    if v["checks_commit"] == "<sha>":
        lab = lab.replace("(checks commit <sha>)", "(checks commit %s)" % short)
    if not LABEL_RE.match(lab):
        raise Stop("label: %r does not match after the commit is filled in" % lab[:120])
    return lab


def verdict_files(c):
    return sorted(glob.glob(os.path.join(c["checks"], "audits", "*", "VERDICTS.json")))


def find_unit(c, name, audit=None):
    """(verdicts path, doc, commit, short, unit) for the pending bundle named name."""
    files = [os.path.join(audit, "VERDICTS.json")] if audit else verdict_files(c)
    hits = []
    for f in files:
        if not os.path.isfile(f):
            raise Stop("verdicts: no %s" % f)
        doc, sha, short, errs = load_verdicts(c, f)
        if errs:
            if audit:
                raise Stop("verdicts %s: %s" % (f, "; ".join(errs[:5])))
            continue
        for u in doc["units"]:
            if u["bundle"] == name:
                hits.append((f, doc, sha, short, u))
    if len(hits) != 1:
        raise Stop("verdicts: %d committed valid VERDICTS.json name %s" % (len(hits), name))
    return hits[0]


# ------------------------------------------------------------------------------------------------ guards
def processes(c):
    """Command lines of running processes (PROCS file in tests)."""
    if c["procs"]:
        try:
            return read(c["procs"]).splitlines()
        except OSError:
            return []
    if os.name == "nt":
        cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
               "Get-CimInstance Win32_Process | ForEach-Object { $_.CommandLine }"]
    else:
        cmd = ["ps", "-axww", "-o", "command="]
    rc, out = run(cmd, timeout=120)
    if rc:
        raise Stop("writer check: cannot list processes (%s)" % out[-200:])
    return out.splitlines()


def busy(c):
    """The first running writer of this store, or '': its launcher, a recorded read, the memory transport (it writes
    cards straight into the store), or a dream."""
    norm = lambda s: s.replace("\\", "/").lower()
    launch = norm(os.path.join(c["bd"], "bin", "integrate_launch.py"))
    me = norm(os.path.abspath(__file__))
    for line in processes(c):
        n = norm(line)
        if me in n:
            continue
        if launch in n or "record_review.py" in n or "math_transport.py" in n or "run_dream" in n:
            return line.strip()[:160]
    return ""


def assert_claims(c, agent):
    if not agent:
        return
    if not c["mesh"]:
        raise Stop("claims: no agent_mesh.py found for --agent")
    for r in (c["inbox"], c["bundles"], c["draft_ledger"], c["store"], "git:" + c["bd"]):
        rc, out = py(c["mesh"], "assert", "--agent", agent, "--resource", r)
        if rc:
            raise Stop("claims: %s holds no live claim on %s (%s)" % (agent, r, out[-200:]))


class Lock(object):
    """One landing at a time on this brain (a stale lock, older than 3 hours, is taken over)."""

    def __init__(self, c):
        self.path = c["lock"]

    def __enter__(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                os.write(fd, ("%d %s\n" % (os.getpid(), time.strftime("%Y-%m-%d %H:%M:%S"))).encode())
                os.close(fd)
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.path) > LOCK_STALE_S:
                        os.remove(self.path)
                        continue
                except OSError:
                    continue
                raise Stop("lock: another landing holds %s" % self.path)
        raise Stop("lock: cannot take %s" % self.path)

    def __exit__(self, *a):
        try:
            os.remove(self.path)
        except OSError:
            pass


def transport_hold(c, why):
    """Hold the memory transport, the one writer of the store that runs on its own clock, for an hour: the creator's
    write lease (adding-cards.md: take the lease for an hour, since the index refresh after an ingest can run ten
    minutes or more). Returns the release. A hold someone else set that lasts ten more minutes is kept as it is."""
    mt = c["transport"]
    if not mt:
        say("hold: no memory transport installed; nothing to hold")
        return lambda: None
    hold_file = os.path.join(os.path.dirname(mt), "math_transport_HOLD.json")
    try:
        h = json.loads(read(hold_file))
        if time.mktime(time.strptime(h["until"][:19], "%Y-%m-%dT%H:%M:%S")) > time.time() + 600:
            say("hold: the transport is held already (until %s by %s); kept" % (h.get("until"), h.get("by")))
            return lambda: None
    except (OSError, ValueError, KeyError, TypeError):
        pass
    until = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + 3600))
    rc, out = py(mt, "hold", until, "math_transport_land", why)
    if rc or "store held" not in out:
        raise Stop("hold: the transport was not held (%s); nothing ingested" % out[-200:])

    def release():
        rc2, out2 = py(mt, "release", "landing done")
        if rc2:
            say("warning: the transport hold was not released (%s); it lapses at %s" % (out2[-200:], until))
    return release


def refresh_note(c):
    """INDEX_REFRESH_PENDING after an ingest: the entries are in; say which derived index stopped and how to rebuild."""
    st = os.path.join(os.path.dirname(c["store"]), "derived_indexes.refresh.json")
    try:
        d = json.loads(read(st))
        what = "status %s, attempts %s, failure %s" % (d.get("status"), d.get("attempts"), d.get("failure"))
    except (OSError, ValueError):
        what = "%s not readable" % st
    return ("note: INDEX_REFRESH_PENDING - the entries are in; only the recall indexes are stale (%s). The next ingest "
            "retries up to three times; to rebuild the prefilter now: python3 %s build %s"
            % (what, os.path.join(os.path.dirname(c["transport"]) if c["transport"] else HERE, "math_prefilter.py"),
               c["store"]))


# ------------------------------------------------------------------------------------------------ the bundle
def load_bundle(path):
    try:
        return json.loads(read(path))
    except (OSError, ValueError) as ex:
        raise Stop("bundle: cannot read %s (%s)" % (path, ex))


def project_unit(name, bundle):
    """(project, date, unit) from the bundle's name and its entries' namespace masters.<project>."""
    m = NAME_RE.match(name)
    ns = {e.get("namespace") for e in bundle.get("entries", [])}
    if not m or len(ns) != 1 or not str(next(iter(ns))).startswith("masters."):
        raise Stop("bundle: %s is not a research bundle of one project" % name)
    proj = next(iter(ns))[len("masters."):]
    if not m.group(2).startswith(proj + "-"):
        raise Stop("bundle: %s does not carry the project %s" % (name, proj))
    return proj, m.group(1), m.group(2)[len(proj) + 1:]


def lid(e):
    return "math:%s:%s" % (e["namespace"], e["logical_name"])


def spent(c):
    names = {str(r.get("draft", "")).split("/", 1)[-1] for r in rows(c["int_ledger"])}
    if os.path.isdir(c["bundles"]):
        names |= set(os.listdir(c["bundles"]))
    return {n.split(".json")[0] for n in names}


def next_suffix(c, folder, unit, project, date):
    """(new folder name, new unit): the first -N (N >= 2) whose folder is free and whose bundle name is unspent."""
    strip = lambda s: re.sub(r"-\d+$", "", s) if re.search(r"-[0-9a-f]{6}-\d+$", s) else s
    fb, ub = strip(folder), strip(unit)
    used = spent(c)
    n = 2
    while (os.path.exists(os.path.join(c["drafts"], "%s-%d" % (fb, n)))
           or "bundle_%s-research-%s-%s-%d-claude" % (date, project, ub, n) in used):
        n += 1
    return "%s-%d" % (fb, n), "%s-%d" % (ub, n)


def fixed_texts(c, unit, keys):
    """{file: new text} for the drafts that stay, every FIX pair applied once, and the dropped drafts' link lines out."""
    d = os.path.join(c["drafts"], unit["drafts"])
    if not os.path.isdir(d):
        raise Stop("apply: no drafts folder %s" % d)
    files = sorted(f for f in os.listdir(d) if f.endswith(".md"))
    stems = {f[:-3] for f in files}
    if stems != keys:
        raise Stop("apply: drafts %s hold %s, the bundle %s" % (d, sorted(stems), sorted(keys)))
    ents = unit["entries"]
    dropped = set()
    for k, v in ents.items():
        if v["verdict"] == "FAIL":
            t = read(os.path.join(d, k + ".md"))
            dropped.add(front(t, "id") or k)
    out = {}
    for k in sorted(keys):
        v = ents[k]
        if v["verdict"] == "FAIL":
            continue
        t = read(os.path.join(d, k + ".md"))
        for p in v.get("fix", []):
            n = t.count(p["old"])
            if n != 1:
                raise Stop("apply: %s.md: an old text occurs %d times (want 1): %r" % (k, n, p["old"][:100]))
            t = t.replace(p["old"], p["new"])
        for i in dropped:
            t = "".join(l for l in t.splitlines(True) if not re.match(r"- [a-z_]+: \[\[%s\]\]" % re.escape(i), l))
            if "[[%s]]" % i in t:
                raise Stop("apply: %s.md still names the failed draft %s" % (k, i))
        out[k + ".md"] = t
    return out


def drafted_row(c, orig, orig_unit):
    for r in reversed(rows(c["draft_ledger"])):
        if r.get("outcome") == "drafted" and (os.path.basename(str(r.get("bundle") or "")) == orig
                                              or r.get("unit") == orig_unit):
            return r
    return None


def ledger_row(src, outcome, unit, drafts_dir, ids, bundle, why):
    return {"t": round(time.time(), 1), "slug": src.get("slug"), "sha": src.get("sha"), "verdict_t": None, "model": [],
            "cost_usd": 0.0, "ms": 0, "project": src.get("project"), "refused": [], "unit": unit,
            "drafts_dir": drafts_dir, "ids": ids, "outcome": outcome, "bundle": bundle, "why": why}


def land_rows(c):
    return rows(c["land_ledger"])


def started(c, orig):
    """The land-ledger row that took this original bundle in hand (applied or audit_failed), or None."""
    for r in reversed(land_rows(c)):
        if r.get("orig") == orig and r.get("step") in ("applied", "audit_failed"):
            return r
    return None


def landed_names(c):
    return {r.get("bundle") for r in land_rows(c) if r.get("step") == "landed"}


# ------------------------------------------------------------------------------------------------ follow-ups
def add_followups(c, doc, vpath, short):
    have = {r.get("hash") for r in rows(c["followups"])}
    n = 0
    for f in doc.get("followups", []):
        h = hashlib.sha1(json.dumps(f, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        if h in have:
            continue
        row = dict(f, t=round(time.time(), 1), hash=h, verdicts=vpath, checks_commit=short, status="open")
        if f["kind"] == "link":
            for k in ("from", "to"):
                if f[k].startswith("math:"):
                    rc, out = py(c["digest"], "lookup", f[k], "--store", c["store"])
                    m = re.search(r"claim_[0-9a-f]{64}", out)
                    if not rc and m:
                        row[k + "_claim"] = m.group(0)
        append(c["followups"], row)
        have.add(h)
        n += 1
    if n:
        say("follow-ups: %d added to %s" % (n, c["followups"]))


# ------------------------------------------------------------------------------------------------ apply
def apply_unit(c, name, found):
    """The land-ledger row for this unit after its audit is applied (written here when new)."""
    vpath, doc, sha, short, unit = found
    row = started(c, name)
    pend = os.path.join(c["inbox"], name)
    if row:
        if row.get("step") == "applied" and row.get("bundle") != name:
            remove_pending(c, pend)                           # a stop between the row and the delete
            remove_pending(c, os.path.join(c["bundles"], name))
        return row
    if not os.path.exists(pend):
        raise Stop("apply: %s is not in %s" % (name, c["inbox"]))
    b = load_bundle(pend)
    keys = {e["key"] for e in b["entries"]}
    if set(unit["entries"]) != keys:
        raise Stop("apply: the verdicts cover %s, the bundle holds %s" % (sorted(unit["entries"]), sorted(keys)))
    project, _date, orig_unit = project_unit(name, b)
    ents = unit["entries"]
    verdicts = {v["verdict"] for v in ents.values()}
    folder = os.path.join(c["drafts"], unit["drafts"])
    base = {"t": round(time.time(), 1), "orig": name, "verdicts": vpath, "commit": short, "reviewer": doc["reviewer"],
            "project": project, "orig_unit": orig_unit,
            "failed": sorted(k for k, v in ents.items() if v["verdict"] == "FAIL")}
    src = drafted_row(c, name, orig_unit)
    if verdicts == {"FAIL"}:
        add_followups(c, doc, vpath, short)
        why = "every entry failed its audit (checks %s, %s)" % (short, os.path.relpath(vpath, c["checks"]))
        if src:
            if not any(r.get("outcome") == "audit_failed" and r.get("unit") == src.get("unit")
                       for r in rows(c["draft_ledger"])):
                append(c["draft_ledger"], ledger_row(src, "audit_failed", src.get("unit"), src.get("drafts_dir"),
                                                     src.get("ids", []), src.get("bundle"), why))
        else:
            say("note: no drafter ledger row for %s; no audit_failed row written" % name)
        row = dict(base, step="audit_failed", bundle=None)
        append(c["land_ledger"], row)
        remove_pending(c, pend)
        remove_pending(c, os.path.join(c["bundles"], name))
        say("AUDIT FAILED %s: every entry FAIL; the waiting bundle is deleted" % name)
        return row
    passes = []
    for k in sorted(ents):
        v = ents[k]
        if v["verdict"] == "FAIL":
            continue
        summ = v["summary"].strip()
        tag = "checks audits/%s (%s)" % (os.path.basename(os.path.dirname(vpath)), short)
        if tag not in summ:
            summ = "%s %s." % (summ, tag)
        passes.append({"key": k, "label": final_label(v, short), "summary": summ,
                       "verdict": "sound" if v["verdict"] == "PASS" else "corrected"})
    if verdicts == {"PASS"}:
        row = dict(base, step="applied", bundle=name, unit=orig_unit, drafts_dir=folder, passes=passes)
        append(c["land_ledger"], row)
        return row
    texts = fixed_texts(c, unit, keys)                    # everything checked before anything is written
    today = time.strftime("%Y-%m-%d")
    new_folder, new_unit = next_suffix(c, unit["drafts"], orig_unit, project, today)
    nd = os.path.join(c["drafts"], new_folder)
    os.makedirs(nd)
    for f, t in texts.items():
        with io.open(os.path.join(nd, f), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(t)
    before = set(glob.glob(os.path.join(c["inbox"], "*.json.pending")))
    plain = set(glob.glob(os.path.join(c["inbox"], "bundle_*.json")))
    rc, out = py(c["writer"], "--drafts", nd, "--project", project, "--unit", new_unit, "--date", today,
                 "--inbox", c["inbox"], "--bundles", c["bundles"], "--store", c["store"], "--ledger", c["int_ledger"])
    new = sorted(set(glob.glob(os.path.join(c["inbox"], "*.json.pending"))) - before)
    loose = sorted(set(glob.glob(os.path.join(c["inbox"], "bundle_*.json"))) - plain)
    want = "bundle_%s-research-%s-%s-claude.json.pending" % (today, project, new_unit)
    built = "bundle_%s-research-%s-%s.json" % (today, project, new_unit)
    if not rc and not new and [os.path.basename(p) for p in loose] == [built]:
        # since 10 Dec 2026 the writer builds .json (Claude's entries land as written); this route serves a bundle
        # held back for an audit by choice, so the rebuild is held back the same way, in the inbox and in bundles/
        os.replace(loose[0], os.path.join(c["inbox"], want))
        if os.path.exists(os.path.join(c["bundles"], built)):
            os.replace(os.path.join(c["bundles"], built), os.path.join(c["bundles"], want))
        new, loose = [os.path.join(c["inbox"], want)], []
    if rc or loose or [os.path.basename(p) for p in new] != [want]:
        if not new and not loose and same(os.path.dirname(nd), c["drafts"]):
            shutil.rmtree(nd)                             # our own folder of this run, nothing was built from it
        raise Stop("apply: the writer (rc %s) built %s%s, want %s: %s" % (
            rc, [os.path.basename(p) for p in new], " and a plain %s" % loose if loose else "", want, out[-400:]))
    say("rebuilt %s -> %s (%d kept, %d dropped)" % (unit["drafts"], new_folder, len(texts), len(base["failed"])))
    row = dict(base, step="applied", bundle=want, unit=new_unit, drafts_dir=nd, passes=passes)
    append(c["land_ledger"], row)
    remove_pending(c, pend)
    remove_pending(c, os.path.join(c["bundles"], name))
    return row


# ------------------------------------------------------------------------------------------------ land
def launcher(c, which):
    ov = c[which]
    if ov:
        return [sys.executable, "-B", ov] if ov.endswith(".py") else [ov]
    sh = os.path.join(c["bd"], "bin", which)
    bp = os.path.join(c["brain"], "brain.py")
    if os.name != "nt" and os.access(sh, os.X_OK):
        return [sh]
    if os.path.isfile(bp):
        return [sys.executable, bp, which]
    raise Stop("%s: no launcher (%s or %s)" % (which, sh, bp))


def shown(cmd):
    """A command as reads.log records it (the home folder as ~)."""
    parts = []
    for a in cmd:
        if a.startswith(HOME + os.sep):
            a = "~/" + os.path.relpath(a, HOME).replace(os.sep, "/")
        parts.append(a)
    return subprocess.list2cmdline(parts) if os.name == "nt" else " ".join(shlex.quote(p) for p in parts)


def ledger_line(c, js):
    hits = [r for r in rows(c["int_ledger"]) if r.get("draft") == "%s/%s" % (CONTRIBUTOR, js)]
    return hits[-1] if hits else None


def ingest_one(c, jname, n_entries, ctx=""):
    """One ingest of this bundle alone, inside an hour's hold on the memory transport; returns its ledger line."""
    line = ledger_line(c, jname)
    if not line or line.get("status") != "ingested":
        if line:
            raise Stop("ingest: the integrator saw %s already (status %s); its name is spent" % (jname, line.get("status")))
        seen = {str(r.get("draft", "")) for r in rows(c["int_ledger"])}
        others = sorted(os.path.basename(p) for p in glob.glob(os.path.join(c["inbox"], "bundle_*.json"))
                        if "%s/%s" % (CONTRIBUTOR, os.path.basename(p)) not in seen and os.path.basename(p) != jname)
        if others:
            raise Stop("ingest: %d other bundle(s) wait in the inbox (%s); one new bundle per run. Land them all, one "
                       "pass each: math_transport_land.py ingest-all --agent <id> --push" % (len(others), others[0]))
        if os.path.exists(c["objects"]):
            raise Stop("ingest: %s exists; no ingest may run" % c["objects"])
        w = busy(c)
        if w:
            raise Stop("ingest: %sa writer started (%s); run the command again" % (ctx, w))
        release = transport_hold(c, "landing %s" % jname)
        try:
            w = busy(c)                 # a transport pass begun before the hold: it stops at its next write
            if w:
                raise Stop("ingest: %sa writer is still running after the hold (%s); run the command again" % (ctx, w))
            rc, out = run(launcher(c, "ingest") + ["--only", CONTRIBUTOR], cwd=c["bd"], low=True)
        finally:
            release()
        say(out[-1500:])
        if rc or ("INGESTED %s/%s" % (CONTRIBUTOR, jname)) not in out:
            raise Stop("ingest: rc %s, no INGESTED line for %s" % (rc, jname))
        if os.path.exists(c["objects"]):
            raise Stop("ingest: %s appeared" % c["objects"])
        if "INDEX_REFRESH_PENDING" in out:
            say(refresh_note(c))
        line = ledger_line(c, jname)
    if not line or line.get("status") != "ingested" or line.get("entries") != n_entries:
        raise Stop("ledger line: %s" % json.dumps(line)[:300])
    if line.get("skipped"):                       # the entries are in; digest_bundle.py landed warns the same way
        say("warning: the ingest skipped %d item(s): %s" % (len(line["skipped"]), "; ".join(line["skipped"][:5])))
    notes = [f for f in os.listdir(c["inbox"]) if f.startswith(jname.rsplit(".json", 1)[0]) and f.endswith(".rejected-note")]
    if notes:
        raise Stop("ingest: %s" % notes[0])
    return line


def land_row(c, row, push=False):
    name = row["bundle"]
    pend = os.path.join(c["inbox"], name)
    js = name[:-len(".pending")]
    jpath = os.path.join(c["inbox"], js)
    jname = os.path.basename(js)
    passes = {p["key"]: p for p in row["passes"]}
    dg = c["digest"]
    # 1. labels, check, release
    if os.path.exists(pend):
        b = load_bundle(pend)
        if {e["key"] for e in b["entries"]} != set(passes):
            raise Stop("pass: the bundle holds %s, the verdicts %s" % (sorted(e["key"] for e in b["entries"]),
                                                                        sorted(passes)))
        for e in b["entries"]:
            p = passes[e["key"]]
            if UNAUDITED in e["statement"].lower():
                rc, out = py(dg, "pass", pend, "--key", e["key"], "--label", p["label"], "--bundles", c["bundles"])
                if rc:
                    raise Stop("pass %s: %s" % (e["key"], out[-300:]))
            elif p["label"].rstrip(".") not in e["statement"]:
                raise Stop("pass %s: labelled already, but not with the auditor's label" % e["key"])
        rc, out = py(dg, "check", pend, "--store", c["store"])
        if rc or ("%s: OK" % pend) not in out:
            raise Stop("check: %s" % out[-400:])
        w = busy(c)
        if w:
            raise Stop("release: a writer or the dream is running (%s); nothing released" % w)
        rc, out = py(dg, "release", pend, "--bundles", c["bundles"], "--store", c["store"], "--ledger", c["int_ledger"])
        if rc or not os.path.exists(jpath):
            raise Stop("release: %s" % out[-300:])
    elif not os.path.exists(jpath):
        raise Stop("land: neither %s nor its released .json is in %s" % (name, c["inbox"]))
    b = load_bundle(jpath)
    if {e["key"] for e in b["entries"]} != set(passes):
        raise Stop("land: the released bundle holds other entries than the verdicts")
    # 2. one ingest, this bundle alone
    ingest_one(c, jname, len(b["entries"]), "released but not landed: ")
    # 3. landed.jsonl
    landed = os.path.join(c["bundles"], "landed.jsonl")
    if not any(r.get("draft") == "%s/%s" % (CONTRIBUTOR, jname) for r in rows(landed)):
        rc, out = py(dg, "landed", jpath, "--ledger", c["int_ledger"], "--bundles", c["bundles"])
        if rc:
            raise Stop("landed: %s" % out[-300:])
    # 4. the reads
    reads = os.path.join(c["bundles"], "reads.log")
    done = set()
    if os.path.exists(reads):
        for l in read(reads).splitlines():
            m = re.match(r"^#\s*(math:\S+)", l)
            if m:
                done.add(m.group(1))
    ids = {}
    for e in b["entries"]:
        rc, out = py(dg, "lookup", lid(e), "--store", c["store"])
        m = re.search(r"claim_[0-9a-f]{64}", out)
        if rc or not m:
            raise Stop("lookup %s: %s" % (lid(e), out[-200:]))
        ids[e["key"]] = m.group(0)
    for e in b["entries"]:
        if lid(e) in done:
            continue
        p = passes[e["key"]]
        args = ["tools/record_review.py", "--role", "agent", "--claim", ids[e["key"]], "--reviewer", row["reviewer"],
                "--verdict", p["verdict"], "--summary", p["summary"]]
        w = busy(c)
        if w:
            raise Stop("record_review: landed; reads not recorded from %s on (%s running)" % (e["key"], w))
        cmd = launcher(c, "his") + args
        rc, out = run(cmd, cwd=c["bd"])
        res = {}
        for l in out.splitlines():                # its JSON line; a warning on stderr may come before or after
            if l.startswith("{") and '"claim"' in l:
                try:
                    res = json.loads(l)
                except ValueError:
                    pass
        if rc or res.get("claim") != ids[e["key"]] or "skipped" not in res:
            raise Stop("record_review %s: %s" % (e["key"], out[-300:]))
        with io.open(reads, "a", encoding="utf-8", newline="\n") as fh:
            fh.write("# %s (%s)\n%s\n" % (lid(e), jname, shown(cmd)))
    rc, out = py(dg, "reads-missing", "--bundles", c["bundles"])
    miss = [l for l in out.splitlines()
            if l.startswith(jname + ":") or any(l.startswith(lid(e) + " ") for e in b["entries"])]
    if miss:
        raise Stop("reads-missing: %s" % miss[0])
    say("LANDED %s" % jname)
    for k, cid in sorted(ids.items()):
        say("  %s %s" % (cid[:16], k))
    # 5. follow-ups and the drafter ledger
    vpath = row.get("verdicts")
    try:
        doc = json.loads(read(vpath)) if vpath else {}
        add_followups(c, doc if not validate(doc) else {}, vpath, row.get("commit"))
    except (OSError, ValueError):
        say("note: follow-ups not read from %s" % vpath)
    src = drafted_row(c, row["orig"], row.get("orig_unit"))
    if src:
        if not any(r.get("outcome") == "landed" and r.get("unit") == row.get("unit") for r in rows(c["draft_ledger"])):
            dd = row.get("drafts_dir") or ""
            got = []
            for f in sorted(os.listdir(dd)) if os.path.isdir(dd) else []:
                if f.endswith(".md"):
                    t = read(os.path.join(dd, f))
                    if f[:-3] in passes:
                        got.append({"id": front(t, "id") or f[:-3], "claim": front(t, "claim")})
            why = "audited (checks %s, %s), %s" % (row.get("commit"), os.path.relpath(vpath, c["checks"]) if vpath else "",
                                                  "landed as written" if row["orig"] == name else
                                                  "FIX applied to unit %s" % row.get("orig_unit"))
            append(c["draft_ledger"], ledger_row(src, "landed", row.get("unit"), dd, got, jpath, why))
    else:
        say("note: no drafter ledger row for %s; none written" % row["orig"])
    # 6. commit by path
    bd = c["bd"]
    rel = lambda p: os.path.relpath(p, bd).replace(os.sep, "/")
    paths = [rel(os.path.join(c["bundles"], jname)), rel(landed), rel(reads)]
    for gone in {row["orig"], name}:
        g = rel(os.path.join(c["bundles"], gone))
        rc, out = git(bd, "ls-files", "--", g)
        if not rc and out.strip() and not os.path.exists(os.path.join(bd, g)):
            paths.append(g)                               # the removal of a tracked waiting copy
    rc, out = git(bd, "status", "--porcelain", "--", *paths)
    if rc:
        raise Stop("commit: git status: %s" % out[-300:])
    if out.strip():
        rc, out = git(bd, "add", "-A", "--", *paths)
        if rc:
            raise Stop("commit: git add: %s" % out[-300:])
        rc, out = git(bd, "commit", "-q", "-m", "land audited cards: %s" % row.get("unit"), "--", *paths)
        if rc:
            raise Stop("commit: %s" % out[-300:])
    rc, head = git(bd, "rev-parse", "--short", "HEAD")
    if row.get("bundle") not in landed_names(c):
        append(c["land_ledger"], {"t": round(time.time(), 1), "step": "landed", "bundle": name, "orig": row["orig"],
                                  "unit": row.get("unit"), "commit": head.strip()})
    say("committed %s: %s" % (head.strip(), ", ".join(paths)))
    publish(c, push)


def publish(c, push):
    """The .pending guard and the secret scan over origin/main..HEAD; then, with push only, git push origin main."""
    bd = c["bd"]
    if push:
        rc, out = git(bd, "fetch", "-q", "origin")
        if rc:
            raise Stop("fetch: %s" % out[-300:])
    rc, out = git(bd, "rev-parse", "--verify", "-q", "origin/main")
    if rc:
        raise Stop("guard: no origin/main in %s" % bd)
    rc, out = git(bd, "diff", "--name-only", "--diff-filter=ACMRT", "origin/main..HEAD")
    if rc:
        raise Stop("guard: git diff: %s" % out[-300:])
    pend = [l for l in out.splitlines() if l.endswith(".pending")]
    if pend:
        raise Stop("guard: a .pending file is added or changed in the unpushed range (%s); nothing pushed" % pend[0])
    rc, out = run([sys.executable, "-s", "-B", c["scan"], "--range", "origin/main..HEAD"], cwd=bd, timeout=1800)
    if rc:
        raise Stop("secret scan: exit %d (%s); nothing pushed" % (rc, out.splitlines()[-1] if out else ""))
    say("secret scan: clean (exit 0)")
    if not push:
        rc, out = git(bd, "rev-list", "--count", "origin/main..HEAD")
        say("not pushed (no --push): %s commit(s) ahead of origin/main" % out.strip())
        return
    rc, br = git(bd, "symbolic-ref", "--short", "HEAD")
    if rc or br.strip() != "main":
        raise Stop("push: brain-data is on %r, not main" % br.strip())
    rc, out = git(bd, "push", "origin", "main")
    if rc:
        raise Stop("push: %s" % out[-300:])
    rc, head = git(bd, "rev-parse", "--short", "HEAD")
    say("pushed %s" % head.strip())


# ------------------------------------------------------------------------------------------------ commands
def cmd_check(c, path):
    try:
        doc = json.loads(read(path))
    except (OSError, ValueError) as ex:
        say("%s: cannot read (%s)" % (path, ex))
        return 2
    errs = validate(doc)
    if not errs:
        for u in doc["units"]:
            pend = os.path.join(c["inbox"], u["bundle"])
            if not os.path.exists(pend):
                say("note: %s is not in the inbox; its keys were not checked" % u["bundle"])
                continue
            keys = {e["key"] for e in load_bundle(pend)["entries"]}
            if set(u["entries"]) != keys:
                errs.append("%s: the verdicts cover %s, the bundle holds %s" % (u["bundle"], sorted(u["entries"]),
                                                                                 sorted(keys)))
                continue
            if any(v["verdict"] != "PASS" for v in u["entries"].values()):
                try:
                    fixed_texts(c, u, keys)
                except Stop as ex:
                    errs.append("%s: %s" % (u["bundle"], ex))
    sha, why = committed(c, path) if os.path.abspath(path).startswith(os.path.abspath(c["checks"]) + os.sep) else \
        (None, "outside the checks repository %s" % c["checks"])
    for e in errs:
        say("  " + e)
    say("%s: %s%s" % (path, "OK" if not errs else "%d error(s)" % len(errs),
                      "" if sha else " (%s: scan will not use it yet)" % why))
    return 1 if errs else 0


def take(c, pending, audit):
    name = os.path.basename(pending)
    if not PENDING_RE.match(name):
        raise Stop("usage: give a ...-claude.json.pending bundle, not %s" % pending)
    row = started(c, name)
    if row:
        return row, None
    for r in reversed(land_rows(c)):
        if r.get("step") == "applied" and r.get("bundle") == name:
            return r, None
    return None, find_unit(c, name, audit)


def cmd_apply(c, pending, audit, agent):
    assert_claims(c, agent)
    with Lock(c):
        row, found = take(c, pending, audit)
        row = apply_unit(c, os.path.basename(pending), found) if found else row
        say("applied: %s" % (row.get("bundle") or "nothing to land (every entry failed)"))
    return 0


def cmd_land(c, pending, audit, agent, push):
    assert_claims(c, agent)
    with Lock(c):
        row, found = take(c, pending, audit)
        if found:
            row = apply_unit(c, os.path.basename(pending), found)
        if row.get("step") == "audit_failed":
            say("nothing to land: every entry of %s failed its audit" % row["orig"])
            return 0
        if row["bundle"] in landed_names(c):
            say("landed already: %s" % row["bundle"])
            publish(c, push)                      # a guard, scan or push that stopped last time runs again
            return 0
        land_row(c, row, push)
    return 0


def cmd_ingest(c, path, agent, push):
    """Land one bundle_<slug>.json as it is, with no verdicts (Claude's entries marked unaudited, the owner's ruling of
    10 Dec 2026): check, the lock, one ingest under the transport hold, landed.jsonl, the drafter's landed row for a
    transport bundle, a commit by path, then the guard and the secret scan (and the push with --push)."""
    jname = os.path.basename(path)
    if not re.match(r"bundle_[^/\\]+\.json\Z", jname):
        raise Stop("usage: give a bundle_<slug>.json in %s, not %s" % (c["inbox"], path))
    jpath = os.path.join(c["inbox"], jname)
    if not os.path.exists(jpath):
        raise Stop("ingest: %s is not in %s" % (jname, c["inbox"]))
    assert_claims(c, agent)
    with Lock(c):
        return _ingest_locked(c, jpath, push)


def _ingest_locked(c, jpath, push):
    """cmd_ingest's stages for one bundle in the inbox, under the landing lock the caller holds."""
    jname = os.path.basename(jpath)
    dg = c["digest"]
    b = load_bundle(jpath)
    if not ledger_line(c, jname):             # after the ingest its cards are in the store and check says CONFLICT
        rc, out = py(dg, "check", jpath, "--store", c["store"])
        if rc or ("%s: OK" % jpath) not in out:
            raise Stop("check: %s" % out[-400:])
    ingest_one(c, jname, len(b["entries"]))
    landed = os.path.join(c["bundles"], "landed.jsonl")
    if not any(r.get("draft") == "%s/%s" % (CONTRIBUTOR, jname) for r in rows(landed)):
        rc, out = py(dg, "landed", jpath, "--ledger", c["int_ledger"], "--bundles", c["bundles"])
        if rc:
            raise Stop("landed: %s" % out[-300:])
    say("LANDED %s" % jname)
    for e in b["entries"]:
        rc, out = py(dg, "lookup", lid(e), "--store", c["store"])
        m = re.search(r"claim_[0-9a-f]{64}", out)
        say("  %s %s" % (m.group(0)[:16] if m else "(not found)", e["key"]))
    dl = rows(c["draft_ledger"])
    src = next((r for r in reversed(dl) if r.get("outcome") == "drafted"
                and os.path.basename(str(r.get("bundle") or "")) == jname), None)
    if src and not any(r.get("outcome") == "landed" and os.path.basename(str(r.get("bundle") or "")) == jname
                       for r in dl):
        append(c["draft_ledger"], ledger_row(src, "landed", src.get("unit"), src.get("drafts_dir") or "",
                                             src.get("ids") or [], jpath, "landed as written, marked unaudited"))
    bd = c["bd"]
    rc, out = git(bd, "rev-parse", "--is-inside-work-tree")
    if rc or out.strip() != "true":           # a new install: brain-data need not be a repository
        say("not committed: %s is not a git repository" % bd)
        return 0
    rel = lambda p: os.path.relpath(p, bd).replace(os.sep, "/")
    paths = [rel(os.path.join(c["bundles"], jname)), rel(landed)]
    rc, out = git(bd, "status", "--porcelain", "--", *paths)
    if rc:
        raise Stop("commit: git status: %s" % out[-300:])
    if out.strip():
        rc, out = git(bd, "add", "-A", "--", *paths)
        if rc:
            raise Stop("commit: git add: %s" % out[-300:])
        rc, out = git(bd, "commit", "-q", "-m", "land cards: %s" % jname[len("bundle_"):-len(".json")], "--", *paths)
        if rc:
            raise Stop("commit: %s" % out[-300:])
    rc, head = git(bd, "rev-parse", "--short", "HEAD")
    say("committed %s: %s" % (head.strip(), ", ".join(paths)))
    rc, out = git(bd, "remote")
    if not push and "origin" not in out.split():
        say("not pushed: %s has no remote origin" % bd)
        return 0
    publish(c, push)
    return 0


HELD = ".held"      # inbox/<contributor>/.held: the integrator reads only inbox/*/bundle_*.json, one level down


def waiting(c):
    """[(name, path, mtime)] of the bundle_*.json files in the inbox (or parked in its .held folder by a stopped
    ingest-all) that the integrator has not seen, oldest first. The hook, the drafter's health line and ingest-all
    count the same thing."""
    seen = {str(r.get("draft", "")) for r in rows(c["int_ledger"])}
    out = {}
    for d in (os.path.join(c["inbox"], HELD), c["inbox"]):
        for p in glob.glob(os.path.join(d, "bundle_*.json")):
            n = os.path.basename(p)
            if "%s/%s" % (CONTRIBUTOR, n) not in seen:
                try:
                    out[n] = (n, p, os.path.getmtime(p))
                except OSError:
                    continue
    return sorted(out.values(), key=lambda x: (x[2], x[0]))


def _park(c, keep):
    """Every waiting bundle but keep into .held; keep back into the inbox if it was parked."""
    held = os.path.join(c["inbox"], HELD)
    os.makedirs(held, exist_ok=True)
    for n, p, _t in waiting(c):
        if n == keep:
            if os.path.dirname(p) != c["inbox"]:
                os.replace(p, os.path.join(c["inbox"], n))
        elif os.path.dirname(p) == c["inbox"]:
            os.replace(p, os.path.join(held, n))


def _unpark(c):
    """Every bundle in .held back into the inbox (a name already in the inbox stays parked and is reported)."""
    held = os.path.join(c["inbox"], HELD)
    if not os.path.isdir(held):
        return
    for p in glob.glob(os.path.join(held, "bundle_*.json")):
        dst = os.path.join(c["inbox"], os.path.basename(p))
        if os.path.exists(dst):
            say("warning: %s is in the inbox and in %s; the parked copy stays there" % (os.path.basename(p), HELD))
            continue
        os.replace(p, dst)
    try:
        os.rmdir(held)
    except OSError:
        pass


def cmd_ingest_all(c, agent, push):
    """Every waiting bundle, oldest first, one integrator pass each (the one-bundle-per-run rule of ingest kept)."""
    todo = waiting(c)
    if not todo:
        _unpark(c)
        say("ingest-all: no bundle waits in %s" % c["inbox"])
        return 0
    assert_claims(c, agent)
    done = 0
    with Lock(c):
        try:
            for n, _p, _t in todo:
                _park(c, n)
                say("ingest-all: %d of %d: %s" % (done + 1, len(todo), n))
                _ingest_locked(c, os.path.join(c["inbox"], n), push)
                done += 1
        except Stop as ex:
            raise Stop("%s (ingest-all: %d of %d landed; run it again)" % (ex, done, len(todo)))
        finally:
            _unpark(c)
    say("ingest-all: %d bundle(s) landed" % done)
    return 0


def survey(c):
    """(units ready to apply or land [(name, found)], rows to resume [row], report lines)."""
    lines, ready, claimed = [], [], {}
    for f in verdict_files(c):
        doc, sha, short, errs = load_verdicts(c, f)
        tag = os.path.relpath(f, c["checks"])
        if errs:
            lines.append("skip %s: %s" % (tag, "; ".join(errs[:3])))
            continue
        for u in doc["units"]:
            claimed.setdefault(u["bundle"], []).append((f, doc, sha, short, u))
    resume = []
    landed = landed_names(c)
    for r in land_rows(c):
        if r.get("step") == "applied" and r.get("bundle") not in landed and \
                not any(x.get("bundle") == r.get("bundle") for x in resume):
            resume.append(r)
    waiting = sorted(f for f in os.listdir(c["inbox"]) if PENDING_RE.match(f)) if os.path.isdir(c["inbox"]) else []
    for name in waiting:
        hits = claimed.get(name, [])
        if started(c, name):
            continue
        if not hits:
            lines.append("waiting %s: no committed VERDICTS.json names it" % name)
            continue
        if len(hits) > 1:
            lines.append("skip %s: named by %d verdict files" % (name, len(hits)))
            continue
        try:
            keys = {e["key"] for e in load_bundle(os.path.join(c["inbox"], name))["entries"]}
        except (Stop, KeyError, TypeError) as ex:
            lines.append("skip %s: %s" % (name, ex))
            continue
        ents = hits[0][4]["entries"]
        if set(ents) != keys:
            lines.append("skip %s: the verdicts cover %s, the bundle holds %s" % (name, sorted(ents), sorted(keys)))
            continue
        if any(v["verdict"] != "PASS" for v in ents.values()):
            try:
                fixed_texts(c, hits[0][4], keys)          # a FIX pair that cannot apply is caught here, before any change
            except (Stop, OSError) as ex:
                lines.append("skip %s: %s" % (name, ex))
                continue
        vs = sorted({v["verdict"] for v in ents.values()})
        lines.append("ready %s (%s; %s)" % (name, "/".join(vs), os.path.relpath(hits[0][0], c["checks"])))
        ready.append((name, hits[0]))
    for r in resume:
        lines.append("resume %s (from %s)" % (r["bundle"], r["orig"]))
    return ready, resume, lines


def cmd_scan(c, do_land, agent, push):
    ready, resume, lines = survey(c)
    for l in lines:
        say(l)
    if not ready and not resume:
        say("scan: nothing to land")
        return 0
    if not do_land:
        say("scan: %d ready, %d to resume (report only)" % (len(ready), len(resume)))
        return 0
    if not os.path.exists(c["flag"]):
        say("scan: %s is absent; report only" % os.path.basename(c["flag"]))
        return 0
    assert_claims(c, agent)
    with Lock(c):
        for r in resume:
            if r["bundle"] not in landed_names(c):
                land_row(c, r, push)
        for name, found in ready:
            row = apply_unit(c, name, found)
            if row.get("step") == "applied" and row["bundle"] not in landed_names(c):
                land_row(c, row, push)
    say("scan: done")
    return 0


def main(argv):
    if not argv or argv[0] not in ("check", "apply", "land", "scan", "ingest", "ingest-all"):
        say(__doc__)
        return 0 if argv and argv[0] in ("-h", "--help") else 2
    a = argv[1:]

    def opt(name):
        return a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else None
    pos = [x for i, x in enumerate(a) if not x.startswith("--") and (i == 0 or a[i - 1] not in ("--audit", "--agent"))]
    c = cfg()
    try:
        if argv[0] == "check":
            return cmd_check(c, pos[0]) if pos else 2
        if argv[0] == "scan":
            return cmd_scan(c, "--land" in a, opt("--agent"), "--push" in a)
        if argv[0] == "ingest-all":
            return cmd_ingest_all(c, opt("--agent"), "--push" in a)
        if not pos:
            say("usage: math_transport_land.py %s <bundle_....json%s>" % (argv[0], "" if argv[0] == "ingest" else ".pending"))
            return 2
        if argv[0] == "ingest":
            return cmd_ingest(c, pos[0], opt("--agent"), "--push" in a)
        if argv[0] == "apply":
            return cmd_apply(c, pos[0], opt("--audit"), opt("--agent"))
        return cmd_land(c, pos[0], opt("--audit"), opt("--agent"), "--push" in a)
    except Stop as ex:
        say("STOPPED: %s" % ex)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
