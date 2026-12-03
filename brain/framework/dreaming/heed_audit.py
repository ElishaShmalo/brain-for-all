#!/usr/bin/env python3
"""heed_audit.py - given a reflex FIRED mid-session, did behavior change? (the downstream half of "is the gut
load-bearing or decorative"; fired_vs_shipped.py measures the upstream miss rate.)

That needs the fired->heeded join: a reflex fires at time T in session S; does S's transcript AFTER T show the
prescribed action? Most reflexes prescribe judgment (unmeasurable without a model pass), but some prescribe a
detectable action. Those carry a compliance pattern in heed_patterns.json beside this file ({reflex id: regex}; the
path can be set with HEED_PATTERNS_PATH), and this instrument reports that subset and leaves the rest alone. The
roster is the live reflex set (live_reflexes.py: instincts.tsv plus the ids the fire log shows fired through the
forward feed, less instincts_off.txt): a pattern for a reflex that is switched off, or neither compiled nor seen
fired through the forward feed, is ignored. With no measurable reflex, or no fire log, it says so and exits 0.

Interpretation discipline: a pattern match proves an action of the prescribed CLASS followed the fire - not that the
agent consciously heeded; absence within the window is fired-and-no-visible-compliance. To make the rate meaningful
there is a CONTROL: the same pattern's rate in windows starting at random tool positions in the SAME sessions (how
often that action class happens anyway). The reportable number is the LIFT (heed rate / control rate) per reflex, in
literal units. Only proxy=act/write fires from real uuid sessions count (mention-fires would dilute both sides).

Read-only over instinct_fires.tsv + the session transcripts (every folder under ~/.claude/projects). Usage:
  python heed_audit.py [--days 4] [--window 8] [--minutes 20]
      [--until 2026-07-15T00:00:00] [--jsonl heed_trend.jsonl]

--until anchors the window's END in the past (fires + transcripts both persist), so a day-by-day retrospective series
is computable: --days 1 --until <midnight> per day. --jsonl appends one machine-readable row per run so the series
accumulates somewhere a dream can read.
"""
import argparse
import io
import json
import os
import random
import re
import time
import calendar

import live_reflexes

HERE = os.path.dirname(os.path.abspath(__file__))
FIRELOG = os.path.join(HERE, "instinct_fires.tsv")

PATTERNS = os.environ.get("HEED_PATTERNS_PATH") or os.path.join(HERE, "heed_patterns.json")


def load_comply(path=PATTERNS):
    """{reflex id: compiled compliance regex} for the live reflexes that have one in heed_patterns.json.
    The file maps an id to a regex string, or to {"pattern": regex, "flags": "i"}; keys starting with '_' are notes.
    Returns (comply, n_patterns, n_live, skipped) where skipped lists (id, why) for patterns not used."""
    live = set(live_reflexes.live_ids(HERE))
    try:
        with io.open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
    except OSError:
        raw = {}
    except ValueError as e:
        print("heed_audit: %s is not valid JSON (%s) - no compliance patterns" % (os.path.basename(path), e))
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    comply, skipped = {}, []
    for rid, spec in raw.items():
        if rid.startswith("_"):
            continue
        pat, flags = (spec.get("pattern"), spec.get("flags", "")) if isinstance(spec, dict) else (spec, "i")
        if rid not in live:
            skipped.append((rid, "not a live reflex"))
            continue
        try:
            comply[rid] = re.compile(pat, re.I if "i" in (flags or "") else 0)
        except (re.error, TypeError) as e:
            skipped.append((rid, "bad pattern: %s" % e))
    n_patterns = sum(1 for k in raw if not k.startswith("_"))
    return comply, n_patterns, len(live), skipped


COMPLY = {}


def load_fires(days, until=None):
    until = until or time.time()
    cutoff = until - days * 86400
    out = []
    if not os.path.exists(FIRELOG):
        return out
    with io.open(FIRELOG, encoding="utf-8", errors="replace") as f:
        for ln in f:
            p = ln.rstrip("\n").split("\t")
            if len(p) < 6:
                continue
            try:
                ts = float(p[0])
            except Exception:
                continue
            if ts < cutoff or ts > until:
                continue
            if p[1] != "PreToolUse" or p[2] not in ("act", "write"):
                continue
            rid, session = p[3], p[5]
            if rid in COMPLY and re.match(r"^[0-9a-f]{8}-", session):
                out.append((ts, rid, session))
    return out


