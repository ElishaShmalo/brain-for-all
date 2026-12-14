#!/usr/bin/env python3
"""Weekly encrypted backup of the brain's local/ and memory/ folders to a private GitHub repository through ghdata.
memory/ is git-ignored and had no other copy off this machine (crawl 8 Dec, LIST line 6); it goes into the same
archive under memory/, beside local/.

What it does, in order:
  1. gates: OFF flag, a lock, at most one backup per 6.5 days (launchd calls it daily, so a missed week catches
     up the next night), compute mode not throttle, enough free disk;
  2. checks GitHub itself (a launchd run is not seen by the ghdata hooks): the gh login is the owner's, the data
     repository is private, the new tag is unused;
  3. streams local/ (minus the excluded folders and every *.key file) as tar.gz into openssl (AES-256-CBC, PBKDF2,
     key from the login Keychain) and splits the ciphertext into parts; no plaintext archive touches disk.
     SQLite databases go in as copies made with SQLite's backup API, so a database being written is consistent;
  4. decrypts the parts back and counts the members before anything is uploaded;
  5. ghdata pack + publish as release local-v<N>; ghdata_check compares GitHub with the manifest (kept in
     local/agents_work/local-backup/manifests); then the stage is removed.

Restore (also in the data repository's README):
  gh release download local-v<N> -R {{GH_OWNER}}/{{BRAIN_NAME}}-local-data -D restore
  cd restore && for f in local.*.tar.gz; do tar -xzf "$f"; done
  cat local/local.tar.gz.enc.* | openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -md sha256 \\
      -pass file:<(security find-generic-password -s {{BRAIN_NAME}}-local-backup -w) | tar -xzf - -C <dest>

Off switch: touch local/agents_work/local-backup/OFF (remove it to turn the job back on).
Flags: --force (ignore the 6.5-day gate), --no-publish (build and self-check only; stage left for inspection).
"""
import argparse
import fcntl
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import datetime
from pathlib import Path

HOME = Path.home()
BRAIN = HOME / "{{BRAIN_PARENT}}/{{BRAIN_NAME}}"
LOCAL = BRAIN / "local"
STATE_DIR = LOCAL / "agents_work/local-backup"
STATE = STATE_DIR / "state.json"
LOG = STATE_DIR / "backup.log"
OFF = STATE_DIR / "OFF"
STAGE = HOME / "research/ghdata_stage/{{BRAIN_NAME}}-local"
GHDATA = BRAIN / "tools/ghdata/ghdata.py"
CHECK = BRAIN / "brain-data/hooks/ghdata/ghdata_check.py"
REPO = "{{GH_OWNER}}/{{BRAIN_NAME}}-local-data"
OWNER = "{{GH_OWNER}}"
DATASET = "local"
KEY_SERVICE = "{{BRAIN_NAME}}-local-backup"
# Homebrew's copy (Apple silicon, then Intel), else the one on PATH: an Intel Mac has no /opt/homebrew
OPENSSL = next((p for p in ("/opt/homebrew/bin/openssl", "/usr/local/bin/openssl") if os.path.exists(p)),
               shutil.which("openssl") or "/opt/homebrew/bin/openssl")
GH = next((p for p in ("/opt/homebrew/bin/gh", "/usr/local/bin/gh") if os.path.exists(p)),
          shutil.which("gh") or "/opt/homebrew/bin/gh")
ENC_ARGS = ["enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-md", "sha256"]
PART = 900 * 1024 * 1024
MIN_DAYS = 6.5
MIN_FREE_GB = 15

# Excluded on the owner's word (30 Nov): rebuildable or already kept elsewhere, and the key files.
EXCLUDE_DIRS = {"lean_verify", "snapshots", "population.pre-pilot", "cache", "runtime/day_cutover/tmp"}
# A folder with one of these names is skipped wherever it sits (2 Dec 2026, hole #18: EXCLUDE_DIRS matches the whole
# path from local/, so the 633 MB runtime/dreaming/cache went into every release; conf_cache, 487 MB of rebuildable
# recall caches, added on the owner's word).
EXCLUDE_ANYWHERE = {"cache", "conf_cache"}
EXCLUDE_NAMES = {"__pycache__", ".DS_Store"}
SQLITE_SUFFIXES = (".sqlite", ".sqlite3", ".db")
SQLITE_SIDE = ("-wal", "-shm", "-journal")


