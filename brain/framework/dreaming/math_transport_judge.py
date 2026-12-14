#!/usr/bin/env python3
"""math_transport_judge.py - a cheap model judges which memories hold a mathematical result for the math store.

The transport's own rule (math_transport.classify) wants a result word at the head of a description, in the style of
the creator's memories. None of this brain's memories pass it (595 runs from 2 Dec to 8 Dec, 594 with nothing
carried; crawl of 8 Dec, LAUNCHD-1). Here a cheap model (Haiku: one headless session per batch, hooks and tools off)
reads each memory that is new or changed since it was last judged and says whether it records a finished
mathematical or physics result that belongs in the store as a card. Only the verdict is recorded. Nothing is
written to the store and no bundle is made; what a yes becomes is the owner's call.

    math_transport_judge.py run [--max N] [--batch B] [--slugs a,b] [--dry] [--force]
    math_transport_judge.py yes          memories judged yes (newest verdict per memory; '*' = changed since)
    math_transport_judge.py status       candidates, judged, pending, yes, cost so far

A memory is judged once per version (sha1 of the file). A limit refusal, an error, another model answering or an
answer that does not parse records nothing, so the memory stays pending for the next run. Not candidates: memories
already in the store or dismissed by the transport (math_transport.done_slugs), overtaken memories (superseded_by,
retracted), compaction anchors and the upper-case views. --slugs judges the named memories whatever their state.

Switch: MATH_TRANSPORT_JUDGE_ON beside this file; `run` does nothing without it unless --force or --dry.
Paths: BRAIN_MEMORY_DIR (read by math_transport), MATHBRAIN_STORE, MATH_TRANSPORT_JUDGE_LEDGER,
MATH_TRANSPORT_JUDGE_DIR (prompts and answers), MATH_TRANSPORT_JUDGE_FLAG, CLAUDE_BIN. Model: MATH_TRANSPORT_JUDGE_MODEL.
"""
import glob
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import math_transport as mt  # noqa: E402

LEDGER = os.environ.get("MATH_TRANSPORT_JUDGE_LEDGER") or os.path.join(HERE, "math_transport_judge_ledger.jsonl")
DIR = os.environ.get("MATH_TRANSPORT_JUDGE_DIR") or os.path.join(HERE, "math_transport_judge")
FLAG = os.environ.get("MATH_TRANSPORT_JUDGE_FLAG") or os.path.join(HERE, "MATH_TRANSPORT_JUDGE_ON")
MODEL = os.environ.get("MATH_TRANSPORT_JUDGE_MODEL", "claude-haiku-5-5")
BODY_CHARS = 2500
KEEP_DAYS = 30

PROMPT = """You are sorting notes from a research brain. Some notes record a finished mathematical or physics result:
a theorem, lemma or proposition with its proof done or checked, an exact or numerical computation with its value,
a counterexample, a derivation, a bound, a method shown to work (or to fail) on a stated mathematical problem, or a
fact about a mathematical object taken from the literature. Those belong as cards in a store of mathematics. The
other notes do not: lessons about software, tools, numerics code or the way of working, the owner's rulings and
preferences, project state and plans, reports on sessions and dreams, and bugs, even when they use mathematical
words. A result that is still open, only planned or only conjectured is not finished.
For each note decide whether it should become a card. Answer with only a JSON array, one object per note:
{"note": "M01", "card": true or false, "why": "one sentence"}. Do not use any tool.
"""


def _sha(text):
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()


def _rows():
    out = []
    try:
        with io.open(LEDGER, encoding="utf-8") as fh:
            for line in fh:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def latest():
    """{slug: newest verdict row}."""
    out = {}
    for r in _rows():
        if r.get("slug"):
            out[r["slug"]] = r
    return out


