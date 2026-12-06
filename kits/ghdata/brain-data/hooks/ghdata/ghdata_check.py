"""ghdata_check.py - PostToolUse (Bash) and Stop: after an upload, check that what is on GitHub is what the manifest says.

When `ghdata.py publish` finishes, the manifest it wrote is checked against GitHub: the repository is still private;
the release exists under the manifest's tag; every shard is there by name, fully uploaded, with the manifest's size
and sha256 (GitHub's own digest of the file; where GitHub gives none, the size only) and the manifest's URL; nothing
else is in the release. Then whether the manifest is committed in the code repository.

A publish run in the foreground is checked at once. A publish sent to the background is remembered; at the session's
next stop after it finished, it is checked and the stop is held once with the result, so the session reads it.

    python3 ghdata_check.py MANIFEST.json [...]      the same check by hand (exit 1 on a mismatch)

Silent while the kit is not set up (no site file, or one with a placeholder); by hand it then refuses with the setup
line. <state> is <brain folder>/local/agents_work/ghdata-agent.
Off: touch <state>/CHECK_OFF. Fails open on an error of its own.
"""
import datetime as dt
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY = "python" if os.name == "nt" else "python3"    # the command a printed line names (Windows has no python3)
STATE = os.environ.get("GHDATA_STATE") or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))),
                                                       "local", "agents_work", "ghdata-agent")
CHECKS = os.path.join(STATE, "checks.jsonl")
G = None


def load_common():
    global G
    sys.path.insert(0, HERE)
    import ghdata_common
    G = ghdata_common
    return G.site() is not None


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def check(manifest_path):
    """(ok, [lines]). ok is False on any mismatch, None when GitHub could not be asked."""
    m = json.load(open(manifest_path))
    repo, tag, shards = m.get("repo"), m.get("tag"), m.get("shards", [])
    if not repo or not tag:
        return False, [f"{manifest_path} has no repo or tag: it was never published."]
    bad, lines = [], []
    st, info = G.gh_api(f"repos/{repo}")
    if st != "ok":
        return None, [f"could not ask GitHub about {repo} ({st}); run the check again later: "
                      f"`{PY} {os.path.abspath(__file__)} {manifest_path}`"]
    if not info.get("private"):
        bad.append(f"{repo} is public")
    st, rel = G.gh_api(f"repos/{repo}/releases/tags/{tag}")
    if st != "ok":
        return (False if st == "missing" else None), [f"release {tag} not found in {repo} ({st})"]
    have = G.release_assets(repo, rel["id"])
    if have is None:
        return None, [f"could not list the files of {tag}"]
    size_only = 0
    for s in shards:
        a = have.get(s["name"])
        if a is None:
            bad.append(f"{s['name']} is missing")
            continue
        if a.get("state") != "uploaded":
            bad.append(f"{s['name']} is {a.get('state')}, not uploaded")
        if a.get("size") != s["bytes"]:
            bad.append(f"{s['name']} is {a.get('size')} bytes, the manifest says {s['bytes']}")
        if a.get("digest"):
            if a["digest"] != "sha256:" + s["sha256"]:
                bad.append(f"{s['name']} has sha256 {a['digest'][7:19]}..., the manifest {s['sha256'][:12]}...")
        else:
            size_only += 1
        if s.get("url") != a.get("url"):
            bad.append(f"{s['name']}: the manifest's URL is not the file's")
    extra = sorted(set(have) - {s["name"] for s in shards})
    if extra:
        bad.append(f"{len(extra)} file(s) in the release not in the manifest: {', '.join(extra[:3])}")
    total = sum(s["bytes"] for s in shards)
    if bad:
        lines.append(f"{m['dataset']} ({repo} {tag}): MISMATCH, " + "; ".join(bad[:8])
                     + (f"; and {len(bad) - 8} more" if len(bad) > 8 else "") + ". Do not tell anyone it is "
                     f"published until this is fixed; publishing again resumes what is missing.")
    else:
        how = "size and sha256" if not size_only else (
            "size only" if size_only == len(shards) else f"size and sha256 ({size_only} by size only)")
        lines.append(f"{m['dataset']} ({repo} {tag}): all {len(shards)} shard(s), {total / 1e6:.1f} MB, match the "
                     f"manifest by {how}; the repository is private.")
    lines += commit_state(manifest_path)
    return not bad, lines


def commit_state(path):
    d, f = os.path.dirname(os.path.abspath(path)), os.path.basename(path)
    try:
        r = subprocess.run(["git", "-C", d, "status", "--porcelain", "--", f], capture_output=True, text=True,
                           timeout=5)
    except Exception:
        return []
    if r.returncode != 0:
        return [f"{path} is not in a git repository: the manifest belongs with the code that reads the data."]
    if r.stdout.strip():
        return [f"next: commit {path} by path in the code repository and push it; without it no one can fetch "
                f"this version."]
    return []


