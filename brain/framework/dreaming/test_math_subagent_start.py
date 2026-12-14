"""test_math_subagent_start.py - the start route: the adapter leaves each Agent call's cards in its stash and prints
nothing, and math_subagent_start.py hands them to the child that starts (9 Dec 2026, crawl line 1).

    python test_math_subagent_start.py

 P1-P3  the adapter: a served call answers nothing and leaves its frame and block; every other Agent call (held, not
        answered, a short task, no prompt) leaves an empty entry; a Bash call leaves none
 T1-T7  taking: one entry is taken whole and gone after; two children with their maps each take their own in either
        order; with the other child's map in, the free entry is the sole one; with no map the oldest is taken after the
        wait; the type filter; a stale entry; a second take of one entry finds nothing
 H1-H3  the hook: it answers with the entry's context and writes the start receipt row; a held entry writes the row and
        answers nothing; without the switch file it prints nothing
 R1-R4  receipts: PostToolUse writes the map and leaves harness_applied unknown on a start row; a child's
        SubagentStart context is read back (all stages true), nothing is decided before the child has answered, a
        sibling's block reads as not received; the sweep says whether the child that took the entry is the call's own
 S1-S2  the brain switch, through the three hook scripts run as the harness runs them (HOME a scratch folder): a session
        switched off leaves no ledger row, no entry and no map, and its child is handed nothing; the same calls from a
        session left on serve the card
Every path is in a scratch folder; nothing here touches the live stash, ledger or receipts.
"""
import json
import os
import subprocess
import sys
import tempfile
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="mss_test_")
os.environ.update({
    "MATH_CARD_JUDGE_FLAG": os.path.join(HERE, "no_such_flag_in_tests"),     # never a real judge call
    "MATHBRAIN_SUBAGENT_ROUTE": "start", "MATHBRAIN_SUBAGENT_ADAPTER": "serve", "MATHBRAIN_SUBAGENT_HOLD": "0",
    "MATHBRAIN_SUBAGENT_LEDGER": os.path.join(TMP, "serves.jsonl"),
    "MATHBRAIN_SUBAGENT_RECEIPTS": os.path.join(TMP, "receipts.jsonl"),
    "MATHBRAIN_SUBAGENT_FAULTS": os.path.join(TMP, "faults.jsonl"),
    "MATHBRAIN_SUBAGENT_STASH": os.path.join(TMP, "stash"),
    "MATHBRAIN_SUBAGENT_PROJECTS": os.path.join(TMP, "projects"),
    "MATH_SUBAGENT_ADAPTER_FLAG": os.path.join(TMP, "MATH_SUBAGENT_ADAPTER_ON"),
})
sys.path.insert(0, HERE)
import math_subagent_adapter as msa  # noqa: E402
import math_subagent_receipt as rc  # noqa: E402
import math_subagent_start as mss  # noqa: E402

fails, ran = [], []
TASK = ("What does the Banach fixed point theorem say about a contraction mapping on a complete metric space, and "
        "why is the fixed point unique?")
BLOCK = "[math] Banach fixed point theorem (id: claim_0123456789abcdef0123)\n  a contraction has one fixed point\n"
STASH = os.environ["MATHBRAIN_SUBAGENT_STASH"]


def check(ok, what):
    print(("PASS  " if ok else "FAIL  ") + what)
    ran.append(what)
    if not ok:
        fails.append(what)


def call(tid, prompt=TASK, tool="Agent", atype="general-purpose", session="sess-1"):
    inp = {"description": "d " + tid, "prompt": prompt}
    if atype:
        inp["subagent_type"] = atype
    return {"tool_name": tool, "tool_use_id": tid, "session_id": session, "tool_input": inp}


def entries():
    return sorted(f for f in os.listdir(STASH) if f.startswith("e__")) if os.path.isdir(STASH) else []


def clear():
    shutil.rmtree(STASH, ignore_errors=True)


def rows(path):
    return msa.read_rows(path)


def runner_with(block):
    return lambda task, child, shadow: (block, 0.01, "")


