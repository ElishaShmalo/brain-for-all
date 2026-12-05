"""test_eval_memory_age_remember.py - the memory-age check's creation evidence from transcripts.

    python framework/dreaming/test_eval_memory_age_remember.py

Builds a memory folder, an old memory folder and project folders of synthetic transcripts in a temporary
directory and checks exact_create_gold: a remember call whose result shows the write (the full "wrote" line,
or only the lines printed after it when a tail cut the output), a failed call, a repeat call refused because
the file exists, a call for a slug with no memory file, a call that only quotes a remember command, two slugs
in one command, a scratch HOME, a wrote line for another folder, a --repair-index call, create records in the
live and old folders, subagent transcripts and archive copies. Then the scan cache: a call and its result read
in different runs, a result still being written, a tiny chunk size and a corrupt cache must all equal a cold
scan. Last, main() end to end on the temporary folders. Nothing outside the temporary directory is read or
written (the live scan cache is checked unchanged). Takes about a second.
"""
if "-h" in __import__("sys").argv[1:] or "--help" in __import__("sys").argv[1:]:
    print((__doc__ or "").strip() or "usage: python %s" % __import__("os").path.basename(__file__))
    raise SystemExit(0)
import contextlib, io, json, os, shutil, sys, tempfile
from datetime import date, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_memory_age as ema

UTC = timezone.utc
WORK = Path(tempfile.mkdtemp(prefix="memage_test_"))
MEM = WORK / "memory"
OLD = WORK / "old_home" / ".claude" / "projects" / "slug" / "memory"
PROJ = WORK / "projects"
ARCH = WORK / "archive"
OTHER = WORK / "scratch_home" / "memory"
for d in (MEM, OLD, PROJ / "p1", PROJ / "p2" / "sess" / "subagents", ARCH / "p1", OTHER):
    d.mkdir(parents=True)
LIVE_CACHE = ema.SCAN_CACHE
LIVE_CACHE_STAT = os.stat(str(LIVE_CACHE)) if os.path.exists(str(LIVE_CACHE)) else None
res = []


def ok(name, cond, extra=""):
    res.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (" " + extra if extra else ""), flush=True)


SLUGS = ["a_one", "b_two", "c_three", "e_tail", "f_quote", "g_other", "h_two1", "h_two2", "i_home",
         "j_legacy", "k_create", "l_sub", "m_repair", "n_late", "o_tailpath"]
for slug in SLUGS:
    (MEM / (slug + ".md")).write_text("---\nname: %s\ndescription: x\n---\nbody\n" % slug, encoding="utf-8")

AFTER = ("lead the description with the question a later agent would ask ('does X do Y?')\n"
         "now link it: mention related memories in the body as double-bracketed slugs")


def call(tid, cmd, ts):
    return {"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": cmd, "description": "x"}}]}}


def result(tid, text, ts, as_list=False):
    content = [{"type": "text", "text": text}] if as_list else text
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": tid, "content": content, "is_error": False}]},
        "toolUseResult": {"stdout": text, "stderr": "", "interrupted": False}}


def create(tid, path, ts):
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": tid, "content": "File created successfully at: " + path}]},
        "toolUseResult": {"type": "create", "filePath": path, "content": "x"}}


def wrote(folder, slug):
    return "wrote %s\nindexed in MEMORY.md as provisional\n%s" % (os.path.join(str(folder), slug + ".md"), AFTER)


