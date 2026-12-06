#!/usr/bin/env python3
"""resume_checkpoint.py - a cross-reset breadcrumb (Altmann & Trafton, "memory for goals": a suspended
goal's activation decays across an interruption, and resumption is far cheaper when you left an
environmental pointer back into it).

Written on Stop, read first by the wake ritual, so a session that got compacted, crashed, or is brand
new picks up the thread it was mid-way through instead of cold-starting. Records the active work clock
(if any) and the gist of the last turn. Overwrites each turn - it's always the latest checkpoint.

Lives in the dreaming STATE dir, not the memory corpus, so the dream / salience / index never treat it
as a memory. Never blocks (writes a file, emits nothing). Fail-safe silent.
"""
import sys, os, io, json, re, time

HOME = os.path.expanduser("~")
DREAMING = os.path.dirname(os.path.abspath(__file__))
# RESUME_STATE_DIR: test seam (mirrors WORK_TIMER_STATE in work_timer.py). A fixture run without it
# overwrites the fleet's live RESUME.md - which happened 2026-07-09; point tests here instead.
STATE_DIR = os.environ.get("RESUME_STATE_DIR", DREAMING)
OUT = os.path.join(STATE_DIR, "RESUME.md")
INTENTIONS = os.path.join(DREAMING, "INTENTIONS.md")

# Five features brought back from brain-framework-public (this file as it stood before a2eee0cd6, 30 Oct - 2 Nov),
# without its offset cache: the Stop payload's final message, the refusal line, per-session intentions and clock,
# the stricter DEFER_RE, and the "Previously" line. Each has an off switch (=0); RESUME_EXTRAS=0 turns all five off,
# which writes exactly what this file wrote before they came back.
_EXTRAS = os.environ.get("RESUME_EXTRAS") != "0"


def _on(name):
    return _EXTRAS and os.environ.get(name) != "0"


FINAL_MSG = _on("STOP_FINAL_MSG")          # registry_refresh reads the same switch
REFUSALS = _on("RESUME_REFUSALS")
PER_SESSION = _on("RESUME_PER_SESSION")
DEFER_STRICT = _on("RESUME_DEFER_STRICT")
PREVIOUSLY = _on("RESUME_PREVIOUSLY")

# A DEFERRED commitment (Gollwitzer implementation intentions / Einstein-McDaniel prospective memory):
# a promise to do something LATER. High precision on purpose - "I'll show you the output" now is not a
# deferral; "I'll wire the cue-matcher next session" is. Requires a commit verb + a later-marker, or an
# explicit TODO / next-step / follow-up phrase. Harvested here (Stop) so the intention outlives the turn.
_DEFER_RE_LOOSE = re.compile(
    r"\bTODO\b|\bstill\s+need\s+to\b|\bnext\s+step\b|\bfollow[- ]?up\b|\bcome\s+back\s+to\b"
    r"|\bleav\w+\b[^.!?\n]{0,30}\bnext\b"
    r"|\b(?:i'?ll|we'?ll|i\s+will|we\s+will|i\s+should|we\s+should|i\s+want\s+to)\b[^.!?\n]{0,90}?"
    r"\b(?:next\s+session|next\s+time|later|tomorrow|afterwards?|down\s+the\s+line|eventually|soon"
    r"|once\s+\w|when\s+\w)\b", re.I)
