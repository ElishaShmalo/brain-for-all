#!/usr/bin/env python3
"""rem_dream.py - the dream's model phase on macOS: one headless Claude session that works the dream agenda.

On Windows run_dream.ps1 ran this phase with every permission check off. Here (The maker's yes) the session
gets a fixed tool list instead, in dontAsk mode, so anything outside it is refused without a prompt:
  - Read, Glob and Grep;
  - Write and Edit only under the memory folder and on *.jsonl files directly in two inboxes outside ~/.claude: the
    judged inbox (judged_inbox_merge.INBOX) for the judge's verdicts (fire_judge_nightly.py), and the reflex inbox
    (reflex_inbox_merge.INBOX) for new reflexes, one <id>.jsonl file each, with fire/silent controls, and the class
    inbox (prompt_class_inbox_merge.INBOX) for the agenda's prompt classes (section H), which the runner joins to the
    prompt ledger after the session (27 Nov 2026). Claude Code
    2.1.332 refuses a dontAsk session every Write under the runtime's old folder, dreaming/ in Claude's own ~/.claude (until 29 Nov 2026), whatever the rules say (probed 26 Nov
    2026), so the old Edit/Write rules on instincts_learned.json are gone; the prompt header overrides the prompt
    body's "append to instincts_learned.json", and reflex_inbox_merge.py checks each file in the dream's tail and
    appends the good ones to the learned file;
  - Bash only for `date` and the brain's own readers (brain.py, incubate.py, instincts.py, curiosity.py);
  - no agents, no web, no other shell command.

Before the session the memory folder is cloned (APFS, near free) to ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/snapshots/memory/memory.<stamp>, and after
it the changed files are listed in logs/rem/rem_<stamp>.changes.txt, so a dream can be reviewed and undone by hand.

Off switch: touch ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/REM_OFF (the mechanical dream still runs); remove it to switch back on.
Codex arm (The creator's last arm, rem_codex_arm.py; wired here 6 Dec 2026, off unless REM_CODEX_ARM_ON exists beside this
file): when both Claude models end on a transient error (a usage limit, an overload), the same prompt goes once to
`codex exec`. Opt-in because Codex runs with sandbox_mode danger-full-access, outside the tool list above, and because
its account homes (rem_codex_home.txt, else ~/.codex-img-acc2..5) are not set up on the Mac; the memory snapshot and
the changes list still bracket it.
Budget: the prompt is told 45 minutes; the session is killed at 55. One retry on the second model, only when the first
produced nothing (no result and no memory changed).
Extended dream (the owner's word, 8 Dec 2026): dreams were ending after 15 to 24 of their 45 minutes with most of the
agenda undone, because the prompt says "pick 3-5 items total". So, as in the creator's timed dream (run_dream.ps1 with
DREAM_REQUEST_NEXT.json), the session works the whole agenda until a work deadline 150 minutes out (REM_MINUTES, or a
number in the file REM_MINUTES beside this file), and a session that returns before it is resumed, same session id,
until the deadline. Off: touch REM_EXTENDED_OFF beside this file (back to 45 minutes and one session).

run_dream.py calls run() while it holds dream.lock. Standalone (a test, or a dream by hand):
    python3 rem_dream.py [--type mixed|sws|nap|rem] [--minutes 45] [--prompt-only]
takes dream.lock itself and logs to logs/rem/rem_<stamp>.log, which the nightly job's dream_*.log glob never sees.
"""
import argparse, fcntl, filecmp, json, os, re, shutil, signal, subprocess, sys, time
from datetime import datetime, timedelta

HOME = os.path.expanduser("~")
BASE = os.path.dirname(os.path.abspath(__file__))
try:
    SLUG = open(os.path.join(BASE, "BRAIN_SLUG"), encoding="utf-8").read().strip()
except OSError:
    SLUG = HOME.replace("/", "-")
