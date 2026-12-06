#!/usr/bin/env python3
"""fleet_mac.py - fleet crash recovery on macOS (POSIX twin of register.ps1, launch_one.ps1, relaunch.ps1,
killall.ps1, status.ps1 and autorecover.ps1, with the same registry, locks, logs, guards and exit codes).

    fleet_mac.py register --id ID [--runtime claude|codex] [--title T] [--task T] [--cwd D] [--model M]
                          [--checkpoint C] [--mode interactive|gentle] [--disable | --enable]
    fleet_mac.py launch-one --id ID [--prompt P] [--mode interactive|gentle] [--title T] [--force] [--dry-run]
    fleet_mac.py relaunch [--faithful | --interactive] [--discover [--minutes-back N]] [--only ID,...] [--model M]
                          [--dry-run]
    fleet_mac.py killall [--dry-run] [--keep ID ...]
    fleet_mac.py status
    fleet_mac.py autorecover          # at login (local.brain.fleet.autorecover), only after an unclean shutdown

launch-one refuses in the Windows order, with the Windows exit codes nudge.py reads: disabled in the registry 5
(--force overrides); a live claude/codex process carries the id, or its transcript was written in the last 180 s, 3
(--force only after you have checked those are dead); a launch lock under 10 minutes old, 4 (no bypass; a lock older
than the last boot never blocks). A gentle claude resume runs detached with no window; an interactive or codex resume
opens a Terminal window (a window that does not open is exit 1, with the lock released). relaunch opens a Terminal window for each dead enabled agent, as on Windows, behind a
10-minute pass lock. --interactive here means every claude agent comes back as the pre-filled TUI; nothing presses
Enter for you (the Windows keystroke injection is not ported). killall never touches its own session's ancestors or
a dream.
"""
import sys
if __name__ == "__main__" and any(arg in ("-h", "--help") for arg in sys.argv[1:]):
    print(__doc__.strip())
    raise SystemExit(0)

import argparse
import glob
import json
import os
import re
import signal
import subprocess
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import posix_cim  # noqa: E402

HOME = os.path.expanduser("~")
FLEET = os.environ.get("FLEET_DIR") or os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "fleet")
REG = os.environ.get("FLEET_REGISTRY_DIR") or os.path.join(FLEET, "registry")
LOCKS = os.environ.get("FLEET_LOCKS_DIR") or os.path.join(FLEET, "locks")
PROJROOT = os.environ.get("LAUNCHONE_PROJROOT") or os.path.join(HOME, ".claude", "projects")
CODEX = os.path.join(HOME, ".codex", "sessions")
UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
BANNER = ">>> PRESS ENTER to resume (prompt is pre-filled) <<<"
PRE_LAUNCH = ("RESUMED by the fleet launcher. Your process had stopped; the machine did NOT necessarily crash - FIRST "
              "verify your on-disk state briefly (a job or write may have died mid-run), then continue from where you "
              "left off; end each turn with a concise status. Keep heavy compute OFF this laptop (crashes are GPU/PCIe "
              "load-correlated); use the Azure box. Never spawn a visible or flashing background window. ")
PRE_RELAUNCH = ("CRASH RECOVERY - visible relaunch. The computer crashed and rebooted, killing you mid-task. You are "
                "resumed in a VISIBLE terminal the owner is watching. Continue from where you left off; end each turn "
                "with a concise status. FIRST verify your on-disk state (a job or write may have died mid-run). Keep "
                "heavy compute OFF this laptop (crashes are GPU/PCIe load-correlated); use the Azure box. Never spawn "
                "a visible or flashing background window. ")
CKPT = " WHERE YOU WERE (your last checkpoint - verify on disk before trusting it): "


