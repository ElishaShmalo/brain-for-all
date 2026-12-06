#!/usr/bin/env python3
"""cluster.py - how agents use a Slurm compute cluster through a connection the user opened.

Everything specific to the cluster (its name, host, login, the VPN step, the account, partitions, the job-hour budget,
remote paths, the Julia path and the module lines) is in one site file:

    <brain folder>/local/agents_work/cluster-agent/site.json     (the setup step writes it; see site.example.json)

With no site file the kit is not set up: every command refuses with one line naming the setup step, and the hooks
stay silent.

Connection, two modes (site "connection"):
  shared  the user logs in once (VPN if any, `ssh <host>`, password and two-factor). ~/.ssh/config keeps that
          connection open and shares it (ControlMaster), so this tool runs commands over it without a password. It never
          opens a connection of its own, never types a password and never closes the user's. When the shared
          connection is down it says so and stops.
  direct  the cluster takes an ssh key with no second factor; each call opens its own connection in batch mode (no
          password prompt). Use this where ssh cannot share a connection (OpenSSH on Windows).

push and fetch copy with rsync; on Windows, which has none, they stream tar through ssh (CLUSTER_COPY=tar or rsync
chooses on any system).

A place is a run folder ~/<remote_root>/<run>/ (a bare name) or any folder on the cluster given as a path, such as one
of the user's clones (projects/thesis). The workflow, stage by stage:

  connection  check                                   is the connection up (exit 0) or down (exit 2)
              site                                    what the site file says (no network)
  code        pull <clone> [--anyway]                 git pull --ff-only there (after you pushed to GitHub); refuses to
                                                      change files under a running job of that clone unless --anyway
              push <local dir> <run>                  copy a folder into a run folder (never deletes anything there)
              push-repo <git repo> <run> [--path sub] the committed state of a repository, commit in AGENT_RUN.json
  environment env [--julia PATH] --pkg Name ...       do the Julia packages load on the cluster
              run "<shell command>"                   anything else small on the login node (git clone, Pkg.add, awk
                                                      over outputs); never job control or rm -r; nothing heavy
  preflight   lint <place> <script> [--arg A ...]     static checks of an sbatch script (submit runs them too)
              submit ... --test-only                  Slurm checks the job; nothing is queued
  submit      submit <place> <script> --why "..." [--arg A ...] [--time T] [--ntasks N] [--cpus-per-task C] [--nodes K]
                                                      sbatch from that folder; --time and the rest override the script
              resubmit <jobid> --why "..."            the same job again: from the ledger, or for any of the user's jobs
                                                      from the submit line Slurm kept
  watch       wait <jobid> ... [--every 600]          block until they all end, then say how each ended and what next
                                                      (run it in the background: the session wakes when it returns)
              status [--days 7] | job <jobid>         the queue and recent jobs (ours marked *); one job in detail
              count <path> [--name '*.csv'] [--newer FILE]   how many output files so far
              errors <path> [--job ID]                error lines in the slurm output files under a folder
              ls <path> | tail <path> [-n 40] | disk  look at folders, files, and the space used
              watch [--force]                         one poll for the scheduled watcher: job state changes -> events
  results     fetch <remote path> <local dest> [--job ID]   copy back; data over the site's big_fetch_gb only under
                                                      big_fetch_dir; writes PROVENANCE.json beside the data
  control     cancel <jobid> [--why "..."]            scancel (a job this tool did not submit needs --why)
              ledger | settle <request id> <jobid|none>     the record, the budget, closing an unknown outcome

The budget is the site's budget_job_hours per day (or per week). A job costs its time limit in hours, whatever its
size; the window is the last 24 hours (or 168). `submit` and `resubmit` refuse a job that does not fit. The guard hook
denies raw `ssh <host> sbatch` and the like, so agents go through here and the ledger stays whole. It is a guardrail
for agents, not a lock.

The whole workflow for a session (write the scripts, push, pull, submit, wait, resubmit, fetch, analyse, report) is
the `cluster` skill.
Off switch: touch <state>/OFF. State (site file, ledger, events, logs) is in <brain folder>/local/agents_work/cluster-agent,
or CLUSTER_STATE.
Exit codes: 0 ok, 1 error, 2 connection down, 3 refused by a rule, 4 the tool is off, 5 the kit is not set up.
"""
import argparse
import datetime as dt
import json
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import uuid

try:
    import fcntl
except ImportError:                     # Windows
    fcntl = None
    import msvcrt

HOME = os.path.expanduser("~")
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # brain-data/tools/ -> brain
SETUP = f"python {os.path.join(BRAIN, 'brain.py')} kit setup cluster"
OK, ERR, DOWN, REFUSED, OFF, NOT_SET_UP = 0, 1, 2, 3, 4, 5
RUN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SAFE_PATH = re.compile(r"^[A-Za-z0-9._/+@=,-]+$")     # remote paths: no spaces, quotes, ; $ ` * ? or ~ past the start
SAFE_ARG = re.compile(r"^[A-Za-z0-9._/+@=,:%-]+$")    # script arguments and sbatch options
SAFE_GLOB = re.compile(r"^[A-Za-z0-9._*?+@=,-]+$")    # a -name pattern
SAFE_SHELL_PATH = re.compile(r"^[A-Za-z0-9._/${}-]+$")  # a site path that may name $USER
JULIA_PKG = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
PUSH_MAX_BYTES = 1 << 30
TERMINAL = {"COMPLETED", "FAILED", "CANCELLED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL", "PREEMPTED", "BOOT_FAIL",
            "DEADLINE"}

# ---- the site file --------------------------------------------------------------------------------------------------

REQUIRED = ("name", "host", "partitions", "max_hours", "budget_job_hours")
DEFAULTS = {
    "login": "", "other_host_names": [], "connection": "shared", "vpn": None, "login_step": None, "account": "",
    "default_partition": "", "gpu_partitions": [], "budget_window": "day", "remote_root": "agent_runs",
    "julia": None, "setup_lines": [], "scratch": None, "disk_allowance": "", "big_fetch_dir": None,
    "big_fetch_gb": 1, "ssh_sessions": 6,
}


def _env(name, default):
    v = os.environ.get(name)
    return default if v is None else v


def _prog(name, default):
    """A local program as an argv prefix: the environment variable holds one path, or a JSON list (a program and its
    first arguments, e.g. ["python", "fake_ssh.py"], since Windows runs only .exe files directly); unset, the
    default."""
    v = os.environ.get(name)
    if v is None:
        return [default]
    if v.lstrip().startswith("["):
        try:
            argv = json.loads(v)
        except ValueError:
            argv = None
        if not (isinstance(argv, list) and argv and all(isinstance(x, str) for x in argv)):
            raise SystemExit(f"{name} must be a path or a JSON list of strings")
        return argv
    return [v]


def state_dir():
    return _env("CLUSTER_STATE", os.path.join(BRAIN, "local", "agents_work", "cluster-agent"))


def site_path():
    return os.path.join(state_dir(), "site.json")


def placeholder(v):
    if isinstance(v, str):
        return "<" in v and ">" in v
    if isinstance(v, list):
        return any(placeholder(x) for x in v)
    return False


def read_site():
    """(site dict, None) when the kit is set up, else (None, why not). Keys starting with _ are comments."""
    p = site_path()
    if not os.path.isfile(p):
        return None, "no site file"
    try:
        with open(p, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError) as e:
        return None, f"{p} does not read as JSON ({str(e)[:80]})"
    if not isinstance(raw, dict):
        return None, f"{p} is not a JSON object"
    s = {k: v for k, v in raw.items() if not k.startswith("_")}
    missing = [k for k in REQUIRED if s.get(k) in (None, "", [])]
    if missing:
        return None, f"{p} has no {', '.join(missing)}"
    held = [k for k, v in s.items() if placeholder(v)]
    if held:
        return None, f"{p} still holds placeholder values ({', '.join(held)})"
    if s.get("connection", "shared") not in ("shared", "direct"):
        return None, f"{p}: connection must be shared or direct"
    return {**DEFAULTS, **s}, None


_SITE = {}


def site():
    """The site, read once per process. Raises NotSetUp when the kit is not set up."""
    if "s" not in _SITE:
        _SITE["s"], _SITE["why"] = read_site()
    if _SITE["s"] is None:
        raise NotSetUp(_SITE["why"])
    return _SITE["s"]


