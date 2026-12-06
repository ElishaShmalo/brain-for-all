#!/usr/bin/env python3
"""Read-only gate for memory birth dates and their downstream age behavior.

The live corpus currently has three incompatible ideas of age: file mtime, the
permissive ``memory_date`` resolver (slug -> created -> description -> mtime), and
a proposed provenance-preserving resolver (created -> FULL filename date ->
unknown).  This evaluator does not alter any of them.  It asks four narrow
questions:

1. Does the strict resolver obey synthetic precedence, validity, future-date,
   partial-date, and mtime-invariance contracts?
2. How often does each source agree with an exact transcript record whose tool
   result says ``type=create`` for the live memory path (or the old memory
   folder), or with a ``brain.py remember <slug>`` Bash call whose result shows
   the write succeeded?
3. How much of the corpus can strict immutable evidence date without guessing?
4. Which dream ``recent`` (<=8d) and ``old`` (>30d) classifications change?

The exact-create transcript record is adjudication gold.  Session start,
``originSessionId``, descriptions, git dates, and mtimes are deliberately not
treated as birth evidence: they can respectively mean a long/later session, an
event being summarized, repository assembly, or a later copy/edit.

Ship gate (fixed before changing the live resolver): >=100 gold memories, >=75%
strict gold coverage, >=90% exact-day agreement, >=98% within two days, no error
over seven days, >=75% corpus coverage, and every synthetic contract passing.

Usage:
  python eval_memory_age.py
  python eval_memory_age.py PATH_TO_MEMORY --as-of 2026-07-09

Transcripts: every Claude project folder under ~/.claude/projects, subagent transcripts
included, and the archive copies, since the memories are written from sessions started in
many folders. Memory folders: the live one, and the folder the memories lived in before they
moved (~/.claude/projects/<BRAIN_SLUG>/memory); a record for any other folder is not counted.

A remember call counts when its result shows the write: either the "wrote <path>" line
followed by "indexed in MEMORY.md as" (tier A, the path names the slug and folder), or, when
the caller cut that line off with a tail, one of the lines remember prints only after a
successful write (tier B, accepted only when every remember call in the command names the same
slug and the command sets no HOME or BRAIN_MEM_DIR). remember refuses a slug whose file exists,
so a later call for the same slug fails and is not counted; the earliest record wins.

It writes one file, its own scan cache (memory_age_scan_cache.json beside it: for each
transcript the byte offset read so far, a signature of its head, the create and remember
records found, and the remember calls still waiting for their result), so a run reads only
what the transcripts gained since the last one. No memory files, sidecars, mtimes, or module
sources are written.
"""
from __future__ import print_function

import argparse
import gzip
import hashlib
import inspect
import io
import json
import math
import os
import re
import sys
import time
from collections import Counter
from datetime import date, datetime, time as daytime
from pathlib import Path

sys.dont_write_bytecode = True
try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - the live Python is 3.9+
    ZoneInfo = None

import memory_date as current_memory_date


def _brain_slug():
    """BRAIN_SLUG from the environment, else the BRAIN_SLUG file the dream reads beside this script."""
    slug = os.environ.get("BRAIN_SLUG", "").strip()
    if slug:
        return slug
    try:
        with io.open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "BRAIN_SLUG"),
                     encoding="utf-8") as fh:
            return fh.read().strip() or "default"
    except OSError:
        return "default"


HOME = Path.home()
DEFAULT_MEM = HOME / "{{BRAIN_PARENT}}" / "{{BRAIN_NAME}}" / "memory"
# Every project folder: our sessions start in many folders, and BRAIN_SLUG's folder holds few of them.
DEFAULT_PROJECT = HOME / ".claude" / "projects"
DEFAULT_ARCHIVE = (HOME / "{{BRAIN_PARENT}}" / "{{BRAIN_NAME}}" / "local" / "brain-repo" / "11_raw_session_transcripts" /
                   "claude_projects")
# Where the memories lived before they moved under the brain home; records naming it still date them.
DEFAULT_LEGACY_MEM = HOME / ".claude" / "projects" / _brain_slug() / "memory"
CREATED = re.compile(r"^\s*created:\s*[\"']?(20\d\d-\d\d-\d\d)", re.M)
DESCRIPTION = re.compile(r"^description:\s*(.+)$", re.M)
FULL_SLUG_DATE = re.compile(
    r"(20\d{2})[_-](0[1-9]|1[0-2])[_-]?(0[1-9]|[12]\d|3[01])(?!\d)")
FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)
TRANSIENT = re.compile(r"^(transient_|codex_round\d|.*round\d+.*cycle\d+.*agent|.*_loop\d+)", re.I)
DREAM_SKIP = {"MEMORY.md", "INDEX_ARCHIVE.md"}
SCAN_CACHE = HOME / "{{BRAIN_PARENT}}" / "{{BRAIN_NAME}}" / "local" / "runtime" / "dreaming" / "memory_age_scan_cache.json"
CORPUS_CACHE = HOME / "{{BRAIN_PARENT}}" / "{{BRAIN_NAME}}" / "local" / "runtime" / "dreaming" / "memory_age_corpus_cache.json.gz"
_NEEDLE = b'"type":"create"'
_CALL_NEEDLE = b"remember"          # a remember call's tool_use line (searched lower-cased)
_RESULT_NEEDLE = b'"tool_use_id"'   # a tool_result line, searched only while a remember call waits for one
# brain.py remember <slug>, also run as "$B" remember <slug>; the slug charset is the one remember accepts.
REMEMBER_CALL = re.compile(
    r"""(?:brain\.py|\$\{?[A-Za-z_]\w*\}?)["']?(?:[ \t]|\\\n)+remember(?:[ \t]|\\\n)+["']?"""
    r"""([a-z0-9][a-z0-9_\-]{2,80})(?![\w\-])""")
