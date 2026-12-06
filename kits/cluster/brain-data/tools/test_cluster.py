#!/usr/bin/env python3
"""Tests for cluster.py and its hooks against a fake site file and a fake cluster: a fake ssh runs each command in a
scratch "cluster home" with fake sbatch, squeue, sacct, scancel, seff and du on its PATH. Nothing here touches a real
cluster, the network, or the brain's own cluster-agent folder (every run points CLUSTER_STATE at a scratch folder).

    python3 test_cluster.py

The fake ssh and rsync are Python scripts, handed to cluster.py as [python, script] (Windows runs only .exe files
directly). The fake cluster behind them is bash: commands run in bash, with fake sbatch and friends as bash scripts.
On Windows that is Git Bash, and paths the fake cluster sees are in its form (/c/Users/...). Where bash is missing the
tests that need it are skipped with that reason, and the ones that need no fake cluster (not set up, the guard) still
run.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "cluster.py")
HOOKS = os.path.join(os.path.dirname(HERE), "hooks", "cluster")
UP = os.path.dirname(os.path.dirname(HERE))         # brain-data/tools/ -> the kit folder, or the brain folder once installed
PY = sys.executable
TOOL_CMD = "python3 /x/brain-data/tools/cluster.py"     # how a session calls the tool (the hooks match tools/cluster.py)
ROOTS = []                                           # scratch folders, removed at the end


def example_site():
    """site.example.json: beside the kit's folders in the repository, beside the site file once installed."""
    for p in (os.path.join(UP, "site.example.json"),
              os.path.join(UP, "local", "agents_work", "cluster-agent", "site.example.json")):
        if os.path.isfile(p):
            return p
    return None
HOST = "testcluster"


def find_bash():
    """bash for the fake cluster; on Windows Git Bash, never System32\\bash.exe (the WSL launcher)."""
    if os.name != "nt":
        return shutil.which("bash")
    cands = []
    git = shutil.which("git")
    if git:
        top = os.path.dirname(os.path.dirname(os.path.realpath(git)))      # <Git>\cmd\git.exe -> <Git>
        cands += [os.path.join(top, "bin", "bash.exe"), os.path.join(os.path.dirname(top), "bin", "bash.exe")]
    for pf in (os.environ.get("ProgramW6432"), os.environ.get("ProgramFiles")):
        if pf:
            cands.append(os.path.join(pf, "Git", "bin", "bash.exe"))
    found = shutil.which("bash")
    if found and "system32" not in found.lower():
        cands.append(found)
    return next((c for c in cands if os.path.isfile(c)), None)


BASH = find_bash()


def rp(path):
    """A local path as the fake cluster's shell sees it: the path itself, or on Windows Git Bash's /c/Users/... form.
    Cluster paths are POSIX, so the tests build them with this and never with os.path.join."""
    if os.name != "nt":
        return path
    p = path.replace("\\", "/")
    return "/" + p[0].lower() + p[2:] if re.match(r"^[A-Za-z]:/", p) else p


# fake ssh: -O check -> up unless <fake>/DOWN; otherwise the last argument runs as a bash command in the fake home with
# the fake Slurm programs first on PATH (stdin passes through, as push-repo needs)
FAKE_SSH = r'''import os, subprocess, sys
F = os.environ["FAKE"]
a = sys.argv[1:]
down = os.path.exists(os.path.join(F, "DOWN"))
if a and a[0] == "-O":
    sys.exit(255 if down else 0)
if down:
    sys.stderr.write("Could not resolve hostname\n")
    sys.exit(255)
env = dict(os.environ, FAKE=os.environ["FAKE_RP"], FAKE_NATIVE=F)
script = 'cd "$FAKE/home" && export HOME="$PWD" PATH="$FAKE/bin:$PATH" && exec bash -c "$1"'
sys.exit(subprocess.run([os.environ["FAKE_BASH"], "-c", script, "ssh", a[-1]], env=env).returncode)
'''
# fake rsync -a SRC DST, laid out as rsync lays it out: SRC/ copies the folder's contents into DST; SRC without the
# slash lands inside DST as DST/<name>; a file goes into DST when DST is a folder, else becomes DST
FAKE_RSYNC = r'''import os, re, shutil, sys
F = os.environ["FAKE"]
def side(p):
    m = re.match(r"^(?:[^@/:]+@)?testcluster:(.*)$", p)
    return os.path.join(F, "home", *[x for x in m.group(1).split("/") if x]) if m else p
src, dst = sys.argv[-2], sys.argv[-1]
contents = src.endswith("/")
src, dst = side(src), side(dst)
if os.path.isdir(src):
    shutil.copytree(src, dst if contents else os.path.join(dst, os.path.basename(src.rstrip("/\\"))),
                    dirs_exist_ok=True)
elif os.path.isfile(src):
    shutil.copy2(src, os.path.join(dst, os.path.basename(src)) if os.path.isdir(dst) else dst)
else:
    sys.stderr.write("rsync: link_stat %s failed: No such file or directory\n" % src)
    sys.exit(23)
'''
# queue lines: id|name|state|elapsed|limit|cpus|partition|workdir ; sacct lines: id|name|state|elapsed|exit|workdir|limit|submitline
FAKE_SLURM = r'''import os, sys
sys.stdout.reconfigure(newline="\n")
F = os.environ.get("FAKE_NATIVE") or os.environ["FAKE"]; me = sys.argv[1]; a = sys.argv[2:]
def rows(name):
    p = os.path.join(F, name)
    return [l.rstrip("\n").split("|") for l in open(p) if l.strip()] if os.path.exists(p) else []
if me == "squeue":
    fmt = a[a.index("-o") + 1] if "-o" in a else "%i|%T"
    keys = {"i": 0, "j": 1, "T": 2, "M": 3, "l": 4, "C": 5, "P": 6, "Z": 7, "t": 2}
    for r in rows("queue"):
        out = fmt
        for k, i in keys.items():
            for w in ("%" + k, "%.12" + k, "%.9" + k, "%.20" + k, "%.2" + k, "%.6" + k):
                out = out.replace(w, r[i] if i < len(r) else "")
        print(out.replace("%R", ""))
else:
    fmt = [x for x in a if x.startswith("--format=")]
    cols = fmt[0].split("=", 1)[1].split(",") if fmt else ["JobID", "State"]
    keys = {"JobID": 0, "JobName": 1, "State": 2, "Elapsed": 3, "ExitCode": 4, "WorkDir": 5, "Timelimit": 6,
            "SubmitLine": 7, "NCPUS": 0, "End": 0}
    want = a[a.index("-j") + 1].split(",") if "-j" in a else None
    for r in rows("sacct"):
        if want and r[0] not in want:
            continue
        print("|".join(r[keys[c.split("%")[0]]] for c in cols))
'''
BIN = {
    "sbatch": r'''#!/bin/bash
echo "$(pwd)|$@" >> "$FAKE/sbatch_calls"
for a in "$@"; do [ "$a" = "--test-only" ] && { echo "sbatch: Job would start at now" >&2; exit 0; }; done
n=$(( $(wc -l < "$FAKE/sbatch_calls") + 1000 )); echo "$n"
''',
    "scancel": '#!/bin/bash\necho "$@" >> "$FAKE/scancel_calls"\n',
    "seff": '#!/bin/bash\necho "CPU Efficiency: 99%"\n',
    "du": '#!/bin/bash\ns=$(cat "$FAKE/du_bytes" 2>/dev/null || echo 2048); echo "$s	${@: -1}"\n',
    "hostname": '#!/bin/bash\necho testcluster-fake\n',
}
SLURM_SHIM = '#!/bin/bash\nexec "$FAKE_PY" "$FAKE/fake_slurm.py" {} "$@"\n'