def default_ssh():
    """The ssh program: the first on PATH, except on Windows, where it is Windows' own OpenSSH. From Claude Code's Git
    Bash, Git's ssh comes first on PATH; it cannot reach the Windows ssh-agent service, and the scheduled watcher would
    get the other one. CLUSTER_SSH overrides."""
    if os.name == "nt":
        win = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32", "OpenSSH", "ssh.exe")
        if os.path.isfile(win):
            return win
    return shutil.which("ssh") or "ssh"


class Cfg:
    """Paths and knobs: the site file for the cluster, the environment for local programs (tests point them
    elsewhere)."""
    state = property(lambda s: state_dir())
    ssh = property(lambda s: _prog("CLUSTER_SSH", default_ssh()))
    rsync = property(lambda s: _prog("CLUSTER_RSYNC", shutil.which("rsync") or "rsync"))
    git = property(lambda s: _prog("CLUSTER_GIT", shutil.which("git") or "git"))
    agent = property(lambda s: _env("CLUSTER_AGENT", "unknown"))
    caffeinate = property(lambda s: _env("CLUSTER_CAFFEINATE", "/usr/bin/caffeinate"))
    name = property(lambda s: site()["name"])
    host = property(lambda s: site()["host"])
    target = property(lambda s: (site()["login"] + "@" if site()["login"] else "") + site()["host"])
    remote_root = property(lambda s: site()["remote_root"])
    julia = property(lambda s: site()["julia"])
    external = property(lambda s: site()["big_fetch_dir"])
    big_bytes = property(lambda s: int(float(site()["big_fetch_gb"]) * (1 << 30)))
    slots = property(lambda s: max(1, int(site()["ssh_sessions"])))
    max_hours = property(lambda s: float(site()["max_hours"]))
    partitions = property(lambda s: set(site()["partitions"]))
    shared = property(lambda s: site()["connection"] == "shared")


C = Cfg()


class Refused(Exception):
    pass


class Down(Exception):
    pass


class NotSetUp(Exception):
    pass


def login_sentence():
    """What the user does to open the connection, from the site file."""
    s = site()
    step = s["login_step"] or f"run `ssh {s['host']}`"
    return (f"{s['vpn']}, then {step}" if s["vpn"] else step)


def say(msg=""):
    print(msg, flush=True)


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def sp(*parts):
    return os.path.join(C.state, *parts)


def lock_file(f, block=True):
    """An exclusive lock on an open file; OSError when block is False and another process holds it."""
    if fcntl:
        fcntl.flock(f, fcntl.LOCK_EX | (0 if block else fcntl.LOCK_NB))
    else:                               # LK_LOCK gives up after 10 s; keep trying instead, as flock waits
        f.seek(0)
        while True:
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                if not block:
                    raise
                time.sleep(0.2)


def log(line):
    os.makedirs(sp("logs"), exist_ok=True)
    with open(sp("logs", "cluster.log"), "a", encoding="utf-8") as f:
        f.write(f"{now()} {C.agent} {line}\n")


# ---- ledger and budget ----------------------------------------------------------------------------------------------

def jsonl(path):
    for attempt in range(50):
        try:
            with open(path, encoding="utf-8") as f:
                return [json.loads(l) for l in f if l.strip()]
        except FileNotFoundError:
            return []
        except PermissionError:         # Windows: a writer holds its msvcrt lock (lock_file) for one short write
            if attempt == 49:
                raise
            time.sleep(0.1)


def ledger_rows():
    return jsonl(sp("ledger.jsonl"))


def ledger_add(row):
    os.makedirs(C.state, exist_ok=True)
    row = {"ts": now(), "agent": C.agent, **row}
    with open(sp("ledger.jsonl"), "a") as f:
        lock_file(f)
        f.write(json.dumps(row) + "\n")
    return row


def budget():
    """(limit, window in hours) from the site file: budget_job_hours, per budget_window ("day" or "week").
    Job-hours are each job's --time limit, whatever its size."""
    s = site()
    try:
        lim = float(s["budget_job_hours"])
    except (TypeError, ValueError):
        raise Refused(f"budget_job_hours in {site_path()} is not a number; ask the user to fix it")
    return max(0.0, lim), (168.0 if str(s.get("budget_window", "day")).lower().startswith("week") else 24.0)


def requests():
    """Each request id with its rows merged: the request, then how it ended (submitted, failed, unknown, settled)."""
    out = {}
    for r in ledger_rows():
        rid = r.get("rid")
        if not rid:
            continue
        cur = out.setdefault(rid, {"req_ts": r.get("ts")})
        cur.update(r)
        cur.setdefault("events", []).append(r.get("event"))
    return out


def counted(q):
    """A request that was or may have been queued (requested, not used: the safe side)."""
    ev = q["events"]
    return "submitted" in ev or ("unknown" in ev and "settled_none" not in ev) or ev == ["request"]


def budget_spent(window_h=None):
    """Job-hours of the requests counted in the budget's window (the last 24 hours by default)."""
    if window_h is None:
        window_h = budget()[1]
    cutoff = time.time() - window_h * 3600
    n = 0.0
    for q in requests().values():
        try:
            t = dt.datetime.fromisoformat(q["req_ts"]).timestamp()
        except (KeyError, TypeError, ValueError):
            t = time.time()
        if counted(q) and t >= cutoff:
            n += q.get("job_hours", 0.0)
    return n


def budget_left():
    lim, win = budget()
    return lim, win, lim - budget_spent(win)


def our_jobs():
    return {str(q["jobid"]): q for q in requests().values() if q.get("jobid")}


def hours_of(t):
    """Slurm --time in the forms this tool accepts: M, H:MM:SS, D-H, D-H:MM, D-H:MM:SS."""
    m = re.fullmatch(r"(?:(\d+)-)?(\d+)(?::(\d+))?(?::(\d+))?", t.strip())
    if not m:
        raise Refused(f"--time {t!r}: use H:MM:SS or D-H:MM:SS")
    d, a, b, c = m.groups()
    if d is None and b is None:            # a bare number is minutes
        return int(a) / 60.0
    if d is not None and b is None:        # D-H
        return int(d) * 24 + int(a)
    if d is not None and c is None:        # D-H:MM
        return int(d) * 24 + int(a) + int(b) / 60.0
    if c is None:                          # A:B is minutes:seconds to Slurm, a common slip
        raise Refused(f"--time {t!r} reads as minutes:seconds to Slurm; write H:MM:SS")
    return int(d or 0) * 24 + int(a) + int(b) / 60.0 + int(c) / 3600.0


# ---- the connection -------------------------------------------------------------------------------------------------

class Lock:
    """An exclusive lock on <state>/<name>.lock, held for a block (the budget check through its last ledger row)."""
    def __init__(self, name):
        self.name = name

    def __enter__(self):
        os.makedirs(C.state, exist_ok=True)
        self.f = open(sp(self.name + ".lock"), "w")
        lock_file(self.f)
        return self

    def __exit__(self, *a):
        self.f.close()


class Slot:
    """At most ssh_sessions of our ssh sessions at once (sshd allows about 10 on one shared connection; leave the user
    room), across every agent on this machine."""
    def __enter__(self):
        d = sp("slots")
        os.makedirs(d, exist_ok=True)
        deadline = time.time() + 120
        while True:
            for i in range(C.slots):
                f = open(os.path.join(d, f"slot{i}"), "w")
                try:
                    lock_file(f, block=False)
                    self.f = f
                    return self
                except OSError:
                    f.close()
            if time.time() > deadline:
                raise Refused("every ssh slot is busy (other agents); try again in a minute")
            time.sleep(1)

    def __exit__(self, *a):
        self.f.close()


def ssh_opts():
    if C.shared:
        return ["-o", "BatchMode=yes", "-o", "ControlMaster=no", "-o", "ConnectTimeout=15"]
    return ["-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]


def connected():
    if C.shared:
        argv = [*C.ssh, "-O", "check", C.target]
    else:
        argv = [*C.ssh, *ssh_opts(), C.target, "true"]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=20)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return r.returncode == 0


WINDOWS_SHARED = (" On Windows the built-in OpenSSH cannot share a connection: if the cluster takes a key with no second "
                  "factor, set connection to direct in the site file (SETUP.md, step 2).")


def down_hint():
    return WINDOWS_SHARED if os.name == "nt" and C.shared else ""


def need_connection():
    if not connected():
        raise Down(f"the connection to the cluster is down: the user must {login_sentence()}. Nothing was sent."
                   + down_hint())


