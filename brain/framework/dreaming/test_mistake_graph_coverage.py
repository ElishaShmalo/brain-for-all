"""Controls for mistake_graph.py's coverage joins (reflex_joins): a correction is covered by a reflex when it names the
reflex id, when it cites the memory the reflex was compiled from (the reflex's source), or when it cites a card id the
reflex quotes. Synthetic text only; reads no live state.

    python test_mistake_graph_coverage.py
"""
import importlib.util
import os
import sys
import tempfile

DR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, DR)
FAILS = []

CARD_A = "claim_" + "a" * 64
CARD_B = "claim_" + "b" * 64

TSV = "\n".join([
    "\t".join(["id", "mode", "validity", "trigger", "gut", "sting", "source", "charge"]),
    "\t".join(["list_before_moving", "fire", "high", "mv", "List first.", "Moved notes.",
               "list_before_moving_2026_11_03", "0.60"]),
    "\t".join(["slope_drift", "fire", "high", "slope", "Fit every decade.",
               "math card: Slope drift (id: %s)" % CARD_A, "MISTAKES", "0.60"]),
    "\t".join(["ledger_only", "guide", "high", "x", "A general habit.", "", "MISTAKES", "0.60"]),
    "\t".join(["named_in_text", "fire", "high", "y", "Say it.", "", "some_other_memory_2026_11_01", "0.60"]),
    "\t".join(["switched_off_one", "fire", "high", "z", "Off.", "", "read_the_year_first_2026_11_04", "0.60"]),
    "\t".join(["from_its_memory", "fire", "high", "w", "Check the range.", "", "range_memory_2026_11_08", "0.60"]),
    "\t".join(["catalogue_one", "fire", "high", "c1", "One.", "", "failure_catalogue_2026_07_07", "0.60"]),
    "\t".join(["catalogue_two", "fire", "high", "c2", "Two.", "", "failure_catalogue_2026_07_07", "0.60"]),
]) + "\n"

MISTAKES = """# Mistakes ledger

- 2026-11-02 A sweep fitted the slope on the first decade only and called it universal. Fit every decade. (math card: Slope drift (id: %s))
- 2026-11-03 A cleanup script matched files by suffix and moved three notes. List what a pattern matches before moving anything. [[list_before_moving_2026_11_03]]
- 2026-11-04 A summary cited a paper as later than one it predates. Read each source's year first. (memory: [[read_the_year_first_2026_11_04]])
- 2026-11-05 A bound held only for even n and was stated for all n. State the range with the bound. [[a_memory_no_reflex_came_from_2026_11_05]]
- 2026-11-06 A card cited a second card that no reflex quotes. Check it. (math card: Other (id: %s))
- 2026-11-07 The fix skipped named_in_text again. Run named_in_text before the edit.
- 2026-11-08 A range was dropped and named_in_text did not catch it. State the range. [[range_memory_2026_11_08]]
- 2026-11-09 A summary went out unchecked. Check it first. [[failure_catalogue_2026_07_07]]
""" % (CARD_A, CARD_B)


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (("  " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def main():
    mg = load(os.path.join(DR, "mistake_graph.py"), "mg_live")
    off = os.path.join(tempfile.mkdtemp(prefix="mg_cov_"), "instincts_off.txt")
    with open(off, "w", encoding="utf-8") as fh:
        fh.write("switched_off_one   # off\n")
    os.environ["INSTINCTS_OFF_PATH"] = off
    ids = mg.load_reflex_ids(TSV)
    plain, _ = mg.parse_corrections(ids, raw=MISTAKES)
    recs, _ = mg.parse_corrections(ids, raw=MISTAKES, with_text=True)
    check("1 parse_corrections without with_text gives the records it always gave (no text key)",
          all("text" not in r for r in plain) and
          [{k: v for k, v in r.items() if k != "text"} for r in recs] == plain)
    rows = mg.load_reflex_rows(TSV)
    check("2 a reflex switched off in instincts_off.txt joins nothing", "switched_off_one" not in rows, str(sorted(rows)))
    joins = mg.reflex_joins(recs, rows)
    by_date = {r["date"]: r for r in recs}
    got = {r["date"]: joins.get(r["id"], []) for r in recs}
    check("3 a [[backlink]] equal to a reflex's source joins it, via source",
          got.get(20261103) == [("list_before_moving", "source")], str(got.get(20261103)))
    check("4 a card id the reflex quotes joins it, via card",
          got.get(20261102) == [("slope_drift", "card")], str(got.get(20261102)))
    check("5 a reflex whose source is the ledger itself joins no entry by that source",
          not any(rid == "ledger_only" for js in got.values() for rid, _ in js), str(got))
    check("6 a backlink no reflex came from, and a card no reflex quotes, join nothing",
          got.get(20261105) == [] and got.get(20261106) == [], str((got.get(20261105), got.get(20261106))))
    check("7 the source of a switched-off reflex joins nothing", got.get(20261104) == [], str(got.get(20261104)))
    check("8 a reflex named in the text stays a named reflex and is not repeated as a join",
          by_date[20261107]["named_reflexes"] == ["named_in_text"] and got.get(20261107) == [],
          str((by_date[20261107]["named_reflexes"], got.get(20261107))))
    without_text = mg.reflex_joins(plain, rows)
    check("9 without the entry text the card in the pointer is not seen (only wrong and lesson are searched)",
          not without_text.get(by_date[20261102]["id"]), str(without_text))
    check("10 a correction that names one reflex and cites another's source keeps the named one and joins the other",
          by_date[20261108]["named_reflexes"] == ["named_in_text"] and
          got.get(20261108) == [("from_its_memory", "source")], str((by_date[20261108]["named_reflexes"],
                                                                      got.get(20261108))))
    check("11 a source shared by two reflexes (a catalogue memory) joins neither", got.get(20261109) == [],
          str(got.get(20261109)))
    print("%d of 11 controls pass" % (11 - len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print((__doc__ or "").strip() or "usage: python " + sys.argv[0])
        raise SystemExit(0)
    sys.exit(main())
