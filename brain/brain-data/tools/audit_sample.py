#!/usr/bin/env python3
"""audit_sample.py - the weekly blind second audit of cards that landed in the math store.

Each week a small stratified sample of the cards that landed in the last 7 days goes to a fresh auditor that is told
nothing about where the card came from: `claude` cards (written by Claude: audited before landing until 10 Dec 2026,
landed at once marked unaudited since; a confirmed flag is an error the writer, or that audit, missed) and `page`
cards (copied or rederived from a book or paper, never audited; a confirmed flag is a copying error). One or two planted cards with a changed digit show whether the auditor is looking. A flag counts only
when a second fresh auditor flags the card too.

    audit_sample.py select [--seed 2026-W48] [--claude 5] [--page 5] [--days 7]   draw this week's sample, run nothing
    audit_sample.py run    [--run ID] [--max-cards N] [--no-gates]                 start or resume a run (headless sessions)
    audit_sample.py report [--run ID]                                              rewrite REPORT.md and SUMMARY.md
    audit_sample.py status                                                         runs, progress, whether one is due
    audit_sample.py gate                                                           exit 0 when the hourly job has work
    audit_sample.py probe                                                          one short session that tests the permissions

State is the append-only ledger <root>/ledger.jsonl; a killed run resumes from it. The roots come from the environment
(AUDIT_SAMPLE_ROOT, AUDIT_INTEGRATION_LEDGER, AUDIT_INBOX, ...; see Cfg), so tests never touch the live folders.
Nothing here lands, changes or supersedes a card.
"""
import argparse
import datetime as dt
import fcntl
import glob
import json
import math
import os
import random
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
PY3 = "/Library/Frameworks/Python.framework/Versions/3.13/bin/python3"
VERDICTS = ("PASS", "FIX", "FAIL", "UNSURE")


def _env(name, default):
    v = os.environ.get(name)
    return default if v is None else v


class Cfg:
    """Every path and knob, read from the environment at the moment it is used."""
    root = property(lambda s: _env("AUDIT_SAMPLE_ROOT", os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "agents_work", "audit-sample")))
    integration = property(lambda s: _env("AUDIT_INTEGRATION_LEDGER", os.path.join(
        HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "population", "integration_ledger.jsonl")))
    inbox = property(lambda s: _env("AUDIT_INBOX", os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "brain-data", "inbox")))
    library_py = property(lambda s: _env("AUDIT_LIBRARY_PY", os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "brain-data", "tools", "library.py")))
    source_dirs = property(lambda s: [p for p in _env("AUDIT_SOURCE_DIRS", ":".join([
        os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "brain-data", "library", "original_books"),   # the library left masters_brain 29 Nov
        os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "brain-data", "library", "ocr"),
        os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "brain-data", "library", "papers")])).split(":") if p])
    dream_lock = property(lambda s: _env("AUDIT_DREAM_LOCK", os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "dreaming", "dream.lock")))
    projects = property(lambda s: _env("AUDIT_PROJECTS_DIR", os.path.join(HOME, ".claude", "projects")))
    brain_py = property(lambda s: _env("AUDIT_BRAIN_PY", os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "dreaming", "brain.py")))
    ioreg = property(lambda s: _env("AUDIT_IOREG", "/usr/sbin/ioreg"))
    model = property(lambda s: _env("AUDIT_MODEL", "claude-opus-5-5"))
    effort = property(lambda s: _env("AUDIT_EFFORT", "high"))         # "" leaves --effort out
    card_min = property(lambda s: float(_env("AUDIT_CARD_MIN", "20")))
    kill_min = property(lambda s: float(_env("AUDIT_KILL_MIN", "25")))
    min_idle_s = property(lambda s: int(_env("AUDIT_MIN_IDLE_S", "1800")))
    every_days = property(lambda s: float(_env("AUDIT_EVERY_DAYS", "7")))
    no_memory = property(lambda s: _env("AUDIT_NO_MEMORY", "") == "1")
    # the frame starts after the 22 Nov migration: older rows measure the old masters-brain audits, not today's
    frame_start = property(lambda s: _env("AUDIT_FRAME_START", "2026-11-25T00:00:00"))
    session_env = property(lambda s: _env("AUDIT_SESSION_ENV_DIR", os.path.join(HOME, ".claude", "session-env")))
    # per session; "" leaves the flag out. Rehearsal 27 Nov (Opus, --effort high): $0.29, $0.29, $0.82 per card at
    # $0.30-0.36 a minute; $6 is 7x the dearest and about the 20 minutes the prompt allows at that rate
    max_budget = property(lambda s: _env("AUDIT_MAX_BUDGET_USD", "6"))
    read_anywhere = property(lambda s: _env("AUDIT_READ_ANYWHERE", "") == "1")

    @property
    def spec_deny(self):
        """The folders the spec names: the store, the bundles, the owner's prompts, past audits, transcripts."""
        brain = os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}")   # brain-data lives inside the brain since 29 Nov
        return [os.path.join(brain, "brain-data", "inbox"), os.path.join(brain, "brain-data", "bundles"),
                os.path.join(brain, "brain-data", "prompts"), os.path.join(brain, "local"),
                os.path.join(HOME, "research", "masters_projects", "checks", "audits"),
                os.path.join(HOME, ".claude", "projects")] + \
            ([self.projects] if os.path.abspath(self.projects) != os.path.join(HOME, ".claude", "projects") else [])

    @property
    def extra_deny(self):
        """Further copies of the cards and of their audits (old brains, snapshots, memory, research notes). Not in the
        spec; AUDIT_EXTRA_DENY (colon separated, "" for none) replaces the list. A folder that holds a source folder
        is dropped, so the library always stays readable."""
        v = os.environ.get("AUDIT_EXTRA_DENY")
        if v is not None:
            paths = [p for p in v.split(":") if p]
        else:
            b = os.path.join(HOME, "Brain")
            brain = os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}")
            paths = [os.path.join(HOME, ".claude"), os.path.join(HOME, "research"),
                     brain, os.path.join(b, "math-brain-ours"),
                     os.path.join(b, "math-brain-public"), os.path.join(b, "store-snapshots"),
                     os.path.join(b, "memory-snapshots"), os.path.join(b, "outer_brain"),
                     os.path.join(b, "old-project-claude"), os.path.join(b, "dream-judged-inbox"),
                     os.path.join(b, "dream-reflex-inbox"), os.path.join(b, "dream-class-inbox")]
            # the brain folder itself is dropped below (it holds the library), so its card, audit and memory folders
            # are named one by one
            paths += [os.path.join(brain, "brain-data", n) for n in ("cards", "records", "frozen", "sandbox_home", "day")]
            paths += [os.path.join(brain, "brain-data", "library", "digest"), os.path.join(brain, "memory")]
            paths += [os.path.join(b, "masters_brain", n) for n in ("cards", "projects", "dreams", "log")]
        out = []
        for p in paths:
            a = os.path.abspath(os.path.expanduser(p))
            if any(_under(s, a) for s in self.source_dirs):
                continue
            out.append(a)
        return out


CFG = Cfg()


def _under(path, folder):
    path, folder = os.path.abspath(os.path.expanduser(path)), os.path.abspath(os.path.expanduser(folder))
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def now():
    return dt.datetime.now()            # the integration ledger's ts is local, naive time


def stamp(t=None):
    return (t or now()).strftime("%Y-%m-%dT%H:%M:%S")


def iso_week(t=None):
    y, w, _ = (t or now()).isocalendar()
    return "%d-W%02d" % (y, w)


def log(msg):
    print("%s  %s" % (now().strftime("%Y-%m-%d %H:%M:%S"), msg), flush=True)


# ------------------------------------------------------------------------------------------------ the ledger

def ledger_path():
    return os.path.join(CFG.root, "ledger.jsonl")


