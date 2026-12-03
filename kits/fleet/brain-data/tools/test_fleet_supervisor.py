#!/usr/bin/env python3
"""Tests for the fleet supervisor (framework/fleet/supervisor/supervisor.py), on the Mac and on Windows, against a
fake codex. Nothing here resumes a real thread, reads the real home or touches a scheduled job: every run uses a copy
of supervisor.py in a scratch folder (the folder a copy sits in is its state folder), HOME and USERPROFILE point at a
scratch home, and a run that could reach the supervisor's self-disable on Windows is always a dry run or one tick.

    python3 test_fleet_supervisor.py

The fake codex is a Python script named codex.js: the supervisor knows a codex process by codex.js in its command
line or codex in its name. It is started as [python, codex.js, ...], because Windows runs only real programs.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
UP = os.path.dirname(os.path.dirname(HERE))        # brain-data/tools -> the kit folder, or the brain folder once installed
PY = sys.executable
WINDOWS = os.name == "nt"
FAILED = []
PASSED = []
PROCS = []

try:
    import psutil
except ImportError:
    print("FAIL psutil is missing: the supervisor needs it (python -m pip install psutil)")
    sys.exit(1)


def first(paths):
    return next((p for p in paths if p and os.path.isfile(p)), None)


SUPERVISOR = first([os.environ.get("FLEET_SUPERVISOR_PY"),
                    os.path.join(UP, "local", "runtime", "fleet", "supervisor", "supervisor.py"),
                    os.path.join(os.path.dirname(os.path.dirname(UP)), "brain", "framework", "fleet", "supervisor",
                                 "supervisor.py")])
EXAMPLE = first([os.path.join(UP, "manifest.example.json"),
                 os.path.join(UP, "local", "fleet", "supervisor", "manifest.example.json")])

ROOT = tempfile.mkdtemp(prefix="fleetsup_")
HOME = os.path.join(ROOT, "home")
os.makedirs(HOME)
# before the supervisor is imported: it builds its paths from the home folder
os.environ["HOME"] = HOME
os.environ["USERPROFILE"] = HOME
os.environ.pop("FLEET_CONTINUITY_MANIFEST", None)

FAKE_DIR = os.path.join(ROOT, "fake")
os.makedirs(FAKE_DIR)
FAKE = os.path.join(FAKE_DIR, "codex.js")
with open(FAKE, "w", encoding="utf-8") as fh:
    fh.write(r'''import os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
data = sys.stdin.buffer.read().decode("utf-8", "replace")
with open(os.path.join(here, "seen_%d.txt" % os.getpid()), "w", encoding="utf-8") as f:
    f.write(repr(sys.argv[1:]) + "\n" + data)
end = time.time() + 90
while time.time() < end and not os.path.exists(os.path.join(here, "EXIT")):
    time.sleep(0.1)
''')

ENV = dict(os.environ, HOME=HOME, USERPROFILE=HOME, FLEET_NATIVE_CODEX_EXE=FAKE, PYTHONUTF8="1")
ENV.pop("FLEET_CONTINUITY_MANIFEST", None)
N = [0]


def check(name, ok, detail=""):
    (PASSED if ok else FAILED).append(name)
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, ("" if ok else "  (%s)" % (detail,))), flush=True)


def fresh():
    """A new supervisor folder (a copy of supervisor.py) and a work folder for its worker."""
    N[0] += 1
    d = os.path.join(ROOT, "sup%d" % N[0])
    os.makedirs(os.path.join(d, "work"))
    shutil.copy2(SUPERVISOR, os.path.join(d, "supervisor.py"))
    return d


def manifest(d, workers, poll=2, interval=30):
    """A manifest in d; each worker is (enabled, thread id)."""
    soon = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600))
    rows = [{"thread_id": tid, "runtime": "codex", "mesh_agent_id": "test-worker-%d" % i,
             "task": "Read the test folder and report.", "cwd": os.path.join(d, "work"), "enabled": on,
             "service_until": soon, "active_seconds_required": 0, "enrollment_id": str(uuid.uuid4())}
            for i, (on, tid) in enumerate(workers)]
    path = os.path.join(d, "manifest.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"schema": 1, "controller": {"max_concurrent": 2, "sample_interval_seconds": interval,
                                               "accounting_poll_seconds": poll}, "workers": rows}, fh, indent=2)
    return path


def compute(mode="owner_away_open", status="ok", owner_active=False):
    """The governor's state file where the supervisor reads it: <home>/<brain parent>/<brain name>/local/runtime/compute
    (the two names are whatever this copy of the supervisor was installed with)."""
    parent, name = MOD.INSTINCTS_TSV.relative_to(Path(HOME)).parts[:2]
    path = os.path.join(HOME, parent, name, "local", "runtime", "compute", "compute_state.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"status": status, "mode": mode, "owner_active": owner_active}, fh)


def run(d, *args, env=None):
    return subprocess.run([PY, os.path.join(d, "supervisor.py")] + list(args), env=env or ENV, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=90, stdin=subprocess.DEVNULL)


def kinds(sample):
    return [e.get("kind") for e in sample.get("events", [])]


def last_row(d):
    with open(os.path.join(d, "events.jsonl"), encoding="utf-8") as fh:
        return json.loads(fh.read().splitlines()[-1])


def matching(tid):
    """Live processes whose command line names the thread (the fakes), one per tree: a Python launcher that starts the
    real interpreter as its child (a Windows venv) counts once, as the supervisor counts it."""
    found = {}
    for p in psutil.process_iter(["pid", "ppid", "cmdline"]):
        try:
            if tid in " ".join(p.info.get("cmdline") or []):
                found[p.pid] = p.info.get("ppid")
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return sorted(pid for pid, parent in found.items() if parent not in found)


def start_fake(tid):
    p = subprocess.Popen([PY, FAKE, "exec", "resume", tid, "-"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    PROCS.append(p)
    deadline = time.time() + 15
    while time.time() < deadline and not os.path.exists(os.path.join(FAKE_DIR, "seen_%d.txt" % p.pid)):
        time.sleep(0.1)
    return p


def stop_fakes():
    with open(os.path.join(FAKE_DIR, "EXIT"), "w"):
        pass
    for p in PROCS:
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
    PROCS.clear()
    os.remove(os.path.join(FAKE_DIR, "EXIT"))


def load_module():
    spec = importlib.util.spec_from_file_location("fleet_supervisor_under_test", os.path.join(fresh(), "supervisor.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def same(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


# ---------------------------------------------------------------------------------------------------------------


def test_validate():
    d = fresh()
    m = manifest(d, [(True, str(uuid.uuid4()))])
    r = run(d, "--manifest", m, "--validate")
    check("--validate accepts a filled manifest", r.returncode == 0 and "manifest valid: 1 " in r.stdout,
          (r.stdout + r.stderr)[-400:])
    named = r.stdout.split("native codex: ")[-1].strip() if "native codex: " in r.stdout else ""
    check("--validate names the codex it would run", same(named, FAKE), r.stdout[-200:])
    if EXAMPLE:
        r = run(d, "--manifest", EXAMPLE, "--validate")
        check("--validate refuses the example manifest (placeholders)", r.returncode != 0, r.stdout[-200:])
    else:
        check("example manifest found", False, "no manifest.example.json beside the kit or in the brain")
    with open(m, encoding="utf-8") as fh:
        data = json.load(fh)
    data["workers"][0]["enabled"] = "yes"
    with open(m, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    r = run(d, "--manifest", m, "--validate")
    check("--validate refuses a truthy enabled", r.returncode != 0 and "JSON boolean" in r.stderr, r.stderr[-200:])


def test_dry_run():
    compute()
    d = fresh()
    tid = str(uuid.uuid4())
    m = manifest(d, [(True, tid)])
    r = run(d, "--manifest", m, "--once", "--dry-run")
    try:
        sample = json.loads(r.stdout)
    except ValueError:
        sample = {}
    ev = [e for e in sample.get("events", []) if e.get("kind") == "dry-run-launch"]
    check("--once --dry-run plans the launch", r.returncode == 0 and len(ev) == 1 and ev[0].get("thread_id") == tid,
          (r.stdout + r.stderr)[-400:])
    wrote = [f for f in os.listdir(d) if f in ("state.json", "events.jsonl", "locks")]
    check("--dry-run writes no state", not wrote, wrote)
    check("--dry-run starts no codex", not matching(tid), matching(tid))
    compute(mode="throttle")
    r = run(d, "--manifest", m, "--once", "--dry-run")
    sample = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}
    check("a throttled governor pauses launches", "launch-paused-compute" in kinds(sample)
          and "dry-run-launch" not in kinds(sample), kinds(sample))
    compute()


def test_disabled():
    compute()
    d = fresh()
    tid = str(uuid.uuid4())
    m = manifest(d, [(False, tid)])
    r = run(d, "--manifest", m, "--once", "--dry-run")
    sample = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}
    rows = sample.get("workers") or [{}]
    check("enabled:false is never planned", r.returncode == 0 and "dry-run-launch" not in kinds(sample)
          and rows[0].get("status") == "disabled", (r.stdout + r.stderr)[-300:])
    r = run(d, "--manifest", m, "--once")
    row = last_row(d) if os.path.exists(os.path.join(d, "events.jsonl")) else {}
    check("enabled:false is never launched", r.returncode == 0 and "launched" not in kinds(row)
          and not matching(tid), (r.stdout + r.stderr)[-300:] or kinds(row))


def test_stop():
    compute()
    d = fresh()
    tid = str(uuid.uuid4())
    m = manifest(d, [(True, tid)])
    open(os.path.join(d, "STOP"), "w").close()
    r = run(d, "--manifest", m, "--once", "--dry-run")
    check("STOP: no tick, no output", r.returncode == 0 and not r.stdout.strip(), (r.stdout + r.stderr)[-300:])
    if not WINDOWS:
        # not a dry run: on Windows this would reach the real scheduled task; on the Mac it only finds STOP there
        r = run(d, "--manifest", m)
        wrote = [f for f in os.listdir(d) if f in ("state.json", "events.jsonl")]
        check("STOP: a real run exits at once and writes nothing", r.returncode == 0 and not wrote
              and not matching(tid), (r.stdout + r.stderr)[-300:] or wrote)


def test_singleton():
    d = fresh()
    a = MOD.SingleSupervisor(lock_dir=Path(d))
    b = MOD.SingleSupervisor(lock_dir=Path(d))
    check("singleton: a second holder is refused", a.acquired and not b.acquired, (a.acquired, b.acquired))
    a.close()
    b.close()
    c = MOD.SingleSupervisor(lock_dir=Path(d))
    check("singleton: free again once released", c.acquired)
    c.close()
    # end to end: a looping supervisor holds the lock; a second start exits 0 at once and does nothing
    compute()
    tid = str(uuid.uuid4())
    m = manifest(d, [(True, tid)])
    log = os.path.join(ROOT, "loop%d.out" % N[0])
    with open(log, "w", encoding="utf-8") as out:
        first_run = subprocess.Popen([PY, os.path.join(d, "supervisor.py"), "--manifest", m, "--dry-run"],
                                     env=dict(ENV, PYTHONUNBUFFERED="1"), stdout=out, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL)
    PROCS.append(first_run)
    deadline = time.time() + 30
    while time.time() < deadline and os.path.getsize(log) == 0 and first_run.poll() is None:
        time.sleep(0.2)
    running = first_run.poll() is None and os.path.getsize(log) > 0
    check("singleton: the first supervisor is running", running, open(log, encoding="utf-8").read()[-300:])
    r = run(d, "--manifest", m, "--once", "--dry-run")
    check("singleton: a second supervisor exits 0 and does nothing", r.returncode == 0 and not r.stdout.strip(),
          (r.stdout + r.stderr)[-300:])
    open(os.path.join(d, "STOP"), "w").close()
    try:
        rc = first_run.wait(timeout=30)
    except subprocess.TimeoutExpired:
        first_run.kill()
        rc = "still running 30 s after STOP"
    PROCS.remove(first_run)
    check("STOP ends a running supervisor", rc == 0, rc)


def test_launch_lock():
    d = Path(fresh())
    lock = d / "locks" / "t.launch.lock"
    rec = {"thread_id": "t", "generation": "g1", "pid": os.getpid(), "boot_time": psutil.boot_time(),
           "created_at": "now"}
    check("launch lock: the first create wins", MOD.try_create_launch_lock(lock, rec))
    check("launch lock: a second create loses", not MOD.try_create_launch_lock(lock, dict(rec, generation="g2")))
    check("launch lock: a live owner is never displaced", not MOD.reclaim_stale_launch_lock(lock) and lock.exists())
    gone = subprocess.Popen([PY, "-c", "pass"])
    gone.wait()
    lock.write_text(json.dumps(dict(rec, pid=gone.pid)), encoding="utf-8")
    alive = psutil.pid_exists(gone.pid)
    check("launch lock: a dead owner's lock is reclaimed", alive or (MOD.reclaim_stale_launch_lock(lock)
                                                                     and not lock.exists()))
    MOD.try_create_launch_lock(lock, rec)
    MOD.release_launch_lock(lock, "other")
    check("launch lock: release keeps another generation's lock", lock.exists())
    MOD.release_launch_lock(lock, "g1")
    check("launch lock: release drops its own", not lock.exists())


def test_adoption():
    compute()
    d = fresh()
    tid = str(uuid.uuid4())
    m = manifest(d, [(True, tid)])
    fake = start_fake(tid)
    try:
        r = run(d, "--manifest", m, "--once")
        row = last_row(d) if os.path.exists(os.path.join(d, "events.jsonl")) else {}
        adopted = [e for e in row.get("events", []) if e.get("kind") == "adopted-live-process"]
        check("adoption: a live matching codex is adopted", r.returncode == 0 and len(adopted) == 1
              and adopted[0].get("pid") == fake.pid, (r.stdout + r.stderr)[-300:] or row)
        check("adoption: nothing launched beside it", "launched" not in kinds(row) and matching(tid) == [fake.pid],
              (kinds(row), matching(tid)))
        state = json.load(open(os.path.join(d, "state.json"), encoding="utf-8"))["workers"][tid]
        check("adoption: the state records the adopted pid", state.get("status") == "running"
              and state.get("current_pid") == fake.pid, state)
        twin = start_fake(tid)
        r = run(d, "--manifest", m, "--once")
        row = last_row(d)
        check("adoption: two live copies are reported, none started or killed", "duplicate-detected" in kinds(row)
              and "launched" not in kinds(row) and fake.poll() is None and twin.poll() is None
              and sorted(matching(tid)) == sorted([fake.pid, twin.pid]), (kinds(row), matching(tid)))
    finally:
        stop_fakes()


def test_launch():
    """One real launch, in process, with the fake codex in place of the native binary: the command line the
    supervisor builds, the prompt on stdin, the child's session and priority, no second launch while it lives, and
    the turn's end released."""
    compute()
    d = fresh()
    tid = str(uuid.uuid4())
    m = manifest(d, [(True, tid)])
    os.environ["FLEET_NATIVE_CODEX_EXE"] = FAKE
    real = MOD.codex_command(tid)
    check("command: read-only sandbox, approvals never", real[real.index("--sandbox") + 1] == "read-only"
          and 'approval_policy="never"' in real and real[-4:] == ["resume", tid, "--skip-git-repo-check", "-"], real)
    check("command: no bypass flag", not any("dangerously" in a or "bypass" in a for a in real), real)
    check("command: windows.sandbox only on Windows", ('windows.sandbox="unelevated"' in real) == WINDOWS
          and real.count("-c") == (3 if WINDOWS else 2), real)
    built = MOD.codex_command
    MOD.codex_command = lambda thread_id: [PY, FAKE] + built(thread_id)[1:]
    sup = MOD.Supervisor(Path(m), base=Path(d))
    try:
        s1 = sup.tick()
        ev = [e for e in s1["events"] if e.get("kind") == "launched"]
        pid = ev[0]["pid"] if ev else None
        check("launch: one codex started", len(ev) == 1 and matching(tid) == [pid], (kinds(s1), matching(tid)))
        seen = os.path.join(FAKE_DIR, "seen_%s.txt" % pid)
        deadline = time.time() + 15
        while time.time() < deadline and not (os.path.exists(seen) and "END_FLEET_CHECKPOINT" in open(
                seen, encoding="utf-8").read()):
            time.sleep(0.1)
        text = open(seen, encoding="utf-8").read() if os.path.exists(seen) else ""
        check("launch: the continuation envelope arrives on stdin", "FLEET CONTINUITY ENVELOPE v1" in text
              and "END_FLEET_CHECKPOINT" in text, text[:200])
        if pid:
            if WINDOWS:
                check("launch: the child runs below normal priority",
                      psutil.Process(pid).nice() == psutil.BELOW_NORMAL_PRIORITY_CLASS)
            else:
                check("launch: the child has its own session", os.getsid(pid) == pid, (os.getsid(pid), pid))
                check("launch: the child runs at nice 10 or lower priority",
                      os.getpriority(os.PRIO_PROCESS, pid) >= 10, os.getpriority(os.PRIO_PROCESS, pid))
        s2 = sup.tick()
        check("launch: no second launch while the turn lives", "launched" not in kinds(s2)
              and matching(tid) == [pid], (kinds(s2), matching(tid)))
        check("launch: the launch lock is held", (Path(d) / "locks" / ("%s.launch.lock" % tid)).exists())
        open(os.path.join(FAKE_DIR, "EXIT"), "w").close()
        child = sup.children.get(tid)
        if child:
            child.wait(timeout=15)
        s3 = sup.tick()
        check("launch: the end of the turn is recorded", "turn-exited" in kinds(s3), kinds(s3))
        check("launch: the launch lock is released", not (Path(d) / "locks" / ("%s.launch.lock" % tid)).exists())
    finally:
        MOD.codex_command = built
        for child in sup.children.values():
            if child.poll() is None:
                child.kill()
        if os.path.exists(os.path.join(FAKE_DIR, "EXIT")):
            os.remove(os.path.join(FAKE_DIR, "EXIT"))