def log(msg):
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a") as fh:
        fh.write(line + "\n")


def load_state():
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {}


def save_state(st):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1) + "\n")
    tmp.replace(STATE)


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw).stdout


def key():
    k = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", KEY_SERVICE, "-w"],
                       capture_output=True, text=True).stdout.strip()
    if len(k) < 32:
        raise SystemExit(f"no key in the login Keychain under {KEY_SERVICE}")
    return k


def openssl(extra, stdin, stdout, k):
    """openssl with the key passed on a pipe (fd), never on the command line or in the environment."""
    r, w = os.pipe()
    os.write(w, (k + "\n").encode())
    os.close(w)
    try:
        return subprocess.Popen([OPENSSL] + ENC_ARGS + extra + ["-pass", f"fd:{r}"],
                                stdin=stdin, stdout=stdout, pass_fds=(r,))
    finally:
        os.close(r)


def gates(a, st):
    if OFF.exists():
        log("OFF flag set; nothing done")
        return False
    last = st.get("last_success_ts", 0)
    if not a.force and not st.get("pending") and time.time() - last < MIN_DAYS * 86400:
        return False  # quiet: the daily trigger finds nothing due
    try:
        mode = json.loads((LOCAL / "runtime/compute/compute_state.json").read_text()).get("mode")
    except Exception:
        mode = None
    if mode == "throttle" and not a.force:
        log("compute mode throttle; deferred to the next trigger")
        return False
    free = shutil.disk_usage(HOME).free / 1e9
    if free < MIN_FREE_GB:
        log(f"only {free:.1f} GB free (floor {MIN_FREE_GB}); deferred")
        return False
    return True


def github_checks():
    login = run([GH, "api", "user", "--jq", ".login"]).strip()
    if login != OWNER:
        raise SystemExit(f"gh is logged in as {login!r}, not {OWNER}")
    private = run([GH, "api", f"repos/{REPO}", "--jq", ".private"]).strip()
    if private != "true":
        raise SystemExit(f"{REPO} is not private ({private!r}); refusing to publish")
    tags = run([GH, "api", f"repos/{REPO}/releases", "--paginate", "--jq", ".[].tag_name"]).split()
    nums = [int(m.group(1)) for t in tags if (m := re.fullmatch(rf"{DATASET}-v(\d+)", t))]
    return tags, max(nums, default=0) + 1


def excluded(rel_dir):
    return rel_dir in EXCLUDE_DIRS or rel_dir.rsplit("/", 1)[-1] in EXCLUDE_ANYWHERE


def walk():
    """Yield (path, arcname) for every file and link under local/, then memory/, sorted, links not followed."""
    yield from _walk(LOCAL, "local")
    mem = Path(os.environ.get("BRAIN_MEMORY_DIR") or BRAIN / "memory")
    if mem.is_dir() and not mem.is_symlink() and LOCAL not in mem.resolve().parents:
        yield from _walk(mem, "memory")


def _walk(top, label):
    for root, dirs, files in os.walk(top, followlinks=False):
        rel = Path(root).relative_to(top).as_posix()
        rel = "" if rel == "." else rel
        keep = []
        for d in sorted(dirs):
            sub = f"{rel}/{d}" if rel else d
            p = Path(root) / d
            if d in EXCLUDE_NAMES or excluded(sub):
                continue
            if p.is_symlink():
                yield p, f"{label}/{sub}"   # stored as a link
                continue
            keep.append(d)
        dirs[:] = keep
        for f in sorted(files):
            if f in EXCLUDE_NAMES or f.endswith(".key"):
                continue
            yield Path(root) / f, f"{label}/{rel}/{f}" if rel else f"{label}/{f}"


def is_sqlite(p):
    if not p.name.endswith(SQLITE_SUFFIXES) or p.is_symlink():
        return False
    try:
        with open(p, "rb") as fh:
            return fh.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False


