#!/usr/bin/env python3
"""error_graph_upload.py - the daily job that puts the error graph's closed session files on GitHub and keeps them
compressed here (owner's yes, T-20261129-046), the ghdata way: release assets of the private
data repository and a manifest per batch.

The error graph keeps one sqlite file per session (error_graph_runtime/sessions/<hash>.sqlite3, written only by its
own session's hook). A file is closed when nothing beside it is open (-wal, -shm, -journal) and it has not changed for
24 hours. A run:

  1. resumes a batch left half done (its stage is kept until GitHub's copy is verified), else starts one;
  2. takes a snapshot of each closed file (VACUUM INTO from an immutable read: nothing is written to the source, no
     freed pages travel);
  3. audits each snapshot: integrity check, then every text and blob value read whole, and the snapshot's raw bytes,
     against the key and token patterns of the ghdata audit. A hit holds that session back: not uploaded, not touched,
     named with the kind of hit (never the text) in HELD.md;
  4. packs the batch with ghdata (xz), checks the repository is private and the owner's, publishes, and requires
     ghdata_check to find every shard on GitHub with the manifest's size and sha256;
  5. puts the manifest in the data repository (manifests/<dataset>.json; retried next run if it fails, never
     blocking the rest) and keeps a copy in manifests/ here;
  6. compresses locally: the verified shards, byte for byte what GitHub holds, move to error_graph_runtime/archive/
     <dataset>/, and each source file still unchanged since its snapshot is removed. A changed one stays for a later
     batch. A session resumed after its file left starts a new file, uploaded later as a new part.

    error_graph_upload.py gate              exit 0 when a run is due (the launchd body asks first)
    error_graph_upload.py run [--dry-run]   --dry-run: select, snapshot, audit and pack, then drop the stage
    error_graph_upload.py status

Off: touch ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/agents_work/error-graph-upload/OFF (remove it to switch back on).
"""
import datetime as dt
import fcntl
import glob
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import urllib.request

H = os.path.expanduser("~")
BH = os.path.join(H, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}")
RUNTIME = os.environ.get("EGU_RUNTIME") or os.path.join(BH, "local", "runtime", "dreaming", "error_graph_runtime")
SESSIONS = os.path.join(RUNTIME, "sessions")
ARCHIVE = os.path.join(RUNTIME, "archive")
STATE = os.environ.get("EGU_STATE") or os.path.join(BH, "local", "agents_work", "error-graph-upload")
REPO = os.environ.get("EGU_REPO") or "{{GH_OWNER}}/{{BRAIN_NAME}}-data"
GHDATA = os.environ.get("EGU_GHDATA") or os.path.join(BH, "tools", "ghdata", "ghdata.py")
HOOKS = os.environ.get("EGU_GHDATA_HOOKS") or os.path.join(BH, "brain-data", "hooks", "ghdata")
CLOSED_S = float(os.environ.get("EGU_CLOSED_H") or 24) * 3600
EVERY_S = float(os.environ.get("EGU_EVERY_H") or 20) * 3600
OFF, LOCK = os.path.join(STATE, "OFF"), os.path.join(STATE, "run.lock")
PENDING, LEDGER = os.path.join(STATE, "pending.json"), os.path.join(STATE, "ledger.jsonl")
STATUS, HELD = os.path.join(STATE, "status.json"), os.path.join(STATE, "HELD.md")
MANIFESTS = os.path.join(STATE, "manifests")
SIDE = ("-wal", "-shm", "-journal")


def now():
    return dt.datetime.now().astimezone()


def log(msg):
    print("%s %s" % (now().strftime("%Y-%m-%d %H:%M:%S"), msg), flush=True)


