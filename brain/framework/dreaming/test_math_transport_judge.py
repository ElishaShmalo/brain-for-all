#!/usr/bin/env python3
"""test_math_transport_judge.py - the judge records a verdict only from a good answer, once per memory version.

Runs on a scratch memory folder, a scratch store and a fake claude (CLAUDE_BIN); nothing real is launched or read.
"""
import importlib
import json
import os
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="mtjudge_")
MEM = os.path.join(TMP, "memory")
os.makedirs(MEM)
STORE = os.path.join(TMP, "store.sqlite3")
COUNT = os.path.join(TMP, "launches.txt")
MODE = os.path.join(TMP, "mode.txt")

FAKE = r'''#!/usr/bin/env python3
import json, os, re, sys
count, mode = sys.argv[0] + ".count", open(%r).read().strip()
open(%r, "a").write("x\n")
model = sys.argv[sys.argv.index("--model") + 1]
text = sys.stdin.read()
notes = re.findall(r"^## (M\d\d)\ndescription: (.*)$", text, re.M)
if mode == "limit":
    print(json.dumps({"type": "result", "is_error": True, "result": "You've hit your weekly limit", "total_cost_usd": 0,
                      "modelUsage": {}}))
    sys.exit(1)
if mode == "garbage":
    print(json.dumps({"type": "result", "is_error": False, "result": "All done, nothing to add.",
                      "modelUsage": {model: {}}}))
    sys.exit(0)
used = "claude-opus-5-5" if mode == "wrong_model" else model
arr = [{"note": n, "card": "THEOREM" in d, "why": "fake"} for n, d in notes]
print(json.dumps({"type": "result", "is_error": False, "result": json.dumps(arr), "total_cost_usd": 0.001,
                  "duration_ms": 5, "modelUsage": {used: {}}}))
''' % (MODE, COUNT)


def mem(slug, desc, extra=""):
    open(os.path.join(MEM, slug + ".md"), "w", encoding="utf-8").write(
        "---\nname: %s\ndescription: %s\nmetadata:\n  type: project\n%s---\n\nbody of %s\n" % (slug, desc, extra, slug))


def launches():
    try:
        return len(open(COUNT).read().splitlines())
    except OSError:
        return 0


def main():
    fake = os.path.join(TMP, "claude")
    open(fake, "w").write(FAKE)
    os.chmod(fake, 0o755)
    open(MODE, "w").write("ok")
    db = sqlite3.connect(STORE)
    db.execute("create table claim_provenance (claim_id text, source_ref text, source_kind text)")
    db.execute("create table nodes (kind text, metadata_json text)")
    db.execute("insert into claim_provenance values ('c1', 'memory:in_store', 'memory')")
    db.commit()
    db.close()
    os.environ.update(BRAIN_MEMORY_DIR=MEM, CLAUDE_BIN=fake, MATH_TRANSPORT_JUDGE_MODEL="claude-haiku-5-5",
                      MATH_TRANSPORT_JUDGE_LEDGER=os.path.join(TMP, "ledger.jsonl"),
                      MATH_TRANSPORT_JUDGE_DIR=os.path.join(TMP, "judge"),
                      MATH_TRANSPORT_JUDGE_FLAG=os.path.join(TMP, "MATH_TRANSPORT_JUDGE_ON"))
    sys.path.insert(0, HERE)
    import math_transport_judge as J
    J = importlib.reload(J)
    assert J.mt.MEM == MEM, J.mt.MEM
    assert J.FLAG.startswith(TMP), J.FLAG

    mem("result_a", "THEOREM: a bound holds")
    mem("lesson_b", "a tool lesson")
    mem("in_store", "THEOREM: already carried")
    mem("old_c", "THEOREM: replaced", "superseded_by: result_a\n")
    mem("compaction_claude_x_20261208T000000", "THEOREM-looking anchor")
    mem("MEMORY", "the index")

    # off without the flag: no launch; on with it
    assert J.run(store=STORE) == 0 and launches() == 0

    # candidates: only the two live, not carried, not overtaken memories
    c = sorted(s for s, _h, _t in J.candidates(STORE))
    assert c == ["lesson_b", "result_a"], c

    assert J.run(store=STORE, force=True) == 0
    assert launches() == 1, launches()
    lat = J.latest()
    assert lat["result_a"]["card"] is True and lat["lesson_b"]["card"] is False, lat

    # nothing new: no launch
    assert J.run(store=STORE, force=True) == 0 and launches() == 1
    # a changed memory is judged again, alone
    mem("lesson_b", "THEOREM: now a result")
    assert [s for s, _h, _t in J.candidates(STORE)] == ["lesson_b"]
    assert J.run(store=STORE, force=True) == 0 and launches() == 2
    assert J.latest()["lesson_b"]["card"] is True

    # refusals record nothing and leave the memory pending
    for mode, rc in (("limit", 3), ("garbage", 1), ("wrong_model", 1)):
        open(MODE, "w").write(mode)
        mem("new_" + mode, "THEOREM: %s" % mode)
        before = len(J.latest())
        got = J.run(store=STORE, force=True)
        assert got == rc, (mode, got)
        assert len(J.latest()) == before, mode
        assert "new_" + mode in [s for s, _h, _t in J.candidates(STORE)], mode
    open(MODE, "w").write("ok")

    # batching: three pending, batches of 2 -> two launches; --max caps the run
    n0 = launches()
    assert J.run(store=STORE, force=True, batch_n=2, max_n=0) == 0
    assert launches() == n0 + 2, launches() - n0
    assert all(J.latest()["new_" + m]["card"] for m in ("limit", "garbage", "wrong_model"))

    # --slugs judges a named memory even when it is in the store
    n0 = launches()
    assert J.run(store=STORE, force=True, slugs=["in_store"]) == 0 and launches() == n0 + 1
    assert J.latest()["in_store"]["card"] is True

    # one batch row per launch, each with the model used
    batches = [r for r in J._rows() if r.get("kind") == "batch"]
    assert len(batches) == launches(), (len(batches), launches())
    assert all(r["model"] == ["claude-haiku-5-5"] for r in batches if r["result"] == "ok")
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