REMEMBER_OVERRIDE = re.compile(r"\b(?:BRAIN_MEM_DIR|HOME|USERPROFILE)=")
REMEMBER_WROTE = re.compile(
    r"(?m)^wrote (.+[\\/]([a-z0-9][a-z0-9_\-]{2,80})\.md)\r?\nindexed in MEMORY\.md as ")
# Lines remember prints only after the file and its index row were written (brain.py remember, since 1 Nov 2026).
REMEMBER_AFTER_WRITE = (
    "indexed in MEMORY.md as ",
    "WARNING: EMPTY BODY -- this memory is a description-only stub",
    "lead the description with the question a later agent would ask",
    "now link it: mention related memories in the body",
    "not linked: the nearest earlier memory is [[",
)
_CHUNK = 16 << 20
_HEAD = 4096
_SAVE_SECONDS = 60.0
_DEFAULT_CACHE = object()


class Birth(object):
    __slots__ = ("day", "source", "epoch")

    def __init__(self, day, source, epoch):
        self.day = day
        self.source = source
        self.epoch = epoch


def _frontmatter(body):
    match = FRONTMATTER.search(body or "")
    return match.group(1) if match else ""


def _valid_day(value, as_of):
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed <= as_of else None


def _noon_epoch(day, tz):
    return datetime.combine(day, daytime(12, 0), tzinfo=tz).timestamp()


def strict_birth(slug, head, as_of, tz, _mtime=None):
    """Exercise the actual production trusted resolver; mtime is intentionally ignored."""
    epoch, source = current_memory_date.trusted_birth(
        slug, head, as_of=as_of, timezone=tz)
    if epoch is None:
        return Birth(None, source, None)
    return Birth(datetime.fromtimestamp(epoch, tz).date(), source, float(epoch))


def raw_evidence(row, as_of, tz):
    """Independent candidates, before any resolver precedence hides a weak source."""
    evidence = {}
    match = CREATED.search(row["frontmatter"])
    parsed = _valid_day(match.group(1), as_of) if match else None
    if parsed:
        evidence["created"] = Birth(parsed, "created", _noon_epoch(parsed, tz))
    match = FULL_SLUG_DATE.search(row["stem"])
    parsed = _valid_day("%s-%s-%s" % match.groups(), as_of) if match else None
    if parsed:
        evidence["filename"] = Birth(parsed, "filename", _noon_epoch(parsed, tz))
    description = DESCRIPTION.search(row["frontmatter"])
    match = FULL_SLUG_DATE.search(description.group(1)) if description else None
    parsed = _valid_day("%s-%s-%s" % match.groups(), as_of) if match else None
    if parsed:
        evidence["description"] = Birth(parsed, "description", _noon_epoch(parsed, tz))
    evidence["mtime"] = mtime_birth(row, tz)
    return evidence


def mtime_birth(row, tz):
    epoch = row["mtime"]
    return Birth(datetime.fromtimestamp(epoch, tz).date(), "mtime", epoch)


def permissive_birth(row, tz):
    """Call the actual sibling memory_date.py, rather than a friendly reimplementation."""
    epoch, source = current_memory_date.memory_birth(
        row["stem"], row["body"][:1600], str(row["path"]))
    return Birth(datetime.fromtimestamp(epoch, tz).date(), source, float(epoch))


_BODY_HEAD = 1600  # the only part of a body any resolver reads (strict_birth, raw_evidence)


def _corpus_key():
    h = hashlib.sha256()
    h.update(inspect.getsource(_corpus_fields).encode("utf-8"))
    h.update(repr((FRONTMATTER.pattern, FRONTMATTER.flags, TRANSIENT.pattern, TRANSIENT.flags,
                   _BODY_HEAD)).encode("utf-8"))
    return h.hexdigest()[:16]


def _corpus_fields(name, body):
    """What the resolvers need from one memory: [head, frontmatter, transient]. The frontmatter is kept as
    offsets into the head when it lies inside it, else as text."""
    match = FRONTMATTER.search(body or "")
    fm = match.group(1) if match else ""
    head = body[:_BODY_HEAD]
    fm_ref = [match.start(1), match.end(1)] if match and match.end(1) <= _BODY_HEAD else fm
    transient = bool(TRANSIENT.search(name) or "type: transient" in body[:400].lower())
    return [head, fm_ref, transient]


