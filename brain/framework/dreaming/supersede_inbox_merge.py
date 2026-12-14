#!/usr/bin/env python3
"""supersede_inbox_merge.py - fold the dream's section K verdicts into supersede_judged.tsv.

Section K of the nightly agenda (dream.py) lists memories whose prose says a fact was corrected but names no earlier
memory (schema_supersede.py writes them to supersede_candidates.tsv). The REM stamps `superseded_by:` on the older
memory when it can place the pair, but it could not write supersede_judged.tsv, the only record schema_supersede reads
to stop listing a memory. So the same ~50 candidates came back every night and the REM saw only the first eight
(crawl of 8 Dec 2026, LIST line 4). The REM now writes its verdicts, one JSON object per line, into a NEW file
<inbox>/k_<stamp>.jsonl with the Write tool, and this step, run by the dream's tail before schema_supersede, appends
them to supersede_judged.tsv:

    {"slug": "<a listed memory>", "verdict": "stamped" | "not_stale" | "vague", "older": "<stamped memory>", "why": "..."}

  stamped    the older memory now carries `superseded_by:` naming slug (checked here; a claim without the stamp is
             refused);
  not_stale  the correction is inline, or the memory is itself the correction record: nothing earlier to stamp;
  vague      the pair could not be placed. Recorded so it is not walked again; delete its row to re-open it.

Rules, as judged_inbox_merge.py: slug must be in the current candidate list and be a memory; a slug already in the
file is skipped; a line that fails (or does not parse) is not merged and the rest of the file still is; a file written
in the last SETTLE_S seconds waits for the next run; the rows go in one O_APPEND write; each file then moves to
merged/ or rejected/ (with a .why). Nothing is deleted. An empty or missing inbox is a quiet no-op. Exit 0, or 1 when
the write failed (the files stay in the inbox).

    python supersede_inbox_merge.py [--dry-run] [--inbox DIR] [--judged FILE] [--candidates FILE] [--mem DIR]
                                    [--settle SECONDS]
"""
import io
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from judged_inbox_merge import _lock, _move, _opt, inbox_files  # noqa: E402  one inbox contract

