#!/usr/bin/env python3
"""harvest_handbacks.py - feed the delegation ledger from the subagents Claude Code has finished.

Before 6 Dec 2026 the ledger was written only by record_worker.py and delegate_codex.py, run by hand, so on the Mac it
held nothing and route.py stayed on its priors. Every finished Claude subagent leaves two files beside its parent's
transcript: subagents/agent-<id>.jsonl (the child's own transcript) and agent-<id>.meta.json (its type, the model the
harness resolved for it, finished true/false). This reads every finished one that the ledger does not hold yet and
logs it the way record_worker.py does: the served model from the transcript's message.model (never the child's own
word), checked against the model the meta names, with the tokens and the wall time the transcript shows.

What it cannot know is the parent's verdict on the work, so parent_verdict stays null (route.py leaves such rows out of
its quality score; they count toward the downgrade rate and the token means). A parent that checks a worker can still
set it: python3 ledger.py verdict --task-id <agent id> --parent-verdict accept|fix|reject.

    python3 harvest_handbacks.py [--days N] [--dry-run] [--projects DIR]

--days (default 30) skips children whose meta file is older; --dry-run prints what it would log. Run by the Mac dream
as the step "delegation hand-back harvest". Read-only on the transcripts; appends to delegation_ledger.jsonl only.
"""
from __future__ import annotations

import sys
if __name__ == "__main__" and any(a in ("-h", "--help") for a in sys.argv[1:]):
    print(__doc__)
    raise SystemExit(0)

import argparse
import glob
import json
import os
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import verify_model as vm                                  # noqa: E402
from ledger import LEDGER, TASK_TYPES, log_delegation, read_records   # noqa: E402
from record_worker import _worker_label                    # noqa: E402

PROJECTS = os.path.join(os.path.expanduser("~"), ".claude", "projects")
# the subagent's built-in type says most about the kind of work; anything else is "other"
TYPE_TASK = {"explore": "search_research", "web-fetch": "search_research", "claude-code-guide": "search_research",
             "plan": "orchestration"}


def _scan(path):
    """(tokens_in, tokens_out, duration_ms) from one child transcript: summed output, peak input, first to last stamp."""
    tin = tout = 0
    first = last = None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except Exception:
                continue
            ts = rec.get("timestamp")
            if isinstance(ts, str):
                first = first or ts
                last = ts
            msg = rec.get("message")
            u = msg.get("usage") if isinstance(msg, dict) else None
            if isinstance(u, dict):
                tout += u.get("output_tokens", 0) or 0
                tin = max(tin, (u.get("input_tokens", 0) or 0) + (u.get("cache_read_input_tokens", 0) or 0))
    ms = 0
    try:
        t0 = datetime.fromisoformat(first.replace("Z", "+00:00"))
        t1 = datetime.fromisoformat(last.replace("Z", "+00:00"))
        ms = max(0, int((t1 - t0).total_seconds() * 1000))
    except Exception:
        pass
    return tin, tout, ms


def candidates(projects=PROJECTS, days=30.0):
    """[(agent_id, meta dict, transcript path)] for finished children whose meta is under `days` old, oldest first."""
    cut = time.time() - days * 86400
    out = []
    for mp in glob.glob(os.path.join(projects, "*", "*", "subagents", "agent-*.meta.json")):
        try:
            if os.path.getmtime(mp) < cut:
                continue
            meta = json.load(open(mp, encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(meta, dict) or not meta.get("finished"):
            continue
        tp = mp[:-len(".meta.json")] + ".jsonl"
        if not os.path.exists(tp) or os.path.getsize(tp) == 0:
            continue
        aid = os.path.basename(mp)[len("agent-"):-len(".meta.json")]
        out.append((os.path.getmtime(mp), aid, meta, tp))
    return [(a, m, t) for _, a, m, t in sorted(out)]


def harvest(projects=PROJECTS, days=30.0, dry_run=False, ledger=LEDGER):
    have = {r.get("task_id") for r in read_records(ledger)}
    logged = []
    for aid, meta, tp in candidates(projects, days):
        if aid in have:
            continue
        # "inherit" (a fork) runs on the parent's model, which pickedEffortModel names. No "model" at all means the
        # agent's own definition chose it (claude-code-guide and Explore name a smaller model there), so nothing was
        # asked for that a served model could fall short of: "agent-default", verified as no request (verdict OK or
        # UNVERIFIABLE, never a downgrade).
        requested = str(meta.get("model") or "")
        if requested == "inherit":
            requested = str(meta.get("pickedEffortModel") or "")
        elif not requested:
            requested = "agent-default"
        if not requested:
            continue
        v = vm.verify("" if requested == "agent-default" else requested, transcript=tp)
        tin, tout, ms = _scan(tp)
        kind = str(meta.get("agentType") or "")
        task_type = TYPE_TASK.get(kind.lower(), "other")
        assert task_type in TASK_TYPES
        row = dict(task_type=task_type, worker=_worker_label(requested, v), requested_model=requested,
                   served_model=(v["served"][0] if v["served"] else None), downgraded=v["downgraded"],
                   verdict=v["verdict"], tokens_in=tin, tokens_out=tout, duration_ms=ms,
                   notes="harvested hand-back: %s subagent%s, %s" % (
                       kind or "?", " (model not named, inherited)" if meta.get("modelNotNamed") else "",
                       str(meta.get("description") or "")[:80]),
                   task_id=aid)
        if not dry_run:
            log_delegation(path=ledger, **row)
        have.add(aid)
        logged.append(row)
    return logged


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=30.0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--projects", default=PROJECTS)
    a = ap.parse_args()
    rows = harvest(a.projects, a.days, a.dry_run)
    down = sum(1 for r in rows if r["downgraded"])
    print("%s %d finished subagent(s) %s the ledger (%s); %d downgraded" % (
        "would log" if a.dry_run else "logged", len(rows), "into" if not a.dry_run else "for", LEDGER, down))
    for r in rows:
        if r["downgraded"] or r["verdict"] not in ("OK",):
            print("  %s %s requested %s served %s" % (r["task_id"], r["verdict"], r["requested_model"], r["served_model"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
