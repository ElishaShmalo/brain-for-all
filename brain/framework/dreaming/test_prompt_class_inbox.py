#!/usr/bin/env python3
"""Fixture tests for prompt_class_inbox_merge.py: a scratch ledger and inbox, never the live ones."""
import json, os, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
MERGE = os.path.join(HERE, "prompt_class_inbox_merge.py")
FAILS = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


ROWS = [
    {"ts": "2026-11-26T16:00:05", "session": "aaaaaaaaaaaa", "origin": "owner", "source": "hook",
     "class_provisional": "run", "redacted": False, "cwd": "/x", "text": "I need more information or you should solve this yourself."},
    {"ts": "2026-11-26T18:30:10", "session": "bbbbbbbbbbbb", "origin": "owner", "source": "hook",
     "class_provisional": "other", "redacted": False, "cwd": "/x", "text": "Make the decisions yourself with good reasons."},
    {"ts": "2026-11-26T18:31:00", "session": "cccccccccccc", "origin": "automation", "source": "hook",
     "class_provisional": "run", "redacted": False, "cwd": "/x", "text": "[work-session] keep going"},
    {"ts": "2026-11-26T19:00:00", "session": "dddddddddddd", "origin": "owner", "source": "hook",
     "class_provisional": "run", "redacted": False, "cwd": "/x", "text": "Run the loop again."},
    {"ts": "2026-11-26T19:10:00", "session": "dddddddddddd", "origin": "owner", "source": "hook", "repeat_of": "x", "repeat_n": 2,
     "class_provisional": "run", "redacted": False, "cwd": "/x", "text": "Run the loop again."},
    {"ts": "2026-11-26T20:00:00", "session": "eeeeeeeeeeee", "origin": "owner", "source": "hook",
     "class_provisional": "run", "redacted": False, "cwd": "/x", "text": "twin ts one"},
    {"ts": "2026-11-26T20:00:00", "session": "ffffffffffff", "origin": "owner", "source": "hook",
     "class_provisional": "run", "redacted": False, "cwd": "/x", "text": "twin ts two"},
]


def setup():
    root = tempfile.mkdtemp(prefix="pcim_")
    arch, inbox = os.path.join(root, "prompts"), os.path.join(root, "inbox")
    os.makedirs(arch); os.makedirs(inbox)
    with open(os.path.join(arch, "PROMPTS.jsonl"), "w", encoding="utf-8") as f:
        for r in ROWS:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return root, arch, inbox