def fake_site(root, **over):
    """The fake site file: every field the kit reads, with made-up values."""
    s = {"name": "TestCluster", "host": HOST, "login": "", "other_host_names": ["login.testcluster.example.org"],
         "connection": "shared", "vpn": "connect the test VPN", "login_step": f"run `ssh {HOST}`", "account": "",
         "partitions": ["main", "gpu", "mem"], "default_partition": "main", "gpu_partitions": ["gpu"],
         "max_hours": 72, "budget_job_hours": 0, "budget_window": "day", "remote_root": "agent_runs",
         "julia": "julia-1.11.6/bin/julia", "setup_lines": ["module load openmpi", "export OMP_NUM_THREADS=1"],
         "scratch": "/scratch/$USER", "disk_allowance": "about 1 TB", "big_fetch_dir": os.path.join(root, "nodisk"),
         "big_fetch_gb": 1, "ssh_sessions": 6}
    s.update(over)
    return s


passed = failed = skipped = 0


def check(name, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name, str(extra)[:600])


def skip(name, why):
    global skipped
    skipped += 1
    print(f"SKIP: {name} ({why})")


class Fake:
    def __init__(self, budget=None, site=True, **site_over):
        # the long form of the path (Windows hands out 8.3 short names like RUNNER~1, which a cluster path refuses)
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="cluster_test_"))
        ROOTS.append(self.root)
        self.home = os.path.join(self.root, "home")
        self.state = os.path.join(self.root, "state")
        os.makedirs(os.path.join(self.root, "bin"))
        os.makedirs(self.home)
        if site:
            os.makedirs(self.state)
        for name, body in (("fake_ssh.py", FAKE_SSH), ("fake_rsync.py", FAKE_RSYNC), ("fake_slurm.py", FAKE_SLURM)):
            self.write(os.path.join(self.root, name), body)
        for name, body in BIN.items():
            self.write(os.path.join(self.root, "bin", name), body, exe=True)
        for name in ("squeue", "sacct"):
            self.write(os.path.join(self.root, "bin", name), SLURM_SHIM.format(name), exe=True)
        self.env = {**os.environ, "FAKE": self.root, "FAKE_RP": rp(self.root), "FAKE_BASH": BASH or "bash",
                    "FAKE_PY": rp(PY), "CLUSTER_STATE": self.state,
                    "CLUSTER_SSH": json.dumps([PY, os.path.join(self.root, "fake_ssh.py")]),
                    "CLUSTER_RSYNC": json.dumps([PY, os.path.join(self.root, "fake_rsync.py")]),
                    "CLUSTER_AGENT": "tester", "CLUSTER_CAFFEINATE": "/nonexistent", "PYTHONDONTWRITEBYTECODE": "1"}
        if site:
            if budget is not None:
                site_over.setdefault("budget_job_hours", float(budget))
            self.set_site(**site_over)

    def set_site(self, **over):
        p = os.path.join(self.state, "site.json")
        cur = json.load(open(p)) if os.path.exists(p) else fake_site(self.root)
        cur.update(over)
        json.dump(cur, open(p, "w"), indent=1)

    def write(self, path, body, exe=False):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", newline="\n") as fh:       # LF on Windows too: bash reads these
            fh.write(body)
        if exe:
            os.chmod(path, 0o755)

    def run(self, *args):
        r = subprocess.run([PY, TOOL, *args], capture_output=True, text=True, env=self.env, timeout=120)
        return r.returncode, r.stdout + r.stderr

    def hook(self, name, payload, env=None):
        r = subprocess.run([PY, os.path.join(HOOKS, name)], input=payload if isinstance(payload, str) else json.dumps(payload),
                           capture_output=True, text=True, env=env or self.env, timeout=30)
        return r.stdout

    def calls(self, name):
        p = os.path.join(self.root, name)
        return open(p).read().splitlines() if os.path.exists(p) else []

    def lines(self, name, rows):
        with open(os.path.join(self.root, name), "w", newline="\n") as fh:
            fh.write("".join("|".join(r) + "\n" for r in rows))


JOB = ("#!/bin/bash\n#SBATCH --partition=main\n#SBATCH --nodes=1\n#SBATCH --ntasks=250\n#SBATCH --cpus-per-task=1\n"
       "#SBATCH --mem=125000\n#SBATCH --time=10:00:00\n"
       "cd \"$SLURM_SUBMIT_DIR\"\n~/julia-1.11.6/bin/julia code/run.jl\n")


def staged(f, run="r1", body=JOB, base=None):
    base = base or os.path.join(f.home, "agent_runs", run)
    f.write(os.path.join(base, "job.sh"), body)
    f.write(os.path.join(base, "code", "run.jl"), "println(1)\n")
    f.write(os.path.join(f.home, "julia-1.11.6", "bin", "julia"), "#!/bin/bash\necho ok\n", exe=True)
    return base


def jid_of(out):
    return out.split("submitted job ")[1].split()[0]


# ---- not set up: no fake cluster needed -----------------------------------------------------------------------------

VERBS = [["check"], ["site"], ["push", ".", "r1"], ["push-repo", ".", "r1"], ["env"], ["lint", "r1", "job.sh"],
         ["submit", "r1", "job.sh", "--why", "a test of the setup gate"], ["resubmit", "5", "--why", "a test again"],
         ["pull", "projects/thesis"], ["wait", "5"], ["run", "ls"], ["disk"], ["settle", "ab", "none"],
         ["cancel", "5"], ["status"], ["job", "5"], ["count", "x"], ["errors", "x"], ["ls"], ["tail", "x"],
         ["watch"], ["fetch", "x", "y"], ["ledger"]]


