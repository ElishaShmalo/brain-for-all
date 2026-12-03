#!/usr/bin/env python3
"""live_reflexes.py - the reflexes this brain actually runs, and where its session transcripts are.

The audits (precision_audit.py, heed_audit.py) measure reflexes. They take their roster from here rather than from a
hand-kept list of ids, so they measure whatever this install has:
  - the built-in reflexes plus the learned ones, as compiled into instincts.tsv (the file the priming hook fires
    from; rows of mode "carry" ride along at wake and do not fire, but they are listed);
  - the ids the fire log shows fired through the forward feed (mechanism column "ff"): the priming hook adds those
    without looking them up in instincts.tsv, so the compiled set alone misses them;
less any id switched off in instincts_off.txt (one id a line, '#' starts a comment; INSTINCTS_OFF_PATH overrides the
path, as in instincts.py). The off list is applied again here because a reflex switched off after the last compile
is still in instincts.tsv until the next one.

Transcripts: Claude Code keeps one folder per working directory under ~/.claude/projects/, while the fire log holds
every session on the machine. A session started outside the brain's own folder has its transcript in another folder,
so a lookup confined to one folder misses it. find_transcripts() looks in all of them. A subagent's tool calls are
logged under its parent's session id and recorded in <folder>/<session>/subagents/*.jsonl. Only regular files are
listed (a dangling link or a file deleted since the listing is skipped), and a file can still vanish before it is
read, so every reader must treat an OSError as "no transcript".

Read-only. No reflex is named here.
"""
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECTS = os.path.join(os.path.expanduser("~"), ".claude", "projects")
FIRELOG = os.path.join(HERE, "instinct_fires.tsv")


def off_ids(here=HERE):
    """Ids switched off in instincts_off.txt; empty when the file is absent or unreadable."""
    path = os.environ.get("INSTINCTS_OFF_PATH") or os.path.join(here, "instincts_off.txt")
    try:
        with io.open(path, encoding="utf-8", errors="replace") as fh:
            return set(l.split("#", 1)[0].strip() for l in fh) - {""}
    except OSError:
        return set()


def compiled_reflexes(here=HERE):
    """[{id, mode, validity, trigger, gut, sting, source, charge}] for every row of instincts.tsv, in compile order
    (built-in first, then learned). [] when the file is absent, empty or has no id column."""
    out = []
    try:
        with io.open(os.path.join(here, "instincts.tsv"), encoding="utf-8", errors="replace") as fh:
            header = fh.readline().rstrip("\n").split("\t")
            if "id" not in header:
                return []
            for ln in fh:
                row = dict(zip(header, ln.rstrip("\n").split("\t")))
                rid = (row.get("id") or "").strip()
                if rid:
                    row["id"] = rid
                    out.append(row)
    except OSError:
        return []
    return out


def ff_ids(here=HERE, firelog=None):
    """Ids the fire log shows fired through the forward feed (column 7 'ff'), in order of first appearance."""
    seen = []
    try:
        with io.open(firelog or os.path.join(here, "instinct_fires.tsv"), encoding="utf-8", errors="replace") as fh:
            for ln in fh:
                p = ln.rstrip("\n").split("\t")
                if len(p) > 6 and p[6] == "ff" and p[3] and p[3] not in seen:
                    seen.append(p[3])
    except OSError:
        pass
    return seen


def live_reflexes(here=HERE):
    """Compiled reflexes plus forward-feed ids (as {"id": ..., "mode": "ff"}), less the switched-off ones."""
    off = off_ids(here)
    out = [r for r in compiled_reflexes(here) if r["id"] not in off]
    have = set(r["id"] for r in out)
    out += [{"id": rid, "mode": "ff"} for rid in ff_ids(here) if rid not in off and rid not in have]
    return out


def live_ids(here=HERE):
    return [r["id"] for r in live_reflexes(here)]


_INDEX = {}


def _regular_jsonl(folder):
    """Regular .jsonl files directly in folder (a dangling link or a vanished file is skipped)."""
    out = []
    try:
        with os.scandir(folder) as it:
            for e in it:
                try:
                    if e.name.endswith(".jsonl") and e.is_file():
                        out.append(e.path)
                except OSError:
                    continue
    except OSError:
        pass
    return out


def _build(projects):
    _INDEX.clear()
    _INDEX["\0root"] = projects
    top, sub = {}, {}
    folders = []
    try:
        with os.scandir(projects) as it:
            for e in it:
                try:
                    if e.is_dir():
                        folders.append(e.path)
                except OSError:
                    continue
    except OSError:
        pass
    for d in folders:
        for p in _regular_jsonl(d):
            sid = os.path.basename(p)[:-len(".jsonl")]
            top.setdefault(sid, []).append(p)
            sub.setdefault(sid, []).extend(_regular_jsonl(os.path.join(d, sid, "subagents")))
    _INDEX["top"], _INDEX["sub"] = top, sub


def _index(projects):
    if _INDEX.get("\0root") != projects:
        _build(projects)
    return _INDEX


def find_transcripts(session_id, projects=PROJECTS):
    """Top-level transcript files of a session (<projects>/<any folder>/<session id>.jsonl), from one listing of the
    projects tree per process. Subagent transcripts are not included (see subagent_transcripts)."""
    return list(_index(projects)["top"].get(session_id, []))


def subagent_transcripts(session_id, projects=PROJECTS):
    """The session's subagent transcripts (<folder>/<session id>/subagents/*.jsonl)."""
    return list(_index(projects)["sub"].get(session_id, []))


def all_transcripts(projects=PROJECTS):
    """Every top-level transcript under the projects tree."""
    return [p for v in _index(projects)["top"].values() for p in v]


def mtime(path):
    """os.path.getmtime, or None when the file is gone or unreadable."""
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


def newest(paths, n):
    """The n newest of paths by mtime, oldest first; a path whose mtime cannot be read is left out."""
    timed = [(t, p) for p, t in ((p, mtime(p)) for p in paths) if t is not None]
    return [p for _, p in sorted(timed)[-n:]] if n else []