def run(arch, inbox, *extra):
    env = dict(os.environ, PROMPT_ARCHIVE_DIR=arch, PROMPT_CLASS_INBOX=inbox)
    r = subprocess.run([sys.executable, "-s", MERGE, "--settle", "0"] + list(extra), env=env,
                       capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr


def ledger(arch):
    return [json.loads(l) for l in open(os.path.join(arch, "PROMPTS.jsonl"), encoding="utf-8") if l.strip()]


def put(inbox, name, lines, age=60):
    p = os.path.join(inbox, name)
    with open(p, "w", encoding="utf-8") as f:
        for v in lines:
            f.write((v if isinstance(v, str) else json.dumps(v)) + "\n")
    t = time.time() - age
    os.utime(p, (t, t))
    return p


# 1. the main path, with every kind of refusal in one file
root, arch, inbox = setup()
raw_before = open(os.path.join(arch, "PROMPTS.jsonl"), encoding="utf-8").read().split("\n")
put(inbox, "classes_1.jsonl", [
    {"ts": "2026-11-26T16:00:05", "session": "aaaaaaaaaaaa", "class_model": "mistake", "confidence": 0.9,
     "correction_present": True, "text": "SHOULD NOT SURVIVE"},
    {"ts": "2026-11-26T18:30:10", "class_model": "run", "correction_present": True},           # ts alone, unique
    {"ts": "2026-11-26T18:31:00", "session": "cccccccccccc", "class_model": "run", "origin": "owner"},  # origin dropped
    {"ts": "2026-11-26T19:10:00", "session": "dddddddddddd", "class_model": "automation"},     # a re-fire row only
    {"ts": "2026-11-26T20:00:00", "class_model": "run"},                                        # two rows: refused
    {"ts": "2026-11-26T21:00:00", "session": "zzzzzzzzzzzz", "class_model": "run"},            # no row: refused
    {"ts": "2026-11-26T16:00:05", "session": "aaaaaaaaaaaa", "class_model": "bogus"},          # bad class
    {"ts": "2026-11-26T16:00:05", "session": "aaaaaaaaaaaa"},                                   # no verdict
    {"ts": "2026-11-26T16:00:05", "session": "aaaaaaaaaaaa", "class_model": "run", "confidence": 3},  # bad conf
    "not json at all",
])
rc, out = run(arch, inbox)
check(rc == 0, "main run exits 0")
L = ledger(arch)
by = {(r["ts"], r["session"]): r for r in L}
a = by[("2026-11-26T16:00:05", "aaaaaaaaaaaa")]
check(a.get("class_model") == "mistake" and a.get("correction_present") is True and a.get("class_conf") == 0.9,
      "row 16:00 classed mistake with its correction flag and confidence")
b = by[("2026-11-26T18:30:10", "bbbbbbbbbbbb")]
check(b.get("class_model") == "run" and b.get("correction_present") is True, "ts alone names the 18:30 row")
c = by[("2026-11-26T18:31:00", "cccccccccccc")]
check(c.get("origin") == "automation" and c.get("class_model") == "run", "origin in a verdict is dropped")
head = by[("2026-11-26T19:00:00", "dddddddddddd")]
ref = by[("2026-11-26T19:10:00", "dddddddddddd")]
check(ref.get("class_model") == "automation" and "class_model" not in head,
      "a verdict on a re-fire row leaves the typed head of the same text alone")
check(all("class_model" not in by[("2026-11-26T20:00:00", s)] for s in ("eeeeeeeeeeee", "ffffffffffff")),
      "an ambiguous ts changes neither row")
# every row the run did not touch is byte-identical
raw_after = open(os.path.join(arch, "PROMPTS.jsonl"), encoding="utf-8").read().split("\n")
touched = {0, 1, 2, 4}
same = all(raw_before[i] == raw_after[i] for i in range(len(ROWS)) if i not in touched)
check(same and len(raw_after) == len(raw_before), "untouched rows byte-identical, no row added or lost")
check(not os.path.exists(os.path.join(inbox, "classes_1.jsonl")), "the file left the inbox")
mp = os.path.join(inbox, "merged", "classes_1.jsonl")
check(os.path.exists(mp) and os.path.exists(mp + ".why"), "filed in merged/ with a .why")
arch_txt = open(mp, encoding="utf-8").read()
check("SHOULD NOT SURVIVE" not in arch_txt and '"origin"' not in arch_txt, "the archived copy carries no text and no origin")
why = open(mp + ".why", encoding="utf-8").read()
check(sum(1 for l in why.split("\n") if l.strip().startswith("line") and ": applied" in l) == 4 and "2 ledger rows with different texts match" in why and "no ledger row" in why
      and "class_model is not one of the classes" in why and "neither class_model" in why and "confidence" in why and "not JSON" in why,
      "the .why names each refusal")
# the agenda's M-section filter now sees both corrections
sys.path.insert(0, HERE)
from correction_ingestion_status import explicit_correction_candidate  # noqa: E402
cands = []
for ln in open(os.path.join(arch, "PROMPTS.jsonl"), encoding="utf-8"):
    if '"mistake"' in ln or '"correction_present"' in ln:     # dream.py's prefilter, then its test
        r = json.loads(ln)
        if explicit_correction_candidate(r):
            cands.append(r["ts"])
check(sorted(cands) == ["2026-11-26T16:00:05", "2026-11-26T18:30:10"], "dream.py's M filter lists exactly the two corrections")
check(os.path.exists(os.path.join(arch, "PROMPTS_INDEX.md")), "build_prompt_views ran on the scratch archive")
shutil.rmtree(root)

# 2. a file with nothing usable goes to rejected/, and the ledger is not rewritten
root, arch, inbox = setup()
st = os.stat(os.path.join(arch, "PROMPTS.jsonl"))
put(inbox, "classes_bad.jsonl", [{"ts": "nope", "class_model": "run"}])
rc, out = run(arch, inbox)
st2 = os.stat(os.path.join(arch, "PROMPTS.jsonl"))
check(rc == 0 and os.path.exists(os.path.join(inbox, "rejected", "classes_bad.jsonl.why")), "nothing usable: rejected/ with a .why")
check(st.st_mtime_ns == st2.st_mtime_ns and st.st_ino == st2.st_ino, "nothing usable: the ledger is not rewritten")
shutil.rmtree(root)

# 3. settle, dry run, missing ledger, filename clash
root, arch, inbox = setup()
put(inbox, "fresh.jsonl", [{"ts": "2026-11-26T16:00:05", "class_model": "run"}], age=0)
env = dict(os.environ, PROMPT_ARCHIVE_DIR=arch, PROMPT_CLASS_INBOX=inbox)
r = subprocess.run([sys.executable, "-s", MERGE], env=env, capture_output=True, text=True,   # default settle 30 s
                   timeout=120)
check(os.path.exists(os.path.join(inbox, "fresh.jsonl")) and "left for the next run" in r.stdout, "a fresh file waits")
os.utime(os.path.join(inbox, "fresh.jsonl"), (time.time() - 60, time.time() - 60))
raw0 = open(os.path.join(arch, "PROMPTS.jsonl"), encoding="utf-8").read()
rc, out = run(arch, inbox, "--dry-run")
check(rc == 0 and open(os.path.join(arch, "PROMPTS.jsonl"), encoding="utf-8").read() == raw0
      and os.path.exists(os.path.join(inbox, "fresh.jsonl")), "dry run writes nothing")
rc, out = run(arch, inbox)
put(inbox, "fresh.jsonl", [{"ts": "2026-11-26T18:30:10", "class_model": "think"}])
rc2, out2 = run(arch, inbox)
check(rc == 0 and rc2 == 0 and len([n for n in os.listdir(os.path.join(inbox, "merged")) if n.endswith(".jsonl")]) == 2,
      "a second file of the same name is archived beside the first, not over it")
os.remove(os.path.join(arch, "PROMPTS.jsonl"))
put(inbox, "late.jsonl", [{"ts": "2026-11-26T16:00:05", "class_model": "run"}])
rc, out = run(arch, inbox)
check(rc == 1 and os.path.exists(os.path.join(inbox, "late.jsonl")), "no ledger: exit 1, file kept for the next run")
rc, out = run(arch, os.path.join(root, "absent"))
check(rc == 0 and "nothing to merge" in out, "an absent inbox is nothing to merge")
shutil.rmtree(root)

# 4. the audit's cases (27 Nov): bad types, combining, conflicts, the cap, archive hygiene, duplicates, symlinks
root, arch, inbox = setup()
with open(os.path.join(arch, "PROMPTS.jsonl"), "a", encoding="utf-8") as f:   # an exact duplicate row, and a U+2028 row
    f.write(json.dumps(ROWS[3], ensure_ascii=False) + "\n")
    f.write(json.dumps(dict(ROWS[0], ts="2026-11-26T22:00:00", session="gggggggggggg", text="a\u2028b"), ensure_ascii=False) + "\n")
put(inbox, "a_bad.jsonl", [
    {"ts": "2026-11-26T16:00:05", "session": ["s1"], "class_model": "run"},              # unhashable session
    {"ts": "2026-11-26T16:00:05", "session": "aaaaaaaaaaaa", "class_model": "SECRET TEXT HERE"},
    {"ts": "SECRET TEXT AS TS", "class_model": "run"},
    {"ts": "2026-11-26T18:30:10", "session": "bbbbbbbbbbbb", "class_model": "think", "confidence": 0.4},
    {"ts": "2026-11-26T18:30:10", "session": "bbbbbbbbbbbb", "correction_present": True},  # combines with the line above
    {"ts": "2026-11-26T19:00:00", "class_model": "run"},                                  # duplicate rows, same text: accepted
    {"ts": "2026-11-26T22:00:00", "session": "gggggggggggg", "class_model": "admin"},
], age=120)
put(inbox, "b_later.jsonl", [{"ts": "2026-11-26T18:30:10", "session": "bbbbbbbbbbbb", "class_model": "mistake"}], age=60)
try:
    os.symlink(os.path.join(inbox, "b_later.jsonl"), os.path.join(inbox, "c_link.jsonl"))
    linked = True
except OSError:   # Windows without Developer Mode or admin rights may not make one: only that case is skipped
    linked = False
raw_b = open(os.path.join(arch, "PROMPTS.jsonl"), encoding="utf-8").read()
rc, out = run(arch, inbox)
L = ledger(arch)
by = {}
for r in L:
    by.setdefault((r["ts"], r["session"]), []).append(r)
b = by[("2026-11-26T18:30:10", "bbbbbbbbbbbb")][0]
check(rc == 0, "a bad line does not stop the run")
check(b.get("class_model") == "mistake" and b.get("correction_present") is True,
      "lines for one row combine; the newer file's class wins")
wa = open(os.path.join(inbox, "merged", "a_bad.jsonl.why"), encoding="utf-8").read()
check("overridden by b_later.jsonl" in wa, "the .why says which line overrode which")
check(all(x.get("class_model") == "run" for x in by[("2026-11-26T19:00:00", "dddddddddddd")]), "exact duplicate rows can be classed")
check(by[("2026-11-26T22:00:00", "gggggggggggg")][0].get("class_model") == "admin", "a U+2028 row is classed")
arch_all = "".join(open(os.path.join(inbox, d, n), encoding="utf-8").read()
                   for d in ("merged", "rejected") if os.path.isdir(os.path.join(inbox, d))
                   for n in os.listdir(os.path.join(inbox, d)))
check("SECRET" not in arch_all and "s1" not in arch_all, "no unchecked value reaches the archive or the .why")
if linked:
    check(os.path.islink(os.path.join(inbox, "c_link.jsonl")) and "symlinks in the inbox" in out, "a symlink is reported, not read")
else:
    print("skip  a symlink is reported, not read (this account cannot make a symlink)")
check(len(raw_b.split("\n")) == len(open(os.path.join(arch, "PROMPTS.jsonl"), encoding="utf-8").read().split("\n")),
      "no ledger line added or lost with a U+2028 row present")
shutil.rmtree(root)

# 5. the cap: a second file that would pass MAX_LINES waits whole; a lone big file is read whole
root, arch, inbox = setup()
import importlib.util
spec = importlib.util.spec_from_file_location("pcim", MERGE); pcim = importlib.util.module_from_spec(spec)
sys.argv = [MERGE]; spec.loader.exec_module(pcim)
big = [{"ts": "2026-11-26T16:00:05", "session": "aaaaaaaaaaaa", "class_model": "run"}] * (pcim.MAX_LINES + 10)
put(inbox, "a_big.jsonl", big, age=120)
put(inbox, "b_small.jsonl", [{"ts": "2026-11-26T18:30:10", "class_model": "run"}], age=60)
rc, out = run(arch, inbox)
check(rc == 0 and os.path.exists(os.path.join(inbox, "merged", "a_big.jsonl"))
      and os.path.exists(os.path.join(inbox, "b_small.jsonl")), "over the cap: the first file whole, the next waits")
rc, out = run(arch, inbox)
check(os.path.exists(os.path.join(inbox, "merged", "b_small.jsonl")), "the waiting file is merged on the next run")
shutil.rmtree(root)

# 6. a confidence belongs to its class; the cap never lets an older file land after a newer one
root, arch, inbox = setup()
put(inbox, "a.jsonl", [{"ts": "2026-11-26T16:00:05", "class_model": "mistake", "confidence": 0.9}], age=120)
put(inbox, "b.jsonl", [{"ts": "2026-11-26T16:00:05", "class_model": "run"}], age=60)
rc, out = run(arch, inbox)
a = [r for r in ledger(arch) if r["ts"] == "2026-11-26T16:00:05"][0]
check(a.get("class_model") == "run" and a.get("class_conf") is None, "a newer class without confidence drops the older confidence")
shutil.rmtree(root)
root, arch, inbox = setup()
put(inbox, "a_old.jsonl", [{"ts": "2026-11-26T18:30:10", "class_model": "run"}] * 50, age=300)
put(inbox, "b_mid.jsonl", [{"ts": "2026-11-26T18:30:10", "class_model": "think"}] * (pcim.MAX_LINES - 20), age=200)
put(inbox, "c_new.jsonl", [{"ts": "2026-11-26T18:30:10", "class_model": "mistake", "correction_present": True}], age=100)
run(arch, inbox)
check(os.path.exists(os.path.join(inbox, "b_mid.jsonl")) and os.path.exists(os.path.join(inbox, "c_new.jsonl")),
      "once a file waits, every newer file waits too")
run(arch, inbox)
b = [r for r in ledger(arch) if r["ts"] == "2026-11-26T18:30:10"][0]
check(b.get("class_model") == "mistake" and b.get("correction_present") is True, "after both runs the newest verdict stands")
shutil.rmtree(root)

# 7. rem_dream._lost_lines
sys.path.insert(0, HERE)
import rem_dream  # noqa: E402
t = tempfile.mkdtemp(prefix="lost_")
os.makedirs(os.path.join(t, "snap")); os.makedirs(os.path.join(t, "mem"))
open(os.path.join(t, "snap", "MISTAKES.md"), "w").write("- one\n- two\n- three\n")
open(os.path.join(t, "mem", "MISTAKES.md"), "w").write("- one\n- three\n- four\n")
rem_dream.MEM = os.path.join(t, "mem")
check(rem_dream._lost_lines(os.path.join(t, "snap"), "MISTAKES.md") == ["- two"]
      and rem_dream._lost_lines(os.path.join(t, "absent"), "MISTAKES.md") == [], "_lost_lines finds a removed line, [] with no snapshot")
shutil.rmtree(t)

# 8. --help runs nothing
r = subprocess.run([sys.executable, "-s", MERGE, "--help"], capture_output=True, text=True,
                   env=dict(os.environ, PROMPT_CLASS_INBOX="/nonexistent/inbox"))
check(r.returncode == 0 and "class inbox" in r.stdout, "--help prints the doc and exits 0")

print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