MEM = os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "memory")
REMDIR = os.path.join(BASE, "logs", "rem")
SNAPS = os.environ.get("REM_MEMORY_SNAPS") or os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "snapshots", "memory")
SNAP_KEEP = int(os.environ.get("REM_SNAP_KEEP", "10"))   # retention set by the maker
OFF = os.path.join(BASE, "REM_OFF")
CODEX_ON = os.path.join(BASE, "REM_CODEX_ARM_ON")
CODEX_ARM = os.path.join(BASE, "rem_codex_arm.py")
PY3 = r"{{PYTHON}}"    # the Python the installer ran with (a Mac may have no python.org 3.13)
MODELS = [m for m in os.environ.get("REM_MODELS", "claude-fable-5-2,claude-opus-5-5").split(",") if m]
EXTENDED = not os.path.exists(os.path.join(BASE, "REM_EXTENDED_OFF"))


def _work_min():
    v = os.environ.get("REM_MINUTES")
    if not v:
        try:
            v = open(os.path.join(BASE, "REM_MINUTES"), encoding="utf-8").read().strip()
        except OSError:
            v = ""
    try:
        return max(10, min(240, int(v)))      # the creator's timed dream takes 1 to 240 minutes
    except ValueError:
        return 150 if EXTENDED else 45


WORK_MIN = _work_min()
KILL_EXTRA_MIN = 10
MAX_RESUMES = int(os.environ.get("REM_MAX_RESUMES", "6"))
RESUME_MIN_LEFT_S = 15 * 60      # under this before the deadline, no resume: the last session closes the journal
SID_RE = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
try:
    from judged_inbox_merge import INBOX as JUDGED_INBOX
except Exception:
    JUDGED_INBOX = os.environ.get("JUDGED_INBOX") or os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "inboxes", "dream-judged-inbox")
try:
    from reflex_inbox_merge import INBOX as REFLEX_INBOX
except Exception:
    REFLEX_INBOX = os.environ.get("REFLEX_INBOX") or os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "inboxes", "dream-reflex-inbox")
try:
    from supersede_inbox_merge import INBOX as SUPERSEDE_INBOX
except Exception:
    SUPERSEDE_INBOX = os.environ.get("SUPERSEDE_INBOX") or os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "inboxes", "dream-supersede-inbox")
try:
    from prompt_class_inbox_merge import INBOX as CLASS_INBOX
except Exception:
    CLASS_INBOX = os.environ.get("PROMPT_CLASS_INBOX") or os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "inboxes", "dream-class-inbox")
# The example reflex file shown in the prompt header, built here so its JSON is valid and its controls pass the merge
# (test_reflex_inbox.py runs it through). The merge rejects ids starting with example_, so a copied example never lands.
# The example class line shown in the header (its ts and session match no ledger row, so a copied example is refused).
CLASS_EXAMPLE = {"ts": "2026-01-01T00:00:00", "session": "0000example", "class_model": "mistake", "confidence": 0.9,
                 "correction_present": True}
REFLEX_EXAMPLE = {
    "id": "example_force_push_check", "mode": "fire", "validity": "high",
    "trigger": r'"command": "[^"]*\bgit push\b[^"]*(--force\b|\s-f\b)',
    "gut": "A force push rewrites what others pulled. Check the branch and the remote before you send it.",
    "sting": "The rewritten history is gone for everyone who had it.",
    "source": "scar_force_push_example",
    "fire": [{"command": "git push --force origin main"}, {"command": "cd repo && git push -f"}],
    "silent": [{"command": "git push origin main"}, "Should we force push later?"],
}


# the result text of a failure worth one retry on the second model (The creator's run_dream.ps1 pattern, case-insensitive)
TRANSIENT = re.compile(r"limit|usage|credit|connect|overload|timeout|timed out|unavailable|502|503|500|429|temporarily", re.I)

def _claude():
    for c in (os.environ.get("CLAUDE_BIN"), os.path.join(HOME, ".local", "bin", "claude"), shutil.which("claude")):
        if c and os.path.exists(c):
            return c
    return None


def _abs(path):
    """A permission rule's path: one leading / is relative to the settings file, // is the filesystem root
    (25 Nov test: Write(/Users/...) was refused inside the folder it named, and a Read(/...) deny did not deny)."""
    return "/" + os.path.abspath(path)