def hook_payloads():
    return [
        ("cluster_guard.py", {"tool_name": "Bash", "tool_input": {"command": f"ssh {HOST} sbatch x.sh"}}),
        ("cluster_news.py", {"session_id": "S", "prompt": "how are the slurm jobs on testcluster?"}),
        ("cluster_record.py", {"tool_name": "Bash", "session_id": "S", "tool_input": {"command": f"{TOOL_CMD} submit r1 j.sh"},
                               "tool_response": {"stdout": "submitted job 1001 (request ab12cd34)"}}),
        ("cluster_stage.py", {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": "/",
                              "tool_input": {"command": f"{TOOL_CMD} submit r1 j.sh --why 'x y z w v'"}}),
        ("cluster_stage.py", {"hook_event_name": "PostToolUse", "tool_name": "Bash", "cwd": "/", "session_id": "S",
                              "tool_input": {"command": f"{TOOL_CMD} wait 1001"},
                              "tool_response": {"stdout": "all ended:", "stderr": ""}}),
        ("cluster_stop.py", {"session_id": "S"}),
    ]


def t_not_set_up():
    f = Fake(site=False)
    for argv in VERBS:
        rc, out = f.run(*argv)
        lines = [l for l in out.splitlines() if l.strip()]
        check(f"not set up: {argv[0]} refuses with one line", rc == 5 and len(lines) == 1 and
              "kit setup cluster" in lines[0], out)
    for name, payload in hook_payloads():
        out = f.hook(name, payload, env={**f.env, "CLUSTER_PS_OUTPUT": ""})
        check(f"not set up: {name} silent", out == "", out)
    check("not set up: nothing written", not os.path.exists(f.state), os.listdir(f.root))
    # a site file that still holds the example's placeholders is not set up either
    os.makedirs(f.state)
    if example_site():
        shutil.copy(example_site(), os.path.join(f.state, "site.json"))
        rc, out = f.run("check")
        check("example site (placeholders) is not set up", rc == 5 and "placeholder" in out, out)
    else:
        skip("example site is not set up", "no site.example.json beside the kit or the site file")
    open(os.path.join(f.state, "site.json"), "w").write("{not json")
    rc, out = f.run("ledger")
    check("broken site file is not set up", rc == 5 and "JSON" in out, out)
    json.dump({"name": "x", "host": "y"}, open(os.path.join(f.state, "site.json"), "w"))
    rc, out = f.run("ledger")
    check("site without partitions is not set up", rc == 5 and "partitions" in out, out)
    for name, payload in hook_payloads():
        out = f.hook(name, payload, env={**f.env, "CLUSTER_PS_OUTPUT": ""})
        check(f"incomplete site: {name} silent", out == "", out)
    check("incomplete site: nothing written", os.listdir(f.state) == ["site.json"], os.listdir(f.state))


def t_not_set_up_in_a_brain_folder():
    """The kit as it lands in a brain folder, with no CLUSTER_STATE: the line names <brain>/brain.py, and the state
    folder is <brain>/local/agents_work/cluster-agent."""
    root = tempfile.mkdtemp(prefix="cluster_brain_")
    ROOTS.append(root)
    brain = os.path.join(root, "MyBrain")
    # only the kit's own files: in an installed brain, brain-data holds much else
    os.makedirs(os.path.join(brain, "brain-data", "tools"))
    shutil.copy(TOOL, os.path.join(brain, "brain-data", "tools", "cluster.py"))
    shutil.copytree(HOOKS, os.path.join(brain, "brain-data", "hooks", "cluster"),
                    ignore=shutil.ignore_patterns("__pycache__"))
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLUSTER_")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    tool = os.path.join(brain, "brain-data", "tools", "cluster.py")
    r = subprocess.run([PY, tool, "ledger"], capture_output=True, text=True, env=env, timeout=60)
    want = f"python {os.path.join(brain, 'brain.py')} kit setup cluster"
    check("brain folder: the line names this brain's setup command", r.returncode == 5 and want in r.stdout, r.stdout)
    check("brain folder: no local/ made", not os.path.exists(os.path.join(brain, "local")))
    st = os.path.join(brain, "local", "agents_work", "cluster-agent")
    os.makedirs(st)
    s = fake_site(root, budget_job_hours=12)
    json.dump(s, open(os.path.join(st, "site.json"), "w"))
    r = subprocess.run([PY, tool, "ledger"], capture_output=True, text=True, env=env, timeout=60)
    check("brain folder: the site file there is found", r.returncode == 0 and "budget 12 job-hours" in r.stdout, r.stdout)
    r = subprocess.run([PY, os.path.join(brain, "brain-data", "hooks", "cluster", "cluster_guard.py")],
                       input=json.dumps({"tool_name": "Bash", "tool_input": {"command": f"ssh {HOST} scancel 5"}}),
                       capture_output=True, text=True, env=env, timeout=30)
    check("brain folder: the guard reads the site there", '"deny"' in r.stdout, r.stdout)


def t_example_site():
    if not example_site():
        skip("t_example_site", "no site.example.json beside the kit or the site file")
        return
    ex = json.load(open(example_site()))
    fields = [k for k in ex if not k.startswith("_")]
    check("example: every field has a comment", all(f"_about_{k}" in ex for k in fields),
          [k for k in fields if f"_about_{k}" not in ex])
    check("example: every field the tool reads is in it", set(fields) == set(fake_site("/x")), set(fields) ^ set(fake_site("/x")))


# ---- with the fake cluster ------------------------------------------------------------------------------------------

def t_connection_and_off():
    f = Fake()
    rc, out = f.run("check")
    check("check up", rc == 0 and "testcluster-fake" in out, out)
    open(os.path.join(f.root, "DOWN"), "w").close()
    rc, out = f.run("ls", ".")
    check("down -> exit 2, nothing sent", rc == 2 and "the user must connect the test VPN, then run `ssh testcluster`"
          in out, out)
    os.remove(os.path.join(f.root, "DOWN"))
    open(os.path.join(f.state, "OFF"), "w").close()
    rc, out = f.run("check")
    check("OFF -> exit 4", rc == 4, out)


def t_direct_connection():
    f = Fake(connection="direct", login="tester")
    rc, out = f.run("check")
    check("direct: check up", rc == 0 and "testcluster-fake" in out, out)
    open(os.path.join(f.root, "DOWN"), "w").close()
    rc, out = f.run("check")
    check("direct: down -> exit 2", rc == 2 and "the user must" in out, out)


