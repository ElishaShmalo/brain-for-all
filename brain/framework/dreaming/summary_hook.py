#!/usr/bin/env python3
"""summary_hook.py - the Stop hook the author asked for on 2026-09-07 13:0x.

Written at the author's request.

On Stop it asks the model for one short summary: what it was told to do in this session (the standing orders, in
the author's words where possible) and what it has done so far, with what is still open. It fires at most ONCE per
stop: the hook input carries stop_hook_active=true when the model is already continuing because of a Stop hook, and
then this script exits silently - that guard is what the waste hook lacked, which is why it re-fired after every
reply. Since 2026-11-24 (The maker) it asks only on every EVERY_N-th stop of a session, counted in one small file per
session under summary_hook_state.d beside this file; EVERY_N = 1 restores the old every-stop behaviour, and since
2026-11-26 (The maker) it is 1 again: every stop.
Fail-safe: any error -> silent exit 0 (a broken counter asks rather than stays silent).

Register (exec form, like the other dreaming hooks):
    Stop -> {"type": "command", "command": "python", "args": ["-s", "~\\{{BRAIN_PARENT}}\\{{BRAIN_NAME}}\\local\\runtime\\dreaming\\summary_hook.py"], "timeout": 20}

    python summary_hook.py --selftest
"""
import json
import os
import re
import sys

EVERY_N = 1   # the maker: every stop again (2026-11-24 to 11-26 it was every fifth stop; 1 = every stop)
COUNT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "summary_hook_state.d")


def main():
    if "--selftest" in sys.argv:
        import tempfile
        d = tempfile.mkdtemp()
        assert decide({"stop_hook_active": True}, d) == ""
        assert "decision" in decide({"stop_hook_active": False}, d)           # no session id: always asks
        got = ["decision" in decide({"session_id": "a"}, d) for _ in range(2 * EVERY_N)]
        want = [(i + 1) % EVERY_N == 0 for i in range(2 * EVERY_N)]
        assert got == want, (got, want)
        assert decide({"session_id": "a", "stop_hook_active": True}, d) == ""  # a continuation is never counted
        assert EVERY_N == 1 or "decision" not in decide({"session_id": "b"}, d)  # sessions count separately
        print("selftest ok: silent when stop_hook_active; one summary request every %d stops per session" % EVERY_N)
        return 0
    try:
        raw = sys.stdin.read()
        inp = json.loads(raw) if raw.strip() else {}
    except Exception:  # noqa: BLE001
        inp = {}
    try:
        out = decide(inp)
    except Exception:  # noqa: BLE001
        out = ""
    if out:
        sys.stdout.write(out)
    return 0


def turn_due(inp, count_dir=COUNT_DIR, every=EVERY_N):
    """Count this session's stops; True on every `every`-th. No session id, or any error -> True (ask)."""
    if every <= 1:
        return True
    try:
        sess = str(inp.get("session_id") or "") if isinstance(inp, dict) else ""
        if not sess:
            return True
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", sess)[:80]
        os.makedirs(count_dir, exist_ok=True)
        path = os.path.join(count_dir, safe + ".n")
        try:
            with open(path) as f:
                n = int(f.read().strip() or 0)
        except (OSError, ValueError):
            n = 0
        n += 1
        tmp = "%s.%d.tmp" % (path, os.getpid())
        with open(tmp, "w") as f:
            f.write(str(n))
        os.replace(tmp, path)
        return n % every == 0
    except Exception:  # noqa: BLE001
        return True


def decide(inp, count_dir=COUNT_DIR):
    if inp.get("stop_hook_active"):
        return ""
    if not turn_due(inp, count_dir):
        return ""
    reason = ("Summary hook (owner order 2026-09-07): before you stop, give a summary in at most eight short lines, "
              "in two parts. WHAT I WAS TOLD TO DO: the orders you received in this session, in the author's own words "
              "where you can, most recent last. WHAT I HAVE DONE SO FAR: what is finished and verified, what is running, "
              "what is still open or blocked and on whom. No process lists, no tool talk. Then stop.")
    return json.dumps({"decision": "block", "reason": reason})


if __name__ == "__main__":
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print((__doc__ or "").strip() or "usage: python " + sys.argv[0])
        raise SystemExit(0)
    raise SystemExit(main())
