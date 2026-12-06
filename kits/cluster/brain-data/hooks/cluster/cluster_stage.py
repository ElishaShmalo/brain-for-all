"""cluster_stage.py - PreToolUse and PostToolUse (Bash): every step an agent takes with cluster.py is logged, audited
where an audit fits, and gets the context it needs.

Logging (every call, after it runs, also one that exits non-zero): one row in <state>/activity.jsonl - time, session,
project folder, verb, arguments, outcome (ok, refused, error, down, not set up) and the first line of the answer.

Before a call:
  submit, resubmit  the budget left; whether the project has a PLAN file (the skill asks for one before any run, with
                    every comparator fixed in advance)
  pull              the local repository has commits not on GitHub, or uncommitted changes: the cluster would get old
                    code
  fetch             where large data must go
After a call:
  submit            the job ids to note on the checklist and to `wait` on in the background
  wait              what each ending asks for, and to check the output count against the plan before fetching
  fetch             to record where the data came from in the project and to go on to the analysis
  refused / down    what the refusal means and who can lift it

Silent while the kit is not set up. Off: touch <state>/STAGE_OFF. Fails open on any error. Never blocks a call.
"""
import datetime as dt
import glob
import json
import os
import re
import shlex
import subprocess
import sys

# the kit's tool by its place (tools/cluster.py), not any script that happens to be called cluster.py
TOOL_RE = re.compile(r"tools[/\\]cluster\.py\b")

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))           # brain-data/hooks/cluster/ -> brain
TOOL_PATH = os.path.join(BRAIN, "brain-data", "tools", "cluster.py")
PY = "python" if os.name == "nt" else "python3"    # the command a printed line names (Windows has no python3)