B = "python3 ~/Brain/x/local/runtime/dreaming/brain.py"
S1 = [
    {"type": "user", "timestamp": "2026-10-01T08:00:00Z", "message": {"role": "user", "content":
        "CLAUDE.md says: run brain.py remember <slug> ... to remember things"}},
    # (1) success with the full wrote line
    call("toolu_A1", B + " remember a_one --type project --desc 'a finding here'", "2026-11-10T09:59:58Z"),
    result("toolu_A1", wrote(MEM, "a_one"), "2026-11-10T10:00:00Z"),
    # (2) a failed call, then the successful one two days later
    call("toolu_B1", B + " remember b_two --type feedback --status owner-stated --desc 'xxxxxxxx'",
         "2026-11-01T10:00:00Z"),
    result("toolu_B1", "--evidence is required for owner-stated memories; name the observation", "2026-11-01T10:00:01Z"),
    call("toolu_B2", B + " remember b_two --type feedback --status owner-stated --evidence e --desc 'xxxxxxxx'",
         "2026-11-03T10:00:00Z"),
    result("toolu_B2", wrote(MEM, "b_two"), "2026-11-03T10:00:01Z", as_list=True),
    # (3) a repeat call: the second is refused because the file exists
    call("toolu_C1", B + " remember c_three --type project --desc 'xxxxxxxx' 2>&1 | tail -3", "2026-11-05T10:00:00Z"),
    result("toolu_C1", AFTER, "2026-11-05T10:00:01Z"),
    call("toolu_C2", B + " remember c_three --type project --desc 'yyyyyyyy'", "2026-11-07T10:00:00Z"),
    result("toolu_C2", "refusing to overwrite existing memory: %s" % (MEM / "c_three.md"), "2026-11-07T10:00:01Z"),
    # (4) success for a slug with no memory file
    call("toolu_Z1", B + " remember zz_missing --type project --desc 'xxxxxxxx'", "2026-11-08T10:00:00Z"),
    result("toolu_Z1", wrote(MEM, "zz_missing"), "2026-11-08T10:00:01Z"),
    # (5) a tail-cut success through a variable
    call("toolu_E1", 'B=~/x/brain.py; "$B" remember e_tail --type project --desc "xxxxxxxx" 2>&1 | tail -2',
         "2026-11-09T21:59:00Z"),
    result("toolu_E1", AFTER, "2026-11-09T22:00:00Z"),
    # (6) a command that only quotes a remember call; its output shows another slug's write
    call("toolu_F1", 'grep -n "brain.py remember f_quote" notes.md; cat run.log', "2026-11-02T10:00:00Z"),
    result("toolu_F1", "notes.md:3: brain.py remember f_quote\n" + wrote(MEM, "a_one"), "2026-11-02T10:00:01Z"),
    # (7) a wrote line for a folder that is neither the live nor the old one
    call("toolu_G1", B + " remember g_other --type project --desc 'xxxxxxxx'", "2026-11-04T10:00:00Z"),
    result("toolu_G1", wrote(OTHER, "g_other"), "2026-11-04T10:00:01Z"),
    # (8) two slugs in one command: tail-cut output is ambiguous, full output is not
    call("toolu_H1", B + " remember h_two1 --desc 'xxxxxxxx'; " + B + " remember h_two2 --desc 'xxxxxxxx' | tail -2",
         "2026-11-06T10:00:00Z"),
    result("toolu_H1", AFTER, "2026-11-06T10:00:01Z"),
    call("toolu_H2", B + " remember h_two1 --desc 'xxxxxxxx'; " + B + " remember h_two2 --desc 'xxxxxxxx'",
         "2026-11-11T10:00:00Z"),
    result("toolu_H2", wrote(MEM, "h_two1") + "\n" + "refusing to overwrite existing memory: x/h_two2.md",
           "2026-11-11T10:00:01Z"),
    # (9) a scratch HOME: tail-cut output cannot say which folder was written
    call("toolu_I1", "HOME=/tmp/fake " + B + " remember i_home --desc 'xxxxxxxx' | tail -2", "2026-11-06T11:00:00Z"),
    result("toolu_I1", AFTER, "2026-11-06T11:00:01Z"),
    # (10) create records in the old and the live folder
    create("toolu_J1", str(OLD / "j_legacy.md"), "2026-10-20T10:00:00Z"),
    create("toolu_K1", str(MEM / "k_create.md"), "2026-10-21T10:00:00Z"),
    create("toolu_K2", str(OTHER / "k_create.md"), "2026-10-01T10:00:00Z"),
    # (11) --repair-index makes no memory
    call("toolu_M1", B + " remember m_repair --repair-index --mesh-agent a --mesh-script s --desc 'xxxxxxxx'",
         "2026-11-12T10:00:00Z"),
    result("toolu_M1", "indexed in MEMORY.md as provisional", "2026-11-12T10:00:01Z"),
    # (12) a tail-cut success whose EMPTY BODY warning names the folder: the old one counts
    call("toolu_O1", B + " remember o_tailpath --desc 'xxxxxxxx' | tail -1", "2026-10-25T10:00:00Z"),
    result("toolu_O1", "WARNING: EMPTY BODY -- this memory is a description-only stub, invisible to body-level "
           "recall. brain.py does NOT read stdin; pass --body-file <path> to add the content, or edit %s. "
           "(A brain-wide audit on 2026-07-12 found dozens of these.)" % (OLD / "o_tailpath.md"),
           "2026-10-25T10:00:01Z"),
]
SUB = [
    call("toolu_L1", B + " remember l_sub --desc 'xxxxxxxx' 2>&1 | tail -3", "2026-11-13T10:00:00Z"),
    result("toolu_L1", "now link it: mention related memories in the body as double-bracketed slugs",
           "2026-11-13T10:00:01Z"),
]