def load_corpus(mem_dir, cache=_DEFAULT_CACHE):
    """One row per memory file. Size and mtime come from the directory listing (os.scandir opens no file);
    with the default memory folder a file is read only when its size or mtime moved since the last run
    (CORPUS_CACHE). Measured 1 Nov 2026: a cold open costs 0.4-1.4 s on this box under load, and reading
    all 41k files is what made this step take 28-50 minutes in the dream."""
    if cache is _DEFAULT_CACHE:
        cache = CORPUS_CACHE if _norm(mem_dir) == _norm(DEFAULT_MEM) else None
    key = None
    old = {}
    if cache is not None:
        try:
            key = _corpus_key()
        except (OSError, TypeError):
            key = None
        if key:
            blob = _load_gz_json(cache)
            files = blob.get("files") if blob.get("key") == key else None
            old = files if isinstance(files, dict) else {}
    entries = []
    try:
        with os.scandir(str(mem_dir)) as it:
            for entry in it:
                if entry.name.lower().endswith(".md"):
                    entries.append(entry)
    except OSError:
        return []
    entries.sort(key=lambda e: e.name.lower())
    rows = []
    fresh = {}
    for entry in entries:
        path = mem_dir / entry.name
        try:
            if not entry.is_file():
                continue
            st = entry.stat()
        except OSError:
            continue
        e = old.get(entry.name)
        if (isinstance(e, list) and len(e) == 5 and e[0] == st.st_size and e[1] == st.st_mtime_ns):
            head, fm_ref, transient = e[2], e[3], e[4]
            mtime = st.st_mtime
        else:
            try:
                body = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            head, fm_ref, transient = _corpus_fields(entry.name, body)
            mtime = st.st_mtime
        fresh[entry.name] = [st.st_size, st.st_mtime_ns, head, fm_ref, transient]
        fm = head[fm_ref[0]:fm_ref[1]] if isinstance(fm_ref, list) else fm_ref
        rows.append({
            "path": path,
            "name": entry.name,
            "stem": path.stem,
            "body": head,
            "frontmatter": fm,
            "mtime": mtime,
            "transient": transient,
        })
    if cache is not None and key and fresh != old:
        _save_gz_json(cache, {"key": key, "files": fresh})
    return rows


def _norm(p):
    return os.path.normcase(os.path.abspath(str(Path(p).expanduser().resolve())))


def _load_gz_json(path):
    try:
        with gzip.open(str(path), "rt", encoding="utf-8") as fh:
            blob = json.load(fh)
        return blob if isinstance(blob, dict) else {}
    except Exception:
        return {}


def _save_gz_json(path, blob):
    """Atomic; a cache that cannot be written only costs the next run a longer read."""
    tmp = "%s.tmp.%d" % (path, os.getpid())
    try:
        with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=3) as fh:
            json.dump(blob, fh, separators=(",", ":"))
        os.replace(tmp, str(path))
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def transcript_paths(project_dir, archive_dir):
    """All available transcript JSONL files under both folders (every project folder and its subagent
    transcripts), in stable order, without duplicate paths."""
    candidates = []
    for folder in (project_dir, archive_dir):
        if folder.is_dir():
            candidates.extend(folder.rglob("*.jsonl"))
    seen = set()
    paths = []
    for path in sorted(candidates, key=lambda p: str(p).lower()):
        key = os.path.normcase(os.path.abspath(str(path)))
        if key not in seen:
            seen.add(key)
            paths.append(path)
    return paths


def _result_text(content):
    """A tool_result's text: a string, or the text parts of a list."""
    if isinstance(content, list):
        return "\n".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    return content if isinstance(content, str) else ""


def _remember_records(slugs, override, text, stamp):
    """What one remember call's result shows: [slug, folder, stamp, tier] per slug, tier "A" (the wrote line
    names the file), "B" (only an after-write line, the folder unknown unless a printed path names it) or
    "fail" (no sign of a write)."""
    out = []
    done = set()
    for match in REMEMBER_WROTE.finditer(text):
        slug = match.group(2)
        if slug in slugs and slug not in done:
            done.add(slug)
            out.append([slug, re.split(r"[\\/][^\\/]*$", match.group(1))[0], stamp, "A"])
    single = sorted(set(slugs))
    # A wrote line, for any slug, means the output was not cut: only tier A speaks for this result then.
    if (not done and len(single) == 1 and not override and not REMEMBER_WROTE.search(text)
            and any(m in text for m in REMEMBER_AFTER_WRITE)):
        slug = single[0]
        hint = re.search(r"(?:or edit |^not linked: .* to )(.+[\\/])%s\.md(?:\. |$)" % re.escape(slug), text, re.M)
        done.add(slug)
        out.append([slug, hint.group(1)[:-1] if hint else "", stamp, "B"])
    for slug in single:
        if slug not in done:
            out.append([slug, "", stamp, "fail"])
    return out


