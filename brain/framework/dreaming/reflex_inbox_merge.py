#!/usr/bin/env python3
"""reflex_inbox_merge.py - append the dream's new reflexes from the reflex inbox to instincts_learned.json.

The REM session cannot write instincts_learned.json: on Claude Code 2.1.332 a dontAsk session is refused every Write
under ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/ whatever the allow rules say (probed 26 Nov 2026), so no reflex was added after 25 Nov. It
writes one NEW file per reflex instead, <INBOX>/<id>.jsonl, holding one JSON object: the reflex fields (id, mode,
validity, trigger, gut, sting, source) plus its controls, `fire` (inputs the trigger must match) and `silent` (inputs
it must not match), at least one of each. A control is in the form the priming hook (instinct_prime.py) matches: a
prompt sentence, or a tool_input given as a JSON object (it is turned into json.dumps(obj, ensure_ascii=False), as the
hook does) or as that string. This step, run in the dream's tail before "instincts selftest" and the compile, checks
each file and appends the good ones.

Checks on each entry (a failure rejects that entry only):
  - the file parses as one JSON object (one line, or pretty-printed); a half-written file does not parse;
  - id matches ^[a-z0-9_]{3,80}$, does not start with example_ (the prompt's example), and is not a seed id of
    instincts.py (a learned id equal to a seed id never fires);
  - mode is fire or carry (default fire), validity high or low (default high); trigger, gut, sting and source are
    non-empty strings under size caps; the trigger holds no tab, newline or CR (the compile would rewrite them);
  - only the seven reflex fields are stored, in the file's key order; fire, silent and anything else are left out
    (the inbox file, kept in merged/, holds the controls);
  - re.compile(trigger, re.I) succeeds, every fire control matches (re.search), no silent control does, and the
    trigger matches neither "" nor any of HARMLESS; a string control that parses as a JSON object is matched as the
    hook would see that tool_input (json.dumps), never in its own spacing;
  - the trigger's cost on long texts, the hook's way (findall on up to MATCH_CAP characters): each fire control with
    a long run of word characters or spaces put inside it, each fire control repeated to the cap, a 16 KB Write
    of prose, and each fire control with one of its own characters repeated in place (so a nested quantifier over
    digits, dashes, dots or slashes meets its run where it matches) must each take under COST_MAX_S; when
    instinct_cost.py sits beside instincts.py its check() and check_built() (the compile's TRIGGER COST report)
    must not flag the trigger either. All of this runs in a child
    process with a timeout, so a trigger that backtracks without end is rejected rather than hanging the dream, and
    a quadratic one is rejected rather than costing every long tool call of every session seconds;
  - gut and sting carry no dollar oracle (\\$\\s*\\d): instincts.py checks that only in emit_tsv/emit_md, which
    --parse-only never reaches.
An id already in the learned file: when the file's seven fields equal the stored entry's it goes to merged/ as
"already there" (a re-run after a crash between the replace and the filing lands here); when they differ it goes to
rejected/ ("id taken"), where the REM is told to look. This step only adds reflexes, it never changes or removes one
(a change to an existing reflex is made by hand). Two inbox files with the same id in one run: the first in order
(oldest mtime, then name) is taken, the other is filed the same way against it.

At most MAX_NEW (5) reflexes are appended a run and at most MAX_CHECK (20) files have their regex checked; files past
either cap stay in the inbox untouched for the next run. Rejected and already-there files do not count toward
MAX_NEW.

The whole-file gate. The live file's bytes and sha256 are read once. The candidate is those bytes, cut before the
final "]", with the new objects spliced in (json.dumps indent=1, ensure_ascii=False, the format the file is in), so
every existing entry stays byte-for-byte the same and in its order; it must load with its first entries equal to the
old list. It is written to a temporary file beside the live one and checked with `instincts.py --parse-only`
(INSTINCTS_LEARNED_PATH = the candidate, INSTINCTS_OFF_PATH = nowhere, so instincts_off.txt cannot blur the count),
against the same run on the old bytes: rc 0, the reflex count up by exactly the number added, 0 malformed, and the
shadowed count unchanged. When the old file itself fails that run nothing is merged and the files stay (exit 1); when
only the candidate fails, the new entries are rejected with the gate's output in their .why (exit 1), so one bad
batch cannot block every later night. The old file is copied to <learned dir>/instincts_learned.backups/<stamp>.json
(the newest BACKUP_KEEP kept); the sha is read again just before os.replace, and if it changed (an awake session
edited the file) nothing is replaced and every file stays in the inbox (exit 1).

Filing: a file written in the last SETTLE_S seconds is left for the next run. Each settled file moves to merged/
(appended, or already there) or rejected/, with a <file>.why beside it. Nothing is deleted. An empty or missing inbox
is a quiet no-op. Exit 0, or 1 when the write failed or was refused.

    python reflex_inbox_merge.py [--dry-run] [--inbox DIR] [--learned FILE] [--settle SECONDS]

REFLEX_INBOX overrides the inbox, REFLEX_MERGE_INSTINCTS the instincts.py the gate runs (tests).
"""
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
# Outside ~/.claude on purpose, like the judge's inbox (judged_inbox_merge.py): a dontAsk session was allowed
# Edit/Write(//<inbox>/*.jsonl) there and refused a Write to merged/ under it. REFLEX_INBOX overrides.
INBOX = os.environ.get("REFLEX_INBOX") or os.path.join(os.path.expanduser("~"), "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "inboxes", "dream-reflex-inbox")
LEARNED = os.path.join(HERE, "instincts_learned.json")
INSTINCTS_PY = os.environ.get("REFLEX_MERGE_INSTINCTS") or os.path.join(HERE, "instincts.py")
SETTLE_S = 30.0
MAX_NEW = 5
BACKUP_KEEP = 10
MAX_CHECK = 20
CHECK_TIMEOUT_S = 40   # the controls, the cost probes and instinct_cost's check of one trigger (about 1-3 s when fine)
GATE_TIMEOUT_S = 120
MATCH_CAP = 16384      # instinct_prime.MATCH_CAP: the hook runs findall on at most this much text
COST_MAX_S = 0.25      # one probe at the cap; the live triggers take well under 0.05 s on the 16 KB Write
COST_BUILT_S = 15      # instinct_cost.check_built's own deadline for one trigger
PUMP_LEN = 48          # a pumped character is repeated this many times, then a terminator follows
PUMP_IDX = 64          # indices pumped per fire control: all of a short one, evenly spread on a long one
PUMP_MAX_LEN = 4000    # longer fire controls are not pumped (the probes above still run on them)
PUMP_BUDGET_S = 10.0   # the pumped probes stop here; one that never returns is still cut by the child's timeout

FIELDS = ("id", "mode", "validity", "trigger", "gut", "sting", "source")
CAPS = {"trigger": 8000, "gut": 2000, "sting": 2000, "source": 200}   # live maxima 26 Nov: 6558, 1174, 502, 68
MAX_CONTROLS, MAX_CONTROL_LEN = 20, 20000
ID_RX = re.compile(r"^[a-z0-9_]{3,80}$")
DOLLAR_ORACLE = re.compile(r"\$\s*\d")   # instincts._DOLLAR_ORACLE
# Inputs no reflex may fire on. None of the 50 live reflexes (seeds and learned, instincts_off.txt ignored) matches
# any of them (26 Nov). The second group (audit, 26 Nov) holds the shapes of every Write and Edit and plain sentences
# made of common words, so a trigger such as "content": " or \b(and|of|to)\b, which fires on nearly every call, fails.
HARMLESS = ["", json.dumps({"command": "ls -la"}), json.dumps({"command": "git status"}),
            json.dumps({"command": "date"}), json.dumps({"file_path": "/tmp/notes.txt"}),
            json.dumps({"file_path": "/tmp/notes.txt", "offset": 1, "limit": 40}),
            json.dumps({"pattern": "TODO", "path": "."}), "What time is it?", "Please list the files in this folder.",
            json.dumps({"file_path": "/Users/someone/project/notes.md", "content": "Meeting notes\n\nWe agreed to meet "
                        "again on Monday and to send you the draft before then."}),
            json.dumps({"file_path": "/Users/someone/project/app.py", "old_string": "x = 1", "new_string": "x = 2"}),
            json.dumps({"command": "python3 app.py --help"}), json.dumps({"command": "cd /Users/someone/project && make"}),
            json.dumps({"pattern": "**/*.py"}), "Can you look at the test output and tell me what you think of it?",
            "Let's move on to the next part of the plan and see how it goes.",
            "I read the chapter and wrote my notes; we can talk about it tomorrow."]
NOWHERE = os.path.join(tempfile.gettempdir(), "reflex_inbox_merge.nonexistent")
_BEFORE_REPLACE = None   # test seam: called just before the sha re-check


def _opt(argv, name, default=None):
    if name in argv:
        i = argv.index(name)
        if i + 1 < len(argv):
            return argv[i + 1]
    return default


def inbox_files(inbox, now, settle):
    """(ready, waiting): the inbox's regular *.jsonl files, ready ones oldest first; waiting were written within
    `settle` s."""
    ready, waiting = [], []
    try:
        names = os.listdir(inbox)
    except OSError:
        return [], []
    for n in names:
        p = os.path.join(inbox, n)
        if n.startswith(".") or not n.endswith(".jsonl") or not os.path.isfile(p) or os.path.islink(p):
            continue
        try:
            mt = os.path.getmtime(p)
        except OSError:
            continue
        (waiting if now - mt < settle else ready).append((mt, n, p))
    return [p for _, _, p in sorted(ready)], [p for _, _, p in sorted(waiting)]


def _control(c):
    """The text the hook would match: a tool_input object as json.dumps(obj, ensure_ascii=False); a string that parses
    as a JSON object is that tool_input written by hand, so it is re-dumped the same way (the hook never sees
    '{"command":"x"}', only '{"command": "x"}'); any other string is a prompt sentence, as written."""
    if isinstance(c, str) and c.lstrip().startswith("{"):
        try:
            obj = json.loads(c)
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            c = obj
    if isinstance(c, dict):
        return json.dumps(c, ensure_ascii=False)
    return c if isinstance(c, str) else None


def _stored(e):
    """The seven reflex fields as instincts.py reads them (mode and validity defaulted), for an equality test."""
    if not isinstance(e, dict):
        return None
    return (e.get("id"), e.get("mode", "fire"), e.get("validity", "high"), e.get("trigger"), e.get("gut"),
            e.get("sting", ""), e.get("source", ""))


def check_fields(obj):
    """(entry, controls, notes, error): the stored entry and its controls, or why it cannot be merged. No regex here."""
    if not isinstance(obj, dict):
        return None, None, [], "not a JSON object"
    rid = obj.get("id")
    if not isinstance(rid, str) or not ID_RX.fullmatch(rid):
        return None, None, [], "id %r does not match ^[a-z0-9_]{3,80}$" % (rid,)
    errs = []
    if rid.startswith("example_"):
        errs.append("an example id (the prompt's example is not a reflex to file)")
    mode = obj.get("mode", "fire")
    if mode not in ("fire", "carry"):
        errs.append("mode %r (fire or carry)" % (mode,))
    validity = obj.get("validity", "high")
    if validity not in ("high", "low"):
        errs.append("validity %r (high or low)" % (validity,))
    for k in ("trigger", "gut", "sting", "source"):
        v = obj.get(k)
        if not isinstance(v, str) or not v.strip():
            errs.append("%s empty or not a string" % k)
        elif len(v) > CAPS[k]:
            errs.append("%s is %d characters (cap %d)" % (k, len(v), CAPS[k]))
    trig = obj.get("trigger")
    if isinstance(trig, str) and any(ch in trig for ch in "\t\n\r"):
        errs.append("trigger holds a literal tab, newline or CR (write \\t or \\n)")
    for k in ("gut", "sting"):
        if isinstance(obj.get(k), str) and DOLLAR_ORACLE.search(obj[k]):
            errs.append("%s holds a dollar oracle (\\$\\s*\\d), which the compile refuses" % k)
    controls = {}
    for k in ("fire", "silent"):
        v = obj.get(k)
        cs = [_control(c) for c in v] if isinstance(v, list) else []
        if not cs:
            errs.append("no %s controls (a non-empty list is required)" % k)
        elif len(cs) > MAX_CONTROLS:
            errs.append("%d %s controls (cap %d)" % (len(cs), k, MAX_CONTROLS))
        elif any(c is None or not c or len(c) > MAX_CONTROL_LEN for c in cs):
            errs.append("a %s control is empty, too long or not a string/object" % k)
        controls[k] = cs
    if errs:
        return None, None, [], "%s: %s" % (rid, "; ".join(errs))
    entry = {"id": rid, "mode": mode, "validity": validity}
    for k in ("trigger", "gut", "sting", "source"):
        entry[k] = obj[k]
    extra = sorted(k for k in obj if k not in FIELDS and k not in ("fire", "silent"))
    notes = ["not stored: %s" % ", ".join(extra)] if extra else []
    return entry, controls, notes, None


def _regex_child(payload):
    """In the child: compile the trigger and run the controls. Returns a list of problems (empty when good)."""
    try:
        rx = re.compile(payload["trigger"], re.I)
    except re.error as e:
        return ["trigger does not compile: %s" % e]
    out = []
    for c in payload["fire"]:
        if not rx.search(c):
            out.append("fire control does not match: %s" % c[:160])
    for c in payload["silent"]:
        if rx.search(c):
            out.append("silent control matches: %s" % c[:160])
    for h in HARMLESS:
        if rx.search(h):
            out.append("trigger matches the harmless input %s" % (json.dumps(h) if h else '""'))
    if out:
        return out
    return _cost_child(rx, payload["trigger"], payload["fire"], payload.get("cost_dir"))


def _cost_probes(fire):
    """Long texts the hook may meet near this trigger's territory, each at most MATCH_CAP characters."""
    runs = ("a" * 48 + "!", " " * 48 + "!", "a " * 24 + "!", "a" * 48 + '\\"')
    for c in fire:
        for pos in sorted({max(len(c) - 2, 0), len(c) // 2}):
            for run in runs:
                yield c[:pos] + run + c[pos:]
        yield ((c + " ") * (MATCH_CAP // (len(c) + 1) + 1))[:MATCH_CAP]
    yield json.dumps({"file_path": "/tmp/notes.md", "content": "We check the logs again after each run, and the "
                      "notes go in the folder.\n" * 300}, ensure_ascii=False)[:MATCH_CAP]


def _pump_probes(fire):
    """Each fire control with its own character c[i] repeated PUMP_LEN times at index i, then a terminator. Whatever
    class a nested quantifier repeats (digits, dashes, dots, slashes), the run lands where the control matches it,
    and the terminator makes the rest fail, which is where such a trigger backtracks without end. The runs above
    cover only letters and spaces at two fixed points (audit2, 26 Nov: (?:-+\\s?)+> and (?:/+\\w?)+\\.lock passed
    them and took over 20 s on a 50-character command)."""
    seen = set()
    for c in fire:
        if len(c) > PUMP_MAX_LEN:
            continue
        step = max(1, len(c) // PUMP_IDX)
        for i in range(0, len(c), step):
            if i and c[i] == c[i - 1]:
                continue   # the same run as the index before
            for term in ("!", '"'):
                if term == c[i]:
                    continue
                text = c[:i + 1] + c[i] * PUMP_LEN + term + c[i + 1:]
                if text not in seen:
                    seen.add(text)
                    yield text


def _cost_child(rx, trigger, fire, cost_dir):
    """In the child: the trigger's time on long texts, the hook's way (findall). A list of problems, empty when good."""
    def secs(text):
        t0 = time.perf_counter()
        rx.findall(text)
        return time.perf_counter() - t0

    def slow(text):
        dt = secs(text)
        if dt > COST_MAX_S:
            dt = min(dt, secs(text), secs(text))   # best of three: one stall on a loaded machine is not the trigger
        return dt if dt > COST_MAX_S else None

    for text in _cost_probes(fire):
        dt = slow(text)
        if dt:
            return ["trigger takes %.2f s on a %d-character text (cap %.2f s); the hook pays that on every such tool "
                    "call - bound its .* spans, start it at \\A or anchor it on a required word" % (dt, len(text),
                                                                                                COST_MAX_S)]
    t_pump = time.monotonic()
    for text in _pump_probes(fire):
        if time.monotonic() - t_pump > PUMP_BUDGET_S:
            break
        dt = slow(text)
        if dt:
            return ["trigger takes %.2f s on a %d-character text with a run of one character in it (cap %.2f s): a "
                    "nested quantifier such as (?:-+\\s?)+ backtracks without end when the text then fails - "
                    "repeat one class once, (?:-|\\s)+, or bound the inner one" % (dt, len(text), COST_MAX_S)]
    if not cost_dir:
        return []
    try:
        sys.path.insert(0, cost_dir)
        import instinct_cost
    except Exception:
        return []   # not installed beside instincts.py: the probes above are the check
    try:
        flagged, _total, _n = instinct_cost.check(triggers=[("new", trigger)])
        if not flagged:
            flagged = instinct_cost.check_built([("new", trigger)], deadline=time.monotonic() + COST_BUILT_S)[0]
    except Exception as e:
        return ["instinct_cost.py could not time the trigger: %r" % (e,)]
    if flagged:
        return ["instinct_cost.py flags the trigger as slow on a long tool call: %s" % (flagged[0][1:],)]
    return []


def check_regex(trigger, controls, timeout=CHECK_TIMEOUT_S, cost_dir=None):
    """Problems with the trigger against its controls, HARMLESS and the cost probes, run in a child under a timeout.
    cost_dir: the folder of the instincts.py the gate runs, where instinct_cost.py is looked for."""
    payload = json.dumps({"trigger": trigger, "fire": controls["fire"], "silent": controls["silent"],
                          "cost_dir": cost_dir})
    try:
        r = subprocess.run([sys.executable, "-s", os.path.abspath(__file__), "--regex-child"], input=payload,
                           capture_output=True, text=True, timeout=timeout,
                           env=dict(os.environ, PYTHONUTF8="1"))
    except subprocess.TimeoutExpired:
        return ["the trigger took over %d s on its controls and the long probes (runaway backtracking?)" % timeout]
    try:
        return json.loads(r.stdout)
    except ValueError:
        return ["the regex check failed (rc %s): %s" % (r.returncode, (r.stderr or r.stdout)[-200:])]


def read_inbox_file(path):
    """(object, error): the one JSON value an inbox file holds, or why it cannot be read."""
    try:
        with io.open(path, encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as e:
        return None, "unreadable: %s" % e
    try:
        obj = json.loads(text)
    except ValueError as e:
        return None, "does not parse as one JSON object (half-written?): %s" % e
    try:
        json.dumps(obj, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        return None, "holds a lone surrogate escape (such as \\ud800) that cannot be written as UTF-8"
    return obj, None


def _gate(instincts_py, learned_path, timeout=GATE_TIMEOUT_S):
    """(ok, count, shadowed, output, ran) of instincts.py --parse-only on learned_path; ran is False when the check
    itself could not run (timeout, no interpreter), which says nothing about the file."""
    env = dict(os.environ, INSTINCTS_LEARNED_PATH=learned_path, INSTINCTS_OFF_PATH=NOWHERE, PYTHONUTF8="1")
    try:
        r = subprocess.run([sys.executable, "-s", instincts_py, "--parse-only"], capture_output=True, text=True,
                           timeout=timeout, env=env, cwd=os.path.dirname(os.path.abspath(instincts_py)))
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, None, None, "parse-only did not run: %r" % (e,), False
    out = (r.stdout + r.stderr).strip()
    m = re.search(r"parse-only: (\d+) reflexes \((\d+) shadowed by a seed id, (\d+) malformed\)", r.stdout)
    if r.returncode != 0 or not m or m.group(3) != "0":
        return False, None, None, "rc %s: %s" % (r.returncode, out[-400:]), True
    return True, int(m.group(1)), int(m.group(2)), out[-400:], True


def seed_ids(instincts_py, timeout=GATE_TIMEOUT_S):
    """The seed ids of instincts.py, before instincts_off.txt (a switched-off seed id still shadows a learned one)."""
    code = ("import json, sys; sys.path.insert(0, sys.argv[1]); import instincts; "
            "print(json.dumps([i['id'] for i in instincts.INSTINCTS]))")
    env = dict(os.environ, INSTINCTS_LEARNED_PATH=NOWHERE, INSTINCTS_OFF_PATH=NOWHERE, PYTHONUTF8="1",
               PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, "-s", "-c", code, os.path.dirname(os.path.abspath(instincts_py))],
                       capture_output=True, text=True, timeout=timeout, env=env)
    if r.returncode:
        raise RuntimeError("could not read the seed ids: %s" % (r.stderr or r.stdout)[-300:])
    return set(json.loads(r.stdout))


def splice(old, entries):
    """The candidate bytes: `old` with `entries` appended inside its final ], every old byte kept."""
    end = old.rstrip()
    if not end.endswith(b"]"):
        raise ValueError("the learned file does not end in ]")
    head, tail = end[:-1].rstrip(), old[len(end):]
    if not head.endswith(b"}"):
        raise ValueError("the learned file's last entry does not end in }")
    inner = json.dumps(entries, indent=1, ensure_ascii=False)
    inner = inner[inner.index("\n") + 1:inner.rindex("\n")]   # the list's elements, each line led by one space
    cand = head + b",\n" + inner.encode("utf-8") + b"\n]" + (tail or b"\n")
    if not cand.startswith(head):
        raise ValueError("splice changed the old bytes")
    return cand


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _read_bytes(path):
    try:
        with io.open(path, "rb") as fh:
            return fh.read()
    except FileNotFoundError:
        return None


def _backup(learned, old, keep=BACKUP_KEEP):
    d = os.path.join(os.path.dirname(os.path.abspath(learned)), "instincts_learned.backups")
    os.makedirs(d, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    dst = os.path.join(d, stamp + ".json")
    k = 1
    while os.path.exists(dst):
        dst = os.path.join(d, "%s.%d.json" % (stamp, k))
        k += 1
    tmp = dst + ".tmp"
    with io.open(tmp, "wb") as fh:
        fh.write(old)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, dst)
    names = sorted((n for n in os.listdir(d) if re.fullmatch(r"\d{8}_\d{6}(\.\d+)?\.json", n)),
                   key=lambda n: os.path.getmtime(os.path.join(d, n)))
    for n in names[:-keep] if keep > 0 else []:
        p = os.path.join(d, n)
        if os.path.abspath(p) != os.path.abspath(dst):
            os.remove(p)   # only our own old backups, beyond the newest `keep`
    return dst


def _move(path, folder, note):
    os.makedirs(folder, exist_ok=True)
    base = os.path.basename(path)
    dst = os.path.join(folder, base)
    k = 1
    while os.path.exists(dst) or os.path.exists(dst + ".why"):
        dst = os.path.join(folder, "%s.%d" % (base, k))
        k += 1
    tmp = dst + ".why.tmp"
    with io.open(tmp, "w", encoding="utf-8", errors="backslashreplace") as fh:
        fh.write(note.rstrip("\n") + "\n")
    os.replace(tmp, dst + ".why")
    os.replace(path, dst)
    return dst


def merge(inbox=INBOX, learned=LEARNED, settle=SETTLE_S, dry_run=False, now=None, instincts_py=INSTINCTS_PY,
          max_new=MAX_NEW):
    """Returns (exit code, summary lines)."""
    now = time.time() if now is None else now
    ready, waiting = inbox_files(inbox, now, settle)
    if not ready:
        msg = "reflex_inbox_merge: nothing to merge"
        if waiting:
            msg += " (%d file(s) written in the last %d s left for the next run)" % (len(waiting), settle)
        return 0, [msg]
    old = _read_bytes(learned)
    if old is None:
        return 1, ["reflex_inbox_merge: %s does not exist; nothing merged, the files stay in the inbox" % learned]
    sha0 = _sha(old)
    try:
        old_rows = json.loads(old)
        if not isinstance(old_rows, list) or not old_rows:
            raise ValueError("not a non-empty list")
    except ValueError as e:
        return 1, ["reflex_inbox_merge: %s does not load (%s); nothing merged, the files stay in the inbox" % (learned, e)]
    have = {e.get("id"): _stored(e) for e in old_rows if isinstance(e, dict)}
    try:
        seeds = seed_ids(instincts_py)
    except Exception as e:
        return 1, ["reflex_inbox_merge: %s; nothing merged, the files stay in the inbox" % e]
    cost_dir = os.path.dirname(os.path.abspath(instincts_py))

    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    accepted, filed, held = [], [], []   # accepted: (path, entry, why); filed: (path, folder, why)
    taken, checked = {}, 0
    for p in ready:
        if len(accepted) >= max_new or checked >= MAX_CHECK:
            held.append(p)
            continue
        try:
            obj, err = read_inbox_file(p)
            rid = obj.get("id") if err is None and isinstance(obj, dict) else None
            if isinstance(rid, str) and ID_RX.fullmatch(rid) and (rid in have or rid in taken):
                where = "the learned file" if rid in have else "another inbox file of this run"
                if _stored(obj) == (have.get(rid) or taken.get(rid)):
                    filed.append((p, "merged", "%s: already there, the same reflex (%s); not changed" % (rid, where)))
                else:
                    filed.append((p, "rejected", "%s: id taken by a different reflex in %s; this step only adds "
                                  "reflexes - file it under a new id" % (rid, where)))
                continue
            if err is None:
                entry, controls, notes, err = check_fields(obj)
            if err is None and entry["id"] in seeds:
                err = "%s: a seed id of instincts.py (a learned id equal to a seed id is shadowed and never fires)" % entry["id"]
            if err is None:
                checked += 1
                probs = check_regex(entry["trigger"], controls, cost_dir=cost_dir)
                if probs:
                    err = "%s: %s" % (entry["id"], "; ".join(probs))
        except Exception as e:   # one odd file must not stop every later night's merge
            err = "could not be checked: %r" % (e,)
        if err:
            filed.append((p, "rejected", err))
            continue
        taken[entry["id"]] = _stored(entry)
        why = "%s: appended to %s at %s; controls passed: %d fire, %d silent, %d harmless%s" % (
            entry["id"], os.path.basename(learned), stamp, len(controls["fire"]), len(controls["silent"]),
            len(HARMLESS), ("; " + "; ".join(notes)) if notes else "")
        accepted.append((p, entry, why))

    out, rc = [], 0
    if accepted:
        rc, gate_lines, accepted, filed, keep_all = _write(learned, old, sha0, old_rows, accepted, filed,
                                                           instincts_py, dry_run)
        out += gate_lines
        if keep_all:
            # not the new entries' fault (the live file, the machine, an awake edit): every file waits for the next run
            return rc, ["reflex_inbox_merge: nothing merged, the files stay in the inbox"] + out
    n_merged = len(accepted)
    for p, entry, why in accepted:
        filed.append((p, "merged", why))
    counts = {"merged": 0, "rejected": 0}
    for p, folder, why in filed:
        counts[folder] += 1
        if dry_run:
            out.append("  would file %s in %s/: %s" % (os.path.basename(p), folder, why[:300]))
            continue
        dst = _move(p, os.path.join(inbox, folder), why)
        if folder == "rejected":
            out.append("  rejected %s -> %s: %s" % (os.path.basename(p), os.path.relpath(dst, inbox), why[:300]))
    head = ("reflex_inbox_merge: %d file(s), %d reflex(es) %s, %d already there, %d rejected%s%s"
            % (len(ready), n_merged, "would be appended (dry run)" if dry_run else "appended to " + os.path.basename(learned),
               counts["merged"] - n_merged, counts["rejected"],
               (", %d over the cap (%d appended or %d checked a run) left for the next run"
                % (len(held), max_new, MAX_CHECK)) if held else "",
               (", %d written in the last %d s left" % (len(waiting), settle)) if waiting else ""))
    return rc, [head] + out


def _write(learned, old, sha0, old_rows, accepted, filed, instincts_py, dry_run):
    """The whole-file gate and the replace. Returns (rc, lines, accepted, filed, keep_all). On a gate failure caused
    by the new entries they move from accepted to filed as rejected; keep_all is True when nothing may be filed."""
    entries = [e for _, e, _ in accepted]
    try:
        cand = splice(old, entries)
        rows = json.loads(cand)
        if rows[:len(old_rows)] != old_rows or rows[len(old_rows):] != entries:
            raise ValueError("the candidate does not load as the old list plus the new entries")
    except ValueError as e:
        return 1, ["reflex_inbox_merge: could not build the candidate (%s); the learned file is not touched" % e], [], [], True
    folder = tempfile.gettempdir() if dry_run else os.path.dirname(os.path.abspath(learned))
    fd, tmp = tempfile.mkstemp(prefix=".instincts_learned.merge.", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(cand)
            fh.flush()
            os.fsync(fh.fileno())
        ok0, n0, sh0, out0, _ = _gate(instincts_py, learned)
        if not ok0 or _sha(_read_bytes(learned) or b"") != sha0:
            return 1, ["reflex_inbox_merge: the live learned file fails instincts.py --parse-only before any change, "
                       "or changed under it (%s)" % out0], [], [], True
        ok1, n1, sh1, out1, ran1 = _gate(instincts_py, tmp)
        if not ran1:
            return 1, ["reflex_inbox_merge: the gate could not run on the candidate (%s); the learned file is not "
                       "touched" % out1], [], [], True
        if not ok1 or n1 != n0 + len(entries) or sh1 != sh0:
            why = ("whole-file gate failed: instincts.py --parse-only on the candidate gave %s reflexes and %s shadowed "
                   "(want %d and %s): %s" % (n1, sh1, n0 + len(entries), sh0, out1))
            filed = filed + [(p, "rejected", "%s: %s" % (e["id"], why)) for p, e, _ in accepted]
            return 1, ["reflex_inbox_merge: " + why + "; the learned file is not touched"], [], filed, False
        if dry_run:
            return 0, ["reflex_inbox_merge: the candidate passes the gate (%d -> %d reflexes)" % (n0, n1)], accepted, filed, False
        os.chmod(tmp, os.stat(learned).st_mode & 0o7777)
        bk = _backup(learned, old)
        if _BEFORE_REPLACE:
            _BEFORE_REPLACE()
        now_bytes = _read_bytes(learned)
        if (_sha(now_bytes) if now_bytes is not None else None) != sha0:
            return 1, ["reflex_inbox_merge: %s changed while the merge ran (an awake edit?); not replaced, "
                       "the files stay in the inbox" % learned], [], [], True
        os.replace(tmp, learned)
        tmp = None
        return 0, ["reflex_inbox_merge: gate passed (%d -> %d reflexes); backup %s" % (n0, n1, bk)], accepted, filed, False
    finally:
        if tmp and os.path.exists(tmp):
            os.remove(tmp)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--regex-child" in argv:
        print(json.dumps(_regex_child(json.loads(sys.stdin.read()))))
        return 0
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return 0
    rc, lines = merge(inbox=_opt(argv, "--inbox", INBOX), learned=_opt(argv, "--learned", LEARNED),
                      settle=float(_opt(argv, "--settle", SETTLE_S)), dry_run="--dry-run" in argv)
    for ln in lines:
        print(ln)
    return rc


if __name__ == "__main__":
    sys.exit(main())