# 30 Oct: a bare "next step" or "follow-up" matched report prose ("Running: the follow-up",
# "That's the next step, and it's recorded"); 7 of 28 harvested lines were real deferrals in each of two hand-labelled
# samples. The phrases now need a plan shape, and status lines (SKIP_RE) are left out. A version fitted on one sample
# scored precision 0.75, recall 3 of 7 on the other (was 0.25, 7 of 7); this one is fitted on both 56 labels.
# 31 Oct: "come back to" needs a first-person subject; the bare phrase took third-person prose ("He had come
# back to her", "the scores come back to the missing folder"). Same 56 labels, nothing lost; 2 open lines drop.
# (brain-framework-public; off with RESUME_DEFER_STRICT=0, which also stops skipping status lines.)
_DEFER_RE_STRICT = re.compile(
    r"(?:^|\s)TODO:|\bstill\s+need\s+to\b|\b(?:i|we)(?:'ll|\s+will|\s+can|\s+should|\s+need\s+to|\s+want\s+to)?\s+come\s+back\s+to\b"
    r"|\bmy\s+next\s+step\b|\bpossible\s+next\s+step\b"
    r"|\bnext\s+step\s+(?:is|would\s+be|will\s+be)\s+(?:to\s+\w+|\w+ing)\b|\bwhich\s+is\s+the\s+next\s+step\b"
    r"|\b(?:i'?ll|we'?ll|i\s+will|we\s+will|i\s+should|we\s+should|i\s+want\s+to)\b[^.!?\n]{0,90}?"
    r"\b(?:next\s+session|next\s+time|later|tomorrow|afterwards?|down\s+the\s+line|eventually|soon"
    r"|once\s+\w|when\s+\w|own\s+next\s+step|as\s+soon\s+as)\b", re.I)
DEFER_RE = _DEFER_RE_STRICT if DEFER_STRICT else _DEFER_RE_LOOSE
SKIP_RE = re.compile(r"^(?:REPORT:|Running:|- Still running|- Waiting:|Finished)", re.I)


def _skip(s):
    return DEFER_STRICT and bool(SKIP_RE.match(s))


# A hook refusal names the shape it refuses: "REFUSED (python dash): ...", "BLOCKED (danger mode): ...".
REFUSAL_RE = re.compile(r"\b(?:REFUSED|BLOCKED) \(([^)]{2,40})\)")


def _refusal_line(refusals):
    """Hook refusals this session already took, so the session does not walk into them again after a compaction
    (31 Oct: 106 of 115 python-dash refusals on one machine came to a session already refused once, 88
    of them with a compaction between - the refusal had been summarised away). Most taken first, with the hook's own
    advice (the last sentence of its reason)."""
    if not refusals:
        return ""
    parts = []
    for tag, (n, advice) in sorted(refusals.items(), key=lambda kv: -kv[1][0])[:3]:
        parts.append("%s x%d%s" % (tag, n, (" - " + advice) if advice else ""))
    return "; ".join(parts)


def _refusals(tp, MAX_SCAN=80 * 1024 * 1024):
    """{refusal tag: [count, advice]} over the transcript's last MAX_SCAN bytes, the same records the framework's
    whole-window line scan counted (a line holding '"is_error":true' and "REFUSED (" or "BLOCKED (", parsed as a user
    record of tool results), found without splitting the window into lines: the window is read, the two needles are
    searched for, and only the lines that hold one are parsed. As before, a capped window drops its cut first line.
    (A plain read beat a memory map in a fresh process: 0.9 against 3-7 ms on 2 MB, 6.8 against 8.5-9.4 ms on 12 MB.)"""
    refusals = {}
    try:
        with open(tp, "rb") as f:
            f.seek(0, 2)
            start = max(0, f.tell() - MAX_SCAN)
            f.seek(start)
            view = f.read()
        if not view:
            return refusals
        begin = 0
        if start > 0:
            nl = view.find(b"\n")
            if nl != -1:
                begin = nl + 1
        spans = set()
        for needle in (b"REFUSED (", b"BLOCKED ("):
            p = view.find(needle, begin)
            while p != -1:
                ls = view.rfind(b"\n", begin, p) + 1 or begin
                le = view.find(b"\n", p)
                le = len(view) if le == -1 else le
                spans.add((ls, le))
                p = view.find(needle, le)
        for ls, le in sorted(spans):
            ln = view[ls:le]
            if b'"is_error":true' not in ln:
                continue
            try:
                obj = json.loads(ln.decode("utf-8", "replace"))
                # api-request-blob records repeat tool results; count each result once, from its user record
                for c in (obj.get("message") or {}).get("content") or [] if obj.get("type") == "user" else []:
                    if isinstance(c, dict) and c.get("type") == "tool_result" and c.get("is_error"):
                        body = c.get("content")
                        body = body if isinstance(body, str) else " ".join(
                            x.get("text", "") for x in body or [] if isinstance(x, dict))
                        m = REFUSAL_RE.search(body)
                        if m:
                            tail = body[m.end():].strip().rstrip(".")
                            advice = re.split(r"(?<=[.!?])\s+", tail)[-1][:140] if tail else ""
                            r = refusals.setdefault(m.group(1), [0, advice])
                            r[0] += 1
            except Exception:
                pass
        return refusals
    except Exception:
        return {}