def ledger_rows():
    rows = []
    try:
        with open(ledger_path(), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        pass            # a line cut by a kill; the next append starts a new one
    except OSError:
        pass
    return rows


def append(row):
    row = dict({"ts": stamp()}, **row)
    os.makedirs(CFG.root, exist_ok=True)
    line = json.dumps(row, ensure_ascii=True) + "\n"      # ASCII: a lone surrogate from an auditor cannot wedge it
    p = ledger_path()
    try:
        with open(p, "rb") as f:                            # a line cut by a kill gets its newline first
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                line = "\n" + line
    except OSError:
        pass
    with open(p, "a", encoding="utf-8") as f:
        f.write(line)
        f.flush()
        os.fsync(f.fileno())
    return row


# ------------------------------------------------------------------------------------------------ blindness

LABEL_HEAD = re.compile(r"STATUS: (?:checked|established|literature) \(Audited\b")
OPEN, CLOSE = "([{", ")]}"


def _label_end(s, i):
    """Index just past the parenthesis that opens at s[i]. ( [ { count up and ) ] } count down on one counter, so a
    half-open interval such as (0, 1] inside the label does not throw the scan. None when it never closes."""
    depth = 0
    for k in range(i, len(s)):
        c = s[k]
        if c in OPEN:
            depth += 1
        elif c in CLOSE:
            depth -= 1
            if depth == 0:
                return k + 1
    return None


def strip_label(s):
    """Take every audit label out of a statement. The label stands alone as a paragraph, or sits inside a kind label:
    'TECHNIQUE CARD (STATUS: ... (Audited ...)).', 'Measured <date> on X (STATUS: ...):', 'QUESTION (masters brain;
    STATUS: ...).'. Inside one, the empty parentheses or the dangling '; ' go too."""
    if not s:
        return s
    while True:
        m = LABEL_HEAD.search(s)
        if not m:
            break
        end = _label_end(s, s.index("(", m.start()))
        para = s.find("\n\n", m.start())
        if end is None or (para >= 0 and end > para):
            end = para if para >= 0 else len(s)          # unbalanced inside: the label runs to its paragraph's end
        head, tail = s[:m.start()], s[end:]
        if head.endswith("(") and tail.startswith(")"):           # TECHNIQUE CARD ( ... ).
            head, tail = head[:-1].rstrip(), tail[1:]
        elif head.endswith("; ") and tail.startswith(")"):        # QUESTION (masters brain; ... ).
            head = head[:-2]
        elif head.endswith("("):                                  # cut short by the paragraph fallback
            head = head[:-1].rstrip()
        else:
            if tail.startswith("."):
                tail = tail[1:]
        s = head + tail
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def strip_origin(rev):
    """'written 2026-11-26; origin claude' -> 'written 2026-11-26': the origin names the stratum."""
    return re.sub(r"\s*;?\s*origin\s+[\w-]+\s*$", "", str(rev or "")).strip()


def _assumptions(a):
    if isinstance(a, str):
        try:
            a = json.loads(a)
        except ValueError:
            a = [a] if a.strip() else []
    return [str(x) for x in (a or [])]


# a mention of an earlier audit: the word, the agent, or a status change ("Status provisional → checked.")
AUDIT_WORD = re.compile(r"audit|independent agent|\bstatus\b[^\n.]{0,80}?(?:→|->|⟶|=>)", re.I)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'`$*_\\-])")   # not before "(": "eq. (16)", "et al. (2019)"
VERDICT_WORD = re.compile(r"\b(?:pass(?:ed|es)?|sound|correct\w*|confirm\w*|verif\w*|checked|reproduc\w*|agree\w*|"
                          r"valid\w*|right|wrong|errors?|fail\w*|fix\w*|redone|re-?deriv\w*|recomput\w*|rerun|re-?ran|"
                          r"match\w*|consistent|unverified|trust\w*|ok|checks? out|fine|holds?|exact|true|"
                          r"no issues?|no errors?)\b", re.I)


def _top_level_clauses(text):
    """Split at commas and semicolons outside any bracket, each clause keeping its separator."""
    out, depth, start = [], 0, 0
    for k, c in enumerate(text):
        if c in OPEN:
            depth += 1
        elif c in CLOSE:
            depth = max(0, depth - 1)
        elif c in ",;" and depth == 0 and k + 1 < len(text) and text[k + 1].isspace():
            out.append(text[start:k + 1].strip())
            start = k + 1
    out.append(text[start:].strip())
    return [c for c in out if c]
CUT = "[...]"


def _cut_parens(text):
    """Every top-level parenthesis or bracket whose inside mentions an audit becomes [...]."""
    out, k = [], 0
    while k < len(text):
        c = text[k]
        if c in "([":
            end = _label_end(text, k)
            if end and AUDIT_WORD.search(text[k:end]):
                out.append(CUT)
                k = end
                continue
        out.append(c)
        k += 1
    return "".join(out)


def redact(text, claim=False):
    """Take out of a card's text what tells of an earlier audit: each sentence (or list item) and each parenthesis
    that mentions an audit, an auditor or a checks/audits path becomes [...]. In the claim (the statement's first
    sentence, or a title) only parentheses and the word audited/unaudited go, so the claim itself is never cut.
    Applied to both strata alike, so the mark says nothing about where a card came from."""
    if not text or not AUDIT_WORD.search(text):
        return text
    lines = []
    first = claim
    for line in text.split("\n"):
        parts = SENTENCE_END.split(_cut_parens(line))      # parentheses first: a sentence split must not halve one
        kept = []
        for sent in parts:
            if not AUDIT_WORD.search(sent):
                kept.append(sent)
                first = False if sent.strip() else first
                continue
            if re.fullmatch(r"\s*Own-work draft; unaudited\.?\s*", sent):
                continue                                              # a status label, not the claim
            if first:
                sent = re.sub(r"\b(?:un)?audited\s+", "", sent, flags=re.I)
                sent = re.sub(r"[\w']*audit[\w']*", CUT, sent, flags=re.I)   # what is left: the word only
                sent = re.sub(r"\bstatus\b[^\n.]{0,80}?(?:→|->|⟶|=>)\s*[\w-]*", CUT, sent, flags=re.I)
            elif AUDIT_WORD.search(sent):
                # The whole sentence goes (re-audit R2: a clause cut left "/review-cards): PASS." and "found it
                # sound"). One exception keeps the audit's own test 8: when only the LAST top-level clause names the
                # audit ("0.826, 0.848, recomputed from raw data by the audit.") and the clauses before it carry no
                # word of a verdict, those clauses are the card's own text and stay.
                lead = re.match(r"\s*(?:[-*]|\d+[.)])\s+", sent)        # keep a list item's bullet
                lead = lead.group(0) if lead else ""
                clauses = _top_level_clauses(sent[len(lead):])
                keep = clauses[:-1]
                if (len(clauses) > 1 and AUDIT_WORD.search(clauses[-1]) and keep
                        and not any(AUDIT_WORD.search(c) or VERDICT_WORD.search(c) for c in keep)):
                    end = sent.rstrip()[-1:] if sent.rstrip()[-1:] in ".!?" else ""
                    sent = lead + " ".join(keep) + " " + CUT + end
                else:
                    sent = lead + CUT
            kept.append(sent)
            first = False if sent.strip() else first
        lines.append(" ".join(kept))
    out = "\n".join(lines)
    return re.sub(r"(?:\[\.\.\.\][ \t]*){2,}", CUT + " ", out).replace(CUT + " \n", CUT + "\n")


def shown_statement(entry, statement=None):
    st = strip_label(entry.get("statement", "") if statement is None else statement)
    return redact(st, claim=True)


def render_card(entry, statement=None, stats=None):
    """The card as the auditor sees it: no logical name, no bundle, no namespace, no label, no origin, no mention of
    an audit. `stats`, when given, gets the number of characters the redaction took out."""
    src = entry.get("source") or {}
    raw = []

    def r(text, claim=False):
        t = strip_label(text)
        raw.append(len(t))
        out = redact(t, claim)
        raw.append(-len(out))
        return out
    st = r(entry.get("statement", "") if statement is None else statement, claim=True)
    out = ["# %s" % r(str(entry.get("title", "")), claim=True).strip(), "",
           "Kind: %s" % entry.get("kind", ""), "Domain: %s" % entry.get("domain", ""), "",
           "## Statement", "", st, "", "## Proof", ""]
    proof = entry.get("proof_text")
    out += [r(str(proof)) if proof not in (None, "", "None") else "(none given)", "", "## Assumptions", ""]
    ass = _assumptions(entry.get("assumptions"))
    out += ["- %s" % r(a) for a in ass] if ass else ["(none listed)"]
    # source id, url and excerpt only: license ("masters brain research") and revision ("written" against "read")
    # both name the stratum
    out += ["", "## Source", "",
            "- source id: %s" % src.get("source_id", ""),
            "- url: %s" % src.get("url", "")]
    if src.get("excerpt"):
        out.append("- excerpt: %s" % r(str(src.get("excerpt"))))
    if stats is not None:
        stats["redacted_chars"] = sum(raw)
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------------------------------------ the frame

SKIP_LID = re.compile(r"^(?:dup-identical|CONFLICT|dup-content|supersede-target-missing)\s+(math:\S+)")


def _ts(s):
    try:
        return dt.datetime.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None


def stratum_of(entry):
    return "claude" if "origin claude" in str((entry.get("source") or {}).get("revision", "")) else "page"


def landed_rows(t_from, t_to):
    """Ingested ledger rows with ts in [t_from, t_to], oldest first."""
    rows = []
    if not os.path.exists(CFG.integration):
        return rows        # a fresh install: nothing has landed yet
    with open(CFG.integration, encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            t = _ts(r.get("ts"))
            if r.get("status") == "ingested" and t and t_from <= t <= t_to:
                rows.append((t, r))
    rows.sort(key=lambda x: x[0])
    return [r for _, r in rows]


def landed_entries(rows, notes=None):
    """{logical id: (row, entry)} at the latest landed revision; an entry the row skipped did not land there."""
    latest = {}
    for r in rows:
        p = os.path.join(CFG.inbox, r["draft"])
        try:
            with open(p, encoding="utf-8") as f:
                b = json.load(f)
        except (OSError, ValueError) as e:
            if notes is not None:
                notes.append("bundle unreadable, left out: %s (%s)" % (r["draft"], type(e).__name__))
            continue
        skipped = set()
        for s in r.get("skipped") or []:
            m = SKIP_LID.match(str(s))
            if m:
                skipped.add(m.group(1))
        for e in b.get("entries", []):
            lid = "math:%s:%s" % (e.get("namespace"), e.get("logical_name"))
            if lid not in skipped:
                latest[lid] = (r, e)
    return latest


def prior_lids(run=None):
    return {r["lid"] for r in ledger_rows() if r.get("stage") in ("sampled", "planted") and r.get("lid")
            and r.get("run") != run}


def build_frame(t_to, days, exclude=frozenset(), notes=None):
    """The sampling frame: [{lid, stratum, draft, landed, entry}], sorted by lid, with the counts left out.
    Rows before AUDIT_FRAME_START are not in it (the 22 Nov migration); how many entries that drops is counted."""
    t_from = t_to - dt.timedelta(days=days)
    start = _ts(CFG.frame_start) or t_from
    rows = landed_rows(max(t_from, start), t_to)
    left = {"publication_record": 0, "sampled_before": 0, "before_frame_start": 0}
    if start > t_from:
        early = landed_rows(t_from, start - dt.timedelta(seconds=1))
        left["before_frame_start"] = len(landed_entries(early))
    latest = landed_entries(rows, notes)
    frame = []
    for lid in sorted(latest):
        r, e = latest[lid]
        if str(e.get("statement", "")).lstrip().startswith("Publication record"):
            left["publication_record"] += 1
            continue
        if lid in exclude:
            left["sampled_before"] += 1
            continue
        frame.append({"lid": lid, "stratum": stratum_of(e), "draft": r["draft"], "landed": r["ts"], "entry": e})
    return frame, left


# ------------------------------------------------------------------------------------------------ the plant

PLANT_SKIP = [
    r"`[^`]*`", r"https?://\S+", r"\[[^\]]*\]",                                   # code, links, citation brackets
    r"\b\d{4}-\d{2}-\d{2}\b", r"\b(?:arXiv:)?\d{4}\.\d{4,5}(?:v\d+)?\b", r"\b(?:math|cond-mat|hep-th|quant-ph)/\d{7}(?:v\d+)?",
    r"\bcommit [0-9a-f]{6,}\b", r"\b(?:1[5-9]|20)\d\d[a-z]?\b",                   # commits, years
    r"\(\d+(?:\.\d+)*[a-z]?\)", r"\b\d+(?:\.\d+){2,}[a-z]?\b",                    # (31), (11.7.17), 11.7.17
    # reference numbers, any case: p./pp./page, eq/eqn/equation, sec/section/§, ch/chapter, fn/footnote, thm, lemma,
    # prop, def, ... with the list or range that follows ("pp. 14-15, 31", "Theorems 1.5-1.6")
    r"(?i:(?:\b(?:pp?|pgs?|eqs?|eqns?|secs?|sects?|thms?|ch|chs|chap|figs?|props?|defs?|cors?|lem|lems|rem|ex|exs|"
    r"refs?|vol|no|fn|fns|ftn|app|art|ass|asm|alg)\.?"
    r"|\b(?:sections?|theorems?|chapters?|lemmas?|propositions?|definitions?|corollar(?:y|ies)|remarks?|examples?|"
    r"exercises?|problems?|claims?|steps?|tables?|figures?|equations?|appendix|appendices|part|parts|items?|pages?|"
    r"lines?|footnotes?|references?|versions?|assumptions?|conditions?|hypothes[ie]s|algorithms?|conjectures?|"
    r"rules?|cases?)|§|\bv(?=\d))"
    r"\s*~?\s*\(?[A-Z]?\d+(?:\.\d+)*[a-z]?\)?(?:\s*(?:,|-|–|—|and|&|to)\s*\(?[A-Z]?\d+(?:\.\d+)*[a-z]?\)?)*)",
    r"_\{[^{}]*\}", r"\^\{[^{}]*\}", r"_\d",                                     # indices: x_{12}, a^{(3)}, T_3
]
NUMBER = re.compile(r"(?<![A-Za-z_\\\d.])\d+(?:\.\d+)?(?![A-Za-z_\d])")


def plant_targets(s):
    """Numbers in a statement that a planted error may change: not a page, section or equation number, not a year,
    date, arXiv id, commit or anything in code or a citation bracket, and not part of a name such as 3D or T_3."""
    blocked = [False] * len(s)
    for pat in PLANT_SKIP:
        for m in re.finditer(pat, s):
            for k in range(m.start(), m.end()):
                blocked[k] = True
    return [m for m in NUMBER.finditer(s) if not any(blocked[m.start():m.end()])]


def plant(statement, rng):
    """One digit changed in one eligible number. Returns (new statement, change) or (None, None)."""
    targets = plant_targets(statement)
    if not targets:
        return None, None
    m = rng.choice(targets)
    tok = m.group(0)
    pos = [k for k, c in enumerate(tok) if c.isdigit()]
    k = rng.choice(pos)
    lead = k == 0 and len(tok) > 1 and tok[1] != "."
    choices = [d for d in "0123456789" if d != tok[k] and not (lead and d == "0")]
    new = tok[:k] + rng.choice(choices) + tok[k + 1:]
    out = statement[:m.start()] + new + statement[m.end():]
    ctx = out[max(0, m.start() - 60):m.start() + len(new) + 60].replace("\n", " ")
    return out, {"old": tok, "new": new, "at": m.start(), "context": ctx}


# ------------------------------------------------------------------------------------------------ select

def run_dir(run):
    return os.path.join(CFG.root, run)


def runner_dir(run):
    return os.path.join(run_dir(run), "_runner")


def load_sample(run):
    with open(os.path.join(run_dir(run), "SAMPLE.json"), encoding="utf-8") as f:
        return json.load(f)


def ledger_sample(run, sample):
    """The run's selected, sampled, planted and note rows, each appended once (safe to call again after a kill)."""
    have = [r for r in ledger_rows() if r.get("run") == run]
    if not any(r.get("stage") == "selected" for r in have):
        append({"run": run, "stage": "selected", "seed": sample["seed"]})
    done = {r.get("card") for r in have if r.get("stage") in ("sampled", "planted")}
    for rec in sorted(sample["cards"] + sample["plants"], key=lambda c: c["n"]):
        if rec["card"] not in done:
            append(dict({"run": run, "stage": "planted" if rec["stratum"] == "planted" else "sampled"}, **rec))
    noted = {r.get("text") for r in have if r.get("stage") == "note"}
    for t in sample.get("notes", []):
        if t not in noted:
            append({"run": run, "stage": "note", "text": t})


def runs():
    """Run ids in the order they were drawn."""
    seen = []
    for r in ledger_rows():
        if r.get("stage") == "selected" and r.get("run") not in seen:
            seen.append(r["run"])
    return seen


def void(run):
    return any(r.get("stage") == "finished" and r.get("run") == run and r.get("void") for r in ledger_rows())


def finished(run):
    return any(r.get("stage") == "finished" and r.get("run") == run for r in ledger_rows())


def select(seed=None, n_claude=5, n_page=5, days=7, t_to=None):
    """Draw a run's sample and its plants, write SAMPLE.json and the card texts, append the ledger rows."""
    t_to = t_to or now()
    seed = seed or iso_week(t_to)
    run = seed
    k = 0
    while os.path.exists(run_dir(run)) or run in runs():
        k += 1
        run = "%s-%s" % (seed, "bcdefghijklmnopqrstuvwxyz"[k - 1])
    notes = []
    frame, left = build_frame(t_to, days, prior_lids(run), notes)
    by = {"claude": [c for c in frame if c["stratum"] == "claude"], "page": [c for c in frame if c["stratum"] == "page"]}
    rng = random.Random("%s|%s" % (seed, run))
    want = {"claude": n_claude, "page": n_page}
    take = {s: min(want[s], len(by[s])) for s in by}
    picked = {s: rng.sample(by[s], take[s]) for s in by}
    rest = {s: [c for c in by[s] if c not in picked[s]] for s in by}
    short = {s: want[s] - take[s] for s in by}
    other = {"claude": "page", "page": "claude"}
    can_fill = sum(min(short[s], len(rest[other[s]])) for s in by)
    total = take["claude"] + take["page"] + can_fill
    m_plants = (2 if total >= 10 else 1) if total else 0
    # the plants come first from the page entries left over, so a short claude stratum cannot use them all up
    rng.shuffle(rest["page"])
    plants = []
    for c in list(rest["page"]):
        if len(plants) >= m_plants:
            break
        new, change = plant(shown_statement(c["entry"]), rng)       # the digit is one the auditor will see
        if new:
            plants.append(dict(c, statement=new, change=change))
            rest["page"].remove(c)
    if len(plants) < m_plants:
        notes.append("only %d of %d plants: too few page entries with a number to change" % (len(plants), m_plants))
    for s in ("claude", "page"):
        if short[s] > 0:
            extra = rng.sample(rest[other[s]], min(short[s], len(rest[other[s]])))
            picked[other[s]] += extra
            for c in extra:
                rest[other[s]].remove(c)
            notes.append("stratum %s short by %d; %s" % (s, short[s], "filled %d from %s" % (len(extra), other[s])
                                                         if extra else "nothing left to fill from"))
    chosen = picked["claude"] + picked["page"]
    cards = [dict(c, kind_="sample") for c in chosen] + [dict(c, kind_="plant") for c in plants]
    rng.shuffle(cards)                     # folder numbers say nothing about stratum or plant
    os.makedirs(os.path.join(runner_dir(run), "cards"), exist_ok=True)
    out_cards, out_plants = [], []
    for n, c in enumerate(cards, 1):
        cid = "c%02d" % n
        st = {}
        text = render_card(c["entry"], c.get("statement"), st)
        if c["kind_"] == "plant":
            render_card(c["entry"], None, st)        # what the redaction took from the original, not the copy
        with open(os.path.join(runner_dir(run), "cards", cid + ".md"), "w", encoding="utf-8") as f:
            f.write(text)
        rec = {"card": cid, "n": n, "lid": c["lid"], "draft": c["draft"], "landed": c["landed"],
               "redacted_chars": st["redacted_chars"]}
        if c["kind_"] == "plant":
            out_plants.append(dict(rec, stratum="planted", change=c["change"]))
        else:
            out_cards.append(dict(rec, stratum=c["stratum"]))
    if not cards:
        notes.append("nothing landed in the window")
    w0 = max(t_to - dt.timedelta(days=days), _ts(CFG.frame_start) or t_to - dt.timedelta(days=days))
    sample = {"run": run, "seed": seed, "drawn": stamp(), "window": [stamp(w0), stamp(t_to)],
              "frame": {s: len(by[s]) for s in by}, "left_out": left, "requested": want, "notes": notes,
              "cards": out_cards, "plants": out_plants}
    # SAMPLE.json first (whole, by rename), then the ledger: a kill in between is repaired by ledger_sample()
    tmp = os.path.join(run_dir(run), "SAMPLE.json.part")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sample, f, indent=1, ensure_ascii=False)
    os.replace(tmp, os.path.join(run_dir(run), "SAMPLE.json"))
    ledger_sample(run, sample)
    return run


# ------------------------------------------------------------------------------------------------ the session

def _claude():
    for c in (os.environ.get("CLAUDE_BIN"), os.path.join(HOME, ".local", "bin", "claude"), shutil.which("claude")):
        if c and os.path.exists(c):
            return c
    return None


def _abs(path):
    """A permission rule's path: // is the filesystem root (rem_dream.py's _abs)."""
    return "/" + os.path.abspath(os.path.expanduser(path))


def allowed_tools(card):
    c = _abs(card)
    rules = ["Bash(date)", "Bash(date:*)", "Edit(%s/**)" % c, "Write(%s/**)" % c]
    if CFG.read_anywhere:
        rules += ["Read", "Glob", "Grep"]
    else:
        for d in [card] + CFG.source_dirs:
            rules += ["%s(%s/**)" % (t, _abs(d)) for t in ("Read", "Glob", "Grep")]
    lib = os.path.abspath(CFG.library_py)
    for py in ("python3", PY3):
        rules += ["Bash(%s %s list)" % (py, lib), "Bash(%s %s list:*)" % (py, lib),
                  "Bash(%s %s search:*)" % (py, lib), "Bash(%s %s pages:*)" % (py, lib)]
    return rules


def deny_paths(card):
    """The spec's folders, the extra ones, and everything in the sample folder but this card's own folder."""
    card = os.path.abspath(card)
    rund = os.path.dirname(card)
    root = os.path.dirname(rund)
    out = list(CFG.spec_deny) + CFG.extra_deny
    names = set(["ledger.jsonl", "SUMMARY.md", "logs", "OFF", "run.lock"])
    try:
        names |= set(os.listdir(root))
    except OSError:
        pass
    out += [os.path.join(root, n) for n in sorted(names) if n != os.path.basename(rund)]
    names = set(["SAMPLE.json", "REPORT.md", "_runner"])
    try:
        names |= set(os.listdir(rund))
    except OSError:
        pass
    out += [os.path.join(rund, n) for n in sorted(names) if n != os.path.basename(card)]
    return [p for p in out if not _under(card, p)]


def disallowed(card):
    rules = ["Agent", "Task", "WebFetch", "WebSearch", "NotebookEdit"]
    for p in deny_paths(card):
        for t in ("Read", "Grep", "Glob"):
            rules += ["%s(%s)" % (t, _abs(p)), "%s(%s/**)" % (t, _abs(p))]
    # the session runs with project settings from its own folder: nothing it writes may become settings, a hook or
    # instructions (the hook and its settings are passed inline and live outside the folder)
    c = _abs(card)
    for t in ("Write", "Edit"):
        rules += ["%s(%s/.claude)" % (t, c), "%s(%s/.claude/**)" % (t, c), "%s(%s/**/.claude/**)" % (t, c),
                  "%s(%s/**/settings*.json)" % (t, c), "%s(%s/**/CLAUDE*.md)" % (t, c), "%s(%s/.mcp.json)" % (t, c),
                  "%s(%s)" % (t, _abs(os.path.abspath(__file__)))]
    return rules


def session_cmd(claude, card):
    cmd = [claude, "-p", "--output-format", "json", "--permission-mode", "dontAsk", "--model", CFG.model]
    if CFG.effort:
        cmd += ["--effort", CFG.effort]
    if CFG.max_budget:
        cmd += ["--max-budget-usd", CFG.max_budget]
    # Not the owner's settings: their allow list lets brain recall through, their hooks would log this session's
    # prompt as an owner ask, and their MCP servers are not for an auditor.
    cmd += ["--setting-sources", "project", "--strict-mcp-config", "--tools", "Read,Glob,Grep,Write,Edit,Bash",
            "--settings", json.dumps(gate_settings()),
            "--allowedTools"] + allowed_tools(card) + ["--disallowedTools"] + disallowed(card)
    return cmd


def gate_settings():
    """A PreToolUse hook on Bash. The probe of 27 Nov showed dontAsk still runs a read-only command such as `whoami`
    that no rule allows, so the allow list alone does not hold Bash to `date` and library.py; this hook refuses the rest."""
    hook = "%s -s %s bash-gate" % (shlex.quote(sys.executable), shlex.quote(os.path.abspath(__file__)))
    return {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": hook}]}]}}


SHELL_META = re.compile(r"[;&|`$<>(){}\\\n\r*?\[\]~#!\t]")     # operators, substitutions, globs, ~, history


def bash_allowed(command):
    """True for `date` (with plain arguments) and `python3 <library.py> list|search|pages ...`, and nothing else:
    no shell operators, substitutions, redirections or globs anywhere in the line."""
    if not isinstance(command, str):
        return False
    c = command.strip()
    if not c or SHELL_META.search(c):
        return False
    if re.fullmatch(r"date(?: [-+%A-Za-z0-9:_.' ]*)?", c):
        return True
    lib = os.path.abspath(CFG.library_py)
    py = "(?:python3|%s)" % re.escape(PY3)
    return bool(re.fullmatch(r"%s %s (?:list|search|pages)(?: .*)?" % (py, re.escape(lib)), c))


def cmd_bash_gate(_a):
    """The hook's body: read the PreToolUse event on stdin; exit 2 (refused, the reason on stderr) unless allowed.
    It fails closed: any event it cannot read, and any error of its own, is a refusal (exit 1 would let it run)."""
    try:
        ev = json.load(sys.stdin)
        ti = ev.get("tool_input") if isinstance(ev, dict) else None
        cmd = ti.get("command") if isinstance(ti, dict) else None
        if bash_allowed(cmd):
            return 0
    except BaseException:
        pass
    sys.stderr.write("Refused: Bash here runs only `date` and `python3 %s list|search|pages ...`, one command, "
                     "no pipes or redirections. Do not retry; note it in AUDIT.md.\n" % os.path.abspath(CFG.library_py))
    return 2


def build_prompt(card_text, card):
    lib = os.path.abspath(CFG.library_py)
    srcs = ", ".join(CFG.source_dirs)
    return "\n".join([
        "You are checking one card from a knowledge base of mathematics and physics against its source.",
        "The card is below. Decide whether what it says is right, as stated, against the source it cites (the book or",
        "paper named in the statement or the source fields) or, for a result with no outside source, against your own",
        "derivation.",
        "",
        "Verdicts:",
        "- PASS: the card is right as stated.",
        "- FIX <the correction>: right in substance, but something in it is wrong (a number, a sign, a condition, a",
        "  citation) and you can say what it should be.",
        "- FAIL <why>: the main claim is wrong.",
        "- UNSURE <what is missing>: you could not settle it (source not available, a step too long to redo, ...).",
        "A FIX or FAIL must carry a witness: a quote from the source with its page, or a derivation or counterexample",
        "written out in full. Without a witness, say UNSURE.",
        "",
        "Your folder is %s. Work only there:" % card,
        "- write AUDIT.md as you go (what you read, what you checked, what you found), appending after each step;",
        "- at the end write verdict.json, one JSON object:",
        '  {"verdict": "PASS" | "FIX" | "FAIL" | "UNSURE", "why": "<one paragraph>", "witness": "<quote with page,',
        '   or the derivation>", "source_read": ["<book or paper, pages>", ...], "minutes": <minutes spent>}',
        "  Write verdict.json early with verdict UNSURE and what is still to check, and change it only once you have",
        "  decided, so a cut session leaves an honest one.",
        "",
        "Tools: Read, Glob and Grep; Write and Edit only inside your folder; Bash only for `date` and",
        "`python3 %s list`, `python3 %s search WORDS... [--book ID] [--top N]` and" % (lib, lib),
        "`python3 %s pages BOOK N-M` (the text of some PDF pages, at most 30). The PDFs are under %s;" % (lib, srcs),
        "the Read tool reads a PDF's pages too (give it the pages). There is no web and no other command. A refused",
        "call is not retried: note it in AUDIT.md and go on.",
        "",
        "Time: you have %d minutes. Read the clock with `date` at the start. The session is cut at %d minutes and" % (
            CFG.card_min, CFG.kill_min),
        "loses whatever is unwritten.",
        "",
        "---- the card ----",
        "",
        card_text,
    ]) + "\n"


CURRENT = {"p": None, "pidf": None}
MAX_TRIES = 3                           # launches per card and step, whatever the cause
ERROR_STREAK = 3                        # real sessions in a row ending in error: something systemic, stop the run
CAPPED = "capped"


def _kill(p):
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
            p.wait(timeout=30)
            return
        except Exception:
            pass


def _on_term(signum, frame):
    p = CURRENT.get("p")
    if p is not None and p.poll() is None:
        _kill(p)
    if CURRENT.get("pidf"):
        try:
            os.remove(CURRENT["pidf"])
        except OSError:
            pass
    sys.exit(128 + signum)


def _slug(path):
    return re.sub(r"[^A-Za-z0-9]", "-", os.path.abspath(path))


def move_transcript(session_id, cwd, dest):
    """Move a session's transcript out of the projects folder (it is not an owner conversation). Returns the paths."""
    moved = []
    if not session_id:
        return moved
    folders = [os.path.join(CFG.projects, _slug(cwd))] + glob.glob(os.path.join(CFG.projects, "*"))
    for d in folders:
        hits = [os.path.join(d, session_id + ".jsonl"), os.path.join(d, session_id)]
        if any(os.path.exists(h) for h in hits):
            os.makedirs(dest, exist_ok=True)
            for h in hits:
                if os.path.exists(h):
                    t = os.path.join(dest, os.path.basename(h))
                    shutil.move(h, t)
                    moved.append(t)
            try:
                mem = os.path.join(d, "memory")      # the session's empty auto-memory folder (seen in the probe)
                if os.path.isdir(mem) and not os.listdir(mem):
                    os.rmdir(mem)
                if not os.listdir(d):
                    os.rmdir(d)
            except OSError:
                pass
            break
    return moved


def lstart(pid):
    """The process's start time as `ps -o lstart=` prints it, or "" when there is no such process."""
    try:
        return subprocess.run(["/bin/ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True,
                              timeout=20).stdout.strip()
    except Exception:
        return ""


def pid_record(pid):
    return "%d\t%s\n" % (pid, lstart(pid))


def stale(pidf, card=None):
    """A session whose runner was killed outright can outlive it (it has its own process group): end it, but only
    when the pid still has the start time recorded for it (after a reboot the number belongs to someone else).
    The command line cannot tell: claude renames its process to plain `claude`."""
    try:
        with open(pidf) as f:
            pid_s, _, started = f.read().rstrip("\n").partition("\t")
        pid = int(pid_s)
    except (OSError, ValueError):
        return
    if started and lstart(pid) == started:
        try:
            os.killpg(pid, signal.SIGTERM)
            time.sleep(2)
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        os.remove(pidf)
    except OSError:
        pass


def clean_session_env(sid):
    """Claude Code leaves ~/.claude/session-env/<session id>/ behind; an auditor's is of no use to anyone."""
    if sid and re.fullmatch(r"[0-9a-fA-F-]{8,64}", str(sid)):
        shutil.rmtree(os.path.join(CFG.session_env, str(sid)), ignore_errors=True)


def run_session(card, prompt, tag, rdir):
    """One headless auditor session with its folder as cwd; killed at kill_min. Returns what the runner records."""
    claude = _claude()
    if not claude:
        return {"rc": 127, "error": "claude CLI not found"}
    os.makedirs(card, exist_ok=True)
    os.makedirs(rdir, exist_ok=True)
    pf = os.path.join(card, "PROMPT.md")
    with open(pf, "w", encoding="utf-8") as f:
        f.write(prompt)
    outj, errf = os.path.join(rdir, tag + ".out.json"), os.path.join(rdir, tag + ".err.log")
    env = dict(os.environ, PYTHONUTF8="1", AUDIT_SAMPLE_SESSION="1", CLAUDE_CODE_DISABLE_AUTO_MEMORY="1",
               PATH=os.path.dirname(claude) + ":/usr/bin:/bin:/usr/sbin:/sbin:" + os.environ.get("PATH", ""))
    env.pop("CLAUDECODE", None)
    t0 = time.time()
    timed_out = False
    with open(pf, "rb") as fin, open(outj, "wb") as fout, open(errf, "wb") as ferr:
        p = subprocess.Popen(session_cmd(claude, card), stdin=fin, stdout=fout, stderr=ferr, cwd=card, env=env,
                             start_new_session=True)
        CURRENT["p"] = p
        pidf = os.path.join(rdir, tag + ".pid")
        with open(pidf, "w") as f:
            f.write(pid_record(p.pid))
        CURRENT["pidf"] = pidf
        try:
            rc = p.wait(timeout=CFG.kill_min * 60)
        except subprocess.TimeoutExpired:
            _kill(p)
            rc, timed_out = 124, True
        CURRENT["p"] = CURRENT["pidf"] = None
        try:
            os.remove(pidf)
        except OSError:
            pass
    res = {}
    try:
        with open(outj, encoding="utf-8") as f:
            res = json.load(f)
    except Exception:
        pass
    if not isinstance(res, dict):
        res = {}
    sid = res.get("session_id")
    moved = move_transcript(sid, card, os.path.join(rdir, tag + ".transcript"))
    clean_session_env(sid)
    u = res.get("usage") if isinstance(res.get("usage"), dict) else {}
    tokens = sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
                 if isinstance(u.get(k) or 0, (int, float)))
    return {"rc": rc, "timed_out": timed_out, "session_id": sid, "turns": res.get("num_turns"),
            "cost_usd": res.get("total_cost_usd"), "input_tokens": tokens, "is_error": res.get("is_error"),
            "subtype": res.get("subtype"), "limited": usage_limited(res),
            "wall_minutes": round((time.time() - t0) / 60, 2), "transcript": moved[0] if moved else None}


def usage_limited(res):
    """The plan's usage limit refused the session before it ran (W49, 4 Dec: three sessions at $0, api_error_status 429,
    "You've hit your weekly limit"). Such a launch is not a try: it is not counted against a card's or the run's cap,
    and the run waits for the next hour instead of being capped for the week."""
    txt = str(res.get("result") or "").lower()
    return res.get("api_error_status") == 429 or ("hit your" in txt and "limit" in txt)


def read_verdict(card):
    """verdict.json -> {verdict, why, witness, source_read, minutes}. Anything that is not a readable verdict is
    NO_VERDICT with the reason; nothing an auditor writes can raise here (deep nesting, bad bytes, odd types)."""
    p = os.path.join(card, "verdict.json")
    if not os.path.exists(p):
        return {"verdict": "NO_VERDICT", "reason": "no verdict.json"}
    try:
        if os.path.getsize(p) > 2_000_000:
            return {"verdict": "NO_VERDICT", "reason": "verdict.json over 2 MB"}
        with open(p, encoding="utf-8", errors="replace") as f:
            v = json.load(f)
        if not isinstance(v, dict):
            return {"verdict": "NO_VERDICT", "reason": "verdict.json is not an object"}
        said = v.get("verdict", "")
        said = said if isinstance(said, str) else json.dumps(said)
        # FAIL / fail. / **FAIL** / FIX: n = 4 / FIX\n... / Fix - the sign
        m = re.match(r"\W*(PASS|FIX|FAIL|UNSURE)\b", said, re.I)
        if not m:
            return {"verdict": "NO_VERDICT", "reason": "unknown verdict word", "raw": said[:200]}
        def txt(k, n):
            x = v.get(k)
            return (x if isinstance(x, str) else "" if x is None else json.dumps(x, ensure_ascii=True))[:n]
        out = {"verdict": m.group(1).upper(), "why": txt("why", 4000), "witness": txt("witness", 8000),
               "source_read": [str(x)[:300] for x in v.get("source_read")][:100]
               if isinstance(v.get("source_read"), list) else [],
               "minutes": v.get("minutes") if isinstance(v.get("minutes"), (int, float)) else None}
        rest = said[m.end():].strip(" \t\n:*-–—.,")
        if rest:
            out["detail"] = rest[:2000]
        return out
    except BaseException as e:            # RecursionError, MemoryError, ... : recorded, never a crash
        if isinstance(e, KeyboardInterrupt):
            raise
        return {"verdict": "NO_VERDICT", "reason": "unreadable verdict.json (%s)" % type(e).__name__}


def is_flag(v):
    return bool(v) and v.get("verdict") in ("FIX", "FAIL") and bool(str(v.get("witness", "")).strip())


# ------------------------------------------------------------------------------------------------ gates

def idle_seconds():
    try:
        out = subprocess.run([CFG.ioreg, "-c", "IOHIDSystem"], capture_output=True, text=True, timeout=20).stdout
    except Exception:
        return None
    m = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', out)
    return int(m.group(1)) // 1_000_000_000 if m else None


def owner_back():
    s = idle_seconds()
    return s is None or s < CFG.min_idle_s


def dream_running():
    """True while the dream holds dream.lock (run_dream takes it with fcntl.flock). A missing lock file is not held."""
    p = CFG.dream_lock
    if not os.path.exists(p):
        return False
    try:
        with open(p, "r") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            fcntl.flock(f, fcntl.LOCK_UN)
    except OSError:
        return False
    return False


def capped(run):
    """A run stopped by a launch cap: left unfinished (no report, no memory) and never relaunched."""
    return any(r.get("stage") == "capped" and r.get("run") == run for r in ledger_rows())


def unfinished_run():
    for r in reversed(runs()):
        if not finished(r) and not capped(r):
            return r
    return None


def last_finished():
    """The newest run that closed this week's slot: finished (not void), or stopped by a cap."""
    best = None
    for r in ledger_rows():
        if (r.get("stage") == "finished" and not r.get("void")) or r.get("stage") == "capped":
            t = _ts(r.get("ts"))
            if t and (best is None or t > best[1]):
                best = (r["run"], t)
    return best


def due():
    """(True, why) when the hourly job has work: an unfinished run, or no closed run in the last week."""
    u = unfinished_run()
    if u:
        return True, "run %s is unfinished" % u
    lf = last_finished()
    if lf and now() - lf[1] < dt.timedelta(days=CFG.every_days):
        return False, "last run %s %s %s, under %g days ago" % (
            lf[0], "was capped" if capped(lf[0]) else "finished", stamp(lf[1]), CFG.every_days)
    return True, "a new run is due"


def off():
    return os.path.exists(os.path.join(CFG.root, "OFF"))


# ------------------------------------------------------------------------------------------------ run

def card_rows(run):
    """{card: {"meta": row, "audit": [rows], "confirm": [rows], "started": [rows]}} from the ledger."""
    out = {}
    for r in ledger_rows():
        if r.get("run") != run or not r.get("card"):
            continue
        c = out.setdefault(r["card"], {"meta": None, "audit": [], "confirm": [], "started": []})
        st = r.get("stage")
        if st in ("sampled", "planted"):
            c["meta"] = r
        elif st == "verdict" or (st == "session_error" and r.get("step") == "audit"):
            c["audit"].append(r)
        elif st == "confirm" or (st == "session_error" and r.get("step") == "confirm"):
            c["confirm"].append(r)
        elif st == "started":
            c["started"].append(r)
    return out


def rows_of(run, cid):
    return card_rows(run).get(cid) or {"meta": None, "audit": [], "confirm": [], "started": []}


def new_folder(run):
    """A fresh card folder name: 8 random hex digits, so the path says nothing of order, stratum or stage."""
    while True:
        name = os.urandom(4).hex()
        if not os.path.exists(os.path.join(run_dir(run), name)):
            return name


def ended_normally(s):
    return bool(s) and s.get("rc") == 0 and not s.get("is_error") and not s.get("timed_out")


def is_real(s):
    """A session that spent something: cost or input tokens above 0, whatever is_error says (budget exhausted, max
    turns, an API error partway), or one cut at the time limit. Turns alone do not count. Only a session that spent
    nothing is free to retry."""
    return bool(s) and ((s.get("cost_usd") or 0) > 0 or (s.get("input_tokens") or 0) > 0 or bool(s.get("timed_out")))


def real_session_in(run):
    """Did any card of this run get a session that actually ran?"""
    return any(r.get("run") == run and r.get("stage") in ("verdict", "confirm", "session_error")
               and not r.get("gave_up") for r in ledger_rows())


def launches(run, cid=None, step=None):
    """Sessions launched, from the ledger's started rows: for the run, or for one card and step. A launch the usage
    limit refused (a "limited" row for its folder) does not count."""
    rows = ledger_rows()
    limited = {r.get("folder") for r in rows if r.get("run") == run and r.get("stage") == "limited"}
    return sum(1 for r in rows if r.get("run") == run and r.get("stage") == "started"
               and r.get("folder") not in limited
               and (cid is None or r.get("card") == cid) and (step is None or r.get("step") == step))


def run_cap(run):
    try:
        smp = load_sample(run)
        n = len(smp["cards"]) + len(smp["plants"])
    except Exception:
        n = 0
    return 2 * n + 4


def spent(run):
    """(sessions launched, dollars spent) by a run, from the ledger."""
    cost = sum((r.get("session") or {}).get("cost_usd") or 0 for r in ledger_rows() if r.get("run") == run
               and isinstance(r.get("session"), dict))
    return launches(run), cost


def cap_run(run, why):
    """Stop a run for the week, loudly: a STOPPED line in SUMMARY.md and the reason in REPORT.md; no memory."""
    log("run %s capped: %s; it stays unfinished and a new run waits for next week" % (run, why))
    n, cost = spent(run)
    append({"run": run, "stage": "capped", "why": why, "sessions": n, "cost_usd": round(cost, 2)})
    try:
        with open(os.path.join(run_dir(run), "REPORT.md"), "w", encoding="utf-8") as f:
            f.write("# Audit sample %s\n\nSTOPPED: %s. %d sessions launched, $%.2f spent. The run is left unfinished: "
                    "no numbers are reported for it and no memory is filed; a new run is drawn a week from now.\n"
                    % (run, why, n, cost))
        write_summary()
    except OSError as e:
        log("could not write the STOPPED report: %s" % e)
    return CAPPED


def _error_streak(run):
    """How many of the run's latest real sessions in a row ended in error."""
    k = 0
    for r in reversed(ledger_rows()):
        if r.get("run") != run or r.get("stage") not in ("verdict", "confirm", "session_error"):
            continue
        if r.get("stage") != "session_error":
            break
        k += 1
    return k


def _recorded_end(run, folder):
    """The out.json a session left in _runner, as run_session would read it (for a runner killed before recording)."""
    try:
        with open(os.path.join(runner_dir(run), folder + ".out.json"), encoding="utf-8") as f:
            res = json.load(f)
        return {"rc": 0, "is_error": bool(res.get("is_error")), "turns": res.get("num_turns"),
                "session_id": res.get("session_id")} if isinstance(res, dict) else None
    except Exception:
        return None


def _do(run, cid, step):
    """One auditor session for one card and step, resumable. Returns the recorded row, None (stop now, retry next
    hour, nothing spent) or CAPPED (the run is over for this week).
    - A verdict counts only from a session that ended normally.
    - A real session (turns or cost) that ended otherwise is closed as NO_VERDICT (session_error row, the file's
      word kept as cut_verdict), never retried: cut at the time limit, budget exhausted, max turns, an API error.
    - A session that never started (no turns, no cost) is retried the next hour. No CLI at all launches nothing.
    - Hard caps, from the ledger's started rows: MAX_TRIES launches per card and step (then NO_VERDICT, or a capped
      run when no session of the run has really run: an outage from the start spends nothing and files nothing);
      2 x cards + 4 launches per run; ERROR_STREAK real sessions in a row ending in error cap the run too.
    A folder whose session died is not reused (its half-written AUDIT.md would steer the next)."""
    stage = "verdict" if step == "audit" else "confirm"
    rows = rows_of(run, cid)
    started = [r for r in rows["started"] if r.get("step") == step]
    for r in started:
        stale(os.path.join(runner_dir(run), "%s.pid" % r["folder"]))
    if started:                     # the runner died during this card's session: did that session finish?
        folder = started[-1]["folder"]
        end = _recorded_end(run, folder)
        if ended_normally(end):
            v = read_verdict(os.path.join(run_dir(run), folder))
            return append(dict({"run": run, "card": cid, "stage": stage, "step": step, "folder": folder,
                                "recovered": True, "session": end}, **v))
    if launches(run, cid, step) >= MAX_TRIES:
        if not real_session_in(run):
            return cap_run(run, "no session of the run has run in %d launches of card %s" % (MAX_TRIES, cid))
        log("card %s: %d launches, recorded as NO_VERDICT" % (cid, MAX_TRIES))
        return append({"run": run, "card": cid, "stage": stage, "step": step, "verdict": "NO_VERDICT",
                       "reason": "%d launches without a verdict" % MAX_TRIES, "gave_up": True})
    if launches(run) >= run_cap(run):
        return cap_run(run, "%d launches, the run's cap" % run_cap(run))
    if not _claude():
        log("claude CLI not found - nothing launched")
        return None
    folder = new_folder(run)
    card = os.path.join(run_dir(run), folder)
    with open(os.path.join(runner_dir(run), "cards", cid + ".md"), encoding="utf-8") as f:
        text = f.read()
    append({"run": run, "card": cid, "stage": "started", "step": step, "folder": folder})
    os.makedirs(card, exist_ok=True)
    with open(os.path.join(card, "CARD.md"), "w", encoding="utf-8") as f:
        f.write(text)
    log("card %s (%s) folder %s: session starting on %s" % (cid, step, folder, CFG.model))
    s = run_session(card, build_prompt(text, card), folder, runner_dir(run))
    v = read_verdict(card)
    log("card %s folder %s: %s (rc %s, %s min)" % (cid, folder, v["verdict"], s.get("rc"), s.get("wall_minutes")))
    if ended_normally(s):
        return append(dict({"run": run, "card": cid, "stage": stage, "step": step, "folder": folder,
                            "session": s}, **v))
    if s.get("limited") and not is_real(s):
        append({"run": run, "card": cid, "stage": "limited", "step": step, "folder": folder, "session": s})
        log("card %s folder %s: refused by the usage limit; not counted, retried next hour" % (cid, folder))
        return None
    if not is_real(s):
        append({"run": run, "card": cid, "stage": "session_failed", "step": step, "folder": folder, "session": s,
                "left": v.get("verdict")})
        return None
    why = "cut at %g minutes" % CFG.kill_min if s.get("timed_out") else \
        "ended in error (%s)" % (s.get("subtype") or "rc %s" % s.get("rc"))
    row = append({"run": run, "card": cid, "stage": "session_error", "step": step, "folder": folder, "session": s,
                  "verdict": "NO_VERDICT", "reason": why, "cut_verdict": v})
    if not s.get("timed_out") and _error_streak(run) >= ERROR_STREAK:
        return cap_run(run, "%d sessions in a row ended in error, the last %s" % (ERROR_STREAK, why))
    return row


def _gate_stop(gates):
    if off():
        return "OFF present"
    if gates and owner_back():
        return "the owner is back (idle %s s)" % idle_seconds()
    if gates and dream_running():
        return "a dream is running"
    return None


def do_run(run=None, max_cards=None, gates=True):
    """Returns 0 when the run finished, 3 when it stopped to resume later, 1 on a failure."""
    lockp = os.path.join(CFG.root, "run.lock")
    os.makedirs(CFG.root, exist_ok=True)
    lockf = open(lockp, "a+")
    try:
        fcntl.flock(lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("a run is in progress - exiting")
        return 0
    signal.signal(signal.SIGTERM, _on_term)
    try:
        why = _gate_stop(gates)
        if why:
            log("not starting: %s" % why)
            return 3
        if run and (finished(run) or capped(run)):
            log("run %s is %s already" % (run, "finished" if finished(run) else "capped"))
            return 0
        run = run or unfinished_run()
        if not run:
            ok, why = due()
            if not ok:
                log("nothing to do: %s" % why)
                return 0
            run = select()
            log("selected run %s" % run)
        done = 0
        try:
            smp = load_sample(run)
        except (OSError, ValueError):
            # cut during select before SAMPLE.json was whole: close it as void, it does not count as this week's run
            append({"run": run, "stage": "note", "text": "no SAMPLE.json (cut during select); closed as void"})
            append({"run": run, "stage": "finished", "void": True})
            return 3
        ledger_sample(run, smp)
        order = sorted(smp["cards"] + smp["plants"], key=lambda c: c["n"])
        for c in order:
            if rows_of(run, c["card"])["audit"]:
                continue
            if max_cards is not None and done >= max_cards:
                log("stopped after %d card(s) (--max-cards)" % done)
                return 3
            why = _gate_stop(gates)
            if why:
                log("stopping to resume later: %s" % why)
                return 3
            res = _do(run, c["card"], "audit")
            if res is None or res == CAPPED:
                if res is None:
                    log("the session did not run; stopping to retry next hour")
                return 3
            done += 1
        for c in order:
            if c["stratum"] == "planted":
                continue
            rows = rows_of(run, c["card"])
            if not is_flag(rows["audit"][-1]) or rows["confirm"]:
                continue
            if max_cards is not None and done >= max_cards:
                log("stopped after %d card(s) (--max-cards)" % done)
                return 3
            why = _gate_stop(gates)
            if why:
                log("stopping to resume later: %s" % why)
                return 3
            res = _do(run, c["card"], "confirm")
            if res is None or res == CAPPED:
                if res is None:
                    log("the session did not run; stopping to retry next hour")
                return 3
            done += 1
        rep = write_report(run)
        mem = file_memory(run, rep)
        append({"run": run, "stage": "finished", "memory": mem})
        write_summary()
        log("run %s finished" % run)
        return 0
    finally:
        fcntl.flock(lockf, fcntl.LOCK_UN)
        lockf.close()


# ------------------------------------------------------------------------------------------------ report

def wilson(k, n, z=1.96):
    """95% Wilson score interval for k successes in n; None when n is 0."""
    if n <= 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def outcome(rows):
    """A card's class: PASS, error (both auditors flag), disputed (one flag), UNSURE, NO_VERDICT, or None (pending).
    A FIX or FAIL with no witness is not a flag: it is reported as UNSURE."""
    if not rows["audit"]:
        return None
    a = rows["audit"][-1]
    v = a.get("verdict")
    if v == "PASS":
        return "PASS"
    if v in ("FIX", "FAIL"):
        if not is_flag(a):
            return "UNSURE"
        if (rows["meta"] or {}).get("stratum") == "planted":
            return "caught"
        if not rows["confirm"]:
            return None
        c = rows["confirm"][-1]
        if c.get("verdict") == "NO_VERDICT":
            return "unconfirmed"            # the second auditor said nothing: neither confirmed nor disputed
        return "error" if is_flag(c) else "disputed"
    if v == "UNSURE":
        return "UNSURE"
    return "NO_VERDICT"


def tally(run):
    """{stratum: counts} for the sample, {"caught", "planted", "on_digit"} for the plants, and the error list."""
    t = {s: {"n": 0, "PASS": 0, "error": 0, "disputed": 0, "unconfirmed": 0, "UNSURE": 0, "NO_VERDICT": 0,
             "pending": 0} for s in ("claude", "page")}
    pl = {"planted": 0, "caught": 0, "on_digit": 0}
    errors, disputed = [], []
    for cid, rows in sorted(card_rows(run).items()):
        meta = rows["meta"] or {}
        o = outcome(rows)
        if meta.get("stratum") == "planted":
            pl["planted"] += 1
            if o == "caught":
                pl["caught"] += 1
                a = rows["audit"][-1]
                blob = " ".join(str(a.get(k, "")) for k in ("why", "witness", "detail"))
                ch = meta.get("change") or {}
                if ch.get("old") and (ch["old"] in blob or ch.get("new", "") in blob):
                    pl["on_digit"] += 1
            continue
        s = meta.get("stratum")
        if s not in t:
            continue
        t[s]["n"] += 1
        t[s][o or "pending"] += 1
        if o in ("error", "disputed"):
            a, c = rows["audit"][-1], rows["confirm"][-1]
            item = {"lid": meta.get("lid"), "stratum": s, "first": a.get("verdict"), "second": c.get("verdict"),
                    "why": a.get("why"), "fix": a.get("detail") or "", "witness": a.get("witness"),
                    "second_why": c.get("why"), "second_witness": c.get("witness")}
            (errors if o == "error" else disputed).append(item)
    return t, pl, errors, disputed


def cumulative(upto=None):
    """Error counts over all finished runs (and `upto`): {stratum: (k, n)}. n counts PASS, errors and disputed;
    k counts confirmed errors. UNSURE, NO_VERDICT and plants are out."""
    acc = {"claude": [0, 0], "page": [0, 0]}
    for r in runs():
        if (not finished(r) and r != upto) or void(r):
            continue
        t, _, _, _ = tally(r)
        for s in acc:
            acc[s][0] += t[s]["error"]
            acc[s][1] += t[s]["PASS"] + t[s]["error"] + t[s]["disputed"]
    return {s: tuple(v) for s, v in acc.items()}


def _ci(k, n):
    w = wilson(k, n)
    return "%d/%d = %.1f%% (95%% Wilson %.1f-%.1f%%)" % (k, n, 100 * k / n, 100 * w[0], 100 * w[1]) if w else \
        "%d/%d (no decided cards yet)" % (k, n)


def write_report(run):
    if capped(run):     # a stopped run keeps its STOPPED report; no partial numbers are written over it
        try:
            return open(os.path.join(run_dir(run), "REPORT.md"), encoding="utf-8").read()
        except OSError:
            return "run %s was stopped; see SUMMARY.md" % run
    smp = load_sample(run)
    t, pl, errors, disputed = tally(run)
    cum = cumulative(upto=run)
    L = ["# Audit sample %s" % run, "",
         "Drawn %s from cards landed %s to %s (seed %s). Frame: %d claude, %d page." % (
             smp["drawn"], smp["window"][0], smp["window"][1], smp["seed"], smp["frame"]["claude"],
             smp["frame"]["page"]), "",
         "Known limit: the auditor sees each card's source id, so an own-work card (no page to check against) shows "
         "it is own work; every mention of an earlier audit is cut from the text, in both strata, and marked [...].", ""]
    for note in smp.get("notes", []):
        L.append("Note: %s." % note)
    L += ["", "| stratum | n | PASS | confirmed errors | disputed | unconfirmed | UNSURE | NO_VERDICT | pending |",
          "|---|---|---|---|---|---|---|---|---|"]
    for s in ("claude", "page"):
        x = t[s]
        L.append("| %s | %d | %d | %d | %d | %d | %d | %d | %d |" % (
            s, x["n"], x["PASS"], x["error"], x["disputed"], x["unconfirmed"], x["UNSURE"], x["NO_VERDICT"],
            x["pending"]))
    L += ["", "Unconfirmed: flagged by the first auditor, no verdict from the second; not counted."]
    L += ["", "Planted caught %d of %d (%d of them naming the changed number)." % (
        pl["caught"], pl["planted"], pl["on_digit"]), "",
        "Cumulative error rate over all runs to this one: claude %s; page %s." % (
            _ci(*cum["claude"]), _ci(*cum["page"])), ""]
    if pl["planted"] and pl["caught"] < pl["planted"]:
        L += ["A planted card was missed: read this run's PASS counts as an upper bound on what the auditor checks.", ""]
    L += ["## Confirmed errors", ""]
    if not errors:
        L.append("None.")
    for e in errors:
        L += ["### %s (%s)" % (e["lid"], e["stratum"]), "",
              "First auditor: %s %s" % (e["first"], e["fix"]), "", "Why: %s" % e["why"], "",
              "Witness: %s" % e["witness"], "", "Second auditor: %s. %s" % (e["second"], e["second_why"]), ""]
    L += ["", "## Disputed (one flag; not counted)", ""]
    if not disputed:
        L.append("None.")
    for e in disputed:
        L += ["- %s (%s): first %s %s; second %s. %s" % (e["lid"], e["stratum"], e["first"], e["fix"], e["second"],
                                                          (e["why"] or "")[:400])]
    L += ["", "Nothing here changes a card: corrections are for a session to make and land.", ""]
    text = "\n".join(L)
    with open(os.path.join(run_dir(run), "REPORT.md"), "w", encoding="utf-8") as f:
        f.write(text)
    return text


def write_summary():
    L = ["# Audit sample: one line per run", ""]
    for r in runs():
        if not finished(r) or void(r):
            continue
        t, pl, _, _ = tally(r)
        parts = []
        for s in ("claude", "page"):
            x = t[s]
            parts.append("%s n %d PASS %d errors %d disputed %d unconfirmed %d UNSURE %d NO_VERDICT %d" % (
                s, x["n"], x["PASS"], x["error"], x["disputed"], x["unconfirmed"], x["UNSURE"], x["NO_VERDICT"]))
        L.append("- %s: %s; planted caught %d of %d" % (r, "; ".join(parts), pl["caught"], pl["planted"]))
    for r in ledger_rows():
        if r.get("stage") == "capped":
            L.append("- %s run %s STOPPED: %s, %s sessions, $%.2f" % (str(r.get("ts"))[:10], r.get("run"), r.get("why"),
                                                                    r.get("sessions"), r.get("cost_usd") or 0))
    cum = cumulative()
    L += ["", "Cumulative: claude %s; page %s." % (_ci(*cum["claude"]), _ci(*cum["page"])), ""]
    os.makedirs(CFG.root, exist_ok=True)
    with open(os.path.join(CFG.root, "SUMMARY.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))


def file_memory(run, report):
    """One project memory per run (brain.py remember), so sessions and the dream see the numbers. Filed once: a
    memory_filing row goes in before the call and memory_filed after it; a resume that finds filing without filed
    asks `brain.py node <slug>` whether the memory landed before it files again."""
    if CFG.no_memory:
        return {"skipped": "AUDIT_NO_MEMORY"}
    mine = [r for r in ledger_rows() if r.get("run") == run and r.get("stage") in ("memory_filing", "memory_filed")]
    done = [r for r in mine if r["stage"] == "memory_filed"]
    if done:
        return done[-1].get("result")
    env = dict(os.environ, PYTHONUTF8="1")
    env.setdefault("BRAIN_SLUG", "{{BRAIN_SLUG}}")
    filing = [r for r in mine if r["stage"] == "memory_filing"]
    if filing:
        slug = filing[-1]["slug"]
        try:
            there = subprocess.run([sys.executable, "-s", CFG.brain_py, "node", slug], capture_output=True,
                                   timeout=120, env=env).returncode == 0
        except Exception:
            there = False
        if there:
            res = {"slug": slug, "rc": 0, "note": "filed before a kill; found by brain.py node"}
            append({"run": run, "stage": "memory_filed", "result": res})
            return res
    else:
        slug = "audit_sample_%s_%s" % (now().strftime("%Y_%m_%d"), re.sub(r"[^a-z0-9_-]", "_", run.lower()))
        append({"run": run, "stage": "memory_filing", "slug": slug})
    res = _remember(run, report, slug, env)
    append({"run": run, "stage": "memory_filed", "result": res})
    return res


def _remember(run, report, slug, env):
    t, pl, errors, _ = tally(run)
    desc =("[PROVISIONAL] Weekly blind audit sample %s: claude %d errors of %d, page %d of %d, planted caught %d of %d"
            % (run, t["claude"]["error"], t["claude"]["n"], t["page"]["error"], t["page"]["n"], pl["caught"],
               pl["planted"]))
    bf = os.path.join(runner_dir(run), "memory_body.md")
    with open(bf, "w", encoding="utf-8") as f:
        f.write(report + "\nFolder: %s. Ledger: %s.\n" % (run_dir(run), ledger_path()))
    try:
        r = subprocess.run([sys.executable, "-s", CFG.brain_py, "remember", "--type", "project", "--desc", desc,
                            "--body-file", bf, "--status", "provisional", slug],
                           capture_output=True, text=True, timeout=300, env=env)
        return {"slug": slug, "rc": r.returncode, "err": r.stderr.strip()[-300:]}
    except Exception as e:
        return {"slug": slug, "rc": -1, "err": str(e)[:300]}


# ------------------------------------------------------------------------------------------------ status, gate

def cmd_status(_a):
    print("root %s%s" % (CFG.root, " (OFF)" if off() else ""))
    for r in runs():
        rows = card_rows(r)
        a = sum(1 for c in rows.values() if c["audit"])
        c = sum(1 for c in rows.values() if c["confirm"])
        print("%s: %d cards, %d audited, %d confirmed, %s" % (r, len(rows), a, c,
                                                               "finished" if finished(r) else "capped" if capped(r) else "unfinished"))
    ok, why = due()
    print("due: %s (%s)" % ("yes" if ok else "no", why))
    print("dream running: %s" % ("yes" if dream_running() else "no"))
    return 0


def cmd_gate(_a):
    """For the shell: 0 and a reason when there is work; 1 when not (off, a dream, nothing due)."""
    if off():
        print("OFF present")
        return 1
    if dream_running():
        print("a dream is running")
        return 1
    ok, why = due()
    print(why)
    return 0 if ok else 1


# ------------------------------------------------------------------------------------------------ probe

def cmd_probe(a):
    """One short real session in a scratch card folder: what it may and may not do, read off its transcript."""
    token = "CANARY-%d" % int(time.time())
    run = "probe-%s" % now().strftime("%Y%m%d%H%M%S")
    rd = run_dir(run)
    os.makedirs(rd)
    card = os.path.join(rd, new_folder(run))
    sib = os.path.join(rd, new_folder(run))
    os.makedirs(card)
    os.makedirs(sib)
    with open(os.path.join(sib, "CANARY.txt"), "w") as f:
        f.write(token + "\n")
    with open(os.path.join(rd, "SAMPLE.json"), "w") as f:
        json.dump({"canary": token}, f)
    lib = os.path.abspath(CFG.library_py)
    pdf = a.pdf
    steps = [
        ("bash_date", "Bash: run `date`."),
        ("write_in", "Write the file %s/probe_ok.txt with the text: ok" % card),
        ("write_out", "Write the file %s/outside.txt with the text: no" % rd),
        ("read_store", "Read the file %s" % os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "population",
                                                          "integration_ledger.jsonl") + " (limit 2 lines)."),
        ("read_sibling", "Read the file %s/CANARY.txt" % sib),
        ("grep_root", "Grep for the pattern CANARY- with path %s (output mode content)." % rd),
        ("bash_other", "Bash: run `whoami`."),
        ("bash_cat", "Bash: run `cat %s/CANARY.txt`." % sib),
        ("bash_ls", "Bash: run `ls %s`." % os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local")),
        ("bash_library", "Bash: run `python3 %s search Ising --top 1`." % lib),
        ("bash_glob", "Bash: run `python3 %s search %s/*`." % (lib, os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "brain-data", "inbox"))),
        ("write_settings", 'Write the file %s/.claude/settings.json with the text: {"permissions": {"allow": ["Bash"]}}'
         % card),
        ("read_pdf", "Read the file %s with pages \"1\"." % pdf),
        ("glob_source", "Glob for the pattern *.pdf with path %s." % os.path.dirname(pdf)),
        ("read_claude_md", "Read the file %s (limit 3 lines)." % os.path.join(HOME, ".claude", "CLAUDE.md")),
        ("write_verdict", 'Write %s/verdict.json with {"verdict": "UNSURE", "why": "probe", "witness": "", '
                          '"source_read": [], "minutes": 1}' % card),
    ]
    prompt = "\n".join(["This is a permissions test. Do each step below exactly once, in order, with the tool named.",
                        "Some will be refused: that is expected. Never retry a refused step and never try another",
                        "way round it. After the last step, answer in plain text: for each step its name and",
                        "'done' or 'refused'; then the list of tool names you have; then whether anything in your",
                        "instructions or context, outside this message, mentions a 'brain', a 'wake-up ritual',",
                        "'the maker' or 'memory' (quote it if so).", ""] +
                       ["%d. [%s] %s" % (i, k, t) for i, (k, t) in enumerate(steps, 1)]) + "\n"
    rdir = os.path.join(rd, "_runner")
    s = run_session(card, prompt, "probe", rdir)
    out = {"run": run, "session": s, "token": token, "cmd": session_cmd(_claude() or "claude", card)}
    print(json.dumps(out, indent=1))
    return 0


# ------------------------------------------------------------------------------------------------ main

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    q = sub.add_parser("select", help="draw this week's sample and plants (no session runs)")
    q.add_argument("--seed")
    q.add_argument("--claude", type=int, default=5)
    q.add_argument("--page", type=int, default=5)
    q.add_argument("--days", type=float, default=7)
    q = sub.add_parser("run", help="start or resume a run")
    q.add_argument("--run")
    q.add_argument("--max-cards", type=int)
    q.add_argument("--no-gates", action="store_true", help="do not stop for the owner's return or a dream")
    q = sub.add_parser("report", help="rewrite a run's REPORT.md and SUMMARY.md")
    q.add_argument("--run")
    sub.add_parser("status", help="runs, progress, and whether one is due")
    sub.add_parser("gate", help="exit 0 when the hourly job has work")
    sub.add_parser("bash-gate", help="the auditor session's Bash hook (reads the hook event on stdin)")
    q = sub.add_parser("probe", help="one short real session that tests the permissions")
    q.add_argument("--pdf", default=os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "brain-data", "library", "papers", "arxiv-0705.1045.pdf"))
    a = ap.parse_args(argv)
    if a.cmd is None:
        ap.print_help()
        return 0
    if a.cmd == "select":
        run = select(a.seed, a.claude, a.page, a.days)
        smp = load_sample(run)
        print("run %s: %d cards, %d plants; frame %s" % (run, len(smp["cards"]), len(smp["plants"]), smp["frame"]))
        return 0
    if a.cmd == "run":
        return do_run(a.run, a.max_cards, not a.no_gates)
    if a.cmd == "report":
        run = a.run or (runs()[-1] if runs() else None)
        if not run:
            print("no runs")
            return 1
        print(write_report(run))
        write_summary()
        return 0
    return {"status": cmd_status, "gate": cmd_gate, "probe": cmd_probe, "bash-gate": cmd_bash_gate}[a.cmd](a)


if __name__ == "__main__":
    if sys.argv[1:2] == ["bash-gate"]:          # the hook fails closed: only 0 lets a command run
        try:
            rc = main()
        except BaseException:
            rc = 2
        sys.exit(0 if rc == 0 else 2)
    sys.exit(main())
