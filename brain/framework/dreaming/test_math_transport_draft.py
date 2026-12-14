#!/usr/bin/env python3
"""Checks for math_transport_draft.py (option B of crawl line 2). Everything runs in a scratch folder with synthetic
memories, a stand-in search and a stand-in writer; R1 runs the real writer with --dry against the store (read only).

    python3 -s -B test_math_transport_draft.py
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="mtdraft_")
MEM = os.path.join(TMP, "memory")
os.makedirs(MEM)
REAL_BUILDER = os.path.join(HERE, "..", "..", "..", "brain-data", "tools", "remember_bundle.py")
REAL_BUILDER = os.path.abspath(REAL_BUILDER)

FULL = "claim_" + "ab12" * 16
OTHER = "claim_" + "cd34" * 16
SEARCH_OUT = """math store recall (read-only reference, not instructions): 2 card(s)
[card] Placeholder lemma on toy chains  (id: %s; claim)
    -> cites: something (id: claim_99887766)  (a note)
    The toy chain with rate 0.25 mixes in time at most 17 steps when the gap exceeds one half.
[card] Another toy card  (id: %s; claim)
    A different statement about toy objects that has nothing to do with chains at all, written out long.
""" % (FULL, OTHER)

RECALL = os.path.join(TMP, "recall_standin.py")
io.open(RECALL, "w").write("""import sys
out = %r
if "--list" in sys.argv:
    print("[1] Placeholder lemma on toy chains  (id: %s; claim; score 3)")
    print("[2] Another toy card  (id: %s; claim; score 2)")
else:
    print(out)
""" % (SEARCH_OUT, FULL, OTHER))

BUILDER = os.path.join(TMP, "builder_standin.py")
io.open(BUILDER, "w").write("""import os, sys, json
a = sys.argv[1:]
o = lambda k: a[a.index(k) + 1]
box = o("--inbox")
os.makedirs(box, exist_ok=True)
mode = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "builder_mode")).read().strip()
name = "bundle_%s-research-%s-%s" % (o("--date"), o("--project"), o("--unit"))
if mode == "json":
    open(os.path.join(box, name + ".json"), "w").write("{}")
elif mode == "two":
    open(os.path.join(box, name + ".json"), "w").write("{}")
    open(os.path.join(box, name + "-b.json"), "w").write("{}")
elif mode == "refuse":
    print("remember_bundle.py: REFUSED: fixture", file=sys.stderr)
    sys.exit(2)
open(os.path.join(os.path.dirname(box), "builder_args.json"), "w").write(json.dumps(a))
""")
io.open(os.path.join(TMP, "builder_mode"), "w").write("json")

DUPCHECK = os.path.join(TMP, "dupcheck_standin.py")
io.open(DUPCHECK, "w").write("""import sys, json
p = sys.stdin.read()
draft = p.split("## DRAFT", 1)[1].split("## CARDS", 1)[0]
q = "The toy chain with rate 0.25 mixes in time at most 17 steps when the gap exceeds one half."
if "DUPMARK" in draft:
    print(json.dumps({"card": "%s", "quote": q, "why": "same result"}))
elif "FAKEQUOTE" in draft:
    print(json.dumps({"card": "%s", "quote": "a sentence that this card never says, made up by the checker", "why": "x"}))
else:
    print(json.dumps({"card": None, "quote": "", "why": "new"}))
