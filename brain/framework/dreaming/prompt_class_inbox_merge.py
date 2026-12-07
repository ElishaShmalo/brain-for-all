#!/usr/bin/env python3
"""prompt_class_inbox_merge.py - fold the dream's prompt classifications from the class inbox into the prompt ledger.

The REM session classifies prompts (agenda section H) but cannot run apply_prompt_classes.py: on this Mac it runs in
dontAsk mode with Bash limited to `date` and the brain's readers, so from 24 Nov no row of memory/prompts/PROMPTS.jsonl
got a class_model, and a correction the keyword list missed never reached the agenda's mistake section (27 Nov:
the owner's corrections and 18:30). The REM writes its verdicts instead as one or more NEW files
<INBOX>/<name>.jsonl, one JSON object per line, naming the row by the two fields it can copy from the ledger:

    {"ts": "2026-11-26T18:30:12", "session": "85e9a7d1abcd", "class_model": "mistake", "confidence": 0.9,
     "correction_present": true}

class_model is one of prompt_archive.TAXONOMY or "automation"; a line may carry only correction_present (a separate
judgement from the class, apply_prompt_classes.py's contract 4.1). session may be left out when ts alone names one
row. A line must name one row (several rows with the same ts are accepted only when they hold the same text in the same
part); it becomes a sidecar line keyed by the text hash apply_prompt_classes.py uses, scoped to that row's part (heads
or refires). apply_prompt_classes.py joins by text, so the verdict also covers any other row with the same text in the
same part, as it always has. Lines for the same text and part are combined field by field, files oldest first, so a
later value wins; the .why says which line it overrode. Only the class, confidence and correction judgement travel:
origin, sha1 and any text in a verdict are dropped, so the REM cannot turn a machine prompt into an owner one.
apply_prompt_classes.py then rewrites the ledger once, with its tail-race guard, and build_prompt_views.py refreshes
the views.

Filing: a file written in the last SETTLE_S seconds is left for the next run, and so is a file that would take the run
past MAX_LINES lines once one file has been read (a single file over MAX_FILE_LINES is refused whole). Each settled
file moves to merged/ (one line or more applied) or rejected/ (none), beside a <name>.why saying what happened to each
line; the archived copy keeps only values that passed the checks, never prompt text. If apply_prompt_classes.py fails
the files stay in the inbox for the next run and the exit code is 1.

    python prompt_class_inbox_merge.py [--dry-run] [--inbox DIR] [--settle SECONDS]

Off switch: a line "prompt class inbox merge | off | <why>" in DREAM_STEPS_OFF.txt (run_dream.py reads it).
Test seams: PROMPT_ARCHIVE_DIR (the ledger, read by prompt_archive) and PROMPT_CLASS_INBOX.
"""
import io, json, os, re, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import prompt_archive as pa  # noqa: E402
from apply_prompt_classes import _key  # noqa: E402

