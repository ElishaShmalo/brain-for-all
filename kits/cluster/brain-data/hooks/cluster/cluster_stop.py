"""cluster_stop.py - Stop: a session does not walk away from its live cluster jobs with nothing watching them.

When the session submitted jobs (owners.jsonl) that have not ended (jobs.json from the watcher; a job the watcher has
not seen yet counts as live) and no `cluster.py wait` naming them is running on this machine, the stop is held once
with the reason: start the wait in the background, or tell the user the jobs are left to the watcher. The same set of
jobs is held only once, so a session that means to stop can stop.

Silent while the kit is not set up. Off: touch <state>/STOP_HOOK_OFF. Fails open on any error.
"""
import json
import os
import re
import subprocess
import sys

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


def jsonl(path):
    try:
        with open(path) as f:
            return [json.loads(l) for l in f if l.strip()]
    except (FileNotFoundError, ValueError):
        return []


def waited_on():
    """Job ids named by running `cluster.py ... wait` processes."""
    ps = os.environ.get("CLUSTER_PS_OUTPUT")
    if ps is None:
        ps = subprocess.run(["/bin/ps", "-axo", "command"], capture_output=True, text=True, timeout=5).stdout
    ids = set()
    for line in ps.splitlines():
        m = re.search(r"tools[/\\]cluster\.py\b.*\bwait\b(.*)", line)
        if m:
            ids |= set(re.findall(r"\b(\d{3,})\b", m.group(1)))
    return ids


def main():
    try:
        k = kit()
        if not k:
            return
        tool, site = k
        state = tool.state_dir()
        if os.path.exists(os.path.join(state, "STOP_HOOK_OFF")):
            return
        d = json.load(sys.stdin)
        sess = str(d.get("session_id") or "")
        if not sess:
            return
        mine = [o["jobid"] for o in jsonl(os.path.join(state, "owners.jsonl")) if o.get("session") == sess]
        if not mine:
            return
        try:
            jobs = json.load(open(os.path.join(state, "jobs.json")))
        except (FileNotFoundError, ValueError):
            jobs = {}
        live = sorted(j for j in mine if jobs.get(j, {}).get("state") not in TERMINAL)
        if not live:
            return
        unwatched = [j for j in live if j not in waited_on()]
        if not unwatched:
            return
        mark = os.path.join(state, "news", re.sub(r"[^A-Za-z0-9_-]", "_", sess)[:80] + ".stop.json")
        try:
            held = json.load(open(mark)).get("held", [])
        except (FileNotFoundError, ValueError):
            held = []
        if sorted(held) == unwatched:
            return
        os.makedirs(os.path.dirname(mark), exist_ok=True)
        json.dump({"held": unwatched}, open(mark, "w"))
        sys.stdout.write(json.dumps({"decision": "block", "reason":
            f"[cluster] Your jobs {', '.join(unwatched)} are still live on the cluster and nothing in this session is "
            f"waiting on them. Start `{PY} {TOOL_PATH} wait {' '.join(unwatched)}` with run_in_background, so this "
            f"session wakes when they end and can resubmit, fix or fetch; or, if you are leaving them to the watcher "
            f"on purpose, say so to the user. (This reminder fires once per set of jobs.)"}))
    except Exception:
        return


if __name__ == "__main__":
    main()