def write_jsonl(path, objs, final_newline=True):
    text = "\n".join(json.dumps(o, separators=(",", ":")) for o in objs)
    path.write_text(text + ("\n" if final_newline else ""), encoding="utf-8")


write_jsonl(PROJ / "p1" / "s1.jsonl", S1)
write_jsonl(PROJ / "p2" / "sess" / "subagents" / "agent-1.jsonl", SUB)
# an archive copy of s1 with the c_three success one day earlier, as if copied from an older run
early = [dict(o) for o in S1[7:9]]
early[0] = call("toolu_C0", early[0]["message"]["content"][0]["input"]["command"], "2026-11-04T09:00:00Z")
early[1] = result("toolu_C0", AFTER, "2026-11-04T09:00:01Z")
write_jsonl(ARCH / "p1" / "s1.jsonl", S1 + early)

rows = ema.load_corpus(MEM, cache=None)
EXPECT = {
    "a_one.md": date(2026, 11, 10), "b_two.md": date(2026, 11, 3), "c_three.md": date(2026, 11, 4),
    "e_tail.md": date(2026, 11, 9), "h_two1.md": date(2026, 11, 11), "j_legacy.md": date(2026, 10, 20),
    "k_create.md": date(2026, 10, 21), "l_sub.md": date(2026, 11, 13), "o_tailpath.md": date(2026, 10, 25),
}


def gold_of(cache=None, legacy=(OLD,), **kw):
    stats = {}
    gold, n, files = ema.exact_create_gold(rows, PROJ, ARCH, UTC, cache=cache, legacy_dirs=legacy, stats=stats, **kw)
    return gold, n, files, stats


gold, n, files, stats = gold_of()
ok("three transcript files found (project, subagent, archive)", files == 3, str(files))
ok("gold is exactly the expected memories and days", gold == EXPECT,
   str(sorted((k, v.isoformat()) for k, v in gold.items() if EXPECT.get(k) != v)) +
   " missing=" + str(sorted(set(EXPECT) - set(gold))))
ok("success with the full wrote line counts (a_one)", gold.get("a_one.md") == date(2026, 11, 10))
ok("a failed call is not a record; the later success is (b_two)", gold.get("b_two.md") == date(2026, 11, 3))
ok("a refused repeat does not move the date; the earliest success wins (c_three)",
   gold.get("c_three.md") == date(2026, 11, 4))
ok("a slug with no memory file is not gold", "zz_missing.md" not in gold and stats.get("remember-no-file") == 2,
   str(stats.get("remember-no-file")))
ok("a tail-cut success through a variable counts, dated by the result line (e_tail)",
   gold.get("e_tail.md") == date(2026, 11, 9))
ok("a command that only quotes remember is not a record (f_quote)", "f_quote.md" not in gold)
ok("a wrote line for another folder is not counted (g_other)", "g_other.md" not in gold
   and stats.get("remember-other-folder") == 2, str(stats.get("remember-other-folder")))
ok("two slugs with a tail-cut output count for neither; full output counts the written one",
   "h_two2.md" not in gold and gold.get("h_two1.md") == date(2026, 11, 11))
ok("a scratch HOME call is not counted (i_home)", "i_home.md" not in gold)
ok("a create in the old folder counts with legacy_dirs (j_legacy)", gold.get("j_legacy.md") == date(2026, 10, 20))
ok("a create in another folder is ignored; the live-folder create counts (k_create)",
   gold.get("k_create.md") == date(2026, 10, 21))
ok("a --repair-index call is not a record (m_repair)", "m_repair.md" not in gold)
ok("a subagent transcript is read (l_sub)", gold.get("l_sub.md") == date(2026, 11, 13))
ok("a tail-cut success naming the old folder counts (o_tailpath)", gold.get("o_tailpath.md") == date(2026, 10, 25))
ok("gold by kind adds up", sum(v for k, v in stats.items() if k.startswith("gold-by-")) == len(gold), str(stats))