def record(sess, manifest, ok, lines):
    G.append(CHECKS, {"ts": now(), "session": sess, "manifest": manifest, "ok": ok, "lines": lines})


def manifests_of(text, cwd):
    """Every manifest a run published (a loop publishes several)."""
    return [G.resolve(m.group(4).strip(), cwd) for m in G.DONE["publish"].finditer(text)]


def published(text, cwd, calls):
    """The manifests a run published: from ghdata's closing lines, and from the files on disk for each call, so a
    publish whose output was redirected or filtered is still checked."""
    found = manifests_of(text, cwd)
    for a, c in calls:
        mf = G.published_on_disk(a, c)
        if mf:
            found.append(mf)
    return sorted(set(os.path.normpath(f) for f in found))


def post(d):
    cmd = str((d.get("tool_input") or {}).get("command") or "")
    pubs = [(a, c) for v, a, c in G.calls(cmd, str(d.get("cwd") or os.getcwd())) if v == "publish"]
    if not pubs:
        return
    sess, cwd = str(d.get("session_id") or ""), pubs[-1][1]
    task = G.background_task(d)
    if task:
        G.append(G.pending_path("check", sess), {"session": sess, "task": task, "cwd": cwd, "ts": now(),
                                                 "calls": [[a, c] for a, c in pubs]})
        return
    out = []
    for mf in published(G.response_text(d), cwd, pubs):
        ok, lines = check(mf)
        record(sess, mf, ok, lines)
        out.append(" ".join(lines))
    if out:                                      # nothing published: the publish failed, and the log has it
        sys.stdout.write(G.context("PostToolUse", ["after the upload: " + " ".join(out)]))


def young(p, hours=24):
    try:
        return (dt.datetime.now().astimezone() - dt.datetime.fromisoformat(p["ts"])).total_seconds() < hours * 3600
    except (KeyError, TypeError, ValueError):
        return False


def stop(d):
    sess = str(d.get("session_id") or "")
    path_p = G.pending_path("check", sess)
    mine = G.jsonl(path_p)
    if not mine:
        return
    keep, report = [], []
    for p in mine:
        path = G.task_output(sess, p["task"])
        raw = G.read_tail(path, 5_000_000) if path else ""
        text = G.strip_harness(raw)
        code = G.exit_code(raw)
        if code is None and path and G.ghdata_running():
            keep.append(p)                       # still uploading; the task's own notice will wake the session
            continue
        if code is None and not path and G.ghdata_running() and young(p):
            # the output file is not found (the tasks glob is a guess on Windows) while a publish runs: kept, so the
            # agent is not told to publish again over an upload still in progress; a day later it is reported
            keep.append(p)
            continue
        mfs = published(text, p.get("cwd") or os.getcwd(), p.get("calls") or [])
        if mfs:
            for mf in mfs:
                ok, lines = check(mf)
                record(sess, mf, ok, lines)
                report.append(" ".join(lines))
            continue
        report.append(f"the background publish {p['task']} ended (exit code {code}) without publishing: no "
                      f"manifest on disk shows its tag. Read its output, fix what stopped it, and publish again "
                      f"(it resumes).")
    G.write_rows(path_p, keep)
    if report:
        sys.stdout.write(json.dumps({"decision": "block", "reason": "[ghdata] after the upload: " + " ".join(report)
                                     + " Tell the user the result in a line."}))


def main():
    if len(sys.argv) > 1 and sys.argv[1].endswith(".json"):
        if not load_common():
            print(f"the ghdata kit is not set up: run `{G.SETUP}`")
            sys.exit(5)
        worst = True
        for p in sys.argv[1:]:
            ok, lines = check(p)
            print("\n".join(lines))
            worst = worst and bool(ok)
        sys.exit(0 if worst else 1)
    if os.path.exists(os.path.join(STATE, "CHECK_OFF")):
        return
    try:
        d = json.load(sys.stdin)
        if d.get("hook_event_name") == "Stop":
            if os.path.isdir(os.path.join(STATE, "pending", "check")) and load_common():
                stop(d)
        elif d.get("tool_name") == "Bash" and "ghdata.py" in str((d.get("tool_input") or {}).get("command") or ""):
            if load_common() and G.event_of(d) in ("PostToolUse", "PostToolUseFailure"):
                post(d)
    except Exception:
        return


if __name__ == "__main__":
    main()