def allowed_tools():
    m = _abs(MEM)
    py = ["python3", PY3]
    rules = ["Read", "Glob", "Grep", "Bash(date)", "Bash(date:*)",
             "Edit(%s/**)" % m, "Write(%s/**)" % m,
             # Claude Code takes a file-write allow from Edit(...) rules; Write(...) is kept beside it as for the others.
             # "*.jsonl" with no "**": files directly in an inbox, not its merged/ and rejected/ archives.
             "Edit(%s/*.jsonl)" % _abs(JUDGED_INBOX), "Write(%s/*.jsonl)" % _abs(JUDGED_INBOX),
             "Edit(%s/*.jsonl)" % _abs(REFLEX_INBOX), "Write(%s/*.jsonl)" % _abs(REFLEX_INBOX),
             "Edit(%s/*.jsonl)" % _abs(CLASS_INBOX), "Write(%s/*.jsonl)" % _abs(CLASS_INBOX),
             "Edit(%s/*.jsonl)" % _abs(SUPERSEDE_INBOX), "Write(%s/*.jsonl)" % _abs(SUPERSEDE_INBOX)]
    for p in py:
        for tool in ("brain.py", "incubate.py", "instincts.py", "curiosity.py"):
            rules.append("Bash(%s %s/%s:*)" % (p, BASE, tool))
            rules.append("Bash(%s -s %s/%s:*)" % (p, BASE, tool))
    return rules


def disallowed(extra=()):
    """No agents, no web; the owner's prompt store is never read, by any reading tool."""
    rules = ["Agent", "Task", "WebFetch", "WebSearch", "NotebookEdit"]
    for p in (os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "brain-data", "prompts"),) + tuple(extra):
        rules += ["%s(%s/**)" % (t, _abs(p)) for t in ("Read", "Grep", "Glob")]
    return rules


def _prompt_file(dtype):
    f = os.path.join(BASE, "dream_prompt_%s.md" % dtype)
    return f if os.path.exists(f) else os.path.join(BASE, "dream_prompt.md")


def _mac_paths(text):
    """The installed prompts carry Windows paths (<HOME>\\.claude\\...) and `python`; give the session this Mac's."""
    def fix(m):
        return m.group(0).replace("<HOME>", HOME).replace("\\", "/")
    text = re.sub(r"<HOME>[^\s`'\")]*", fix, text)
    text = re.sub(r"\bpython (?=%s/)" % re.escape(HOME), PY3 + " -s ", text)
    return text.replace("run_dream.ps1", "run_dream.py")


def _journal(t0):
    return os.path.join(MEM, "dreams", "dream_%s.md" % t0.strftime("%Y_%m_%d"))


def _scope_lines():
    if not EXTENDED:
        return []
    return [
        "## Tonight's scope (the owner, 8 Dec 2026: dreams were ending with most of the agenda undone)",
        "This overrides \"pick 3-5 items total\" in the prompt below. Work until the deadline: H first, then B (its",
        "quota) and B2, then the judge sections, M and the rest of the agenda in order, each as deep as the prompt asks.",
        "Finishing one item is not the end; stopping with agenda left and time on the clock is a miss. Keep a line",
        "\"Not done: ...\" at the end of the journal current as you go. If you return before the deadline, the runner",
        "resumes this same session and asks you to go on.",
        "",
    ]


def resume_prompt(n, deadline, kill_at, journal):
    return "\n".join([
        "## Extended dream, resume %d (mechanical header, injected by the runner)" % n,
        "The work deadline is %s and it has not passed; the watchdog kills this session at %s. Read the clock (`date`)."
        % (deadline.strftime("%H:%M"), kill_at.strftime("%H:%M")),
        "Tonight's dream is not finished while agenda is left (the owner, 8 Dec 2026). Go on with DREAM_AGENDA.md where",
        "you stopped: the sections the journal %s does not yet record as done, in agenda order." % journal,
        "Append each to the journal as you finish it and keep its \"Not done:\" line current. Do not redo a done",
        "section. The state of mind, the partner model and the reflection are already written: add to them only what",
        "the new work changed. Same budget rules: no new item in the last 12 minutes before the deadline; 6 minutes",
        "before it, close the journal. If nothing worth doing is left, write one line saying so in the journal and stop.",
        "",
    ])