def kit():
    """(the tool module, the site) when the kit is set up, else None: the hook stays silent."""
    state = os.environ.get("CLUSTER_STATE") or os.path.join(BRAIN, "local", "agents_work", "cluster-agent")
    if not os.path.isfile(os.path.join(state, "site.json")):
        return None
    import importlib.util
    spec = importlib.util.spec_from_file_location("cluster_kit_tool", TOOL_PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    s, _ = m.read_site()
    return (m, s) if s else None


def verb_and_args(cmd):
    """The cluster.py call inside a Bash command: (verb, [args]) or (None, [])."""
    for seg in re.split(r"&&|\|\||;|\n|\|", cmd):
        if not TOOL_RE.search(seg):
            continue
        try:
            toks = shlex.split(seg)
        except ValueError:
            toks = seg.split()
        i = next((k for k, t in enumerate(toks) if TOOL_RE.search(t) and t.endswith("cluster.py")), None)
        if i is None:
            continue
        rest = toks[i + 1:]
        while rest and rest[0].startswith("--"):            # --agent X
            rest = rest[2:] if rest[0] == "--agent" else rest[1:]
        if rest:
            return rest[0], rest[1:]
    return None, []


def git(cwd, *a):
    try:
        r = subprocess.run(["git", "-C", cwd, *a], capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


def budget_line(tool):
    lim, win, left = tool.budget_left()
    return f"budget: {left:.1f} of {lim:.0f} job-hours left in the last {win:.0f} h"


def plan_files(cwd):
    top = git(cwd, "rev-parse", "--show-toplevel") or cwd
    found = []
    for pat in ("PLAN*", "*/PLAN*", "*/*/PLAN*", "*/*/*/PLAN*"):
        found += [p for p in glob.glob(os.path.join(top, pat)) if os.path.isfile(p)]
    return top, sorted(found, key=os.path.getmtime, reverse=True)


def before(verb, args, cwd, tool, site):
    out = []
    if verb in ("submit", "resubmit"):
        try:
            out.append(budget_line(tool))
        except Exception:
            pass
        top, plans = plan_files(cwd)
        if plans:
            out.append(f"plan: {plans[0]} (check the job matches it: sizes, samples, time)")
        elif verb == "submit":
            out.append(f"audit: no PLAN file in {top}. The cluster skill asks for one before any run: the question, "
                       f"the sizes and samples, every comparator and how it is scored, the expected job-hours.")
    elif verb == "pull":
        if git(cwd, "rev-parse", "--is-inside-work-tree") == "true":
            ahead = git(cwd, "rev-list", "--count", "@{u}..HEAD")
            dirty = git(cwd, "status", "--porcelain", "--untracked-files=no")
            if ahead and ahead != "0":
                out.append(f"audit: {ahead} local commit(s) in {cwd} are not on GitHub yet; the cluster would pull "
                           f"the old code. Push first.")
            if dirty:
                out.append(f"audit: uncommitted changes in {cwd}; commit and push what the job needs before the pull.")
    elif verb == "fetch":
        big = site.get("big_fetch_dir")
        gb = site.get("big_fetch_gb", 1)
        out.append(f"fetch: data over {gb:g} GB goes under {big}/<project>/; smaller into the project's data folder "
                   f"(ignored by git)." if big else
                   f"fetch: data over {gb:g} GB is refused (no big_fetch_dir in the site file); smaller goes into the "
                   f"project's data folder (ignored by git).")
    return out


def outcome(text):
    for k, w in (("not set up", "kit is not set up"), ("refused", "refused:"),
                 ("down", "connection to the cluster is down"), ("error", "error:")):
        if w in text:
            return k
    if re.match(r"\s*down:", text):                     # `check` says "down: the user must ..."
        return "down"
    return "ok"


def after(verb, args, text, login):
    out = []
    o = outcome(text)
    if o == "down":
        out.append(f"the login to the cluster is down: ask the user to {login}; jobs on the cluster keep running "
                   f"meanwhile.")
    elif o == "refused" and "budget" in text:
        out.append("a budget refusal: shorten --time if the estimate allows, split the run, or wait for the window; "
                   "if the plan needs more than a day's budget, tell the user.")
    if verb in ("submit", "resubmit") and o == "ok" and "submitted job" in text:
        ids = re.findall(r"submitted job (\d+)", text)
        out.append(f"next: note job {', '.join(ids)} on your checklist task, then start "
                   f"`{PY} {TOOL_PATH} wait {' '.join(ids)}` with run_in_background. "
                   f"About an hour after it starts, check its health (tail, count, errors).")
    elif verb == "wait" and "all ended:" in text:
        out.append("audit before fetching: compare the number of output files with the plan's total "
                   "(`cluster.py count <folder> --name '*.csv'`); a shortfall is a failure, not a success. "
                   "Resubmit a TIMEOUT only when the code skips finished work.")
    elif verb == "fetch" and o == "ok":
        out.append("next: write where the data came from into the project (its data log or README, with the job ids "
                   "and the commit from PROVENANCE.json), then run the analysis.")
    return out


def main():
    try:
        k = kit()
        if not k:
            return
        tool, site = k
        state = tool.state_dir()
        if os.path.exists(os.path.join(state, "STAGE_OFF")):
            return
        d = json.load(sys.stdin)
        if d.get("tool_name") != "Bash":
            return
        cmd = str((d.get("tool_input") or {}).get("command") or "")
        if not TOOL_RE.search(cmd):
            return
        verb, args = verb_and_args(cmd)
        if not verb:
            return
        cwd = str(d.get("cwd") or os.getcwd())
        event = d.get("hook_event_name") or ("PostToolUse" if "tool_response" in d else "PreToolUse")
        if event == "PreToolUse":
            notes = before(verb, args, cwd, tool, site)
        else:
            # a call that exits non-zero (a refusal, a down login) arrives as PostToolUseFailure, its output in `error`
            r = d.get("tool_response") if d.get("tool_response") is not None else d.get("error")
            text = r if isinstance(r, str) else (
                (r or {}).get("stdout", "") + "\n" + (r or {}).get("stderr", "") if isinstance(r, dict) else json.dumps(r))
            os.makedirs(state, exist_ok=True)
            first = next((l for l in text.splitlines() if l.strip() and not re.match(r"Exit code \d+$", l)), "")[:200]
            with open(os.path.join(state, "activity.jsonl"), "a") as f:
                f.write(json.dumps({"ts": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                                    "session": str(d.get("session_id") or ""), "cwd": cwd, "verb": verb,
                                    "args": args[:20], "outcome": outcome(text), "first": first}) + "\n")
            notes = after(verb, args, text, tool.login_sentence())
        if notes:
            sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": event,
                                         "additionalContext": "[cluster] " + "\n[cluster] ".join(notes)}}))
    except Exception:
        return


if __name__ == "__main__":
    main()