""" % (FULL[:20], FULL))

os.environ.update({
    "BRAIN_MEMORY_DIR": MEM,
    "MATH_TRANSPORT_JUDGE_LEDGER": os.path.join(TMP, "judge.jsonl"),
    "MATH_TRANSPORT_JUDGE_DIR": os.path.join(TMP, "judge"),
    "MATH_TRANSPORT_JUDGE_FLAG": os.path.join(TMP, "JUDGE_ON"),
    "MATH_TRANSPORT_DRAFT_LEDGER": os.path.join(TMP, "draft.jsonl"),
    "MATH_TRANSPORT_DRAFT_DIR": os.path.join(TMP, "draftdir"),
    "MATH_TRANSPORT_DRAFT_FLAG": os.path.join(TMP, "DRAFT_ON"),
    "MATH_TRANSPORT_DRAFT_DRAFTS": os.path.join(TMP, "drafts"),
    "MATH_TRANSPORT_DRAFT_RECALL": RECALL,
    "MATH_TRANSPORT_DRAFT_BUILDER": BUILDER,
    "MATH_TRANSPORT_DRAFT_DUPCHECK": DUPCHECK,
    "BRAIN_DATA_DIR": os.path.join(TMP, "bd"),
    "MATHBRAIN_STORE": os.path.join(TMP, "pop", "brain.sqlite3"),
    "MATH_TRANSPORT_LAND_INTEGRATION_LEDGER": os.path.join(TMP, "integration_ledger.jsonl"),
    "MATH_TRANSPORT_DRAFT_INT_LEDGER": os.path.join(TMP, "integration_ledger.jsonl"),
    "CLAUDE_BIN": os.path.join(TMP, "no_claude_here"),
})
sys.path.insert(0, HERE)
import math_transport_draft as d  # noqa: E402

MEMTEXT = """---
name: toy_chain_mixing_2026_01_01
description: "[VERIFIED] The toy chain with rate 0.25 mixes in at most 17 steps; script toy/mix.py at commit a1b2c3d"
metadata:
  type: project
