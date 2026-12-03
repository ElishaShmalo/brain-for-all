"""memory_mirror.py - the Mac twin of the dream git sync: every dream commits the memory folder into a local git repo.

On Windows the dream's memory commits reach GitHub through the brain repo (dream_git_sync.ps1). On the Mac the memory
folder (~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/memory) was under no version control at all (29 Nov 2026), so an overwritten or
deleted memory could not be got back. This copies the folder into <mirror>/memory (rsync -a --delete; a memory removed
from the folder stays in the history) and commits when anything changed. It never pushes: the mirror has no remote
until the owner adds one. Exit 0 also when nothing changed.

    python memory_mirror.py [--mem DIR] [--mirror DIR]      defaults: the BRAIN_SLUG memory folder, ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/memory-mirror (git-ignored by that repo)
"""
import argparse
import os
import shutil
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
HERE = os.path.dirname(os.path.abspath(__file__))
# The memory corpus lives in the brain home since 29 Nov 2026 (it was <HOME>/.claude/projects/<slug>/memory).
MEM = os.environ.get("BRAIN_MEMORY_DIR") or os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "memory")
MIRROR = os.environ.get("MEMORY_MIRROR") or os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "memory-mirror")


def git(repo, *args):
    return subprocess.run([shutil.which("git") or "git", "-C", repo] + list(args),
                          capture_output=True, text=True, timeout=300)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--mem", default=MEM)
    ap.add_argument("--mirror", default=MIRROR)
    a = ap.parse_args()
    if not os.path.isdir(a.mem):
        print("memory_mirror: no memory folder at %s" % a.mem)
        return 1
    os.makedirs(a.mirror, exist_ok=True)
    if not os.path.isdir(os.path.join(a.mirror, ".git")):
        r = git(a.mirror, "init", "-q", "-b", "main")
        if r.returncode:
            print("memory_mirror: git init failed: %s" % r.stderr.strip()[:200])
            return 1
    dest = os.path.join(a.mirror, "memory")
    os.makedirs(dest, exist_ok=True)
    r = subprocess.run(["rsync", "-a", "--delete", "--exclude", ".git", a.mem.rstrip("/") + "/", dest + "/"],
                       capture_output=True, text=True, timeout=600)
    if r.returncode:
        print("memory_mirror: rsync failed: %s" % r.stderr.strip()[:200])
        return 1
    # A stale .git/index.lock made every add fail while this still printed "no change" and exited 0 (found 2 Dec
    # 2026). Such a lock is set aside first by clear_stale_index_lock.py, the Mac port of the creator's Clear-StaleIndexLock
    # (off: touch CLEAR_STALE_LOCK_OFF beside this file); when it cannot decide it raises, and a failed add or diff
    # now fails the step instead of passing as "no change" (The maker: crash, but loudly).
    if not os.path.exists(os.path.join(HERE, "CLEAR_STALE_LOCK_OFF")):
        sys.path.insert(0, HERE)
        from clear_stale_index_lock import clear_stale_index_lock
        clear_stale_index_lock(a.mirror, logger=lambda m: print("memory_mirror: " + m))
    r = git(a.mirror, "add", "-A", "memory")
    if r.returncode:
        print("memory_mirror: git add failed (exit %d): %s" % (r.returncode, (r.stderr or r.stdout).strip()[:300]))
        return 1
    d = git(a.mirror, "diff", "--cached", "--quiet")
    if d.returncode == 0:
        print("memory_mirror: no change")
        return 0
    if d.returncode != 1:
        print("memory_mirror: git diff failed (exit %d): %s" % (d.returncode, d.stderr.strip()[:300]))
        return 1
    n = len([l for l in git(a.mirror, "diff", "--cached", "--name-only").stdout.splitlines() if l.strip()])
    r = git(a.mirror, "commit", "-q", "-m", "Dream mirror %s" % time.strftime("%Y-%m-%d %H:%M"))
    if r.returncode:
        print("memory_mirror: commit failed: %s" % (r.stderr or r.stdout).strip()[:200])
        return 1
    print("memory_mirror: committed %d changed file(s) at %s" % (n, git(a.mirror, "rev-parse", "--short", "HEAD").stdout.strip()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
