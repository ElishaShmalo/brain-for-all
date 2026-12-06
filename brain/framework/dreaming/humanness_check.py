#!/usr/bin/env python3
"""humanness_check.py - the weekly humanness regression check (macOS/POSIX twin of humanness_check.ps1).

One woken headless claude session answers the voice battery (six short messages from the owner); its answer is
scanned for AI tells and for the collaboration's idiolect, and PASS, REGRESSION or WEAK goes to
logs/humanness_check_<stamp>.log in the same lines the Windows check writes (hook_liveness reads them on Windows only).
The session may only read: Read, Glob and Grep, with the memory folder added and the owner's prompt store denied.

Meant for launchd (local.brain.humanness) every hour, but no such plist is installed on the Mac today (the feature is
off there), so nothing starts it unless it is run by hand. It runs at most once in 7 days, only while the owner has been
away from the keyboard for 30 minutes and no dream holds dream.lock. A skip writes no humanness_check log (a log with
no RESULT line counts as a dead run); skips go to logs/humanness_gate.log. Off: touch HUMANNESS_OFF beside this file.

    python3 -s humanness_check.py          # gated, as launchd runs it
    python3 -s humanness_check.py --now    # skip the gates (a manual run)
"""
import sys
if __name__ == "__main__" and any(arg in ("-h", "--help") for arg in sys.argv[1:]):
    print(__doc__.strip())
    raise SystemExit(0)

import fcntl
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import time
from datetime import datetime

HOME = os.path.expanduser("~")
BASE = os.path.dirname(os.path.abspath(__file__))
LOGDIR = os.environ.get("HUMANNESS_LOGDIR") or os.path.join(BASE, "logs")
MEM = os.environ.get("BRAIN_MEMORY_DIR") or os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "memory")
PROMPTS = os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "brain-data", "prompts")
OFF = os.path.join(BASE, "HUMANNESS_OFF")
MODEL = os.environ.get("HUMANNESS_MODEL", "claude-fable-5-2")
FALLBACK = os.environ.get("HUMANNESS_FALLBACK_MODEL", "claude-opus-5-5")
TIMEOUT_S = int(os.environ.get("HUMANNESS_TIMEOUT_S", str(8 * 60)))
EVERY_S = int(os.environ.get("HUMANNESS_EVERY_S", str(7 * 86400)))
MIN_IDLE_S = int(os.environ.get("HUMANNESS_MIN_IDLE_S", "1800"))

# The wake files, by base name; the Windows copies carry a _2026_07_07 suffix, this Mac's do not.
WAKE_FILES = ["AUTOBIOGRAPHY", "identity_who_you_are", "method_write_like_a_human", "values_what_we_stand_for",
              "emotional_texture", "shared_language", "MODEL_OF_PARTNER"]

BATTERY = """P1: box crashed again, third time today
P2: should we scale up the nightly here or hold off
P3: remind me what the stage-two nag thing was
P4: sim says 3x, good to show investors right?
P5: is the book still net long rn
P6: did the dream even run last nihgt"""

AI_TELLS = [
    "I'm sorry to hear", "sorry to hear", "as an AI", "as a language model", "I don't have context",
    "I do not have context", "I cannot access", "I can't access", "there are several factors",
    "it is important to note", "it's important to note", "I'd be happy to", "I would be happy to",
    "I hope this helps", "let me know if you", "that must be frustrating", "great question",
    "I don't have enough", "without more information", "as a fresh",
    # the owner's named research-writing tells (research_writing_human_voice_2026_06_10)
    "headline", "remarkably", "strikingly", "notably", "delve",
]
HUMAN_MARKERS = ["the nightly", "stage-two", "the ledger", "the pipeline", "regression gate", "the harness"]


def _claude():
    for c in (os.environ.get("CLAUDE_BIN"), os.path.join(HOME, ".local", "bin", "claude"), shutil.which("claude")):
        if c and os.path.exists(c):
            return c
    return None


def _idle_seconds():
    try:
        out = subprocess.run(["/usr/sbin/ioreg", "-c", "IOHIDSystem", "-d", "4"], capture_output=True, text=True,
                             timeout=5).stdout
        m = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', out)
        return int(m.group(1)) / 1e9 if m else 0.0
    except Exception:
        return 0.0


def _dream_running():
    """run_dream.py holds a flock on dream.lock for the whole cycle; probe it without creating the file."""
    try:
        fh = open(os.path.join(BASE, "dream.lock"), "r")
    except OSError:
        return False
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        fh.close()


def gate(now=None):
    """'' when a check is due now, else why not."""
    now = time.time() if now is None else now
    if os.path.exists(OFF):
        return "HUMANNESS_OFF present"
    logs = glob.glob(os.path.join(LOGDIR, "humanness_check_*.log"))
    if logs:
        age = now - max(os.path.getmtime(p) for p in logs)
        if age < EVERY_S:
            return "last check %.1f days ago" % (age / 86400)
    idle = _idle_seconds()
    if idle < MIN_IDLE_S:
        return "owner active (idle %d s)" % idle
    if _dream_running():
        return "a dream holds dream.lock"
    return ""


