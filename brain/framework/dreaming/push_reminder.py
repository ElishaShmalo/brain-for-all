#!/usr/bin/env python3
"""push_reminder.py - the silent hook that tells an agent, every 30 minutes, to push its work to the right repo.
(This copy: every three hours; see INTERVAL_S.)

Owner order 2026-09-07 13:5x: "create a new hook where every 20 minutes agents are told to push their work,
actually make it every 30 minutes or before their summary (a silent hook i don't need to see it), and the push
should be to the correct repos to main so that it is uploaded online fully."

Registered on UserPromptSubmit and PreToolUse (Bash/PowerShell) for Claude Code and Codex. On each fire it
checks a per-session state file; when 30 minutes have passed since the session's first event or its last
reminder, it injects one short instruction as hook context - the routing table (which kind of work goes to
which repository, main branch) and the standing push discipline (commit by exact path under a mesh claim,
secret-scan the exact range, rebase on reject, never force, then verify the remote moved). Hook context is
read by the model and never shown to the owner, which is the silence he asked for. A Stop event cannot
carry context without re-prompting the model, so the "before your summary" half rides on the PreToolUse fire:
the instruction says to push before the final report, and a long turn gets the reminder on its next tool call
once the half hour is up. Fail-safe: any error -> silent exit 0.

    python push_reminder.py --selftest
"""
import io
import json
import os
import random
import sys
import time

HOME = os.path.expanduser("~")
DREAMING = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.path.join(DREAMING, "push_reminder_state")
LOG = os.path.join(DREAMING, "push_reminder.log")
# Every three hours (the framework's own interval is 30 minutes).
INTERVAL_S = 3 * 3600
# The routing table is deployment-specific: which repository holds which kind of work. The long form
# lives in a document the deployment names (PUSH_ROUTING_DOC); the short form below is the generic
# shape, and a deployment replaces it wholesale by pointing PUSH_ROUTING_FILE at a text file.
ROUTING_DOC = os.environ.get("PUSH_ROUTING_DOC", os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "PUSH_ROUTING.md"))
ROUTING_FILE = os.environ.get("PUSH_ROUTING_FILE", "")

ROUTING_DEFAULT = """[push-reminder] Three hours have passed: commit the work you wrote, by path, and push each repository to its own remote, main branch.
Discipline: commit only the files you wrote (git add <paths> && git commit -m "..." -- <paths>); scan the range for secrets before the push; never force, never rewrite history; if a push is rejected, stop and tell the user. After pushing, check that the remote moved (git ls-remote). Which repository holds which work: %s (write it there; PUSH_ROUTING_FILE names a text file that replaces this reminder)."""


def _routing_text():
    if ROUTING_FILE:
        try:
            with io.open(ROUTING_FILE, encoding="utf-8", errors="replace") as fh:
                text = fh.read().strip()
            if text:
                # The file is plain text: every % in it is literal ("100%" raised in the formatting below, after the
                # interval was already spent, so no reminder showed at all); only its first %s takes the table path.
                text = text.replace("%", "%%")
                return text.replace("%%s", "%s", 1) if "%%s" in text else text + "\nFull table: %s"
        except OSError:
            pass
    return ROUTING_DEFAULT


ROUTING = _routing_text()