def remote_cmd(cmd, timeout=120, stdin=None):
    """Run one already-quoted command line on the login node. A direct connection is not checked first (that would be a
    second login per call); its failure (ssh exit 255) says the same."""
    if C.shared:
        need_connection()
    with Slot():
        try:
            r = subprocess.run([*C.ssh, *ssh_opts(), C.target, cmd], capture_output=True, timeout=timeout,
                               input=stdin if stdin is not None else b"")
        except subprocess.TimeoutExpired:
            raise Refused(f"no answer from the cluster in {timeout} s")
        except OSError as e:
            raise RuntimeError(f"cannot run ssh ({C.ssh[0]}: {e}); the OpenSSH client must be installed (on Windows: "
                               f"Settings, Optional features, OpenSSH Client)")
    r.stdout, r.stderr = r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    if r.returncode == 255:
        raise Down(f"the connection to the cluster is down (ssh exit 255: {r.stderr.strip()[-300:]}): the user must "
                   f"{login_sentence()}.")
    return r


def remote(argv, timeout=120, check=True, stdin=None):
    """Run one command on the login node. argv is a list; every word is quoted."""
    r = remote_cmd(" ".join(shlex.quote(a) for a in argv), timeout=timeout, stdin=stdin)
    if check and r.returncode != 0:
        raise RuntimeError(f"{argv[0]} failed rc={r.returncode}: {r.stderr.strip()[-500:]}")
    return r


def rsync(src, dst, timeout=6 * 3600):
    need_connection()
    e = " ".join([*(shlex.quote(x) for x in C.ssh), *ssh_opts()])
    with Slot():
        try:
            r = subprocess.run([*C.rsync, "-a", "-e", e, src, dst], capture_output=True, text=True, timeout=timeout)
        except OSError as err:
            raise RuntimeError(f"cannot run rsync ({C.rsync[0]}: {err}); push and fetch need rsync on this machine "
                               f"(on a Mac it comes with the system; on Linux, the rsync package), or set "
                               f"CLUSTER_COPY=tar to copy through ssh with the cluster's tar instead")
    if r.returncode != 0:
        raise RuntimeError(f"rsync failed rc={r.returncode}: {r.stderr.strip()[-500:]}")


def by_tar():
    """push and fetch copy through ssh with tar on Windows, which has no rsync, and where an rsync someone installed
    would read a local C:\\... path as a host named C. CLUSTER_COPY=tar or rsync chooses on any system."""
    how = os.environ.get("CLUSTER_COPY", "").strip().lower()
    return how == "tar" or (how != "rsync" and os.name == "nt")


def push_tar(src, d):
    """The contents of the local folder src into the cluster folder d (made if missing), as rsync -a src/ d/ does:
    files there are added or replaced, nothing is deleted. One tar stream through ssh, unpacked by the cluster's tar."""
    with tempfile.TemporaryFile() as tf:
        with tarfile.open(fileobj=tf, mode="w") as t:
            for name in sorted(os.listdir(src)):
                t.add(os.path.join(src, name), arcname=name)
        tf.seek(0)
        data = tf.read()
    q = shlex.quote(d)
    r = remote_cmd(f"mkdir -p {q} && tar -x -C {q}", timeout=1800, stdin=data)
    if r.returncode:
        raise RuntimeError("unpacking on the cluster failed: " + r.stderr.strip()[-300:])


WINDOWS_BAD_NAME = re.compile(r'[<>:"|?*\x00-\x1f]')


def _windows_ok(m):
    """On Windows: links are left out (making one needs a privilege most users lack), and a name Windows cannot hold
    stops the copy with that name (a : would otherwise write into a hidden stream of another file)."""
    if os.name != "nt":
        return True
    if m.issym() or m.islnk():
        return False
    if WINDOWS_BAD_NAME.search(m.name):
        raise RuntimeError(f"{m.name!r} on the cluster cannot be a file name on Windows (none of < > : \" | ? *); "
                           f"rename it there, or fetch the files around it")
    return True


def _unpack(t, where):
    """Extract a tar stream under where, refusing members that would land outside it."""
    if hasattr(tarfile, "data_filter"):
        t.extractall(where, filter=lambda m, path: tarfile.data_filter(m, path) if _windows_ok(m) else None)
        return
    for m in t:                                     # Pythons before the extraction filters
        parts = m.name.replace("\\", "/").split("/")
        if m.name.startswith(("/", "\\")) or ".." in parts or not (m.isfile() or m.isdir()) or not _windows_ok(m):
            continue
        t.extract(m, where)


def fetch_tar(src, dest, timeout=6 * 3600):
    """The cluster's src to the local dest, laid out as rsync -a <host>:src dest lays it out: a folder lands inside dest
    (dest/<name>), or its contents do when src ends in / ; a file goes into dest when dest is a folder, else becomes
    dest. Streamed (the data never sits whole in memory); a broken copy starts over when fetched again."""
    is_dir = remote(["test", "-d", src], check=False).returncode == 0
    parent, name = posixpath.split(src.rstrip("/"))
    contents = is_dir and (src.endswith("/") or name in ("", "."))
    cmd = (f"tar -c -C {shlex.quote(src)} ." if contents else
           f"tar -c -C {shlex.quote(parent or '.')} {shlex.quote('./' + name)}")
    into = dest if (is_dir or os.path.isdir(dest)) else tempfile.mkdtemp(prefix=".fetch_", dir=os.path.dirname(dest))
    os.makedirs(into, exist_ok=True)
    with Slot(), tempfile.TemporaryFile() as err:
        p = subprocess.Popen([*C.ssh, *ssh_opts(), C.target, cmd], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=err)
        timer = threading.Timer(timeout, p.kill)
        timer.start()
        try:
            with tarfile.open(fileobj=p.stdout, mode="r|") as t:
                _unpack(t, into)
            bad = None
        except (tarfile.TarError, OSError, RuntimeError) as e:     # a cut stream, a full disk, a name Windows refuses
            bad = e
        finally:
            p.stdout.close()
            rc = p.wait()
            timer.cancel()
        err.seek(0)
        msg = err.read().decode("utf-8", "replace").strip()[-300:]
    if (rc or bad) and into != dest:
        shutil.rmtree(into, ignore_errors=True)
    if bad:                                         # first: stopping the read can make ssh exit 255 as well
        raise RuntimeError(f"copying {src} from the cluster stopped ({bad})" + (f"; ssh said: {msg}" if msg else ""))
    if rc == 255:
        raise Down(f"the connection to the cluster is down (ssh exit 255: {msg}): the user must {login_sentence()}.")
    if rc:
        raise RuntimeError(f"copying {src} from the cluster failed (tar rc={rc}): {msg}")
    if into != dest:                                # one file, to a name of its own
        os.replace(os.path.join(into, name), dest)
        shutil.rmtree(into, ignore_errors=True)


# ---- argument checks ------------------------------------------------------------------------------------------------

def run_dir(run):
    if not RUN_RE.match(run):
        raise Refused(f"run name {run!r}: letters, digits, . _ - only")
    return f"{C.remote_root}/{run}"


def slashes(p):
    """Cluster paths are POSIX: a backslash (typed on Windows, or made by os.path.join there) means a /."""
    return p.replace("\\", "/") if p else p


def inside(rel):
    """A path inside a run folder: relative, no .. parts, plain characters."""
    rel = slashes(rel)
    if not rel or rel.startswith("/") or ".." in rel.split("/") or not SAFE_PATH.match(rel):
        raise Refused(f"{rel!r} must be a plain relative path inside the run folder")
    return rel


def rpath(p):
    """A remote path for reading: plain characters only (rsync hands it to a shell). ~/ means the cluster home."""
    p = slashes(p)
    if p.startswith("~/"):
        p = p[2:] or "."
    elif p == "~":
        p = "."
    if not p or not SAFE_PATH.match(p):
        raise Refused(f"remote path {p!r}: letters, digits and . _ / + @ = , - only")
    return p


def script_args(args):
    out = list(args or [])
    for a in out:
        if not SAFE_ARG.match(a):
            raise Refused(f"script argument {a!r}: letters, digits and . _ / + @ = , : - only")
    return out


# ---- verbs: connection, code, environment ---------------------------------------------------------------------------

def v_check(a):
    if connected():
        r = remote(["hostname"])
        say(f"connected: {r.stdout.strip()}")
        return OK
    say(f"down: the user must {login_sentence()}" + down_hint())
    return DOWN


