#!/usr/bin/env python3
"""judged_inbox_merge.py - fold the dream judge's verdict files into judged_nightly.jsonl.

The nightly agenda (dream.py, via fire_judge_nightly.py) lists sampled reflex fires in its J, J2 and J3 sections and
asks the REM session to write its verdicts, one JSON line per case, into a NEW file judged_inbox/<first case_id of
the section>.jsonl with the Write tool (no shell). This step, run by the dream after the REM phase and before
reflex_precision, moves those verdicts into judged_nightly.jsonl, the log reflex_precision, fire_telemetry,
graph_cases and dream_health read.

The row written is the shape judge_agenda.py writes for an awake judge: case_id, the fields copied from the case
(instinct, stratum, path, proxy, reason, fired_at - taken from the agenda's case, not from the verdict, when the
agenda holds it), domain_at_play, followed, useful (J2/J3), why, judged_by, plus judged_at (when the verdict file
was written) and merged_from (its name). Rules:
  - a case_id already in the log is skipped: a verdict once merged is never rewritten or repeated;
  - a verdict is checked as judge_agenda checks one (domain_at_play yes/no/unclear, followed yes/no/no_opportunity,
    useful yes/no outside the target stratum, a non-empty why) and must name a case of the current agenda;
    a verdict that fails is not merged;
  - a file written in the last SETTLE_S seconds is left for the next run (it may still be being written); a line
    that does not parse (a half-written file) is a failed verdict, the rest of the file still merges;
  - the new rows go to the log in one O_APPEND write under the log's append lock (append_journal), after a newline
    when the log does not end in one; nothing already in the log is read back and rewritten. (A rewrite through a
    temporary file and a rename would drop a row judge_agenda.py appended in between: it appends without the lock.)
  - after the write each file moves to judged_inbox/merged/ (every verdict merged or already there) or
    judged_inbox/rejected/ (at least one failed; a <file>.why beside it says which and why). Nothing is deleted.
    A run stopped between the write and the move is repaired by the next: its rows are then "already merged".
An empty or missing inbox is a quiet no-op. Exit 0, or 1 when the log write failed (the files stay in the inbox).

    python judged_inbox_merge.py [--dry-run] [--inbox DIR] [--log FILE] [--agenda FILE] [--settle SECONDS]
"""
import io
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import judge_agenda  # noqa: E402  the agenda parser, the verdict values and the copied fields: one contract

# Outside ~/.claude on purpose. A REM-shaped dontAsk session (Claude Code 2.1.332, 26 Nov 2026) was refused a Write to
# ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/judged_inbox/ although Edit and Write rules allowed it, and was allowed one here with
# Edit/Write(<inbox>/*.jsonl); a Write to merged/ under it was refused. JUDGED_INBOX overrides.
INBOX = os.environ.get("JUDGED_INBOX") or os.path.join(os.path.expanduser("~"), "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "inboxes", "dream-judged-inbox")
LOG = os.path.join(HERE, "judged_nightly.jsonl")
AGENDA = os.path.join(HERE, "DREAM_AGENDA.md")
SETTLE_S = 30.0


def _opt(argv, name, default=None):
    if name in argv:
        i = argv.index(name)
        if i + 1 < len(argv):
            return argv[i + 1]
    return default


def inbox_files(inbox, now, settle):
    """(ready, waiting): the inbox's regular *.jsonl files, by name; waiting were written within `settle` s."""
    ready, waiting = [], []
    try:
        names = sorted(os.listdir(inbox))
    except OSError:
        return [], []
    for n in names:
        p = os.path.join(inbox, n)
        if n.startswith(".") or not n.endswith(".jsonl") or not os.path.isfile(p):
            continue
        try:
            age = now - os.path.getmtime(p)
        except OSError:
            continue
        (waiting if age < settle else ready).append(p)
    return ready, waiting


def check_row(obj, case):
    """(row, error): the log row for one verdict, or the reason it cannot be merged."""
    if not isinstance(obj, dict):
        return None, "not a JSON object"
    cid = obj.get("case_id")
    if not isinstance(cid, str) or not cid:
        return None, "no case_id"
    if case is None:
        return None, "%s: not a case in the current agenda" % cid
    d, f, u, why = obj.get("domain_at_play"), obj.get("followed"), obj.get("useful"), obj.get("why")
    errs = []
    if d not in judge_agenda.DOMAIN:
        errs.append("domain_at_play %r" % (d,))
    if f not in judge_agenda.FOLLOWED:
        errs.append("followed %r" % (f,))
    needs_useful = case.get("stratum") != "target"
    if needs_useful and u not in judge_agenda.USEFUL:
        errs.append("useful %r (a %s case needs yes/no)" % (u, case.get("stratum")))
    if not isinstance(why, str) or not why.strip():
        errs.append("empty why")
    if errs:
        return None, "%s: %s" % (cid, ", ".join(errs))
    row = {"case_id": cid}
    for k in judge_agenda.COPIED.get(case.get("stratum"), judge_agenda.COPIED["firehose"]):
        if case.get(k) not in (None, ""):
            row[k] = case[k]
    row.update({"domain_at_play": d, "followed": f})
    if needs_useful:
        row["useful"] = u
    jb = obj.get("judged_by")
    row.update({"why": why.strip(), "judged_by": jb.strip()[:60] if isinstance(jb, str) and jb.strip() else "dream"})
    return row, None


def read_file(path, cases):
    """(rows, errors) for one inbox file; a line that does not parse is an error, the others still count."""
    rows, errors = [], []
    try:
        with io.open(path, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError as e:
        return [], ["unreadable: %s" % e]
    try:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(path)))
    except OSError:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    for i, ln in enumerate(lines, 1):
        ln = ln.strip()
        if not ln:
            continue
        try:
            obj = json.loads(ln)
        except ValueError:
            errors.append("line %d does not parse (half-written?): %s" % (i, ln[:80]))
            continue
        cid = obj.get("case_id") if isinstance(obj, dict) else None
        row, err = check_row(obj, cases.get(cid) if isinstance(cid, str) else None)
        if err:
            errors.append("line %d: %s" % (i, err))
            continue
        row["judged_at"] = stamp
        row["merged_from"] = "judged_inbox/" + os.path.basename(path)
        rows.append(row)
    return rows, errors