def test_park():
    """The Mac twin of disabling the scheduled task: once every worker is satisfied the supervisor writes its STOP."""
    if WINDOWS:
        print("--   park (POSIX only: on Windows the supervisor disables its scheduled task instead)")
        return
    compute()
    d = fresh()
    m = manifest(d, [(False, str(uuid.uuid4()))])
    r = run(d, "--manifest", m)
    check("park: with nothing to supervise the job parks itself with STOP", r.returncode == 0
          and os.path.exists(os.path.join(d, "STOP")), (r.stdout + r.stderr)[-300:])
    r = run(d, "--manifest", m)
    check("park: a parked job exits at once", r.returncode == 0 and len(open(os.path.join(d, "events.jsonl"),
                                                                             encoding="utf-8").read().splitlines()) == 1)


def test_native_lookup():
    """Which codex the supervisor runs: never node, exactly one native binary or a refusal."""
    keep = {k: os.environ.get(k) for k in ("PATH", "APPDATA", "FLEET_NATIVE_CODEX_EXE")}
    os.environ.pop("FLEET_NATIVE_CODEX_EXE", None)
    t = os.path.join(ROOT, "lookup")
    try:
        if WINDOWS:
            os.environ["APPDATA"] = os.path.join(t, "appdata")
            pkg = os.path.join(t, "appdata", "npm", "node_modules", "@openai", "codex", "node_modules", "@openai")
            one = os.path.join(pkg, "codex-win32-x64", "vendor", "x86_64-pc-windows-msvc", "bin", "codex.exe")
            os.makedirs(os.path.dirname(one))
            open(one, "wb").close()
            check("lookup: the vendored codex.exe", same(MOD.native_codex_exe(), one))
            two = os.path.join(pkg, "codex-win32-arm64", "vendor", "aarch64-pc-windows-msvc", "bin", "codex.exe")
            os.makedirs(os.path.dirname(two))
            open(two, "wb").close()
        else:
            native = os.path.join(t, "native", "codex")
            os.makedirs(os.path.dirname(native))
            with open(native, "wb") as fh:
                fh.write(b"\xcf\xfa\xed\xfe" + b"\0" * 60)
            os.chmod(native, 0o755)
            os.environ["PATH"] = os.path.dirname(native)
            check("lookup: a native codex on PATH", same(MOD.native_codex_exe(), native))
            pkg = os.path.join(t, "npm", "lib", "node_modules", "@openai", "codex")
            wrapper = os.path.join(pkg, "bin", "codex.js")
            os.makedirs(os.path.dirname(wrapper))
            with open(wrapper, "w", encoding="utf-8") as fh:
                fh.write("#!/usr/bin/env node\n")
            os.chmod(wrapper, 0o755)
            os.makedirs(os.path.join(t, "npm", "bin"))
            os.symlink(wrapper, os.path.join(t, "npm", "bin", "codex"))
            os.environ["PATH"] = os.path.join(t, "npm", "bin")
            tag = "darwin" if sys.platform == "darwin" else "linux"
            one = os.path.join(pkg, "node_modules", "@openai", "codex-%s-arm64" % tag, "vendor", "aarch64", "codex",
                               "codex")
            os.makedirs(os.path.dirname(one))
            shutil.copy2(native, one)
            check("lookup: the npm wrapper is followed to its vendored binary", same(MOD.native_codex_exe(), one))
            two = os.path.join(os.path.dirname(pkg), "codex-%s-x64" % tag, "vendor", "x86_64", "codex", "codex")
            os.makedirs(os.path.dirname(two))
            shutil.copy2(native, two)
        try:
            MOD.native_codex_exe()
            refused = False
        except RuntimeError:
            refused = True
        check("lookup: two candidates are refused", refused)
    finally:
        for k, v in keep.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def main():
    if not SUPERVISOR:
        print("FAIL supervisor.py not found (set FLEET_SUPERVISOR_PY)")
        return 1
    print("supervisor under test: %s (copied into %s)" % (SUPERVISOR, ROOT))
    global MOD
    MOD = load_module()
    probe = MOD.SingleSupervisor(lock_dir=Path(ROOT))
    if not probe.acquired:
        # Windows only: the mutex is per login session, so a real supervisor running now refuses every test run
        print("FAIL a fleet supervisor is running on this machine (its mutex is held). Create its STOP file, wait "
              "until it exits, run the tests, then remove STOP.")
        probe.close()
        shutil.rmtree(ROOT, ignore_errors=True)
        return 1
    probe.close()
    try:
        for test in (test_validate, test_dry_run, test_disabled, test_stop, test_singleton, test_launch_lock,
                     test_adoption, test_launch, test_park, test_native_lookup):
            try:
                test()
            except Exception as exc:        # one broken test is reported, the rest still run
                check(test.__name__, False, "%s: %s" % (type(exc).__name__, exc))
    finally:
        for p in PROCS:
            if p.poll() is None:
                p.kill()
        shutil.rmtree(ROOT, ignore_errors=True)
    print("\n%d passed, %d failed" % (len(PASSED), len(FAILED)))
    return 1 if FAILED else 0


MOD = None

if __name__ == "__main__":
    sys.exit(main())