def _log(name, message, echo=True):
    line = "%s  %s" % (datetime.now().strftime("%H:%M:%S"), message)
    os.makedirs(os.path.dirname(name), exist_ok=True)
    with open(name, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    if echo:
        print(line, flush=True)


def boot_time():
    """Epoch seconds of the last boot (kern.boottime), or None."""
    try:
        out = subprocess.run(["/usr/sbin/sysctl", "-n", "kern.boottime"], capture_output=True, text=True,
                             timeout=5).stdout
        m = re.search(r"sec = (\d+)", out)
        return float(m.group(1)) if m else None
    except Exception:
        return None


def load_entry(sid):
    try:
        with open(os.path.join(REG, sid + ".json"), encoding="utf-8-sig") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def entries():
    out = []
    for path in sorted(glob.glob(os.path.join(REG, "*.json"))):
        try:
            with open(path, encoding="utf-8-sig") as fh:
                e = json.load(fh)
            if isinstance(e, dict) and e.get("id"):
                out.append(e)
        except (OSError, ValueError):
            continue
    return out


def live_commandlines():
    """[(pid, command line)] of live claude/codex processes; LAUNCHONE_TEST_CMDLINES names a 'pid|cmdline' file."""
    test = os.environ.get("LAUNCHONE_TEST_CMDLINES")
    if test and os.path.exists(test):
        rows = []
        for line in open(test, encoding="utf-8"):
            if line.strip():
                pid, _, cmd = line.rstrip("\n").partition("|")
                rows.append((pid.strip(), cmd) if cmd else ("?", line.rstrip("\n")))
        return rows
    return [(p["ProcessId"], p["CommandLine"]) for p in posix_cim.processes({"claude.exe", "codex.exe"})]


def transcripts(sid):
    found = glob.glob(os.path.join(PROJROOT, "*", sid + "*.jsonl"))
    for root, _dirs, files in os.walk(CODEX):
        found += [os.path.join(root, f) for f in files if sid in f and f.endswith(".jsonl")]
    return found


def fresh_transcript(sid, seconds=180):
    now = time.time()
    return next((f for f in transcripts(sid) if now - os.path.getmtime(f) < seconds), None)


def newest_activity_h(sid):
    ages = [(time.time() - os.path.getmtime(f)) / 3600 for f in transcripts(sid)]
    return min(ages) if ages else 1e9


def _sq(text):
    return "'" + text.replace("'", "'\\''") + "'"


def effective_cwd(entry):
    cwd = (entry or {}).get("cwd") or ""
    return cwd if cwd and os.path.isdir(cwd) and "/.claude/" not in cwd + "/" else HOME


def resume_line(sid, runtime, interactive, prompt, model=""):
    margs = "--model %s " % model if model else ""
    if runtime == "claude":
        if interactive:
            return "claude --resume %s %s--dangerously-skip-permissions %s" % (sid, margs, _sq(prompt))
        return "claude --resume %s %s-p %s --dangerously-skip-permissions --verbose" % (sid, margs, _sq(prompt))
    return "codex resume %s --dangerously-bypass-approvals-and-sandbox %s" % (sid, _sq(prompt))


def runner_body(sid, runtime, amode, title, cwd, line, banner=""):
    head = "=== resume %s %s%s ===" % ("CLAUDE" if runtime == "claude" else "CODEX", sid,
                                       " [%s]" % amode if runtime == "claude" else "")
    body = ["#!/bin/zsh", "cd %s || exit 1" % _sq(cwd), "print -n -- %s" % _sq("\033]0;%s\007" % title),
            "print -r -- %s" % _sq(head)]
    if banner:
        body.append("print -r -- %s" % _sq(banner))
    body.append('export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"')
    body.append(line)
    return "\n".join(body) + "\n"


def write_runner(name, body):
    runners = os.path.join(FLEET, "runners")
    os.makedirs(runners, exist_ok=True)
    path = os.path.join(runners, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(body)
    os.chmod(path, 0o755)
    return path


def open_terminal(runner):
    """A new Terminal window running the runner (the Windows Terminal tab of the Windows scripts)."""
    script = 'tell application "Terminal" to do script "exec /bin/zsh %s"' % runner.replace('"', '\\"')
    osascript = os.environ.get("FLEET_OSASCRIPT") or "/usr/bin/osascript"   # a test seam
    return subprocess.run([osascript, "-e", script], capture_output=True, text=True, timeout=30).returncode


def start_hidden(runner):
    log = os.path.join(FLEET, "runners", os.path.basename(runner) + ".log")
    with open(log, "ab") as out:
        subprocess.Popen(["/bin/zsh", runner], stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                         start_new_session=True, cwd=HOME)


def _lock_age_min(path):
    """(age in minutes, holder pid) of a lock written before this boot counts as no lock: (None, pid)."""
    try:
        holder = json.load(open(path, encoding="utf-8-sig"))
        ts = datetime.fromisoformat(str(holder.get("ts"))).timestamp()
    except (OSError, ValueError, TypeError, AttributeError):
        return None, None
    boot = boot_time()
    if boot and ts < boot:
        return None, holder.get("pid")
    return (time.time() - ts) / 60, holder.get("pid")


# ---------------------------------------------------------------- register
def cmd_register(a):
    os.makedirs(REG, exist_ok=True)
    path = os.path.join(REG, a.id + ".json")
    prev = load_entry(a.id) or {}
    pick = lambda new, key: new if new else prev.get(key, "")
    mode = a.mode or prev.get("mode") or "gentle"
    disabled = True if a.disable else False if a.enable else bool(prev.get("disabled", False))
    # runtime and cwd keep what was registered unless passed (a codex agent re-registering only a checkpoint
    # must stay codex in its own folder); a new entry defaults to claude in the home folder
    obj = {"id": a.id, "runtime": a.runtime or prev.get("runtime") or "claude", "title": pick(a.title, "title"),
           "task": pick(a.task, "task"), "cwd": pick(a.cwd, "cwd") or HOME, "model": pick(a.model, "model"), "mode": mode,
           "checkpoint": pick(a.checkpoint, "checkpoint"), "disabled": disabled,
           "updated": datetime.now().strftime("%Y-%m-%dT%H:%M:%S")}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=4)
    print("registered %s [%s%s] -> %s" % (a.id, mode, " DISABLED" if disabled else "", path))
    return 0


# ---------------------------------------------------------------- launch-one
def cmd_launch_one(a):
    log = os.path.join(FLEET, "launch_one.log")
    L = lambda m: _log(log, m)
    sid = a.id
    entry = load_entry(sid)
    if entry and entry.get("disabled"):
        if not a.force:
            L("DISABLED: registry marks %s disabled (off stays off) - refusing. register --enable to turn it back "
              "on, or --force." % sid)
            return 5
        L("--force: launching %s despite disabled=true in the registry" % sid)
    mine = [pid for pid, cmd in live_commandlines() if sid in cmd]
    if mine:
        pids = ", ".join(str(p) for p in mine)
        if not a.force:
            L("ALREADY LIVE pid(s) %s - refusing (use --force only if you have tree-verified those are zombies)" % pids)
            return 3
        L("--force: %s is already live in pid(s) %s - launching anyway" % (sid, pids))
    if not mine and not a.force:
        tf = fresh_transcript(sid)
        if tf:
            L("ALREADY LIVE by transcript (%s written <180s ago; the session runs without the id in any command "
              "line) - refusing. Use --force only if you have tree-verified it is dead." % os.path.basename(tf))
            return 3
    lock = os.path.join(LOCKS, sid + ".launch.lock")
    if os.path.exists(lock):
        age, holder = _lock_age_min(lock)
        if age is not None and age < 10:
            L("COOLDOWN: launch lock for %s is fresh (pid %s, %.1f min ago; 10-min window) - refusing. No --force "
              "bypass; wait or delete %s" % (sid, holder, age, lock))
            return 4
    runtime = (entry or {}).get("runtime") or "claude"
    mode = a.mode or (entry or {}).get("mode") or "gentle"
    title = a.title or (entry or {}).get("title") or sid[:8]
    amode = "codex" if runtime != "claude" else "interactive" if mode == "interactive" else "gentle -p"
    if a.prompt:
        prompt = a.prompt
    else:
        task = (entry or {}).get("task") or "Resume your task now."
        ckpt = CKPT + entry["checkpoint"] if entry and entry.get("checkpoint") else ""
        prompt = PRE_LAUNCH + task + ckpt
    cwd = effective_cwd(entry)
    line = resume_line(sid, runtime, mode == "interactive", prompt)
    if a.dry_run:
        L("DRYRUN would launch [%s/%s] %s  %s (cwd %s)" % (runtime, amode, title, sid, cwd))
        L("DRYRUN   %s" % line)
        return 0
    os.makedirs(LOCKS, exist_ok=True)
    wrote = False
    for _attempt in range(2):
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, json.dumps({"pid": os.getpid(), "ts": datetime.now().isoformat()}).encode())
            os.close(fd)
            wrote = True
            break
        except FileExistsError:
            age, holder = _lock_age_min(lock)
            if age is not None and age < 10:
                L("COOLDOWN (lost the creation race): launch lock for %s was just taken by pid %s - refusing"
                  % (sid, holder))
                return 4
            try:
                os.remove(lock)
            except OSError:
                pass
    if not wrote:
        L("COOLDOWN: could not atomically take the launch lock for %s - refusing" % sid)
        return 4
    banner = BANNER if runtime == "claude" and mode == "interactive" and BANNER else ""
    runner = write_runner("run_%s.sh" % sid[:8], runner_body(sid, runtime, amode, title, cwd, line, banner))
    if runtime == "claude" and mode != "interactive":
        start_hidden(runner)
    else:
        rc = open_terminal(runner)
        if rc != 0:
            # no window opened, so nothing started: say so, and free the lock so a retry is not refused
            try:
                os.remove(lock)
            except OSError:
                pass
            L("FAILED: no Terminal window opened for %s (osascript exit %s; Automation permission for Terminal?) - "
              "nothing launched, lock released" % (sid, rc))
            return 1
    L("launched [%s/%s] %s  %s (10-min cooldown lock: %s)" % (runtime, amode, title, sid, lock))
    return 0