def log(msg):
    try:
        with io.open(LOG, "a", encoding="utf-8") as fh:
            fh.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def decide(payload, now=None, state_dir=None):
    """Return the hook output dict (possibly empty) for one event; pure apart from the state file."""
    now = time.time() if now is None else now
    state_dir = state_dir or STATE_DIR
    event = str(payload.get("hook_event_name") or "")
    if event not in ("UserPromptSubmit", "PreToolUse"):
        return {}
    session = str(payload.get("session_id") or "nosession")
    session = "".join(ch for ch in session if ch.isalnum() or ch in "-_")[:80] or "nosession"
    os.makedirs(state_dir, exist_ok=True)
    path = os.path.join(state_dir, session + ".json")
    st = {}
    try:
        st = json.load(io.open(path, encoding="utf-8"))
    except Exception:
        st = {}
    first = float(st.get("first_seen") or now)
    last = float(st.get("last_fired") or 0.0)
    anchor = last if last else first
    fire = (now - anchor) >= INTERVAL_S
    st.setdefault("first_seen", first)
    if fire:
        st["last_fired"] = now
        st["fires"] = int(st.get("fires") or 0) + 1
    tmp = path + ".%d.tmp" % os.getpid()
    # 2026-09-14: os.replace over a file another session has open raises WinError 5 on Windows, and
    # this hook runs in every concurrent session at once. The bare `except: pass` swallowed that, so
    # the update was LOST (the reminder re-fired on state it never managed to write) and the tmp was
    # orphaned - 364 of them in seven days, the oldest a week old. The sharing violation is transient,
    # so retry briefly; the tmp is removed either way.
    try:
        with io.open(tmp, "w", encoding="utf-8") as fh:
            json.dump(st, fh)
        for _attempt in range(5):
            try:
                os.replace(tmp, path)
                break
            except OSError:
                if _attempt == 4:
                    raise
                time.sleep(0.05)
    except Exception:
        pass
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
    # Nothing else removes a session's file, so the folder grew by one per session for good. Now and then
    # (one call in a hundred) remove other sessions' files that have not been written for seven days.
    if random.random() < 0.01:
        try:
            for name in os.listdir(state_dir):
                p = os.path.join(state_dir, name)
                if (name.endswith(".json") and name != session + ".json"
                        and now - os.path.getmtime(p) > 7 * 86400):
                    os.remove(p)
        except Exception:
            pass
    if not fire:
        return {}
    text = _once(str(payload.get("session_id") or ""), ROUTING % ROUTING_DOC)
    log("fire session=%s event=%s n=%s chars=%d" % (session, event, st.get("fires"), len(text)))
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}


REPEAT_NOTE = ("  (the routing table, the cost rules and the push discipline reached this context already and are"
               " unchanged; full table: %s)")


def _once(sess, full):
    """The push line goes every half hour; the routing paragraph only once per context - again after a compaction
    or three hours (4 Nov 2026: 3,125 chars a fire on the first deployment, 87 pct of it a repeat to the same
    session). The line that always goes is the routing text's own first line, so a deployment's own routing file
    keeps working. No session id, or any failure, sends the whole text as before."""
    if not sess:
        return full
    try:
        sys.path.insert(0, DREAMING)
        from once_per_context import filter_lines
        lines = full.split("\n")
        lead = lines[0]
        out, whole, _at = filter_lines(sess, "push_reminder", lines, keep=lambda l: l == lead)
        if whole:
            return full
        body = [l for l in out if l != lead]
        return "\n".join([lead] + body + ([] if body else [REPEAT_NOTE % ROUTING_DOC]))
    except Exception:
        return full


def selftest():
    import tempfile
    d = tempfile.mkdtemp(prefix="push_reminder_")
    sys.path.insert(0, DREAMING)
    import once_per_context  # its marker goes to the temp folder too, not the live state
    once_per_context.STATE = os.path.join(d, "once_per_context.json")
    t0 = 1_000_000.0
    p = {"hook_event_name": "UserPromptSubmit", "session_id": "selftest-1"}
    assert decide(p, now=t0, state_dir=d) == {}, "no fire on the first event"
    assert decide(p, now=t0 + INTERVAL_S - 60, state_dir=d) == {}, "no fire just before the interval"
    out = decide(p, now=t0 + INTERVAL_S + 60, state_dir=d)
    assert "additionalContext" in out.get("hookSpecificOutput", {}), "fires after the interval"
    assert decide(p, now=t0 + INTERVAL_S + 120, state_dir=d) == {}, "silent again right after a fire"
    out2 = decide({"hook_event_name": "PreToolUse", "session_id": "selftest-1"}, now=t0 + 2 * INTERVAL_S + 120, state_dir=d)
    assert out2.get("hookSpecificOutput", {}).get("hookEventName") == "PreToolUse", "fires again after another interval"
    assert decide({"hook_event_name": "Stop", "session_id": "selftest-1"}, now=t0 + 5 * INTERVAL_S, state_dir=d) == {}, "never on Stop"
    print("selftest ok: silent for %d min, one fire per interval on UserPromptSubmit/PreToolUse, never on Stop" % (INTERVAL_S // 60))


def main():
    if "--selftest" in sys.argv:
        selftest()
        return 0
    try:
        raw = sys.stdin.read(512 * 1024)
        payload = json.loads(raw) if raw.strip() else {}
        out = decide(payload)
        if out:
            sys.stdout.write(json.dumps(out, ensure_ascii=False))
    except Exception as exc:  # fail-safe: never block a session
        log("error: %r" % (exc,))
    return 0


if __name__ == "__main__":
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print("usage: push_reminder.py   (hook: reads the event JSON on stdin; help is inert)")
        raise SystemExit(0)
    sys.exit(main())