def t_site_values():
    f = Fake("100", account="acct1")
    staged(f)
    rc, out = f.run("site")
    check("site verb prints the site", rc == 0 and "TestCluster" in out and "acct1" in out and "module load openmpi" in out
          and "100 job-hours per 24 h" in out, out)
    rc, out = f.run("submit", "r1", "job.sh", "--why", "account from the site file")
    last = f.calls("sbatch_calls")[-1]
    check("account passed to sbatch", rc == 0 and "--account=acct1" in last, (out, last))
    f.write(os.path.join(f.home, "agent_runs", "r1", "acc.sh"), JOB.replace("#SBATCH --nodes=1", "#SBATCH --account=own"))
    f.run("submit", "r1", "acc.sh", "--why", "the script names its own account")
    check("the script's own account is kept", "--account" not in f.calls("sbatch_calls")[-1], f.calls("sbatch_calls"))
    f.set_site(partitions=["short"], default_partition="short", max_hours=12)
    rc, out = f.run("lint", "r1", "job.sh")
    check("partitions come from the site", rc == 3 and "'main' is not one of ['short']" in out, out)
    rc, out = f.run("lint", "r1", "job.sh", "--time", "13:00:00")
    check("max_hours comes from the site", rc == 3 and "12 h partition limit" in out, out)
    rc, out = f.run("ledger")
    check("ledger works with a site", rc == 0, out)


def t_budget():
    f = Fake()
    staged(f)
    sub = ["submit", "r1", "job.sh", "--why", "test of the budget gate"]
    rc, out = f.run(*sub)
    check("budget 0 -> refused", rc == 3 and "0 left" in out.replace(".0 of", " of"), out)
    check("refused -> no sbatch call", f.calls("sbatch_calls") == [])
    f.set_site(budget_job_hours=100)
    rc, out = f.run(*sub[:-2], "--why", "short")
    check("--why too short", rc == 3, out)
    rc, out = f.run(*sub, "--test-only")
    check("test-only", rc == 0 and "nothing was queued" in out and "10.0 job-hours" in out, out)
    rc, out = f.run(*sub, "--arg", "2")
    check("script time 10 h, size ignored", rc == 0 and "10.0 job-hours" in out and "left 90.0" in out, out)
    last = f.calls("sbatch_calls")[-1]
    check("script and arg passed, no forced time", last.endswith("job.sh 2") and "--time" not in last, last)
    rc, out = f.run(*sub, "--ntasks", "500", "--time", "48:00:00")
    check("--time overrides: 48 h, 500 tasks cost the same", rc == 0 and "48.0 job-hours" in out and "left 42.0" in out, out)
    rc, out = f.run(*sub, "--time", "2-00:00:00")
    check("48 h with 42 left -> refused", rc == 3 and "42.0 of 100 left" in out, out)
    # the window: requests older than 24 h no longer count
    rows = [json.loads(l) for l in open(os.path.join(f.state, "ledger.jsonl"))]
    old = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - 25 * 3600))
    for r in rows:
        r["ts"] = old
    open(os.path.join(f.state, "ledger.jsonl"), "w").write("".join(json.dumps(r) + "\n" for r in rows))
    rc, out = f.run("ledger")
    check("older than a day frees the budget", "100.0 left" in out, out)
    f.set_site(budget_window="week")
    rc, out = f.run("ledger")
    check("per week window", "per 168 h" in out and "42.0 left" in out, out)
    for bad, what in [(["--time", "48:00"], "minutes:seconds"), (["--time", "4-00:00:00"], "72 h"),
                      (["--arg", "2;rm"], "script argument")]:
        rc, out = f.run(*sub, *bad)
        check(f"refused: {what}", rc == 3 and what in out, out)
    rc, out = f.run("submit", "../x", "job.sh", "--why", "bad run name here")
    check("bad run name refused", rc == 3, out)
    rc, out = f.run("submit", "r1", "../job.sh", "--why", "path escape attempt")
    check("script outside the folder refused", rc == 3, out)
    f.write(os.path.join(f.home, "agent_runs", "r1", "notime.sh"), JOB.replace("#SBATCH --time=10:00:00\n", ""))
    rc, out = f.run("submit", "r1", "notime.sh", "--why", "a script with no time limit")
    check("no time limit -> refused", rc == 3 and "give --time" in out, out)


def t_lint():
    f = Fake()
    for body, what in [
        (JOB.replace("--nodes=1", "--array=1-10"), "job array"),
        (JOB.replace("--partition=main", "--partition=main --array=1-100"), "job array"),
        (JOB.replace("--nodes=1", "--nodes=1 --exclusive"), "exclusive"),
        (JOB + "sbatch other.sh\n", "submits more jobs"),
        (JOB + "rm -rf data\n", "rm -r"),
        (JOB.replace("--partition=main", "--partition=bogus"), "partition"),
        (JOB.replace("code/run.jl", "code/missing.jl"), "missing.jl"),
    ]:
        staged(f, "lint", body)
        rc, out = f.run("lint", "lint", "job.sh")
        check(f"lint catches {what}", rc == 3 and what.split()[0] in out, out)
    staged(f, "lint", JOB)
    rc, out = f.run("lint", "lint", "job.sh", "--time", "24:00:00")
    check("clean script passes lint", rc == 0 and "lint: ok" in out, out)
    staged(f, "lint", JOB.replace("cd ", 'echo "Usage: sbatch job.sh <n> (table in gen_missing.jl)" >&2\n'
                                  '[ -z "$1" ] && { echo "run with sbatch" >&2; exit 1; }\ncd '))
    rc, out = f.run("lint", "lint", "job.sh")
    check("a usage message naming sbatch and a .jl is not code", rc == 0, out)
    staged(f, "lint", JOB.replace("julia code/run.jl", "julia code/run.jl > out.txt"))
    rc, out = f.run("lint", "lint", "job.sh")
    check("an output file is not checked", rc == 0, out)
    staged(f, "lint", JOB.replace("\n", "\r\n"))
    rc, out = f.run("lint", "lint", "job.sh")
    check("lint catches Windows line endings", rc == 3 and "CRLF" in out, out)


CLONE = "projects/thesis"              # a cluster path: POSIX, whatever this machine is


def clone(f):
    base = os.path.join(f.home, *CLONE.split("/"))
    f.write(os.path.join(base, "cluster", "submit.sh"), JOB.replace("code/run.jl", "cluster/gen.jl"))
    f.write(os.path.join(base, "cluster", "gen.jl"), "1\n")
    f.write(os.path.join(f.home, "julia-1.11.6", "bin", "julia"), "#!/bin/bash\n", exe=True)
    return base