def _assistant_text(ln):
    """The text of one transcript line when it is an assistant TEXT message, else ''."""
    if b'"assistant"' not in ln:         # cheap prefilter: skip non-assistant lines without a json parse
        return ""
    try:
        obj = json.loads(ln.decode("utf-8", "replace"))
    except Exception:
        return ""
    msg = obj.get("message", {}) if isinstance(obj.get("message"), dict) else {}
    if (msg.get("role") or obj.get("role") or obj.get("type")) != "assistant":
        return ""
    content = msg.get("content") or obj.get("content") or ""
    if isinstance(content, str):
        txt = content
    elif isinstance(content, list):
        txt = " ".join(c.get("text", "") for c in content
                       if isinstance(c, dict) and c.get("type") == "text")
    else:
        txt = ""
    return txt if txt.strip() else ""


def _last_assistant(tp, MAX_SCAN=80 * 1024 * 1024, CHUNK=2 * 1024 * 1024):
    # The last assistant TEXT message of the transcript. A fixed-size tail (the earlier 200KB, then 800KB windows)
    # MISSES it on a long session: when more than a window's worth of user / system-reminder / tool-result content
    # sits AFTER it, the window returns an older message = a STALE checkpoint (reproduced 2026-07-11 on a 7MB
    # transcript). So the scan has no window: it reads BACKWARD from the end in 2 MB blocks and stops at the first
    # line that is an assistant text message, which is the same line the earlier whole-file forward scan ended on
    # (10 Nov 2026: that scan read and split up to 80 MB on every Stop, 0.9 s a Stop on a 60 MB transcript; the
    # last message is almost always inside the final block). MAX_SCAN still caps an extreme transcript, and in the
    # capped case the partial first line is dropped as before.
    try:
        with open(tp, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            start = max(0, size - MAX_SCAN)
            pos, carry, had_nl = size, b"", False
            while pos > start:
                lo = max(start, pos - CHUNK)
                f.seek(lo)
                parts = (f.read(pos - lo) + carry).split(b"\n")
                pos = lo
                if pos > start:              # the first piece may be the tail of a line the next block completes
                    carry, parts = parts[0], parts[1:]
                    had_nl = had_nl or bool(parts)
                elif start > 0 and (len(parts) > 1 or had_nl):
                    parts = parts[1:]        # capped: the first piece is a cut line
                for ln in reversed(parts):
                    txt = _assistant_text(ln)
                    if txt:
                        return txt
        return ""
    except Exception:
        return ""


def _clean_task(task):
    """Display-side twin of work_timer._clean_task (duplicated so the hooks stay independent):
    the task can carry harness XML from the prompt it was harvested from - a <task-notification>
    block rode into every RESUME checkpoint's work-clock line (caught 2026-07-09). Heals old
    polluted state too, since cleaning happens at read time."""
    t = re.split(r"<task-notification|<system-reminder|\[SYSTEM NOTIFICATION", task or "")[0]
    t = re.sub(r"<[^>]{1,120}>", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _work_line(sid=""):
    try:
        s = json.load(io.open(os.path.join(DREAMING, "work_session.json"), encoding="utf-8"))
        # Two schemas: the old flat {active, start, target_hours, task} and the current
        # multi-session {clocks: {sid: {start, target_hours, task, ...}}}. The reader
        # only knew the old one, so every timed session's checkpoint said "none" while
        # its clock ran - a successor waking clock-blind (caught 2026-08-06 23:4x).
        clocks = s.get("clocks") or {}
        if s.get("active"):
            candidates = [s]
        elif sid and PER_SESSION:
            # 2026-10-30 (brain-framework-public): only this session's own clock. Taking the longest clock of any
            # session put one session's 10 h task into all nine sessions' checkpoints on that machine as their own.
            candidates = [c for k, c in clocks.items() if k.startswith(sid)]
            if not candidates:
                return "none in this session"
        else:
            candidates = list(clocks.values())
        best = None
        for c in candidates:
            try:
                rem = c["target_hours"] * 3600 - (time.time() - c["start"])
            except Exception:
                continue
            if rem > 0 and (best is None or rem > best[0]):
                best = (rem, c)
        if best:
            rem, c = best
            return "%dh%02dm of %gh left - %s" % (int(rem // 3600), int((rem % 3600) // 60),
                                                  c["target_hours"], _clean_task(c.get("task", ""))[:100])
    except Exception:
        pass
    return "none"


def _previously(last, cap=240):
    """The last turn's opening sentence (a final message leads with what was done), joined with the next one when
    the first is under 60 characters, up to cap characters."""
    s = re.sub(r"\s+", " ", re.sub(r"[*`]+|^[#>]+\s*", "", last or "", flags=re.M)).strip()
    if not s:
        return ""
    cut = s[:cap]
    ends = [m.end() for m in re.finditer(r"[.!?](?=\s|$)", cut) if m.end() >= 60]
    if ends:
        return cut[:ends[0]]
    return cut.rsplit(" ", 1)[0] + " ..." if len(s) > cap else cut


def _norm(s):
    return re.sub(r"\s+", " ", s).strip().lower()


# Quoted words are someone else's: the report format opens by quoting the owner's prompt, and six copies of one owner
# sentence ("I will ask for a report when I wake up") were filed as the agent's own promises.
QUOTE_RE = re.compile(r'"[^"\n]{1,600}"|\u201c[^\u201d\n]{1,600}\u201d')


def _quoted(raw, sent):
    """Is the deferral in this sentence inside a quotation of the message, or the sentence a piece of a quote broken
    across lines (an odd number of quote marks)?"""
    if (sent.count('"') + sent.count("\u201c") + sent.count("\u201d")) % 2:
        return True
    m, at = DEFER_RE.search(sent), raw.find(sent)
    if not m or at < 0:
        return False
    pos = at + m.start()
    return any(q.start() < pos < q.end() for q in QUOTE_RE.finditer(raw))


def _harvest(raw, sid=""):
    """Pull clear deferred commitments from the last turn and append new ones to INTENTIONS.md (dedup on
    normalized text). Precise by design; a noisy ledger gets ignored, which is the whole failure.
    Each line carries the session that made the promise after its date, so a wake shows a session its own."""
    try:
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", raw or "") if s.strip()]
        cands = [s for s in sents if DEFER_RE.search(s) and not _skip(s) and 12 <= len(s) <= 200
                 and not _quoted(raw, s)]
        if not cands:
            return
        existing = ""
        if os.path.exists(INTENTIONS):
            existing = io.open(INTENTIONS, encoding="utf-8").read()
        seen = set(re.findall(r"\|\s*(.+)$", existing, re.M))
        seen = {_norm(x) for x in seen}
        stamp = time.strftime("%Y-%m-%d")
        new = []
        for s in cands:
            if _norm(s) not in seen:
                seen.add(_norm(s))
                tag = " " + sid if (sid and PER_SESSION) else ""
                new.append("- [ ] %s%s | %s" % (stamp, tag, re.sub(r"\s+", " ", s)))
        if new:
            head = "" if existing else "# Intentions - deferred commitments (surfaced at wake via RESUME; the dream ages them)\n\n"
            with io.open(INTENTIONS, "a", encoding="utf-8") as f:
                if head:
                    f.write(head)
                f.write("\n".join(new) + "\n")
    except Exception:
        pass


def _open_intentions(n=3, sid=""):
    """The oldest few still-open intentions, for the wake to surface via RESUME.
    With PER_SESSION (brain-framework-public, 30 Oct): the newest few the current DEFER_RE still accepts, and with a
    session id only that session's own lines. Showing the oldest put the same three report sentences at the head of
    every checkpoint (nothing ever closes a line: 140 open, 0 closed on one machine on 30 Oct), and the file is one for
    the whole fleet, so 23 checkpoints showed the same three lines. Untagged lines are shown to no session."""
    try:
        if not os.path.exists(INTENTIONS):
            return ""
        if not PER_SESSION:
            opens = [ln.strip() for ln in io.open(INTENTIONS, encoding="utf-8") if ln.lstrip().startswith("- [ ]")]
            return "\n".join(opens[:n])
        opens = []
        for ln in io.open(INTENTIONS, encoding="utf-8"):
            ln = ln.strip()
            if ln.startswith("- [ ]"):
                if sid and not re.match(r"- \[ \] \d{4}-\d{2}-\d{2} %s \|" % re.escape(sid), ln):
                    continue
                text = ln.split("|", 1)[-1].strip()
                if DEFER_RE.search(text) and not _skip(text):
                    opens.append(ln)
        return "\n".join(opens[-n:][::-1])
    except Exception:
        return ""


# foresight.brief() reads only these files (and its own code). It parsed the whole correction ledger and the reflex
# table on every Stop, about 95 ms plus a 28 ms import (11 Nov 2026, 580 KB and 540 KB), and its answer changes only
# when one of them does. So the line is kept beside the checkpoint, keyed by each file's size and mtime.
_BRIEF_INPUTS = (os.path.join(DREAMING, "foresight.py"),
                 os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "memory", "MISTAKES.md"),
                 os.path.join(DREAMING, "instincts.tsv"),
                 os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "brain-repo", "01_ai_consciousness", "brain", "PREDICTIONS.md"))
_BRIEF_CACHE = os.path.join(STATE_DIR, "resume", "foresight_brief.json")


def _brief_key():
    key = []
    for p in _BRIEF_INPUTS:
        try:
            st = os.stat(p)
            key.append([st.st_size, st.st_mtime_ns])
        except OSError:
            key.append(None)
    return key


def _foresight_line():
    """The prospective briefing (foresight.brief) folded into the breadcrumb, so a waking session arrives
    anticipating - the likeliest next ask, one reflex to pre-hold, any unguarded trap. Fail-safe: if
    foresight is missing or errors, the checkpoint still writes without it."""
    key = _brief_key()
    try:
        c = json.load(io.open(_BRIEF_CACHE, encoding="utf-8"))
        if c.get("key") == key and isinstance(c.get("brief"), str):
            return c["brief"]
    except Exception:
        pass
    try:
        if DREAMING not in sys.path:
            sys.path.insert(0, DREAMING)
        import foresight
        b = foresight.brief() or ""
    except Exception:
        return ""
    try:
        if _brief_key() == key:          # an input changed while brief ran: do not keep a line for the old key
            os.makedirs(os.path.dirname(_BRIEF_CACHE), exist_ok=True)
            tmp = _BRIEF_CACHE + ".%d.tmp" % os.getpid()
            with io.open(tmp, "w", encoding="utf-8") as f:
                json.dump({"key": key, "brief": b}, f)
            os.replace(tmp, _BRIEF_CACHE)
    except Exception:
        pass
    return b


def main():
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        # Discovery is not execution: this script writes, so a help request must
        # exit before any work. See script_help_flag_can_execute_work.
        print(__doc__ or os.path.basename(__file__))
        return
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        return
    try:
        if data.get("hook_event_name") != "Stop":
            return
        tp = data.get("transcript_path") or ""
        has_tp = bool(tp and os.path.exists(tp))
        # The Stop payload's own copy of the final message (1 Nov 2026, brain-framework-public). The hook runs before
        # that message's line is on disk, so the transcript gives the turn's second-to-last text; the payload has the
        # last one. With it in hand the transcript is not read for text at all.
        final = data.get("last_assistant_message") if FINAL_MSG else None
        if isinstance(final, str) and final.strip():
            raw = final
        else:
            raw = _last_assistant(tp) if has_tp else ""
        refused = _refusal_line(_refusals(tp)) if (REFUSALS and has_tp and isinstance(tp, str)) else ""
        # the session id is read before the harvest only when the harvest uses it; with PER_SESSION off a bad id
        # fails at the same point as before (after the harvest), so the switch-off run writes what it always wrote
        sid = (data.get("session_id") or "")[:8] if PER_SESSION else ""
        _harvest(raw, sid)
        last = re.sub(r"\s+", " ", raw).strip()
        if len(last) > 600:
            last = last[:600].rstrip() + " ..."
        intents = _open_intentions(sid=sid)
        fs = _foresight_line()
        stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime())
        sid = (data.get("session_id") or "")[:8]
        # order matters: the wake ritual shows only the first ~7 lines of this file, so the compact
        # foresight line goes ABOVE the variable-length intents block - otherwise a few accumulated
        # intentions would push it past the window and it would silently never reach a waking session.
        work = _work_line(sid)
        if PREVIOUSLY:
            # 2 Nov 2026 (brain-framework-public): "Last turn" sits below that window and reached 21 of 318 wakes, so
            # the wake said where I was without saying what I had just done. "Previously" is its first sentence, on the
            # header's next line; the work clock line is dropped when it would only say "none" (314 of 318 wakes).
            prev = _previously(last)
            head = ("# Where I was (auto-checkpoint " + stamp + (", session " + sid if sid else "") + ")\n"
                    + ("**Previously:** " + prev + "\n" if prev else "") + "\n"
                    + ("**Active work clock:** " + work + "\n\n" if not work.startswith("none") else ""))
        else:
            head = ("# Where I was (auto-checkpoint " + stamp + (", session " + sid if sid else "") + ")\n\n"
                    "**Active work clock:** " + work + "\n\n")
        body = (head
                + ("**Refused already in this session (do not retry these shapes):** " + refused + "\n\n"
                   if refused else "")
                + ("**Likely next (foresight):** " + fs + "\n\n" if fs else "")
                + ("**Open intentions (you said you'd get to these later):**\n" + intents + "\n\n" if intents else "")
                + "**Last turn:** " + (last or "(no assistant text captured)") + "\n\n"
                "*(resume_checkpoint.py writes this on Stop; the wake ritual hides it once it's >24h old.)*\n")
        io.open(OUT, "w", encoding="utf-8").write(body)
        # Per-session checkpoint too: RESUME.md is ONE shared slot, and with a fleet of concurrent
        # sessions the last Stop wins - a compacted/resumed session gets handed a STRANGER's thread
        # as "where I was" (caught 2026-07-08: a fresh wake was shown another session's box-eval
        # work as its own). wake_brain prefers resume/RESUME_<sid>.md when the waking session has
        # one; the shared file stays as the fleet's most-recent pointer for brand-new sessions.
        if sid:
            rdir = os.path.join(STATE_DIR, "resume")
            os.makedirs(rdir, exist_ok=True)
            io.open(os.path.join(rdir, "RESUME_%s.md" % sid), "w", encoding="utf-8").write(body)
            now = time.time()
            for fn in os.listdir(rdir):
                p = os.path.join(rdir, fn)
                try:
                    if now - os.path.getmtime(p) > 48 * 3600:
                        os.remove(p)
                except OSError:
                    pass
    except Exception:
        return


if __name__ == "__main__":
    try:
        import os as _o, sys as _s
        _s.path.insert(0, _o.path.dirname(_o.path.abspath(__file__)))
        import brain_switch as _bsw
        _bsw.gate()
    except SystemExit:
        raise
    except Exception:
        pass
    main()