# Outside ~/.claude, beside the other dream inboxes (judged_inbox_merge.py says why). SUPERSEDE_INBOX overrides.
INBOX = os.environ.get("SUPERSEDE_INBOX") or os.path.join(
    os.path.expanduser("~"), "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "inboxes", "dream-supersede-inbox")
JUDGED = os.environ.get("BRAIN_SUPERSEDE_JUDGED", os.path.join(HERE, "supersede_judged.tsv"))
CANDIDATES = os.environ.get("BRAIN_SUPERSEDE_CANDIDATES", os.path.join(HERE, "supersede_candidates.tsv"))
MEM = os.environ.get("BRAIN_MEM_DIR", os.path.expanduser("~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/memory"))
SETTLE_S = 30.0
VERDICTS = ("stamped", "not_stale", "vague")
HEADER = "slug\tverdict\tolder\twhy\tjudged_at\tmerged_from\n"
_FIELD = re.compile(r"^superseded_by:\s*(.*)$", re.M)


def _tsv_slugs(path):
    """The first column of a TSV with a header row."""
    out = set()
    try:
        with io.open(path, encoding="utf-8", errors="replace") as fh:
            for i, ln in enumerate(fh):
                p = ln.rstrip("\n").split("\t")
                if i and p and p[0]:
                    out.add(p[0])
    except OSError:
        pass
    return out


def stamped_with(mem, older, slug):
    """True when memory `older` has a frontmatter superseded_by naming `slug`."""
    try:
        with io.open(os.path.join(mem, older + ".md"), encoding="utf-8", errors="replace") as fh:
            head = fh.read(256 * 1024)
    except OSError:
        return False
    if not head.startswith("---"):
        return False
    end = head.find("\n---", 3)
    front = head[:end] if end > 0 else head
    return any(slug in m.group(1) for m in _FIELD.finditer(front))


def _clean(s, n):
    return re.sub(r"\s+", " ", s).strip()[:n]


def check_row(obj, cands, mem):
    if not isinstance(obj, dict):
        return None, "not a JSON object"
    slug, verdict, older, why = obj.get("slug"), obj.get("verdict"), obj.get("older") or "", obj.get("why")
    if not isinstance(slug, str) or not slug:
        return None, "no slug"
    slug = slug.strip()
    if slug.endswith(".md"):
        slug = slug[:-3]
    if slug not in cands:
        return None, "%s: not in the current candidate list" % slug
    if not os.path.isfile(os.path.join(mem, slug + ".md")):
        return None, "%s: no such memory" % slug
    errs = []
    if verdict not in VERDICTS:
        errs.append("verdict %r" % (verdict,))
    if not isinstance(why, str) or not why.strip():
        errs.append("empty why")
    if not isinstance(older, str):
        errs.append("older %r" % (older,))
        older = ""
    older = older.strip()
    if older.endswith(".md"):
        older = older[:-3]
    if verdict == "stamped":
        if not older:
            errs.append("stamped names no older memory")
        elif not stamped_with(mem, older, slug):
            errs.append("%s carries no superseded_by naming %s" % (older, slug))
    if errs:
        return None, "%s: %s" % (slug, ", ".join(errs))
    return {"slug": slug, "verdict": verdict, "older": older if verdict == "stamped" else "",
            "why": _clean(why, 300)}, None


def read_file(path, cands, mem):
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
        row, err = check_row(obj, cands, mem)
        if err:
            errors.append("line %d: %s" % (i, err))
            continue
        row["judged_at"] = stamp
        row["merged_from"] = "dream-supersede-inbox/" + os.path.basename(path)
        rows.append(row)
    return rows, errors


def append_rows(judged, rows):
    """One O_APPEND write (the header first when the file is new or empty), after a newline if needed; fsync'd."""
    if not rows:
        return 0
    try:
        size = os.path.getsize(judged)
    except OSError:
        size = 0
    lead = HEADER.encode("utf-8") if not size else b""
    if size:
        with io.open(judged, "rb") as fh:
            fh.seek(-1, 2)
            lead = b"" if fh.read(1) == b"\n" else b"\n"
    body = "".join("\t".join(r[k] for k in ("slug", "verdict", "older", "why", "judged_at", "merged_from")) + "\n"
                   for r in rows)
    payload = memoryview(lead + body.encode("utf-8"))
    fd = os.open(judged, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        while payload:
            payload = payload[os.write(fd, payload):]
        os.fsync(fd)
    finally:
        os.close(fd)
    return len(rows)


def merge(inbox=INBOX, judged=JUDGED, candidates=CANDIDATES, mem=MEM, settle=SETTLE_S, dry_run=False, now=None):
    """Returns (exit code, summary lines)."""
    now = time.time() if now is None else now
    ready, waiting = inbox_files(inbox, now, settle)
    if not ready:
        msg = "supersede_inbox_merge: nothing to merge"
        if waiting:
            msg += " (%d file(s) written in the last %d s left for the next run)" % (len(waiting), settle)
        return 0, [msg]
    cands = _tsv_slugs(candidates)
    per_file = []
    for p in ready:
        try:
            per_file.append((p,) + read_file(p, cands, mem))
        except Exception as e:   # one odd file must not stop every later night's merge
            per_file.append((p, [], ["could not be read: %r" % (e,)]))
    out = []
    with _lock(judged):
        done = _tsv_slugs(judged)
        new, seen, already = [], set(), 0
        for p, rows, errors in per_file:
            for r in rows:
                if r["slug"] in done or r["slug"] in seen:
                    already += 1
                    continue
                seen.add(r["slug"])
                new.append(r)
        if dry_run:
            out.extend(json.dumps(r, ensure_ascii=False) for r in new)
        else:
            try:
                append_rows(judged, new)
            except OSError as e:
                return 1, ["supersede_inbox_merge: could not append to %s (%s); the inbox files stay where they are"
                           % (judged, e)]
    n_err = 0
    for p, rows, errors in per_file:
        n_err += len(errors)
        if dry_run:
            continue
        if errors:
            dst = _move(p, os.path.join(inbox, "rejected"),
                        "%s: %d verdict(s) merged or already merged, %d not merged:\n%s\n"
                        % (os.path.basename(p), len(rows), len(errors), "\n".join(errors)))
            out.append("  rejected %s -> %s: %s" % (os.path.basename(p), os.path.relpath(dst, inbox),
                                                   "; ".join(errors)[:300]))
        else:
            _move(p, os.path.join(inbox, "merged"))
    head = ("supersede_inbox_merge: %d file(s), %d verdict(s) %s, %d already judged, %d not merged%s%s"
            % (len(ready), len(new), "would be appended (dry run)" if dry_run else "appended to " + os.path.basename(judged),
               already, n_err, (", %d file(s) left for the next run" % len(waiting)) if waiting else "",
               "" if cands else "; no candidates found at %s" % candidates))
    return 0, [head] + out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return 0
    rc, lines = merge(inbox=_opt(argv, "--inbox", INBOX), judged=_opt(argv, "--judged", JUDGED),
                      candidates=_opt(argv, "--candidates", CANDIDATES), mem=_opt(argv, "--mem", MEM),
                      settle=float(_opt(argv, "--settle", SETTLE_S)), dry_run="--dry-run" in argv)
    for ln in lines:
        print(ln)
    return rc


if __name__ == "__main__":
    sys.exit(main())