def _line_creates(raw, recs, rem=None, pend=None):
    """The per-line test of the scan up to the parts that depend on the corpus. A line whose lower-cased text
    holds all three create needles and parses to a create tool result appends [file_path, stamp] to recs. With
    rem and pend: a Bash tool_use naming brain.py remember <slug> waits in pend under its id, and the
    tool_result for a waiting id appends _remember_records to rem."""
    low = raw.lower()
    create = b"tooluseresult" in low and _NEEDLE in low and b"memory" in low
    call = pend is not None and _CALL_NEEDLE in low and b'"tool_use"' in low
    answer = bool(pend) and _RESULT_NEEDLE in low and any(key.encode("ascii", "replace") in raw for key in pend)
    if not (create or call or answer):
        return
    try:
        obj = json.loads(raw.decode("utf-8", "replace"))
    except (TypeError, ValueError):
        return
    if not isinstance(obj, dict):
        return
    result = obj.get("toolUseResult")
    if create and isinstance(result, dict) and str(result.get("type", "")).lower() == "create":
        recs.append([str(result.get("filePath") or result.get("file_path") or ""), obj.get("timestamp")])
    if not (call or answer):
        return
    message = obj.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return
    for block in content:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if call and kind == "tool_use" and block.get("name") == "Bash" and isinstance(block.get("id"), str):
            command = (block.get("input") or {}).get("command") if isinstance(block.get("input"), dict) else None
            slugs = REMEMBER_CALL.findall(command) if isinstance(command, str) else []
            if slugs and "--repair-index" not in command:
                pend[block["id"]] = [sorted(set(slugs)), bool(REMEMBER_OVERRIDE.search(command))]
        elif kind == "tool_result" and block.get("tool_use_id") in (pend or {}):
            slugs, override = pend.pop(block["tool_use_id"])
            rem.extend(_remember_records(slugs, override, _result_text(block.get("content")),
                                         obj.get("timestamp")))


def _scan_creates(path, e):
    """Read one transcript from where its cache entry stopped. Returns (entry, tail): the entry covers every
    complete line; a last line still being written is read on every run and never cached (tail is
    {"recs": [...], "rem": [...]} from it). A remember call whose result has not been read yet waits in
    the entry's "pend", so a call and its result may fall in different chunks or different runs."""
    with io.open(path, "rb") as fh:
        size = os.fstat(fh.fileno()).st_size
        if e is not None and (e["done"] > size or e["hlen"] > size
                              or hashlib.sha256(fh.read(e["hlen"])).hexdigest()[:16] != e["head"]):
            e = None
        if e is None:
            e = {"done": 0, "hlen": 0, "head": hashlib.sha256(b"").hexdigest()[:16], "recs": [],
                 "rem": [], "pend": {}}
        recs, done = list(e["recs"]), e["done"]
        rem, pend = list(e["rem"]), dict(e["pend"])
        fh.seek(done)
        carry = b""
        while True:
            chunk = fh.read(_CHUNK)
            if not chunk:
                break
            buf = carry + chunk
            last = buf.rfind(b"\n")
            if last < 0:
                carry = buf
                continue
            low = buf.lower()
            pos = 0
            found = {}
            while True:
                # the next line holding any needle; a needle's position is searched again only once passed
                best = -1
                for needle in (_NEEDLE, _CALL_NEEDLE) + ((_RESULT_NEEDLE,) if pend else ()):
                    at = found.get(needle)
                    if at is None or 0 <= at < pos:
                        at = found[needle] = low.find(needle, pos, last)
                    if at >= 0 and (best < 0 or at < best):
                        best = at
                if best < 0:
                    break
                start = buf.rfind(b"\n", 0, best) + 1
                end = buf.find(b"\n", best)
                _line_creates(buf[start:end], recs, rem, pend)
                pos = end + 1
            done += last + 1
            carry = buf[last + 1:]
        tail = {"recs": [], "rem": []}
        if carry:
            _line_creates(carry, tail["recs"], tail["rem"], dict(pend))
        hlen = min(done, _HEAD)
        if hlen != e["hlen"]:
            fh.seek(0)
            head = hashlib.sha256(fh.read(hlen)).hexdigest()[:16]
        else:
            head = e["head"]
    return {"done": done, "hlen": hlen, "head": head, "recs": recs, "rem": rem, "pend": pend}, tail


def _scan_key():
    h = hashlib.sha256()
    for fn in (_line_creates, _scan_creates, _remember_records, _result_text):
        h.update(inspect.getsource(fn).encode("utf-8"))
    h.update(repr((_NEEDLE, _CALL_NEEDLE, _RESULT_NEEDLE, _HEAD, REMEMBER_CALL.pattern, REMEMBER_OVERRIDE.pattern,
                   REMEMBER_WROTE.pattern, REMEMBER_AFTER_WRITE)).encode("utf-8"))
    return h.hexdigest()[:16]


def _load_scan_cache(path):
    try:
        with io.open(str(path), encoding="utf-8") as fh:
            blob = json.load(fh)
        return blob if isinstance(blob, dict) else {}
    except Exception:
        return {}


def _save_scan_cache(path, blob):
    """Atomic; a cache that cannot be written only costs the next run a longer read."""
    tmp = "%s.tmp.%d" % (path, os.getpid())
    try:
        with io.open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(blob, fh, separators=(",", ":"))
        os.replace(tmp, str(path))
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def _is_default_dirs(project_dir, archive_dir):
    def norm(p):
        return os.path.normcase(os.path.abspath(str(Path(p).expanduser().resolve())))
    return norm(project_dir) == norm(DEFAULT_PROJECT) and norm(archive_dir) == norm(DEFAULT_ARCHIVE)