def build_prompt(dtype, deadline, kill_at):
    head = [
        "## Hard time budget (mechanical header, injected by run_dream.py on macOS)",
        "A watchdog kills this session at %s local time. Read the clock at your first step (`date`)." % kill_at.strftime("%H:%M"),
        "Your working deadline is %s. The kill is silent and loses whatever is unwritten - usually the journal and" % deadline.strftime("%H:%M"),
        "the final reflection, the most valuable part. Do not start a new agenda item in the last 12 minutes before",
        "the deadline; 6 minutes before it, stop whatever is open and write the journal and reflection.",
        "",
        "OPEN THE JOURNAL FIRST, THEN APPEND TO IT. A usage limit can end this session with no warning. Before the",
        "first agenda item, open %s/dreams/dream_%s.md (create it with its date heading if it is absent; if an" % (MEM, datetime.now().strftime("%Y_%m_%d")),
        "earlier run today wrote it, keep what is there) and add one line saying what you are about to do; then append",
        "each section as you finish it.",
        "",
    ] + _scope_lines() + [
        "## This machine (macOS, 2026-11-25)",
        "- Your tools are fixed: Read, Glob, Grep; Write and Edit only inside %s and on new *.jsonl files" % MEM,
        "  directly in %s (the judge's verdict files), %s (new reflexes), %s (prompt classes) and %s (section K" % (JUDGED_INBOX, REFLEX_INBOX, CLASS_INBOX, SUPERSEDE_INBOX),
        "  verdicts); Bash only for",
        "  `date` and `%s -s %s/<brain.py|incubate.py|instincts.py|curiosity.py> ...`." % (PY3, BASE),
        "  Anything else is refused: do not retry a refused call, note it in the journal and go on.",
        "- If the agenda has judge sections (J, J2, J3), judge every case there and write the verdicts with the Write",
        "  tool into the inbox file each section names; the runner merges them after you exit.",
        "- NEW REFLEXES: this overrides every \"append to instincts_learned.json\" in the prompt below and in the",
        "  agenda; that file is read-only to you. For each new reflex, Write ONE new file %s/<id>.jsonl holding one JSON object on" % REFLEX_INBOX,
        "  one line, with the fields id (lower case, digits and _, 3-80 characters, not an id already in",
        "  instincts.tsv), mode (\"fire\" or \"carry\"), validity (\"high\" or \"low\"), trigger (a Python regex, matched",
        "  with re.I and re.search), gut, sting, source (the memory's name), and its controls: fire, a list of inputs",
        "  that must match, and silent, a list that must not, at least one of each. A control is what the priming hook",
        "  matches: a prompt sentence as a string, or a tool_input as a JSON object (the hook matches",
        "  json.dumps(tool_input), so a Bash call is {\"command\": \"...\"} and the trigger sees `\"command\": \"...\"`).",
        "  You cannot run the regex here; the runner does: after you exit it runs the controls, rejects a trigger that",
        "  fires on \"\", a plain `ls -la`, `git status` or an ordinary Write or Edit, or that is slow on a long tool call",
        "  (bound every .* span; no unanchored (?=.*X) lookaheads), and appends what passes to the gut, at most 5 a night.",
        "  Files it refused on earlier nights are in %s/rejected/ with a .why; a fixed one goes in as a new file." % REFLEX_INBOX,
        "  The shape, as an example only (an id starting with example_ is refused):",
        "  " + json.dumps(REFLEX_EXAMPLE, ensure_ascii=False),
        "- PROMPT CLASSES (agenda section H): H is your FIRST agenda item, right after the journal line and before the",
        "  judge sections, the mistake section M and everything else (owner 2026-12-07). This overrides the agenda's \"run",
        "  apply_prompt_classes.py\" and \"build_prompt_views.py\"; you cannot run them, the runner does after you exit.",
        "  In the prompt ledger each row starts with its \"ts\" and \"session\"; \"origin\" comes after the long \"text\", so",
        "  find owner rows with Grep for '\"origin\": \"owner\"'. Classify only rows whose origin is owner (or missing): rows",
        "  with origin \"automation\" are routed by their origin and need no verdict. Newest first, then keep going back",
        "  to older days until no owner row lacks class_model, up to 120 rows. Read a long row whole (Read by line) rather",
        "  than from a cut-off search line; a class given to a row you skimmed is worse than none. Write",
        "  ONE new file %s/classes_%s.jsonl, one JSON object per line (write it again with every line so far" % (CLASS_INBOX, datetime.now().strftime("%Y%m%d_%H%M%S")),
        "  after each 20 rows, so a kill does not lose them), for example:",
        "  " + json.dumps(CLASS_EXAMPLE),
        "  ts and session are copied exactly from the row; class_model is one of the agenda's classes or \"automation\";",
        "  confidence is 0 to 1; correction_present is true or false. Put no prompt text, no sha1 and no origin in it.",
        "  The runner joins each line to its row by ts and session and refuses one that matches no row; files it",
        "  refused on earlier nights are in %s/rejected/ with a .why." % CLASS_INBOX,
        "- LINKS (agenda section B): B is your SECOND item, right after H (the owner, 8 Dec 2026). Judge at least the",
        "  quota the agenda gives. A related pair gets ONE [[link]] line, in one of the two memories, with a clause saying",
        "  why: links have no direction (the graph joins both ends), so this overrides \"add a [[link]] line to each\" in",
        "  the prompt below. A pair that is not related gets one line at the end of %s/dreams/false_echoes.tsv" % MEM,
        "  (create it if absent): the two file names, the date and why, separated by tabs. The agenda never offers it",
        "  again. Count both in the journal. B2 (card pairs from the math store) comes right after B; its verdict file",
        "  goes where the agenda says, inside the memory folder.",
        "- SAME NIGHT, for each owner row you mark correction_present true or class mistake: read MISTAKES.md and, if",
        "  that correction is not there yet, add one line at its end with Edit (never rewrite the file or change an",
        "  earlier line) in its format: `- YYYY-MM-DD <what went wrong and the lesson, in a sentence or two>",
        "  [[<the memory that carries it>]] reflex: <id of the live reflex that covers it, or none>`. If no memory",
        "  carries it, file one first and link that. foresight reads only lines that end in a reflex: tag. Your verdicts",
        "  reach the agenda only tomorrow; this line is what lets tonight's mistake work see the correction.",
        "- To file a new memory use the Write tool in the memory folder (normal frontmatter) and add its line to MEMORY.md.",
        "- The owner is your partner, the person this brain belongs to; refer to them as they/them in everything you write.",
        "- Never open ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/prompts/. Nothing is pushed or committed: the runner snapshots the memory",
        "  folder before you start and lists what you changed after you exit.",
        "",
    ]
    body = open(_prompt_file(dtype), encoding="utf-8").read()
    return "\n".join(head) + "\n" + _mac_paths(body)