def append_rows(log, rows):
    """One O_APPEND write of the rows, after a newline if the log does not end in one; fsync'd."""
    if not rows:
        return 0
    try:
        with io.open(log, "rb") as fh:
            fh.seek(0, 2)
            lead = b""
            if fh.tell():
                fh.seek(-1, 2)
                lead = b"" if fh.read(1) == b"\n" else b"\n"
    except OSError:
        lead = b""
    payload = lead + "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode("utf-8")
    fd = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        view = memoryview(payload)
        while view:
            n = os.write(fd, view)
            view = view[n:]
        os.fsync(fd)
    finally:
        os.close(fd)
    return len(rows)


def _lock(log):
    try:
        from append_journal import exclusive_append_lock
        return exclusive_append_lock(log, timeout=30)
    except ImportError:
        import contextlib
        return contextlib.nullcontext()


def _move(path, folder, note=None):
    os.makedirs(folder, exist_ok=True)
    base = os.path.basename(path)
    dst = os.path.join(folder, base)
    k = 1
    while os.path.exists(dst):
        dst = os.path.join(folder, "%s.%d" % (base, k))
        k += 1
    if note:
        tmp = dst + ".why.tmp"
        with io.open(tmp, "w", encoding="utf-8") as fh:
            fh.write(note)
        os.replace(tmp, dst + ".why")
    os.replace(path, dst)
    return dst


def merge(inbox=INBOX, log=LOG, agenda=AGENDA, settle=SETTLE_S, dry_run=False, now=None):
    """Returns (exit code, summary lines)."""
    now = time.time() if now is None else now
    ready, waiting = inbox_files(inbox, now, settle)
    if not ready:
        msg = "judged_inbox_merge: nothing to merge"
        if waiting:
            msg += " (%d file(s) written in the last %d s left for the next run)" % (len(waiting), settle)
        return 0, [msg]
    cases = {c["case_id"]: c for c in judge_agenda.cases(agenda)}
    per_file = []
    for p in ready:
        try:
            per_file.append((p,) + read_file(p, cases))
        except Exception as e:   # one odd file must not stop every later night's merge
            per_file.append((p, [], ["could not be read: %r" % (e,)]))
    out = []
    with _lock(log):
        done = judge_agenda.judged_ids(log)
        new, seen, already = [], set(), 0
        for p, rows, errors in per_file:
            for r in rows:
                if r["case_id"] in done or r["case_id"] in seen:
                    already += 1
                    continue
                seen.add(r["case_id"])
                new.append(r)
        if dry_run:
            for r in new:
                out.append(json.dumps(r, ensure_ascii=False))
        else:
            try:
                append_rows(log, new)
            except OSError as e:
                return 1, ["judged_inbox_merge: could not append to %s (%s); the inbox files stay where they are"
                           % (log, e)]
    n_err = 0
    for p, rows, errors in per_file:
        n_err += len(errors)
        if dry_run:
            continue
        if errors:
            dst = _move(p, os.path.join(inbox, "rejected"),
                        "%s: %d verdict(s) merged or already merged, %d not merged:\n%s\n"
                        % (os.path.basename(p), len(rows), len(errors), "\n".join(errors)))
            out.append("  rejected %s -> %s: %s" % (os.path.basename(p), os.path.relpath(dst, inbox), "; ".join(errors)[:300]))
        else:
            _move(p, os.path.join(inbox, "merged"))
    head = ("judged_inbox_merge: %d file(s), %d verdict(s) %s, %d already in the log, %d not merged%s%s"
            % (len(ready), len(new), "would be appended (dry run)" if dry_run else "appended to " + os.path.basename(log),
               already, n_err, (", %d file(s) left for the next run" % len(waiting)) if waiting else "",
               "" if cases else "; no agenda cases found at %s" % agenda))
    return 0, [head] + out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return 0
    rc, lines = merge(inbox=_opt(argv, "--inbox", INBOX), log=_opt(argv, "--log", LOG),
                      agenda=_opt(argv, "--agenda", AGENDA), settle=float(_opt(argv, "--settle", SETTLE_S)),
                      dry_run="--dry-run" in argv)
    for ln in lines:
        print(ln)
    return rc


if __name__ == "__main__":
    sys.exit(main())