def v_site(a):
    s = site()
    lim, win = budget()
    say(f"site file: {site_path()}")
    say(f"cluster: {s['name']} at {C.target} ({s['connection']} connection; to log in: {login_sentence()})")
    say(f"account: {s['account'] or '(none: Slurm uses the default)'}")
    say(f"partitions: {', '.join(s['partitions'])}" + (f"; default {s['default_partition']}" if s['default_partition'] else "")
        + (f"; GPU {', '.join(s['gpu_partitions'])}" if s['gpu_partitions'] else "") + f"; longest limit {s['max_hours']:g} h")
    say(f"budget: {lim:g} job-hours per {win:.0f} h")
    say(f"run folders: ~/{s['remote_root']}/<run>; Julia: {s['julia'] or '(not set)'}")
    say("setup lines for a submit script:" + ("".join("\n  " + l for l in s["setup_lines"]) or " (none)"))
    big = s["big_fetch_dir"]
    say(f"fetch: over {s['big_fetch_gb']:g} GB only under {big}" if big else
        f"fetch: over {s['big_fetch_gb']:g} GB refused (no big_fetch_dir)")
    return OK


def local_size(path):
    n = 0
    for root, dirs, files in os.walk(path):
        for f in files:
            try:
                n += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return n


def v_push(a):
    src = os.path.abspath(os.path.expanduser(a.local))
    if not os.path.isdir(src):
        raise Refused(f"{src} is not a folder")
    size = local_size(src)
    if size > PUSH_MAX_BYTES:
        raise Refused(f"{src} is {size / 2**30:.1f} GB; push code and inputs, not data")
    d = run_dir(a.run)
    if by_tar():
        push_tar(src, d)
    else:
        remote(["mkdir", "-p", "--", d])
        rsync(src.rstrip("/") + "/", f"{C.target}:{d}/")
    ledger_add({"event": "push", "run": a.run, "src": src, "bytes": size})
    log(f"push {src} -> {d} ({size} bytes)")
    say(f"pushed {size / 2**20:.1f} MB to ~/{d}/ (nothing on the cluster was deleted)")
    return OK


def v_push_repo(a):
    repo = os.path.abspath(os.path.expanduser(a.repo))
    g = lambda *x: subprocess.run([*C.git, "-C", repo, *x], capture_output=True, text=True)
    top = g("rev-parse", "--show-toplevel")
    if top.returncode:
        raise Refused(f"{repo} is not a git repository")
    dirty = g("status", "--porcelain", "--untracked-files=no").stdout.strip()
    if dirty:
        raise Refused(f"{repo} has uncommitted changes to tracked files; commit them first, so the run "
                      f"records exactly what ran:\n{dirty[:500]}")
    sha = g("rev-parse", "HEAD").stdout.strip()
    sub = []
    if a.path:
        sub = [inside(a.path.rstrip("/"))]
    with tempfile.TemporaryFile() as tf:
        # the files as committed: core.autocrlf (on by default with Git for Windows) would give the archive CRLF line
        # endings, and sbatch refuses a script with those
        r = subprocess.run([*C.git, "-C", top.stdout.strip(), "-c", "core.autocrlf=false", "-c", "core.eol=lf",
                            "archive", "--format=tar", "HEAD", *sub], stdout=tf,
                           stderr=subprocess.PIPE)
        if r.returncode:
            raise RuntimeError("git archive failed: " + r.stderr.decode()[-300:])
        size = tf.tell()
        if size > PUSH_MAX_BYTES:
            raise Refused(f"the archive is {size / 2**30:.1f} GB; use --path for the code you need")
        tf.seek(0)
        data = tf.read()
    d = run_dir(a.run)
    q = shlex.quote(d)
    r = remote_cmd(f"mkdir -p {q} && tar -x -C {q}", timeout=1800, stdin=data)
    if r.returncode:
        raise RuntimeError("unpacking on the cluster failed: " + r.stderr.strip()[-300:])
    meta = {"repo": top.stdout.strip(), "commit": sha, "path": a.path or "", "pushed": now(), "agent": C.agent}
    remote_cmd(f"cat > {q}/AGENT_RUN.json", stdin=json.dumps(meta, indent=1).encode())
    ledger_add({"event": "push", "run": a.run, "src": meta["repo"], "commit": sha, "path": a.path or "", "bytes": size})
    log(f"push-repo {meta['repo']}@{sha[:10]} -> {d}")
    say(f"pushed {meta['repo']} at {sha[:10]} ({size / 2**20:.1f} MB) to ~/{d}/ (recorded in AGENT_RUN.json)")
    return OK


def v_env(a):
    pkgs = a.pkg or []
    for p in pkgs:
        if not JULIA_PKG.match(p):
            raise Refused(f"{p!r} is not a Julia package name")
    jl = a.julia or C.julia
    if not jl:
        raise Refused(f"no Julia path: give --julia or set julia in {site_path()}")
    jl = rpath(jl)
    code = (f"using {', '.join(pkgs)}; " if pkgs else "") + 'println("ok ", VERSION)'
    r = remote([jl, "--startup-file=no", "-e", code], timeout=900, check=False)
    say((r.stdout + r.stderr).strip()[-2000:])
    return OK if r.returncode == 0 else ERR


# ---- verbs: preflight and submit ------------------------------------------------------------------------------------

BANNED = [
    (re.compile(r"^\s*#SBATCH\b[^#\n]*?(?:\s)(--array\b|-a\b)", re.M), "a job array (it multiplies the core-hours)"),
    (re.compile(r"^\s*#SBATCH\b[^#\n]*?(?:\s)--exclusive\b", re.M), "--exclusive (whole nodes, more cores than asked)"),
    (re.compile(r"\b(sbatch|salloc)\b", re.M), "a script that submits more jobs"),
    (re.compile(r"\brm(?:\s+-[\w-]+)*?\s+(?:-[a-zA-Z]*[rR]|--recursive)", re.M), "rm -r (a job must not delete folders)"),
]
QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"")


def code_lines(text):
    """The lines a shell runs, with comments, quoted text and echo/printf lines blanked (a usage message may name
    sbatch or a file without running it)."""
    out = []
    for line in text.splitlines():
        st = line.lstrip()
        if not st or st.startswith("#") or re.match(r"(echo|printf)\b", st):
            continue
        out.append(QUOTED.sub("''", line.split(" #")[0]))
    return out
# code the script runs (not data files, which may be outputs it writes)
FILE_REF = re.compile(r"(?<![\w$/{>])((?:~/|\./)?[A-Za-z0-9_][A-Za-z0-9_./-]*\.(?:jl|py|sh|toml|R))\b")


def shown(d):
    return d if d.startswith("/") else "~/" + d


def lint(d, script, args, ntasks=None, time_=None, quiet=False):
    """Static checks of a script in the run folder. Returns (errors, warnings)."""
    errors, warns = [], []
    body = remote(["cat", "--", f"{d}/{script}"], check=False)
    if body.returncode:
        return [f"{shown(d)}/{script} is not on the cluster; push it first"], warns
    text = body.stdout
    if not text.startswith("#!"):
        warns.append("no #! line; sbatch needs one")
    if "\r\n" in text:
        errors.append("Windows line endings (CRLF), which sbatch refuses: save the script with LF endings")
    code = "\n".join(code_lines(text))
    for rx, what in BANNED:
        if rx.search(code if "SBATCH" not in rx.pattern else text):
            errors.append(f"uses {what}")
    part = re.search(r"^\s*#SBATCH\s+(?:--partition[= ]|-p\s*)(\S+)", text, re.M)
    default = site()["default_partition"]
    if not part:
        warns.append(f"no --partition: Slurm uses the default ({default or 'the cluster default'})")
    elif C.partitions and part.group(1) not in C.partitions:
        errors.append(f"partition {part.group(1)!r} is not one of {sorted(C.partitions)}")
    elif part.group(1) in set(site()["gpu_partitions"]):
        warns.append("a GPU partition: say so in --why")
    if time_ is not None and hours_of(time_) > C.max_hours:
        errors.append(f"--time {time_} is over the {C.max_hours:g} h partition limit")
    if re.search(r"^\s*#SBATCH\s+--ntasks-per-node", text, re.M):
        warns.append("--ntasks-per-node in the script can raise the task count above --ntasks")
    # the files the script names: each must exist in the run folder (paths from the run folder; ~/ from home)
    refs = sorted({m.group(1) for line in code_lines(text) for m in FILE_REF.finditer(line)} | {x for x in args if FILE_REF.fullmatch(x)})
    if refs:
        chk = " ; ".join(f"test -e {shlex.quote(r[2:] if r.startswith('~/') else d + '/' + r)} || echo MISSING {shlex.quote(r)}"
                         for r in refs)
        miss = [l.split(" ", 1)[1] for l in remote_cmd(chk).stdout.splitlines() if l.startswith("MISSING ")]
        for m in miss:
            errors.append(f"names {m}, which is not in {shown(d)}/ (or the cluster home for ~/ paths)")
    return errors, warns


