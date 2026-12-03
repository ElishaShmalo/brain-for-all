"""test_hook_liveness_judge_hint.py - a stale judged_nightly.jsonl says why off Windows: run_dream.py has no REM pass,
so nothing judges fires unless an awake agent does (5 Nov 2026). Since 26 Nov 2026 (commit 2ce983a67, the nightly
judge chain) the REM pass rem_dream.py runs off Windows too and judges the J cases, so the hint has two forms: with
REM_OFF beside the module it is the old awake-agent text, without it it points at logs/rem/ and the merge lines.

    python test_hook_liveness_judge_hint.py [--module HOOK_LIVENESS.py] [--old OLD_HOOK_LIVENESS.py]

The module is copied into a throwaway folder beside a judged_nightly.jsonl aged three days and run there; its
judged_nightly line is read from the output.
 J1 _stale_hint off Windows names the REM pass (logs/rem/) when the REM is on, the awake-agent judging
    (DREAM_AGENDA.md, judge_agenda.py) when REM_OFF sits beside the module, and adds nothing on Windows or for
    another stream
 J2 the real run prints STALE with the REM hint on the judged_nightly line (on this platform, when it is not
    Windows), and with REM_OFF in the run folder the awake-agent hint
With --old, the module before this change must print the STALE line without the hint (the check can fail).
"""
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import time

if __name__ == "__main__" and ("-h" in sys.argv[1:] or "--help" in sys.argv[1:]):
    print(__doc__)
    sys.exit(0)

HERE = os.path.dirname(os.path.abspath(__file__))
ARGS = sys.argv[1:]
MOD = os.path.abspath(ARGS[ARGS.index("--module") + 1]) if "--module" in ARGS else os.path.join(HERE, "hook_liveness.py")
OLD = os.path.abspath(ARGS[ARGS.index("--old") + 1]) if "--old" in ARGS else None
fails, ran = [], []


def check(ok, what):
    print(("PASS  " if ok else "FAIL  ") + what)
    ran.append(what)
    if not ok:
        fails.append(what)


def judged_line(path, tag, rem_off=False):
    td = tempfile.mkdtemp(prefix="hl_judge_%s_" % tag)
    try:
        copy = os.path.join(td, "hook_liveness.py")
        shutil.copyfile(path, copy)
        if rem_off:
            open(os.path.join(td, "REM_OFF"), "w").close()
        j = os.path.join(td, "judged_nightly.jsonl")
        with open(j, "w", encoding="utf-8") as fh:
            fh.write('{"case_id": "x", "instinct": "y", "domain_at_play": "no"}\n')
        t = time.time() - 3 * 86400
        os.utime(j, (t, t))
        env = dict(os.environ, HOME=td, USERPROFILE=td)
        p = subprocess.run([sys.executable, "-s", copy], cwd=td, env=env, capture_output=True, text=True,
                           timeout=240)
        for line in p.stdout.splitlines():
            if line.strip().startswith("judged_nightly.jsonl"):
                return line
        return "(no judged_nightly line; rc %s; %s)" % (p.returncode, (p.stderr or "").strip()[-200:])
    finally:
        shutil.rmtree(td, ignore_errors=True)


def load_hint(rem_off):
    """_stale_hint of a copy of MOD in a throwaway folder, with or without REM_OFF beside it (the hint looks for
    REM_OFF next to its own file, so the live folder is never consulted)."""
    td = tempfile.mkdtemp(prefix="hl_judge_mod_")
    try:
        copy = os.path.join(td, "hook_liveness.py")
        shutil.copyfile(MOD, copy)
        if rem_off:
            open(os.path.join(td, "REM_OFF"), "w").close()
        name = "hl_judge_mod_%d" % int(rem_off)
        loader = importlib.machinery.SourceFileLoader(name, copy)
        spec = importlib.util.spec_from_file_location(name, copy, loader=loader)
        m = importlib.util.module_from_spec(spec)
        loader.exec_module(m)
        hint = getattr(m, "_stale_hint", None)
        if not hint:
            return None, "", "", ""
        return hint, hint("judged_nightly.jsonl", "darwin"), hint("judged_nightly.jsonl", "win32"), \
            hint("reflex_precision.json", "darwin")
    finally:
        shutil.rmtree(td, ignore_errors=True)


def main():
    hint, rem_on, win, other = load_hint(False)
    _h, rem_off, win2, other2 = load_hint(True)
    check(bool(hint) and "REM pass judges" in rem_on and "logs/rem/" in rem_on and "awake agent" not in rem_on
          and "awake agent" in rem_off and "DREAM_AGENDA.md" in rem_off and "judge_agenda.py" in rem_off
          and win == win2 == "" and other == other2 == "",
          "J1 the hint off Windows: REM on %r; REM_OFF %r; on Windows and for another stream it adds nothing"
          % (rem_on[:50], rem_off[:50]))
    line = judged_line(MOD, "new")
    off_line = judged_line(MOD, "new_off", rem_off=True)
    if sys.platform != "win32":
        check("STALE" in line and "REM pass judges" in line and "STALE" in off_line and "awake agent" in off_line,
              "J2 the run prints: %s | with REM_OFF: %s" % (line.strip()[:100], off_line.strip()[-60:]))
    if OLD:
        o = judged_line(OLD, "old")
        check("STALE" in o and "awake agent" not in o,
              "N1 the module before this change prints STALE with no hint (the check can fail): %s" % o.strip()[:120])
    print("FAIL" if fails else "PASS", "- %d controls, %d failed" % (len(ran), len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