def _snapshot(stamp, log):
    dst = os.path.join(SNAPS, "memory.%s" % stamp)
    os.makedirs(SNAPS, exist_ok=True)
    r = subprocess.run(["/bin/cp", "-c", "-R", MEM, dst], capture_output=True, text=True)
    if r.returncode:
        r = subprocess.run(["/bin/cp", "-R", MEM, dst], capture_output=True, text=True)
    if r.returncode:
        log("REM: memory snapshot FAILED (%s) - REM not run" % r.stderr.strip()[:200])
        return None
    log("REM: memory snapshot %s" % dst)
    _prune(dst, log)
    return dst


def _prune(new, log, keep=None):
    """Keep the newest `keep` memory snapshots (exact memory.YYYYMMDD_HHMMSS folder names, sorted by name), run only
    after a good new one; the one just made is never removed."""
    keep = SNAP_KEEP if keep is None else keep
    if keep < 1:
        return
    names = sorted((n for n in os.listdir(SNAPS) if re.fullmatch(r"memory\.\d{8}_\d{6}", n)
                    and os.path.isdir(os.path.join(SNAPS, n)) and not os.path.islink(os.path.join(SNAPS, n))),
                   reverse=True)
    for n in names[keep:]:
        p = os.path.join(SNAPS, n)
        if os.path.abspath(p) == os.path.abspath(new):
            continue
        try:
            shutil.rmtree(p)
            log("REM: snapshot retention: removed %s" % p)
        except OSError as e:
            log("REM: snapshot retention: could not remove %s (%s)" % (p, e))