def place_dir(place):
    """A run name means ~/<remote_root>/<run>; a path (with a /) is a folder on the cluster, such as one of the user's
    clones (agents may work there). A backslash counts as a /."""
    place = slashes(place)
    if "/" not in place and not place.startswith("~"):
        return run_dir(place)
    d = rpath(place).rstrip("/")
    if ".." in d.split("/"):
        raise Refused(f"{place!r}: no .. in cluster paths")
    return d


def jobs_in(d):
    """Our queued or running jobs whose working folder is d (a pull there would change code under a requeue)."""
    r = remote(["squeue", "--me", "-h", "-o", "%i|%Z|%T"], check=False)
    out = []
    for line in r.stdout.strip().splitlines():
        jid, wd, st = (line.split("|") + ["", ""])[:3]
        if wd.rstrip("/") == d or wd.rstrip("/").endswith("/" + d.lstrip("/")):
            out.append(f"{jid} ({st})")
    return out


def v_pull(a):
    d = place_dir(a.place)
    if d.startswith(C.remote_root + "/"):
        raise Refused("a run folder gets push or push-repo; pull is for git clones")
    env = ["env", "GIT_TERMINAL_PROMPT=0", "git", "-C", d]
    f = remote(env + ["fetch", "-q"], timeout=300, check=False)
    if f.returncode:
        raise RuntimeError(f"git fetch in {d} failed: {f.stderr.strip()[-400:]}")
    diff = remote(["git", "-C", d, "diff", "--name-status", "HEAD", "@{u}"], check=False).stdout.split("\n")
    changed = [l for l in diff if l.strip() and not l.startswith("A")]
    busy = jobs_in(d)
    if busy and changed and not a.anyway:
        raise Refused(f"jobs {', '.join(busy)} run in {d}, and this pull changes files they may use "
                      f"({', '.join(l.split()[-1] for l in changed[:6])}). A requeued job would restart on the new "
                      f"code. Pull after they finish, or pass --anyway if the change cannot affect them.")
    r = remote(env + ["merge", "--ff-only", "@{u}"], timeout=300, check=False)
    say((r.stdout + r.stderr).strip()[-1500:])
    h = remote(["git", "-C", d, "log", "--oneline", "-1"], check=False).stdout.strip()
    ledger_add({"event": "pull", "workdir": d, "head": h, "rc": r.returncode})
    say(f"{d} is at {h}" + (f" (new files only; jobs {', '.join(busy)} untouched)" if busy else ""))
    return OK if r.returncode == 0 else ERR


def v_lint(a):
    d = place_dir(a.run)
    errors, warns = lint(d, inside(a.script), script_args(a.args), time_=a.time)
    for w in warns:
        say("warning: " + w)
    for e in errors:
        say("error: " + e)
    say("lint: " + ("FAIL" if errors else "ok"))
    return REFUSED if errors else OK


# --time or -t as an option of its own (the -t inside --cpus-per-task is not one)
TIME_DIRECTIVE = re.compile(r"^\s*#SBATCH\b[^#\n]*?\s(?:--time[= ]\s*|-t\s*)(\d\S*)", re.M)
ACCOUNT_DIRECTIVE = re.compile(r"^\s*#SBATCH\b[^#\n]*?\s(?:--account[= ]|-A\s*)\S", re.M)
VALUE_OPTS = {"-t", "-n", "-N", "-p", "-J", "-c", "-o", "-e", "-A", "-q", "--time", "--ntasks", "--nodes", "--partition",
              "--job-name", "--cpus-per-task", "--output", "--error", "--mem", "--account", "--qos", "--constraint",
              "-C", "-D", "-G", "-L", "-M", "-b", "-d", "-i", "-m", "-w", "-x", "--begin", "--chdir", "--clusters",
              "--comment", "--dependency", "--distribution", "--exclude", "--export", "--gpus", "--gpus-per-node",
              "--gres", "--hint", "--input", "--licenses", "--mail-type", "--mail-user", "--mem-per-cpu",
              "--mem-per-gpu", "--nodelist", "--ntasks-per-node", "--open-mode", "--reservation", "--signal",
              "--wckey"}


def opt_time(opts):
    for i, o in enumerate(opts):
        if o.startswith("--time="):
            return o.split("=", 1)[1]
        if o in ("-t", "--time") and i + 1 < len(opts):
            return opts[i + 1]
        if o.startswith("-t") and len(o) > 2:
            return o[2:]
    return None


def has_account(opts):
    return any(o == "-A" or o.startswith("--account") or (o.startswith("-A") and len(o) > 2) for o in opts)


def submit(place, script, args, why, test_only, ntasks=None, cpus=None, time_=None, nodes=None, pre_opts=(),
           resubmit_of=None):
    d = place_dir(place)
    script = inside(script)
    args = script_args(args)
    pre_opts = script_args(pre_opts)
    if any(o.split("=")[0] in ("--array", "-a", "--exclusive") for o in pre_opts):
        raise Refused("job arrays and --exclusive are not submitted by this tool")
    if not why or len(why.strip()) < 10:
        raise Refused("--why: say in a sentence what the job answers and who asked for it")
    if (ntasks is not None and ntasks < 1) or (cpus is not None and cpus < 1):
        raise Refused("--ntasks and --cpus-per-task must be at least 1")
    body = remote(["cat", "--", f"{d}/{script}"], check=False)
    if body.returncode:
        raise Refused(f"~/{d}/{script} is not on the cluster; push or pull it first")
    m = TIME_DIRECTIVE.search(body.stdout)
    eff_time = time_ or opt_time(pre_opts) or (m.group(1) if m else None)
    if not eff_time or eff_time.upper() in ("UNLIMITED", "INFINITE"):
        raise Refused("the job has no time limit to budget: give --time")
    job_hours = hours_of(eff_time)
    errors, warns = lint(d, script, args, time_=eff_time)
    for w in warns:
        say("warning: " + w)
    if errors:
        raise Refused("lint: " + "; ".join(errors))
    sb = ["sbatch", "--parsable"]
    account = site()["account"]
    if account and not has_account(pre_opts) and not ACCOUNT_DIRECTIVE.search(body.stdout):
        sb += [f"--account={script_args([account])[0]}"]
    sb += [f"--ntasks={ntasks}"] if ntasks else []
    sb += [f"--cpus-per-task={cpus}"] if cpus else []
    sb += [f"--time={time_}"] if time_ else []
    sb += [f"--nodes={nodes}"] if nodes else []
    sb += list(pre_opts)
    if test_only:
        sb.append("--test-only")
    cmd = f"cd {shlex.quote(d)} && " + " ".join(shlex.quote(x) for x in [*sb, script, *args])
    if test_only:
        r = remote_cmd(cmd)
        say((r.stdout + r.stderr).strip())
        say(f"test only: nothing was queued ({job_hours:.1f} job-hours if submitted)")
        return OK if r.returncode == 0 else ERR
    rid = uuid.uuid4().hex[:8]
    req = {"rid": rid, "run": place, "workdir": d, "script": script, "args": args, "pre_opts": list(pre_opts),
           "ntasks": ntasks, "cpus_per_task": cpus, "time": eff_time, "nodes": nodes,
           "job_hours": round(job_hours, 3), "why": why.strip()}
    if resubmit_of:
        req["resubmit_of"] = resubmit_of
    with Lock("submit"):                    # one budget check at a time, held until the outcome is written
        lim, win, left = budget_left()
        if job_hours > left + 1e-9:
            raise Refused(f"this job asks for {job_hours:.1f} job-hours (its time limit) and the budget has "
                          f"{left:.1f} of {lim:.0f} left in the last {win:.0f} h. Wait, shorten --time, or ask the "
                          f"user to raise budget_job_hours in {site_path()}.")
        ledger_add({"event": "request", **req})
        try:
            r = remote_cmd(cmd)
        except (Down, Refused, subprocess.TimeoutExpired) as e:
            ledger_add({"event": "unknown", "rid": rid, "job_hours": req["job_hours"], "error": str(e)[-300:]})
            raise RuntimeError(f"the outcome of request {rid} is unknown ({e}). It counts against the budget until "
                               f"`cluster.py settle {rid} <jobid|none>` after a look at `cluster.py status`.")
        except BaseException as e:          # any other way out (ssh missing, an interrupt): the outcome is unknown too
            ledger_add({"event": "unknown", "rid": rid, "job_hours": req["job_hours"],
                        "error": (str(e) or type(e).__name__)[-300:]})
            raise
        jobid = r.stdout.strip().split(";")[0] if r.returncode == 0 else ""
        if r.returncode != 0 or not jobid.isdigit():
            ledger_add({"event": "failed", "rid": rid, "error": (r.stderr or r.stdout).strip()[-300:]})
            raise RuntimeError(f"sbatch failed rc={r.returncode}: {(r.stderr or r.stdout).strip()[-300:]}")
        ledger_add({"event": "submitted", "rid": rid, "jobid": jobid, "job_hours": req["job_hours"]})
    log(f"submit {jobid} {d}/{script} {job_hours:.1f} job-h")
    say(f"submitted job {jobid} (request {rid}): {job_hours:.1f} job-hours; budget left {left - job_hours:.1f} "
        f"of {lim:.0f} per {win:.0f} h")
    return OK


