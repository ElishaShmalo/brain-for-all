"""cluster_guard.py - PreToolUse (Bash): agents reach the cluster through cluster.py, not raw ssh, for anything that
spends cluster time or deletes there.

Denied: an ssh, scp, rsync or sftp call to the cluster (its host, or any name in the site file's other_host_names)
that carries sbatch, srun, salloc, scancel, scontrol or rm (in the call itself or in a here-document it feeds), an
rsync --delete to the cluster, and `ssh -O exit` / `-O stop`, which would close the user's own login. Anything else to
the cluster goes through with a one-line pointer to cluster.py. A command that only mentions these words (grep sbatch,
editing a submit_*.sh) is not a cluster call and is never touched.

Silent while the kit is not set up (no site file). This is a guardrail for agents, not security.
Off: touch <state>/GUARD_OFF. Fails open on any error.
Self-test (a built-in example site, no site file needed): python3 cluster_guard.py --selftest
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))           # brain-data/hooks/cluster/ -> brain
TOOL_PATH = os.path.join(BRAIN, "brain-data", "tools", "cluster.py")
WRAPPERS = {"env", "nice", "time", "timeout", "command", "exec", "nohup", "caffeinate", "sudo", "xargs"}
KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
CLIENTS = {"ssh", "scp", "rsync", "sftp"}
SPEND = re.compile(r"(?<![\w.-])(sbatch|srun|salloc|scancel|scontrol|rm)(?![\w.-])")
CLOSE = re.compile(r"(?:^|\s)-O\s*(exit|stop)\b")
PY = "python" if os.name == "nt" else "python3"    # the command a printed line names
TOOL = f"{PY} {TOOL_PATH} --help"


def load_tool():
    import importlib.util
    spec = importlib.util.spec_from_file_location("cluster_kit_tool", TOOL_PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def host_re(names):
    """The cluster's names as a pattern: an exact name, or '*.example.edu' for any name under that domain; an optional
    user@ in front."""
    alts = []
    for n in names:
        n = str(n).strip()
        if not n:
            continue
        alts.append(r"[\w-][\w.-]*" + re.escape(n[1:]) if n.startswith("*.") else re.escape(n))
    if not alts:
        return None
    return re.compile(r"(?<![\w./-])(?:[\w.-]+@)?(?:" + "|".join(alts) + r")(?=$|[\s:'\"])")


def first_word(seg):
    """The command a simple command runs, past assignments, wrappers, shell keywords, a subshell's '(', a command
    substitution ('JID=$(ssh ...)', backticks) and a shell's -c string ('bash -c "ssh ..."')."""
    words = seg.strip().split()
    i = 0
    while i < len(words):
        w = words[i]
        a = re.match(r"^[A-Za-z_][A-Za-z0-9_]*=(?:\$\(|`)(.*)$", w)    # JID=$(ssh ... : the command inside
        if a and not re.search(r"[)`]", a.group(1)):     # X=$(date) closes in the word: a plain assignment
            w = a.group(1)
        w = w.lstrip("$(`'\"")
        b = os.path.basename(w)
        if not w or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w) or w.startswith("-") or w.isdigit() or w in ("{", "!"):
            i += 1
            continue
        if b in WRAPPERS or b in KEYWORDS:
            i += 1
            continue
        if b in SHELLS and i + 1 < len(words) and re.match(r"^-[A-Za-z]*c$", words[i + 1]):
            i += 2
            continue
        return b
    return ""