def _create_records(paths, cache_path):
    """Yield (create records, remember records) of each readable transcript, in path order. With a cache each
    file is read only past where the last run stopped; the cache is saved every _SAVE_SECONDS and at the end."""
    state = None
    if cache_path is not None:
        try:
            key = _scan_key()
        except (OSError, TypeError):  # no source to key on: read everything, write nothing
            key = None
        if key:
            blob = _load_scan_cache(cache_path)
            files = blob.get("files") if blob.get("key") == key else None
            state = {"key": key, "files": files if isinstance(files, dict) else {}}
    old = dict(state["files"]) if state is not None else {}
    last_save = time.time()
    keep = set()
    for path in paths:
        name = str(path)
        keep.add(name)
        e = old.get(name)
        try:
            st = os.stat(name)
            if (isinstance(e, dict) and e.get("size") == st.st_size and e.get("mtime") == st.st_mtime_ns
                    and e.get("done") == st.st_size and isinstance(e.get("recs"), list)
                    and isinstance(e.get("rem"), list)):
                tail = {"recs": [], "rem": []}
            else:
                try:
                    e, tail = _scan_creates(name, e if isinstance(e, dict) else None)
                except (KeyError, TypeError, ValueError, AttributeError):  # a malformed cache entry: read afresh
                    e, tail = _scan_creates(name, None)
                e["size"], e["mtime"] = st.st_size, st.st_mtime_ns
                if state is not None:
                    state["files"][name] = e
                    if time.time() - last_save > _SAVE_SECONDS:
                        _save_scan_cache(cache_path, state)
                        last_save = time.time()
        except OSError:
            continue
        yield e["recs"] + tail["recs"], e["rem"] + tail["rem"]
    if state is not None:
        state["files"] = {p: x for p, x in state["files"].items() if p in keep}
        _save_scan_cache(cache_path, state)


def _folder_key(path):
    return str(path).replace("\\", "/").lower().rstrip("/")


def _spellings(path):
    """A transcript path as written and, when it is absolute here, with its links resolved (a temp folder
    is /var on one side and /private/var on the other)."""
    keys = {_folder_key(path)}
    if os.path.isabs(path):
        try:
            keys.add(_folder_key(os.path.realpath(path)))
        except (OSError, ValueError):
            pass
    return keys


def exact_create_gold(rows, project_dir, archive_dir, tz, cache=_DEFAULT_CACHE, legacy_dirs=(), stats=None):
    """Earliest exact creation date for each current live-memory filename: a create tool result for the file,
    or a successful brain.py remember call for its slug, in the live memory folder or one of legacy_dirs (the
    folders the memories lived in before). With the default directories each transcript is read only past
    where the last run stopped (SCAN_CACHE). stats, when given, receives the counts by kind of evidence."""
    by_name = {row["name"]: row for row in rows}
    folders = set()
    for folder in ([rows[0]["path"].parent] if rows else []) + list(legacy_dirs or ()):
        folders.add(_folder_key(Path(folder).expanduser().resolve()))
        folders.add(_folder_key(Path(folder).expanduser()))
    gold = {}
    kind_of = {}
    counts = Counter()
    records = 0
    paths = transcript_paths(project_dir, archive_dir)
    if cache is _DEFAULT_CACHE:
        cache = SCAN_CACHE if _is_default_dirs(project_dir, archive_dir) else None

    def take(name, stamp, kind):
        try:
            made = datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).astimezone(tz)
        except (TypeError, ValueError):
            return 0
        counts[kind] += 1
        made_day = made.date()
        if name not in gold or made_day < gold[name]:
            gold[name] = made_day
            kind_of[name] = kind
        return 1

    for recs, rem in _create_records(paths, cache):
        for file_path, stamp in recs:
            if not any(key.startswith(folder + "/") for key in _spellings(file_path) for folder in folders):
                continue
            name = re.split(r"[\\/]", file_path)[-1]
            if name not in by_name:
                continue
            records += take(name, stamp, "create")
        for slug, folder, stamp, tier in rem:
            if tier == "fail":
                counts["remember-fail"] += 1
                continue
            if folder and not (_spellings(folder) & folders):
                counts["remember-other-folder"] += 1
                continue
            name = slug + ".md"
            if name not in by_name:
                counts["remember-no-file"] += 1
                continue
            records += take(name, stamp, "remember-" + tier)
    if stats is not None:
        stats.update(counts)
        stats.update(("gold-by-" + kind, n) for kind, n in Counter(kind_of.values()).items())
        stats["transcripts"] = len(paths)
    return gold, records, len(paths)


