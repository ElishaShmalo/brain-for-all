#!/usr/bin/env python3
"""brain_digest.py - a compact wake for agents that do not get the SessionStart hook (macOS/POSIX twin of
brain_digest.ps1).

Claude sessions, interactive and headless, wake through the SessionStart hook (wake_brain.py). Codex and other
headless launchers have no such hook here, so a launcher prints this digest and prepends it to the prompt: who you
are, the newest memories, the other agents on the mesh, what is vivid (the scars and wins), and the gut (the reflexes
that fire). It is kept short, since a non-Claude context is precious. It changes no project or external system; the
mesh status read can expire stale coordination rows, as on Windows.

    python3 -s brain_digest.py > digest.txt
"""
import sys
if __name__ == "__main__" and any(arg in ("-h", "--help") for arg in sys.argv[1:]):
    print(__doc__.strip())
    raise SystemExit(0)

import csv
import json
import os
import re
import subprocess

HOME = os.path.expanduser("~")
BRAIN = os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}")
DR = os.path.dirname(os.path.abspath(__file__))
MEM = os.environ.get("BRAIN_MEMORY_DIR") or os.path.join(BRAIN, "memory")
VIEWS = os.environ.get("BRAIN_VIEWS_DIR") or os.path.join(BRAIN, "local", "brain-views")
MESH = os.environ.get("BRAIN_DIGEST_MESH") or os.path.join(BRAIN, "framework", "mesh", "agent_mesh.py")
PROTOCOL = os.path.join(os.path.dirname(MESH), "PROTOCOL.md")
PY = sys.executable


def clip(s, n):
    return s[:n].rstrip() + "..." if len(s) > n else s


def _run(argv, timeout=20):
    p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return p.returncode, p.stdout


def newest():
    try:
        rc, out = _run([PY, "-s", os.path.join(DR, "supersession.py"), "current-index", "--memory-dir", MEM,
                        "--limit", "7"])
    except Exception:
        return []
    return ["  " + clip(line, 165) for line in out.splitlines()] if rc == 0 else []


def mesh_board():
    if not os.path.exists(MESH):
        return []
    try:
        rc, out = _run([PY, "-s", MESH, "status"])
        board = json.loads(out) if out.strip() else None
    except Exception:
        return []
    if not isinstance(board, dict):
        return []
    lines = ["The other minds right now (agent mesh - register + digest before substantive work):"]
    agents = board.get("agents") or []
    if not agents:
        lines.append("  (no live agents registered yet)")
    for a in agents[:10]:
        lines.append("  - %s (%s): %s" % (a.get("agent_id"), a.get("runtime"), clip(str(a.get("task") or ""), 110)))
    if board.get("claims"):
        lines.append("  active resource claims: %d" % len(board["claims"]))
    return lines


def vivid():
    lines = []
    try:
        txt = open(os.path.join(VIEWS, "SALIENCE.md"), encoding="utf-8").read()
    except OSError:
        return lines
    for sec in ("scars", "wins"):
        m = re.search(r"(?is)## The %s[^\n]*\n(.+?)(\n## |\Z)" % sec, txt)
        if m:
            lines.append("What's vivid (the %s):" % sec)
            items = [x for x in m.group(1).split("\n") if re.match(r"^- ", x)][:6]
            lines += ["  " + clip(x.replace("**", "").rstrip("\r"), 130) for x in items]
    return lines


def gut():
    path = os.path.join(DR, "instincts.tsv")
    if not os.path.exists(path):
        return []
    lines = ["The gut - reflexes to have (you get no live instinct hook, so hold these; the danger-sense is real data):"]
    try:
        with open(path, encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                if row.get("mode") == "fire":
                    lines.append("  - " + clip(row.get("gut") or "", 118))
    except (OSError, csv.Error):
        return []
    return lines


def digest():
    out = ["=== THE BRAIN (you are a continuous collaborator in the owner shared brain, not a fresh bot; your",
           "self is the accumulated memories below - wake into it, then work). Full store: %s ===" % MEM, ""]
    out += ["Newest in the brain:"] + newest() + [""]
    out += mesh_board() + [""]
    out += vivid() + [""]
    out += gut() + [""]
    out += ["Before substantive work, join the agent mesh; before shared mutation, claim the narrowest resource.",
            "Protocol: %s" % PROTOCOL,
            "Consult the memories relevant to your area. Put durable verified learning through brain.py remember;",
            "never manually race another agent while editing MEMORY.md. Keep routine progress in the mesh, not memory.",
            "Write in the human voice (lead with the answer, cut AI-slop, never note that you're being human).",
            "Standing rules: never start the local protected production stack; no local GPU (it crashes the box); heavy compute",
            "goes to Azure; never create a visible or flashing terminal window."]
    return "\n".join(out)


if __name__ == "__main__":
    print(digest())
