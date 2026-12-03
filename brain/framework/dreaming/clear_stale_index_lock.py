"""clear_stale_index_lock.py - the Mac port of Clear-StaleIndexLock (dream_git_sync.ps1 on Windows).

A git killed mid-write leaves .git/index.lock behind, and from then on every write in that repository fails while
every read still passes. This sets such a lock aside (renamed to index.lock.stale_removed_<stamp>, its bytes kept)
when all of these hold:
  - it is at least MIN minutes old;
  - no process holds it open (lsof; a live git keeps its lock open);
  - no git process older than the lock is alive, unless the lock is past MAX minutes.
Otherwise the lock stays and the reason says why. The creator's function body was never published; the behaviour follows
his controls in test_clear_stale_index_lock.py. When lsof or ps cannot answer, this raises instead of guessing, so
the caller fails loudly (The maker).

    python clear_stale_index_lock.py <repo> [--min 10] [--max 60] [--set-back-minutes N]   prints one JSON line
"""
import argparse
import json
import os
import subprocess
import sys
import time

LSOF = "/usr/sbin/lsof" if os.path.exists("/usr/sbin/lsof") else "lsof"


def _git_dir(repo):
    d = os.path.join(repo, ".git")
    if os.path.isdir(d):
        return d
    r = subprocess.run(["git", "-C", repo, "rev-parse", "--absolute-git-dir"], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise RuntimeError("clear_stale_index_lock: %s is not a git repository: %s" % (repo, r.stderr.strip()[:200]))
    return r.stdout.strip()


def _holders(path):
    """Pids holding `path` open. lsof exits 1 with no output when nobody does; anything else is an error."""
    r = subprocess.run([LSOF, "-w", "-t", "--", path], capture_output=True, text=True, timeout=60)
    pids = [p for p in r.stdout.split() if p.isdigit()]
    if r.returncode == 0 and pids:
        return pids
    if r.returncode == 1 and not pids and not r.stderr.strip():
        return []
    raise RuntimeError("clear_stale_index_lock: lsof could not say who holds %s (exit %s): %s"
                       % (path, r.returncode, r.stderr.strip()[:200]))


def _etime_seconds(s):
    """ps etime: [[dd-]hh:]mm:ss."""
    days = 0
    if "-" in s:
        d, s = s.split("-", 1)
        days = int(d)
    parts = [int(x) for x in s.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    h, m, sec = parts
    return ((days * 24 + h) * 60 + m) * 60 + sec


def _gits_started_before(t):
    """Pids of live processes named git that started before time t."""
    r = subprocess.run(["ps", "-A", "-o", "pid=,etime=,comm="], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise RuntimeError("clear_stale_index_lock: ps failed (exit %s): %s" % (r.returncode, r.stderr.strip()[:200]))
    now = time.time()
    out = []
    for line in r.stdout.splitlines():
        f = line.split(None, 2)
        if len(f) < 3 or os.path.basename(f[2].strip()) != "git":
            continue
        if now - _etime_seconds(f[1]) < t:
            out.append(f[0])
    return out


def clear_stale_index_lock(repo, min_age_minutes=10, max_age_minutes=60, logger=None):
    """Returns {present, cleared, reason, set_aside}. Raises when the holder or the git processes cannot be read."""
    say = logger or (lambda m: None)
    lock = os.path.join(_git_dir(repo), "index.lock")
    try:
        mtime = os.stat(lock).st_mtime
    except FileNotFoundError:
        return {"present": False, "cleared": False, "reason": "no index.lock", "set_aside": None}
    age = (time.time() - mtime) / 60.0

    def leave(why):
        say("index.lock in %s left in place: %s" % (repo, why))
        return {"present": True, "cleared": False, "reason": why, "set_aside": None}

    if age < min_age_minutes:
        return leave("%.1f min old, under the %d-minute minimum" % (age, min_age_minutes))
    held = _holders(lock)
    if held:
        return leave("process %s holds the lock open" % ",".join(held))
    elders = _gits_started_before(mtime)
    if elders and age < max_age_minutes:
        return leave("git process %s alive and older than the lock (%.0f min old, under the %d-minute limit)"
                     % (",".join(elders), age, max_age_minutes))
    aside = lock + ".stale_removed_" + time.strftime("%Y%m%d_%H%M%S")
    n = 1
    while os.path.exists(aside):
        n += 1
        aside = lock + ".stale_removed_" + time.strftime("%Y%m%d_%H%M%S") + "_%d" % n
    os.rename(lock, aside)
    why = "%.0f min old, nobody holds it, %s" % (age, "an older git alive past the limit" if elders else "no older git alive")
    say("set aside a stale index.lock in %s (%s) -> %s" % (repo, why, os.path.basename(aside)))
    return {"present": True, "cleared": True, "reason": why, "set_aside": aside}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("repo")
    ap.add_argument("--min", type=float, default=10)
    ap.add_argument("--max", type=float, default=60)
    ap.add_argument("--set-back-minutes", type=float, default=0, help="test only: age the lock first")
    a = ap.parse_args()
    lock = os.path.join(_git_dir(a.repo), "index.lock")
    if a.set_back_minutes > 0 and os.path.exists(lock):
        t = time.time() - a.set_back_minutes * 60
        os.utime(lock, (t, t))
    said = []
    r = clear_stale_index_lock(a.repo, a.min, a.max, logger=said.append)
    print(json.dumps({"present": r["present"], "cleared": r["cleared"], "reason": r["reason"],
                      "aside": os.path.basename(r["set_aside"]) if r["set_aside"] else "",
                      "lock_left": os.path.exists(lock), "said": " | ".join(said)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
