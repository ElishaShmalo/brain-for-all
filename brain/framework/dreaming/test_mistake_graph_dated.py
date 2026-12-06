"""Controls for mistake_graph.py reading the dated prose corrections (27 Sep, an agent).

Parses a small MISTAKES-shaped text with the live parser and with the version before the change (from the brain
repository's git history, or a path given as the first argument), and checks that every old record keeps its id and
that the dated entries come out as their own records. Reads no live state.

    python test_mistake_graph_dated.py [OLD_MISTAKE_GRAPH_PY]
"""

import sys
if __name__ == "__main__" and any(arg in ("-h", "--help") for arg in sys.argv[1:]):
    print(__doc__ or "No command-line options.")
    raise SystemExit(0)

import importlib.util
import os
import subprocess
import sys
import tempfile

DR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, DR)
FAILS = []

TEXT = """# Corrections

- **2026-08-12 morning (a bold family)** 'quote' -> wrong: an old mistake in the bold form. Lesson: do the check first.
- 2026-08-13 (evening, agentx): a dated entry right under a bold one with no blank line between them. Rule: split
  the population before naming it.

- 2026-09-27 05:2x-05:3x local time (an agent, math use layer): math_note.py read CLAUDE_SESSION_ID, which is
  never set. Every fetch has an empty session. Rule: grep every reader of a wrong name in the same hour.
  - 2026-09-26 an indented dated sub-item that belongs to the entry above
- 2026-09-27 06:39 local time (an agent, co-activation fold): a test wrote into the live table through default
  arguments, and nothing states a rule here.

- **2026-07-11 (old two)** -> wrong: something. Lesson: something else.
"""


def load(path, name):
    if not path.endswith(".py"):                 # a backup copy: the loader only takes a .py name
        import shutil
        dst = os.path.join(tempfile.mkdtemp(prefix="mg_old_"), name + ".py")
        shutil.copy(path, dst)
        path = dst
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (("  " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def old_parser_path(tmp):
    if len(sys.argv) > 1:
        return sys.argv[1]
    repo = os.path.join(os.path.expanduser("~"), "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "brain-repo")
    blob = subprocess.run(["git", "-C", repo, "show", "91e123ea40:12_cognitive_architecture/dreaming/mistake_graph.py"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    if "def parse_corrections" not in blob:
        # 91e123ea40 exists only in the Windows history; a Mac brain-repo or a fresh install has no copy of it
        return None
    p = os.path.join(tmp, "mistake_graph_old.py")
    open(p, "w", encoding="utf-8").write(blob)
    return p


def main():
    tmp = tempfile.mkdtemp(prefix="mg_test_")
    new = load(os.path.join(DR, "mistake_graph.py"), "mg_live")
    op = old_parser_path(tmp)
    ids = {"a_fix_at_one_site_is_a_note"}
    rn, _ = new.parse_corrections(ids, raw=TEXT)
    sn = {r["id"] for r in rn}
    if op is None:
        # without the old parser, its records are the two bold entries of TEXT (the only form it read)
        print("SKIP 1 the old parser (brain repository 91e123ea40) is not in this git history; pass its path. "
              "2-6 take the bold entries as the old records")
        so = {r["id"] for r in rn if r["header"].startswith(("2026-08-12 morning", "2026-07-11"))}
    else:
        old = load(op, "mg_old")
        ro, _ = old.parse_corrections(ids, raw=TEXT)
        so = {r["id"] for r in ro}
        check("1 every record the old parser made keeps its id", so <= sn, "missing %d" % len(so - sn))
    dated = [r for r in rn if r["id"] not in so]
    heads = [r["header"] for r in dated]
    check("2 the three column-0 dated entries become records", len(dated) == 3, str(heads))
    check("3 a clock like 05:2x stays in the header", any("05:2x-05:3x local time" in h for h in heads), str(heads))
    e = [r for r in dated if r["wrong"].startswith("math_note.py read")]      # headers are stored cut at 60 characters
    check("4 the rule becomes the lesson and the first sentence the wrong",
          bool(e) and e[0]["lesson"].startswith("grep every reader") and e[0]["wrong"].startswith("math_note.py read"),
          str(e[0] if e else None))
    check("5 an indented dated sub-item does not start a record", not any(h.startswith("2026-09-26") for h in heads),
          str(heads))
    n = [r for r in dated if r["wrong"].startswith("a test wrote into the live table")]
    check("6 an entry without a rule is kept, with an empty lesson", bool(n) and n[0]["lesson"] == "", str(n))
    print("%d of %d controls pass" % ((6 if op else 5) - len(FAILS), 6 if op else 5))
    return 1 if FAILS else 0


if __name__ == "__main__":
    if "-h" in __import__("sys").argv[1:] or "--help" in __import__("sys").argv[1:]:
        print((__doc__ or "").strip() or "usage: python %s" % __import__("os").path.basename(__file__))
        raise SystemExit(0)
    sys.exit(main())
