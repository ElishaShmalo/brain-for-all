"""Controls for the reflex audits' roster and transcript lookup (precision_audit.py, heed_audit.py, live_reflexes.py).

Builds a scratch HOME and a scratch copy of the scripts with synthetic data, runs the dream's own argv in it, and checks
that a transcript which is a dangling link, or which vanishes between the listing and the read, does not crash either
audit; that a forward-feed id seen in the fire log joins the roster and the off list removes it; and that a subagent's
transcript is in the exposure sample. Reads no live state.

    python test_audit_transcripts.py [FOLDER_WITH_THE_SCRIPTS]
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

SRC = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
FAILS = []
SID_OK = "11111111-aaaa-4bbb-8ccc-000000000001"
SID_DEAD = "22222222-aaaa-4bbb-8ccc-000000000002"
SID_GONE = "33333333-aaaa-4bbb-8ccc-000000000003"


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (("  " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def iso(ep):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(ep))


def transcript(path, t0, cmds):
    with io.open(path, "w", encoding="utf-8") as fh:
        for i, c in enumerate(cmds):
            fh.write(json.dumps({"type": "assistant", "timestamp": iso(t0 + 10 * i), "message": {"content": [
                {"type": "tool_use", "id": "t%d" % i, "name": "Bash", "input": {"command": c}}]}}) + "\n")


def setup(root):
    home, dr = os.path.join(root, "home"), os.path.join(root, "dreaming")
    os.makedirs(dr)
    for f in ("precision_audit.py", "heed_audit.py", "live_reflexes.py", "fire_surface.py"):
        if os.path.exists(os.path.join(SRC, f)):
            shutil.copy(os.path.join(SRC, f), dr)
    hdr = ["id", "mode", "validity", "trigger", "gut", "sting", "source", "charge"]
    with io.open(os.path.join(dr, "instincts.tsv"), "w", encoding="utf-8") as fh:
        fh.write("\t".join(hdr) + "\n")
        fh.write("\t".join(["push_check", "fire", "high", "git push", "Scan first.", "", "m_2026_01_01", "0.60"]) + "\n")
    with io.open(os.path.join(dr, "instincts_off.txt"), "w", encoding="utf-8") as fh:
        fh.write("ff_switched_off   # off\n")
    with io.open(os.path.join(dr, "heed_patterns.json"), "w", encoding="utf-8") as fh:
        json.dump({"push_check": "scan_secrets", "ff_only": "forward_ok"}, fh)
    now = time.time()
    t0 = now - 3600
    rows = []
    for sid in (SID_OK, SID_DEAD, SID_GONE):
        rows.append([str(t0), "PreToolUse", "act", "push_check", '{"command": "git push"}', sid, "regex", "x"])
    rows.append([str(t0 + 20), "PreToolUse", "act", "ff_only", '{"command": "x"}', SID_OK, "ff", "x"])
    rows.append([str(t0 + 20), "PreToolUse", "act", "ff_switched_off", '{"command": "x"}', SID_OK, "ff", "x"])
    with io.open(os.path.join(dr, "instinct_fires.tsv"), "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write("\t".join(r) + "\n")
    proj = os.path.join(home, ".claude", "projects")
    a, b = os.path.join(proj, "-folder-a"), os.path.join(proj, "-folder-b")
    os.makedirs(a)
    os.makedirs(os.path.join(b, SID_OK, "subagents"))
    transcript(os.path.join(b, SID_OK + ".jsonl"), t0, ["git push", "scan_secrets now", "ls", "forward_ok"])
    transcript(os.path.join(b, SID_OK, "subagents", "agent-1.jsonl"), t0, ["cat ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/x.py"] * 3)
    try:
        os.symlink(os.path.join(root, "nowhere.jsonl"), os.path.join(a, SID_DEAD + ".jsonl"))     # dangling link
    except (OSError, NotImplementedError) as e:
        # Windows without Developer Mode or admin rights cannot make a link: run on, said, instead of dying in setup
        print("NOTE  no dangling link (%s): controls 1 and 3 run without it" % type(e).__name__)
    transcript(os.path.join(a, SID_GONE + ".jsonl"), t0, ["git push"])
    return home, dr


def run(dr, home, argv):
    # USERPROFILE too: on Windows expanduser reads it, not HOME, and the audits would read the real transcripts
    env = dict(os.environ, HOME=home, USERPROFILE=home, BRAIN_SLUG="-folder-a", PYTHONUTF8="1")
    env.pop("INSTINCTS_OFF_PATH", None)
    env.pop("HEED_PATTERNS_PATH", None)
    p = subprocess.run([sys.executable, "-s"] + argv, cwd=dr, env=env, capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout + p.stderr


def main():
    root = tempfile.mkdtemp(prefix="audit_tx_")
    home, dr = setup(root)
    rc, out = run(dr, home, ["precision_audit.py", "--days", "2", "--exposure"])
    check("1 precision_audit --exposure survives a dangling transcript link", rc == 0, "rc=%d %s" % (rc, out[-300:]))
    rc, out = run(dr, home, ["precision_audit.py", "--days", "1", "--by-mechanism"])
    check("2 precision_audit --by-mechanism exits 0", rc == 0, "rc=%d %s" % (rc, out[-300:]))
    jl = os.path.join(root, "heed_trend.jsonl")
    rc, out = run(dr, home, ["heed_audit.py", "--days", "1", "--jsonl", jl])
    check("3 heed_audit survives a dangling transcript link", rc == 0, "rc=%d %s" % (rc, out[-300:]))
    try:
        row = json.loads(open(jl, encoding="utf-8").read().splitlines()[-1])
    except Exception:
        row = {}
    check("4 the heed_trend row carries the method key", bool(row.get("method")), str(sorted(row)))
    check("5 a forward-feed id from the fire log is measured, a switched-off one is not",
          "ff_only" in (row.get("stats") or {}) and "ff_switched_off" not in (row.get("stats") or {}),
          str(sorted(row.get("stats") or {})))

    # in-process: the index lists only regular files, a file that vanishes after the listing reads as no transcript,
    # and the exposure sample includes a sampled session's subagent transcripts
    os.environ["HOME"] = home
    os.environ["USERPROFILE"] = home
    sys.path.insert(0, dr)
    try:
        import live_reflexes as lr
        import heed_audit as ha
        import precision_audit as pa
    except Exception as e:
        check("6 the patched modules import", False, repr(e))
        print("%d of 6 controls pass" % (6 - len(FAILS)))
        return 1
    check("6 a dangling link is not listed as a transcript", lr.find_transcripts(SID_DEAD) == [],
          str(lr.find_transcripts(SID_DEAD)))
    gone = lr.find_transcripts(SID_GONE)
    for p in gone:
        os.remove(p)
    try:
        tools = ha.load_session_tools(SID_GONE)
        ok = tools == []
    except OSError as e:
        ok, tools = False, repr(e)
    check("7 a transcript removed after the listing reads as no transcript", bool(gone) and ok, str(tools))
    try:
        base = pa.exposure_sample(n_files=60, keep=1.0, cache=None)
        ok = base.get("brain_sys", 0) + base.get("brain_write", 0) >= 3
    except Exception as e:
        base, ok = repr(e), False
    check("8 the exposure sample counts a sampled session's subagent calls", ok, str(base))
    check("9 live roster: compiled ids plus forward-feed ids, less the off list",
          lr.live_ids(dr) == ["push_check", "ff_only"], str(lr.live_ids(dr)))
    print("%d of 9 controls pass" % (9 - len(FAILS)))
    shutil.rmtree(root, ignore_errors=True)
    return 1 if FAILS else 0


if __name__ == "__main__":
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print((__doc__ or "").strip() or "usage: python " + sys.argv[0])
        raise SystemExit(0)
    sys.exit(main())