def closed_wal(p):
    """True for a WAL-mode database with no -wal or -shm beside it: no connection has it open. Opened with mode=ro,
    such a file gets an empty -wal and -shm that stay behind, and error_graph_upload then takes the session for open
    and never uploads it (34 of 41 sessions on 1 Dec). immutable=1 reads it without creating anything."""
    try:
        with open(p, "rb") as fh:
            head = fh.read(20)
    except OSError:
        return False
    return (len(head) == 20 and head[18] == 2 and head[19] == 2
            and not any(os.path.exists(str(p) + s) for s in ("-wal", "-shm")))


def _backup_from(uri, dst):
    s = sqlite3.connect(uri, uri=True, timeout=120)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()


def sqlite_copy(src, tmpdir, n):
    dst = Path(tmpdir) / f"db{n}"
    if closed_wal(src):
        st = os.stat(src)
        _backup_from(f"file:{src}?immutable=1", dst)
        st2 = os.stat(src)
        if (st.st_mtime_ns, st.st_size) == (st2.st_mtime_ns, st2.st_size) and closed_wal(src):
            return dst
        os.remove(dst)  # someone opened it during the copy: read it the ordinary way
    _backup_from(f"file:{src}?mode=ro", dst)
    return dst


def build(k, raw_dir):
    """tar.gz -> openssl -> split into raw_dir/local.tar.gz.enc.NNN; returns counts."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    tmpdir = tempfile.mkdtemp(prefix="sqlite_", dir=STAGE)
    os.chmod(tmpdir, 0o700)
    split = subprocess.Popen(["/usr/bin/split", "-b", str(PART), "-a", "3", "-",
                              str(raw_dir / "local.tar.gz.enc.")], stdin=subprocess.PIPE)
    enc = openssl(["-salt"], subprocess.PIPE, split.stdin, k)
    split.stdin.close()
    counts = {"members": 0, "bytes": 0, "sqlite": 0, "skipped": []}
    try:
        with tarfile.open(fileobj=enc.stdin, mode="w|gz", compresslevel=6) as tar:
            for n, (p, arc) in enumerate(walk()):
                if p.name.endswith(SQLITE_SIDE) and Path(str(p)[: -len(p.name.rsplit("-", 1)[1]) - 1]).exists():
                    continue  # -wal/-shm/-journal of a database copied through the backup API
                try:
                    if is_sqlite(p):
                        c = sqlite_copy(p, tmpdir, n)
                        tar.add(c, arcname=arc, recursive=False)
                        counts["sqlite"] += 1
                        counts["bytes"] += c.stat().st_size
                        c.unlink()
                    else:
                        tar.add(p, arcname=arc, recursive=False)
                        if not p.is_symlink():
                            counts["bytes"] += p.lstat().st_size
                    counts["members"] += 1
                except (OSError, sqlite3.Error) as e:
                    counts["skipped"].append(f"{arc}: {type(e).__name__}")
    finally:
        enc.stdin.close()
        rc_enc = enc.wait()
        rc_split = split.wait()
        shutil.rmtree(tmpdir, ignore_errors=True)
    if rc_enc or rc_split:
        raise SystemExit(f"openssl rc {rc_enc}, split rc {rc_split}")
    return counts


def self_check(k, raw_dir, want):
    """Decrypt the parts back and count the tar members."""
    parts = sorted(raw_dir.glob("local.tar.gz.enc.*"))
    cat = subprocess.Popen(["/bin/cat"] + [str(p) for p in parts], stdout=subprocess.PIPE)
    dec = openssl(["-d"], cat.stdout, subprocess.PIPE, k)
    cat.stdout.close()
    n = 0
    with tarfile.open(fileobj=dec.stdout, mode="r|gz") as tar:
        for _ in tar:
            n += 1
    dec.stdout.close()
    if dec.wait() or cat.wait():
        raise SystemExit("decrypt check failed")
    if n != want:
        raise SystemExit(f"decrypt check: {n} members, expected {want}")
    return len(parts)


RESTORE = """Encrypted backup of the brain's local/ and memory/ folders, made by brain-data/tools/local_backup.py.