INBOX = os.environ.get("PROMPT_CLASS_INBOX") or os.path.join(os.path.expanduser("~"), "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "inboxes", "dream-class-inbox")
SETTLE_S = 30.0
MAX_LINES = 400          # per run, over whole files; the agenda asks for up to 120 rows a night (owner 2026-12-07)
MAX_FILE_LINES = 2000    # one file over this is refused whole
CLASSES = list(pa.TAXONOMY) + ["automation"]
TS_RX = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")
SES_RX = re.compile(r"^[0-9A-Za-z-]{1,64}$")
FIELDS = ("class_model", "confidence", "correction_present")
TIMEOUT_S = 300


def _opt(argv, name, default=None):
    if name in argv:
        i = argv.index(name)
        if i + 1 < len(argv):
            return argv[i + 1]
    return default


def inbox_files(inbox, now, settle):
    """(ready, waiting, links): settled regular *.jsonl files oldest first, fresh ones, and symlinks (never read)."""
    ready, waiting, links = [], [], []
    try:
        names = os.listdir(inbox)
    except OSError:
        return ready, waiting, links
    for n in names:
        p = os.path.join(inbox, n)
        if not n.endswith(".jsonl"):
            continue
        if os.path.islink(p):
            links.append(p)
            continue
        if not os.path.isfile(p):
            continue
        mt = os.path.getmtime(p)
        (waiting if now - mt < settle else ready).append((mt, n, p))
    return [p for _, _, p in sorted(ready)], [p for _, _, p in sorted(waiting)], sorted(links)


def load_ledger():
    """{(ts, session): [rows]} and {ts: [rows]} over the parseable ledger rows."""
    by_pair, by_ts = {}, {}
    if not os.path.exists(pa.LEDGER):
        return None, None
    for ln in io.open(pa.LEDGER, encoding="utf-8", errors="replace").read().split("\n"):
        if not ln.strip():
            continue
        try:
            r = json.loads(ln)
        except Exception:
            continue
        if not isinstance(r, dict):
            continue
        ts, ses = r.get("ts"), r.get("session")
        if isinstance(ts, str) and isinstance(ses, str):
            by_ts.setdefault(ts, []).append(r)
            by_pair.setdefault((ts, ses), []).append(r)
    return by_pair, by_ts


def check_line(v, by_pair, by_ts):
    """(target, fields, kept, None) or (None, None, kept, reason). target = (sha1, scope); kept holds only values
    that passed, for the archive."""
    if not isinstance(v, dict):
        return None, None, None, "not a JSON object"
    kept = {}
    ts, ses = v.get("ts"), v.get("session")
    if not isinstance(ts, str) or not TS_RX.match(ts):
        return None, None, kept, "no ts of the form YYYY-MM-DDTHH:MM:SS"
    kept["ts"] = ts
    if ses is not None:
        if not isinstance(ses, str) or not SES_RX.match(ses):
            return None, None, kept, "session is not a session id"
        kept["session"] = ses
    fields = {}
    cls = v.get("class_model")
    if cls is not None:
        if cls not in CLASSES:
            return None, None, kept, "class_model is not one of the classes"
        fields["class_model"] = cls
        conf = v.get("confidence")
        if conf is not None:
            if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not 0 <= conf <= 1:
                return None, None, kept, "confidence is not a number from 0 to 1"
            fields["confidence"] = conf
    cor = v.get("correction_present")
    if cor is not None:
        if not isinstance(cor, bool):
            return None, None, kept, "correction_present is not true or false"
        fields["correction_present"] = cor
    if "class_model" not in fields and "correction_present" not in fields:
        return None, None, kept, "neither class_model nor correction_present"
    kept.update(fields)
    rows = by_pair.get((ts, ses), []) if ses is not None else by_ts.get(ts, [])
    if not rows:
        return None, None, kept, "no ledger row with this ts%s" % (" and session" if ses is not None else "")
    targets = {(_key(r.get("text", "")), "refires" if r.get("repeat_of") else "heads") for r in rows}
    if len(targets) > 1:
        return None, None, kept, "%d ledger rows with different texts match; give the session too" % len(rows)
    return targets.pop(), fields, kept, None


def read_file(path, by_pair, by_ts):
    """[[line no, target, fields, kept, reason]]; a line that throws is refused, never the whole run."""
    out = []
    raw = io.open(path, encoding="utf-8", errors="replace").read()
    lines = [(i, ln) for i, ln in enumerate(raw.split("\n"), 1) if ln.strip()]
    if len(lines) > MAX_FILE_LINES:
        return [[0, None, None, None, "the file has %d lines, over the limit of %d; refused whole" % (len(lines), MAX_FILE_LINES)]]
    for i, ln in lines:
        try:
            v = json.loads(ln)
        except ValueError:
            out.append([i, None, None, None, "not JSON"])
            continue
        try:
            t, f, kept, why = check_line(v, by_pair, by_ts)
        except Exception as e:
            t, f, kept, why = None, None, None, "the line could not be checked (%s)" % type(e).__name__
        out.append([i, t, f, kept, why])
    return out


def combine(per_file):
    """{target: fields} over every accepted line, files oldest first and lines in order; a later value of a field
    overrides an earlier one, and the earlier line's reason says so."""
    acc, origin = {}, {}
    for p, res in per_file:
        for item in res:
            n, t, f = item[0], item[1], item[2]
            if not t:
                continue
            cur = acc.setdefault(t, {})
            if "class_model" in f and "confidence" not in f:
                cur.pop("confidence", None)      # a confidence belongs to the class it came with
            for k in FIELDS:
                if k in f:
                    if k in cur and cur[k] != f[k]:
                        prev = origin[(t, k)]
                        prev[4] = (prev[4] + "; " if prev[4] else "") + "%s overridden by %s line %d" % (
                            k, os.path.basename(p), n)
                    cur[k] = f[k]
                    origin[(t, k)] = item
    return acc


def _free_name(d, name):
    dest = os.path.join(d, name)
    if not os.path.exists(dest):
        return dest
    stem = name[:-len(".jsonl")]
    for i in range(1, 10000):
        dest = os.path.join(d, "%s.%s.%d.jsonl" % (stem, time.strftime("%Y%m%d_%H%M%S"), i))
        if not os.path.exists(dest):
            return dest
    raise OSError("no free name for %s in %s" % (name, d))


def _file_away(path, sub, results, note):
    d = os.path.join(os.path.dirname(path), sub)
    os.makedirs(d, exist_ok=True)
    dest = _free_name(d, os.path.basename(path))
    with io.open(dest, "w", encoding="utf-8") as f:   # only values that passed the checks, never prompt text
        for item in results:
            if item[3]:
                f.write(json.dumps(item[3], ensure_ascii=False) + "\n")
    lines = ["%s: %s at %s" % (os.path.basename(dest), note, time.strftime("%Y-%m-%d %H:%M:%S"))]
    for n, t, _, _, why in results:
        lines.append("  line %d: %s" % (n, ("applied" + ("; " + why if why else "")) if t else "refused: " + why))
    with io.open(dest + ".why", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.remove(path)
    return dest


def run(argv):
    dry = "--dry-run" in argv
    inbox = _opt(argv, "--inbox", INBOX)
    settle = float(_opt(argv, "--settle", SETTLE_S))
    ready, waiting, links = inbox_files(inbox, time.time(), settle)
    if waiting:
        print("left for the next run (written in the last %ds): %s" % (settle, ", ".join(os.path.basename(p) for p in waiting)))
    if links:
        print("symlinks in the inbox are never read; remove them: %s" % ", ".join(os.path.basename(p) for p in links))
    if not ready:
        print("class inbox: nothing to merge (%s)" % inbox)
        return 0
    by_pair, by_ts = load_ledger()
    if by_pair is None:
        print("no ledger at %s; files left in the inbox" % pa.LEDGER)
        return 1
    per_file, used, held = [], 0, False
    for p in ready:
        try:
            res = read_file(p, by_pair, by_ts)
        except Exception as e:   # unreadable: filed as rejected, so it cannot stop later runs
            res = [[0, None, None, None, "the file could not be read (%s)" % type(e).__name__]]
        if held or (per_file and used + len(res) > MAX_LINES):
            # once one file waits, every newer one waits too, so an older verdict never lands after a newer one
            held = True
            print("left for the next run (this run's %d lines are spent): %s" % (MAX_LINES, os.path.basename(p)))
            continue
        used += len(res)
        per_file.append((p, res))
    acc = combine(per_file)
    sidecar = []
    for (sha1, scope), fields in acc.items():
        s = {"sha1": sha1, "scope": scope}
        s.update(fields)
        if "confidence" in s and "class_model" not in s:
            del s["confidence"]
        sidecar.append(s)
    for p, res in per_file:
        ok = sum(1 for item in res if item[1])
        print("%s: %d line(s) to apply, %d refused" % (os.path.basename(p), ok, len(res) - ok))
        for n, t, _, _, why in res:
            if not t:
                print("  line %d refused: %s" % (n, why))
            elif why:
                print("  line %d: %s" % (n, why))
    if dry:
        print("dry run: nothing written (%d row text(s) would be labelled)" % len(sidecar))
        return 0
    if sidecar:
        fd, tmp = tempfile.mkstemp(prefix="class_sidecar_", suffix=".jsonl")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                for s in sidecar:
                    f.write(json.dumps(s) + "\n")
            r = subprocess.run([sys.executable, "-s", os.path.join(HERE, "apply_prompt_classes.py"), tmp],
                               capture_output=True, text=True, timeout=TIMEOUT_S)
        except subprocess.TimeoutExpired:
            print("apply_prompt_classes.py timed out after %ds; files left in the inbox" % TIMEOUT_S)
            return 1
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
        sys.stdout.write(r.stdout)
        if r.returncode != 0 or "merged " not in r.stdout:
            sys.stdout.write(r.stderr[-2000:])
            print("apply_prompt_classes.py failed (rc %s); files left in the inbox" % r.returncode)
            return 1
    for p, res in per_file:
        ok = sum(1 for item in res if item[1])
        dest = _file_away(p, "merged" if ok else "rejected", res,
                          "%d of %d lines applied" % (ok, len(res)) if ok else "no line applied")
        print("filed %s" % dest)
    if sidecar:
        r = subprocess.run([sys.executable, "-s", os.path.join(HERE, "build_prompt_views.py")],
                           capture_output=True, text=True, timeout=TIMEOUT_S)
        print("build_prompt_views.py rc %s %s" % (r.returncode, (r.stdout.strip().splitlines() or [""])[-1][:200]))
    return 0


if __name__ == "__main__":
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print(__doc__)
        sys.exit(0)
    sys.exit(run(sys.argv[1:]))