def _append(rows):
    if not rows:
        return
    d = os.path.dirname(LEDGER)
    if d:
        os.makedirs(d, exist_ok=True)
    data = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode("utf-8")
    fd = os.open(LEDGER, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def _skip_name(slug):
    return slug.isupper() or slug.startswith("compaction_")


def candidates(store=None, slugs=None):
    """[(slug, sha, text)] to judge, newest file first. With slugs, exactly those (missing files left out)."""
    if slugs:
        out = []
        for s in slugs:
            text = mt._read(s)
            if text:
                out.append((s, _sha(text), text))
        return out
    done = mt.done_slugs(store or mt.STORE)
    seen = {s: r.get("sha") for s, r in latest().items()}
    files = glob.glob(os.path.join(mt.MEM, "*.md"))
    files.sort(key=lambda f: (-os.path.getmtime(f), f))
    out = []
    for f in files:
        slug = os.path.basename(f)[:-3]
        if _skip_name(slug) or slug in done:
            continue
        text = mt._read(slug)
        if not text or mt.overtaken(text)[0]:
            continue
        h = _sha(text)
        if seen.get(slug) == h:
            continue
        out.append((slug, h, text))
    return out


def _claude():
    for c in (os.environ.get("CLAUDE_BIN"), os.path.expanduser("~/.local/bin/claude")):
        if c and os.path.exists(c):
            return c
    return shutil.which("claude")


def _prompt(batch):
    lines = [PROMPT]
    for i, (slug, _h, text) in enumerate(batch):
        desc, st, _mod, body = mt._front(text)
        lines += ["## M%02d" % (i + 1), "description: " + desc, "status: " + (st or "-"), body[:BODY_CHARS], ""]
    return "\n".join(lines) + "\n"


def judge(batch, tag):
    """One headless session on MODEL. ('ok', {slug: (card, why)}, info) or ('limited' | 'failed', {}, info)."""
    claude = _claude()
    if not claude:
        return "failed", {}, {"why": "no claude binary"}
    os.makedirs(DIR, exist_ok=True)
    pf = os.path.join(DIR, "judge_%s.prompt.md" % tag)
    io.open(pf, "w", encoding="utf-8").write(_prompt(batch))
    # hooks off, as for the card-link checker (card_links.py, 8 Dec): with them on, the stop hooks made the session end
    # on a status summary instead of the array
    cmd = [claude, "-p", "--output-format", "json", "--model", MODEL, "--permission-mode", "dontAsk",
           "--settings", '{"disableAllHooks": true, "advisorModel": ""}', "--disallowedTools", "Bash", "Read", "Write", "Edit", "Glob",
           "Grep", "Agent", "Task", "WebFetch", "WebSearch", "NotebookEdit"]
    env = dict(os.environ, PYTHONUTF8="1")
    env.pop("CLAUDECODE", None)
    try:
        with open(pf, "rb") as fin:
            r = subprocess.run(cmd, stdin=fin, capture_output=True, timeout=900, cwd=DIR, env=env)
        raw = r.stdout.decode("utf-8", "replace")
        io.open(os.path.join(DIR, "judge_%s.out.json" % tag), "w", encoding="utf-8").write(raw)
        res = json.loads(raw)
    except Exception as e:
        return "failed", {}, {"why": "launch or parse: %r" % (e,)}
    text = str(res.get("result") or "")
    used = sorted((res.get("modelUsage") or {}).keys())
    info = {"model": used, "cost_usd": res.get("total_cost_usd"), "ms": res.get("duration_ms")}
    if res.get("is_error"):
        low = text.lower()
        kind = "limited" if ("limit" in low and ("hit" in low or "reached" in low)) or "429" in low else "failed"
        info["why"] = text[:200]
        return kind, {}, info
    if not any(MODEL in u for u in used):
        info["why"] = "answered by %s, not %s" % (used, MODEL)
        return "failed", {}, info
    i, j = text.find("["), text.rfind("]")
    try:
        arr = json.loads(text[i:j + 1]) if 0 <= i < j else []
    except ValueError:
        arr = []
    ids = {"M%02d" % (k + 1): b[0] for k, b in enumerate(batch)}
    out = {}
    for o in arr if isinstance(arr, list) else []:
        if not isinstance(o, dict):
            continue
        slug = ids.get(str(o.get("note", "")).strip().upper())
        if slug and isinstance(o.get("card"), bool):
            out[slug] = (o["card"], str(o.get("why", "")).strip()[:400])
    if not out:
        info["why"] = "no verdicts in the answer"
        return "failed", {}, info
    return "ok", out, info


def _prune():
    cut = time.time() - KEEP_DAYS * 86400
    for f in glob.glob(os.path.join(DIR, "judge_*")):
        try:
            if os.path.getmtime(f) < cut:
                os.remove(f)
        except OSError:
            pass


def run(max_n=100, batch_n=20, slugs=None, dry=False, force=False, store=None):
    if not (dry or force or os.path.exists(FLAG)):
        print("judge: off (no %s) - nothing judged" % os.path.basename(FLAG))
        return 0
    cands = candidates(store, slugs)
    pending = len(cands)
    cands = cands[:max_n] if max_n else cands
    if not cands:
        print("judge: nothing new or changed")
        return 0
    if dry:
        print("judge (dry): %d to judge, %d this run, batches of %d" % (pending, len(cands), batch_n))
        for s, _h, _t in cands[:20]:
            print("  " + s)
        return 0
    lock = os.path.join(os.path.dirname(LEDGER) or ".", ".math_transport_judge.lock")
    try:
        if time.time() - os.path.getmtime(lock) > 3 * 3600:
            os.remove(lock)
    except OSError:
        pass
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
    except OSError:
        print("judge: another run holds %s - nothing judged" % lock)
        return 0
    n_yes = n_no = n_batches = 0
    cost = 0.0
    rc = 0
    try:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        for b in range(0, len(cands), batch_n):
            batch = cands[b:b + batch_n]
            tag = "%s_%02d" % (stamp, b // batch_n + 1)
            kind, verdicts, info = judge(batch, tag)
            n_batches += 1
            cost += float(info.get("cost_usd") or 0)
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            rows = [{"kind": "batch", "at": now, "tag": tag, "n": len(batch), "result": kind,
                     "judged": len(verdicts), **info}]
            for slug, h, _t in batch:
                if slug in verdicts:
                    card, why = verdicts[slug]
                    n_yes += card
                    n_no += not card
                    rows.append({"at": now, "slug": slug, "sha": h, "card": card, "why": why, "tag": tag,
                                 "model": info.get("model")})
            _append(rows)
            if kind == "limited":
                print("judge: usage limit at batch %s - stopping, the rest stays pending (%s)"
                      % (tag, info.get("why", "")[:120]))
                rc = 3
                break
            if kind != "ok":
                print("judge: batch %s %s (%s) - its memories stay pending" % (tag, kind, info.get("why", "")[:160]))
                rc = 1
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass
        _prune()
    print("judge: %d batches, yes %d, no %d, %d still pending, cost $%.4f (%s)"
          % (n_batches, n_yes, n_no, pending - n_yes - n_no, cost, MODEL))
    return rc


def yes():
    for slug, r in sorted(latest().items()):
        if r.get("card"):
            text = mt._read(slug)
            mark = "*" if text and _sha(text) != r.get("sha") else " "
            print("%s %-64s %s" % (mark, slug[:64], r.get("why", "")[:150]))
    return 0


def status(store=None):
    lat = latest()
    cands = candidates(store)
    cost = sum(float(r.get("cost_usd") or 0) for r in _rows() if r.get("kind") == "batch")
    print("judge: %s | judged %d (yes %d) | pending %d | cost so far $%.4f | model %s"
          % ("on" if os.path.exists(FLAG) else "off", len(lat), sum(1 for r in lat.values() if r.get("card")),
             len(cands), cost, MODEL))
    return 0


def main(argv):
    if not argv or argv[0] not in ("run", "yes", "status"):
        print(__doc__.strip().split("\n\n")[1])
        return 2
    if argv[0] == "yes":
        return yes()
    if argv[0] == "status":
        return status()
    opts = {"max_n": 100, "batch_n": 20, "slugs": None, "dry": "--dry" in argv, "force": "--force" in argv}
    for k, flag, conv in (("max_n", "--max", int), ("batch_n", "--batch", int),
                          ("slugs", "--slugs", lambda v: [s for s in v.split(",") if s])):
        if flag in argv:
            opts[k] = conv(argv[argv.index(flag) + 1])
    return run(**opts)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
