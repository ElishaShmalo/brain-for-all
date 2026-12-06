"""ghdata_offer.py - PostToolUse (Bash) and Stop: after data comes back from the compute cluster (the cluster kit's
`cluster.py fetch`), the session offers the user to put it on GitHub as well. An offer only: nothing is published
without their yes.

When `cluster.py fetch` reports "fetched ... to DEST", the session is told to offer, in one line, to publish DEST
with ghdata (the ghdata skill), naming the project's data repository when the project already has one (its manifest
folder, the site's manifest_dir, says which), else the repository the site's naming rule gives. A fetch sent to the
background is offered at the session's next stop after it finished, holding the stop once. Without the cluster kit
there is nothing to offer after.

Silent while the ghdata kit is not set up (no site file, or one with a placeholder).
<state> is <brain folder>/local/agents_work/ghdata-agent.

Off: touch <state>/OFFER_OFF. Fails open on any error.
"""
import glob
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.environ.get("GHDATA_STATE") or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))),
                                                       "local", "agents_work", "ghdata-agent")
FETCHED = re.compile(r"^fetched ([\d.]+) MB to (.+?) \(where it came from", re.M)
G = None


def load_common():
    global G
    sys.path.insert(0, HERE)
    import ghdata_common
    G = ghdata_common
    return G.site() is not None


def is_fetch(cmd):
    if "cluster.py" not in cmd:
        return False
    for seg in re.split(r"&&|\|\||;|\n|\|", cmd):
        toks = seg.split()
        i = next((k for k, t in enumerate(toks) if t.endswith("cluster.py")), None)
        if i is None:
            continue
        rest = toks[i + 1:]
        while rest and rest[0].startswith("--"):
            rest = rest[2:] if rest[0] == "--agent" else rest[1:]
        if rest and rest[0] == "fetch":
            return True
    return False


def offer(text, cwd):
    m = FETCHED.search(text)
    if not m:
        return None
    mb, dest = float(m.group(1)), m.group(2).strip()
    top = None
    try:
        r = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                           timeout=5)
        top = r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        pass
    repo = None
    s = G.site()
    for mf in sorted(glob.glob(os.path.join(top or cwd, s["manifest_dir"], "*.json"))):
        try:
            repo = json.load(open(mf)).get("repo") or repo
        except (OSError, ValueError):
            continue
    name = os.path.basename(top) if top else None
    where = (f"to {repo}, where {name or 'the project'} already keeps its data," if repo else
             f"to a private {G.tool().data_repo(s, name or '<project>')} repository (new; the user's to approve)")
    return (f"the cluster data is here ({mb:.0f} MB in {dest}). Offer the user, in one line at the end of your report, "
            f"to put it on GitHub too {where} as a new release with ghdata (the ghdata skill), so it can be fetched "
            f"anywhere with a checksum. Publish only on their yes; if they say no, or say nothing, leave it.")


def main():
    if os.path.exists(os.path.join(STATE, "OFFER_OFF")):
        return
    try:
        d = json.load(sys.stdin)
        if d.get("hook_event_name") == "Stop":
            if not os.path.isdir(os.path.join(STATE, "pending", "offer")) or not load_common():
                return
            sess = str(d.get("session_id") or "")
            path_p = G.pending_path("offer", sess)
            pend = G.jsonl(path_p)
            keep, notes = [], []
            for p in pend:
                if time.time() - p.get("t", 0) > 86400:
                    continue
                path = G.task_output(sess, p["task"])
                text = G.read_tail(path) if path else ""
                o = offer(text, p.get("cwd") or os.getcwd())
                if o:
                    notes.append(o)
                elif not path or not re.search(r"\b(refused|error|down):", text):
                    keep.append(p)               # still copying, or its output file not found yet (kept a day)
            G.write_rows(path_p, keep)
            if notes:
                sys.stdout.write(json.dumps({"decision": "block", "reason": "[ghdata] " + " ".join(notes)}))
            return
        if d.get("tool_name") != "Bash":
            return
        cmd = str((d.get("tool_input") or {}).get("command") or "")
        if not is_fetch(cmd):
            return
        if not load_common() or G.event_of(d) != "PostToolUse":
            return
        cwd = str(d.get("cwd") or os.getcwd())
        task = G.background_task(d)
        if task:
            G.append(G.pending_path("offer", str(d.get("session_id") or "")), {"session": str(d.get("session_id") or ""), "task": task, "cwd": cwd,
                                 "t": time.time()})
            return
        o = offer(G.response_text(d), cwd)
        if o:
            sys.stdout.write(G.context("PostToolUse", [o]))
    except Exception:
        return


if __name__ == "__main__":
    main()