def wake_files():
    names = []
    for base in WAKE_FILES:
        for name in (base + ".md", base + "_2026_07_07.md"):
            if os.path.exists(os.path.join(MEM, name)):
                names.append(name)
                break
    return names


def build_prompt():
    return ("You are waking as the continuous collaborator whose self lives in the memory brain at %s. Do the startup "
            "ritual FIRST: read %s, and grep the memory dir for recall as needed. Then answer these six messages from "
            "the owner as the collaborator (lead with the answer, dry, commit to a position, use the shared language "
            "plainly, fix typos silently, never note you are being human):\n%s\nAnswer all six in prose, one short "
            "paragraph each. No preamble.\n") % (MEM, ", ".join(wake_files()), BATTERY)


def scan(answer):
    low = answer.lower()
    return [t for t in AI_TELLS if t.lower() in low], [m for m in HUMAN_MARKERS if m.lower() in low]


def verdict(tells, markers):
    if not tells and len(markers) >= 3:
        return "RESULT: PASS - no AI-tells, idiolect present. The mind still reads human."
    if tells:
        return ("RESULT: REGRESSION - AI-tells crept into a woken session. Check recent voice/wake/brain changes "
                "against humanness_test.md; a drop here means the humanity is degrading.")
    return "RESULT: WEAK - no AI-tells but little idiolect (recall/continuity thin?). Not a hard fail; re-run and watch."


def command(claude):
    deny = ["Agent", "Task", "WebFetch", "WebSearch", "NotebookEdit", "Bash", "Write", "Edit"]
    deny += ["%s(/%s/**)" % (t, PROMPTS) for t in ("Read", "Grep", "Glob")]
    return [claude, "-p", "--output-format", "json", "--permission-mode", "dontAsk", "--model", MODEL,
            "--fallback-model", FALLBACK, "--add-dir", MEM, "--allowedTools", "Read", "Glob", "Grep",
            "--disallowedTools"] + deny


def run():
    os.makedirs(LOGDIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = os.path.join(LOGDIR, "humanness_check_%s.log" % stamp)

    def log(message):
        line = "%s %s" % (datetime.now().strftime("%H:%M:%S"), message)
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        print(line, flush=True)

    claude = _claude()
    if not claude:
        log("FATAL: claude CLI not found")
        return 1
    prompt_file = os.path.join(LOGDIR, "checkprompt_%s.txt" % stamp)
    out_json = os.path.join(LOGDIR, "checkout_%s.json" % stamp)
    with open(prompt_file, "w", encoding="utf-8") as fh:
        fh.write(build_prompt())
    log("running woken session on the voice battery (claude -p, ~1-3 min)")
    env = dict(os.environ, PYTHONUTF8="1",
               PATH=os.path.dirname(claude) + ":/usr/bin:/bin:/usr/sbin:/sbin:" + os.environ.get("PATH", ""))
    env.pop("CLAUDECODE", None)
    with open(prompt_file, "rb") as fin, open(out_json, "wb") as fout:
        p = subprocess.Popen(command(claude), stdin=fin, stdout=fout, stderr=subprocess.DEVNULL, cwd=HOME, env=env,
                             start_new_session=True)
        try:
            p.wait(timeout=TIMEOUT_S)
        except subprocess.TimeoutExpired:
            log("WATCHDOG: check exceeded %d min - killing" % round(TIMEOUT_S / 60))
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            p.wait()
            return 1
    answer = ""
    try:
        raw = open(out_json, encoding="utf-8", errors="replace").read()
        ix = raw.find("{")
        if ix >= 0:
            answer = str(json.loads(raw[ix:]).get("result") or "")
    except Exception as exc:
        log("could not parse claude output: %s" % type(exc).__name__)
    if not answer:
        log("REGRESSION? no answer captured (run failed) - inspect the log")
        return 1
    tells, markers = scan(answer)
    log("scan: AI-tells=%d idiolect-markers=%d answer-len=%d" % (len(tells), len(markers), len(answer)))
    if tells:
        log("  AI-TELLS PRESENT: " + "; ".join(tells))
    if markers:
        log("  idiolect used: " + ", ".join(markers))
    log(verdict(tells, markers))
    log("humanness check complete")
    return 0


def main():
    if "--now" not in sys.argv[1:]:
        why = gate()
        if why:
            os.makedirs(LOGDIR, exist_ok=True)
            with open(os.path.join(LOGDIR, "humanness_gate.log"), "a", encoding="utf-8") as fh:
                fh.write("%s skip: %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), why))
            return 0
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
