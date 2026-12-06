"""The transport write lock is never held below Normal priority, and the old class comes back on release.

Run: python -X utf8 test_math_transport_lock_priority.py [path to math_transport.py]
The module is loaded from the given path (default: beside this file) with its WRITE_LOCK moved to a temporary folder,
so the live transport's lock is never taken and no lock file is left in the code folder; the live store, ledger and
queue are not opened.
"""
import atexit
import ctypes
import importlib.util
import os
import shutil
import sys
import tempfile

NORMAL, BELOW, IDLE, ABOVE = 0x20, 0x4000, 0x40, 0x8000
if os.name == "nt":
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.GetPriorityClass.argtypes = [ctypes.c_void_p]
    k.GetPriorityClass.restype = ctypes.c_uint
    k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    H = k.GetCurrentProcess()


def cls():
    return k.GetPriorityClass(H)


def setc(c):
    assert k.SetPriorityClass(H, c), "could not set class %x" % c


def load(path):
    spec = importlib.util.spec_from_file_location("mt_under_test", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    # _write_lock reads WRITE_LOCK at call time; the module's own is <its folder>/math_transport_write.lock, which from
    # the runtime folder is the live transport's lock (a nightly transport would wait on this test)
    d = tempfile.mkdtemp(prefix="mt_lock_test_")
    atexit.register(shutil.rmtree, d, True)
    m.WRITE_LOCK = os.path.join(d, "math_transport_write.lock")
    return m


def main_posix():
    """macOS / Linux (30 Nov 2026). The class a process runs at is its nice value, and an unprivileged process can raise
    its nice value but never lower it again (setpriority answers EPERM), so the Windows lift to Normal while the lock is
    held has no posix form: a niced process holds the lock at its own nice. What carries over: taking and releasing the
    lock (fcntl.flock) leaves the nice value as it was, also after an exception inside the block, and a lock another
    descriptor holds still refuses with TimeoutError without touching it."""
    import fcntl
    here = os.path.dirname(os.path.abspath(__file__))
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "math_transport.py")
    m = load(path)
    lock_dir = os.path.dirname(os.path.abspath(m.WRITE_LOCK))
    checks = []

    def check(name, ok):
        checks.append((name, bool(ok)))
        print("%s  %s" % ("ok  " if ok else "FAIL", name))

    def nice():
        return os.getpriority(os.PRIO_PROCESS, 0)

    def held_elsewhere():
        """True when another descriptor cannot take the lock now (the block's flock is in force)."""
        fd = os.open(m.WRITE_LOCK, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_UN)
            return False
        except OSError:
            return True
        finally:
            os.close(fd)

    start = nice()
    if start < 10:
        os.setpriority(os.PRIO_PROCESS, 0, 10)          # the dream's own nice; raising it needs no privilege
    n0 = nice()
    with m._write_lock(timeout=5):
        inside, held = nice(), held_elsewhere()
    check("the lock is exclusive while held (another descriptor is refused)", held)
    check("a niced process keeps its nice value inside the block (%d)" % n0, inside == n0)
    check("the nice value is unchanged after release", nice() == n0)
    check("the lock is free after release", not held_elsewhere())
    try:
        with m._write_lock(timeout=5):
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    check("an exception inside the block frees the lock", not held_elsewhere())
    check("and leaves the nice value as it was", nice() == n0)
    fd = os.open(m.WRITE_LOCK, os.O_RDWR | os.O_CREAT, 0o644)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    refused = False
    try:
        with m._write_lock(timeout=0.3):
            pass
    except TimeoutError:
        refused = True
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    check("a busy lock still refuses with TimeoutError", refused)
    check("a refused lock leaves the nice value as it was", nice() == n0)
    bad = [n for n, ok in checks if not ok]
    print("%d of %d checks pass (posix: the lift to Normal is Windows-only, %s, lock folder %s)"
          % (len(checks) - len(bad), len(checks), "patched" if hasattr(m, "_lift_priority") else
             "no _lift_priority in this file", lock_dir))
    return 1 if bad else 0


def main():
    if os.name != "nt":
        return main_posix()
    here = os.path.dirname(os.path.abspath(__file__))
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "math_transport.py")
    m = load(path)
    lock_dir = os.path.dirname(os.path.abspath(m.WRITE_LOCK))
    want_fix = hasattr(m, "_lift_priority")
    start = cls()
    checks = []

    def check(name, ok):
        checks.append((name, bool(ok)))
        print("%s  %s" % ("ok  " if ok else "FAIL", name))

    try:
        # 1-2: BelowNormal outside, Normal inside, BelowNormal again after
        setc(BELOW)
        with m._write_lock(timeout=5):
            inside = cls()
        check("BelowNormal process holds the lock at Normal", inside == NORMAL)
        check("BelowNormal comes back after release", cls() == BELOW)
        # 3-4: Idle likewise
        setc(IDLE)
        with m._write_lock(timeout=5):
            inside = cls()
        check("Idle process holds the lock at Normal", inside == NORMAL)
        check("Idle comes back after release", cls() == IDLE)
        # 5-6: a Normal process is left alone
        setc(NORMAL)
        with m._write_lock(timeout=5):
            inside = cls()
        check("Normal process stays Normal inside", inside == NORMAL)
        check("Normal process stays Normal after", cls() == NORMAL)
        # 7: a process above Normal is not lowered
        setc(ABOVE)
        with m._write_lock(timeout=5):
            inside = cls()
        check("AboveNormal process is not lowered inside", inside == ABOVE)
        setc(BELOW)
        # 8: an exception inside the block still restores the class and frees the lock
        try:
            with m._write_lock(timeout=5):
                raise RuntimeError("boom")
        except RuntimeError:
            pass
        check("class restored after an exception inside the block", cls() == BELOW)
        with m._write_lock(timeout=5):
            pass
        check("lock is free again after the exception", True)
        # 9: a refused lock (held by another handle) changes nothing
        fd = os.open(m.WRITE_LOCK, os.O_RDWR | os.O_CREAT, 0o644)
        import msvcrt
        os.lseek(fd, 0, 0)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        refused = False
        try:
            with m._write_lock(timeout=0.3):
                pass
        except TimeoutError:
            refused = True
        finally:
            os.lseek(fd, 0, 0)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            os.close(fd)
        check("a busy lock still refuses with TimeoutError", refused)
        check("a refused lock leaves the class as it was", cls() == BELOW)
    finally:
        setc(start)
    bad = [n for n, ok in checks if not ok]
    print("%d of %d checks pass (%s, lock folder %s)" % (len(checks) - len(bad), len(checks),
                                                         "patched" if want_fix else "no _lift_priority in this file", lock_dir))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