def _changes(snap):
    """[(state, relative path)] between the snapshot and the live memory folder."""
    out = []

    def walk(c, rel):
        for n in c.left_only:
            out.append(("removed", os.path.join(rel, n)))
        for n in c.right_only:
            out.append(("added", os.path.join(rel, n)))
        for n in c.diff_files + c.funny_files:
            out.append(("changed", os.path.join(rel, n)))
        for n, sub in c.subdirs.items():
            walk(sub, os.path.join(rel, n))
    walk(filecmp.dircmp(snap, MEM, ignore=[".DS_Store"]), "")
    return sorted(out, key=lambda x: x[1])


def _kill(p):
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
            p.wait(timeout=30)
            return
        except Exception:
            pass


def run(log, dtype="mixed", stamp=None, minutes=None, prompt_only=False):
    """One REM session. Returns 0 when it ran (or was switched off), 1 when it could not run or failed."""
    stamp = stamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    minutes = minutes or WORK_MIN
    if os.path.exists(OFF):
        log("REM phase off (REM_OFF present) - mechanical-only dream")
        return 0
    claude = _claude()
    if not claude:
        log("REM: claude CLI not found - REM not run")
        return 1
    os.makedirs(REMDIR, exist_ok=True)
    t0 = datetime.now()
    deadline, kill_at = t0 + timedelta(minutes=minutes), t0 + timedelta(minutes=minutes + KILL_EXTRA_MIN)
    prompt = build_prompt(dtype, deadline, kill_at)
    pf = os.path.join(REMDIR, "rem_%s.prompt.md" % stamp)
    open(pf, "w", encoding="utf-8").write(prompt)
    if prompt_only:
        log("REM: prompt written to %s (not run)" % pf)
        return 0
    snap = _snapshot(stamp, log)
    if not snap:
        return 1
    rc_all = 1
    res = {}
    used = None
    for i, model in enumerate(MODELS[:2]):
        suf = "" if i == 0 else ".retry%d" % i
        outj = os.path.join(REMDIR, "rem_%s%s.out.json" % (stamp, suf))
        errf = os.path.join(REMDIR, "rem_%s%s.err.log" % (stamp, suf))
        cmd = _cmd(claude, model)
        left = (kill_at - datetime.now()).total_seconds()
        if left < 300:
            log("REM: no time left for %s" % model)
            break
        log("REM session starting on %s (deadline %s, kill %s, type %s)" % (model, deadline.strftime("%H:%M"),
                                                                          kill_at.strftime("%H:%M"), dtype))
        rc, res = _session(cmd, claude, pf, outj, errf, left)
        ch = _changes(snap)
        log("REM session on %s ended rc=%s turns=%s cost_usd=%s error=%s; %d memory file(s) changed" % (
            model, rc, res.get("num_turns"), res.get("total_cost_usd"), res.get("is_error"), len(ch)))
        if rc == 124:
            log("REM cut by the watchdog at %s" % kill_at.strftime("%H:%M"))
        if rc == 0 and not res.get("is_error"):
            rc_all = 0
            used = model
            break
        # the creator's rule (run_dream.ps1, the REM retry): the second model only for a transient error (a usage limit, a
        # connection, overload or timeout, a 5xx or 429 in the result text) or a session that produced nothing at all.
        # The rule before it stopped whenever a turn was counted, so on 28 Nov a 1-turn "API Error: No response from
        # API" got no retry and that night had no REM (hole #3 of the 1 Dec scan).
        transient = bool(res.get("is_error")) and bool(TRANSIENT.search(str(res.get("result") or "")))
        nothing = not res and not ch
        if not (transient or nothing):
            break   # it did work, or it failed for a reason another model will not fix
        why = "hit a transient error" if transient else "produced nothing"
        if i == 0 and len(MODELS) > 1:
            log("REM %s on %s - pausing 30 s, then retrying once on %s" % (why, model, MODELS[1]))
            time.sleep(30)
        else:
            log("REM %s on the fallback too - %s" % (why, "%d memory file(s) changed: partial consolidation likely"
                                                      % len(ch) if ch else "mechanical-only dream tonight"))
    if rc_all and res.get("is_error") and TRANSIENT.search(str(res.get("result") or "")):
        rc_all = _codex_arm(log, pf, stamp, kill_at)
    if rc_all == 0 and used and EXTENDED:
        _resume_until_deadline(log, claude, used, res, stamp, snap, deadline, kill_at, _journal(t0))
    ch = _changes(snap)
    cf = os.path.join(REMDIR, "rem_%s.changes.txt" % stamp)
    with open(cf, "w", encoding="utf-8") as f:
        f.write("# memory folder changes by the REM session of %s (snapshot %s)\n" % (stamp, snap))
        for state, rel in ch:
            f.write("%s\t%s\n" % (state, rel))
    log("REM changes: %d file(s) (%s)" % (len(ch), cf))
    lost = _lost_lines(snap, "MISTAKES.md")
    if lost:
        # the session is told to add MISTAKES.md lines at the end and change no earlier one (27 Nov 2026); an earlier
        # line gone is logged loudly and listed, and the snapshot holds the file to restore by hand
        log("REM WARNING: MISTAKES.md lost %d earlier line(s); the snapshot %s has them" % (len(lost), snap))
        with open(cf, "a", encoding="utf-8") as f:
            f.write("# WARNING: lines of MISTAKES.md in the snapshot and no longer in the live file:\n")
            for ln in lost:
                f.write("lost\t%s\n" % ln[:300])
    return rc_all


