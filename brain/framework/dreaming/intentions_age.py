#!/usr/bin/env python3
"""intentions_age.py - age INTENTIONS.md, the deferred commitments resume_checkpoint.py harvests on Stop.

The file only grew: 73 open lines and none closed on 6 Dec 2026, because the step that ages it is a paragraph of the
SWS dream prompt (mark what got done [x], what is stale or overtaken [-]) and the Mac dream never runs that prompt with
write access to this folder. This is the mechanical half, run by the dream (the owner's yes, Q149 of the sweep): an open
line older than AGE_DAYS (7, or INTENTIONS_AGE_DAYS) becomes

    - [-] <its date and text> (aged <today>: open <n> days)

so the open set the wake shows stays current. Nothing is deleted; a line marked [x] or [-] by hand is left alone, and
a line with no date is left open.

usage: python3 intentions_age.py [--days N] [--dry-run] [--file PATH]
"""
import io
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_FILE = os.path.join(HERE, "INTENTIONS.md")
LINE = re.compile(r"^- \[ \] (\d{4})-(\d{2})-(\d{2})\b")


def age_text(text, days, now=None):
    """(new text, number aged)."""
    now = now or time.time()
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    out, n = [], 0
    for ln in text.splitlines(True):
        m = LINE.match(ln)
        if m:
            try:
                born = time.mktime((int(m.group(1)), int(m.group(2)), int(m.group(3)), 12, 0, 0, 0, 0, -1))
            except (OverflowError, ValueError):
                born = None
            if born is not None and (now - born) / 86400.0 > days:
                end = "\n" if ln.endswith("\n") else ""
                body = ln[len("- [ ] "):].rstrip("\r\n")
                ln = "- [-] %s (aged %s: open %d days)%s" % (body, today, int((now - born) // 86400), end)
                n += 1
        out.append(ln)
    return "".join(out), n


def main(argv):
    if any(a in ("-h", "--help") for a in argv):
        print(__doc__)
        return 0
    days = float(os.environ.get("INTENTIONS_AGE_DAYS", "7"))
    path, dry = DEFAULT_FILE, False
    i = 0
    while i < len(argv):
        if argv[i] == "--days" and i + 1 < len(argv):
            days = float(argv[i + 1]); i += 1
        elif argv[i] == "--file" and i + 1 < len(argv):
            path = argv[i + 1]; i += 1
        elif argv[i] == "--dry-run":
            dry = True
        i += 1
    if not os.path.exists(path):
        print("intentions_age: no %s, nothing to age" % path)
        return 0
    # resume_checkpoint appends to this file on every Stop without a lock: write only if the file did not change
    # between the read and the replace, else read again (a few tries)
    for _ in range(5):
        with io.open(path, encoding="utf-8", newline="") as fh:
            before = fh.read()
        after, n = age_text(before, days)
        opened = sum(1 for ln in after.splitlines() if ln.startswith("- [ ]"))
        if dry or not n:
            print("intentions_age: %d line(s) older than %g days%s; %d open" % (
                n, days, " (dry run, nothing written)" if dry and n else "", opened if not dry else opened + 0))
            return 0
        tmp = "%s.%d.tmp" % (path, os.getpid())
        with io.open(tmp, "w", encoding="utf-8", newline="") as fh:
            fh.write(after)
        with io.open(path, encoding="utf-8", newline="") as fh:
            again = fh.read()
        if again == before:
            os.replace(tmp, path)
            print("intentions_age: aged %d line(s) older than %g days; %d open" % (n, days, opened))
            return 0
        os.remove(tmp)
        time.sleep(0.2)
    print("intentions_age: the file kept changing; left as it was")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
