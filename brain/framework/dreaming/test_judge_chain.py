"""End-to-end controls for the nightly judge chain off Windows: agenda sheet -> the REM's verdict files in
judged_inbox/ -> judged_inbox_merge.py -> judged_nightly.jsonl -> its readers (reflex_precision, fire_telemetry) and the
regression gate's judge check. Everything runs in a throwaway folder with a scratch HOME and synthetic data; no model
is launched (a stand-in writes the verdict files the REM would write). Reads no live state.

    python test_judge_chain.py [DIR ...]     the scripts are taken from the first DIR holding each (default: here)
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

DIRS = [os.path.abspath(d) for d in sys.argv[1:]] or [os.path.dirname(os.path.abspath(__file__))]
SCRIPTS = ["fire_judge_nightly.py", "judged_inbox_merge.py", "live_reflexes.py", "judge_agenda.py",
           "append_journal.py", "reflex_precision.py", "fire_telemetry.py", "brain_regression_gate.py",
           "run_dream.py", "rem_dream.py"]
FAILS = []
SIDS = ["aaaaaaaa-0000-4000-8000-%012d" % i for i in range(1, 5)]


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (("  " + str(detail)[:400]) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def iso(ep):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(ep))


def setup(root):
    home, dr = os.path.join(root, "home"), os.path.join(root, "dreaming")
    os.makedirs(dr)
    for f in SCRIPTS:
        src = next((os.path.join(d, f) for d in DIRS if os.path.exists(os.path.join(d, f))), None)
        if src is None:
            raise SystemExit("missing %s in %s" % (f, DIRS))
        shutil.copy(src, dr)
    hdr = ["id", "mode", "validity", "trigger", "gut", "sting", "source", "charge"]
    reflexes = [("scar_push", "fire"), ("scar_delete", "fire"), ("cue_check", "guide"), ("cue_doubt", "guide"),
                ("scar_switched_off", "fire")]
    with io.open(os.path.join(dr, "instincts.tsv"), "w", encoding="utf-8") as fh:
        fh.write("\t".join(hdr) + "\n")
        for rid, mode in reflexes:
            fh.write("\t".join([rid, mode, "high", "x", "Gut of %s." % rid, "", "m_%s" % rid, "0.60"]) + "\n")
    with io.open(os.path.join(dr, "instincts_off.txt"), "w", encoding="utf-8") as fh:
        fh.write("scar_switched_off   # off\n")
    now = time.time()
    t0 = now - 3 * 3600
    fires, supp = [], []
    proj = os.path.join(home, ".claude", "projects", "-some-other-folder")   # not the BRAIN_SLUG folder
    os.makedirs(proj)
    os.makedirs(os.path.join(home, ".claude", "projects", "-brain-folder"))
    for k, sid in enumerate(SIDS):
        base = t0 + k * 600
        lines = [{"type": "user", "timestamp": iso(base - 5), "message": {"content": "please tidy the repo %d" % k}}]
        for i in range(8):
            ep = base + 30 * i
            lines.append({"type": "assistant", "timestamp": iso(ep), "message": {"content": [
                {"type": "tool_use", "id": "t%d_%d" % (k, i), "name": "Bash", "input": {"command": "step %d of %d" % (i, k)}}]}})
        with io.open(os.path.join(proj, sid + ".jsonl"), "w", encoding="utf-8") as fh:
            for ln in lines:
                fh.write(json.dumps(ln) + "\n")
        for i, rid in enumerate(["scar_push", "scar_delete", "cue_check", "cue_doubt", "cue_check", "scar_switched_off"]):
            ep = base + 30 * i
            fires.append([str(ep), "PreToolUse", "act", rid, '{"command": "step %d of %d"}' % (i, k), sid, "regex", "c"])
        supp.append([str(base + 30 * 6), "PreToolUse", "act", "scar_push", "backoff", sid])
        supp.append([str(base + 30 * 7), "PreToolUse", "act", "cue_doubt", "cap", sid])
    with io.open(os.path.join(dr, "instinct_fires.tsv"), "w", encoding="utf-8") as fh:
        for r in sorted(fires, key=lambda r: float(r[0])):
            fh.write("\t".join(r) + "\n")
    with io.open(os.path.join(dr, "instinct_suppressed.tsv"), "w", encoding="utf-8") as fh:
        for r in sorted(supp, key=lambda r: float(r[0])):
            fh.write("\t".join(r) + "\n")
    return home, dr


def py(dr, home, code_or_argv):
    # USERPROFILE too: on Windows expanduser reads it, not HOME
    env = dict(os.environ, HOME=home, USERPROFILE=home, BRAIN_SLUG="-brain-folder", PYTHONUTF8="1",
               JUDGED_INBOX=os.path.join(dr, "judged_inbox"))
    for k in ("INSTINCTS_OFF_PATH", "HEED_PATTERNS_PATH"):
        env.pop(k, None)
    argv = code_or_argv if isinstance(code_or_argv, list) else ["-c", code_or_argv]
    p = subprocess.run([sys.executable, "-s"] + argv, cwd=dr, env=env, capture_output=True, text=True, timeout=300)
    return p.returncode, p.stdout, p.stderr


def age(path, seconds):
    t = time.time() - seconds
    os.utime(path, (t, t))


def main():
    root = tempfile.mkdtemp(prefix="judge_chain_")
    home, dr = setup(root)
    log, inbox, agenda = (os.path.join(dr, n) for n in ("judged_nightly.jsonl", "judged_inbox", "DREAM_AGENDA.md"))

    # 1. the agenda sheet
    rc, out, err = py(dr, home, "import sys; sys.path.insert(0, '.'); import fire_judge_nightly as fj; "
                                "print(','.join(fj.TARGET)); sys.stdout.write(fj.agenda_section())")
    target, sheet = (out.split("\n", 1) + [""])[:2]
    check("1 TARGET comes from the live list: the live fire-mode reflexes, not the switched-off one",
          target == "scar_push,scar_delete", target)
    with io.open(agenda, "w", encoding="utf-8") as fh:
        fh.write("# agenda\n" + sheet)
    rc2, out2, err2 = py(dr, home, "import sys; sys.path.insert(0, '.'); import judge_agenda as j; "
                                   "import json; print(json.dumps(j.cases('DREAM_AGENDA.md')))")
    try:
        cases = json.loads(out2)
    except ValueError:
        cases = []
    strata = sorted(set(c["stratum"] for c in cases))
    check("2 the sheet holds target, firehose and suppressed cases, built from transcripts outside the brain folder",
          rc == 0 and strata == ["firehose", "suppressed", "target"], (rc, strata, err[-300:]))
    rc, out, err = py(dr, home, "import sys; sys.path.insert(0, '.'); import brain_regression_gate as g; "
                                "g.check_judge_agenda(); print([r[2] for r in g.results if r[0] == 'judge'])")
    check("3 the regression gate's judge checks pass on this sheet", "['PASS', 'PASS']" in out, out + err[-300:])

    # 2. the stand-in REM: one verdict file per section, as the sheet asks (Write tool, a new file each)
    os.makedirs(inbox, exist_ok=True)
    by = {}
    for c in cases:
        by.setdefault(c["stratum"], []).append(c)

    def verdict(c, **over):
        v = {"case_id": c["case_id"], "instinct": "copied by the judge, maybe wrong", "stratum": c["stratum"],
             "domain_at_play": "yes", "followed": "no_opportunity", "why": "the fire matched the step it guards",
             "judged_by": "dream"}
        if c["stratum"] != "target":
            v["useful"] = "yes"
        v.update(over)
        return json.dumps(v)

    files = {}
    for stratum, cs in sorted(by.items()):
        lines = [verdict(c) for c in cs]
        if stratum == "suppressed":
            lines[0] = verdict(cs[0], useful="maybe")                       # invalid value
            lines.append(verdict({"case_id": "s9999999999_999", "stratum": "suppressed"}))  # not in the agenda
            lines.append('{"case_id": "' + cs[-1]["case_id"] + '", "domain_at_')  # half-written last line
        p = os.path.join(inbox, cs[0]["case_id"] + ".jsonl")
        with io.open(p, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + ("\n" if stratum != "suppressed" else ""))
        age(p, 120)
        files[stratum] = p
    fresh = os.path.join(inbox, "f_still_writing.jsonl")
    with io.open(fresh, "w", encoding="utf-8") as fh:
        fh.write(verdict(by["firehose"][0])[:40])
    valid = len(cases) - 1          # every case but the suppressed one with the invalid value

    # 3. the merge
    rc, out, err = py(dr, home, ["judged_inbox_merge.py"])
    rows = [json.loads(l) for l in io.open(log, encoding="utf-8")] if os.path.exists(log) else []
    check("4 the merge appends one row per valid verdict, and exits 0", rc == 0 and len(rows) == valid,
          (rc, len(rows), valid, out, err[-300:]))
    want = {c["case_id"]: c for c in cases}
    ok = all(r["instinct"] == want[r["case_id"]]["instinct"] and r["stratum"] == want[r["case_id"]]["stratum"]
             and r.get("fired_at") == want[r["case_id"]].get("fired_at") and r.get("judged_at") and r.get("merged_from")
             for r in rows)
    check("5 each row takes instinct, stratum and fired_at from the agenda's case, and carries judged_at", ok, rows[:2])
    check("6 a row has the judge_agenda shape (useful outside target, none in target)",
          all(("useful" in r) == (r["stratum"] != "target") for r in rows), rows[:3])
    check("7 the clean files moved to merged/, the one with bad lines to rejected/ with a .why, the fresh one stayed",
          os.path.exists(os.path.join(inbox, "merged", os.path.basename(files["target"])))
          and os.path.exists(os.path.join(inbox, "merged", os.path.basename(files["firehose"])))
          and os.path.exists(os.path.join(inbox, "rejected", os.path.basename(files["suppressed"]) + ".why"))
          and os.path.exists(fresh), sorted(os.listdir(inbox)))
    why = io.open(os.path.join(inbox, "rejected", os.path.basename(files["suppressed"]) + ".why"), encoding="utf-8").read()
    check("8 the .why names the bad value, the unknown case and the half-written line",
          "useful 'maybe'" in why and "not a case in the current agenda" in why and "does not parse" in why, why)

    # 4. readers and the second run
    before = io.open(log, "rb").read()
    os.remove(fresh)
    rc, out, err = py(dr, home, ["judged_inbox_merge.py"])
    check("9 a second run with nothing new changes nothing", rc == 0 and io.open(log, "rb").read() == before
          and "nothing to merge" in out, out + err)
    shutil.copy(os.path.join(inbox, "merged", os.path.basename(files["target"])), os.path.join(inbox, "again.jsonl"))
    age(os.path.join(inbox, "again.jsonl"), 120)
    rc, out, err = py(dr, home, ["judged_inbox_merge.py"])
    check("10 the same verdicts dropped again are skipped: the log is not rewritten or repeated",
          rc == 0 and io.open(log, "rb").read() == before and "%d already in the log" % len(by["target"]) in out, out + err)
    rc, out, err = py(dr, home, ["reflex_precision.py"])
    try:
        prec = json.load(io.open(os.path.join(dr, "reflex_precision.json"), encoding="utf-8"))
    except Exception as e:
        prec = {"error": repr(e)}
    n_log = len([l for l in io.open(log, encoding="utf-8") if l.strip()])
    check("11 reflex_precision reads every merged row", rc == 0 and prec.get("rows") == n_log
          and "scar_push" in (prec.get("reflexes") or {}), (out[-300:], prec.get("rows"), n_log))
    rc, out, err = py(dr, home, "import sys; sys.path.insert(0, '.'); import fire_telemetry as t; "
                                "print(t.agenda_section())")
    check("12 fire_telemetry reports the verdicts", "Nightly judge" in out, out[-400:] + err[-200:])
    rc, out, err = py(dr, home, "import sys; sys.path.insert(0, '.'); import run_dream as r; "
                                "n = [s[0] for s in r.TAIL]; print(n.index('judged inbox merge') < n.index('reflex_precision'))")
    check("13 run_dream's tail runs the merge before reflex_precision", out.strip() == "True", out + err[-300:])
    rc, out, err = py(dr, home, "import sys; sys.path.insert(0, '.'); import rem_dream as r; "
                                "print(any('judged_inbox' in x for x in r.allowed_tools()))")
    check("14 the REM session may Write into judged_inbox/", out.strip() == "True", out + err[-300:])
    shutil.rmtree(inbox)
    rc, out, err = py(dr, home, ["judged_inbox_merge.py"])
    check("15 a missing inbox is a quiet no-op", rc == 0 and "nothing to merge" in out, out + err)
    print("%d of 15 controls pass" % (15 - len(FAILS)))
    shutil.rmtree(root, ignore_errors=True)
    return 1 if FAILS else 0


if __name__ == "__main__":
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print((__doc__ or "").strip() or "usage: python " + sys.argv[0])
        raise SystemExit(0)
    sys.exit(main())