def v_submit(a):
    return submit(a.run, a.script, a.args, a.why, a.test_only, a.ntasks, a.cpus_per_task, a.time, a.nodes)


def split_submit_line(line, workdir):
    """'sbatch [opts] script [args]' as Slurm recorded it -> (opts, script, args)."""
    toks = shlex.split(line)
    if not toks or os.path.basename(toks[0]) != "sbatch":
        raise Refused(f"the recorded submit line does not start with sbatch: {line[:120]!r}")
    i = 1
    while i < len(toks) and toks[i].startswith("-"):
        i += 2 if (toks[i] in VALUE_OPTS and "=" not in toks[i]) else 1
    if i >= len(toks):
        raise Refused(f"no script in the recorded submit line: {line[:120]!r}")
    script = toks[i]
    if script.startswith("/") and script.startswith(workdir.rstrip("/") + "/"):
        script = script[len(workdir.rstrip("/")) + 1:]
    return toks[1:i], script, toks[i + 1:]


def v_resubmit(a):
    """The same job again (a time limit hit, a preemption that was not requeued, a node failure). For a job this tool
    submitted, from the ledger; for any other of the user's jobs, from the submit line Slurm kept (sacct SubmitLine)."""
    jid = str(a.jobid)
    if not jid.isdigit():
        raise Refused("a job id is a number")
    q = our_jobs().get(jid)
    why = f"resubmit of {jid}: {a.why}"
    if q:
        return submit(q["run"], q["script"], q.get("args", []), why, a.test_only, q.get("ntasks"),
                      q.get("cpus_per_task"), q.get("time"), q.get("nodes"), q.get("pre_opts", []), resubmit_of=jid)
    r = remote(["sacct", "-j", jid, "-X", "-P", "-n", "--format=WorkDir,Timelimit,SubmitLine%2000"], check=False)
    row = r.stdout.strip().splitlines()
    if not row:
        raise Refused(f"sacct knows no job {jid}")
    wd, limit, line = row[0].split("|", 2)
    opts, script, args = split_submit_line(line, wd)
    t = None if opt_time(opts) else limit         # the limit it ran under, unless the line already sets one
    say(f"job {jid} was: cd {wd} && {line}")
    return submit(wd, script, args, why, a.test_only, time_=t, pre_opts=opts, resubmit_of=jid)


def v_settle(a):
    q = requests().get(a.rid)
    # an unknown outcome, or a request with no outcome at all (the process ended between the request row and sbatch's
    # answer), is settled by hand
    if not q or not ("unknown" in q["events"] or q["events"] == ["request"]):
        raise Refused(f"request {a.rid} has no unknown outcome to settle")
    if a.outcome == "none":
        ledger_add({"event": "settled_none", "rid": a.rid})
        say(f"request {a.rid}: not queued; its job-hours are back in the budget")
    elif a.outcome.isdigit():
        ledger_add({"event": "submitted", "rid": a.rid, "jobid": a.outcome, "job_hours": q.get("job_hours", 0)})
        say(f"request {a.rid}: job {a.outcome}")
    else:
        raise Refused("settle takes a job id or none")
    return OK


def v_cancel(a):
    jid = str(a.jobid)
    if not jid.isdigit():
        raise Refused("a job id is a number")
    q = our_jobs().get(jid)
    if not q and (not a.why or len(a.why.strip()) < 10):
        raise Refused(f"job {jid} was not submitted by this tool: say why with --why (it is logged)")
    remote(["scancel", jid])
    ledger_add({"event": "cancelled", "rid": q["rid"] if q else None, "jobid": jid, "why": (a.why or "").strip()})
    say(f"cancelled {jid}")
    return OK


def job_states(ids):
    """{jobid: (state, elapsed, exit code)} from squeue, then sacct for those that left the queue."""
    out = {}
    q = remote(["squeue", "--me", "-h", "-o", "%i|%T|%M"], check=False).stdout
    for line in q.strip().splitlines():
        jid, st, el = (line.split("|") + ["", ""])[:3]
        if jid in ids:
            out[jid] = (st, el, "")
    rest = [j for j in ids if j not in out]
    if rest:
        s = remote(["sacct", "-X", "-n", "-P", "-j", ",".join(rest), "--format=JobID,State,Elapsed,ExitCode"],
                   check=False).stdout
        for line in s.strip().splitlines():
            jid, st, el, code = (line.split("|") + [""] * 4)[:4]
            if jid in rest:
                out[jid] = ((st.split() or ["UNKNOWN"])[0], el, code)
    return out


NEXT_STEP = {"COMPLETED": "fetch the data", "TIMEOUT": "resubmit (it continues if the code skips finished work)",
             "PREEMPTED": "resubmit", "NODE_FAIL": "resubmit", "BOOT_FAIL": "resubmit",
             "FAILED": "read `errors` and `job`, fix, push, pull, resubmit", "OUT_OF_MEMORY": "raise --mem, resubmit",
             "CANCELLED": "find out who cancelled it before resubmitting", "DEADLINE": "resubmit",
             "GONE": "neither squeue nor sacct knows it: check the job id (`job <jobid>`, `status`)"}


