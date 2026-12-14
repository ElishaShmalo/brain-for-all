#!/usr/bin/env python3
"""Checks for transport_backlog_hook.py, in a scratch brain-data with a made-up inbox and integration ledger.

    python3 -s -B test_transport_backlog_hook.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "transport_backlog_hook.py")
TMP = tempfile.mkdtemp(prefix="tbh_")
BD = os.path.join(TMP, "brain", "brain-data")
INBOX = os.path.join(BD, "inbox", "masters-brain")
LEDGER = os.path.join(TMP, "integration_ledger.jsonl")
os.makedirs(INBOX)
ENV = {k: v for k, v in os.environ.items() if not k.startswith(("MATH_TRANSPORT_", "TRANSPORT_BACKLOG_"))}
ENV.update({"BRAIN_DATA_DIR": BD, "MATHBRAIN_STORE": os.path.join(TMP, "pop", "brain.sqlite3"),
            "MATH_TRANSPORT_LAND_INTEGRATION_LEDGER": LEDGER,
            "MATH_TRANSPORT_DRAFT_LEDGER": os.path.join(TMP, "draft.jsonl"),
            "TRANSPORT_BACKLOG_HOOK_OFF_FILE": os.path.join(TMP, "OFF")})
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    print("%s %s%s" % ("PASS" if cond else "FAIL", name, (" - " + detail[:300]) if detail and not cond else ""))


def hook(ev):
    r = subprocess.run([sys.executable, "-s", "-B", HOOK], input=json.dumps(ev), capture_output=True, text=True,
                       env=ENV, timeout=60)
    return r.returncode, r.stdout.strip()


def put(name, age_days=0.0, where=INBOX):
    p = os.path.join(where, name)
    open(p, "w").write("{}")
    t = time.time() - age_days * 86400
    os.utime(p, (t, t))


try:
    rem = {"hook_event_name": "UserPromptSubmit", "prompt": "/remember the toy result"}
    rc, out = hook(rem)
    check("N1 nothing waits: nothing is printed", rc == 0 and out == "", out)
    put("bundle_001_old.json", 9)
    open(LEDGER, "w").write(json.dumps({"draft": "masters-brain/bundle_001_old.json", "status": "ingested"}) + "\n")
    put("bundle_2026-01-01-research-masters-thesis-t-a.json", 4.0)
    put("bundle_2026-01-02-research-masters-thesis-t-b.json", 1.0)
    put("bundle_2026-01-03-x.json.pending", 2.0)
    rc, out = hook(rem)
    ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""
    check("W1 /remember: the count, the oldest's age and the one command", rc == 0
          and "2 card bundle(s) wait in the inbox, the oldest 4.0 days old" in ctx and " ingest-all --agent " in ctx
          and "math_transport_land.py" in ctx, out)
    check("W2 the line names the claims ingest asserts", INBOX in ctx and "git:" + BD in ctx, ctx)
    check("W3 the event name is echoed", out and json.loads(out)["hookSpecificOutput"]["hookEventName"] ==
          "UserPromptSubmit", out)
    rc, out = hook({"hook_event_name": "UserPromptSubmit", "prompt": "  /digest arXiv:2401.00001"})
    check("W4 /digest too", "2 card bundle(s)" in out, out)
    rc, out = hook({"hook_event_name": "PreToolUse", "tool_name": "Skill", "tool_input": {"skill": "digest"}})
    check("W5 the Skill tool with digest", "2 card bundle(s)" in out, out)
    rc, out = hook({"hook_event_name": "PreToolUse", "tool_name": "Skill", "tool_input": {"skill": "brain:remember"}})
    check("W6 a plugin-named remember skill", "2 card bundle(s)" in out, out)
    os.makedirs(os.path.join(INBOX, ".held"))
    put("bundle_2026-01-03-research-masters-thesis-t-c.json", 6.0, os.path.join(INBOX, ".held"))
    rc, out = hook(rem)
    check("W7 a bundle a stopped ingest-all parked still counts", "3 card bundle(s)" in out and "6.0 days" in out, out)
    for name, ev in (("Q1 another prompt", {"hook_event_name": "UserPromptSubmit", "prompt": "please /remember this"}),
                     ("Q2 a prompt starting /remembering", {"hook_event_name": "UserPromptSubmit",
                                                             "prompt": "/remembering"}),
                     ("Q3 another skill", {"hook_event_name": "PreToolUse", "tool_name": "Skill",
                                           "tool_input": {"skill": "dream"}}),
                     ("Q4 another tool", {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                                          "tool_input": {"command": "/remember"}}),
                     ("Q5 session start", {"hook_event_name": "SessionStart", "source": "startup"})):
        rc, out = hook(ev)
        check(name + " prints nothing", rc == 0 and out == "", out)
    open(os.path.join(TMP, "OFF"), "w").write("")
    rc, out = hook(rem)
    check("F1 the off file silences it", rc == 0 and out == "", out)
    os.remove(os.path.join(TMP, "OFF"))
    r = subprocess.run([sys.executable, "-s", "-B", HOOK], input="not json", capture_output=True, text=True, env=ENV)
    check("F2 a bad payload exits 0 quietly", r.returncode == 0 and r.stdout == "", r.stdout + r.stderr)
finally:
    shutil.rmtree(TMP, ignore_errors=True)

bad = [n for n, ok in RESULTS if not ok]
print("%d/%d passed%s" % (len(RESULTS) - len(bad), len(RESULTS), ("; failed: " + ", ".join(bad)) if bad else ""))
sys.exit(1 if bad else 0)