# ---------------------------------------------------------------- relaunch
def _discover(minutes_back, L):
    cutoff = time.time() - minutes_back * 60
    # Claude names a project folder by its path with every character but a letter or digit made '-'
    slug_dir = os.path.join(PROJROOT, re.sub(r"[^A-Za-z0-9]", "-", HOME))
    for f in glob.glob(os.path.join(slug_dir, "*.jsonl")):
        sid = os.path.basename(f)[:-6]
        if os.path.getmtime(f) <= cutoff or os.path.exists(os.path.join(REG, sid + ".json")):
            continue
        try:
            head = "".join(open(f, encoding="utf-8", errors="replace").readline() for _ in range(60))
        except OSError:
            continue
        if re.search(r"run_dream|Hard time budget", head):
            continue
        _write_new(sid, "claude", sid[:8])
        L("discovered claude %s" % sid)
    for root, _dirs, files in os.walk(CODEX):
        for name in files:
            f = os.path.join(root, name)
            if not (name.startswith("rollout-") and name.endswith(".jsonl")) or os.path.getmtime(f) <= cutoff:
                continue
            try:
                m = json.loads(open(f, encoding="utf-8").readline()).get("payload") or {}
            except (OSError, ValueError, AttributeError):
                continue
            if m.get("originator") != "codex-tui" or m.get("thread_source") == "subagent" or m.get("forked_from_id"):
                continue
            if not m.get("id") or os.path.exists(os.path.join(REG, m["id"] + ".json")):
                continue
            _write_new(m["id"], "codex", "codex " + m["id"][:8])
            L("discovered codex %s" % m["id"])