def v_wait(a):
    """Block until every job given has ended, polling every --every seconds; print each change and how each ended.
    Run it in the background from a session: the session wakes when it returns."""
    ids = [str(j) for j in a.jobids]
    if not all(j.isdigit() for j in ids):
        raise Refused("job ids are numbers")
    # keep the Mac from idle sleep while waiting: sleep drops the VPN and with it the user's login, the one thing
    # agents cannot restore. caffeinate -w ends by itself when this process does. Off: touch <state>/AWAKE_OFF
    if not os.path.exists(sp("AWAKE_OFF")) and os.path.exists(C.caffeinate):
        try:
            subprocess.Popen([C.caffeinate, "-i", "-w", str(os.getpid())], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            say(f"keeping the Mac awake while waiting (touch {sp('AWAKE_OFF')} to stop that)")
        except OSError:
            pass
    deadline = time.time() + a.max_hours * 3600
    last = {}
    down_since = None
    misses, gone = {}, set()
    while True:
        try:
            st = job_states(ids)
        except (Down, Refused):
            # the machine slept or the VPN dropped (a dead link can hang a call past its timeout, which reads as
            # Refused): the jobs keep running on the cluster; wait for the next login
            if down_since is None:
                down_since = now()
                say(f"{now()[:16]} the connection is down; waiting for the user to log in again "
                    f"({login_sentence()}). The jobs keep running.")
            if time.time() > deadline:
                say(f"connection still down after {a.max_hours} h; run wait again once the user has logged in")
                return DOWN
            time.sleep(a.every)
            continue
        if down_since is not None:
            say(f"{now()[:16]} connection back (down since {down_since[:16]})")
            down_since = None
        # a job neither squeue nor sacct knows (a mistyped id, purged accounting) on three answered polls in a row is
        # GONE, as the watcher marks it, instead of being waited on until --max-hours
        for j in ids:
            if j in st:
                misses.pop(j, None)
            else:
                misses[j] = misses.get(j, 0) + 1
                if misses[j] >= 3:
                    gone.add(j)
        for j in gone:
            st.setdefault(j, ("GONE", "", ""))
        for j in ids:
            if j in st and st[j][0] != last.get(j):
                say(f"{now()[:16]} job {j}: {st[j][0]} (elapsed {st[j][1]})")
                last[j] = st[j][0]
        if ids and all(j in st and st[j][0] in TERMINAL | {"GONE"} for j in ids):
            say("all ended:")
            for j in ids:
                s, el, code = st[j]
                say(f"  {j} {s} after {el} exit {code}: next, {NEXT_STEP.get(s, 'look at it')}")
            return OK
        if time.time() > deadline:
            say(f"still running after {a.max_hours} h; run wait again")
            return ERR
        time.sleep(a.every)


RUN_BANNED = [
    (re.compile(r"(?<![\w.-])(sbatch|srun|salloc|scancel|scontrol)(?![\w.-])"),
     "job control goes through submit, resubmit and cancel, so the budget and the ledger stay right"),
    (re.compile(r"(?<![\w.-])rm(?:\s+-[\w-]+)*?\s+(-[a-zA-Z]*[rR]|--recursive)"),
     "rm -r: deleting folders on the cluster is the user's to do"),
]


def v_run(a):
    """A shell command on the login node, for what the other verbs do not cover: clone a repository, add a Julia
    package, a small awk over job output. Login nodes are shared: nothing heavy (the heavy work is a job)."""
    cmd = a.cmd
    for rx, what in RUN_BANNED:
        if rx.search(cmd):
            raise Refused(what)
    log(f"run {cmd[:300]}")
    r = remote_cmd("nice -n 10 bash -lc " + shlex.quote(cmd), timeout=a.timeout)
    out = (r.stdout + ("\n" + r.stderr if r.stderr.strip() else "")).rstrip()
    say(out[-20000:] if len(out) > 20000 else out)
    return OK if r.returncode == 0 else ERR


def v_disk(a):
    s = site()
    cmd = "du -sh ~ 2>/dev/null"
    if s["scratch"]:
        if not SAFE_SHELL_PATH.match(s["scratch"]):
            raise Refused(f"scratch in {site_path()}: letters, digits, . _ / - and $USER-style names only")
        cmd += f"; du -sh {s['scratch']} 2>/dev/null"
    r = remote_cmd(cmd, timeout=1800)
    say(r.stdout.strip() + (f"\n(the user's allowance: {s['disk_allowance']})" if s["disk_allowance"] else ""))
    return OK


# ---- verbs: watching ------------------------------------------------------------------------------------------------

def v_status(a):
    mine = our_jobs()
    q = remote(["squeue", "--me", "-o", "%.12i %.9P %.20j %.2t %.12M %.12l %.6D %.6C %R"]).stdout.rstrip("\n")
    say("queue (* = submitted by this tool):")
    for line in q.split("\n"):
        jid = line.split()[0] if line.split() else ""
        say(("* " if jid in mine else "  ") + line)
    s = remote(["sacct", "-X", "-S", f"now-{int(a.days)}days",
                "--format=JobID,JobName%20,State,Elapsed,NCPUS,End"]).stdout.rstrip("\n")
    say(f"\nlast {a.days} days:")
    for line in s.split("\n"):
        jid = line.split()[0] if line.split() else ""
        say(("* " if jid in mine else "  ") + line)
    return OK


def v_job(a):
    if not str(a.jobid).isdigit():
        raise Refused("a job id is a number")
    r = remote(["sacct", "-j", str(a.jobid), "-X", "-P", "--format=JobID,JobName,State,ExitCode,Submit,Start,End,"
                "Elapsed,Timelimit,NCPUS,NNodes,ReqMem,MaxRSS,WorkDir"], check=False)
    rows = [l.split("|") for l in r.stdout.strip().splitlines()]
    if len(rows) >= 2:
        for k, v in zip(rows[0], rows[1]):
            say(f"{k:>10}  {v}")
    else:
        say(r.stdout + r.stderr)
    s = remote(["seff", str(a.jobid)], check=False)
    if s.returncode == 0:
        say("\n" + s.stdout.strip())
    q = our_jobs().get(str(a.jobid))
    say(f"\nsubmitted by this tool: {q['run']}/{q['script']} - {q['why']}" if q else "\nnot submitted by this tool")
    return OK


def v_count(a):
    argv = ["find", rpath(a.path), "-type", "f"]
    if a.name:
        if not SAFE_GLOB.match(a.name):
            raise Refused(f"--name {a.name!r}: a plain pattern like '*.csv'")
        argv += ["-name", a.name]
    if a.newer:
        argv += ["-newer", rpath(a.newer)]
    r = remote(argv + ["-printf", "."], timeout=600, check=False)
    say(f"{len(r.stdout)} files")
    if r.returncode:
        say(r.stderr.strip()[-300:])
    return OK


ERR_PAT = r"error|exception|killed|oom|out of memory|due to time limit|cancelled|segmentation|signal [0-9]+|stacktrace"


def v_errors(a):
    inc = f"*{a.job}*" if a.job else "slurm*"
    if a.job and not str(a.job).isdigit():
        raise Refused("--job takes a job id")
    r = remote(["grep", "-r", "-n", "-i", "-E", ERR_PAT, f"--include={inc}", "--", rpath(a.path)], timeout=300,
               check=False)
    lines = r.stdout.splitlines()
    if not lines:
        say("no error lines" + (f" ({r.stderr.strip()[-200:]})" if r.returncode > 1 else ""))
        return OK
    per = {}
    for l in lines:
        per.setdefault(l.split(":", 1)[0], []).append(l)
    for f, ls in sorted(per.items()):
        say(f"{f}: {len(ls)} lines")
        for l in ls[:a.n]:
            say("   " + l.split(":", 1)[1][:240])
    return OK


def v_ls(a):
    r = remote(["ls", "-la", "--", rpath(a.path)], check=False)
    sys.stdout.write(r.stdout)
    if r.returncode:
        say(r.stderr.strip())
    return r.returncode and ERR


def v_tail(a):
    r = remote(["tail", "-n", str(int(a.n)), "--", rpath(a.path)], check=False)
    sys.stdout.write(r.stdout)
    if r.returncode:
        say(r.stderr.strip())
    return r.returncode and ERR


def event(row):
    with open(sp("events.jsonl"), "a") as f:
        lock_file(f)
        f.write(json.dumps({"ts": now(), **row}) + "\n")


def v_watch(a):
    """One poll. Polls only while a job is queued or running (ours or the user's) or a request is unresolved, so an
    idle shared connection can still close by itself."""
    if os.path.exists(sp("WATCH_OFF")):
        return OK
    os.makedirs(C.state, exist_ok=True)
    jf = sp("jobs.json")
    try:
        known = json.load(open(jf))
    except (FileNotFoundError, ValueError):
        known = {}
    live = {j for j, v in known.items() if j != "_connection" and v.get("state") not in TERMINAL | {"GONE"}}
    # A submission writes the ledger, not jobs.json, so once every job in jobs.json had ended a new one went
    # unwatched. Our jobs from the last week that jobs.json has not seen end count as live.
    week = time.time() - 7 * 86400
    for jid, q in our_jobs().items():
        try:
            t = dt.datetime.fromisoformat(q["req_ts"]).timestamp()
        except (KeyError, TypeError, ValueError):
            continue
        if t >= week and known.get(jid, {}).get("state") not in TERMINAL | {"GONE"}:
            live.add(jid)
    def recent(q):
        try:
            return dt.datetime.fromisoformat(q["req_ts"]).timestamp() >= week
        except (KeyError, TypeError, ValueError):
            return False
    # an unresolved request keeps the watcher polling for a week; after that `cluster.py settle` is the way out
    unresolved = [rid for rid, q in requests().items() if q["events"][-1] in ("request", "unknown") and recent(q)]
    if not (a.force or live or unresolved or not known):
        return OK
    up = connected()
    was = known.get("_connection", {}).get("state")
    if not up:
        if was != "down":
            event({"kind": "connection", "state": "down"})
            known["_connection"] = {"state": "down", "ts": now()}
            json.dump(known, open(jf, "w"), indent=1)
        return DOWN
    if was == "down":
        event({"kind": "connection", "state": "up"})
    known["_connection"] = {"state": "up", "ts": now()}
    q = remote(["squeue", "--me", "-h", "-o", "%i|%j|%T|%M|%l|%C|%P"]).stdout
    seen = {}
    for line in q.strip().splitlines():
        jid, name, st, used, lim, cpus, part = line.split("|")
        seen[jid] = {"name": name, "state": st, "elapsed": used, "limit": lim, "cpus": cpus, "partition": part}
    gone = [j for j in live if j not in seen]
    if gone:
        s = remote(["sacct", "-X", "-n", "-P", "-j", ",".join(gone), "--format=JobID,JobName,State,Elapsed,ExitCode"],
                   check=False).stdout
        for line in s.strip().splitlines():
            jid, name, st, used, code = (line.split("|") + [""] * 5)[:5]
            seen[jid] = {"name": name, "state": st.split()[0] if st else "UNKNOWN", "elapsed": used, "exit": code}
        for j in gone:
            seen.setdefault(j, {"name": known.get(j, {}).get("name", ""), "state": "GONE"})
    mine = our_jobs()
    for jid, v in seen.items():
        old = known.get(jid, {}).get("state")
        if old != v["state"]:
            event({"kind": "job", "jobid": jid, "name": v["name"], "from": old, "to": v["state"],
                   "ours": jid in mine, "run": mine.get(jid, {}).get("run"), "elapsed": v.get("elapsed", "")})
        known[jid] = {**known.get(jid, {}), **v, "ts": now()}
    for j in list(known):           # forget finished jobs after a week
        if j != "_connection" and known[j].get("state") in TERMINAL | {"GONE"} and j not in seen and \
                time.time() - dt.datetime.fromisoformat(known[j]["ts"]).timestamp() > 7 * 86400:
            del known[j]
    tmp = jf + ".tmp"
    json.dump(known, open(tmp, "w"), indent=1)
    os.replace(tmp, jf)
    return OK


# ---- verbs: results and records -------------------------------------------------------------------------------------

def v_fetch(a):
    src = rpath(a.path)
    r = remote(["du", "-sb", "--", src], check=False)
    if r.returncode:
        raise RuntimeError(f"cannot read {src} on the cluster: {r.stderr.strip()[-300:]}")
    size = int(r.stdout.split()[0])
    dest = os.path.abspath(os.path.expanduser(a.dest))
    if size > C.big_bytes:
        if not C.external:
            raise Refused(f"{src} is {size / 2**30:.1f} GB; data this large needs big_fetch_dir in {site_path()} "
                          f"(ask the user where it may go)")
        ext = os.path.abspath(os.path.expanduser(C.external)).rstrip(os.sep)
        if not os.path.isdir(ext):
            raise Refused(f"{src} is {size / 2**30:.1f} GB and {ext} is not there (not mounted?); ask the user to "
                          f"plug it in")
        if not (dest + os.sep).startswith(ext + os.sep):
            raise Refused(f"{src} is {size / 2**30:.1f} GB; fetch it under {ext}, not {dest}")
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    if by_tar():
        fetch_tar(src, dest)
    else:
        rsync(f"{C.target}:{src}", dest)
    prov = {"source": f"{C.name}:~/{src}", "fetched": now(), "bytes": size, "agent": C.agent}
    if a.job:
        prov["jobid"] = str(a.job)
        q = our_jobs().get(str(a.job))
        if q:
            prov.update({"run": q["run"], "script": q["script"], "args": q.get("args", []), "why": q["why"]})
    run = src.split("/")[1] if src.startswith(C.remote_root + "/") and src.count("/") >= 1 else None
    if run:
        meta = remote(["cat", "--", f"{C.remote_root}/{run}/AGENT_RUN.json"], check=False)
        if meta.returncode == 0:
            try:
                prov["code"] = json.loads(meta.stdout)
            except ValueError:
                pass
    pdir = dest if os.path.isdir(dest) else os.path.dirname(dest)
    pfile = os.path.join(pdir, "PROVENANCE.json")
    old = []
    if os.path.exists(pfile):
        try:
            old = json.load(open(pfile))
            old = old if isinstance(old, list) else [old]
        except ValueError:
            old = []
    json.dump(old + [prov], open(pfile, "w"), indent=1)
    ledger_add({"event": "fetch", "source": src, "dest": dest, "bytes": size, "jobid": prov.get("jobid")})
    log(f"fetch {src} -> {dest} ({size} bytes)")
    say(f"fetched {size / 2**20:.1f} MB to {dest} (where it came from: {pfile})")
    return OK


def v_ledger(a):
    for rid, q in requests().items():
        say(f"{q.get('ts', '')[:16]} {rid} {q['events'][-1]:12} {q.get('jobid', ''):>10} {q.get('job_hours', 0):>7.1f} "
            f"job-h  {q.get('run', '')}/{q.get('script', '')} {' '.join(q.get('args', []))}  {q.get('why', '')[:70]}")
    tot, win, left = budget_left()
    spent = tot - left
    say(f"budget {tot:.0f} job-hours per {win:.0f} h: {spent:.1f} requested in that window, {left:.1f} left"
        + ("" if tot else f"  (budget_job_hours in {site_path()} is 0: nothing can be submitted)"))
    return OK


def main(argv=None):
    p = argparse.ArgumentParser(prog="cluster.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--agent", help="who is asking (a session or agent id), recorded in the ledger")
    s = p.add_subparsers(dest="verb", required=True)
    s.add_parser("check")
    s.add_parser("site")
    x = s.add_parser("push"); x.add_argument("local"); x.add_argument("run")
    x = s.add_parser("push-repo"); x.add_argument("repo"); x.add_argument("run"); x.add_argument("--path")
    x = s.add_parser("env"); x.add_argument("--julia"); x.add_argument("--pkg", action="append")
    x = s.add_parser("lint"); x.add_argument("run"); x.add_argument("script"); x.add_argument("--time")
    x.add_argument("--arg", action="append", dest="args", default=[], help="one script argument (repeat for more)")
    for name in ("submit", "resubmit"):
        x = s.add_parser(name)
        if name == "submit":
            x.add_argument("run"); x.add_argument("script")
            x.add_argument("--ntasks", type=int); x.add_argument("--time")
            x.add_argument("--cpus-per-task", type=int); x.add_argument("--nodes", type=int)
        else:
            x.add_argument("jobid")
        x.add_argument("--why", default=""); x.add_argument("--test-only", action="store_true")
        if name == "submit":
            x.add_argument("--arg", action="append", dest="args", default=[],
                           help="one argument passed to the script (repeat for more)")
    x = s.add_parser("pull"); x.add_argument("place"); x.add_argument("--anyway", action="store_true")
    x = s.add_parser("wait"); x.add_argument("jobids", nargs="+"); x.add_argument("--every", type=int, default=600)
    x.add_argument("--max-hours", type=float, default=80)
    x = s.add_parser("run"); x.add_argument("cmd"); x.add_argument("--timeout", type=int, default=1800)
    s.add_parser("disk")
    x = s.add_parser("settle"); x.add_argument("rid"); x.add_argument("outcome")
    x = s.add_parser("cancel"); x.add_argument("jobid"); x.add_argument("--why", default="")
    x = s.add_parser("status"); x.add_argument("--days", type=int, default=7)
    x = s.add_parser("job"); x.add_argument("jobid")
    x = s.add_parser("count"); x.add_argument("path"); x.add_argument("--name"); x.add_argument("--newer")
    x = s.add_parser("errors"); x.add_argument("path"); x.add_argument("--job"); x.add_argument("-n", type=int, default=5)
    x = s.add_parser("ls"); x.add_argument("path", nargs="?", default=".")
    x = s.add_parser("tail"); x.add_argument("path"); x.add_argument("-n", type=int, default=40)
    x = s.add_parser("watch"); x.add_argument("--force", action="store_true")
    x = s.add_parser("fetch"); x.add_argument("path"); x.add_argument("dest"); x.add_argument("--job")
    s.add_parser("ledger")
    a = p.parse_args(argv)
    if a.agent:
        os.environ["CLUSTER_AGENT"] = a.agent
    # not set up comes first: nothing is read, written or sent before the site file is there
    try:
        site()
    except NotSetUp as e:
        say(f"the cluster kit is not set up ({e}): run `{SETUP}`")
        return NOT_SET_UP
    if os.path.exists(sp("OFF")):
        say(f"the cluster tool is off ({sp('OFF')})")
        return OFF
    try:
        return globals()["v_" + a.verb.replace("-", "_")](a) or OK
    except Down as e:
        say(str(e)); return DOWN
    except Refused as e:
        say("refused: " + str(e)); return REFUSED
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        say("error: " + str(e)); return ERR


if __name__ == "__main__":
    sys.exit(main())
