"""ghdata_log.py - PostToolUse (Bash) and Stop: every ghdata.py call is logged, uploads and downloads alike.

One row per call in <state>/activity.jsonl (<state> is <brain folder>/local/agents_work/ghdata-agent): time, session, folder, verb (pack, publish, fetch, verify,
status), arguments (anything token-shaped hidden), outcome and the line that shows it. The outcome is read from the
line ghdata.py prints when a verb finished well: ok, or error when that line is missing. A call sent to the
background is logged as "started"; a call that exits non-zero reaches this hook as PostToolUseFailure and is
logged as an error; at the session's next stop, once its output shows it finished (or no ghdata.py
is still running), a second row records how it ended. Never blocks anything.

Silent while the kit is not set up (no site file, or one with a placeholder).
Off: touch <state>/LOG_OFF. Fails open on any error.
"""
import datetime as dt
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.environ.get("GHDATA_STATE") or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))),
                                                       "local", "agents_work", "ghdata-agent")
LOG = os.path.join(STATE, "activity.jsonl")
G = None


def load_common():
    """Imported only once a call concerns ghdata: this hook runs after every Bash call."""
    global G
    sys.path.insert(0, HERE)
    import ghdata_common
    G = ghdata_common
    return G.site() is not None


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def young(p, hours=24):
    try:
        return (dt.datetime.now().astimezone() - dt.datetime.fromisoformat(p["ts"])).total_seconds() < hours * 3600
    except (KeyError, TypeError, ValueError):
        return False


def outcome(verb, text, failed, args=None, cwd=None):
    """ok when ghdata's own closing line is there, or a publish's files show it finished; error when the call exited
    non-zero; unknown when it exited 0 and its output was not seen (redirected or filtered)."""
    if G.DONE[verb].search(text):
        return "ok"
    if verb == "publish" and args is not None and G.published_on_disk(args, cwd):
        return "ok"
    if failed:
        return "error"
    return "unknown"


def telling_line(verb, text):
    m = G.DONE[verb].search(text)
    if m and verb != "status":
        return m.group(0)[:200]
    lines = [l for l in text.splitlines() if l.strip()]
    return (lines[-1] if lines else "")[:200]


def post(d):
    cmd = str((d.get("tool_input") or {}).get("command") or "")
    found = G.calls(cmd, str(d.get("cwd") or os.getcwd()))
    if not found:
        return
    sess = str(d.get("session_id") or "")
    task = G.background_task(d)
    text = G.response_text(d)
    failed = d.get("hook_event_name") == "PostToolUseFailure"
    for verb, args, cwd in found:
        row = {"ts": now(), "session": sess, "cwd": cwd, "verb": verb, "args": G.clean_args(args)}
        if task:
            row.update(outcome="started", task=task, line="sent to the background")
            G.append(G.pending_path("log", sess), {"session": sess, "task": task, "verb": verb, "args": args[:30],
                                                   "cwd": cwd, "ts": row["ts"]})
        else:
            row.update(outcome=outcome(verb, text, failed, args, cwd), line=telling_line(verb, text))
        G.append(LOG, row)


def stop(d):
    sess = str(d.get("session_id") or "")
    path_p = G.pending_path("log", sess)
    pend = G.jsonl(path_p)
    if not pend:
        return
    keep = []
    running = None
    for p in pend:
        path = G.task_output(sess, p["task"])
        raw = G.read_tail(path) if path else ""
        code = G.exit_code(raw)
        text = G.strip_harness(raw)
        verb = p["verb"]
        if code is None and (path or young(p)):
            # its output file not found (the tasks glob is a guess on Windows) while a ghdata run goes on: kept, and
            # logged as gone only a day later
            if running is None:
                running = G.ghdata_running()
            if running:
                keep.append(p)
                continue
        o = outcome(verb, text, bool(code), p.get("args"), p.get("cwd")) if path else "unknown"
        G.append(LOG, {"ts": now(), "session": sess, "cwd": p.get("cwd"), "verb": verb, "args": G.clean_args(p.get("args") or []),
                       "outcome": o, "task": p["task"], "line": telling_line(verb, text) if text else
                       "the background output file is gone", "started": p.get("ts")})
    G.write_rows(path_p, keep)


def main():
    if os.path.exists(os.path.join(STATE, "LOG_OFF")):
        return
    try:
        d = json.load(sys.stdin)
        if d.get("hook_event_name") == "Stop":
            if os.path.isdir(os.path.join(STATE, "pending", "log")) and load_common():
                stop(d)
        elif d.get("tool_name") == "Bash" and "ghdata.py" in str((d.get("tool_input") or {}).get("command") or ""):
            if load_common() and G.event_of(d) in ("PostToolUse", "PostToolUseFailure"):
                post(d)
    except Exception:
        return


if __name__ == "__main__":
    main()
