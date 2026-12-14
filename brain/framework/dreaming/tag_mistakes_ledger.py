"""Tag a correction ledger (MISTAKES.md) so foresight can read it.

foresight counts a ledger entry only when it carries "reflex: <id>" or "reflex: none". A ledger written as
"- YYYY-MM-DD what happened, the fix" therefore gives foresight nothing: no HOLD THESE rows from it and no
UNGUARDED warnings. This script adds the tag to every dated entry that lacks one:

  reflex: <id>    a live reflex in instincts.tsv already cites the entry (its date and a 30-character span of
                  its words in the reflex's sting, gut or source: the same test foresight uses)
  reflex: none    no live reflex cites it; foresight will list it under UNGUARDED

The tag goes at the end of the entry's last line. Nothing else in the file changes. The default is a dry run that
prints what it would add; --write keeps a copy at MISTAKES.md.bak_<stamp> and then rewrites the file.

New entries should carry the tag when they are written ("- 2026-12-13 what happened, the fix. reflex: none").

  python tag_mistakes_ledger.py                 dry run on the installed ledger
  python tag_mistakes_ledger.py --write
  python tag_mistakes_ledger.py --ledger PATH --dreaming DIR
"""
import argparse
import io
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import foresight as fs  # noqa: E402

TAG = re.compile(r"reflex:\s*(none(?:\s+yet)?|[a-z][a-z0-9_]*)", re.I)
DATED = re.compile(r"^-[ \t]*(\d{4}-\d{2}-\d{2})")


def plan(text):
    """[(last_line_index, date, tag)] for every dated entry with no reflex: tag."""
    lines = text.splitlines()
    gut = fs._gut()
    out, i = [], 0
    while i < len(lines):
        m = DATED.match(lines[i])
        if not m or lines[i].lstrip().startswith("- **"):
            i += 1
            continue
        j = i + 1
        while j < len(lines) and lines[j].startswith(("  ", "\t")) and not lines[j].lstrip().startswith("- **"):
            j += 1
        entry = " ".join(x.strip() for x in lines[i:j])
        if not TAG.search(entry):
            rid = fs._covered_by_sting(m.group(1), entry)
            out.append((j - 1, m.group(1), rid if rid and rid in gut else "none"))
        i = j
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--ledger", help="path to MISTAKES.md (default: the installed one)")
    ap.add_argument("--dreaming", help="folder holding instincts.tsv (default: the installed one)")
    ap.add_argument("--write", action="store_true", help="rewrite the ledger (a .bak copy is kept)")
    a = ap.parse_args(argv)
    ledger = a.ledger or os.path.join(fs.MEM, "MISTAKES.md")
    if a.dreaming:
        fs.DR = a.dreaming
    with io.open(ledger, encoding="utf-8", newline="") as f:
        text = f.read()
    todo = plan(text)
    n_id = sum(1 for _, _, t in todo if t != "none")
    print("%s: %d untagged dated entries; %d cited by a live reflex, %d will read reflex: none"
          % (ledger, len(todo), n_id, len(todo) - n_id))
    for ix, date, tag in todo[:40]:
        print("  %s  reflex: %s" % (date, tag))
    if len(todo) > 40:
        print("  ... and %d more" % (len(todo) - 40))
    if not a.write or not todo:
        return 0
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    for ix, _, tag in todo:
        lines[ix] = lines[ix].rstrip() + " reflex: " + tag
    new = nl.join(lines) + (nl if text.endswith(("\n", "\r\n")) else "")
    if len(new) < len(text):
        print("refused: the tagged text came out shorter than the ledger")
        return 1
    bak = "%s.bak_%s" % (ledger, time.strftime("%Y%m%d_%H%M%S"))
    shutil.copy2(ledger, bak)
    tmp = "%s.%d.tmp" % (ledger, os.getpid())
    with io.open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(new)
    os.replace(tmp, ledger)
    print("wrote %s (copy of the old file: %s)" % (ledger, bak))
    return 0


if __name__ == "__main__":
    sys.exit(main())