def adapter_tests():
    clear()
    r = msa.decide(call("toolu_a"), runner=runner_with(BLOCK))
    led = rows(msa.LEDGER)
    e = msa._read_json(os.path.join(STASH, entries()[0])) if entries() else {}
    check(r is None and led[-1].get("route") == "start" and led[-1]["injection_requested"]
          and e.get("context") == msa.start_frame(led[-1]["delivery"]) + BLOCK.rstrip()
          and e.get("tool_use_id") == "toolu_a" and e.get("type") == "general-purpose",
          "P1 a served call: no answer, a start-route row, its entry holds the frame and the block")
    clear()
    msa.decide(call("toolu_h"), runner=runner_with(BLOCK), mode="shadow")
    msa.decide(call("toolu_n"), runner=runner_with(""))
    msa.decide(call("toolu_s", prompt="short"), runner=runner_with(BLOCK))
    bad = call("toolu_x")
    bad["tool_input"] = {"description": "no prompt"}
    msa.decide(bad, runner=runner_with(BLOCK))
    ctx = [msa._read_json(os.path.join(STASH, f)).get("context") for f in entries()]
    check(len(ctx) == 4 and all(c == "" for c in ctx),
          "P2 shadow, unanswered, short and promptless calls each leave an empty entry (%d)" % len(ctx))
    clear()
    msa.decide(call("toolu_b", tool="Bash"), runner=runner_with(BLOCK))
    check(entries() == [], "P3 a Bash call leaves no entry")


def put(tid, ctx="ctx " , atype="general-purpose", t=None, session="sess-1"):
    msa.stash_put(session, tid, atype, "del_" + tid, ctx + tid, now=t)


def take(agent, atype="general-purpose", wait=0.3, session="sess-1"):
    return msa.stash_take(session, agent, atype, wait_s=wait)


def take_tests():
    clear()
    put("toolu_1")
    e, how = take("agentA")
    check(e and e["tool_use_id"] == "toolu_1" and how == "sole" and entries() == [],
          "T1 one entry: taken whole (sole) and gone after")
    clear()
    put("toolu_1")
    put("toolu_2")
    msa.map_put("agentA", "toolu_1")
    msa.map_put("agentB", "toolu_2")
    eb, hb = take("agentB")
    ea, ha = take("agentA")
    check(eb["tool_use_id"] == "toolu_2" and ea["tool_use_id"] == "toolu_1" and hb == ha == "mapped",
          "T2 two children with their maps each take their own, the second launched first")
    clear()
    put("toolu_1")
    put("toolu_2")
    msa.map_put("agentB", "toolu_2")
    ea, ha = take("agentA")
    check(ea["tool_use_id"] == "toolu_1" and ha == "sole", "T3 the other child's map in: the free entry is the sole one")
    clear()
    put("toolu_1", t=1000.0 + __import__("time").time())
    put("toolu_2", t=__import__("time").time())
    e, how = take("agentZ", wait=0.2)
    check(e["tool_use_id"] == "toolu_2" and how == "oldest", "T4 no map within the wait: the oldest entry is taken")
    clear()
    put("toolu_e", atype="Explore")
    e1, _ = take("agentG", atype="general-purpose")
    e2, _ = take("agentE", atype="Explore")
    put("toolu_any", atype="")
    e3, _ = take("agentQ", atype="claude")
    check(e1 is None and e2 and e2["tool_use_id"] == "toolu_e" and e3 and e3["tool_use_id"] == "toolu_any",
          "T5 the type filter: another type's entry is left, an entry of no stated type goes to any child")
    clear()
    put("toolu_old", t=__import__("time").time() - msa.STASH_TTL_S - 5)
    e, _ = take("agentS")
    check(e is None, "T6 an entry older than the stash's life is not handed out")
    clear()
    put("toolu_1")
    e1, _ = take("agentA")
    e2, _ = take("agentB")
    check(e1 is not None and e2 is None, "T7 a second take of the one entry finds nothing")