def synthetic_contract(as_of, tz):
    old = 1.0
    new = 4102444800.0
    fm = lambda text: "---\n%s\n---\nbody" % text
    reference_epoch, reference_day = current_memory_date.trusted_reference(
        as_of=as_of, timezone=tz)
    reference_local = datetime.fromtimestamp(reference_epoch, tz)
    fixtures = [
        ("created beats conflicting filename",
         strict_birth("x_2026_05_01", fm("created: 2026-06-01"), as_of, tz),
         (date(2026, 6, 1), "created")),
        ("invalid created falls through to full filename",
         strict_birth("x_2026_05_01", fm("created: 2026-02-31"), as_of, tz),
         (date(2026, 5, 1), "filename")),
        ("future created falls through to full filename",
         strict_birth("x_2026_05_01", fm("created: 2099-01-01"), as_of, tz),
         (date(2026, 5, 1), "filename")),
        ("valid full filename is accepted",
         strict_birth("x_2026_05_01", "", as_of, tz),
         (date(2026, 5, 1), "filename")),
        ("full filename remains valid beyond the old 2027 ceiling",
         strict_birth("x_2028_01_02", "", date(2028, 1, 3), tz),
         (date(2028, 1, 2), "filename")),
        ("impossible full filename is unknown",
         strict_birth("x_2026_02_31", "", as_of, tz),
         (None, "unknown")),
        ("partial filename month is not silently day one",
         strict_birth("x_2026_05", "", as_of, tz),
         (None, "unknown")),
        ("description event date is not birth evidence",
         strict_birth("x", fm("description: event on 2026-05-01"), as_of, tz),
         (None, "unknown")),
        ("body created line without YAML delimiters is ignored",
         strict_birth("x", "created: 2026-05-01", as_of, tz),
         (None, "unknown")),
        ("dated memory is invariant to mtime",
         strict_birth("x_2026_05_01", "", as_of, tz, old),
         (strict_birth("x_2026_05_01", "", as_of, tz, new).day,
          strict_birth("x_2026_05_01", "", as_of, tz, new).source)),
        ("undated memory stays unknown across mtimes",
         strict_birth("x", "", as_of, tz, old),
         (strict_birth("x", "", as_of, tz, new).day,
          strict_birth("x", "", as_of, tz, new).source)),
        ("as_of seam yields one local-noon reference",
         Birth(reference_day, "reference@%02d" % reference_local.hour, reference_epoch),
         (as_of, "reference@12")),
    ]
    results = []
    for label, got, expected in fixtures:
        actual = (got.day, got.source)
        results.append((label, actual == expected, actual, expected))
    # Same-day cohorts feed recent[:30] and concern[:20]. Their order must not change when a
    # repo sync or bulk copy changes mtimes, so exercise the actual production key with opposite
    # synthetic mtime orderings (the third tuple field is deliberately never consulted).
    cohort_epoch = _noon_epoch(date(2026, 6, 1), tz)
    cohort_orders = []
    for mtimes in ((1.0, 2.0), (2.0, 1.0)):
        cohort = [("zeta.md", cohort_epoch, mtimes[0]),
                  ("alpha.md", cohort_epoch, mtimes[1])]
        cohort_orders.append(tuple(row[0] for row in sorted(
            cohort, key=lambda row: current_memory_date.trusted_recency_key(row[0], row[1]))))
    expected_orders = [("alpha.md", "zeta.md"), ("alpha.md", "zeta.md")]
    results.append(("same-day recent ordering is mtime-invariant",
                    cohort_orders == expected_orders, cohort_orders, expected_orders))
    return results


def error_stats(pairs):
    errors = sorted(abs((pred.day - truth).days) for pred, truth in pairs if pred.day is not None)
    count = len(errors)
    if not count:
        return {"n": 0, "exact": 0, "within1": 0, "within2": 0,
                "over7": 0, "p95": None, "max": None}
    p95 = errors[max(0, int(math.ceil(0.95 * count)) - 1)]
    return {
        "n": count,
        "exact": sum(err == 0 for err in errors),
        "within1": sum(err <= 1 for err in errors),
        "within2": sum(err <= 2 for err in errors),
        "over7": sum(err > 7 for err in errors),
        "p95": p95,
        "max": errors[-1],
    }


def age_flags(birth, as_of_epoch):
    if birth.epoch is None:
        return None, False, False
    age = max(0.0, (as_of_epoch - birth.epoch) / 86400.0)
    return age, age <= 8.0, age > 30.0


def pct(numerator, denominator):
    return 100.0 * numerator / denominator if denominator else 0.0


def source_text(births):
    counts = Counter(birth.source for birth in births.values())
    return ", ".join("%s=%d" % item for item in sorted(counts.items()))


