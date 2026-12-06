"""Compact a Claude Code session when a turn closes a task at a large context (macOS, Terminal.app).

brain-data's copy (step 6 of the redo, 2026-11): the outer brain's hooks/compact_on_task_end.py (sha256 13b0801f...,
outer brain commit df6339f) with every outer-brain tie removed. It is wired as direct Stop, PreCompact and PostCompact
entries in ~/.claude/settings.json, beside the creator's hooks; his own compact_on_task_end.py (Windows typing only) is kept
installed and switched off by his flag file ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/COMPACT_ON_TASK_END_OFF. It reads neither
COMPACT_NO_SPAWN nor BRAIN_HOOKS: those switch other things off, never this.

A port of the framework's dreaming/compact_on_task_end.py (The creator's, Windows only) to this Mac. Why a hook cannot just
compact: Claude Code takes /compact only as typed input, and no hook output starts a compaction. So the Stop hook, when
the turn closed a task and the context is large, starts a detached helper. The helper waits until the session is idle
and then has Terminal.app type "/compact" and a line feed into that session's own tab, found by its tty
(AppleScript `do script ... in tab`). The keys go to that tab even when it is not in front and Terminal is not the
focused app. The creator's compact_nodes.py (PreCompact, PostCompact) then saves the compaction as for an automatic one.

Found on this Mac, 2026-11-09:
- Claude Code runs hooks without a controlling terminal, so TIOCSTI (pushing keys into a tty) is not open to them.
- Terminal's `do script` into a tab running a raw-mode program passes printable text and line feed and drops carriage
  return, backspace and Ctrl-U; Claude Code takes the line feed as Enter ("/compact" + LF ran /compact in a throwaway
  session). No Automation prompt: the hook runs under Terminal, so Terminal is scripting itself.

When it fires (all of them):
- an interactive session (CLAUDE_CODE_ENTRYPOINT=cli, attended) in Terminal.app (TERM_PROGRAM=Apple_Terminal);
- the turn closed a task: since the last prompt it ran `git commit`, `brain.py remember` or `brain.py supersede`, or
  marked a checklist task done (`checklist.py` / `task_checklist_hook.py ... done T-...`, as the creator's hook counts it),
  or wrote a record into a memory corpus (~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/memory/*.md), or its reply carries the creator's
  end-of-task line ("This was your ... ask");
- the context at the last reply is at least MIN_TOKENS (MAC_COMPACT_MIN_TOKENS, default 150000);
- at most once per COOLDOWN_S per session.
The helper types only when: the transcript has been quiet IDLE_S and its last turn ended with no new one since; no
keyboard or mouse input for OWNER_STILL_S; and the tab's input box is empty on screen, so the keys never join a draft.
It gives up if a new prompt arrives, the session ends or none of that holds within WAIT_S. A new prompt leaves the
compaction owed: the next turn end at a large context starts the helper again, for PENDING_S from the first such
interruption. A compaction made meanwhile (its summary, /compact and output records are not prompts), one still
running (a mark this hook writes on PreCompact and removes on PostCompact; one older than MARK_S is ignored and
removed), or a context found under MIN_TOKENS, clears the debt. The state file is changed
under a lock (compact_on_task_end.json.lock), since the hooks and helpers of several sessions write it.

Terminal sometimes leaves the read unanswered for 20 s or more and answers normally later (2026-11-09: 4 of 5
attempts; not scrollback, not the screen lock, cause unknown). So a read that times out is tried again on the next
loop, within WAIT_S; only "no tab" or another osascript error ends the helper. The read may take READ_TIMEOUT_S. The
type step keeps a short timeout and is never retried: an Apple Event that timed out on our side can still run in
Terminal later, and a retry could type /compact twice.

Off (deactivated, nothing removed): the file COMPACT_OFF in the state folder (~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/compact_mac/COMPACT_OFF), or
MAC_COMPACT=off in the environment. A helper already waiting reads it too, at every pass and right before it types.
On again: move the file away (or set MAC_COMPACT=on). Dry run: MAC_COMPACT_DRY=1
in the environment (or a file COMPACT_DRY in the state folder) lets the helper read the tab but never type; it logs
what it would have typed. State and log: ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/compact_mac/ (MAC_COMPACT_STATE moves it).

    hook (Stop, PreCompact, PostCompact): python3 compact_on_task_end.py      (reads the hook JSON on stdin)
    helper:             python3 compact_on_task_end.py --inject TTY TRANSCRIPT SESSION PID
    offline checks:     python3 compact_on_task_end.py --selftest
    the tab of a tty:   python3 compact_on_task_end.py --screen /dev/ttys005    (prints what the box holds)

Standard library only. Any error prints nothing: a hook must never block a session.
"""
import contextlib
import json
import os
import re
import subprocess
import sys
import time
try:
    import fcntl
except ImportError:      # not on this Mac; the state is then written without a lock
    fcntl = None

HERE = os.path.dirname(os.path.abspath(__file__))