def t_clone_resubmit_cancel():
    f = Fake("100")
    base = clone(f)
    rc, out = f.run("submit", CLONE, "cluster/submit.sh", "--why", "capture run in the clone", "--arg", "2")
    check("clone submit, no listing needed", rc == 0 and "submitted job" in out, out)
    last = f.calls("sbatch_calls")[-1]
    check("sbatch ran in the clone root", last.startswith(rp(base) + "|") and last.endswith("cluster/submit.sh 2"), last)
    ours = jid_of(out)
    rc, out = f.run("lint", CLONE.replace("/", "\\"), "cluster\\submit.sh")
    check("a backslash in a place or script path means /", rc == 0 and "lint: ok" in out, out)
    rc, out = f.run("resubmit", ours, "--why", "time limit hit, continue")
    check("resubmit ours from the ledger", rc == 0 and "submitted job" in out and
          f.calls("sbatch_calls")[-1].endswith("cluster/submit.sh 2"), out)
    # one of the user's own jobs, known only to sacct
    f.lines("sacct", [["5550001", "capture", "TIMEOUT", "2-00:00:00", "0:0", rp(base), "2-00:00:00",
                       "sbatch --time=48:00:00 cluster/submit.sh 4"]])
    rc, out = f.run("resubmit", "5550001", "--why", "capture hit its limit, continue")
    last = f.calls("sbatch_calls")[-1]
    check("resubmit the user's job from its submit line", rc == 0 and last.startswith(rp(base) + "|") and
          "--time=48:00:00" in last and last.endswith("cluster/submit.sh 4") and "48.0 job-hours" in out, (out, last))
    rc, out = f.run("ledger")
    check("ledger: 10 + 10 + 48", "68.0 requested" in out, out)
    rc, out = f.run("cancel", "5550001")
    check("cancel of a job not ours needs --why", rc == 3 and f.calls("scancel_calls") == [], out)
    rc, out = f.run("cancel", "5550001", "--why", "the user asked to stop the capture run")
    check("cancel with --why", rc == 0 and f.calls("scancel_calls") == ["5550001"], out)
    rc, out = f.run("cancel", ours)
    check("cancel ours", rc == 0, out)


def t_pull():
    f = Fake("100")
    base = clone(f)
    upstream = os.path.join(f.root, "up.git")
    g = lambda d, *a: subprocess.run(["git", "-C", d, "-c", "user.email=t@t", "-c", "user.name=t", *a],
                                     capture_output=True, text=True)
    g(base, "init", "-q"); g(base, "add", "."); g(base, "commit", "-qm", "one")
    subprocess.run(["git", "clone", "-q", "--bare", base, upstream])
    g(base, "remote", "add", "origin", upstream); g(base, "fetch", "-q", "origin")
    g(base, "branch", "-q", "--set-upstream-to=origin/" + g(base, "branch", "--show-current").stdout.strip())
    work = os.path.join(f.root, "work")
    subprocess.run(["git", "clone", "-q", upstream, work])
    open(os.path.join(work, "cluster", "new.jl"), "w").write("2\n")
    g(work, "add", "."); g(work, "commit", "-qm", "add a file"); g(work, "push", "-q")
    f.lines("queue", [["5550001", "capture", "RUNNING", "1:00", "2-00:00:00", "250", "main", rp(base)]])
    rc, out = f.run("pull", CLONE)
    check("new file only: pulls beside a running job", rc == 0 and os.path.exists(os.path.join(base, "cluster", "new.jl")), out)
    open(os.path.join(work, "cluster", "gen.jl"), "w").write("changed\n")
    g(work, "commit", "-qam", "change gen"); g(work, "push", "-q")
    rc, out = f.run("pull", CLONE)
    check("a change under a running job is refused", rc == 3 and "5550001" in out and "gen.jl" in out, out)
    rc, out = f.run("pull", CLONE, "--anyway")
    check("--anyway pulls", rc == 0 and open(os.path.join(base, "cluster", "gen.jl")).read() == "changed\n", out)
    rc, out = f.run("pull", "r1")
    check("pull refuses a run folder", rc == 3, out)


def t_wait_run_disk():
    f = Fake("100")
    f.lines("queue", [])
    f.lines("sacct", [["11", "a", "COMPLETED", "1:00:00", "0:0", "", "", ""], ["12", "b", "TIMEOUT", "10:00:00", "0:0", "", "", ""]])
    rc, out = f.run("wait", "11", "12", "--every", "1")
    check("wait returns with next steps", rc == 0 and "11 COMPLETED" in out and "12 TIMEOUT" in out and "resubmit" in out, out)
    f.lines("queue", [["13", "c", "RUNNING", "0:10", "1:00:00", "4", "main", ""]])
    rc, out = f.run("wait", "13", "--every", "1", "--max-hours", "0.0005")
    check("wait gives up after --max-hours", rc == 1 and "RUNNING" in out, out)
    # a drop while waiting: wait rides through it and finishes once the connection is back
    open(os.path.join(f.root, "DOWN"), "w").close()
    f.lines("queue", [])
    p = subprocess.Popen([PY, TOOL, "wait", "11", "--every", "1"], env=f.env, stdout=subprocess.PIPE, text=True)
    time.sleep(3)
    os.remove(os.path.join(f.root, "DOWN"))
    out = p.communicate(timeout=60)[0]
    check("wait rides through a drop", p.returncode == 0 and "waiting for the user" in out and "connection back" in out
          and "11 COMPLETED" in out, out)
    rc, out = f.run("run", "echo hello; ls")
    check("run a small command", rc == 0 and "hello" in out, out)
    for bad in ["sbatch x.sh", "cd a && scancel 5", "rm -rf data", "rm -r x", "srun -n 2 hostname", "rm -f -r data",
                "rm -R data", "rm --recursive data"]:
        rc, out = f.run("run", bad)
        check(f"run refuses {bad!r}", rc == 3, out)
    rc, out = f.run("run", "rm old.txt; echo sbatching-free")
    check("run allows single-file rm", rc == 0, out)
    rc, out = f.run("disk")
    check("disk", rc == 0 and "1 TB" in out, out)


def t_unknown_settle():
    f = Fake("100")
    staged(f)
    f.write(os.path.join(f.root, "bin", "sbatch"), '#!/bin/bash\ntouch "$FAKE/DOWN"; exit 255\n', exe=True)
    rc, out = f.run("submit", "r1", "job.sh", "--why", "connection drop mid-submit")
    check("lost outcome -> unknown", rc == 1 and "unknown" in out, out)
    rid = [json.loads(l) for l in open(os.path.join(f.state, "ledger.jsonl"))][-1]["rid"]
    os.remove(os.path.join(f.root, "DOWN"))
    rc, out = f.run("ledger")
    check("unknown counts", "10.0 requested" in out, out)
    f.run("settle", rid, "none")
    rc, out = f.run("ledger")
    check("settle none frees it", "0.0 requested" in out, out)


