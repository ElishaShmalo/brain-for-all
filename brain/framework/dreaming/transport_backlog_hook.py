#!/usr/bin/env python3
"""transport_backlog_hook.py - when /remember or /digest starts, say how many card bundles wait in the inbox and give
the one command that lands them all (12 Dec 2026).

The nightly drafter (math_transport_draft.py) leaves its bundles in the inbox. With automatic landing on hold
(MATH_TRANSPORT_LAND_ON absent) they wait there until a session lands a card, and that session's own ingest stops on
them (one new bundle per integrator pass). So the line comes only where a card is about to be written: a prompt that
starts with /remember or /digest (UserPromptSubmit) and the Skill tool called with remember or digest (PreToolUse).
It is never printed at session start: landing stays a step a card-writing session takes, not one every session is
pushed into. Nothing waits: nothing is printed. The count is math_transport_land.waiting's, the one ingest-all and the
drafter's health line use.

Off: the file TRANSPORT_BACKLOG_HOOK_OFF beside this file (TRANSPORT_BACKLOG_HOOK_OFF_FILE names another, for tests).
Wired through hook_dispatch_list.json.
"""
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OFF = os.environ.get("TRANSPORT_BACKLOG_HOOK_OFF_FILE") or os.path.join(HERE, "TRANSPORT_BACKLOG_HOOK_OFF")
SKILLS = ("remember", "digest")
PROMPT_RX = re.compile(r"^\s*(?:<command-name>)?/(?:remember|digest)(?![\w-])")


def wanted(ev):
    name = ev.get("hook_event_name") or ""
    if name == "UserPromptSubmit":
        return bool(PROMPT_RX.match(str(ev.get("prompt") or "")))
    if name == "PreToolUse" and ev.get("tool_name") == "Skill":
        skill = str((ev.get("tool_input") or {}).get("skill") or "")
        return skill.split(":")[-1].lstrip("/") in SKILLS
    return False


def message(now=None):
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import math_transport_land as ml
    c = ml.cfg()
    w = ml.waiting(c)
    if not w:
        return ""
    age = ((now or time.time()) - min(t for _n, _p, t in w)) / 86400.0
    cmd = '"%s" "%s" ingest-all --agent <your mesh id> --push' % (sys.executable,
                                                                  os.path.join(HERE, "math_transport_land.py"))
    claims = ", ".join([c["inbox"], c["bundles"], c["draft_ledger"], c["store"], "git:" + c["bd"]])
    return ("[transport backlog] %d card bundle(s) wait in the inbox, the oldest %.1f days old (the nightly drafter's, "
            "marked unaudited). Your own landing stops while they wait (one bundle per integrator pass). Land them "
            "first with one command, after claiming on the mesh what ingest asserts (%s): %s. It lands each in its own "
            "pass, oldest first; a pass can take ten minutes." % (len(w), age, claims, cmd))


def main():
    if os.path.exists(OFF):
        return 0
    try:
        ev = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return 0
    if not isinstance(ev, dict) or not wanted(ev):
        return 0
    try:
        msg = message()
    except Exception:                    # a hook never stops the prompt or the tool
        return 0
    if msg:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": ev.get("hook_event_name"),
                                                 "additionalContext": msg}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
