#!/usr/bin/env python3
"""Run the creator's integrator on our store with its artifact folder moved outside local/population.

Every run of his integrator in our copy goes through this launcher (finding 1, settled by the maker,
req_8258eec2af1b; plan step 3, "Finding 1, settled"). Never run tools/integrate_drafts.py directly in our copy: a
direct run creates local/population/objects/, and once that folder exists his prompt hook checks every card's
artifact file against it and goes silent on his cards (s3_showing.md, first finding).

What it does, the pattern of his own refresh (integrate_drafts.py:521-522): import tools/integrate_drafts.py of the
checkout, set its module name OBJECTS_PATH to <build root>/local/artifacts (read when process_once runs,
integrate_drafts.py:576), and call his main() with the arguments given here. His code, the hook, env.sh and the
sidecars are unchanged.

Guards (it refuses, and runs nothing, when one fails):
  - <build root>/local/population/objects exists (a direct run happened; it must go before any ingest);
  - OBJECTS_PATH would lie inside local/population;
  - the module imported is not <checkout>/tools/integrate_drafts.py.
After his main() returns, it fails (exit 4) if local/population/objects has appeared.

Usage (normally through ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/bin/ingest, which sets HOME, env.sh and Python 3.13):
  integrate_launch.py --only masters-brain           one pass, as `tools/integrate_drafts.py --only masters-brain`
  integrate_launch.py --print-paths [...]            print the resolved paths and the guards' state, exit before main()
The checkout is $MATH_BRAIN_OURS; the build root, store and inbox come from his module (MATH_BRAIN_BUILD,
MATH_BRAIN_INBOX), as for a direct run. Stdlib only.
"""
import os
import sys
from pathlib import Path


def fail(msg, code=2):
    print("integrate_launch: REFUSED: " + msg, file=sys.stderr)
    raise SystemExit(code)


def load(checkout):
    tools = (checkout / "tools").resolve()
    sys.path.insert(0, str(tools))
    import integrate_drafts as m  # noqa: E402  (his module; imported, not run as a script)
    if Path(m.__file__).resolve() != tools / "integrate_drafts.py":
        fail("imported %s, not %s" % (m.__file__, tools / "integrate_drafts.py"))
    return m


def plan(m):
    """The paths the run will use, with OBJECTS_PATH moved to <build root>/local/artifacts."""
    pop = Path(m.POP).resolve()
    objects = (Path(m.LOCAL) / "artifacts").resolve()
    return {"module": str(Path(m.__file__).resolve()), "BUILD_ROOT": str(Path(m.BUILD_ROOT).resolve()),
            "POP": str(pop), "STORE_PATH": str(Path(m.STORE_PATH).resolve()), "KEY_PATH": str(Path(m.KEY_PATH).resolve()),
            "LEDGER_PATH": str(Path(m.LEDGER_PATH).resolve()), "INBOX": str(Path(m.INBOX).resolve()),
            "SPEC_PATH": str(Path(m.SPEC_PATH).resolve()), "OBJECTS_PATH (his default)": str(Path(m.OBJECTS_PATH).resolve()),
            "OBJECTS_PATH (launcher)": str(objects)}


def guards(p):
    """Reasons to refuse, [] when the run may go ahead."""
    why = []
    pop, objects = Path(p["POP"]), Path(p["OBJECTS_PATH (launcher)"])
    if (pop / "objects").exists() or (pop / "objects").is_symlink():
        why.append("%s exists: remove it (it silences the hook) before any ingest" % (pop / "objects"))
    if objects == pop or pop in objects.parents:
        why.append("OBJECTS_PATH %s lies inside %s" % (objects, pop))
    return why


def main(argv):
    checkout = os.environ.get("MATH_BRAIN_OURS")
    if not checkout:
        fail("MATH_BRAIN_OURS is not set (run through ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/bin/ingest, which sources env.sh)")
    print_only = "--print-paths" in argv
    args = [a for a in argv if a != "--print-paths"]
    m = load(Path(checkout))
    p = plan(m)
    why = guards(p)
    if print_only:
        for k, v in p.items():
            print("%-26s %s" % (k, v))
        print("%-26s %s" % ("guards", "pass" if not why else "a run would be REFUSED: " + "; ".join(why)))
        print("%-26s %s" % ("python", sys.executable))
        print("%-26s %s" % ("HOME", os.environ.get("HOME")))
        print("%-26s %s" % ("argv for his main()", " ".join(args) or "(none)"))
        return 0
    if why:
        fail("; ".join(why))
    m.OBJECTS_PATH = Path(p["OBJECTS_PATH (launcher)"])
    sys.argv = [p["module"]] + args
    rc = m.main()
    if (Path(p["POP"]) / "objects").exists():
        print("integrate_launch: FAILED: %s appeared during the run" % (Path(p["POP"]) / "objects"), file=sys.stderr)
        return 4
    return rc


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