def heredoc_scope(cmd, start, seg):
    """From the ssh call to the end of the here-document it feeds (its closing marker line), not the local commands after
    it. The whole rest when the marker is not found."""
    m = re.search(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1", seg)
    if not m:
        return cmd[start:]
    lines = cmd[start:].split("\n")
    for n in range(1, len(lines)):
        if lines[n].strip() == m.group(2):
            return "\n".join(lines[:n + 1])
    return cmd[start:]


def segments(cmd):
    """(start, text) of each simple command: split at ; && || | and newlines outside quotes."""
    out, start, i, q = [], 0, 0, None
    while i < len(cmd):
        c = cmd[i]
        if q:
            if c == q:
                q = None
            elif c == "\\" and q == '"':
                i += 1
        elif c in "'\"":
            q = c
        elif c == "\\":
            i += 1
        elif c in ";\n|&":
            if c == "&" and cmd[i:i + 2] != "&&":
                i += 1
                continue
            out.append((start, cmd[start:i]))
            i += 2 if cmd[i:i + 2] in ("&&", "||") else 1
            start = i
            continue
        i += 1
    out.append((start, cmd[start:]))
    return out


def judge(cmd, host):
    """None (no cluster call), ("hint", text) or ("deny", reason). host: the pattern from host_re."""
    hit = False
    segs = segments(cmd)
    for k, (start, seg) in enumerate(segs):
        if first_word(seg) not in CLIENTS or not host.search(seg):
            continue
        hit = True
        scope = heredoc_scope(cmd, start, seg) if "<<" in seg else seg
        if CLOSE.search(seg):
            return ("deny", "`ssh -O exit/stop` to the cluster would close the user's own login; only the user closes it.")
        rest = scope.split(None, 1)[1] if len(scope.split(None, 1)) > 1 else ""
        # a command piped in feeds the remote shell as a here-document does: `echo 'sbatch x.sh' | ssh <host> bash`
        if k and cmd[start - 1:start] == "|" and cmd[start - 2:start] != "||":
            rest = segs[k - 1][1] + " " + rest
        m = SPEND.search(rest)
        if m:
            return ("deny", f"raw `{m.group(1)}` on the cluster is not for agents: cluster time needs the user's budget "
                            f"and deletions need the user. Use the tool, which checks the budget and keeps the ledger: "
                            f"{TOOL}")
        if first_word(seg) == "rsync" and re.search(r"--delete", seg):
            return ("deny", f"rsync --delete to the cluster can remove the user's files there. Use `cluster.py push` "
                            f"(never deletes). {TOOL}")
    if hit:
        return ("hint", f"the cluster: the agent tool does this with a ledger and safe defaults: {TOOL}")
    return None


def main():
    try:
        state = os.environ.get("CLUSTER_STATE") or os.path.join(BRAIN, "local", "agents_work", "cluster-agent")
        if not os.path.isfile(os.path.join(state, "site.json")):       # not set up: silent, and fast
            return
        tool = load_tool()
        s, _ = tool.read_site()
        if not s or os.path.exists(os.path.join(tool.state_dir(), "GUARD_OFF")):
            return
        host = host_re([s["host"], *s.get("other_host_names", [])])
        d = json.load(sys.stdin)
        if d.get("tool_name") != "Bash" or not host:
            return
        v = judge(str((d.get("tool_input") or {}).get("command") or ""), host)
    except Exception:
        return
    if not v:
        return
    if v[0] == "deny":
        out = {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": v[1]}
    else:
        out = {"hookEventName": "PreToolUse", "additionalContext": v[1]}
    sys.stdout.write(json.dumps({"hookSpecificOutput": out}))


def selftest():
    """Against an example site: host mycluster, other names login.mycluster.example.edu and *.hpc.example.edu."""
    host = host_re(["mycluster", "login.mycluster.example.edu", "*.hpc.example.edu"])
    deny = [
        "ssh mycluster 'cd agent_runs/x && sbatch run.sh'",
        "ssh -o BatchMode=yes mycluster sbatch --parsable job.sh",
        "ssh user1@login.mycluster.example.edu scancel 1234567",
        "cd ~/x && ssh mycluster \"scancel -u user1\"",
        "ssh mycluster bash <<'EOF'\ncd projects/thesis\nsbatch a.sh\nEOF",
        "ssh -O exit mycluster",
        "ssh -O stop mycluster",
        "ssh mycluster rm -rf projects",
        "rsync -a --delete out/ mycluster:projects/thesis/",
        "timeout 60 ssh mycluster srun -n 4 hostname",
        "nice -n 10 ssh node7.hpc.example.edu salloc -N1",
        "JID=$(ssh mycluster sbatch --parsable x.sh)",
        "for f in a b; do ssh mycluster sbatch $f; done",
        "if true; then ssh mycluster scancel 5; fi",
        "(ssh mycluster sbatch x.sh)",
        "bash -c 'ssh mycluster sbatch x.sh'",
        "sudo ssh mycluster sbatch x",
        "xargs ssh mycluster sbatch < f",
        "echo 'sbatch x.sh' | ssh mycluster bash",
        "X=$(date) ssh mycluster sbatch x.sh",
    ]
    hint = [
        "ssh mycluster squeue --me",
        "ssh -o BatchMode=yes -o ControlMaster=no mycluster 'ls ~'",
        "rsync -a mycluster:projects/thesis/data/x.csv /tmp/",
        "scp mycluster:file.txt .",
        "ssh -O check mycluster",
    ]
    allow = [
        "grep -n sbatch notes/CLUSTER_INSTRUCTIONS.txt",
        "sed -i '' 's/--time=24/--time=48/' cluster/submit_check.sh",
        f"python3 {TOOL_PATH} submit run1 job.sh --ntasks 4 --time 1:00:00 --why 'a test run'",
        "cat CLUSTER_INSTRUCTIONS.txt | grep 'sbatch results'",
        "git commit -m 'mycluster sbatch scripts' -- cluster/",
        "echo 'ssh mycluster then sbatch' > notes.txt",
        "rm -rf build && ls mycluster_notes",
        "ssh github.com sbatch",
        "ssh mycluster2 sbatch x.sh",
        "ssh hpc.example.edu.evil sbatch x.sh",
        "python3 cluster.py cancel 123",
    ]
    bad = 0
    for c in deny:
        v = judge(c, host)
        if not v or v[0] != "deny":
            bad += 1; print("SHOULD DENY:", repr(c), v)
    for c in hint:
        v = judge(c, host)
        if not v or v[0] != "hint":
            bad += 1; print("SHOULD HINT:", repr(c), v)
    for c in allow:
        v = judge(c, host)
        if v:
            bad += 1; print("SHOULD PASS:", repr(c), v)
    print(f"guard selftest: {len(deny) + len(hint) + len(allow) - bad} of {len(deny) + len(hint) + len(allow)} ok")
    return bad


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        sys.exit(1 if selftest() else 0)
    main()
