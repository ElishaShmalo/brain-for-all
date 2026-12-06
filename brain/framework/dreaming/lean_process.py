"""Windows subprocess tree owned by a native Job Object before its first instruction.

The child starts suspended. A failed job assignment never launches it. Cleanup
uses native handles and cannot select an unrelated process by a reused PID.
"""
import ctypes as c
from ctypes import wintypes as w
import json
import os
import subprocess
import time

# The job's committed memory is capped (JOB_OBJECT_LIMIT_JOB_MEMORY), so the kernel refuses an allocation past the cap
# at once. Before 5 Oct 2026 the only memory guard was lean_check's admission poll, every 15 s, and one compile grew to
# 38 GB between two polls; commit reached 99.9 pct of the machine's limit before the poll stopped it. A one-line Mathlib
# compile commits about 4 GB (4,098 MB measured on 5 Oct, most of it the .olean files read in), and under a 2 GB cap
# Mathlib does not load at all. LEAN_JOB_MEMORY_MB overrides the cap; 0 removes it. Every run's peak goes to PEAK_LOG.
CAP_MB = 16384
PEAK_LOG = os.environ.get("LEAN_PEAK_LOG") or os.path.join(os.path.expanduser("~"), "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "dreaming",
                                                             "lean_process_peaks.jsonl")


def cap_mb():
    try:
        return max(0, int(os.environ.get("LEAN_JOB_MEMORY_MB", CAP_MB)))
    except ValueError:
        return CAP_MB


def priority_class():
    """8 Oct 21:1x (an agent, pp1's question): on the saturated laptop a BelowNormal compile never finishes - 0 of 32
    on 8 Oct; a measured pair at 20:56-21:09, same compiler, Mathlib and imports: BelowNormal with Windows power throttling
    turned off timed out at 600 s with 21 s of CPU, Normal finished in 135 s at 4,097 MB. Throttling is not the cause;
    priority is. Normal while the compute governor says the author is away (run_bounded.py's rule); BelowNormal while he is
    present (his rule: background work stays BelowNormal). LEAN_PRIORITY=normal|belownormal overrides."""
    return subprocess.NORMAL_PRIORITY_CLASS if normal_priority() else subprocess.BELOW_NORMAL_PRIORITY_CLASS