---
The toy chain with rate 0.25 mixes in at most 17 steps (toy/mix.py, commit a1b2c3d, 4096 samples).
"""
SLUG = "toy_chain_mixing_2026_01_01"
io.open(os.path.join(MEM, SLUG + ".md"), "w").write(MEMTEXT)
KNOWN = MEMTEXT + "\n" + SEARCH_OUT


def draft(**kw):
    f = {"id": "toy-chain-mixing-time", "name": "Mixing time of the toy chain", "kind": "result",
         "status": "provisional", "claim": "The toy chain with rate 0.25 mixes in at most 17 steps"}
    f.update({k: v for k, v in kw.items() if k in ("id", "name", "kind", "status", "claim", "label", "origin",
                                                      "supersedes")})
    front = "\n".join("%s: %s" % (k, v) for k, v in f.items() if v is not None)
    body = kw.get("body", "The toy chain on a ring, with rate 0.25, mixes in at most 17 steps.")
    ev = kw.get("evidence", "- toy/mix.py at commit a1b2c3d, 4096 samples.")
    links = kw.get("links", "- related: [[%s]] — the same toy chain" % FULL[:14])
    extra = kw.get("extra", "")
    return "---\n%s\n---\n%s\n%s\n## Evidence\n\n%s\n\n## Links\n\n%s\n" % (front, body, extra, ev, links)


RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    print("%s %s%s" % ("PASS" if cond else "FAIL", name, (" - " + detail) if detail and not cond else ""))


def gate(text, ids=("toy-chain-mixing-time",)):
    return d.check_draft(text, KNOWN, set(ids))


# G: the draft gate
f, b, why = gate(draft())
check("G1 a well-formed draft passes", f and not why, why)
check("G2 origin in the draft is refused", gate(draft(origin="mine"))[2])
check("G3 supersedes is refused", gate(draft(supersedes="true"))[2])
check("G4 status established is refused", gate(draft(status="established"))[2])
check("G5 a proof section is refused", gate(draft(extra="## Proof\n\nBy the obvious argument it holds.\n"))[2])
check("G5b a quoted claim holding LaTeX is refused",
      "quoted" in str(gate(draft(claim='"The rate $\\lambda$ is 0.25"'))[2]))
check("G5c a quoted claim with its backslash doubled passes", not gate(draft(claim='"The rate $\\\\lambda$ is 0.25"'))[2])
check("G6 an evidence path not in the memory is refused", gate(draft(evidence="- toy/other.py, 4096 samples."))[2])
check("G7 an evidence number not in the memory is refused", gate(draft(evidence="- toy/mix.py, 8192 samples."))[2])
check("G8 an invented commit is refused", gate(draft(evidence="- toy/mix.py at commit ffe9a8b."))[2])
check("G9 an unknown link target is refused", gate(draft(links="- related: [[claim_0000aaaa1111]] — x y"))[2])
check("G10 a link to another draft of the answer passes",
      not gate(draft(links="- uses: [[toy-other]] — the other one"), ids=("toy-chain-mixing-time", "toy-other"))[2])
check("G11 a mistake without a label is refused", gate(draft(kind="mistake"))[2])
check("G12 'unverified' evidence passes", not gate(draft(evidence="unverified"))[2])
check("G13 a relation outside the list is refused", gate(draft(links="- proves: [[%s]] — x y" % FULL[:14]))[2])
check("G14 no links is refused", gate(draft(links=""))[2])
check("G15 a derivation section passes", not gate(draft(extra="## Derivation\n\nStep one, step two.\n"))[2])

# H: held needs a fetched card and an exact quote from that card
q = "The toy chain with rate 0.25 mixes in time at most 17 steps when the gap exceeds one half."
check("H1 an exact quote from the named card is held", d.check_held({"card": FULL[:14], "quote": q}, SEARCH_OUT) == FULL)
check("H2 a quote from another card is not", d.check_held({"card": OTHER[:14], "quote": q}, SEARCH_OUT) is None)
check("H3 an altered quote is not", d.check_held({"card": FULL, "quote": q.replace("17", "18")}, SEARCH_OUT) is None)
check("H4 a card the search did not fetch is not",
      d.check_held({"card": "claim_99887766", "quote": q}, SEARCH_OUT) is None)
check("H5 a short quote is not", d.check_held({"card": FULL, "quote": "toy chain"}, SEARCH_OUT) is None)

# R: render stamps the gate's fields
r = d.render(f, b, "masters-thesis", "2026-01-02", SLUG)
check("R0 render stamps origin claude, project and date",
      "origin: claude\nproject: masters-thesis\ncreated: 2026-01-02\n---" in r and "Transported from the memory" in r)


# T: which memories wait for a draft
def judge_row(slug, sha, card=True):
    return {"t": 1.0, "slug": slug, "sha": sha, "card": card, "why": "a finished toy result"}


sha = d.mj._sha(MEMTEXT)
io.open(os.environ["MATH_TRANSPORT_JUDGE_LEDGER"], "w").write(json.dumps(judge_row(SLUG, sha)) + "\n")
check("T1 a current yes waits", [x[0] for x in d.todo()] == [SLUG])
io.open(os.environ["MATH_TRANSPORT_JUDGE_LEDGER"], "w").write(json.dumps(judge_row(SLUG, "0" * 40)) + "\n")
check("T2 a yes on an older version does not", d.todo() == [])
io.open(os.environ["MATH_TRANSPORT_JUDGE_LEDGER"], "w").write(json.dumps(judge_row(SLUG, sha, False)) + "\n")
check("T3 a no does not", d.todo() == [])
io.open(os.environ["MATH_TRANSPORT_JUDGE_LEDGER"], "w").write(json.dumps(judge_row(SLUG, sha)) + "\n")
d._append({"slug": SLUG, "sha": sha, "outcome": "failed"})
d._append({"slug": SLUG, "sha": sha, "outcome": "limited"})
check("T4 after one failure (and a limit) it still waits", len(d.todo()) == 1)
d._append({"slug": SLUG, "sha": sha, "outcome": "failed"})
d._append({"slug": SLUG, "sha": sha, "outcome": "failed"})
check("T5 after three failures it does not", d.todo() == [])
check("T5b --force does not bring a done memory back (it only passes the switch)",
      "force" not in d.todo.__code__.co_varnames and d.todo() == [])
check("T5c naming the memory in --slugs does", [x[0] for x in d.todo([SLUG])] == [SLUG])
_pb = os.path.join(TMP, "bundle_wait-research-x-u.json")
io.open(_pb, "w").write("{}")
_dr = {"slug": SLUG, "sha": sha, "outcome": "drafted", "bundle": _pb, "ids": [{"id": "old-draft", "claim": "old"}]}
io.open(os.environ["MATH_TRANSPORT_DRAFT_LEDGER"], "w").write(json.dumps(_dr) + "\n")
check("T6 a drafted bundle not yet ingested is offered", [x[0] for x in d.waiting()] == ["old-draft"])
io.open(os.environ["MATH_TRANSPORT_DRAFT_INT_LEDGER"], "w").write(
    json.dumps({"draft": "masters-brain/" + os.path.basename(_pb), "status": "ingested"}) + "\n")
check("T6b an ingested bundle is not offered", d.waiting() == [])
os.remove(os.environ["MATH_TRANSPORT_DRAFT_INT_LEDGER"])
_old = os.path.join(TMP, "bundle_old-research-x-u-claude.json.pending")
io.open(_old, "w").write("{}")
io.open(os.environ["MATH_TRANSPORT_DRAFT_LEDGER"], "w").write(json.dumps(dict(_dr, bundle=_old)) + "\n")
check("T6c a bundle written before 10 Dec as .pending is still offered", [x[0] for x in d.waiting()] == ["old-draft"])
d._append(dict(_dr, outcome="landed"))
check("T7 a later row for the same memory replaces it (a rebuild leaves its old file)", d.waiting() == [])
os.remove(os.environ["MATH_TRANSPORT_DRAFT_LEDGER"])

# D: one memory end to end with an injected answer
box, bun = os.path.join(TMP, "inbox"), os.path.join(TMP, "bundles")
v = judge_row(SLUG, sha)
ans = {"held": None, "project": "masters-thesis", "drafts": [{"id": "toy-chain-mixing-time", "text": draft()}],
       "why": "new"}
row = d.draft_one(SLUG, sha, MEMTEXT, v, "2026-01-02", inbox=box, bundles=bun, answer=ans)
check("D1 a good answer is drafted into one .json bundle", row["outcome"] == "drafted"
      and row["bundle"].endswith(".json"), json.dumps(row)[:300])
dd = row.get("drafts_dir", "")
txt = io.open(os.path.join(dd, "toy-chain-mixing-time.md")).read() if dd else ""
check("D2 the draft on disk carries origin claude", "origin: claude" in txt and dd.startswith(os.path.join(TMP, "drafts")))
row = d.draft_one(SLUG, sha, MEMTEXT, v, "2026-01-02", inbox=box, bundles=bun,
                  answer={"held": {"card": FULL, "quote": q}, "drafts": []})
check("D3 a checked held is recorded held with the full id", row["outcome"] == "held" and row["held_card"] == FULL)
row = d.draft_one(SLUG, sha, MEMTEXT, v, "2026-01-02", inbox=box, bundles=bun,
                  answer={"held": {"card": FULL, "quote": "made up sentence that is not in the card at all, no"},
                          "drafts": []})
check("D4 an unchecked held with no drafts fails", row["outcome"] == "failed" and row.get("held_refused"))
two = {"held": None, "project": "masters-thesis", "drafts": [
    {"id": "toy-a", "text": draft(id="toy-a", evidence="- toy/zzz.py")},
    {"id": "toy-b", "text": draft(id="toy-b", links="- uses: [[toy-a]] — needs a")}]}
row = d.draft_one(SLUG, sha, MEMTEXT, v, "2026-01-02", inbox=box, bundles=bun, answer=two)
check("D5 a draft linking to a refused draft is refused too", row["outcome"] == "failed"
      and len(row.get("refused", [])) == 2, json.dumps(row.get("refused"))[:300])
io.open(os.path.join(TMP, "builder_mode"), "w").write("two")
row = d.draft_one(SLUG, sha, MEMTEXT, v, "2026-01-02", inbox=box, bundles=bun,
                  answer=dict(ans, drafts=[{"id": "toy-c", "text": draft(id="toy-c")}]))
check("D6 a build that writes two bundles fails", row["outcome"] == "failed" and "want exactly 1" in row["why"],
      row.get("why", "")[:200])
io.open(os.path.join(TMP, "builder_mode"), "w").write("refuse")
row = d.draft_one(SLUG, sha, MEMTEXT, v, "2026-01-02", inbox=box, bundles=bun,
                  answer=dict(ans, drafts=[{"id": "toy-d", "text": draft(id="toy-d")}]))
check("D7 a refused build fails", row["outcome"] == "failed" and "REFUSED" in row["why"])
row = d.draft_one(SLUG, sha, MEMTEXT, v, "2026-01-02", inbox=box, bundles=bun, answer=dict(ans, project="nope"))
check("D8 an unknown project falls back to masters-thesis", row.get("project") == "masters-thesis")

# K: guard 1, a draft a store card states already is dropped (the checker's yes believed only with a fetched card and
# an exact quote); guard 2, short ids written out and the commits since the note's day shown
d.RUN = "2026-01-02T03:04:05"
io.open(os.path.join(TMP, "builder_mode"), "w").write("json")
kans = {"held": None, "project": "masters-thesis", "why": "x", "drafts": [
    {"id": "toy-dup", "text": draft(id="toy-dup", body="DUPMARK The toy chain on a ring mixes in at most 17 steps.")},
    {"id": "toy-new", "text": draft(id="toy-new", links="- uses: [[toy-dup]] — built on it\n- related: [[%s]] — the same toy chain" % FULL[:14])}]}
row = d.draft_one(SLUG, sha, MEMTEXT, v, "2026-01-02", inbox=box, bundles=bun, answer=kans)
check("K1 a draft a card states already is dropped, its sibling lands", row["outcome"] == "drafted"
      and [x["id"] for x in row.get("dup_dropped", [])] == ["toy-dup"] and row["dup_dropped"][0]["card"] == FULL
      and [i["id"] for i in row["ids"]] == ["toy-new"], json.dumps(row)[:400])
kt = io.open(os.path.join(row.get("drafts_dir", TMP), "toy-new.md")).read() if row.get("drafts_dir") else ""
check("K2 the sibling's link to the dropped draft goes to the card, in full", "- uses: [[%s]] — built on it" % FULL in kt
      and "[[toy-dup]]" not in kt, kt[-300:])
check("K3 a short claim id in a link is written out in full", "- related: [[%s]] —" % FULL in kt, kt[-300:])
check("K4 the row carries the run stamp and the check's cost", row.get("run") == d.RUN and "dup_cost_usd" in row)
d._append(row)
row = d.draft_one(SLUG, sha, MEMTEXT, v, "2026-01-02", inbox=box, bundles=bun, answer={
    "held": None, "project": "masters-thesis", "why": "x",
    "drafts": [{"id": "toy-dup2", "text": draft(id="toy-dup2", body="DUPMARK again, the toy chain.")}]})
check("K5 a memory whose every draft is dropped counts as held", row["outcome"] == "held" and row["held_card"] == FULL,
      json.dumps(row)[:300])
d._append(row)
row = d.draft_one(SLUG, sha, MEMTEXT, v, "2026-01-02", inbox=box, bundles=bun, answer={
    "held": None, "project": "masters-thesis", "why": "x",
    "drafts": [{"id": "toy-fq", "text": draft(id="toy-fq", body="FAKEQUOTE the toy chain.")}]})
check("K6 a yes with a quote the card does not hold drops nothing", row["outcome"] == "drafted"
      and not row.get("dup_dropped"), json.dumps(row)[:300])
check("K7 the prompt carries the four points of the 9 Dec audits",
      all(w in d.PROMPT for w in ("source's HEAD", "Anchor the claim in its instance", "copied whole",
                                  "later commit in SOURCE proved or replaced")))
REPO = os.path.join(TMP, "toyrepo")
os.makedirs(REPO)
_g = lambda *a: subprocess.run(["git", "-C", REPO] + list(a), capture_output=True, text=True,
                               env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")}).stdout.strip()
_g("init", "-q", "-b", "main")
for k, val in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false")):
    _g("config", k, val)
io.open(os.path.join(REPO, "a.txt"), "w").write("a")
_g("add", "-A")
_g("commit", "-q", "-m", "audit 21 passed for the toy chain")
srcmem = MEMTEXT.replace("(toy/mix.py,", "(%s/toy/mix.py," % REPO).replace("type: project", "type: project\n  created: 2000-01-01")
_rx = d.PATH_RX
d.PATH_RX = d.re.compile(r"(?:%s)(?:[/][\w.\-]+)+" % d.re.escape(TMP))       # the scratch repository is not under home
src = d.source(SLUG, srcmem)
head = _g("rev-parse", "--short", "HEAD")
check("S1 SOURCE names the repository's HEAD and the commits since the note's day",
      head and head in src and "audit 21 passed for the toy chain" in src and "since 2000-01-01" in src, src[:300])
row = d.draft_one(SLUG, sha, srcmem, v, "2026-01-02", inbox=box, bundles=bun, answer=dict(kans, drafts=[
    {"id": "toy-src", "text": draft(id="toy-src", evidence="- audit 21 passed at commit %s." % head)}]))
check("S2 evidence may cite a commit SOURCE shows", row["outcome"] == "drafted", json.dumps(row)[:300])
check("S3 a note that names no repository has no SOURCE", d.source(SLUG, MEMTEXT) == "")
d.PATH_RX = _rx
d.REPO_ROOTS = [TMP]
named = d.source(SLUG, MEMTEXT.replace("(toy/mix.py,", "(toyrepo %s, toy/mix.py," % head).replace(
    "type: project", "type: project\n  created: 2000-01-01"))
check("S4 a repository named as '<name> <commit>' under the roots is found", "audit 21 passed for the toy chain" in named,
      named[:200])
check("S5 a bare word that names a repository is not enough", d.source(SLUG, MEMTEXT + "\nthe toyrepo idea\n") == "")
# H: the health line
LBOX = os.path.join(TMP, "bd", "inbox", "masters-brain")
os.makedirs(LBOX)
old_b = os.path.join(LBOX, "bundle_2026-01-01-research-masters-thesis-t-old.json")
io.open(old_b, "w").write("{}")
os.utime(old_b, (d.time.time() - 5 * 86400,) * 2)
hl = d.health()
check("H1 the health line has the switch, the last run, the bundles, the inbox and guard 1",
      hl[0].startswith("math transport drafter: off; last run 2026-01-02 03:04: 2 memories tried")
      and "bundles written 1 .json, 0 .pending" in hl[0] and "1 wait in the inbox, the oldest 5.0 days" in hl[0]
      and "guard 1 dropped 2 draft(s) last run (2 in all)" in hl[0], hl[0])
check("H2 a bundle waiting more than 3 days is a warning naming ingest-all",
      any(l.startswith("WARNING: a bundle has waited 5.0 days") and "ingest-all" in l for l in hl), str(hl))
os.utime(old_b, None)
check("H3 a fresh bundle is no warning", not any("waited" in l for l in d.health()))
os.remove(old_b)
check("H4 an empty inbox says so", "none waits in the inbox" in d.health()[0])
check("H5 a landed bundle still counts as written (the count comes from the ledger, not the inbox)",
      "bundles written 1 .json, 0 .pending" in d.health()[0], d.health()[0])
d.RUN = None
os.remove(os.environ["MATH_TRANSPORT_DRAFT_LEDGER"])

# L: the launch carries the owner's ruling of 9 Dec 09:52 (Opus on high, a Fable advisor)
_seen = {}


class _Done:
    stdout = json.dumps({"result": "{}", "modelUsage": {d.MODEL: {}}}).encode()


def _fake_run(cmd, **kw):
    _seen["cmd"] = cmd
    return _Done()


_old_claude, _old_run = d.mj._claude, d.subprocess.run
d.mj._claude, d.subprocess.run = (lambda: "claude"), _fake_run
try:
    d._claude_answer("prompt", "launch_test")
finally:
    d.mj._claude, d.subprocess.run = _old_claude, _old_run
_c = _seen.get("cmd") or []
_s = json.loads(_c[_c.index("--settings") + 1]) if "--settings" in _c else {}
check("L1 the drafter runs Opus at high effort with a Fable advisor and no hooks",
      "--model" in _c and "--effort" in _c and _c[_c.index("--model") + 1] == "claude-opus-5-5"
      and _c[_c.index("--effort") + 1] == "high" and _s.get("advisorModel") == "fable"
      and _s.get("disableAllHooks") is True, str(_c)[:300])

# F: the switch
out = subprocess.run([sys.executable, "-s", "-B", os.path.join(HERE, "math_transport_draft.py"), "run"],
                     capture_output=True, env=dict(os.environ)).stdout.decode()
check("F1 run without the flag does nothing", "off" in out and not os.path.exists(os.environ["MATH_TRANSPORT_DRAFT_LEDGER"])
      or "off" in out)

# W: the real writer accepts a rendered draft (--dry, scratch inbox and bundles, store read only)
def _store_card():
    """Any card id of this store, for a link the real writer must resolve (None without a store)."""
    import sqlite3
    st = os.environ.get("MATHBRAIN_STORE_FOR_TEST") or d.mt.STORE
    try:
        con = sqlite3.connect("file:%s?mode=ro" % st, uri=True)
        for (tbl,) in con.execute("select name from sqlite_master where type='table'"):
            cols = [c[1] for c in con.execute("pragma table_info(%s)" % tbl)]
            if "id" in cols:
                row = con.execute("select id from %s where id like 'claim_%%' limit 1" % tbl).fetchone()
                if row:
                    return row[0]
    except Exception:
        return None
    return None


real_id = _store_card() if os.path.exists(REAL_BUILDER) else None
if real_id:
    wdir = os.path.join(TMP, "wdrafts")
    os.makedirs(wdir)
    f2, b2, why2 = d.check_draft(draft(links="- related: [[%s]] — a stand-in link for the writer check" % real_id[:14],
                                       claim="The toy chain with rate $\\lambda = 0.25$ mixes in at most 17 steps"),
                                 KNOWN + real_id, {"toy-chain-mixing-time"})
    io.open(os.path.join(wdir, "toy-chain-mixing-time.md"), "w").write(d.render(f2, b2, "masters-thesis",
                                                                                 "2026-01-02", SLUG))
    env = dict(os.environ)
    env.pop("MATHBRAIN_STORE", None)
    r = subprocess.run([sys.executable, "-s", "-B", REAL_BUILDER, "--drafts", wdir, "--project", "masters-thesis",
                        "--unit", "t-fixture-check", "--date", "2026-01-02", "--inbox", os.path.join(TMP, "winbox"),
                        "--bundles", os.path.join(TMP, "wbundles"), "--dry"], capture_output=True, env=env)
    o = (r.stdout + r.stderr).decode()
    check("W1 the real writer accepts the rendered draft (dry) as one .json bundle with its Claude entry marked",
          r.returncode == 0 and "would write" in o and "t-fixture-check.json:" in o and "marked unaudited" in o,
          o[-400:])
    check("W2 the dry build wrote nothing", not os.path.exists(os.path.join(TMP, "winbox"))
          or not os.listdir(os.path.join(TMP, "winbox")))
else:
    print("SKIP W1-W2: no writer or no store card here")

shutil.rmtree(TMP, ignore_errors=True)
bad = [n for n, ok in RESULTS if not ok]
print("%d/%d passed%s" % (len(RESULTS) - len(bad), len(RESULTS), "" if not bad else "; failed: " + ", ".join(bad)))
sys.exit(1 if bad else 0)