def _write_new(sid, runtime, title):
    with open(os.path.join(REG, sid + ".json"), "w", encoding="utf-8") as fh:
        json.dump({"id": sid, "runtime": runtime, "title": title, "task": "", "cwd": HOME, "model": "",
                   "mode": "gentle", "checkpoint": "", "disabled": False,
                   "updated": datetime.now().strftime("%Y-%m-%dT%H:%M:%S")}, fh, indent=4)


def cmd_relaunch(a):
    log = os.path.join(FLEET, "relaunch.log")
    L = lambda m: _log(log, m)
    os.makedirs(REG, exist_ok=True)
    only = [x for x in re.split(r"[,\s]+", ",".join(a.only or [])) if x]
    if not a.dry_run:
        os.makedirs(LOCKS, exist_ok=True)
        pass_lock = os.path.join(LOCKS, "relaunch.pass.lock")
        if os.path.exists(pass_lock):
            age, holder = _lock_age_min(pass_lock)
            if age is not None and age < 10:
                L("REFUSED: relaunch pass-lock is fresh (pid %s, %.1f min ago) - a second pass inside 10 min "
                  "re-launches an already-recovered fleet. Wait, or delete %s" % (holder, age, pass_lock))
                return 4
        with open(pass_lock, "w", encoding="utf-8") as fh:
            json.dump({"pid": os.getpid(), "ts": datetime.now().isoformat()}, fh)
    if a.discover:
        _discover(a.minutes_back, L)
    agents = [e for e in entries() if not e.get("disabled")]
    stale = [e for e in agents if e.get("auto") and newest_activity_h(e["id"]) >= 3]
    if stale:
        L("  skipping %d stale auto-registered entr(ies) (quiet 3h+; not the running fleet): %s"
          % (len(stale), " ".join(e["id"][:8] for e in stale)))
    agents = [e for e in agents if not e.get("auto") or newest_activity_h(e["id"]) < 3]
    if only:
        agents = [e for e in agents if any(e["id"].startswith(o) for o in only)]
    if not agents:
        print("no enabled registered agents. (--discover, register, or re-enable with register --enable.)")
        return 0
    running = [cmd for _pid, cmd in live_commandlines()]
    alive = lambda sid: any(sid in c for c in running) or fresh_transcript(sid) is not None
    todo = [e for e in agents if not alive(e["id"])]
    label = ("interactive TUI (pre-filled; press Enter in each)" if a.interactive else
             "faithful (per-agent recorded mode, no injection)" if a.faithful else "gentle -p (no injection)")
    L("=== relaunch [%s]: %d enabled, %d dead ===" % (label, len(agents), len(todo)))
    interactive = lambda e: e.get("runtime") == "claude" and (a.interactive or (a.faithful and e.get("mode") == "interactive"))
    eff = lambda e: "codex" if e.get("runtime") != "claude" else "interactive" if interactive(e) else "gentle -p"
    if a.dry_run:
        for e in todo:
            print("  would relaunch [%s/%s] %s  %s" % (e.get("runtime"), eff(e), e.get("title"), e["id"]))
        if not todo:
            print("  (all enabled agents are already running)")
        return 0
    waiting, failed = [], 0
    for e in todo:
        prompt = PRE_RELAUNCH + (e.get("task") or "Resume your task now.") + (CKPT + e["checkpoint"] if e.get("checkpoint") else "")
        runtime = e.get("runtime") or "claude"
        line = resume_line(e["id"], runtime, interactive(e), prompt, a.model)
        banner = BANNER if interactive(e) else ""
        runner = write_runner("relaunch_%s.sh" % e["id"][:8],
                              runner_body(e["id"], runtime, eff(e), e.get("title") or e["id"][:8], effective_cwd(e),
                                          line, banner))
        rc = open_terminal(runner)
        if rc != 0:
            failed += 1
            L("FAILED to open [%s] %s (osascript exit %s; Automation permission for Terminal?)"
              % (runtime, e.get("title"), rc))
            continue
        L("opened [%s] %s" % (runtime, e.get("title")))
        if interactive(e):
            waiting.append(e.get("title") or e["id"][:8])
        time.sleep(2)
    L("=== done: %d opened%s, no keystroke injection ===" % (len(todo) - failed,
                                                             ", %d FAILED to open" % failed if failed else ""))
    if len(todo) - failed - len(waiting):
        L("  %d auto-submitting (gentle -p / codex) - nothing to press" % (len(todo) - failed - len(waiting)))
    if waiting:
        L("  %d INTERACTIVE pre-filled - PRESS ENTER in each to resume: %s" % (len(waiting), ", ".join(waiting)))
    return 1 if failed else 0