def t_request_without_outcome():
    """A request whose process ended before sbatch answered has only its request row: settle clears it, and after a
    week it no longer keeps the watcher polling."""
    f = Fake("100")
    json.dump({"777": {"state": "COMPLETED", "ts": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())}},
              open(os.path.join(f.state, "jobs.json"), "w"))
    with open(os.path.join(f.state, "ledger.jsonl"), "w") as fh:
        fh.write(json.dumps({"ts": "2026-01-01T10:00:00+00:00", "agent": "t", "event": "request", "rid": "old1",
                             "job_hours": 4.0}) + "\n")
        fh.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()), "agent": "t",
                             "event": "request", "rid": "new1", "job_hours": 4.0}) + "\n")
    open(os.path.join(f.root, "DOWN"), "w").close()
    rc, out = f.run("watch")
    check("an unresolved request from today keeps the watcher polling", rc == 2, out)
    rc, out = f.run("settle", "new1", "none")
    check("a request with no outcome can be settled", rc == 0, out)
    rc, out = f.run("watch")
    check("a request older than a week no longer keeps the watcher polling", rc == 0, out)
    rc, out = f.run("settle", "old1", "none")
    check("the old one can be settled too", rc == 0, out)


def t_wait_unknown_job():
    f = Fake("100")
    f.lines("queue", [])
    f.lines("sacct", [])
    rc, out = f.run("wait", "99", "--every", "1", "--max-hours", "0.003")
    check("wait on a job neither squeue nor sacct knows ends GONE", rc == 0 and "99 GONE" in out, out)


def t_watch_and_hooks():
    f = Fake("100")
    staged(f)
    sess = "sess-A"
    rc, out = f.run("submit", "r1", "job.sh", "--why", "watch test submission", "--time", "4:00:00")
    jid = jid_of(out)
    other = f.hook("cluster_record.py", {"tool_name": "Bash", "session_id": sess, "cwd": "/x",
                                         "tool_input": {"command": "python3 cluster.py submit r1 job.sh"},
                                         "tool_response": {"stdout": out}})
    check("record hook ignores another program's cluster.py", other == "" and
          not os.path.exists(os.path.join(f.state, "owners.jsonl")), other)
    rec = f.hook("cluster_record.py", {"tool_name": "Bash", "session_id": sess, "cwd": "/x",
                                       "tool_input": {"command": f"{TOOL_CMD} submit r1 job.sh ..."},
                                       "tool_response": {"stdout": out}})
    check("record hook writes owner", jid in open(os.path.join(f.state, "owners.jsonl")).read() and "recorded" in rec, rec)
    f.lines("queue", [["5550001", "capture", "RUNNING", "1:00", "2-00:00:00", "250", "main", "/x"],
                      [jid, "job.sh", "PENDING", "0:00", "4:00:00", "4", "main", "/y"]])
    news = f.hook("cluster_news.py", {"session_id": sess, "prompt": "keep going with the proof"})
    check("first prompt: nothing yet", news == "", news)
    rc, out = f.run("watch")
    news = f.hook("cluster_news.py", {"session_id": sess, "prompt": "keep going with the proof"})
    check("owner hears its job", f"job {jid}" in news and "PENDING" in news and "5550001" not in news, news)
    check("other session silent", f.hook("cluster_news.py", {"session_id": "B", "prompt": "keep going"}) == "")
    check("cluster expansion silent", f.hook("cluster_news.py", {"session_id": "B", "prompt": "a cluster expansion"}) == "")
    f.lines("queue", [])
    f.lines("sacct", [["5550001", "capture", "COMPLETED", "1-08:00:00", "0:0", "", "", ""],
                      [jid, "job.sh", "TIMEOUT", "4:00:00", "0:0", "", "", ""]])
    f.run("watch")
    news = f.hook("cluster_news.py", {"session_id": sess, "prompt": "ok"})
    check("owner hears TIMEOUT", "TIMEOUT" in news and "5550001" not in news, news)
    asked = f.hook("cluster_news.py", {"session_id": "C", "prompt": "how are the TestCluster jobs?"})
    check("a prompt naming the cluster: status line with job-hours", "connection up" in asked and
          "96 of 100 job-hours" in asked, asked)
    open(os.path.join(f.root, "DOWN"), "w").close()
    rc, out = f.run("watch")
    check("idle watcher does not poll", rc == 0, out)
    rc, out = f.run("watch", "--force")
    check("forced poll sees the drop", rc == 2, out)


def t_watch_new_submission():
    f = Fake("100")
    staged(f)
    json.dump({"777": {"state": "COMPLETED", "ts": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())}},
              open(os.path.join(f.state, "jobs.json"), "w"))
    rc, out = f.run("submit", "r1", "job.sh", "--why", "a new job after the old ones ended", "--time", "4:00:00")
    jid = jid_of(out)
    f.lines("queue", [[jid, "job.sh", "PENDING", "0:00", "4:00:00", "4", "main", "/y"]])
    f.run("watch")
    known = json.load(open(os.path.join(f.state, "jobs.json")))
    check("watcher polls a job submitted after the old ones ended", known.get(jid, {}).get("state") == "PENDING", known)
    f.lines("queue", [])
    rc, out = f.run("watch")
    known = json.load(open(os.path.join(f.state, "jobs.json")))
    check("a job gone from queue and sacct is marked GONE", rc == 0 and known.get(jid, {}).get("state") == "GONE",
          (out, known))


