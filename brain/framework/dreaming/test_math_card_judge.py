#!/usr/bin/env python3
"""Checks for math_card_judge.py (the math hook's cards re-judged by a cheap model, in shadow). A stand-in claude
answers; nothing calls a real model. W1 runs the pointer wrapper (brain-data/hooks/math_sense_fix/mb_pointer.py) over a
stand-in math hook; A1 the subagent adapter's judge_spawn.

    python3 -s -B test_math_card_judge.py
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="mcjudge_")
FLAG = os.path.join(TMP, "FLAG_ON")
A = "claim_" + "1a2b" * 8
B = "claim_" + "3c4d" * 16
BLOCK = ("[math-brain] leads, not verdicts - check each result.\n"
         "- Spectral gap and relaxation time [definition]: the relaxation time is 1/gamma, see claim_99998888.\n"
         "    (%s | definition lead; curated | matched: relaxation, gap)\n"
         "- Crosswalk of open-problem cards [concept]: ...record cards...\n"
         "    (%s | EXCERPT, incomplete; concept lead | matched: cards)\n" % (A, B))
STANDIN = os.path.join(TMP, "claude_standin.py")
io.open(STANDIN, "w").write("""import json, sys
q = sys.stdin.read()
open(%r, "w").write(q)
print(json.dumps({"result": '[{"card": "%s", "keep": true}, {"card": "%s", "keep": false}]',
                  "modelUsage": {"claude-haiku-5-5": {}}, "total_cost_usd": 0.001, "duration_ms": 1234}))
