"""Controls for the recall server's env filter (BRS_ENV_READ_ONLY) and the seeder's slug reuse (BRAIN_SEED_SLUG_REUSE).

 R1 a BRAIN_ variable some brain code reads is kept; one nothing reads is dropped
 R2 a name that appears only in a comment does not count as read
 R3 BRS_ENV_READ_ONLY=0 keeps every BRAIN_ variable, as before
 R4 per-call and client-only variables are still dropped even when code names them
 S1 the seeder reuses its slug list while it is handed the same name list object
 S2 a different list with the same names is rebuilt, and the slugs are right
 S3 BRAIN_SEED_SLUG_REUSE=0 rebuilds every time
 S4 a new list with one name changed keeps the held slug strings outside the change; BRAIN_SEED_SLUG_PATCH=0 does not

    python test_recall_server_read_names.py      (a second or two; ALL PASS at the end)
Scans a temporary folder and calls spread_recall._slugs_for; nothing of the user's is read.
"""
# Ported 30 Nov 2026: S1-S3 call spread_recall._slugs_for, where the slug reuse moved out of _seeds_from_prompt (12 Nov), and S4 covers its patch path.
if __name__ == "__main__" and __import__("sys").argv[1:2] in (["-h"], ["--help"]):
    print((__doc__ or "").strip() or "run with no arguments")
    raise SystemExit(0)

import io
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TMP = tempfile.mkdtemp(prefix="read_names_")
results = []
N = 8


def check(ok, what):
    results.append(bool(ok))
    print(("PASS  " if ok else "FAIL  ") + what)


try:
    import brain_recall_server as brs
    with io.open(os.path.join(TMP, "reader.py"), "w", encoding="utf-8") as fh:
        fh.write('import os\nX = os.environ.get("BRAIN_DEMO_READ")\nY = "%s"\n' % brs.CLIENT_ONLY_ENV[0]
                 + '# BRAIN_DEMO_COMMENT_ONLY is mentioned here and nowhere else\n')
    brs.D = TMP
    env = {"BRAIN_DEMO_READ": "1", "BRAIN_DEMO_UNREAD": "1", "BRAIN_DEMO_COMMENT_ONLY": "1",
           brs.CLIENT_ONLY_ENV[0]: "1", "PATH": "x"}

    def run(off=False):
        os.environ.pop("BRS_ENV_READ_ONLY", None)
        if off:
            os.environ["BRS_ENV_READ_ONLY"] = "0"
        brs._READ_NAMES = None
        return brs.brain_env(env)

    got = run()
    check("BRAIN_DEMO_READ" in got and "BRAIN_DEMO_UNREAD" not in got, "R1 a read variable is kept, an unread one dropped")
    check("BRAIN_DEMO_COMMENT_ONLY" not in got, "R2 a name only in a comment does not count")
    got0 = run(off=True)
    check({"BRAIN_DEMO_READ", "BRAIN_DEMO_UNREAD", "BRAIN_DEMO_COMMENT_ONLY"} <= set(got0) and "PATH" not in got0,
          "R3 off keeps every BRAIN_ variable")
    check(brs.CLIENT_ONLY_ENV[0] not in got and brs.CLIENT_ONLY_ENV[0] not in got0,
          "R4 a client-only variable is dropped even when code names it")
except Exception as e:
    check(False, "server filter raised %s: %s" % (type(e).__name__, e))
finally:
    os.environ.pop("BRS_ENV_READ_ONLY", None)

def slugs_for(names, off=False, patch_off=False):
    for k in ("BRAIN_SEED_SLUG_REUSE", "BRAIN_SEED_SLUG_PATCH"):
        os.environ.pop(k, None)
    if off:
        os.environ["BRAIN_SEED_SLUG_REUSE"] = "0"
    if patch_off:
        os.environ["BRAIN_SEED_SLUG_PATCH"] = "0"
    return sr._slugs_for(names)


try:
    import spread_recall as sr
    held = ["a.md", "b.md", "notes.txt"]
    sr._SLUG_REUSE.clear()
    s1 = slugs_for(held)
    s2 = slugs_for(held)
    check(s1 is s2, "S1 the same name list object reuses the slug list")
    s3 = slugs_for(list(held))
    check(s3 is not s1 and s3 == ["a", "b"], "S2 a different list is rebuilt, slugs right: %r" % (s3,))
    sr._SLUG_REUSE.clear()
    a, b = slugs_for(held, off=True), slugs_for(held, off=True)
    check(a is not b and a == b == ["a", "b"], "S3 off rebuilds every time")
    md = ["%s.md" % "".join(("k", str(i))) for i in range(6)]
    sr._SLUG_REUSE.clear()
    old = slugs_for(md)
    new_names = md[:2] + ["changed.md"] + md[3:]
    got = slugs_for(new_names)
    kept = got[0] is old[0] and got[5] is old[5]
    sr._SLUG_REUSE.clear()
    slugs_for(md)
    got0 = slugs_for(list(new_names), patch_off=True)
    check(got == got0 == [n[:-3] for n in new_names] and kept and got0[0] is not old[0],
          "S4 the patch keeps the held strings outside the change and its slugs are right; PATCH=0 rebuilds")
except Exception as e:
    check(False, "slug reuse raised %s: %s" % (type(e).__name__, e))
finally:
    os.environ.pop("BRAIN_SEED_SLUG_REUSE", None)
    os.environ.pop("BRAIN_SEED_SLUG_PATCH", None)
    shutil.rmtree(TMP, ignore_errors=True)
print("ALL PASS" if all(results) and len(results) == N else "FAILED %d of %d" % (N - results.count(True), N))
sys.exit(0 if all(results) and len(results) == N else 1)