def t_fetch_and_push():
    f = Fake()
    os.makedirs(os.path.join(f.home, "agent_runs", "r1", "out"))
    open(os.path.join(f.home, "agent_runs", "r1", "out", "a.csv"), "w").write("1,2\n")
    open(os.path.join(f.home, "agent_runs", "r1", "AGENT_RUN.json"), "w").write('{"commit": "abc123"}')
    dest = os.path.join(f.root, "local_out")
    rc, out = f.run("fetch", "agent_runs/r1/out", dest)
    check("small fetch (the folder lands inside the destination, as rsync puts it)",
          rc == 0 and os.path.exists(os.path.join(dest, "out", "a.csv")), out)
    prov = json.load(open(os.path.join(dest, "PROVENANCE.json")))
    check("provenance with commit", prov[0]["code"]["commit"] == "abc123" and prov[0]["source"].startswith("TestCluster:"),
          prov)
    open(os.path.join(f.root, "du_bytes"), "w").write(str(5 << 30))
    rc, out = f.run("fetch", "agent_runs/r1/out", dest + "/big")
    check("big fetch without the disk refused", rc == 3 and "not mounted" in out, out)
    os.makedirs(os.path.join(f.root, "nodisk"))
    rc, out = f.run("fetch", "agent_runs/r1/out", dest + "/big")
    check("big fetch outside big_fetch_dir refused", rc == 3 and "fetch it under" in out, out)
    f.set_site(big_fetch_dir=None)
    rc, out = f.run("fetch", "agent_runs/r1/out", dest + "/big")
    check("big fetch with no big_fetch_dir refused", rc == 3 and "big_fetch_dir" in out, out)
    rc, out = f.run("fetch", "agent_runs/r1/out;rm -rf x", dest)
    check("unsafe remote path refused", rc == 3, out)
    rc, out = f.run("tail", "$(touch pwned)")
    check("tail unsafe path refused", rc == 3 and not os.path.exists(os.path.join(f.home, "pwned")), out)
    repo = os.path.join(f.root, "repo")
    os.makedirs(repo)
    g = lambda *a: subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True)
    g("init", "-q"); open(os.path.join(repo, "x.jl"), "w").write("1\n"); g("add", "x.jl")
    g("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x")
    open(os.path.join(repo, "x.jl"), "w").write("2\n")
    rc, out = f.run("push-repo", repo, "r2")
    check("dirty repo refused", rc == 3 and "uncommitted" in out, out)
    g("checkout", "x.jl")
    g("config", "core.autocrlf", "true")        # Git for Windows' default: a checkout (and git archive) gets CRLF
    rc, out = f.run("push-repo", repo, "r2")
    meta = os.path.join(f.home, "agent_runs", "r2", "AGENT_RUN.json")
    check("clean repo pushed with commit", rc == 0 and os.path.exists(meta), out)
    with open(os.path.join(f.home, "agent_runs", "r2", "x.jl"), "rb") as fh:
        body = fh.read()
    check("push-repo sends the files as committed (LF), whatever core.autocrlf says", body == b"1\n", body)
    src = os.path.join(f.root, "src"); os.makedirs(src); open(os.path.join(src, "a.txt"), "w").write("a")
    rc, out = f.run("push", src, "r3")
    check("push folder", rc == 0 and os.path.exists(os.path.join(f.home, "agent_runs", "r3", "a.txt")), out)


def t_copy_by_tar():
    """push and fetch by tar through ssh (the way on Windows; CLUSTER_COPY=tar anywhere), with no rsync at all."""
    f = Fake()
    f.env["CLUSTER_COPY"] = "tar"
    f.env["CLUSTER_RSYNC"] = os.path.join(f.root, "no-rsync-here")
    src = os.path.join(f.root, "src")
    f.write(os.path.join(src, "a.txt"), "a")
    f.write(os.path.join(src, "sub", "b.txt"), "b")
    f.write(os.path.join(f.home, "agent_runs", "r3", "keep.txt"), "k")
    rc, out = f.run("push", src, "r3")
    r3 = os.path.join(f.home, "agent_runs", "r3")
    check("tar copy: push adds the folder's contents and deletes nothing", rc == 0 and
          open(os.path.join(r3, "sub", "b.txt")).read() == "b" and os.path.exists(os.path.join(r3, "a.txt")) and
          os.path.exists(os.path.join(r3, "keep.txt")), out)
    f.write(os.path.join(f.home, "agent_runs", "r1", "out", "a.csv"), "1,2\n")
    f.write(os.path.join(f.home, "agent_runs", "r1", "out", "deep", "b.csv"), "3\n")
    dest = os.path.join(f.root, "got")
    rc, out = f.run("fetch", "agent_runs/r1/out", dest)
    check("tar copy: a folder lands inside the destination", rc == 0 and
          open(os.path.join(dest, "out", "deep", "b.csv")).read() == "3\n" and
          os.path.exists(os.path.join(dest, "PROVENANCE.json")), out)
    rc, out = f.run("fetch", "agent_runs/r1/out/", os.path.join(f.root, "flat"))
    check("tar copy: a trailing / brings the contents", rc == 0 and
          os.path.exists(os.path.join(f.root, "flat", "deep", "b.csv")), out)
    rc, out = f.run("fetch", "agent_runs/r1/out/a.csv", os.path.join(f.root, "one", "x.csv"))
    check("tar copy: a file to a new name", rc == 0 and open(os.path.join(f.root, "one", "x.csv")).read() == "1,2\n" and
          sorted(os.listdir(os.path.join(f.root, "one"))) == ["PROVENANCE.json", "x.csv"], out)
    rc, out = f.run("fetch", "agent_runs/r1/out/a.csv", dest)
    check("tar copy: a file into a folder", rc == 0 and os.path.exists(os.path.join(dest, "a.csv")), out)
    # a name with a colon, made by the cluster's shell (Windows cannot hold one; Git Bash stores it as another char)
    rc, out = f.run("run", "mkdir -p odd && echo x > odd/a:b.csv")
    rc, out = f.run("fetch", "odd", os.path.join(f.root, "oddgot"))
    if os.name == "nt":
        check("tar copy: a name Windows cannot hold stops the fetch, named", rc == 1 and "a:b.csv" in out and
              "cannot be a file name on Windows" in out, out)
    else:
        check("tar copy: a colon in a name is fine here",
              rc == 0 and os.path.exists(os.path.join(f.root, "oddgot", "odd", "a:b.csv")), out)
    f.env["CLUSTER_COPY"] = "rsync"
    rc, out = f.run("fetch", "agent_runs/r1/out", dest)
    check("no rsync: the error names it and the tar way", rc == 1 and "cannot run rsync" in out and
          "CLUSTER_COPY=tar" in out, out)


