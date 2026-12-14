"""math_subagent_start.py - a starting subagent gets the math store's cards chosen for its task (9 Dec 2026, the owner's
ruling on crawl line 1: "build it").

math_subagent_adapter.py decides at PreToolUse, as before, which cards a child's task gets; under the start route it
leaves them in its stash instead of appending them to the task, because a PreToolUse hook that changes an Agent call's
input gets the call refused in auto mode. This SubagentStart hook takes the starting child's entry
(math_subagent_adapter.stash_take) and returns it as additionalContext, which Claude Code adds to the child's context
before its first prompt and which changes no call. It writes one receipt row per entry that came from a ledger row
(source "start": the child's agent id, how it was matched to its call, whether a block went with it), so
math_subagent_receipt.py can say whether the child that took an entry was the one its call launched.

Runs only while MATH_SUBAGENT_ADAPTER_ON sits beside this file (the adapter's switch) and the adapter's route is
"start"; honours the brain switch (/dont). Fail-safe silent on any error.

    python math_subagent_start.py      SubagentStart hook: stdin is the event
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
FLAG = os.environ.get("MATH_SUBAGENT_ADAPTER_FLAG") or os.path.join(HERE, "MATH_SUBAGENT_ADAPTER_ON")


def answer(data, stash=None, receipts=None, wait_s=None):
    """The hook's JSON answer (a dict) or None."""
    import math_subagent_adapter as msa
    if msa.ROUTE != "start" or msa.MODE not in ("shadow", "serve"):
        return None
    session = str(data.get("session_id") or "")
    agent = str(data.get("agent_id") or "")
    if not session or not agent:
        return None
    entry, how = msa.stash_take(session, agent, str(data.get("agent_type") or ""), stash,
                                msa.START_WAIT_S if wait_s is None else wait_s)
    if not entry:
        return None
    context = str(entry.get("context") or "")
    if entry.get("delivery"):
        msa.append_line({"t": round(time.time(), 1), "source": "start", "delivery": entry["delivery"],
                         "tool_use_id": str(entry.get("tool_use_id") or "")[:64], "start_agent": agent[:40],
                         "start_pairing": how, "start_served": bool(context)}, receipts or msa.RECEIPTS)
    if not context:
        return None
    return {"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": context}}


def main():
    if not os.path.exists(FLAG):
        return 0
    try:
        import brain_switch
        brain_switch.gate()             # reads stdin and puts it back; exits here when this session is offline
    except SystemExit:
        raise
    except Exception:
        pass
    try:
        buf = getattr(sys.stdin, "buffer", None)
        raw = buf.read().decode("utf-8", "replace") if buf is not None else sys.stdin.read()
        data = json.loads(raw[raw.find("{"):]) if "{" in raw else {}
    except Exception:
        return 0
    try:
        out = answer(data if isinstance(data, dict) else {})
    except Exception:
        return 0
    if out:
        sys.stdout.write(json.dumps(out))
    return 0


if __name__ == "__main__":
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print(__doc__)
        raise SystemExit(0)
    sys.exit(main())
