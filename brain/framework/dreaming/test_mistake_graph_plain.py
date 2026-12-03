"""Controls for mistake_graph.py reading the plain dated form "- 2026-11-09 <what happened>. <the rule>. (pointer)".

Parses synthetic MISTAKES-shaped text with the live parser and, when a path to the version before the change is given,
with that one too, and checks that the bold and Windows dated entries come out field for field as before and that the
plain entries are read with the right wrong/lesson split. Reads no live state.

    python test_mistake_graph_plain.py [OLD_MISTAKE_GRAPH_PY]
"""
import importlib.util
import os
import shutil
import sys
import tempfile

DR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, DR)
FAILS = []

OLD_FORMS = """# Corrections

- **2026-08-12 morning (a bold family)** 'quote' -> wrong: an old mistake in the bold form. Lesson: do the check first.
- 2026-08-13 (evening, agentx): a dated entry right under a bold one with no blank line between them. Rule: split
  the population before naming it.

- 2026-09-27 05:2x-05:3x local time (an agent, math use layer): math_note.py read CLAUDE_SESSION_ID, which is
  never set. Every fetch has an empty session. Rule: grep every reader of a wrong name in the same hour.
- 2026-09-27 06:39 local time (an agent, co-activation fold): a test wrote into the live table through default
  arguments, and nothing states a rule here.
"""

PLAIN = """# Mistakes ledger

One dated entry per real mistake.

- 2026-11-02 A sweep fitted the slope on the first decade only and called the exponent universal. Fit every decade and report the drift. (math card: Slope drift in a finite sweep (id: claim_0000000000000000000000000000000000000000000000000000000000000001))
- 2026-11-03 A cleanup script matched files by suffix: three notes nobody meant to touch were moved. List what a pattern matches before moving anything. [[lesson_list_before_moving_2026_11_03]]
- 2026-11-04 A summary cited (Smith et al. 2019) as later than the paper it predates. Read each source's year before writing "later". (memory: [[read_the_year_first_2026_11_04]])
- 2026-11-05 A bound held only for even n (e.g. n = 4, 6) and was stated for all n. State the range with the bound.
- 2026-11-06 A one-sentence entry with no rule at all and no pointer either
"""


def load(path, name):
    if not path.endswith(".py"):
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


def main():
    new = load(os.path.join(DR, "mistake_graph.py"), "mg_live")
    ids = {"a_fix_at_one_site_is_a_note"}
    total = 7
    if len(sys.argv) > 1:
        old = load(sys.argv[1], "mg_old")
        ro, _ = old.parse_corrections(ids, raw=OLD_FORMS)
        rn, _ = new.parse_corrections(ids, raw=OLD_FORMS)
        check("0 the bold and Windows dated entries parse field for field as before", ro == rn,
              "old %d records, new %d" % (len(ro), len(rn)))
        total += 1
    recs, _ = new.parse_corrections(ids, raw=PLAIN)
    by_date = {r["date"]: r for r in recs}
    check("1 every plain entry is a record", len(recs) == 5, str(len(recs)))
    r = by_date.get(20261102, {})
    check("2 the first sentence is the wrong and the last the lesson",
          r.get("wrong", "").startswith("A sweep fitted") and r.get("lesson") == "Fit every decade and report the drift",
          str(r))
    check("3 the header of a plain entry is its date", all(x["header"] == "%s-%s-%s" % (
        str(x["date"])[:4], str(x["date"])[4:6], str(x["date"])[6:]) for x in recs), str([x["header"] for x in recs]))
    check("4 a colon inside the sentence is not taken for a header", by_date.get(20261103, {}).get("wrong", "")
          .startswith("A cleanup script matched files by suffix: three notes"), str(by_date.get(20261103)))
    check("5 the pointer is cut off and its words are not tokens",
          not ({"math", "card", "claim", "memory"} & set(by_date.get(20261102, {}).get("tokens", []))) and
          by_date.get(20261103, {}).get("backlinks") == ["lesson_list_before_moving_2026_11_03"],
          str((by_date.get(20261102, {}).get("tokens"), by_date.get(20261103, {}).get("backlinks"))))
    check("6 'et al.' and 'e.g.' do not end a sentence",
          "Smith et al. 2019" in by_date.get(20261104, {}).get("wrong", "") and
          "(e.g. n = 4, 6)" in by_date.get(20261105, {}).get("wrong", ""),
          str((by_date.get(20261104, {}).get("wrong"), by_date.get(20261105, {}).get("wrong"))))
    r = by_date.get(20261106, {})
    check("7 a one-sentence entry is all wrong, with an empty lesson",
          r.get("lesson") == "" and r.get("wrong", "").startswith("A one-sentence entry"), str(r))
    print("%d of %d controls pass" % (total - len(FAILS), total))
    return 1 if FAILS else 0


if __name__ == "__main__":
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print((__doc__ or "").strip() or "usage: python " + sys.argv[0])
        raise SystemExit(0)
    sys.exit(main())