def _local_zone_name():
    """The machine's zone name (TZ, else /etc/localtime's link); "" when there is none (Windows)."""
    name = os.environ.get("TZ", "").lstrip(":")
    if name:
        return name
    try:
        link = os.path.realpath("/etc/localtime")
    except OSError:
        return ""
    return link.split("zoneinfo/", 1)[1] if "zoneinfo/" in link else ""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("memory_dir", nargs="?", default=str(DEFAULT_MEM))
    parser.add_argument("--project-dir", default=str(DEFAULT_PROJECT))
    parser.add_argument("--archive-dir", default=str(DEFAULT_ARCHIVE))
    parser.add_argument("--legacy-memory-dir", action="append", default=None,
                        help="a folder the memories lived in before (repeatable); default: the old "
                             "~/.claude/projects/<BRAIN_SLUG>/memory when memory_dir is the default")
    parser.add_argument("--as-of", help="local YYYY-MM-DD; default is today's local date")
    parser.add_argument("--timezone", default=None,
                        help="default: this machine's own zone, the one the slugs' days were written in")
    args = parser.parse_args(argv)

    if ZoneInfo is None:
        print("eval_memory_age: DATA-GATED - Python zoneinfo is unavailable.")
        return 2
    if args.timezone is None:
        args.timezone = _local_zone_name()
    try:
        tz = ZoneInfo(args.timezone) if args.timezone else datetime.now().astimezone().tzinfo
        args.timezone = args.timezone or "local (%s)" % tz
        as_of = date.fromisoformat(args.as_of) if args.as_of else datetime.now(tz).date()
    except (KeyError, ValueError) as exc:
        print("eval_memory_age: invalid date/timezone: %s" % exc)
        return 2

    mem_dir = Path(args.memory_dir).expanduser().resolve()
    project_dir = Path(args.project_dir).expanduser().resolve()
    archive_dir = Path(args.archive_dir).expanduser().resolve()
    rows = load_corpus(mem_dir)
    if not rows:
        print("eval_memory_age: DATA-GATED - no memory markdown files in %s" % mem_dir)
        return 2

    # Keep the actual current resolver deterministic under --as-of.
    if hasattr(current_memory_date, "_TODAY"):
        current_memory_date._TODAY = as_of.isoformat()
    as_of_epoch = _noon_epoch(as_of, tz)

    policies = {"mtime-only": {}, "permissive": {}, "strict": {}}
    evidence = {}
    for row in rows:
        policies["mtime-only"][row["name"]] = mtime_birth(row, tz)
        policies["permissive"][row["name"]] = permissive_birth(row, tz)
        policies["strict"][row["name"]] = strict_birth(
            row["stem"], row["body"][:1600], as_of, tz, row["mtime"])
        evidence[row["name"]] = raw_evidence(row, as_of, tz)

    tests = synthetic_contract(as_of, tz)
    passed = sum(ok for _label, ok, _actual, _expected in tests)
    print("eval_memory_age: as_of=%s timezone=%s corpus=%d" %
          (as_of.isoformat(), args.timezone, len(rows)))
    print("\nSYNTHETIC STRICT CONTRACT: %d/%d PASS" % (passed, len(tests)))
    for label, ok, actual, expected in tests:
        print("  %s %-52s got=%s" % ("PASS" if ok else "FAIL", label, actual))
        if not ok:
            print("       expected=%s" % (expected,))

    if args.legacy_memory_dir is not None:
        legacy_dirs = [Path(p).expanduser() for p in args.legacy_memory_dir]
    else:
        legacy_dirs = [DEFAULT_LEGACY_MEM] if _norm(mem_dir) == _norm(DEFAULT_MEM) else []
    gold_stats = {}
    gold, gold_records, transcript_count = exact_create_gold(
        rows, project_dir, archive_dir, tz, legacy_dirs=legacy_dirs, stats=gold_stats)
    print("\nSOURCE COVERAGE")
    for name in ("mtime-only", "permissive", "strict"):
        births = policies[name]
        known = sum(b.day is not None for b in births.values())
        print("  %-12s %4d/%d known (%5.1f%%)  %s" %
              (name, known, len(rows), pct(known, len(rows)), source_text(births)))

    print("\nEXACT-CREATE TRANSCRIPT GOLD: %d memories, %d creation records, %d transcript files scanned" %
          (len(gold), gold_records, transcript_count))
    print("  evidence: create=%d remember-A=%d remember-B=%d; gold by earliest: create=%d remember-A=%d "
          "remember-B=%d; remember calls not counted: failed=%d other-folder=%d no-file=%d" %
          tuple(gold_stats.get(k, 0) for k in (
              "create", "remember-A", "remember-B", "gold-by-create", "gold-by-remember-A",
              "gold-by-remember-B", "remember-fail", "remember-other-folder", "remember-no-file")))
    policy_gold_stats = {}
    for name in ("mtime-only", "permissive", "strict"):
        pairs = [(policies[name][memory], truth) for memory, truth in sorted(gold.items())
                 if memory in policies[name] and policies[name][memory].day is not None]
        stats = error_stats(pairs)
        policy_gold_stats[name] = stats
        print("  %-12s known=%3d/%d exact=%3d (%5.1f%%) <=2d=%3d (%5.1f%%) "
              ">7d=%2d p95=%s max=%s" %
              (name, stats["n"], len(gold), stats["exact"], pct(stats["exact"], stats["n"]),
               stats["within2"], pct(stats["within2"], stats["n"]), stats["over7"],
               str(stats["p95"]), str(stats["max"])))

    print("\nRAW EVIDENCE AGAINST EXACT CREATE (independent of resolver precedence)")
    for source in ("created", "filename", "description", "mtime"):
        corpus_n = sum(source in candidates for candidates in evidence.values())
        pairs = [(evidence[memory][source], truth) for memory, truth in sorted(gold.items())
                 if memory in evidence and source in evidence[memory]]
        stats = error_stats(pairs)
        print("  %-11s corpus=%4d gold=%3d exact=%3d (%5.1f%%) <=2d=%3d "
              ">7d=%2d p95=%s max=%s" %
              (source, corpus_n, stats["n"], stats["exact"],
               pct(stats["exact"], stats["n"]), stats["within2"], stats["over7"],
               str(stats["p95"]), str(stats["max"])))

    print("\nGOLD BY DECISIVE SOURCE")
    for policy_name, wanted in (("strict", ("created", "filename")),
                                ("permissive", ("slug", "created", "descr", "mtime"))):
        for source in wanted:
            pairs = [(policies[policy_name][memory], truth)
                     for memory, truth in sorted(gold.items())
                     if memory in policies[policy_name] and
                     policies[policy_name][memory].source == source and
                     policies[policy_name][memory].day is not None]
            stats = error_stats(pairs)
            if not stats["n"]:
                continue
            print("  %-10s/%-8s n=%3d exact=%3d (%5.1f%%) <=2d=%3d >7d=%2d max=%s" %
                  (policy_name, source, stats["n"], stats["exact"],
                   pct(stats["exact"], stats["n"]), stats["within2"],
                   stats["over7"], str(stats["max"])))

    dream_rows = [row for row in rows if row["name"] not in DREAM_SKIP]
    flags = {}
    print("\nDREAM AGE COUNTERFACTUALS (recent <=8d; old >30d; unknown is neither)")
    print("  %-12s %7s %7s %11s %8s" %
          ("policy", "known", "recent", "real-recent", "old"))
    for name in ("mtime-only", "permissive", "strict"):
        per_memory = {}
        for row in dream_rows:
            per_memory[row["name"]] = age_flags(policies[name][row["name"]], as_of_epoch)
        flags[name] = per_memory
        known = sum(age is not None for age, _recent, _old in per_memory.values())
        recent = sum(recent for _age, recent, _old in per_memory.values())
        real_recent = sum(per_memory[row["name"]][1] and not row["transient"] for row in dream_rows)
        old = sum(old for _age, _recent, old in per_memory.values())
        print("  %-12s %4d/%-2d %7d %11d %8d" %
              (name, known, len(dream_rows), recent, real_recent, old))

    strict_known = {memory for memory, (age, _recent, _old) in flags["strict"].items()
                    if age is not None}
    strict_unknown = set(flags["strict"]) - strict_known
    print("\nCOUNTERFACTUAL ERRORS RELATIVE TO STRICT-KNOWN MEMORIES")
    print("  %-12s %11s %9s %14s %12s %16s %19s" %
          ("policy", "missed-old", "extra-old", "extra-recent", "missed-recent",
           "old-from-unknown", "recent-from-unknown"))
    for name in ("mtime-only", "permissive", "strict"):
        missed_old = sum(flags["strict"][m][2] and not flags[name][m][2] for m in strict_known)
        extra_old = sum(flags[name][m][2] and not flags["strict"][m][2] for m in strict_known)
        extra_recent = sum(flags[name][m][1] and not flags["strict"][m][1] for m in strict_known)
        missed_recent = sum(flags["strict"][m][1] and not flags[name][m][1] for m in strict_known)
        old_unknown = sum(flags[name][m][2] for m in strict_unknown)
        recent_unknown = sum(flags[name][m][1] for m in strict_unknown)
        print("  %-12s %11d %9d %14d %12d %16d %19d" %
              (name, missed_old, extra_old, extra_recent, missed_recent,
               old_unknown, recent_unknown))

    strict_stats = policy_gold_stats["strict"]
    strict_known_corpus = sum(b.day is not None for b in policies["strict"].values())
    gates = [
        ("all synthetic contracts pass", passed == len(tests), "%d/%d" % (passed, len(tests))),
        (">=100 exact-create gold memories", len(gold) >= 100, str(len(gold))),
        (">=75% strict gold coverage",
         strict_stats["n"] >= 0.75 * len(gold) if gold else False,
         "%.1f%%" % pct(strict_stats["n"], len(gold))),
        (">=90% strict exact-day agreement",
         strict_stats["exact"] >= 0.90 * strict_stats["n"] if strict_stats["n"] else False,
         "%.1f%%" % pct(strict_stats["exact"], strict_stats["n"])),
        (">=98% strict agreement within two days",
         strict_stats["within2"] >= 0.98 * strict_stats["n"] if strict_stats["n"] else False,
         "%.1f%%" % pct(strict_stats["within2"], strict_stats["n"])),
        ("zero strict errors over seven days", strict_stats["over7"] == 0,
         str(strict_stats["over7"])),
        (">=75% strict corpus coverage", strict_known_corpus >= 0.75 * len(rows),
         "%.1f%%" % pct(strict_known_corpus, len(rows))),
    ]
    print("\nSHIP GATES")
    for label, ok, observed in gates:
        print("  %s %-45s observed=%s" % ("PASS" if ok else "FAIL", label, observed))

    if all(ok for _label, ok, _observed in gates):
        print("\nVERDICT: SHIP-CANDIDATE (strict resolver only) - created > FULL filename date > "
              "unknown is accurate, mtime-invariant, and sufficiently covered. HOLD the existing "
              "permissive resolver: description and mtime remain untrusted birth sources.")
        return 0
    if len(gold) < 100 or strict_stats["n"] < 0.75 * len(gold):
        print("\nVERDICT: DATA-GATED - exact-create evidence or strict coverage is insufficient; "
              "do not change live age behavior.")
    else:
        print("\nVERDICT: HOLD - the strict resolver failed an accuracy or contract gate; "
              "do not change live age behavior.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