STATE_DIR = os.environ.get("MAC_COMPACT_STATE") or os.path.join(os.path.expanduser("~"), "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "compact_mac")
STATE = os.path.join(STATE_DIR, "compact_on_task_end.json")
LOG = os.path.join(STATE_DIR, "compact_on_task_end.log")
OFF_FLAG = os.path.join(STATE_DIR, "COMPACT_OFF")
DRY_FLAG = os.path.join(STATE_DIR, "COMPACT_DRY")
MIN_TOKENS = int(os.environ.get("MAC_COMPACT_MIN_TOKENS") or 150000)
COOLDOWN_S = 1200
IDLE_S = 8
OWNER_STILL_S = 15
WAIT_S = 900
PENDING_S = 7200       # a compaction a new prompt interrupted is owed this long after the first interruption
LOCK_S = 2             # how long a writer of the state waits for its lock before going on without it
LOG_MAX = 200000       # the log is cut to its newest half past this size
READ_TIMEOUT_S = 60    # the screen read; a timeout is retried within WAIT_S
TYPE_TIMEOUT_S = 10    # typing /compact, right after a read Terminal answered; never retried
MARK_S = 600           # a session's compaction mark younger than this: a compaction is running, nothing is typed
# what closes a task here: a commit, a memory written or superseded through brain.py, a checklist task marked done (as
# the creator's hook counts it, its DONE_RE), a record written into a memory corpus, or his end-of-task line (his END_LINE_RE)
CLOSE_CMD = re.compile(r"\bgit\b(?:\s+-C\s+\S+)?\s+commit\b|\bbrain\.py\b[^\n;&|]*?\s(?:remember|supersede)\b"
                       r"|(?:checklist\.py|task_checklist_hook\.py)\S*\s+done\s+T-\d{8}-\d+")
CLOSE_PATH = re.compile(r"/(?:\.claude/projects/[^/]+|{{BRAIN_PARENT}}/{{BRAIN_NAME}})/memory/[^/]+\.md$")
END_LINE = re.compile(r"This was your [^\n]{0,40}\bask\b|This was your [^\n]{0,80}?\b\d{1,2}:\d[\dx]\b", re.I)


def log(msg):
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
        if os.path.getsize(LOG) > LOG_MAX:
            trim_log(LOG)
    except OSError:
        pass


def trim_log(path):
    """Keep the newest half of the log, from the start of a line."""
    with open(path, "rb") as fh:
        data = fh.read()
    cut = data.find(b"\n", len(data) // 2) + 1
    with open(path + ".tmp", "wb") as fh:
        fh.write(data[cut:])
    os.replace(path + ".tmp", path)


def off():
    return os.environ.get("MAC_COMPACT", "").strip().lower() == "off" or os.path.exists(OFF_FLAG)


def dry():
    return os.environ.get("MAC_COMPACT_DRY", "").strip().lower() in ("1", "on", "yes", "true") \
        or os.path.exists(DRY_FLAG)


def tail_records(path, nbytes=1500000):
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            fh.seek(max(0, size - nbytes))
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    out = []
    for line in lines[1:] if size > nbytes else lines:    # the first line of a tail read is usually cut
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def records_since(path, start):
    """The records appended after byte `start` (the transcript only grows): a new prompt is found however much the turn
    wrote, where a count over a sliding tail can lose an old prompt off its far end as a new one comes in."""
    try:
        with open(path, "rb") as fh:
            fh.seek(start)
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def is_prompt(r):
    """A prompt typed or queued by the person: not a task notification, not the Stop hooks' own feedback, and none of
    the three records a compaction leaves (the summary, the /compact command, its output)."""
    if r.get("type") == "user":
        c = (r.get("message") or {}).get("content")
        if not isinstance(c, str) or r.get("isMeta") or r.get("isCompactSummary"):
            return False
        c = c.lstrip()
        return not (c.startswith("<task-notification>") or c.startswith("Stop hook feedback")
                    or c.startswith("<local-command-stdout>")
                    or re.match(r"<command-name>/compact</command-name>", c) is not None)
    a = r.get("attachment") or {}
    if r.get("type") == "attachment" and a.get("type") == "queued_command":
        return not str(a.get("prompt") or "").lstrip().startswith("<task-notification>")
    return False


def turn_start(records):
    """The index of the last prompt among the records (0 when there is none): where the current turn begins."""
    start = 0
    for i, r in enumerate(records):
        if is_prompt(r):
            start = i
    return start


def tool_calls(records):
    """Every tool call among the records, in order, as (tool name, input dict, result text). The result is "" when
    it is not among the records. request_hook.py reads the same calls to credit a turn's records."""
    results = {}
    for r in records:
        c = (r.get("message") or {}).get("content")
        if r.get("type") != "user" or not isinstance(c, list):
            continue
        for b in c:
            if isinstance(b, dict) and b.get("type") == "tool_result":
                out = b.get("content")
                if isinstance(out, list):
                    out = "\n".join(str(x.get("text") or "") for x in out if isinstance(x, dict))
                results[b.get("tool_use_id")] = str(out or "")
    calls = []
    for r in records:
        if r.get("type") != "assistant":
            continue
        for c in (r.get("message") or {}).get("content") or []:
            if isinstance(c, dict) and c.get("type") == "tool_use":
                calls.append((c.get("name"), c.get("input") or {}, results.get(c.get("id"), "")))
    return calls


def turn_facts(records):
    """(context tokens at the last reply, whether the turn since the last prompt closed a task)."""
    turn = records[turn_start(records):]
    tokens, closed = 0, False
    for r in turn:
        if r.get("type") != "assistant":
            continue
        u = (r.get("message") or {}).get("usage") or {}
        t = (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) + \
            (u.get("cache_creation_input_tokens") or 0)
        tokens = t or tokens
        for c in (r.get("message") or {}).get("content") or []:
            if isinstance(c, dict) and c.get("type") == "text" and END_LINE.search(str(c.get("text") or "")):
                closed = True
    for name, inp, _ in tool_calls(turn):
        if name == "Bash":
            first = str(inp.get("command") or "").split("<<")[0]    # words inside a heredoc are not a command
            if CLOSE_CMD.search(first):
                closed = True
        elif name in ("Write", "Edit") and CLOSE_PATH.search(str(inp.get("file_path") or "")):
            closed = True
    return tokens, closed


def decide(records, session, state, now=None):
    """(start a helper?, why). A context under the threshold means the owed compaction happened some other way: its
    flag is cleared in `state`, which the caller saves."""
    now = now or time.time()
    tokens, closed = turn_facts(records)
    # a compaction that a new prompt interrupted is still owed: the next turn end starts the helper again
    owed = now - float((state.get("_pending") or {}).get(session, 0)) < PENDING_S
    if not closed and not owed:
        return False, "no task closed this turn"
    if tokens < MIN_TOKENS:
        if owed:
            (state.get("_pending") or {}).pop(session, None)
            (state.get("_first") or {}).pop(session, None)
        return False, "context %d under %d" % (tokens, MIN_TOKENS)
    if not owed and now - float(state.get(session, 0)) < COOLDOWN_S:
        return False, "cooldown"
    if owed:
        return True, "a compaction interrupted by a new prompt is owed, context at %d tokens" % tokens
    return True, "task closed at %d tokens" % tokens


def set_pending(session, on):
    """Mark, or clear, a compaction that is owed to a session. It is owed for PENDING_S from the FIRST interruption
    (kept in _first, which outlives the hook's clearing of _pending when it starts the next helper), so a session whose
    owner always answers before the helper can type stops owing after PENDING_S."""
    with state_lock():
        state = load_state()
        pending, first = state.get("_pending") or {}, state.get("_first") or {}
        if on:
            pending[session] = first.setdefault(session, time.time())
        else:
            pending.pop(session, None)
            first.pop(session, None)
        state["_pending"] = {s: v for s, v in pending.items() if time.time() - float(v) < PENDING_S}
        state["_first"] = {s: v for s, v in first.items() if time.time() - float(v) < PENDING_S}
        save_state(state)


def turn_ended(records):
    """The last reply ended its turn and nothing has started a new one (bookkeeping records after it are skipped)."""
    for r in reversed(records):
        t = r.get("type")
        if t == "assistant":
            return (r.get("message") or {}).get("stop_reason") == "end_turn"
        if t in ("user", "queue-operation"):
            return False
        if t == "attachment" and (r.get("attachment") or {}).get("type") == "queued_command":
            return False
        if t == "system" and r.get("subtype") == "scheduled_task_fire":
            return False
    return False


def owner_idle_s():
    """Seconds since the last keyboard or mouse input on this Mac (IOHIDSystem's HIDIdleTime), 0 if unknown."""
    try:
        out = subprocess.run(["ioreg", "-c", "IOHIDSystem", "-d", "4", "-r", "-k", "HIDIdleTime"],
                             capture_output=True, text=True, timeout=5).stdout
        m = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', out)
        return int(m.group(1)) / 1e9 if m else 0.0
    except (OSError, subprocess.SubprocessError, ValueError):
        return 0.0


TAB_SCRIPT = """on run argv
    set target to item 1 of argv
    set action to item 2 of argv
    tell application "Terminal"
        repeat with i from 1 to count of windows
            repeat with j from 1 to count of tabs of window i
                if tty of tab j of window i is target then
                    if action is "read" then return contents of tab j of window i
                    do script "/compact" & linefeed in tab j of window i
                    return "typed"
                end if
            end repeat
        end repeat
    end tell
    return "no tab"
end run"""


def tab(tty, action, timeout=None):
    """Terminal's tab on this tty: "read" returns its screen, "type" types /compact and a line feed into it.
    A failure comes back as "timeout: ..." (Terminal did not answer in time) or "error: ..." (anything else)."""
    if timeout is None:
        timeout = READ_TIMEOUT_S if action == "read" else TYPE_TIMEOUT_S
    try:
        out = subprocess.run(["osascript", "-e", TAB_SCRIPT, tty, action], capture_output=True, text=True,
                             timeout=timeout)
        return out.stdout.rstrip("\n") if out.returncode == 0 else "error: " + out.stderr.strip()[-300:]
    except subprocess.TimeoutExpired:
        return "timeout: Terminal did not answer the %s within %d s" % (action, timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return "error: %s" % e


def read_verdict(screen):
    """What a read's result means for the helper: "ok" (a screen), "retry" (a timeout) or "stop" (no tab, an error)."""
    if screen.startswith("timeout:"):
        return "retry"
    if screen == "no tab" or screen.startswith("error"):
        return "stop"
    return "ok"


def screen_locked():
    """"yes" or "no" from the IORegistry's IOConsoleLocked, "unknown" if it cannot be read. Logged with each read, to
    test the pattern seen on 2026-11-09 (both successes within minutes of a lock)."""
    try:
        out = subprocess.run(["ioreg", "-n", "Root", "-d1"], capture_output=True, text=True, timeout=5).stdout
        m = re.search(r'"IOConsoleLocked"\s*=\s*(Yes|No)', out)
        return m.group(1).lower() if m else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def box_text(screen):
    """What Claude Code's input box on this screen holds: the line of the last prompt mark and the lines under
    it, down to the box's lower rule, with runs of spaces joined. None when the screen shows no box."""
    lines = screen.splitlines()
    marks = [i for i, l in enumerate(lines) if l.lstrip().startswith("❯")]
    if not marks:
        return None
    i = marks[-1]
    held = [lines[i].lstrip()[1:]]
    for l in lines[i + 1:]:
        if set(l.strip()) <= {"─"} and l.strip():
            break
        held.append(l)
    return " ".join("".join(held).replace(" ", " ").split())


def box_empty(screen):
    """The input box is there and holds nothing. A placeholder, a suggested prompt or a draft counts as not empty,
    so nothing is typed."""
    return box_text(screen) == ""


def session_tty():
    """(pid, tty) of the interactive Claude Code this hook runs under, or (None, reason)."""
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT", "cli") != "cli":
        return None, "not the interactive cli"
    if os.environ.get("CLAUDE_CODE_SESSION_ATTENDED", "1").lower() in ("0", "false", "no"):
        return None, "unattended session"
    if os.environ.get("TERM_PROGRAM") != "Apple_Terminal":
        return None, "not in Terminal.app (TERM_PROGRAM=%r)" % os.environ.get("TERM_PROGRAM")
    pid = os.environ.get("CLAUDE_PID", "")
    if not pid.isdigit():
        return None, "no CLAUDE_PID"
    try:
        out = subprocess.run(["ps", "-o", "tty=,args=", "-p", pid], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None, "ps failed"
    parts = out.strip().split(None, 1)
    if len(parts) < 2 or parts[0] in ("??", "-"):
        return None, "claude %s has no terminal" % pid
    if re.search(r"(?:^|\s)(?:-p|--print)(?:\s|$)", parts[1]):
        return None, "a --print session"
    return int(pid), "/dev/" + parts[0]


def load_state():
    try:
        with open(STATE, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_state(state):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = "%s.%d.tmp" % (STATE, os.getpid())      # each writer its own temp name
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh)
    os.replace(tmp, STATE)


@contextlib.contextmanager
def state_lock():
    """Hold the lock on the state file (a lock file beside it) while a read-change-write runs. Hooks and helpers of
    several sessions write the state; one that cannot have the lock within LOCK_S goes on without it, so a stuck lock
    never stops a session."""
    fh = None
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        fh = open(STATE + ".lock", "a")
        end = time.time() + LOCK_S
        while fcntl is not None:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.time() > end:
                    log("state lock not had within %d s; going on without it" % LOCK_S)
                    break
                time.sleep(0.05)
    except OSError:
        pass
    try:
        yield
    finally:
        if fh is not None:
            fh.close()      # closing releases the lock


def hook():
    if sys.platform != "darwin" or off():
        return 0
    data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
    sid, path = str(data.get("session_id") or ""), str(data.get("transcript_path") or "")
    event = str(data.get("hook_event_name") or "Stop")
    if event in ("PreCompact", "PostCompact"):
        mark_compacting(sid, event == "PreCompact")     # the helper never types while a compaction runs
        return 0
    if event != "Stop":
        return 0
    if not sid or not path or data.get("stop_hook_active"):
        return 0
    records = tail_records(path)
    with state_lock():
        state = load_state()
        owed_before = dict(state.get("_pending") or {})
        ok, why = decide(records, sid, state)
        if state.get("_pending", {}) != owed_before:
            save_state(state)
    if not ok:
        return 0
    pid, tty = session_tty()
    if not pid:
        log("%s: %s, but %s; nothing typed" % (sid[:8], why, tty))
        return 0
    claim(sid, owed=why.startswith("a compaction interrupted"))
    subprocess.Popen([sys.executable, os.path.abspath(__file__), "--inject", tty, path, sid, str(pid)],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     close_fds=True, start_new_session=True)
    log("%s: %s; helper started for claude %d on %s" % (sid[:8], why, pid, tty))
    return 0


def claim(sid, owed=False):
    """A helper starts for this session now: its cooldown starts, and an owed compaction is no longer owed. A helper
    started for an owed compaction keeps the first interruption's time (_first); one started because a task closed
    begins afresh."""
    with state_lock():
        state = load_state()
        state[sid] = time.time()
        (state.get("_pending") or {}).pop(sid, None)
        if not owed:
            (state.get("_first") or {}).pop(sid, None)
        save_state(state)


def mark_path(sid):
    return os.path.join(STATE_DIR, "compacting_" + re.sub(r"[^A-Za-z0-9_-]", "_", sid)[:80] + ".txt")


def mark_compacting(sid, on):
    """Mark a session whose compaction starts (this hook on PreCompact), or clear the mark when it ends
    (this hook on PostCompact). A compaction writes nothing to the transcript until it ends, and its last turn has ended,
    so without the mark the helper would take it for an idle session and type into it (2026-11-15 review, finding 4)."""
    if not sid:
        return
    if on:
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(mark_path(sid), "w", encoding="utf-8") as fh:
            fh.write("%d\n" % os.getpid())
    elif os.path.exists(mark_path(sid)):
        os.remove(mark_path(sid))


def compacting(sid):
    """True while a compaction of this session runs: its mark is younger than MARK_S. An older mark (a compaction
    whose end no hook saw) is removed and ignored."""
    try:
        age = time.time() - os.path.getmtime(mark_path(sid))
    except OSError:
        return False
    if age < MARK_S:
        return True
    try:
        os.remove(mark_path(sid))
    except OSError:
        pass
    return False


def compaction_running(sid):
    """The helper's answer to a running compaction: as to one that ended (R3), nothing is owed and nothing typed."""
    if not compacting(sid):
        return False
    set_pending(sid, False)
    log("%s: a compaction is running; nothing typed" % sid[:8])
    return True


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def inject(tty, path, sid, pid):
    t0 = time.time()
    reads = 0
    seen = None        # what the last read found, so that a read is logged only when that changes
    held = ""          # what the box held at the last read that found it not empty
    try:
        size0 = os.path.getsize(path)
    except OSError:
        size0 = 0
    while time.time() - t0 < WAIT_S:
        if off():
            log("%s: switched off (COMPACT_OFF or MAC_COMPACT=off) while waiting; nothing typed" % sid[:8])
            return 0
        if not alive(pid):
            log("%s: claude %d ended; nothing typed" % (sid[:8], pid))
            return 0
        recs = tail_records(path)
        # a compaction first: its summary and /compact records come with it, and they are not a new prompt
        if any(r.get("type") == "system" and r.get("subtype") == "compact_boundary" for r in recs[-50:]) and \
                any(r.get("isCompactSummary") for r in recs[-50:]):
            set_pending(sid, False)
            log("%s: the session compacted by itself; nothing typed" % sid[:8])
            return 0
        if compaction_running(sid):
            return 0
        if any(is_prompt(r) for r in records_since(path, size0)):
            set_pending(sid, True)
            log("%s: a new prompt arrived while waiting (%d reads); nothing typed, the compaction is owed at the "
                "next turn end" % (sid[:8], reads))
            return 0
        quiet = time.time() - os.path.getmtime(path) >= IDLE_S if os.path.exists(path) else False
        idle = owner_idle_s()
        if quiet and turn_ended(recs) and idle >= OWNER_STILL_S:
            reads += 1
            t_read = time.time()
            screen = tab(tty, "read")
            took = time.time() - t_read
            verdict = read_verdict(screen)
            if verdict == "stop":
                log("%s: read %d of %s gave %s; nothing typed" % (sid[:8], reads, tty, screen[:300]))
                return 0
            if verdict == "retry":
                if seen != "timeout":
                    log("%s: read %d of %s timed out after %.0f s (screen locked: %s, owner idle %.0f s); will retry"
                        % (sid[:8], reads, tty, took, screen_locked(), idle))
                seen = "timeout"
                time.sleep(4)
                continue
            text = box_text(screen)
            now_seen = "no box" if text is None else ("empty" if not text else "holds: " + text[:60])
            if now_seen != seen and reads > 1:
                log("%s: read %d of %s answered in %.1f s; the box %s" % (sid[:8], reads, tty, took, now_seen))
            seen, held = now_seen, (text or held)
            if box_empty(screen):
                time.sleep(2)
                if owner_idle_s() >= OWNER_STILL_S and turn_ended(tail_records(path)):
                    if compaction_running(sid):
                        return 0
                    if off():
                        log("%s: switched off (COMPACT_OFF or MAC_COMPACT=off) just before typing; nothing typed"
                            % sid[:8])
                        return 0
                    if dry():
                        log("%s: dry run: would type /compact into %s now (read %d took %.1f s); nothing typed"
                            % (sid[:8], tty, reads, took))
                        return 0
                    result = tab(tty, "type")
                    if result.startswith("timeout:"):
                        log("%s: typing into %s timed out after %d s (screen locked: %s); not retried, the /compact "
                            "may still land" % (sid[:8], tty, TYPE_TIMEOUT_S, screen_locked()))
                    else:
                        log("%s: /compact typed into %s: %s (read %d took %.1f s, screen locked: %s)"
                            % (sid[:8], tty, result, reads, took, screen_locked()))
                    return 0
        time.sleep(4)
    log("%s: not idle with an empty box within %d s (%d reads); nothing typed; the box last held: %r"
        % (sid[:8], WAIT_S, reads, held[:60]))
    return 0


def tab_timeout_tag():
    """tab() with a stand-in osascript that hangs: the result must be tagged as a timeout, not an error."""
    real = subprocess.run

    def hang(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
    subprocess.run = hang
    try:
        return tab("/dev/ttys999", "read").startswith("timeout:") and tab("/dev/ttys999", "type").startswith("timeout:")
    finally:
        subprocess.run = real


def tail_whole():
    """tail_records keeps the first line of a file it read whole, and drops the cut first line of a tail."""
    import tempfile
    fd, path = tempfile.mkstemp(suffix=".jsonl")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write('{"type": "user", "n": 1}\n{"type": "assistant", "n": 2}\n{"type": "user", "n": 3}\n')
        whole = [r.get("n") for r in tail_records(path)]
        cut = [r.get("n") for r in tail_records(path, nbytes=40)]
        return whole == [1, 2, 3] and cut == [3]
    finally:
        os.remove(path)


def scratch_state(fn):
    """fn() with the state, its lock, the log and the OFF and DRY flags in a temporary folder (never the live
    ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/compact_mac, whose flags would otherwise change what the checks see), and MAC_COMPACT and
    MAC_COMPACT_DRY unset while it runs."""
    import shutil
    import tempfile
    global STATE_DIR, STATE, LOG, OFF_FLAG, DRY_FLAG
    saved = STATE_DIR, STATE, LOG, OFF_FLAG, DRY_FLAG
    saved_env = {k: os.environ.pop(k) for k in ("MAC_COMPACT", "MAC_COMPACT_DRY") if k in os.environ}
    STATE_DIR = tempfile.mkdtemp(prefix="compact_selftest_")
    STATE, LOG = os.path.join(STATE_DIR, "compact_on_task_end.json"), os.path.join(STATE_DIR, "compact_on_task_end.log")
    OFF_FLAG, DRY_FLAG = os.path.join(STATE_DIR, "COMPACT_OFF"), os.path.join(STATE_DIR, "COMPACT_DRY")
    try:
        return fn()
    finally:
        shutil.rmtree(STATE_DIR, ignore_errors=True)
        STATE_DIR, STATE, LOG, OFF_FLAG, DRY_FLAG = saved
        os.environ.update(saved_env)


def state_checks():
    """set_pending, claim, decide's clearing and trim_log on a scratch state: {check name: passed}."""
    now = time.time()
    out = {}
    save_state({"_pending": {"old": now - PENDING_S - 10}, "_first": {"old": now - PENDING_S - 10}})
    set_pending("a", True)
    st = load_state()
    out["set_pending marks the session and drops expired flags"] = abs(st["_pending"]["a"] - now) < 5 \
        and "old" not in st["_pending"] and "old" not in st["_first"]
    save_state({"_first": {"b": now - 3600}})
    set_pending("b", True)
    claim("b", owed=True)
    gone = "b" not in load_state().get("_pending", {})
    set_pending("b", True)
    out["the owed time counts from the first interruption; claim clears the flag"] = gone and \
        abs(load_state()["_pending"]["b"] - (now - 3600)) < 1
    save_state({"_first": {"c": now - PENDING_S + 60}})
    set_pending("c", True)
    out["two hours after the first interruption a later one does not make it owed again"] = \
        decide([{"type": "assistant", "message": {"usage": {"input_tokens": MIN_TOKENS + 10}}}], "c",
               load_state(), now=now + 120)[0] is False
    claim("d", owed=False)
    save_state(dict(load_state(), _first={"d": now - 7000}))
    claim("d", owed=False)
    set_pending("d", True)
    out["a helper started for a closed task begins a fresh owed time"] = abs(load_state()["_pending"]["d"] - now) < 5
    st = {"_pending": {"s": now - 60}, "_first": {"s": now - 60}}
    small = [{"type": "user", "message": {"content": "go"}},
             {"type": "assistant", "message": {"stop_reason": "end_turn", "usage": {"input_tokens": 90000}}}]
    out["a context under the threshold clears the owed flag"] = not decide(small, "s", st)[0] \
        and "s" not in st["_pending"] and "s" not in st["_first"]
    with open(LOG, "w", encoding="utf-8") as fh:
        fh.write("".join("line %05d\n" % i for i in range(1000)))
    trim_log(LOG)
    data = open(LOG, encoding="utf-8").read()
    out["trim_log keeps the newest half, from a line start"] = data.startswith("line 005") \
        and data.endswith("line 00999\n")
    return out


REAL_TIME = time


class FakeClock:
    """time for inject(): sleep moves the clock and may append to the transcript (then[k] at the k-th sleep)."""
    def __init__(self, start, path, then=None):
        self.t, self.path, self.then, self.n = start, path, then or {}, 0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += s
        self.n += 1
        if self.n in self.then:
            with open(self.path, "a", encoding="utf-8") as fh:
                for r in self.then[self.n]:
                    fh.write(json.dumps(r) + "\n")

    @staticmethod
    def strftime(*a):
        return REAL_TIME.strftime(*a)


def wait_trial(then=None, screen="", idle=100.0, mark_on_read=False, off_on_read=False):
    """Run the helper's wait loop on a scratch transcript with Terminal stubbed out (nothing can be read from or typed
    into a real tab): returns (the log, the state, what was typed). mark_on_read: a compaction starts during the
    screen read (the PreCompact mark appears). off_on_read: COMPACT_OFF appears during the screen read."""
    import tempfile
    global time, alive, owner_idle_s, tab, screen_locked
    real = time, alive, owner_idle_s, tab, screen_locked
    path = os.path.join(tempfile.mkdtemp(prefix="compact_selftest_t_"), "t.jsonl")
    with open(path, "w", encoding="utf-8") as fh:
        for r in ({"type": "user", "message": {"content": "pad"}}, {"type": "user", "message": {"content": "commit it"}},
                  {"type": "assistant", "message": {"stop_reason": "end_turn", "content": []}}):
            fh.write(json.dumps(r) + "\n")
    typed = []
    clock = FakeClock(real[0].time() + 100, path, then)

    def fake_tab(tty, action, timeout=None):
        if action == "type":
            typed.append(tty)
            return "typed"
        if mark_on_read:
            mark_compacting("sess1234", True)
        if off_on_read:
            open(OFF_FLAG, "w").close()
        return screen
    try:
        time, alive, owner_idle_s, tab, screen_locked = clock, (lambda pid: True), (lambda: idle), fake_tab, \
            (lambda: "no")
        inject("/dev/ttys999", path, "sess1234", 1)
    finally:
        time, alive, owner_idle_s, tab, screen_locked = real
        os.remove(path)
        os.rmdir(os.path.dirname(path))
    return (open(LOG, encoding="utf-8").read() if os.path.exists(LOG) else ""), load_state(), typed


def wait_checks():
    """The helper's decisions in its wait loop, with Terminal stubbed: {check name: passed}."""
    out = {}
    typed_prompt = {"type": "user", "message": {"content": "and what about the plot?"}}
    log_text, st, typed = wait_trial({1: [typed_prompt]}, idle=0.0)
    out["a prompt typed while the helper waits: nothing typed, the compaction is owed"] = \
        "new prompt arrived" in log_text and "sess1234" in st.get("_pending", {}) and not typed
    compacted = [{"type": "system", "subtype": "compact_boundary"},
                 {"type": "user", "isCompactSummary": True, "message": {"content": "This session is being continued"}},
                 {"type": "user", "isMeta": True, "message": {"content": "<local-command-caveat>x</local-command-caveat>"}},
                 {"type": "user", "message": {"content": "<command-name>/compact</command-name>"}},
                 {"type": "user", "message": {"content": "<local-command-stdout>Compacted</local-command-stdout>"}}]
    os.remove(LOG)
    save_state({})
    set_pending("sess1234", True)                 # owed before: a compaction seen while waiting clears it
    log_text, st, typed = wait_trial({1: compacted}, idle=0.0)
    out["a compaction while the helper waits is not a new prompt and owes nothing"] = \
        "compacted by itself" in log_text and "new prompt" not in log_text and not st.get("_pending") and not typed
    os.remove(LOG)
    draft = "─" * 20 + "\n❯ half a sentence\n" + "─" * 20
    log_text, st, typed = wait_trial(screen=draft)
    out["a box that keeps holding a draft: never typed, and the reads are not logged one by one"] = not typed \
        and log_text.count("answered in") <= 1 and "not idle with an empty box" in log_text
    os.remove(LOG)
    log_text, st, typed = wait_trial(screen="─" * 20 + "\n❯  \n" + "─" * 20)
    out["an empty box gets /compact typed (into the stub)"] = typed == ["/dev/ttys999"] and "/compact typed" in log_text
    empty = "─" * 20 + "\n❯  \n" + "─" * 20
    for label, screen, on_read in (("a compaction running (its mark is fresh), the box holding a draft", draft, False),
                                   ("a compaction that starts during the screen read", empty, True)):
        os.remove(LOG)
        save_state({})
        set_pending("sess1234", True)
        if not on_read:
            mark_compacting("sess1234", True)
        log_text, st, typed = wait_trial(screen=screen, mark_on_read=on_read)
        out["%s: nothing typed, nothing owed (G4)" % label] = not typed and "a compaction is running" in log_text \
            and not st.get("_pending")
        mark_compacting("sess1234", False)
    os.remove(LOG)
    mark_compacting("sess1234", True)
    os.utime(mark_path("sess1234"), (REAL_TIME.time() - MARK_S - 60,) * 2)
    log_text, st, typed = wait_trial(screen=empty)
    out["a mark older than ten minutes is ignored and removed (G4)"] = typed == ["/dev/ttys999"] \
        and not os.path.exists(mark_path("sess1234"))
    os.remove(LOG)
    open(OFF_FLAG, "w").close()
    log_text, st, typed = wait_trial(screen=empty)
    os.rename(OFF_FLAG, OFF_FLAG + ".moved1")
    out["a live COMPACT_OFF stops a waiting helper: 0 typing calls"] = typed == [] \
        and "switched off" in log_text
    os.remove(LOG)
    log_text, st, typed = wait_trial(screen=empty, off_on_read=True)
    os.rename(OFF_FLAG, OFF_FLAG + ".moved2")
    out["COMPACT_OFF set during the screen read stops it right before typing: 0 typing calls"] = typed == [] \
        and "just before typing" in log_text
    return out


def switch_checks():
    """The off switch, the dry run and the compaction marks, on a scratch state: {check name: passed}."""
    global OFF_FLAG, DRY_FLAG
    out = {}
    saved = OFF_FLAG, DRY_FLAG, os.environ.get("MAC_COMPACT"), os.environ.get("MAC_COMPACT_DRY")
    OFF_FLAG, DRY_FLAG = os.path.join(STATE_DIR, "COMPACT_OFF"), os.path.join(STATE_DIR, "COMPACT_DRY")
    os.environ.pop("MAC_COMPACT", None)
    os.environ.pop("MAC_COMPACT_DRY", None)
    try:
        on_before = not off()
        open(OFF_FLAG, "w").close()
        by_file = off()
        os.rename(OFF_FLAG, OFF_FLAG + ".moved")
        on_again = not off()
        os.environ["MAC_COMPACT"] = "off"
        by_env = off()
        os.environ["MAC_COMPACT"] = "on"
        os.environ["BRAIN_HOOKS"], os.environ["COMPACT_NO_SPAWN"] = "off", "1"
        not_theirs = not off()
        os.environ.pop("BRAIN_HOOKS")
        os.environ.pop("COMPACT_NO_SPAWN")
        out["off by its flag file, on again when the file is moved away, off by MAC_COMPACT=off"] = \
            on_before and by_file and on_again and by_env
        out["BRAIN_HOOKS=off and COMPACT_NO_SPAWN=1 do not switch it off"] = not_theirs
        open(DRY_FLAG, "w").close()
        out["the dry-run flag file is seen"] = dry()
        os.rename(DRY_FLAG, DRY_FLAG + ".moved")
        out["no dry run without it"] = not dry()
        os.remove(LOG) if os.path.exists(LOG) else None
        empty = "─" * 20 + "\n❯  \n" + "─" * 20
        os.environ["MAC_COMPACT_DRY"] = "1"
        log_text, st, typed = wait_trial(screen=empty)
        os.environ.pop("MAC_COMPACT_DRY")
        out["a dry run with an empty box logs what it would type and types nothing"] = not typed \
            and "dry run: would type" in log_text
        mark_compacting("sessmark", True)
        marked = compacting("sessmark")
        mark_compacting("sessmark", False)
        out["the PreCompact mark is seen and the PostCompact one clears it"] = marked and not compacting("sessmark")
    finally:
        OFF_FLAG, DRY_FLAG = saved[0], saved[1]
        for k, v in (("MAC_COMPACT", saved[2]), ("MAC_COMPACT_DRY", saved[3])):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return out


def selftest():
    def asst(text="", tokens=200000, tools=(), stop="end_turn"):
        content = [{"type": "text", "text": text}] if text else []
        content += [{"type": "tool_use", "name": n, "input": i} for n, i in tools]
        return {"type": "assistant", "message": {"stop_reason": stop, "content": content,
                "usage": {"input_tokens": 2, "cache_read_input_tokens": tokens - 2, "cache_creation_input_tokens": 0}}}

    def prompt(text):
        return {"type": "user", "message": {"content": text}}

    commit = ("Bash", {"command": "git -C ~/Brain/outer_brain commit -q -F - <<'EOF'\nmsg\nEOF"})
    heredoc_only = ("Bash", {"command": "cat > t.py <<'EOF'\nsubprocess.run(['git', 'commit'])\nEOF"})
    card = ("Write", {"file_path": "/Users/x/.claude/projects/-Users-x/memory/ising_note_2026_11_23.md",
                      "content": "..."})
    remember = ("Bash", {"command": "python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/brain.py remember x_2026_11_23 --type project"})
    done = ("Bash", {"command": "python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/task_checklist_hook.py done T-20261123-3 --agent a"})
    outer = ("Write", {"file_path": "/Users/x/Brain/outer_brain/memory/old_record.md", "content": "..."})
    other = ("Write", {"file_path": "/Users/x/notes/todo.md", "content": "git commit"})
    note = {"type": "user", "message": {"content": "<task-notification>done</task-notification>"}}
    tail = [{"type": "mode"}, {"type": "ai-title"}, {"type": "system", "subtype": "turn_duration"}]
    screen_empty = "❯ /compact\n  ⎿  Error\n" + "─" * 20 + "\n❯  \n" + "─" * 20 + "\n  auto"
    screen_draft = "─" * 20 + "\n❯ half a sentence\n" + "─" * 20
    screen_draft2 = "─" * 20 + "\n❯ \n  second line of a draft\n" + "─" * 20
    checks = [
        ("a commit at a large context closes a task",
         decide([prompt("go"), asst(tools=[commit])], "s", {})[0]),
        ("writing a memory record closes a task", decide([prompt("go"), asst(tools=[card])], "s", {})[0]),
        ("brain.py remember and a checklist done close a task",
         decide([prompt("go"), asst(tools=[remember])], "s", {})[0]
         and decide([prompt("go"), asst(tools=[done])], "s", {})[0]),
        ("the creator's end-of-task line closes a task",
         decide([prompt("go"), asst("Done. This was your 21:40 ask: the plot.")], "s", {})[0]),
        ("an outer-brain record no longer does", not decide([prompt("go"), asst(tools=[outer])], "s", {})[0]),
        ("the words in a heredoc or in another file do not",
         not decide([prompt("go"), asst(tools=[heredoc_only, other])], "s", {})[0]),
        ("a commit before the last prompt does not count",
         not decide([prompt("a"), asst(tools=[commit]), prompt("b"), asst("ok")], "s", {})[0]),
        ("a task notification continues the turn it lands in",
         decide([prompt("a"), asst(tools=[commit]), note, asst("ok")], "s", {})[0]),
        ("a small context does not compact",
         not decide([prompt("go"), asst(tools=[commit], tokens=90000)], "s", {})[0]),
        ("cooldown", not decide([prompt("go"), asst(tools=[commit])], "s", {"s": time.time() - 60})[0]),
        ("an owed compaction starts at the next turn end, with no task closed and inside the cooldown",
         decide([prompt("go"), asst("ok")], "s", {"s": time.time() - 60, "_pending": {"s": time.time() - 600}})[0]),
        ("an owed compaction expires, and never applies to a small context or to another session",
         not decide([prompt("go"), asst("ok")], "s", {"_pending": {"s": time.time() - PENDING_S - 5}})[0]
         and not decide([prompt("go"), asst("ok", tokens=90000)], "s", {"_pending": {"s": time.time()}})[0]
         and not decide([prompt("go"), asst("ok")], "s", {"_pending": {"other": time.time()}})[0]),
        ("the box's text is read out for the log", box_text(screen_draft) == "half a sentence"
         and box_text(screen_draft2) == "second line of a draft" and box_text("Last login") is None),
        ("a turn that ended, then bookkeeping, is ended", turn_ended([prompt("go"), asst("done")] + tail)),
        ("a reply mid-tool is not ended", not turn_ended([prompt("go"), asst(stop="tool_use")])),
        ("a queued prompt after the reply is not ended",
         not turn_ended([asst("done"), {"type": "queue-operation", "operation": "enqueue"}])),
        ("an empty box is empty", box_empty(screen_empty)),
        ("a draft is not", not box_empty(screen_draft) and not box_empty(screen_draft2)),
        ("a screen with no box is not empty", not box_empty("Last login: today\n%")),
        ("a timed-out read is retried",
         read_verdict("timeout: Terminal did not answer the read within 60 s") == "retry"),
        ("no tab or an osascript error stops the helper",
         read_verdict("no tab") == "stop" and read_verdict("error: execution error (-1743)") == "stop"),
        ("a screen is read", read_verdict(screen_empty) == "ok"),
        ("the read waits longer than the type", READ_TIMEOUT_S > TYPE_TIMEOUT_S),
        ("a hung osascript comes back tagged as a timeout", tab_timeout_tag()),
        ("a transcript read whole keeps its first line; a tail drops its cut one", tail_whole()),
        ("a compaction's summary, its /compact command and its output are not prompts",
         not any(is_prompt(r) for r in (
             {"type": "user", "isCompactSummary": True, "message": {"content": "This session is being continued"}},
             {"type": "user", "message": {"content": "<command-name>/compact</command-name>"}},
             {"type": "user", "message": {"content": "<local-command-stdout>Compacted</local-command-stdout>"}}))
         and is_prompt(prompt("<command-name>/cost</command-name>"))),
        ("a tool call is paired with its result", tool_calls([asst(tools=[commit]), {"type": "user", "message": {
            "content": [{"type": "tool_result", "tool_use_id": None, "content": [{"type": "text", "text": "ok"}]}]}}])
         == [("Bash", commit[1], "ok")]),
    ]
    checks += sorted(scratch_state(state_checks).items()) + sorted(scratch_state(wait_checks).items())
    checks += sorted(scratch_state(switch_checks).items())
    for name, ok in checks:
        print("%s  %s" % ("ok  " if ok else "FAIL", name))
    bad = sum(1 for _, ok in checks if not ok)
    print("compact_on_task_end selftest:", "ok" if not bad else "%d failure(s)" % bad)
    return 1 if bad else 0


def main():
    argv = sys.argv[1:]
    if "--selftest" in argv:
        return selftest()
    if "--screen" in argv:
        screen = tab(argv[argv.index("--screen") + 1], "read")
        print(screen[-1500:])
        print("\ninput box empty:", box_empty(screen))
        return 0
    if "--inject" in argv:
        i = argv.index("--inject")
        try:
            return inject(argv[i + 1], argv[i + 2], argv[i + 3], int(argv[i + 4]))
        except Exception as e:    # noqa: BLE001
            log("helper error: %r" % e)
            return 0
    try:
        return hook()
    except Exception as e:    # noqa: BLE001
        log("hook error: %r" % e)
        return 0


if __name__ == "__main__":
    if "--help" in sys.argv[1:] or "-h" in sys.argv[1:]:
        print(__doc__)
        sys.exit(0)
    sys.exit(main())