local.tar.gz.enc.NNN are consecutive pieces of one file: tar.gz encrypted with
openssl {enc} -salt, key in the login Keychain under the service name {svc}.

Restore:
  cat local.tar.gz.enc.* | openssl {enc} -d -pass file:<file holding the key> | tar -xzf - -C <dest>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-publish", action="store_true")
    a = ap.parse_args()
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    lock = open(STATE_DIR / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("another backup is running; nothing done")
        return 0
    st = load_state()
    if not gates(a, st):
        return 0
    k = key()
    tags, nxt = github_checks()
    pending = st.get("pending")
    STAGE.mkdir(parents=True, exist_ok=True)
    if pending and (Path(pending["stage"]) / "manifest.json").exists() and not a.no_publish:
        tag, packed = pending["tag"], Path(pending["stage"])
        log(f"resuming the interrupted publish of {tag}")
    else:
        tag = f"{DATASET}-v{nxt}"
        if tag in tags:
            raise SystemExit(f"{tag} already exists")
        for d in ("raw", "packed"):
            shutil.rmtree(STAGE / d, ignore_errors=True)
        raw_dir = STAGE / "raw" / DATASET
        t0 = time.time()
        log(f"building {tag} from {LOCAL}")
        c = build(k, raw_dir)
        (raw_dir / "RESTORE.txt").write_text(RESTORE.format(enc=" ".join(ENC_ARGS), svc=KEY_SERVICE))
        nparts = self_check(k, raw_dir, c["members"])
        enc_bytes = sum(p.stat().st_size for p in raw_dir.glob("local.tar.gz.enc.*"))
        log(f"built: {c['members']} entries ({c['sqlite']} SQLite copies), {c['bytes'] / 1e9:.2f} GB raw -> "
            f"{enc_bytes / 1e9:.2f} GB encrypted in {nparts} part(s), {time.time() - t0:.0f} s; "
            f"decrypt check ok; skipped {len(c['skipped'])}")
        for s in c["skipped"][:50]:
            log(f"  skipped {s}")
        if a.no_publish:
            log(f"--no-publish: stage left at {STAGE} for inspection")
            return 0
        run([sys.executable, str(GHDATA), "pack", str(STAGE / "raw"), DATASET, "--out", str(STAGE / "packed")])
        packed = STAGE / "packed" / DATASET
        st["pending"] = {"tag": tag, "stage": str(packed), "counts": {k2: v for k2, v in c.items() if k2 != "skipped"},
                         "skipped": len(c["skipped"])}
        save_state(st)
    mdir = STATE_DIR / "manifests"
    run([sys.executable, str(GHDATA), "publish", str(packed), "--repo", REPO, "--tag", tag,
         "--manifest-dir", str(mdir)])
    man = mdir / f"{tag}.json"
    shutil.copy(mdir / f"{DATASET}.json", man)
    chk = subprocess.run([sys.executable, str(CHECK), str(man)], capture_output=True, text=True)
    log(f"ghdata_check rc {chk.returncode}: {(chk.stdout + chk.stderr).strip()[-400:]}")
    if chk.returncode:
        raise SystemExit("GitHub does not match the manifest; stage kept, pending kept")
    m = json.loads(man.read_text())
    st.update(last_success_ts=time.time(), last_success=datetime.now().isoformat(timespec="seconds"),
              last_tag=tag, last_shards=len(m["shards"]), last_bytes=m["bytes"],
              last_counts=st["pending"].get("counts") if st.get("pending") else None)
    st.pop("pending", None)
    save_state(st)
    shutil.rmtree(STAGE / "raw", ignore_errors=True)
    shutil.rmtree(STAGE / "packed", ignore_errors=True)
    log(f"published {tag}: {len(m['shards'])} shard(s), {m['bytes'] / 1e9:.2f} GB; stage removed")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit as e:
        if e.code not in (None, 0):
            log(f"FAILED: {e.code}")
        raise
    except Exception as e:
        log(f"FAILED: {type(e).__name__}: {e}")
        raise