def _cmd(claude, model):
    return [claude, "-p", "--output-format", "json", "--permission-mode", "dontAsk", "--model", model,
            "--effort", "high", "--add-dir", MEM, "--allowedTools"] + allowed_tools() + ["--disallowedTools"] + disallowed()


def _session(cmd, claude, pf, outj, errf, left):
    """One headless session, killed at `left` seconds. (rc, the result json or {}); rc 124 when killed."""
    env = dict(os.environ, PYTHONUTF8="1", DREAM_RUNNER="rem_dream.py",
               PATH=os.path.dirname(claude) + ":/usr/bin:/bin:/usr/sbin:/sbin:" + os.environ.get("PATH", ""))
    env.pop("CLAUDECODE", None)
    with open(pf, "rb") as fin, open(outj, "wb") as fout, open(errf, "wb") as ferr:
        p = subprocess.Popen(cmd, stdin=fin, stdout=fout, stderr=ferr, cwd=BASE, env=env, start_new_session=True)
        try:
            rc = p.wait(timeout=left)
        except subprocess.TimeoutExpired:
            _kill(p)
            rc = 124
    res = {}
    try:
        res = json.load(open(outj, encoding="utf-8"))
    except Exception:
        pass
    return rc, res


def _resume_until_deadline(log, claude, model, res, stamp, snap, deadline, kill_at, journal):
    """The extended dream: a session that returned before the work deadline is resumed (same session id, so it keeps
    what it read) until the deadline, as the creator's timed dream does (run_dream.ps1). A transient error waits 5 minutes
    and tries again; a resume that does nothing (3 turns or fewer, no memory file changed) ends it."""
    sid = str(res.get("session_id") or "")
    for n in range(1, MAX_RESUMES + 1):
        if not SID_RE.fullmatch(sid):
            log("REM extended: no valid session id to resume - stopping")
            return
        if os.path.exists(os.path.join(BASE, "STOP")):
            log("REM extended: STOP present - no resume")
            return
        if (deadline - datetime.now()).total_seconds() < RESUME_MIN_LEFT_S:
            log("REM extended: under %d min before the deadline %s - no resume"
                % (RESUME_MIN_LEFT_S // 60, deadline.strftime("%H:%M")))
            return
        pf = os.path.join(REMDIR, "rem_%s.resume%d.prompt.md" % (stamp, n))
        open(pf, "w", encoding="utf-8").write(resume_prompt(n, deadline, kill_at, journal))
        outj = os.path.join(REMDIR, "rem_%s.resume%d.out.json" % (stamp, n))
        errf = os.path.join(REMDIR, "rem_%s.resume%d.err.log" % (stamp, n))
        before = len(_changes(snap))
        log("REM extended: resume %d of session %s on %s (deadline %s)" % (n, sid, model, deadline.strftime("%H:%M")))
        rc, r = _session(_cmd(claude, model) + ["--resume", sid], claude, pf, outj, errf,
                         (kill_at - datetime.now()).total_seconds())
        after = len(_changes(snap))
        log("REM extended: resume %d ended rc=%s turns=%s cost_usd=%s error=%s; %d memory file(s) changed in all"
            % (n, rc, r.get("num_turns"), r.get("total_cost_usd"), r.get("is_error"), after))
        if rc == 124:
            log("REM cut by the watchdog at %s" % kill_at.strftime("%H:%M"))
            return
        if r.get("is_error") or rc:
            if r.get("is_error") and TRANSIENT.search(str(r.get("result") or "")):
                log("REM extended: transient error - waiting 5 minutes")
                time.sleep(min(300, max(0, (deadline - datetime.now()).total_seconds())))
                continue
            log("REM extended: resume failed - stopping")
            return
        sid = str(r.get("session_id") or sid)
        if (r.get("num_turns") or 0) <= 3 and after == before:
            log("REM extended: the session found nothing left to do - stopping")
            return


def _codex_arm(log, pf, stamp, kill_at):
    """The REM prompt once through rem_codex_arm.py, after every Claude arm hit a transient error. 0 when it ran clean,
    1 otherwise (also when it is switched off or missing, which is only logged)."""
    if not os.path.exists(CODEX_ON):
        log("REM: the Codex arm is off (touch REM_CODEX_ARM_ON to let it take a night every Claude arm lost)")
        return 1
    if not os.path.exists(CODEX_ARM):
        log("REM: the Codex arm is on but rem_codex_arm.py is not installed - not run")
        return 1
    left = (kill_at - datetime.now()).total_seconds()
    if left < 300:
        log("REM: no time left for the Codex arm")
        return 1
    outj = os.path.join(REMDIR, "rem_%s.codex.out.json" % stamp)
    log("REM session starting on the Codex arm (kill %s)" % kill_at.strftime("%H:%M"))
    env = dict(os.environ, PYTHONUTF8="1", DREAM_RUNNER="rem_dream.py", REM_CODEX_TIMEOUT_S=str(int(left) - 60))
    try:
        with open(pf, "rb") as fin, open(outj, "wb") as fout:
            p = subprocess.Popen([sys.executable, "-s", CODEX_ARM], stdin=fin, stdout=fout, stderr=subprocess.DEVNULL,
                                 cwd=BASE, env=env, start_new_session=True)
            try:
                rc = p.wait(timeout=left)
            except subprocess.TimeoutExpired:
                _kill(p)
                rc = 124
        res = json.load(open(outj, encoding="utf-8"))
    except Exception as e:
        log("REM: the Codex arm failed to run: %r" % (e,))
        return 1
    log("REM session on the Codex arm ended rc=%s turns=%s error=%s: %s" % (
        rc, res.get("num_turns"), res.get("is_error"), str(res.get("result") or "")[:200].replace("\n", " ")))
    return 0 if rc == 0 and not res.get("is_error") else 1


def _lost_lines(snap, name):
    """Non-empty lines of snap/name that are not in MEM/name any more ([] if either file is missing)."""
    try:
        old = open(os.path.join(snap, name), encoding="utf-8", errors="replace").read().split("\n")
        new = set(open(os.path.join(MEM, name), encoding="utf-8", errors="replace").read().split("\n"))
    except OSError:
        return []
    return [ln for ln in old if ln.strip() and ln not in new]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--type", default="mixed", choices=["mixed", "sws", "nap", "rem"])
    ap.add_argument("--minutes", type=int, default=None)
    ap.add_argument("--prompt-only", action="store_true")
    a = ap.parse_args()
    os.makedirs(REMDIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    logf = os.path.join(REMDIR, "rem_%s.log" % stamp)

    def log(msg):
        line = "%s  %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
        print(line, flush=True)
        with open(logf, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    lockf = open(os.path.join(BASE, "dream.lock"), "a+")
    try:
        fcntl.flock(lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("a dream is in progress - exiting")
        return 0
    try:
        return run(log, a.type, stamp, a.minutes, a.prompt_only)
    finally:
        fcntl.flock(lockf, fcntl.LOCK_UN)
        lockf.close()


if __name__ == "__main__":
    sys.exit(main())