def hook_tests():
    clear()
    open(os.environ["MATH_SUBAGENT_ADAPTER_FLAG"], "w").close()
    msa.stash_put("sess-h", "toolu_h1", "general-purpose", "deliv1", msa.start_frame("deliv1") + BLOCK.rstrip())
    out = mss.answer({"session_id": "sess-h", "agent_id": "agentH", "agent_type": "general-purpose"}, wait_s=0.2)
    rr = [r for r in rows(msa.RECEIPTS) if r.get("source") == "start" and r.get("delivery") == "deliv1"]
    check(out and out["hookSpecificOutput"]["hookEventName"] == "SubagentStart"
          and out["hookSpecificOutput"]["additionalContext"].endswith(BLOCK.rstrip())
          and rr and rr[-1]["start_agent"] == "agentH" and rr[-1]["start_pairing"] == "sole" and rr[-1]["start_served"],
          "H1 the hook answers with the entry's context and writes the start receipt row")
    msa.stash_put("sess-h", "toolu_h2", "general-purpose", "deliv2", "")
    out = mss.answer({"session_id": "sess-h", "agent_id": "agentI", "agent_type": "general-purpose"}, wait_s=0.2)
    rr = [r for r in rows(msa.RECEIPTS) if r.get("delivery") == "deliv2"]
    check(out is None and rr and rr[-1]["start_served"] is False, "H2 a held entry: the row is written, nothing said")
    os.remove(os.environ["MATH_SUBAGENT_ADAPTER_FLAG"])
    msa.stash_put("sess-h", "toolu_h3", "general-purpose", "deliv3", "x")
    p = subprocess.run([sys.executable, "-s", os.path.join(HERE, "math_subagent_start.py")],
                       input=json.dumps({"session_id": "sess-h", "agent_id": "agentJ"}).encode(), capture_output=True,
                       env=dict(os.environ), timeout=30)
    check(p.returncode == 0 and p.stdout == b"" and len(entries()) == 1, "H3 without the switch file nothing is said or taken")


def write_child(parent, agent, tid, ctx_items, answered=True, cite=""):
    d = os.path.join(os.environ["MATHBRAIN_SUBAGENT_PROJECTS"], "proj", parent, "subagents")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "agent-%s.meta.json" % agent), "w") as fh:
        json.dump({"toolUseId": tid}, fh)
    lines = [{"type": "user", "message": {"role": "user", "content": TASK}}]
    if ctx_items is not None:
        lines.append({"type": "attachment", "attachment": {"type": "hook_additional_context", "content": ctx_items,
                                                           "hookName": "SubagentStart"}})
    if answered:
        lines.append({"type": "assistant", "message": {"role": "assistant", "stop_reason": "end_turn",
                                                       "content": [{"type": "text", "text": "done " + cite}]}})
    p = os.path.join(d, "agent-%s.jsonl" % agent)
    with open(p, "w") as fh:
        fh.write("\n".join(json.dumps(x) for x in lines) + "\n")
    os.utime(p, (1, 1))         # settled: old enough to count as finished
    return p


def receipt_tests():
    clear()
    for p in (msa.LEDGER, msa.RECEIPTS):
        if os.path.exists(p):
            os.remove(p)
    msa.decide(call("toolu_r1", session="par-1"), runner=runner_with(BLOCK))
    row = rows(msa.LEDGER)[-1]
    rec = rc.post({"tool_name": "Agent", "tool_use_id": "toolu_r1",
                   "tool_response": {"agentId": "agentR1", "prompt": TASK, "status": "async_launched"}})
    m = msa._maps(STASH)
    check(m.get("agentR1") == "toolu_r1" and rec and rec["harness_applied"] is None,
          "R1 PostToolUse writes the call's map and leaves harness_applied unknown on a start row")
    ctx = msa.start_frame(row["delivery"]) + BLOCK.rstrip()
    ids = row["ids"]
    ev = rc.child_evidence(row, rc.read_child(write_child("par-1", "agentR1", "toolu_r1", [ctx], cite=ids[0])))
    check(ev["frame_seen"] and ev["child_received"] and ev["block_complete"] and ev["block_exact"]
          and ev["exact_basis"] == "full" and ev["cited_in_answer"],
          "R2 the child's SubagentStart context read back: frame, mark, ids, exact block, cited")
    ev0 = rc.child_evidence(row, rc.read_child(write_child("par-1", "agentR1", "toolu_r1", [ctx], answered=False)))
    evx = rc.child_evidence(row, rc.read_child(write_child("par-1", "agentR1", "toolu_r1",
                                                           [msa.start_frame("otherdeliv") + "x"])))
    check(all(v is None for v in ev0.values()) and evx["frame_seen"] and evx["child_received"] is False,
          "R3 nothing decided before the child answers; a sibling's block reads as not received")
    write_child("par-1", "agentR1", "toolu_r1", [ctx])
    msa.append_line({"t": 1, "source": "start", "delivery": row["delivery"], "start_agent": "agentR1",
                     "start_pairing": "mapped", "start_served": True}, msa.RECEIPTS)
    got = rc.sweep(projects=os.environ["MATHBRAIN_SUBAGENT_PROJECTS"])
    ok_right = any(g.get("start_agent_ok") is True for g in got)
    msa.decide(call("toolu_r2", session="par-1"), runner=runner_with(BLOCK))
    row2 = rows(msa.LEDGER)[-1]
    write_child("par-1", "agentR2", "toolu_r2", [msa.start_frame(row2["delivery"]) + BLOCK.rstrip()])
    msa.append_line({"t": 1, "source": "start", "delivery": row2["delivery"], "start_agent": "agentWRONG",
                     "start_pairing": "oldest", "start_served": True}, msa.RECEIPTS)
    got2 = rc.sweep(projects=os.environ["MATHBRAIN_SUBAGENT_PROJECTS"])
    ok_wrong = any(g.get("delivery") == row2["delivery"] and g.get("start_agent_ok") is False for g in got2)
    check(ok_right and ok_wrong, "R4 the sweep: start_agent_ok true for the call's own child, false for another")