def jload(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def jsave(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def ledger(row):
    os.makedirs(STATE, exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(dict({"at": now().isoformat(timespec="seconds")}, **row), ensure_ascii=False) + "\n")


def status(**kw):
    st = jload(STATUS, {}) or {}
    st.update(kw, last_run=now().isoformat(timespec="seconds"))
    jsave(STATUS, st)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ----------------------------------------------------------------------------- selection and snapshot

def closed_sessions(t=None):
    """[(path, stat)] of session files with nothing open beside them and unchanged for CLOSED_S."""
    t = t if t is not None else now().timestamp()
    out = []
    for p in sorted(glob.glob(os.path.join(SESSIONS, "*.sqlite3"))):
        if any(os.path.exists(p + s) for s in SIDE):
            continue
        st = os.stat(p)
        if t - st.st_mtime >= CLOSED_S:
            out.append((p, st))
    return out


def snapshot(src, dst):
    """A consistent copy without freed pages; the source is opened immutable, so nothing is written beside it."""
    uri = "file:%s?immutable=1" % urllib.request.pathname2url(src)
    con = sqlite3.connect(uri, uri=True)
    try:
        con.execute("VACUUM INTO ?", (dst,))
    finally:
        con.close()


# ----------------------------------------------------------------------------- the audit

def block_patterns():
    sys.path.insert(0, HOOKS)
    import ghdata_audit
    return ghdata_audit.BLOCK_TEXT


def audit(path, patterns):
    """(problems, hits): problems from the integrity check; hits as [kind, where], where a table.column or 'raw'.
    Every value is read whole; then the file's raw bytes in overlapping chunks (anything outside the values)."""
    problems, hits = [], set()
    con = sqlite3.connect("file:%s?mode=ro" % urllib.request.pathname2url(path), uri=True)
    try:
        qc = [r[0] for r in con.execute("PRAGMA quick_check")]
        if qc != ["ok"]:
            problems.append("quick_check: " + "; ".join(qc[:3]))
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        for t in tables:
            cols = [r[1] for r in con.execute('PRAGMA table_info("%s")' % t.replace('"', '""'))]
            if not cols:
                continue
            sel = ", ".join('"%s"' % c.replace('"', '""') for c in cols)
            for row in con.execute('SELECT %s FROM "%s"' % (sel, t.replace('"', '""'))):
                vals = [v.encode("utf-8", "surrogatepass") if isinstance(v, str) else v
                        for v in row if isinstance(v, (str, bytes))]
                if not vals:
                    continue
                blob = b"\0".join(vals)
                for kind, rx in patterns:
                    if rx.search(blob):
                        for c, v in zip(cols, row):
                            b = v.encode("utf-8", "surrogatepass") if isinstance(v, str) else v
                            if isinstance(b, bytes) and rx.search(b):
                                hits.add((kind, "%s.%s" % (t, c)))
    finally:
        con.close()
    with open(path, "rb") as fh:
        prev = b""
        for chunk in iter(lambda: fh.read(8 << 20), b""):
            buf = prev + chunk
            for kind, rx in patterns:
                if rx.search(buf):
                    hits.add((kind, "raw"))
            prev = buf[-4096:]
    return problems, sorted(hits)


# ----------------------------------------------------------------------------- GitHub

def gh_json(*args):
    r = subprocess.run(["gh", "api"] + list(args), capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError("gh api %s: rc %d %s" % (args[0], r.returncode, r.stderr.strip()[:200]))
    return json.loads(r.stdout or "null")


def repo_ok():
    """None when the repository is private, owned by REPO's owner and has a commit to tag; else why not."""
    info = gh_json("repos/" + REPO)
    if not info.get("private"):
        return "%s is not private" % REPO
    if (info.get("owner") or {}).get("login", "").lower() != REPO.split("/")[0].lower():
        return "%s is not owned by %s" % (REPO, REPO.split("/")[0])
    try:
        gh_json("repos/%s/commits?per_page=1" % REPO)
    except RuntimeError as e:   # 409 "Git Repository is empty": GitHub will not tag a release there
        return "%s has no commit to tag (it needs its README first): %s" % (REPO, str(e)[:120])
    return None


def publish(stage, tag):
    r = subprocess.run([sys.executable, "-s", GHDATA, "publish", stage, "--repo", REPO, "--tag", tag,
                        "--manifest-dir", MANIFESTS], capture_output=True, text=True, timeout=6 * 3600)
    for line in (r.stdout + r.stderr).strip().splitlines()[-6:]:
        log("  ghdata: " + line)
    return r.returncode == 0


def verify(manifest):
    sys.path.insert(0, HOOKS)
    import ghdata_check
    ghdata_check.load_common()
    ok, lines = ghdata_check.check(manifest)
    for line in lines:
        if "not in a git repository" not in line:   # the manifest lives in the data repository, not with code
            log("  check: " + line)
    return ok


def push_manifest(dataset, manifest):
    """manifests/<dataset>.json in the data repository; True when it is there with this content."""
    import base64
    body = open(manifest, "rb").read()
    path = "repos/%s/contents/manifests/%s.json" % (REPO, dataset)
    try:
        have = gh_json(path)
        if base64.b64decode(have.get("content", "")) == body:
            return True
        return False   # a different manifest under the same name: leave it for a person
    except RuntimeError as e:
        if "404" not in str(e) and "Not Found" not in str(e):
            log("  manifest: " + str(e))
            return False
    try:
        gh_json(path, "-X", "PUT", "-f", "message=Add %s manifest" % dataset,
                "-f", "content=" + base64.b64encode(body).decode())
        return True
    except RuntimeError as e:
        log("  manifest: " + str(e))
        return False


# ----------------------------------------------------------------------------- a run

def new_batch(dry):
    sel = closed_sessions()
    if not sel:
        log("nothing closed")
        return None
    day = now().strftime("%Y%m%d")
    used = set()
    if os.path.exists(LEDGER):
        for l in open(LEDGER, encoding="utf-8"):
            try:     # a blank or half-written line (a run stopped mid-append) names no dataset
                used.add(json.loads(l).get("dataset"))
            except (ValueError, AttributeError):
                continue
    dataset, n = "error_graph_sessions_" + day, 1
    while dataset in used or os.path.exists(os.path.join(ARCHIVE, dataset)):
        n += 1
        dataset = "error_graph_sessions_%s_%d" % (day, n)
    root = os.path.join(STATE, "stage", dataset)
    if os.path.exists(root):
        shutil.rmtree(root)
    data = os.path.join(root, "data", dataset)
    os.makedirs(data)
    patterns = block_patterns()
    batch = {"dataset": dataset, "tag": dataset + "-v1", "root": root, "step": "staged", "sessions": [], "held": []}
    for src, st in sel:
        h = os.path.basename(src)[:-len(".sqlite3")]
        dst = os.path.join(data, h + ".sqlite3")
        snapshot(src, dst)
        st2 = os.stat(src)
        if (st2.st_size, st2.st_mtime_ns) != (st.st_size, st.st_mtime_ns) or any(os.path.exists(src + s) for s in SIDE):
            os.remove(dst)
            log("  %s changed while being copied: next run" % h)
            continue
        problems, hits = audit(dst, patterns)
        if problems or hits:
            os.remove(dst)
            batch["held"].append({"hash": h, "problems": problems, "hits": hits})
            log("  %s held back: %s" % (h, "; ".join(problems + ["%s in %s" % tuple(x) for x in hits])))
            continue
        batch["sessions"].append({"hash": h, "src": src, "size": st.st_size, "mtime_ns": st.st_mtime_ns,
                                  "snap_sha256": sha256(dst), "snap_bytes": os.path.getsize(dst)})
    if batch["held"] and not dry:
        with open(HELD, "a", encoding="utf-8") as fh:
            for x in batch["held"]:
                fh.write("- %s %s: %s (not uploaded, not touched; look at it before anything else)\n" % (
                    now().strftime("%Y-%m-%d %H:%M"), x["hash"],
                    "; ".join(x["problems"] + ["%s in %s" % tuple(k) for k in x["hits"]])))
    if not batch["sessions"]:
        shutil.rmtree(root)
        log("nothing to upload (%d held back)" % len(batch["held"]))
        return None
    r = subprocess.run([sys.executable, "-s", GHDATA, "pack", os.path.join(root, "data"), dataset,
                        "--out", os.path.join(root, "out"), "--codec", "xz"], capture_output=True, text=True)
    if r.returncode != 0:
        shutil.rmtree(root)
        raise RuntimeError("ghdata pack failed: " + (r.stderr or r.stdout).strip()[-300:])
    shutil.rmtree(os.path.join(root, "data"))   # the shards hold the snapshots now
    batch["stage"] = os.path.join(root, "out", dataset)
    batch["step"] = "packed"
    m = jload(os.path.join(batch["stage"], "manifest.json"), {})
    log("packed %s: %d session(s), %d held back, %d shard(s), %.1f MB" % (
        dataset, len(batch["sessions"]), len(batch["held"]), len(m.get("shards", [])),
        sum(s["bytes"] for s in m.get("shards", [])) / 1e6))
    return batch


def finish(batch):
    """Move the verified shards to the archive and remove the sources still as they were when copied."""
    dst = os.path.join(ARCHIVE, batch["dataset"])
    os.makedirs(ARCHIVE, exist_ok=True)
    if os.path.exists(batch["stage"]):
        shutil.move(batch["stage"], dst)
    shutil.rmtree(batch["root"], ignore_errors=True)
    freed = 0
    for s in batch["sessions"]:
        src = s["src"]
        try:
            st = os.stat(src)
        except FileNotFoundError:
            ledger(dict(s, dataset=batch["dataset"], tag=batch["tag"], archived=dst, source="already gone"))
            continue
        same = (st.st_size, st.st_mtime_ns) == (s["size"], s["mtime_ns"]) and not any(
            os.path.exists(src + x) for x in SIDE)
        if same:
            os.remove(src)
            freed += s["size"]
        ledger(dict(s, dataset=batch["dataset"], tag=batch["tag"], archived=dst,
                    source="removed" if same else "kept: changed since its copy, goes in a later batch"))
    return dst, freed


def run(dry=False):
    os.makedirs(STATE, exist_ok=True)
    lk = open(LOCK, "w")
    try:
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("another run holds the lock")
        return 0
    batch = jload(PENDING)
    if batch is None:
        batch = new_batch(dry)
        if batch is None:
            if not dry:
                status(result="nothing to upload", last_ok=now().isoformat(timespec="seconds"))
            return 0
        if dry:
            shutil.rmtree(batch["root"])
            log("dry run: stage dropped; nothing published, nothing removed")
            return 0
        jsave(PENDING, batch)
    else:
        log("resuming %s at step %s" % (batch["dataset"], batch["step"]))
        if dry:
            log("dry run: a batch is pending; nothing done")
            return 0
    manifest = os.path.join(batch["stage"], "manifest.json")
    if batch["step"] == "packed":
        why = repo_ok()
        if why:
            log("not published: " + why)
            status(result="refused: " + why)
            return 1
        if not publish(batch["stage"], batch["tag"]):
            status(result="publish failed; resumes next run")
            return 1
        batch["step"] = "published"
        jsave(PENDING, batch)
    if batch["step"] == "published":
        if not verify(manifest):
            status(result="GitHub's copy did not verify; resumes next run")
            return 1
        batch["step"] = "verified"
        jsave(PENDING, batch)
    if batch["step"] == "verified":
        archived = os.path.join(ARCHIVE, batch["dataset"], "manifest.json")
        if not os.path.exists(manifest) and os.path.exists(archived):
            # a run stopped inside finish() after it moved the stage to the archive: go on from the archived copy
            manifest = archived
        batch["manifest_in_repo"] = push_manifest(batch["dataset"], manifest)
        os.makedirs(MANIFESTS, exist_ok=True)
        shutil.copy2(manifest, os.path.join(MANIFESTS, batch["dataset"] + ".json"))
        dst, freed = finish(batch)
        os.remove(PENDING)
        m = jload(os.path.join(dst, "manifest.json"), {})
        packed = sum(s["bytes"] for s in m.get("shards", []))
        log("done %s: %d session(s) on GitHub (%s), archive %s (%.1f MB), %.1f MB of sources removed%s" % (
            batch["dataset"], len(batch["sessions"]), batch["tag"], dst, packed / 1e6, freed / 1e6,
            "" if batch["manifest_in_repo"] else "; manifest not yet in the data repository"))
        status(result="ok", last_ok=now().isoformat(timespec="seconds"), dataset=batch["dataset"],
               uploaded=len(batch["sessions"]), held=len(batch["held"]), packed_bytes=packed, freed_bytes=freed,
               manifest_in_repo=batch["manifest_in_repo"])
    return 0


def gate():
    if os.path.exists(OFF):
        print("off (%s)" % OFF)
        return 3
    if os.path.exists(PENDING):
        print("a batch is pending")
        return 0
    last = (jload(STATUS, {}) or {}).get("last_ok")
    if last and now().timestamp() - dt.datetime.fromisoformat(last).timestamp() < EVERY_S:
        print("not due (last ok %s)" % last)
        return 1
    print("due")
    return 0


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "gate":
        return gate()
    if cmd == "run":
        if os.path.exists(OFF) and "--force" not in argv:
            log("off (%s)" % OFF)
            return 0
        try:
            return run(dry="--dry-run" in argv)
        except Exception as e:   # leave the pending batch as it is; the next run resumes it
            log("error: %r" % (e,))
            status(result="error: %s" % str(e)[:200])
            return 1
    if cmd == "status":
        print(json.dumps(jload(STATUS, {}), indent=1))
        if os.path.exists(PENDING):
            print("pending:", jload(PENDING, {}).get("dataset"), jload(PENDING, {}).get("step"))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