# ---------------------------------------------------------------- killall, status
def cmd_killall(a):
    table = {p["ProcessId"]: p for p in posix_cim.processes()}
    mine, cur = set(), os.getpid()
    for _ in range(12):
        if cur not in table:
            break
        mine.add(cur)
        cur = table[cur]["ParentProcessId"]
    kept, acted = [], []
    for p in table.values():
        if p["Name"] not in ("claude.exe", "codex.exe"):
            continue
        cl, why = p["CommandLine"], None
        if p["ProcessId"] in mine:
            why = "controlling session"
        elif re.search(r"run_dream|dream_prompt|Hard time budget", cl) or p["ParentProcessId"] in _dream_pids(table):
            why = "dream/nap"
        else:
            why = next(("keep (%s)" % k for k in (a.keep or []) if k in cl), None)
        if why:
            kept.append("  KEEP %s pid=%d  [%s]" % (p["Name"], p["ProcessId"], why))
        elif a.dry_run:
            acted.append("  would kill %s pid=%d" % (p["Name"], p["ProcessId"]))
        else:
            try:
                os.kill(p["ProcessId"], signal.SIGKILL)
                acted.append("  killed %s pid=%d" % (p["Name"], p["ProcessId"]))
            except OSError as exc:
                acted.append("  FAILED %s pid=%d: %s" % (p["Name"], p["ProcessId"], exc))
    print("=== fleet killall (%s) ===" % ("DRY RUN" if a.dry_run else "LIVE"))
    print("kept:")
    print("\n".join(kept) if kept else "  (none)")
    print("acted:")
    print("\n".join(acted) if acted else "  (no fleet agents running)")
    print("Terminal is never touched; a killed agent leaves its window open for you to close.")
    return 0