def switch_tests():
    home = os.path.join(TMP, "home")
    os.makedirs(home, exist_ok=True)
    standin = os.path.join(TMP, "standin_math.py")
    with open(standin, "w") as fh:
        fh.write("import json, sys\nsys.stdin.read()\nprint(json.dumps({'hookSpecificOutput': {'hookEventName': "
                 "'UserPromptSubmit', 'additionalContext': '[math] a card (id: claim_00112233445566778899)'}}))\n")
    st = os.path.join(TMP, "sw")
    env = dict(os.environ, HOME=home, USERPROFILE=home, MATHBRAIN_SUBAGENT_HOOK=standin,
               MATHBRAIN_SUBAGENT_LEDGER=os.path.join(st, "serves.jsonl"),
               MATHBRAIN_SUBAGENT_RECEIPTS=os.path.join(st, "receipts.jsonl"),
               MATHBRAIN_SUBAGENT_FAULTS=os.path.join(st, "faults.jsonl"), MATHBRAIN_SUBAGENT_STASH=os.path.join(st, "stash"),
               MATH_SUBAGENT_ADAPTER_FLAG=os.path.join(st, "MATH_SUBAGENT_ADAPTER_ON"))
    os.makedirs(st, exist_ok=True)
    open(env["MATH_SUBAGENT_ADAPTER_FLAG"], "w").close()

    def run(script, payload, *extra):
        return subprocess.run([sys.executable, "-s", os.path.join(HERE, script)] + list(extra),
                              input=json.dumps(payload).encode() if payload is not None else b"",
                              capture_output=True, env=env, timeout=60)

    run("brain_switch.py", None, "off", "--session", "sess-off")
    got = {}
    for sess in ("sess-off", "sess-on"):
        tid = "toolu_" + sess.replace("-", "")
        run("math_subagent_adapter.py", call(tid, session=sess))
        run("math_subagent_receipt.py", {"tool_name": "Agent", "tool_use_id": tid, "session_id": sess,
                                         "tool_response": {"agentId": "agent" + sess, "prompt": TASK}})
        out = run("math_subagent_start.py", {"session_id": sess, "agent_id": "agent" + sess,
                                             "agent_type": "general-purpose"})
        rows_ = [r for r in msa.read_rows(env["MATHBRAIN_SUBAGENT_LEDGER"]) if r.get("parent") == sess]
        files = os.listdir(env["MATHBRAIN_SUBAGENT_STASH"]) if os.path.isdir(env["MATHBRAIN_SUBAGENT_STASH"]) else []
        got[sess] = (len(rows_), [f for f in files if sess in f or ("agent" + sess) in f], out.stdout)
    n, left, said = got["sess-off"]
    check(n == 0 and not left and said == b"",
          "S1 a session switched off: no ledger row, no entry or map, nothing handed (%d rows, %s, %d bytes)"
          % (n, left, len(said)))
    n, left, said = got["sess-on"]
    check(n == 1 and b"claim_00112233445566778899" in said,
          "S2 the same calls from a session left on: one row and the card handed over (%d rows, %d bytes)"
          % (n, len(said)))


def main():
    try:
        adapter_tests()
        take_tests()
        hook_tests()
        receipt_tests()
        switch_tests()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print("FAIL" if fails else "PASS", "- %d controls, %d failed" % (len(ran), len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print(__doc__)
        raise SystemExit(0)
    sys.exit(main())
