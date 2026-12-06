"""The three-hourly recall refresh, for either system: the creator's BrainEmbeddingRefresh, as the Mac's
embedding_refresh_job.sh does it. The incremental memory-embedding build, its publish (only after a good build), then
the lexical index rebuilt only when bm25_refresh_if_stale.py finds it stale. Skips while a dream holds dream.lock.

    python embedding_refresh_job.py            (run by the scheduler; installed into brain-data/tools)
Off: create local/runtime/dreaming/EMBEDDING_REFRESH_OFF in the brain folder.
"""
import os
import subprocess
import sys
import time

BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
D = os.path.join(BRAIN, "local", "runtime", "dreaming")
LOG = os.path.join(D, "logs", "embedding_refresh.log")


def dream_running():
    """True when another process holds dream.lock (the dream runs these same steps)."""
    path = os.path.join(D, "dream.lock")
    try:
        f = open(path, "a+")
    except PermissionError:     # the Windows dream holds dream.lock with FileShare.None while it runs
        return True
    try:
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                return False
            except OSError:
                return True
        import fcntl
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(f, fcntl.LOCK_UN)
            return False
        except OSError:
            return True
    finally:
        f.close()


def run(args, out):
    env = dict(os.environ, PYTHONUTF8="1", OMP_NUM_THREADS="1")
    r = subprocess.run([sys.executable, "-s"] + args, cwd=D, env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    tail = (r.stdout + r.stderr).strip().splitlines()[-3:]
    out.write("\n".join(tail) + ("\n" if tail else ""))
    return r.returncode


def main():
    if any(os.path.exists(os.path.join(D, n)) for n in ("EMBEDDING_REFRESH_OFF", "STOP")):
        return 0
    if not os.path.isdir(D) or dream_running():
        return 0
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    nxt = os.path.join(D, "memory_embeddings.next.npz")
    with open(LOG, "a", encoding="utf-8") as out:
        out.write("%s run\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
        b = run(["build_memory_embeddings.py", "--incremental-from", os.path.join(D, "memory_embeddings.npz"),
                 "--out", nxt], out)
        p = run(["publish_memory_embeddings.py", "--staged", nxt], out) if b == 0 else "skipped"
        s = run(["bm25_refresh_if_stale.py"], out)
        out.write("%s build=%s publish=%s bm25=%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), b, p, s))
    return 0


if __name__ == "__main__":
    sys.exit(main())