gold_nl, _, _, _ = gold_of(legacy=())
ok("without the old folder its records drop out", "j_legacy.md" not in gold_nl and "o_tailpath.md" not in gold_nl
   and gold_nl.get("a_one.md") == date(2026, 11, 10))

# the scan cache: incremental reads equal a cold scan
cache = WORK / "scan_cache.json"
INC = PROJ / "p1" / "s_inc.jsonl"
write_jsonl(INC, [call("toolu_N1", B + " remember n_late --desc 'xxxxxxxx' | tail -2", "2026-11-14T10:00:00Z")])
g1, _, _, _ = gold_of(cache=cache)
ok("run 1: a call with no result yet is not a record", "n_late.md" not in g1)
blob = json.loads(cache.read_text(encoding="utf-8"))
ok("run 1: the waiting call is kept in the cache entry", "toolu_N1" in blob["files"][str(INC)]["pend"])
with open(str(INC), "a", encoding="utf-8") as fh:   # the result line, still being written (no newline yet)
    fh.write(json.dumps(result("toolu_N1", AFTER, "2026-11-14T10:00:05Z"), separators=(",", ":")))
g2, _, _, _ = gold_of(cache=cache)
ok("run 2: a result still being written counts from the tail", g2.get("n_late.md") == date(2026, 11, 14))
blob = json.loads(cache.read_text(encoding="utf-8"))
ok("run 2: the tail is not cached; the call still waits", "toolu_N1" in blob["files"][str(INC)]["pend"]
   and not blob["files"][str(INC)]["rem"])
with open(str(INC), "a", encoding="utf-8") as fh:
    fh.write("\n")
g3, _, _, _ = gold_of(cache=cache)
cold, _, _, _ = gold_of(cache=None)
ok("run 3: incremental equals a cold scan", g3 == cold and cold.get("n_late.md") == date(2026, 11, 14))
blob = json.loads(cache.read_text(encoding="utf-8"))
ok("run 3: the result was cached and the call no longer waits",
   not blob["files"][str(INC)]["pend"] and blob["files"][str(INC)]["rem"])
g4, _, _, _ = gold_of(cache=cache)
ok("run 4: fully cached equals a cold scan", g4 == cold)
cache.write_text("{not json", encoding="utf-8")
g5, _, _, _ = gold_of(cache=cache)
ok("a corrupt cache resets to a cold scan", g5 == cold)
saved = ema._CHUNK
try:
    ema._CHUNK = 97   # pairs and lines split across many chunks
    small, _, _, _ = gold_of(cache=None)
finally:
    ema._CHUNK = saved
ok("a tiny chunk size gives the same gold", small == cold)

# main() end to end on the temporary folders
out = io.StringIO()
with contextlib.redirect_stdout(out):
    rc = ema.main([str(MEM), "--project-dir", str(PROJ), "--archive-dir", str(ARCH), "--legacy-memory-dir", str(OLD),
                   "--as-of", "2026-12-01", "--timezone", "UTC"])
text = out.getvalue()
ok("main: synthetic strict contracts still pass", "SYNTHETIC STRICT CONTRACT: 13/13 PASS" in text)
ok("main: gold line counts the memories", "EXACT-CREATE TRANSCRIPT GOLD: %d memories" % len(cold) in text)
ok("main: evidence line printed", "  evidence: create=" in text)
ok("main: data-gated with this little gold (exit 1)", rc == 1 and "VERDICT: DATA-GATED" in text)

now = os.stat(str(LIVE_CACHE)) if os.path.exists(str(LIVE_CACHE)) else None
ok("the live scan cache was not touched", (now is None and LIVE_CACHE_STAT is None) or
   (now is not None and LIVE_CACHE_STAT is not None and now.st_mtime_ns == LIVE_CACHE_STAT.st_mtime_ns))
if "-v" in sys.argv[1:]:   # show main's gold lines
    print(text[text.find("EXACT-CREATE"):].split("\n\n")[0])
shutil.rmtree(str(WORK), ignore_errors=True)
print("%d/%d passed" % (sum(res), len(res)))
sys.exit(0 if all(res) else 1)
