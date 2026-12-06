"""cluster_news.py - UserPromptSubmit: news from the cluster, read from files the watcher wrote (never a new ssh login).

- A session hears about the jobs it submitted (from owners.jsonl): started, finished, failed, timed out, and the
  connection dropping while its jobs are live.
- When the prompt talks about the cluster (its name or host from the site file, slurm, sbatch, squeue, core-hours or
  job-hours), it also hears about the user's own jobs that finished since it last looked, plus one status line:
  connection up or down, jobs in the queue, budget left, and where the tool is.
- Silent otherwise, so sessions with no cluster work never see it; silent while the kit is not set up.

Each session keeps its place in events.jsonl in news/<session>.json; a new session starts at the end (no backlog).
Off: touch <state>/NEWS_OFF. Fails open on any error.
"""
import json
import os
import re
import subprocess
import sys
import time

# not the bare word "cluster": proof sessions use it for cluster expansions and percolation clusters
SLURM_WORDS = r"slurm|sbatch|squeue|(?:core|job)[- ]?hours?"
TERMINAL = {"COMPLETED", "FAILED", "CANCELLED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL", "PREEMPTED", "BOOT_FAIL",
            "DEADLINE", "GONE"}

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


def words(site):
    names = [n for n in (site.get("name"), site.get("host")) if n and str(n).strip().lower() not in ("cluster", "the cluster")]
    return re.compile(r"\b(" + "|".join([re.escape(str(n)) for n in names] + [SLURM_WORDS]) + r")\b", re.I)


def jsonl(path):
    try:
        with open(path) as f:
            return [json.loads(l) for l in f if l.strip()]
    except (FileNotFoundError, ValueError):
        return []


def line(e, login):
    if e.get("kind") == "connection":
        return f"the connection is {e['state']}" + (f" (the user must {login})" if e["state"] == "down" else "")
    run = f" [{e['run']}]" if e.get("run") else ""
    took = f" after {e['elapsed']}" if e.get("elapsed") and e.get("to") in TERMINAL else ""
    return f"job {e['jobid']} {e.get('name', '')}{run}: {e.get('from') or 'new'} -> {e['to']}{took}"


def main():
    try:
        k = kit()
        if not k:
            return
        tool, site = k
        state = tool.state_dir()
        if os.path.exists(os.path.join(state, "NEWS_OFF")) or not os.path.isdir(state):
            return
        d = json.load(sys.stdin)
        sess = str(d.get("session_id") or "")
        if not sess:
            return
        prompt = str(d.get("prompt") or "")
        asked = bool(words(site).search(prompt))
        ev_path = os.path.join(state, "events.jsonl")
        size = os.path.getsize(ev_path) if os.path.exists(ev_path) else 0
        mine = {o["jobid"] for o in jsonl(os.path.join(state, "owners.jsonl")) if o.get("session") == sess}
        if not mine and not asked:
            return
        login = tool.login_sentence()
        nd = os.path.join(state, "news")
        os.makedirs(nd, exist_ok=True)
        pf = os.path.join(nd, re.sub(r"[^A-Za-z0-9_-]", "_", sess)[:80] + ".json")
        try:
            off = json.load(open(pf))["offset"]
        except (FileNotFoundError, ValueError, KeyError):
            off = size if not mine else 0
        off = min(off, size)
        new = []
        if size > off:
            with open(ev_path) as f:
                f.seek(off)
                for raw in f:
                    try:
                        new.append(json.loads(raw))
                    except ValueError:
                        pass
        json.dump({"offset": size}, open(pf, "w"))
        jobs = {}
        try:
            jobs = json.load(open(os.path.join(state, "jobs.json")))
        except (FileNotFoundError, ValueError):
            pass
        live_mine = [j for j in mine if jobs.get(j, {}).get("state") not in TERMINAL]
        out = []
        for e in new:
            if e.get("kind") == "job" and e.get("jobid") in mine:
                out.append(line(e, login))
            elif e.get("kind") == "job" and asked and e.get("to") in TERMINAL:
                out.append(line(e, login))
            elif e.get("kind") == "connection" and (asked or live_mine):
                out.append(line(e, login))
        if asked:
            if site.get("connection", "shared") == "shared":
                try:     # asks the open shared connection only; never logs in
                    up = subprocess.run([*tool.C.ssh, "-O", "check", tool.C.target], capture_output=True,
                                        timeout=3).returncode == 0
                except Exception:
                    up = None
            else:        # a direct connection would mean a new login on every prompt: say what the last poll saw
                up = {"up": True, "down": False}.get(jobs.get("_connection", {}).get("state"))
            q = [j for j, v in jobs.items() if j != "_connection" and v.get("state") not in TERMINAL]
            tot, win, left = tool.budget_left()
            conn = {True: "up", False: f"DOWN (the user must {login})", None: "unknown"}[up]
            try:
                age = (time.time() - os.path.getmtime(os.path.join(state, "jobs.json"))) / 60
                polled = f"{len(q)} job(s) queued or running at the last poll, {age:.0f} min ago" + (
                    " (stale: the watcher is not running; `cluster.py status` asks the cluster now)" if age > 30 else "")
            except OSError:
                polled = "no poll yet (`cluster.py status` asks the cluster)"
            out.append(f"status: connection {conn}; {polled}; budget {left:.0f} of {tot:.0f} job-hours left in the last "
                       f"{win:.0f} h. Tool: {PY} {TOOL_PATH} --help (raw ssh sbatch is blocked).")
        if out:
            sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                         "additionalContext": "[cluster] " + "\n[cluster] ".join(out)}}))
    except Exception:
        return


if __name__ == "__main__":
    main()