def normal_priority():
    """The rule priority_class documents, as a yes/no both platforms share (_run_posix maps no to nice 10)."""
    ov = os.environ.get("LEAN_PRIORITY", "").strip().lower()
    if ov == "normal":
        return True
    if ov == "belownormal":
        return False
    try:
        with open(os.path.join(os.path.expanduser("~"), "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "compute", "compute_state.json"), encoding="utf-8") as f:
            st = json.load(f)
        if st.get("owner_away") is True or "away" in str(st.get("mode", "")):
            return True
    except (OSError, ValueError):
        pass
    return False


def record(row):
    try:
        with open(PEAK_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except OSError:
        pass                                  # the peak log is a record, never a reason for a compile to fail


class BasicLimit(c.Structure):
    _fields_ = [("process_time", c.c_longlong), ("job_time", c.c_longlong),
                ("flags", w.DWORD), ("min_working_set", c.c_size_t),
                ("max_working_set", c.c_size_t), ("active_limit", w.DWORD),
                ("affinity", c.c_size_t), ("priority", w.DWORD), ("scheduling", w.DWORD)]


class IoCounters(c.Structure):
    _fields_ = [(name, c.c_ulonglong) for name in
                ("read_ops", "write_ops", "other_ops", "read_bytes", "write_bytes", "other_bytes")]


class ExtendedLimit(c.Structure):
    _fields_ = [("basic", BasicLimit), ("io", IoCounters),
                ("process_memory", c.c_size_t), ("job_memory", c.c_size_t),
                ("peak_process_memory", c.c_size_t), ("peak_job_memory", c.c_size_t)]


def run(argv, *, input=None, cwd=None, timeout=600, progress=None, env=None):
    if os.name != "nt":
        return _run_posix(argv, input=input, cwd=cwd, timeout=timeout, progress=progress, env=env)
    import psutil
    k = c.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.argtypes = [c.c_void_p, w.LPCWSTR]
    k.CreateJobObjectW.restype = w.HANDLE
    k.SetInformationJobObject.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
    k.SetInformationJobObject.restype = w.BOOL
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    k.AssignProcessToJobObject.restype = w.BOOL
    k.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
    k.TerminateJobObject.restype = w.BOOL
    k.CloseHandle.argtypes = [w.HANDLE]
    k.CloseHandle.restype = w.BOOL
    k.OpenThread.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    k.OpenThread.restype = w.HANDLE
    k.GetProcessIdOfThread.argtypes = [w.HANDLE]
    k.GetProcessIdOfThread.restype = w.DWORD
    k.ResumeThread.argtypes = [w.HANDLE]
    k.ResumeThread.restype = w.DWORD
    k.QueryInformationJobObject.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.POINTER(w.DWORD)]
    k.QueryInformationJobObject.restype = w.BOOL
    cap = cap_mb()
    started = time.time()

    def peak_mb():
        info = ExtendedLimit()
        if not k.QueryInformationJobObject(job, 9, c.byref(info), c.sizeof(info), None):
            return None
        return round(info.peak_job_memory / 2 ** 20)

    def at_cap(peak):
        # an allocation the cap refuses is never counted, so the peak stops short of the cap: within 5 pct is the cap
        return bool(cap and peak is not None and peak >= 0.95 * cap)

    noted = []

    def note(peak, code, timed_out=False, stopped=False):
        noted.append(1)
        record({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "argv0": os.path.basename(str(argv[0])), "cap_mb": cap,
                "peak_mb": peak, "at_cap": at_cap(peak), "exit": code, "timed_out": timed_out,
                "stopped_by_caller": stopped, "seconds": round(time.time() - started, 1)})
        return ("\nThe compile was stopped at its memory cap of %d MB (peak %d MB).\n" % (cap, peak)) if at_cap(peak) else ""

    def checked(value):
        if not value:
            raise c.WinError(c.get_last_error())
        return value

    job = checked(k.CreateJobObjectW(None, None))
    proc = None
    assigned = False
    try:
        limits = ExtendedLimit()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if cap:
            limits.basic.flags |= 0x200  # JOB_OBJECT_LIMIT_JOB_MEMORY: committed memory of the whole tree
            limits.job_memory = cap * 2 ** 20
        checked(k.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits)))
        flags = subprocess.CREATE_NO_WINDOW | priority_class() | 0x4
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8", errors="replace",
                                creationflags=flags)
        if progress:
            progress({"phase": "created_suspended", "pid": proc.pid})
        # Popen retains this native handle until process cleanup. The child is suspended.
        checked(k.AssignProcessToJobObject(job, w.HANDLE(int(proc._handle))))
        assigned = True
        threads = psutil.Process(proc.pid).threads()
        if len(threads) != 1:
            raise RuntimeError("Expected one suspended initial thread; refusing ambiguous launch")
        thread = checked(k.OpenThread(0x0802, False, threads[0].id))
        try:
            if k.GetProcessIdOfThread(thread) != proc.pid:
                raise RuntimeError("Initial thread ownership changed")
            suspend_count = k.ResumeThread(thread)
            if progress:
                progress({"phase": "resumed", "previous_suspend_count": suspend_count})
            if suspend_count == 0xFFFFFFFF:
                raise c.WinError(c.get_last_error())
            if suspend_count != 1:
                raise RuntimeError("Unexpected suspend count; refusing to override another process controller")
        finally:
            k.CloseHandle(thread)
        start = time.monotonic()
        pending_input = input
        while True:
            try:
                out, err = proc.communicate(pending_input, timeout=min(15, max(0.01, timeout - (time.monotonic() - start))))
                break
            except subprocess.TimeoutExpired as exc:
                pending_input = None
                elapsed = time.monotonic() - start
                if progress:
                    progress({"phase": "waiting", "seconds": round(elapsed, 3), "root_exit_code": proc.poll()})
                if elapsed >= timeout:
                    checked(k.TerminateJobObject(job, 124))
                    out, err = proc.communicate(timeout=15)
                    err = (err or "") + note(peak_mb(), proc.returncode, timed_out=True)
                    raise subprocess.TimeoutExpired(argv, timeout, output=out, stderr=err) from exc
        err = (err or "") + note(peak_mb(), proc.returncode)
        return subprocess.CompletedProcess(argv, proc.returncode, out, err)
    finally:
        if proc is not None and proc.poll() is None:
            if assigned:
                k.TerminateJobObject(job, 125)
            else:
                proc.kill()  # native handle; never resumed, so no descendants exist
        if not noted and assigned:           # stopped by the caller, such as lean_check's admission poll
            note(peak_mb(), proc.poll() if proc is not None else None, stopped=True)
        k.CloseHandle(job)  # also closes any remaining descendants owned by this call
        if proc is not None:
            try:
                proc.wait(timeout=15)
            finally:
                for pipe in (proc.stdin, proc.stdout, proc.stderr):
                    if pipe is not None:
                        pipe.close()