def _dream_pids(table):
    """The macOS dream's REM session is a claude child of rem_dream.py/run_dream.py; its command line has no mark."""
    return {pid for pid, p in table.items() if re.search(r"rem_dream\.py|run_dream\.py", p["CommandLine"])}


def cmd_status(_a):
    running = live_commandlines()
    now = time.time()
    print("%-10s %-6s %-9s %-6s %-8s %s" % ("sid", "state", "trans_age", "procs", "mode", "title"))
    for e in entries():
        sid = e["id"]
        procs = [pid for pid, cmd in running if sid in cmd]
        ts = transcripts(sid)
        age = now - max(os.path.getmtime(f) for f in ts) if ts else None
        state = ("off" if e.get("disabled") else "live" if procs or (age is not None and age < 180) else "dead")
        print("%-10s %-6s %-9s %-6d %-8s %s" % (sid[:8], state, "%.0fm" % (age / 60) if age is not None else "-",
                                               len(procs), e.get("mode") or "gentle", e.get("title") or ""))
    return 0


# ---------------------------------------------------------------- autorecover
def unclean_evidence(boot):
    """Why this boot followed a crash, or None. The Windows gate reads events 6008/41 logged at the boot after a crash;
    here the evidence is a kernel panic report written within 10 minutes after boot, or a 'Previous shutdown cause'
    other than 5 (normal) if the kernel logged one (this macOS keeps none in the unified log). A power loss with no
    panic leaves neither, so it reads as clean: like the Windows script, this prefers doing nothing."""
    if os.environ.get("FLEET_SHUTDOWN_CAUSE"):                                # a test seam
        cause = int(os.environ["FLEET_SHUTDOWN_CAUSE"])
        return None if cause == 5 else "previous shutdown cause %d" % cause
    for folder in ("/Library/Logs/DiagnosticReports", os.path.join(HOME, "Library", "Logs", "DiagnosticReports")):
        for f in glob.glob(os.path.join(folder, "*.panic")) + glob.glob(os.path.join(folder, "panic-*")):
            try:
                if boot - 120 <= os.path.getmtime(f) <= boot + 600:
                    return "panic report " + os.path.basename(f)
            except OSError:
                continue
    try:
        since = datetime.fromtimestamp(boot - 120).strftime("%Y-%m-%d %H:%M:%S")
        until = datetime.fromtimestamp(boot + 600).strftime("%Y-%m-%d %H:%M:%S")
        out = subprocess.run(["/usr/bin/log", "show", "--style", "compact", "--start", since, "--end", until,
                              "--predicate", 'eventMessage CONTAINS "Previous shutdown cause"'],
                             capture_output=True, text=True, timeout=120).stdout
    except Exception:
        return None
    m = re.findall(r"Previous shutdown cause:\s*(-?\d+)", out)
    return "previous shutdown cause %s" % m[0] if m and int(m[0]) != 5 else None


