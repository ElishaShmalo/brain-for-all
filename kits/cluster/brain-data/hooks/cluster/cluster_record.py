"""cluster_record.py - PostToolUse (Bash): when `cluster.py submit` or `resubmit` queues a job, note which session
asked, so the job's news (started, finished, failed, timed out) goes back to that session and not to every session.

Writes one line per job to <state>/owners.jsonl. Silent while the kit is not set up. Off: touch <state>/RECORD_OFF.
Fails open on any error.
"""
import datetime as dt
import json
import os
import re
import sys

TOOL_RE = re.compile(r"tools[/\\]cluster\.py\b")   # the kit's tool, not any cluster.py
DONE = re.compile(r"submitted job (\d+) \(request ([0-9a-f]{8})\)")

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))           # brain-data/hooks/cluster/ -> brain
TOOL_PATH = os.path.join(BRAIN, "brain-data", "tools", "cluster.py")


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


def main():
    try:
        k = kit()
        if not k:
            return
        tool, site = k
        state = tool.state_dir()
        if os.path.exists(os.path.join(state, "RECORD_OFF")):
            return
        d = json.load(sys.stdin)
        if d.get("tool_name") != "Bash":
            return
        cmd = str((d.get("tool_input") or {}).get("command") or "")
        if not TOOL_RE.search(cmd) or "submit" not in cmd:
            return
        r = d.get("tool_response")
        text = r if isinstance(r, str) else json.dumps(r)
        hits = DONE.findall(text)
        if not hits:
            return
        os.makedirs(state, exist_ok=True)
        with open(os.path.join(state, "owners.jsonl"), "a") as f:
            for jobid, rid in hits:
                f.write(json.dumps({"ts": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                                    "jobid": jobid, "rid": rid, "session": str(d.get("session_id") or ""),
                                    "cwd": str(d.get("cwd") or "")}) + "\n")
        jobs = ", ".join(j for j, _ in hits)
        sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
            f"Cluster job {jobs} is recorded under this session: its state changes show up here at your next prompt "
            f"after each watcher poll (the clusterwatch job, every 10 min, if the user installed it; otherwise run "
            f"`cluster.py watch --force`). Note the job id on your checklist task."}}))
    except Exception:
        return


if __name__ == "__main__":
    main()