def t_stage_and_stop():
    f = Fake("100")
    proj = os.path.join(f.root, "proj")
    os.makedirs(proj)
    subprocess.run(["git", "init", "-q", proj])
    tool = TOOL_CMD
    pre = lambda cmd: f.hook("cluster_stage.py", {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": proj,
                                                  "session_id": "S", "tool_input": {"command": cmd}})
    post = lambda cmd, out: f.hook("cluster_stage.py", {"hook_event_name": "PostToolUse", "tool_name": "Bash", "cwd": proj,
                                                        "session_id": "S", "tool_input": {"command": cmd},
                                                        "tool_response": {"stdout": out, "stderr": ""}})
    out = pre(f"{tool} --agent x submit clone job.sh --why 'a test run here'")
    check("stage: submit without a plan -> audit note and budget", "no PLAN file" in out and "100.0 of 100" in out, out)
    open(os.path.join(proj, "PLAN.txt"), "w").write("plan\n")
    out = pre(f"{tool} submit clone job.sh --why 'a test run here'")
    check("stage: plan found", "PLAN.txt" in out and "no PLAN" not in out, out)
    out = post(f"cd x && {tool} submit clone job.sh", "submitted job 777 (request ab12cd34)")
    check("stage: after submit -> wait advice", "wait 777" in out and "run_in_background" in out, out)
    out = post(f"{tool} wait 777", "all ended:\n  777 COMPLETED after 1:00 exit 0:0")
    check("stage: after wait -> count audit", "compare the number of output files" in out, out)
    out = post(f"{tool} submit c j.sh", "refused: this job asks for 48.0 job-hours and the budget has 10")
    check("stage: budget refusal explained", "budget refusal" in out, out)
    out = post(f"{tool} ls", "the connection to the cluster is down: the user must run `ssh testcluster`. Nothing was sent.")
    check("stage: down explained with the site's login step", "ask the user to connect the test VPN" in out, out)
    rows = [json.loads(l) for l in open(os.path.join(f.state, "activity.jsonl"))]
    check("stage: every call logged with verb and outcome", [r["verb"] for r in rows] == ["submit", "wait", "submit", "ls"]
          and rows[2]["outcome"] == "refused" and rows[3]["outcome"] == "down" and rows[0]["session"] == "S", rows)
    check("stage: other commands untouched", pre("git status") == "" and post("ls", "x") == "")
    n = len(rows)
    check("stage: another project's own cluster.py untouched", pre("python3 cluster.py fetch a b") == "" and
          post("python3 cluster.py fetch a b", "fetched 1 MB") == "" and
          len(open(os.path.join(f.state, "activity.jsonl")).read().splitlines()) == n)
    out = pre(f"{tool} fetch agent_runs/r1/out data/")
    check("stage: fetch note names big_fetch_dir", "nodisk" in out, out)
    up = os.path.join(f.root, "up.git")
    g = lambda *a: subprocess.run(["git", "-C", proj, "-c", "user.email=t@t", "-c", "user.name=t", *a], capture_output=True)
    g("add", "."); g("commit", "-qm", "one")
    subprocess.run(["git", "clone", "-q", "--bare", proj, up])
    g("remote", "add", "origin", up); g("fetch", "-q", "origin")
    br = subprocess.run(["git", "-C", proj, "branch", "--show-current"], capture_output=True, text=True).stdout.strip()
    g("branch", "-q", f"--set-upstream-to=origin/{br}")
    open(os.path.join(proj, "b.jl"), "w").write("1\n"); g("add", "b.jl"); g("commit", "-qm", "two")
    out = pre(f"{tool} pull projects/thesis")
    check("stage: unpushed commit before pull", "not on GitHub" in out, out)
    open(os.path.join(f.state, "owners.jsonl"), "w").write(json.dumps({"jobid": "777", "session": "S"}) + "\n")
    stop = lambda ps, s="S": subprocess.run([PY, os.path.join(HOOKS, "cluster_stop.py")], input=json.dumps({"session_id": s}),
                                            capture_output=True, text=True, env={**f.env, "CLUSTER_PS_OUTPUT": ps}).stdout
    out = stop(f"{TOOL_CMD} wait 777 --every 600\n")
    check("stop: a running wait -> let it stop", out == "", out)
    out = stop("python3 cluster.py wait 777\n")
    check("stop: another program's cluster.py wait does not count", '"block"' in out, out)
    os.remove(os.path.join(f.state, "news", "S.stop.json"))
    out = stop("bash\n")
    check("stop: no wait -> held", '"block"' in out and "777" in out, out)
    check("stop: held only once", stop("bash\n") == "")
    json.dump({"777": {"state": "COMPLETED"}}, open(os.path.join(f.state, "jobs.json"), "w"))
    os.remove(os.path.join(f.state, "news", "S.stop.json"))
    check("stop: ended jobs -> nothing", stop("bash\n") == "")
    check("stop: a session with no jobs -> nothing", stop("bash\n", "T") == "")


def t_guard():
    r = subprocess.run([PY, os.path.join(HOOKS, "cluster_guard.py"), "--selftest"], capture_output=True, text=True,
                       env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    check("guard selftest", r.returncode == 0, r.stdout)
    f = Fake()
    out = f.hook("cluster_guard.py", {"tool_name": "Bash", "tool_input": {"command": f"ssh {HOST} sbatch x.sh"}})
    check("guard denies via stdin", '"deny"' in out, out)
    out = f.hook("cluster_guard.py", {"tool_name": "Bash",
                                      "tool_input": {"command": "ssh user1@login.testcluster.example.org scancel 5"}})
    check("guard knows the site's other host names", '"deny"' in out, out)
    out = f.hook("cluster_guard.py", {"tool_name": "Bash", "tool_input": {"command": f"ssh {HOST} squeue --me"}})
    check("guard hints for other cluster calls", "additionalContext" in out and '"deny"' not in out, out)
    out = f.hook("cluster_guard.py", {"tool_name": "Bash", "tool_input": {"command": "ssh otherhost sbatch x.sh"}})
    check("guard leaves other hosts alone", out == "", out)
    open(os.path.join(f.state, "GUARD_OFF"), "w").close()
    out = f.hook("cluster_guard.py", {"tool_name": "Bash", "tool_input": {"command": f"ssh {HOST} sbatch x.sh"}})
    check("GUARD_OFF", out == "", out)
    os.remove(os.path.join(f.state, "GUARD_OFF"))
    check("guard fails open", f.hook("cluster_guard.py", "not json") == "")


NO_CLUSTER = [t_not_set_up, t_not_set_up_in_a_brain_folder, t_example_site, t_guard]
FAKE_CLUSTER = [t_connection_and_off, t_direct_connection, t_site_values, t_budget, t_lint, t_clone_resubmit_cancel,
                t_pull, t_wait_run_disk, t_unknown_settle, t_request_without_outcome, t_wait_unknown_job, t_watch_and_hooks, t_watch_new_submission, t_fetch_and_push,
                t_copy_by_tar, t_stage_and_stop]

if __name__ == "__main__":
    for t in NO_CLUSTER + FAKE_CLUSTER:
        if t in FAKE_CLUSTER and not BASH:
            skip(t.__name__, "the fake cluster is bash scripts and there is no bash on this machine")
            continue
        if t in (t_pull, t_fetch_and_push, t_stage_and_stop) and not shutil.which("git"):
            skip(t.__name__, "needs git")
            continue
        try:
            t()
        except Exception as e:
            failed += 1
            print("ERROR in", t.__name__, repr(e))
    for r in ROOTS:
        shutil.rmtree(r, ignore_errors=True)
    print(f"{passed} passed, {failed} failed, {skipped} skipped")
    sys.exit(1 if failed else 0)