def shutdown_reason():
    try:
        return subprocess.run(["/usr/sbin/sysctl", "-n", "kern.shutdownreason"], capture_output=True, text=True,
                              timeout=5).stdout.strip() or "?"
    except Exception:
        return "?"


def cmd_autorecover(_a):
    log = os.path.join(FLEET, "watch", "autorecover.log")
    L = lambda m: _log(log, "%s  %s" % (datetime.now().strftime("%Y-%m-%d"), m), echo=False)
    L("invoked")
    if not os.path.exists(os.path.join(FLEET, "AUTORECOVER_ON")):
        L("gate1: flag off -> no-op")
        return 0
    boot = boot_time()
    if not boot:
        L("gate2: boot time unreadable -> no-op")
        return 0
    marker = os.path.join(FLEET, "watch", "autorecover_lastboot.txt")
    stamp = datetime.fromtimestamp(boot).isoformat()
    try:
        prev = open(marker, encoding="utf-8").read().strip()
    except OSError:
        prev = ""
    if prev == stamp:
        L("gate2: already ran for boot %s -> no-op" % stamp)
        return 0
    with open(marker, "w", encoding="utf-8") as fh:
        fh.write(stamp + "\n")
    why = unclean_evidence(boot)
    if why is None:
        L("gate3: boot %s looks CLEAN (no panic report or crash cause at boot; kern.shutdownreason %s) -> no-op"
          % (stamp, shutdown_reason()))
        return 0
    L("gate3: UNCLEAN boot confirmed (%s)" % why)
    time.sleep(int(os.environ.get("AUTORECOVER_SETTLE_S", "45")))
    L("running relaunch --faithful")
    r = subprocess.run([sys.executable, "-s", os.path.abspath(__file__), "relaunch", "--faithful"],
                       capture_output=True, text=True, timeout=1800)
    L("relaunch output: " + " | ".join((r.stdout + r.stderr).splitlines()))
    L("done")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="fleet_mac.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("register")
    r.add_argument("--id", required=True)
    r.add_argument("--runtime", choices=("claude", "codex"), default="")
    for k in ("title", "task", "model", "checkpoint"):
        r.add_argument("--" + k, default="")
    r.add_argument("--cwd", default="")
    r.add_argument("--mode", choices=("interactive", "gentle"), default="")
    g = r.add_mutually_exclusive_group()
    g.add_argument("--disable", action="store_true")
    g.add_argument("--enable", action="store_true")
    o = sub.add_parser("launch-one")
    o.add_argument("--id", required=True)
    o.add_argument("--prompt", default="")
    o.add_argument("--mode", choices=("interactive", "gentle"), default="")
    o.add_argument("--title", default="")
    o.add_argument("--force", action="store_true")
    o.add_argument("--dry-run", action="store_true")
    rl = sub.add_parser("relaunch")
    m = rl.add_mutually_exclusive_group()
    m.add_argument("--faithful", action="store_true")
    m.add_argument("--interactive", action="store_true")
    rl.add_argument("--discover", action="store_true")
    rl.add_argument("--minutes-back", type=int, default=180)
    rl.add_argument("--only", action="append")
    rl.add_argument("--model", default="")
    rl.add_argument("--dry-run", action="store_true")
    k = sub.add_parser("killall")
    k.add_argument("--dry-run", action="store_true")
    k.add_argument("--keep", nargs="*")
    sub.add_parser("status")
    sub.add_parser("autorecover")
    a = ap.parse_args(argv)
    if a.cmd in ("register", "launch-one") and not UUID.match(a.id):
        ap.error("--id must be a session uuid")
    return {"register": cmd_register, "launch-one": cmd_launch_one, "relaunch": cmd_relaunch,
            "killall": cmd_killall, "status": cmd_status, "autorecover": cmd_autorecover}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