def _iso_epoch(s):
    try:
        return calendar.timegm(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S"))
    except Exception:
        return None


_TS = re.compile(rb'"timestamp"\s*:\s*"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)')


def _line_epoch(fh, off):
    """Epoch of the first timestamped line starting after byte `off` (the line `off` falls inside is skipped), or
    None at end of file. Reads a line at a time; a transcript line can run to megabytes."""
    fh.seek(off)
    if off:
        fh.readline()
    for _ in range(200):
        ln = fh.readline()
        if not ln:
            return None
        m = _TS.search(ln[:4096]) or _TS.search(ln)
        if m:
            return calendar.timegm(time.strptime(m.group(1).decode("ascii"), "%Y-%m-%dT%H:%M:%S"))
    return None


def _seek_offset(path, since):
    """A byte offset at or before the first line stamped >= `since`, by bisection on the stamps (a transcript is
    appended in time order). 0 when unsure. 7 Nov 2026 (an agent): a --days 1 run read 19 transcripts of
    33.7 GB whole and hit the dream's 45-minute cap on 5, 6 and 7 Nov without writing its row."""
    try:
        with open(path, "rb") as fh:
            lo, hi = 0, os.path.getsize(path)
            for _ in range(64):
                if hi - lo < (1 << 20):
                    break
                mid = (lo + hi) // 2
                ep = _line_epoch(fh, mid)
                if ep is None or ep >= since:
                    hi = mid
                else:
                    lo = mid
            return lo
    except Exception:
        return 0


def load_session_tools(session_id, since=None):
    """Time-ordered [(epoch, tool_name, compact_text)] for one session's tool calls; with `since`, only the part of
    the transcript from about that epoch on (the file is entered by bisection, and calls before `since` dropped)."""
    path = None
    for c in live_reflexes.find_transcripts(session_id):   # every project folder
        path = c
        break
    if not path:
        return []
    tools = []
    off = _seek_offset(path, since) if since is not None else 0
    # the file can vanish between the listing and the read (a cleanup, a dangling link): no transcript, not a crash
    try:
        with io.open(path, encoding="utf-8", errors="replace") as f:
            if off:
                f.buffer.seek(off)
                f.buffer.readline()
            for ln in f:
                if '"tool_use"' not in ln:
                    continue
                try:
                    r = json.loads(ln)
                except Exception:
                    continue
                if r.get("type") != "assistant":
                    continue
                ep = _iso_epoch(r.get("timestamp", "") or "")
                if ep is None:
                    continue
                content = (r.get("message") or {}).get("content")
                if not isinstance(content, list):
                    continue
                for b in content:
                    if isinstance(b, dict) and b.get("type") == "tool_use":
                        try:
                            txt = json.dumps(b.get("input") or {}, ensure_ascii=False)[:4000]
                        except Exception:
                            txt = ""
                        tools.append((ep, b.get("name", ""), txt))
    except OSError:
        return []
    if since is not None:
        tools = [t for t in tools if t[0] >= since]
    tools.sort(key=lambda t: t[0])
    return tools


def window_after(tools, epoch, k, minutes):
    # STRICTLY after the fire (audit 010 finding 5): the old `epoch - 2` start counted the
    # triggering tool call itself, whose text often carries the compliance pattern (a
    # command already writing -Encoding UTF8 fires the reflex AND satisfies the detector) -
    # measured inflation up to 2x on some days. The warning is delivered on the
    # call at `epoch`; conduct it could have changed starts at the NEXT call.
    lo = [t for t in tools if t[0] > epoch + 1]
    return [t for t in lo[:k] if t[0] <= epoch + minutes * 60]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=4, help="window length in days; a fraction is fine (0.25 = six hours)")
    ap.add_argument("--window", type=int, default=8, help="tool calls examined after the fire")
    ap.add_argument("--minutes", type=int, default=20)
    ap.add_argument("--controls-per-session", type=int, default=40)
    ap.add_argument("--until", default=None,
                    help="window end: ISO (2026-07-15T00:00:00, local) or epoch; default now")
    ap.add_argument("--jsonl", default=None, metavar="PATH",
                    help="append one machine-readable result row to PATH")
    ap.add_argument("--full-sessions", action="store_true",
                    help="read each transcript whole and draw controls from the whole session (before 7 Nov 2026)")
    a = ap.parse_args()

    until = None
    if a.until:
        try:
            until = float(a.until)
        except ValueError:
            until = time.mktime(time.strptime(a.until[:19], "%Y-%m-%dT%H:%M:%S"))

    COMPLY.clear()
    comply, n_pat, n_live, skipped = load_comply()
    COMPLY.update(comply)
    if not COMPLY:
        print("heed_audit: no measurable reflex - %d live reflexes, %d compliance patterns in %s%s"
              % (n_live, n_pat, os.path.basename(PATTERNS),
                 (" (%s)" % ", ".join("%s: %s" % x for x in skipped)) if skipped else ""))
        return 0
    fires = load_fires(a.days, until)
    # the transcripts are entered an hour before the first possible fire; the fire windows (minutes after each fire)
    # all lie inside what is read
    since = None if a.full_sessions else (until or time.time()) - a.days * 86400 - 3600
    if not fires:
        print("heed_audit: no qualifying act/write fires in the window")
        return 0
    sessions = sorted({s for _, _, s in fires})
    cache = {}
    rng = random.Random(20260715)

    stats = {rid: {"fired": 0, "heeded": 0, "ctrl_n": 0, "ctrl_hit": 0} for rid in COMPLY}
    unmatched = 0
    for sid in sessions:
        tools = cache.setdefault(sid, load_session_tools(sid, since))
        if not tools:
            continue
        sess_fires = [(ts, rid) for ts, rid, s in fires if s == sid]
        for ts, rid in sess_fires:
            # the call that fired the reflex must be in this transcript: a subagent's tool calls are logged under
            # its parent's session id but recorded in the subagent's own transcript, and scoring them against the
            # parent's next calls would measure the wrong agent
            if not any(abs(t[0] - ts) <= 3 for t in tools):
                unmatched += 1
                continue
            win = window_after(tools, ts, a.window, a.minutes)
            if not win:
                continue
            stats[rid]["fired"] += 1
            pat = COMPLY[rid]
            if any(pat.search(txt) for _, _, txt in win):
                stats[rid]["heeded"] += 1
        # controls: the same patterns' base rate at random positions in this session
        for _ in range(min(a.controls_per_session, max(0, len(tools) - a.window))):
            i = rng.randrange(0, len(tools) - a.window)
            win = tools[i:i + a.window]
            for rid, pat in COMPLY.items():
                stats[rid]["ctrl_n"] += 1
                if any(pat.search(txt) for _, _, txt in win):
                    stats[rid]["ctrl_hit"] += 1

    joinable = sum(1 for sid in sessions if cache.get(sid))
    print("heed_audit: %d act/write fires over %gd across %d sessions; window=%d calls/%dmin%s"
          % (len(fires), a.days, len(sessions), a.window, a.minutes,
             (" until=%s" % a.until) if a.until else ""))
    print("  measured: %d of %d live reflexes have a compliance pattern%s"
          % (len(COMPLY), n_live, (" (unused: %s)" % ", ".join("%s: %s" % x for x in skipped)) if skipped else ""))
    for rid, s in sorted(stats.items()):
        if not s["fired"]:
            print("  %-24s no qualifying fires" % rid)
            continue
        hr = s["heeded"] / s["fired"]
        cr = (s["ctrl_hit"] / s["ctrl_n"]) if s["ctrl_n"] else 0.0
        lift = (hr / cr) if cr > 0 else float("inf")
        print("  %-24s fired=%d heeded=%.0f%% control=%.0f%% lift=%.1fx"
              % (rid, s["fired"], 100 * hr, 100 * cr, lift))
    print("(pattern-class detection; judgment reflexes are out of scope by design - see docstring)")
    # The rates are for the JOINABLE SUBSET, not for all fires: a fire counts only when its session has a Claude
    # transcript (sessions of other runtimes have none here) and its window holds a tool call. The share is measured
    # each run and printed, because the numbers above read like population rates and are not.
    fired_n = sum(s["fired"] for s in stats.values())
    scope = ("joinable-to-Claude-transcript subset only: %d of %d sessions with fires have a transcript; %d of %d "
             "fires were scored (%d skipped because the call that fired is not in the session's own transcript, "
             "e.g. a subagent's); per-reflex subsets differ, so lifts are not comparable across reflexes"
             % (joinable, len(sessions), fired_n, len(fires), unmatched))
    print("  [scope] " + scope)
    if a.jsonl:
        # trend row: append-only, one line per run, so the lift series is READABLE by the
        # dreams (not just printed into a log). Stamp both run time and window end.
        try:
            row = {"ran_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                   "until": until or time.time(), "days": a.days,
                   "window": a.window, "minutes": a.minutes,
                   "n_fires": len(fires), "n_sessions": len(sessions),
                   # 7 Nov 2026: controls are drawn from the audit window (plus an hour before it), not the whole
                   # session; "session" is the old behaviour (--full-sessions)
                   "control_scope": "session" if since is None else "window",
                   # 2026-08-22: the caveat travels IN THE ROW, not only in stdout. These rows are
                   # sampled by the dreams, and a sampled row that carries rates without its
                   # denominator reads as a population rate. Additive key only - nothing existing
                   # is renamed or removed, so consumers reading known keys are unaffected.
                   "scope": scope, "n_joinable_sessions": joinable, "n_unmatched_fires": unmatched,
                   # series break (2026-11-26): rows before this key scored a fire against its session's next calls
                   # whether or not the firing call was in that transcript, read only the BRAIN_SLUG project folder
                   # and measured a fixed list of four ids; from here a fire whose own call is not in the session's
                   # transcript (a subagent's) is skipped, every project folder is read, and the roster is live
                   "method": "own-call-v2",
                   "stats": stats}
            with io.open(a.jsonl, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except Exception as e:
            print("heed_audit: jsonl append failed (nonfatal): %s" % e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
