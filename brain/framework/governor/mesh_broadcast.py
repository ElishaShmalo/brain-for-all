#!/usr/bin/env python3
"""mesh_broadcast.py - send a warning to every live mesh agent (used by the compute governor).

The governor rate-limits upstream (one distress broadcast per 10 min), so this stays dumb:
enumerate live agents from `agent_mesh.py --json status`, send the body to each as a warning.
Registers a stable governor identity on first use. Never raises into the governor; a mesh call that fails is
named on stderr and the exit code is 1, so a dead broadcast is not mistaken for a delivered one.
"""
import argparse, json, os, re, socket, subprocess, sys

MESH = os.path.normpath(r"{{USERPROFILE}}/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo/12_cognitive_architecture/agent_mesh/agent_mesh.py")
# the mesh accepts only letters, digits and . _ : @ / + - in an agent id (agent_mesh.IDENTIFIER_RE)
SELF = "governor:" + (re.sub(r"[^A-Za-z0-9._-]", "-", socket.gethostname())[:100] or "host")


def run(args, timeout=15):
    return subprocess.run([sys.executable, "-s", MESH] + args,
                          capture_output=True, text=True, timeout=timeout)


def failed(what, res):
    sys.stderr.write("mesh_broadcast: %s failed (rc %s): %s\n"
                     % (what, res.returncode, (res.stderr or res.stdout or "").strip()[:300]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic", required=True)
    ap.add_argument("--body", required=True)
    ap.add_argument("--dry", action="store_true", help="print targets, send nothing")
    a = ap.parse_args()
    try:
        st = run(["--json", "status"])
        if st.returncode != 0:
            failed("status", st)
            return 1
        agents = []
        try:
            agents = json.loads(st.stdout or "{}").get("agents", [])
        except Exception:
            agents = []
        targets = [ag.get("agent_id") for ag in agents
                   if ag.get("agent_id") and ag.get("agent_id") != SELF
                   and ag.get("status") in ("active", "working")]
        if a.dry:
            print("would send to %d agents: %s" % (len(targets), ", ".join(targets)))
            return
        if not targets:
            return 0
        # make sure the sender identity exists (idempotent); without it no send can go out
        hi = run(["hello", "--agent", SELF, "--runtime", "claude",
                  "--task", "compute governor distress broadcaster"])
        if hi.returncode != 0:
            failed("hello as %s" % SELF, hi)
            return 1
        bad = 0
        for t in targets:
            try:
                r = run(["send", "--agent", SELF, "--to", t, "--topic", a.topic,
                         "--kind", "warning", "--body", a.body])
                if r.returncode != 0:
                    failed("send to %s" % t, r)
                    bad += 1
            except Exception as exc:
                sys.stderr.write("mesh_broadcast: send to %s failed: %s\n" % (t, exc))
                bad += 1
        return 1 if bad else 0
    except Exception as exc:
        sys.stderr.write("mesh_broadcast: %s: %s\n" % (type(exc).__name__, exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