""" % (os.path.join(TMP, "last_question.txt"), A[:14], B[:20]))
os.chmod(STANDIN, 0o755)
CLAUDE = os.path.join(TMP, "claude")
io.open(CLAUDE, "w").write("#!/bin/sh\nexec %s %s \"$@\"\n" % (sys.executable, STANDIN))
os.chmod(CLAUDE, 0o755)

os.environ.update({"MATH_CARD_JUDGE_LEDGER": os.path.join(TMP, "ledger.jsonl"),
                   "MATH_CARD_JUDGE_DIR": os.path.join(TMP, "dir"), "MATH_CARD_JUDGE_FLAG": FLAG,
                   "MATH_CARD_COUSE": os.path.join(TMP, "couse.jsonl"), "CLAUDE_BIN": CLAUDE})
sys.path.insert(0, HERE)
import math_card_judge as j  # noqa: E402

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    print("%s %s%s" % ("PASS" if cond else "FAIL", name, (" - " + detail) if detail and not cond else ""))


def rows():
    return j._rows()


def wait_rows(n, s=20):
    t0 = time.time()
    while time.time() - t0 < s:
        if len(rows()) >= n:
            return True
        time.sleep(0.2)
    return False


check("C1 one id per card, in order, not the id inside a card's text", j.card_ids(BLOCK) == [A, B], str(j.card_ids(BLOCK)))
check("C2 recall's '(id: ...' form is read too", j.card_ids("x (id: %s; claim)\ny (id: %s; claim)" % (A, B)) == [A, B])
k, keep, _ = j.parse('[{"card": "%s", "keep": false}, {"card": "claim_77", "keep": true}]' % A[:14], [A, B], {})
check("P1 a short id maps to the full id; an unknown id is dropped", k == "ok" and keep == {A: False})
check("P2 an answer with no verdicts fails", j.parse("no idea", [A, B], {})[0] == "failed")

check("S0 switch off: nothing spawned", j.spawn("prompt", "s1", "a question about gaps", BLOCK) is False
      and not os.path.exists(os.path.join(TMP, "dir")))
io.open(FLAG, "w").write("on")
check("S1 a probe prompt is not judged", j.spawn("prompt", "s1", "[probe] x", BLOCK) is False)
check("S2 output with no card is not judged", j.spawn("prompt", "s1", "a question", "no cards here") is False)
check("S3 a serve is handed to a detached worker", j.spawn("prompt", "s1", "secret words of the prompt", BLOCK) is True)
ok = wait_rows(1)
r = rows()[-1] if rows() else {}
check("S4 the worker records ids and verdicts", ok and r.get("outcome") == "ok" and r.get("keep") == {A: True, B: False},
      json.dumps(r)[:300])
led = io.open(os.environ["MATH_CARD_JUDGE_LEDGER"]).read()
check("S5 no prompt text in the ledger", "secret words" not in led and r.get("prompt_sha"))
check("S6 the payload is gone", not [f for f in os.listdir(os.path.join(TMP, "dir")) if f.startswith("payload_")])
q = io.open(os.path.join(TMP, "last_question.txt")).read()
check("S7 the model saw the prompt, the cards and the ids to judge", "secret words" in q and A in q and B in q)

# rate limit: RATE_PER_MIN rows in the last minute, the next is skipped without a model call
for _ in range(j.RATE_PER_MIN):
    j._append({"t": round(time.time(), 1), "outcome": "ok", "keep": {}})
p = os.path.join(TMP, "p.json")
io.open(p, "w").write(json.dumps({"t": 1, "source": "prompt", "prompt": "x", "text": BLOCK}))
os.remove(os.path.join(TMP, "last_question.txt"))
j.shadow(p)
check("R1 over the rate, skipped and no model call", rows()[-1].get("outcome") == "skipped_rate"
      and not os.path.exists(os.path.join(TMP, "last_question.txt")))
os.remove(os.environ["MATH_CARD_JUDGE_LEDGER"])

# numbers: a card opened later in the same session counts as opened, kept or not
j._append({"t": 100.0, "served_t": 100.0, "session": "s9", "outcome": "ok", "keep": {A: True, B: False},
           "wall_ms": 3000})
io.open(os.environ["MATH_CARD_COUSE"], "w").write(json.dumps({"t": 150.0, "sid": "s9", "use": [B]}) + "\n" +
                                                  json.dumps({"t": 50.0, "sid": "s9", "use": [A]}) + "\n")
n = j.numbers()
check("N1 an open after the serve counts, one before it does not", n["opened"] == 1 and n["opened_kept"] == 0, str(n))
check("N2 dropped share", n["dropped_share"] == 0.5)
os.remove(os.environ["MATH_CARD_JUDGE_LEDGER"])

# W1: the pointer wrapper passes the hook's output through unchanged and hands it to the judge
hd = os.path.join(TMP, "hisdir")
os.makedirs(hd)
shutil.copy(os.path.join(HERE, "math_card_judge.py"), hd)
his = os.path.join(hd, "math_sense.py")
out_json = json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": BLOCK}})
io.open(his, "w").write("import sys\nsys.stdin.read()\nsys.stdout.write(%r)\n" % out_json)
wrapper = os.path.abspath(os.path.join(HERE, "..", "..", "..", "brain-data", "hooks", "math_sense_fix", "mb_pointer.py"))
ev = json.dumps({"session_id": "s7", "prompt": "what is the relaxation time of the ring", "hook_event_name": "x"})
if not os.path.exists(wrapper):
    wrapper = os.path.join(HERE, "math_sense_fix", "math_sense.py")      # the installed copy
if os.path.exists(wrapper):
    w = subprocess.run([sys.executable, "-s", "-B", wrapper, his], input=ev.encode(), capture_output=True, timeout=60)
    check("W1 the wrapper's output is the hook's, unchanged", w.stdout.decode() == out_json, w.stdout.decode()[:200])
    ok = wait_rows(1)
    r = rows()[-1] if rows() else {}
    check("W2 and the judge recorded it as a prompt serve",
          ok and r.get("source") == "prompt" and r.get("session") == "s7", json.dumps(r)[:200])
    os.remove(FLAG)
    w = subprocess.run([sys.executable, "-s", "-B", wrapper, his], input=ev.encode(), capture_output=True, timeout=60)
    time.sleep(1.5)
    check("W3 switch off: output unchanged, nothing recorded", w.stdout.decode() == out_json and len(rows()) == 1)
else:
    print("SKIP W1-W3: no pointer wrapper here")
    j._append({"t": round(time.time(), 1), "outcome": "placeholder"})
    os.remove(FLAG)

# A1: the adapter's judge_spawn
io.open(FLAG, "w").write("on")
import math_subagent_adapter as msa  # noqa: E402
check("A1 the adapter hands a block to the judge", msa.judge_spawn("p1", "a child task on gaps", BLOCK, "d1") is True)
ok = wait_rows(2)
r = rows()[-1] if rows() else {}
check("A2 recorded as a subagent serve with its delivery", ok and r.get("source") == "subagent" and r.get("ref") == "d1",
      json.dumps(r)[:200])

shutil.rmtree(TMP, ignore_errors=True)
bad = [nm for nm, okk in RESULTS if not okk]
print("%d/%d passed%s" % (len(RESULTS) - len(bad), len(RESULTS), "" if not bad else "; failed: " + ", ".join(bad)))
sys.exit(1 if bad else 0)