def _run_posix(argv, *, input=None, cwd=None, timeout=600, progress=None, env=None):
    """run() off Windows: same arguments, return value, TimeoutExpired, cap message and peak-log row.

    There is no Job Object here. The child leads a new session, so its process group holds every descendant that does
    not leave it (Lean does not), and killpg reaches them all. macOS does not enforce RLIMIT_AS and Lean maps far more
    address space than it commits, so the memory cap is a watch, not a kernel refusal: the tree's resident memory is
    sampled about once a second and the group is killed when it reaches the cap. So the logged peak is sampled RSS, not
    committed memory, a run shorter than a second logs no peak, and a compile killed at the cap or at the timeout ends
    by SIGKILL (exit -9) where Windows gives 124. Below normal (normal_priority() false) is nice 10, or the parent's
    nice if that is already higher; normal leaves the parent's nice.
    """
    import signal
    import psutil
    # Resident memory cannot reach 16 GB on a 16 GB machine (macOS compresses first), so the Windows default would never
    # fire; unless LEAN_JOB_MEMORY_MB is set, the cap is half the machine's RAM, still twice a one-line Mathlib compile.
    cap = cap_mb() if os.environ.get("LEAN_JOB_MEMORY_MB") else min(CAP_MB, psutil.virtual_memory().total // 2 ** 21)
    started = time.time()
    peak = [None]
    seen = {}       # every process of the tree ever sampled, as psutil handles, which refuse a reused pid
    noted = []

    def sample():
        try:
            root = psutil.Process(proc.pid)
            tree = [root] + root.children(recursive=True)
        except psutil.Error:
            return None
        total = 0
        for p in tree:
            try:
                total += p.memory_info().rss
                seen.setdefault(p.pid, p)
            except psutil.Error:
                pass
        mb = round(total / 2 ** 20)
        peak[0] = mb if peak[0] is None else max(peak[0], mb)
        return mb

    def at_cap(value):
        return bool(cap and value is not None and value >= 0.95 * cap)

    def note(code, timed_out=False, stopped=False, capped=False):
        noted.append(1)
        record({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "argv0": os.path.basename(str(argv[0])), "cap_mb": cap,
                "peak_mb": peak[0], "at_cap": capped or at_cap(peak[0]), "exit": code, "timed_out": timed_out,
                "stopped_by_caller": stopped, "seconds": round(time.time() - started, 1)})
        return ("\nThe compile was stopped at its memory cap of %d MB (peak %d MB).\n" % (cap, peak[0])) if capped else ""

    def group_alive():
        for p in seen.values():
            try:
                if p.pid != proc.pid and p.is_running() and os.getpgid(p.pid) == proc.pid:
                    return True
            except (psutil.Error, OSError):
                pass
        return False

    def root_exit():
        """The root's exit code without reaping it: an unreaped root (running or a zombie) keeps its pid, and so its
        group id, from being reused, which is what makes killpg safe."""
        if proc.returncode is not None:
            return proc.returncode
        if not hasattr(os, "waitid"):
            # macOS Python before 3.13 has no os.waitid (the installer accepts 3.11): a running root reads None, and
            # only a root that has exited (a zombie, or gone) is reaped for its code
            try:
                if psutil.Process(proc.pid).status() != psutil.STATUS_ZOMBIE:
                    return None
            except psutil.Error:
                pass
            return proc.poll()
        try:
            info = os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        except ChildProcessError:
            return proc.poll()
        if info is None:
            return None
        return info.si_status if info.si_code == os.CLD_EXITED else -info.si_status

    def kill_tree():
        # While the root is unreaped, or a member of its group still runs, the group id cannot belong to anyone else.
        if proc.returncode is None or group_alive():
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        for p in list(seen.values()):
            if p.pid != proc.pid:
                try:
                    p.kill()
                except psutil.Error:
                    pass

    nice = 0 if normal_priority() else 10

    def lower_priority():
        # Absolute like a Windows priority class: nice 10, or the parent's own if that is already lower. An
        # unprivileged process cannot raise its priority, so "normal" under a niced parent stays at the parent's.
        os.setpriority(os.PRIO_PROCESS, 0, max(nice, os.getpriority(os.PRIO_PROCESS, 0)))

    proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace",
                            start_new_session=True, preexec_fn=lower_priority if nice else None)
    try:
        if progress:
            progress({"phase": "started", "pid": proc.pid})
        start = time.monotonic()
        next_report = 15
        pending_input = input
        capped = False
        while True:
            try:
                out, err = proc.communicate(pending_input, timeout=min(1, max(0.01, timeout - (time.monotonic() - start))))
                break
            except subprocess.TimeoutExpired as exc:
                pending_input = None
                mb = sample()
                elapsed = time.monotonic() - start
                if cap and mb is not None and mb >= cap:
                    capped = True
                    kill_tree()
                    out, err = proc.communicate(timeout=15)
                    break
                if progress and elapsed >= next_report:
                    next_report += 15
                    progress({"phase": "waiting", "seconds": round(elapsed, 3), "root_exit_code": root_exit()})
                if elapsed >= timeout:
                    kill_tree()
                    out, err = proc.communicate(timeout=15)
                    err = (err or "") + note(proc.returncode, timed_out=True)
                    raise subprocess.TimeoutExpired(argv, timeout, output=out, stderr=err) from exc
        err = (err or "") + note(proc.returncode, capped=capped)
        return subprocess.CompletedProcess(argv, proc.returncode, out, err)
    finally:
        kill_tree()                           # descendants left behind by a root that exited, as closing the job does
        if not noted:                         # stopped by the caller, such as lean_check's admission poll
            note(root_exit(), stopped=True)
        try:
            proc.wait(timeout=15)
        finally:
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                if pipe is not None:
                    pipe.close()
