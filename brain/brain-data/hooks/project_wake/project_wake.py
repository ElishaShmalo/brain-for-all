#!/usr/bin/env python3
"""project_wake.py: SessionStart hook. Points a session in a project folder at its project's newest record.

Design: plan v2 D1 (b), X4 report section B, audit_x4 findings 3-5; fixes of audit_hook.md (2026-11-23).

- Folder to project: the session's cwd (from the SessionStart payload on stdin, else the process cwd) is matched
  against the roots in projects.json beside this file. The longest root that equals cwd or contains it by whole path
  components wins (compared without case on macOS and Windows, whose file systems ignore it). A folder under no root
  gets nothing. A row whose roots is not a list of strings is skipped, and so is a root that is the file-system root,
  the home folder or one of its ancestors.
- Project to record. Supersession is resolved as his supersession.py does it (load_map with frontmatter authority,
  then resolve): the routes are superseded.tsv's rows, overridden by each memory's own superseded_by: pointer (a
  strict one-slug value even when its file is missing; a lenient value - quoted, a comma list's first slug - only
  when its file exists; a qualified pointer, '#' or prose, routes nothing); resolve() walks them for at most 32 hops,
  failing open to the start on a cycle or at an end that is not a memory file (names compared as spelled).
  1. by name: the files <stem>_YYYY_MM_DD.md or <stem>_YYYY_MM_DD_<n>.md (stem: the project id with '-' written
     '_'), whose frontmatter type is project (at top level or directly under metadata:), and that resolve to
     themselves; the newest by the date in the name, then <n>, then created_at;
  2. by route: resolve() from the row's first record.
  If both agree, that record is printed; if they differ, the name result with one more line naming the route's end;
  if only one finds a record, that one; if neither, one line saying so.
- The corpus is ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/memory, the slug from $BRAIN_SLUG (which his O-era code reads), else the
  ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/BRAIN_SLUG marker (which his wake reads), else the home path with '/' written '-'.
- Silent when ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/brain_offline/ALL.flag exists (his global off switch) or a file named OFF sits beside this
  script. Opens regular files only, reads stdin for at most 3 s, keeps no state and writes nothing. Standard library
  only; Python 3.9 or later. Exits 0, silently, on any error.

Usage: as a SessionStart hook (payload on stdin); or `project_wake.py --cwd <folder>` to try one folder by hand;
`project_wake.py --selftest [--keep]` runs the fixtures in a fresh temporary HOME (removed afterwards unless --keep).
"""
import io
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
MAP_FILE = os.path.join(HERE, "projects.json")
MAX_HOPS = 32
DESC_CAP = 200
FM_MAX = 1024 * 1024
STDIN_WAIT_S = 3.0
FOLD_CASE = sys.platform in ("darwin", "win32")

SLUG_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
# his supersession.py, verbatim
FRONTMATTER_RX = re.compile(r"\A(?:﻿)?---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", re.S)
FM_SUPERSEDED_RX = re.compile(r"^[ \t]*superseded_by:[ \t]*([A-Za-z0-9][A-Za-z0-9_-]*)[ \t]*$", re.M)
FM_SUPERSEDED_LEAD_RX = re.compile(
    r"^[ \t]*superseded_by:[ \t]*[\"']?([A-Za-z0-9][A-Za-z0-9_-]*)[\"']?[ \t]*(?:[,#]|[ \t]|$)", re.M)
DESC_RX = re.compile(r"^description:[ \t]*(.*?)[ \t]*$", re.M)
CREATED_AT_RX = re.compile(r"^[ \t]*created_at:[ \t]*[\"']?([^\"'\r\n]*?)[\"']?[ \t]*$", re.M)
KEY_RX = re.compile(r"^([ \t]*)([A-Za-z_][A-Za-z0-9_-]*):[ \t]*(.*?)[ \t]*$")


def home():
    return os.path.expanduser("~")


def claude_dir():
    return os.path.join(home(), ".claude")


def read_small(path, limit=64 * 1024, encoding="utf-8"):
    """A regular file's text, or None (a FIFO, a directory or a missing file is never opened)."""
    if not os.path.isfile(path):
        return None
    try:
        with io.open(path, encoding=encoding, errors="replace") as fh:
            return fh.read(limit)
    except OSError:
        return None


def corpus_slug():
    env = os.environ.get("BRAIN_SLUG", "").strip()
    if env:
        return env
    marker = read_small(os.path.join(os.path.dirname(claude_dir()), "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "dreaming", "BRAIN_SLUG"))
    if marker is not None:
        return marker.strip()  # as his wake: the marker's content, even when empty
    return home().replace("/", "-")


def memory_dir():
    return os.path.join(os.path.dirname(claude_dir()), "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "memory")


def is_off():
    return (os.path.exists(os.path.join(os.path.dirname(claude_dir()), "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "brain_offline", "ALL.flag"))
            or os.path.exists(os.path.join(HERE, "OFF")))


def real(path):
    return os.path.realpath(os.path.expanduser(path))


def fold(path):
    return path.lower() if FOLD_CASE else path


def under(cwd, root):
    """cwd equals root or lies below it by whole path components (never a bare string prefix)."""
    cwd, root = fold(cwd), fold(root)
    if cwd == root:
        return True
    prefix = root if root.endswith(os.sep) else root + os.sep
    return cwd.startswith(prefix)


def is_active(row):
    if "active" not in row:
        return True
    return str(row.get("active")).strip().lower() in ("true", "1", "yes")


def load_map(path=None):
    text = read_small(path or MAP_FILE, limit=FM_MAX, encoding="utf-8-sig")
    if text is None:
        return []
    data = json.loads(text)
    rows = data.get("projects", []) if isinstance(data, dict) else []
    out = []
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not r["id"].strip():
            continue
        roots = r.get("roots")
        if not isinstance(roots, list) or not roots or not all(isinstance(x, str) and x.strip() for x in roots):
            continue
        out.append(r)
    return out


def bad_root(r):
    """The file-system root, the home folder or an ancestor of it: never a project's root."""
    return r == os.sep or under(real(home()), r)


def project_for(cwd, rows):
    """(row, root) of the longest active root holding cwd, or (None, None)."""
    best, best_root = None, None
    for row in rows:
        if not is_active(row):
            continue
        for root in row["roots"]:
            r = real(root)
            if bad_root(r):
                continue
            if under(cwd, r) and (best_root is None or len(r) > len(best_root)):
                best, best_root = row, r
    return best, best_root


def read_frontmatter(path):
    """His _read_frontmatter, then FRONTMATTER_RX: the YAML block's inside, or None."""
    if not os.path.isfile(path):
        return None
    try:
        with io.open(path, "r", encoding="utf-8", errors="replace") as fh:
            first = fh.readline()
            if first.lstrip("﻿").strip() != "---":
                return None
            lines = ["---\n"]
            size = len(first)
            for line in fh:
                size += len(line)
                if size > FM_MAX:
                    return None
                lines.append(line)
                if line.strip() == "---":
                    m = FRONTMATTER_RX.search("".join(lines))
                    return m.group(1) if m else None
    except (OSError, ValueError):
        return None
    return None


def pointer_scope(value):
    """His supersession.pointer_scope: ('whole'|'part'|'none', slugs, qualifier)."""
    v = " ".join((value or "").split())
    if len(v) >= 2 and v[0] in "\"'" and v[-1] == v[0]:
        v = v[1:-1].strip()
    m = re.match(r"[\"']?([A-Za-z0-9][A-Za-z0-9_-]*?)(?:\.md)?[\"']?(?=$|[\s,#(])", v)
    if not m:
        return ("none", [], "")
    first, rest = m.group(1), v[m.end():].strip()
    if not rest:
        return ("whole", [first], "")
    if rest.startswith(","):
        slugs = [first]
        for token in rest[1:].split(","):
            token = token.strip().strip("\"'")
            token = token[:-3] if token.endswith(".md") else token
            if not SLUG_RX.match(token):
                return ("part", [first], rest[1:].strip())
            slugs.append(token)
        return ("whole", slugs, "")
    qualifier = rest[1:].strip() if rest.startswith("#") else rest
    return ("part", [first], qualifier)


def lenient_candidate(fm):
    """His supersession._lenient_candidate on the frontmatter's inside."""
    lead = FM_SUPERSEDED_LEAD_RX.search(fm)
    if not lead or not SLUG_RX.match(lead.group(1)):
        return ""
    line_tail = fm[lead.end(1):].split("\n", 1)[0]
    if "#" in line_tail:
        return ""
    line = fm[lead.start():].split("\n", 1)[0]
    kind, slugs, _q = pointer_scope(line.split(":", 1)[1] if ":" in line else "")
    return slugs[0] if kind == "whole" and slugs and slugs[0] == lead.group(1) else ""


class Corpus(object):
    def __init__(self, mem):
        self.mem = mem
        self.known = set()
        try:
            for e in os.scandir(mem):
                try:
                    if e.name.endswith(".md") and e.is_file():
                        self.known.add(e.name[:-3])
                except OSError:
                    continue
        except OSError:
            pass
        self.canon = {os.path.normcase(s): s for s in self.known}
        self.tsv = {}
        text = read_small(os.path.join(os.path.dirname(claude_dir()), "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "dreaming", "superseded.tsv"), limit=8 * 1024 * 1024)
        for line in (text or "").splitlines():
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            old, new = parts[0].strip(), parts[1].strip()
            if old == "old" or not SLUG_RX.match(old) or not SLUG_RX.match(new):
                continue
            self.tsv[old] = new
        self._fm = {}

    def fm(self, slug):
        if slug not in self._fm:
            self._fm[slug] = read_frontmatter(os.path.join(self.mem, slug + ".md")) if slug in self.known else None
        return self._fm[slug]

    def route(self, slug):
        """routes[slug] as his load_map(include_frontmatter=True) builds it: the file's pointer wins over the tsv."""
        fm = self.fm(slug)
        if fm is not None:
            strict = FM_SUPERSEDED_RX.search(fm)
            if strict:
                target = self.canon.get(os.path.normcase(strict.group(1)), strict.group(1))
            else:
                cand = lenient_candidate(fm)
                target = self.canon.get(os.path.normcase(cand), "") if cand else ""
            if target and SLUG_RX.match(target):
                return target
        return self.tsv.get(slug, "")

    def resolve(self, slug):
        """His supersession.resolve with known_slugs = the memory files: fail open on a cycle or a dead end."""
        original, current, seen = slug, slug, set()
        for _ in range(MAX_HOPS):
            nxt = self.route(current)
            if not nxt:
                if current != original and current in self.known:
                    return current
                return original
            if current in seen:
                return original
            seen.add(current)
            if nxt in seen:
                return original
            current = nxt
        return original


def is_project_type(fm):
    """type: project at top level, or as a direct child of metadata:."""
    in_meta, child_indent = False, None
    for line in fm.splitlines():
        m = KEY_RX.match(line)
        if not m:
            continue
        indent, key, value = len(m.group(1).expandtabs()), m.group(2), m.group(3).strip("\"'")
        if indent == 0:
            in_meta, child_indent = (key == "metadata" and value == ""), None
            if key == "type" and value == "project":
                return True
            continue
        if in_meta:
            if child_indent is None:
                child_indent = indent
            if indent == child_indent and key == "type" and value == "project":
                return True
    return False


def by_name(c, project_id):
    stem = project_id.replace("-", "_")
    name_rx = re.compile(r"^" + re.escape(stem) + r"_(\d{4})_(\d{2})_(\d{2})(?:_(\d+))?$")
    best_key, best = None, ""
    for slug in c.known:
        m = name_rx.match(slug)
        if not m:
            continue
        fm = c.fm(slug)
        if fm is None or not is_project_type(fm):
            continue
        if c.resolve(slug) != slug:
            continue  # superseded
        ca = CREATED_AT_RX.search(fm)
        key = (m.group(1) + m.group(2) + m.group(3), int(m.group(4) or 1), ca.group(1) if ca else "", slug)
        if best_key is None or key > best_key:
            best_key, best = key, slug
    return best


def by_route(c, first):
    return c.resolve(first) if first in c.known else ""


def describe(c, slug):
    m = DESC_RX.search(c.fm(slug) or "")
    desc = m.group(1) if m else ""
    if len(desc) >= 2 and desc[0] == desc[-1] and desc[0] in "\"'":
        desc = desc[1:-1]
    desc = " ".join(desc.split())
    if len(desc) > DESC_CAP:
        desc = desc[:DESC_CAP - 3].rstrip() + "..."
    return desc


def slug_date(slug):
    m = re.search(r"_(\d{4})_(\d{2})_(\d{2})(?:_\d+)?$", slug)
    return "%s-%s-%s" % m.groups() if m else "undated"


def lines_for(cwd, rows=None):
    if rows is None:
        rows = load_map()
    row, _root = project_for(real(cwd), rows)
    if row is None:
        return []
    pid = row["id"].strip()
    c = Corpus(memory_dir())
    a = by_name(c, pid)
    first = row.get("record") if isinstance(row.get("record"), str) else ""
    b = by_route(c, first) if first else ""
    chosen = a or b
    if not chosen:
        return ["[project] %s: no current record found in the memory corpus" % pid]
    out = [
        "[project] This folder belongs to project %s." % pid,
        "[project] Its record: %s - %s (dated %s)." % (chosen, describe(c, chosen), slug_date(chosen)),
        "[project] Read it before work: %s" % os.path.join(c.mem, chosen + ".md"),
    ]
    if a and b and a != b:
        out.append("[project] Note: the supersession route from %s ends at %s; check which is current." % (first, b))
    return out


def read_stdin():
    """The payload, read for at most STDIN_WAIT_S seconds (a writer that never closes stdin cannot hang the hook)."""
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return ""
        import select
        fd = sys.stdin.fileno()
        chunks, total, deadline = [], 0, time.time() + STDIN_WAIT_S
        while total < 4 * 1024 * 1024:
            left = deadline - time.time()
            if left <= 0:
                break
            ready, _w, _x = select.select([fd], [], [], left)
            if not ready:
                break
            b = os.read(fd, 65536)
            if not b:
                break
            chunks.append(b)
            total += len(b)
        return b"".join(chunks).decode("utf-8", "replace")
    except Exception:
        return ""


def payload_cwd():
    try:
        raw = read_stdin()
        data = json.loads(raw) if raw.strip() else {}
        cwd = data.get("cwd") if isinstance(data, dict) else ""
        return cwd if isinstance(cwd, str) and os.path.isabs(cwd) else ""
    except Exception:
        return ""


def emit(text):
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except Exception:
        # a reader that went away: send whatever is still buffered to /dev/null, so the exit stays 0 and quiet
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except Exception:
            pass


def main(argv):
    if "--selftest" in argv:
        return selftest(keep="--keep" in argv)
    try:
        if is_off():
            return 0
        if "--cwd" in argv:
            i = argv.index("--cwd")
            cwd = argv[i + 1] if i + 1 < len(argv) else ""
        else:
            cwd = payload_cwd()
        if not cwd:
            cwd = os.getcwd()
        out = lines_for(cwd)
        if out:
            emit("\n".join(out) + "\n")
    except Exception:
        pass
    return 0


# ---------------------------------------------------------------- selftest

def _write(path, text):
    d = os.path.dirname(path)
    if not os.path.isdir(d):
        os.makedirs(d)
    with io.open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _rec(mem, slug, desc, mtype="project", extra="", top=""):
    _write(os.path.join(mem, slug + ".md"),
           "---\nname: %s\ndescription: \"%s\"\n%smetadata:\n  type: %s\n%s  status: provisional\n---\n\nBody of %s.\n"
           % (slug, desc, top, mtype, extra, slug))


# the settings command apply_fix.py writes (project_cmd), mirrored here so the selftest needs no package
def settings_cmd(script, python):
    import shlex
    q, p = shlex.quote(script), shlex.quote(python)
    return "if [ -f %s ] && [ -f %s ] && [ -x %s ]; then %s -s -B %s; fi" % (q, p, p, p, q)


def selftest(keep=False):
    import shutil
    import subprocess
    import tempfile
    failures = []

    def check(label, ok, got=""):
        print(("ok    " if ok else "FAIL  ") + label + ("" if ok else "   got: %r" % (got,)))
        if not ok:
            failures.append(label)

    # the shipped map: rows well formed, roots distinct, none refused
    try:
        rows = load_map()
        roots = [real(r) for row in rows for r in row["roots"]]
        # a new install ships the list empty: rows are added as projects are made (ADD_A_PROJECT.md)
        check("shipped projects.json: %d rows, roots distinct" % len(rows), len(roots) == len(set(roots)))
        check("shipped projects.json: every id gives a stem", all(re.match(r"^[a-z0-9-]+$", r["id"]) for r in rows))
        check("shipped projects.json: no root refused", not any(bad_root(r) for r in roots))
    except Exception as exc:
        check("shipped projects.json loads", False, repr(exc))

    tmp = tempfile.mkdtemp(prefix="project_wake_selftest_")
    try:
        h = os.path.join(tmp, "home")
        mem = os.path.join(h, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "memory")
        os.makedirs(mem)
        _write(os.path.join(h, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "dreaming", "BRAIN_SLUG"), "-fake-slug\n")
        hookdir = os.path.join(tmp, "hookdir")
        os.makedirs(hookdir)
        shutil.copy(os.path.abspath(__file__), os.path.join(hookdir, "project_wake.py"))
        mp = os.path.join(h, "mp")
        subs = ("alpha", "alpha-old", "beta", "gamma", "delta", "eps", "zeta", "eta", "checks", "alpha/deep/er",
                "cyc", "hops", "cat", "quo", "prec", "comma", "mid", "case", "part", "nest")
        for sub in subs:
            os.makedirs(os.path.join(mp, sub))
        os.makedirs(os.path.join(h, "Brain"), exist_ok=True)
        os.makedirs(os.path.join(tmp, "elsewhere"))
        os.symlink(os.path.join(mp, "beta"), os.path.join(h, "beta-link"))
        rows = [
            {"id": "masters-thesis", "roots": ["~/mp"], "record": "masters_thesis_2026_10_24", "active": True},
            {"id": "alpha", "roots": ["~/mp/alpha/"], "record": "alpha_2026_11_01", "active": True},
            {"id": "beta", "roots": ["~/mp/beta"], "record": "beta_2026_11_01", "active": True},
            {"id": "gamma", "roots": ["~/mp/gamma"], "record": "gamma_2026_11_01", "active": True},
            {"id": "delta", "roots": ["~/mp/delta"], "record": "delta_2026_11_01", "active": True},
            {"id": "eps", "roots": ["~/mp/eps"], "record": "eps_2026_11_01", "active": True},
            {"id": "zeta", "roots": ["~/mp/zeta"], "record": "zeta_2026_11_01", "active": "false"},
            {"id": "eta", "roots": ["~/mp/eta"], "record": "eta_2026_11_01"},
            {"id": "cyc", "roots": ["~/mp/cyc"], "record": "cyc_2026_11_01"},
            {"id": "hops", "roots": ["~/mp/hops"], "record": "hops_2026_11_01"},
            {"id": "cat", "roots": ["~/mp/cat"], "record": "cat_2026_11_01"},
            {"id": "quo", "roots": ["~/mp/quo"], "record": "quo_2026_11_01"},
            {"id": "prec", "roots": ["~/mp/prec"], "record": "prec_2026_11_01"},
            {"id": "comma", "roots": ["~/mp/comma"], "record": "comma_2026_11_01"},
            {"id": "mid", "roots": ["~/mp/mid"], "record": "mid_2026_11_01"},
            {"id": "case", "roots": ["~/mp/case"], "record": "case_2026_11_01"},
            {"id": "part", "roots": ["~/mp/part"], "record": "part_2026_11_01"},
            {"id": "nest", "roots": ["~/mp/nest"], "record": "nest_none_2026_11_01"},  # no route: tests the name lookup alone
            # rows the map must refuse or skip, without silencing the others
            {"id": "badint", "roots": 5, "record": "x_2026_11_01"},
            {"id": "badstr", "roots": "~/mp/alpha", "record": "x_2026_11_01"},
            {"id": "tilde", "roots": ["~"], "record": "masters_thesis_2026_10_24"},
            {"id": "slash", "roots": ["/"], "record": "masters_thesis_2026_10_24"},
            {"id": "above", "roots": [os.path.dirname(h)], "record": "masters_thesis_2026_10_24"},
        ]
        with io.open(os.path.join(hookdir, "projects.json"), "w", encoding="utf-8-sig") as fh:  # with a BOM
            json.dump({"projects": rows}, fh)
        _rec(mem, "masters_thesis_2026_10_24", "[PROVISIONAL] the thesis page")
        _rec(mem, "masters_thesis_2026_10_25", "x" * 400)  # newer, long description: capped
        # alpha: two records routed by superseded.tsv, plus files sharing the stem that must not count
        _rec(mem, "alpha_2026_11_01", "[PROVISIONAL] alpha first")
        _rec(mem, "alpha_2026_11_09", "[PROVISIONAL] alpha second")
        _rec(mem, "alpha_2026_11_20_lesson", "a feedback record that shares the stem", mtype="feedback")
        _rec(mem, "alpha_notes_2026_11_25", "a project record whose name is not stem plus date")
        _rec(mem, "alpha_2026_11_30", "a newer record of another type", mtype="feedback")
        # beta: indented superseded_by: chain to a same-day second record _2
        _rec(mem, "beta_2026_11_01", "[PROVISIONAL] beta first", extra="  superseded_by: beta_2026_11_05\n")
        _rec(mem, "beta_2026_11_05", "[PROVISIONAL] beta second", extra="  superseded_by: beta_2026_11_05_2\n")
        _rec(mem, "beta_2026_11_05_2", "[PROVISIONAL] beta third, same day")
        # gamma: a newer stem match filed without a route -> disagreement line
        _rec(mem, "gamma_2026_11_01", "[PROVISIONAL] gamma first")
        _rec(mem, "gamma_2026_11_10", "[PROVISIONAL] gamma filed without --supersedes")
        # delta: a strict pointer to a missing file fails open: the first record stays current
        _rec(mem, "delta_2026_11_01", "[PROVISIONAL] delta first", extra="  superseded_by: delta_missing_2026_11_02\n")
        # eps: superseded by a record under another stem (top-level pointer): found by the route only, no note
        _rec(mem, "eps_2026_11_01", "[PROVISIONAL] eps first", top="superseded_by: epsilon_project_2026_11_03\n")
        _rec(mem, "epsilon_project_2026_11_03", "[PROVISIONAL] eps under another name")
        # eta: no record at all -> one line
        # cyc: a two-file cycle -> both fail open; the newest by name is printed, the route stays at the start
        _rec(mem, "cyc_2026_11_01", "c1", extra="  superseded_by: cyc_2026_11_02\n")
        _rec(mem, "cyc_2026_11_02", "c2", extra="  superseded_by: cyc_2026_11_01\n")
        # hops: a chain of 40 records: the walk stops after 32 hops and fails open to the start
        for i in range(1, 41):
            _rec(mem, "hops_2026_11_%02d" % i if i <= 28 else "hops_2026_12_%02d" % (i - 28), "h%d" % i,
                 extra=("  superseded_by: %s\n" % ("hops_2026_11_%02d" % (i + 1) if i + 1 <= 28 else
                                                  "hops_2026_12_%02d" % (i + 1 - 28))) if i < 40 else "")
        # cat: two records of one day, ordered by created_at
        _rec(mem, "cat_2026_11_01", "cat first", extra="  created_at: 2026-11-01T08:00:00\n")
        _rec(mem, "cat_2026_11_05", "cat early", extra="  created_at: 2026-11-05T08:00:00\n")
        _rec(mem, "cat_2026_11_05_1", "cat late", extra="  created_at: 2026-11-05T20:00:00\n")
        # quo: a quoted pointer (lenient) to an existing file routes
        _rec(mem, "quo_2026_11_01", "quo first", extra="  superseded_by: \"quo_2026_11_02\"\n")
        _rec(mem, "quo_2026_11_02", "quo second")
        # prec: the file's strict pointer names a missing file, the tsv a real one: the file wins and fails open
        _rec(mem, "prec_2026_11_01", "prec first", extra="  superseded_by: prec_missing_2026_11_09\n")
        _rec(mem, "prec_2026_11_02", "prec second, filed without --supersedes but routed by the tsv")
        # comma: a comma list routes to its first slug
        _rec(mem, "comma_2026_11_01", "comma first", extra="  superseded_by: comma_2026_11_02, comma_other_2026_11_03\n")
        _rec(mem, "comma_2026_11_02", "comma second")
        _rec(mem, "comma_other_2026_11_03", "comma other")
        # mid: a tsv chain whose middle file is missing still routes to its end
        _rec(mem, "mid_2026_11_01", "mid first")
        _rec(mem, "mid_2026_11_03", "mid third")
        # case: a pointer spelled with other case names no file (names compared as spelled): fails open, no note
        _rec(mem, "case_2026_11_01", "case first", extra="  superseded_by: Case_2026_11_02\n")
        _rec(mem, "case_2026_11_02", "case second")
        # part: a qualified pointer routes nothing
        _rec(mem, "part_2026_11_01", "part first", extra="  superseded_by: part_2026_11_02 # only its second half\n")
        _rec(mem, "part_2026_11_02", "part second")
        # nest: a type: project nested deeper than metadata's children does not count
        _write(os.path.join(mem, "nest_2026_11_01.md"),
               "---\nname: nest_2026_11_01\ndescription: \"nest\"\nmetadata:\n  type: feedback\n  extra:\n"
               "    type: project\n---\nbody\n")
        _write(os.path.join(h, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "dreaming", "superseded.tsv"),
               "old\tcorrection\nalpha_2026_11_01\talpha_2026_11_09\nprec_2026_11_01\tprec_2026_11_02\n"
               "mid_2026_11_01\tmid_2026_11_02\nmid_2026_11_02\tmid_2026_11_03\nbroken line\n")

        script = os.path.join(hookdir, "project_wake.py")
        env = dict(os.environ)
        env.pop("BRAIN_SLUG", None)
        env["HOME"] = h

        def run(cwd_payload, raw=None, cwd=None, args=(), extra_env=None):
            data = raw if raw is not None else json.dumps({"hook_event_name": "SessionStart", "cwd": cwd_payload})
            e = dict(env)
            e.update(extra_env or {})
            p = subprocess.run([sys.executable, "-s", "-B", script] + list(args), input=data.encode("utf-8"),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=e, cwd=cwd or tmp, timeout=30)
            return p.returncode, p.stdout.decode("utf-8"), p.stderr.decode("utf-8")

        def rec_of(out):
            m = re.search(r"Its record: (\S+) ", out)
            return m.group(1) if m else ""

        J = lambda *p: os.path.join(mp, *p)
        rc, out, err = run(J("alpha"))
        check("alpha: newest by name = route end (tsv); BOM in projects.json and bad rows do not silence it",
              rc == 0 and rec_of(out) == "alpha_2026_11_09" and "Note:" not in out and not err, out + err)
        check("alpha: three lines, path line", out.count("\n") == 3 and os.path.join(mem, "alpha_2026_11_09.md") in out, out)
        rc, out, err = run(J("alpha", "deep", "er"))
        check("a folder deep under alpha gets alpha", "project alpha." in out, out)
        rc, out, err = run(J("alpha").upper() if sys.platform == "darwin" else J("alpha"))
        check("alpha typed in upper case (macOS) gets alpha", "project alpha." in out, out)
        rc, out, err = run(J("alpha-old"))
        check("sibling alpha-old (string prefix) falls to masters-thesis, not alpha", "project masters-thesis." in out, out)
        rc, out, err = run(J("beta"))
        check("beta: indented chain to the same-day _2", rec_of(out) == "beta_2026_11_05_2" and "Note:" not in out, out)
        rc, out, err = run(os.path.join(h, "beta-link"))
        check("a symlink into beta gets beta", "project beta." in out, out)
        rc, out, err = run(J("gamma"))
        check("gamma: name result, disagreement line names the route end",
              rec_of(out) == "gamma_2026_11_10" and "Note: the supersession route from gamma_2026_11_01 ends at gamma_2026_11_01" in out, out)
        rc, out, err = run(J("delta"))
        check("delta: strict pointer to a missing file fails open", rec_of(out) == "delta_2026_11_01" and "Note:" not in out, out)
        rc, out, err = run(J("eps"))
        check("eps: record under another stem, by the route, no note", rec_of(out) == "epsilon_project_2026_11_03" and "Note:" not in out, out)
        rc, out, err = run(J("zeta"))
        check("zeta (active \"false\") falls to masters-thesis", "project masters-thesis." in out, out)
        rc, out, err = run(J("eta"))
        check("eta (no active key = active): no record -> one line",
              rc == 0 and out == "[project] eta: no current record found in the memory corpus\n", out)
        rc, out, err = run(J("cyc"))
        check("cyc: a cycle fails open: both current; newest by name, note from the start",
              rec_of(out) == "cyc_2026_11_02" and "ends at cyc_2026_11_01" in out, out)
        rc, out, err = run(J("hops"))
        check("hops: 40-long chain: the walk stops at 32 hops and fails open",
              rec_of(out) == "hops_2026_12_12" and "ends at hops_2026_11_01" in out, out)
        rc, out, err = run(J("cat"))
        check("cat: same date, the later _1 / created_at wins", rec_of(out) == "cat_2026_11_05_1", out)
        rc, out, err = run(J("quo"))
        check("quo: a quoted pointer routes", rec_of(out) == "quo_2026_11_02" and "Note:" not in out, out)
        rc, out, err = run(J("prec"))
        check("prec: the file's pointer beats the tsv row, fails open; the tsv-only target is a newer stem match",
              rec_of(out) == "prec_2026_11_02" and "ends at prec_2026_11_01" in out, out)
        rc, out, err = run(J("comma"))
        check("comma: a comma list routes to its first slug", rec_of(out) == "comma_2026_11_02" and "Note:" not in out, out)
        rc, out, err = run(J("mid"))
        check("mid: a tsv chain through a missing middle file reaches its end", rec_of(out) == "mid_2026_11_03" and "Note:" not in out, out)
        rc, out, err = run(J("case"))
        check("case: a pointer in other case names no file: fails open, so the newer stem match shows with a note",
              rec_of(out) == "case_2026_11_02" and "ends at case_2026_11_01" in out, out)
        rc, out, err = run(J("part"))
        check("part: a qualified pointer routes nothing", rec_of(out) == "part_2026_11_02" and "ends at part_2026_11_01" in out, out)
        rc, out, err = run(J("nest"))
        check("nest: a nested type: project does not count -> no record line",
              out == "[project] nest: no current record found in the memory corpus\n", out)
        rc, out, err = run(J("checks"))
        check("checks/ gets masters-thesis, newest by name, description capped",
              "project masters-thesis." in out and "masters_thesis_2026_10_25" in out and ("x" * 198) not in out and "..." in out, out)
        day = out.replace(mem, "{{USERPROFILE}}/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/memory")
        check("output under 600 bytes with the day's corpus path", len(day.encode("utf-8")) < 600, len(day))
        rc, out, err = run(h)
        check("HOME gets nothing (a ~ root, a / root and a root above HOME are refused)", rc == 0 and out == "" and err == "", out + err)
        rc, out, err = run(os.path.join(h, "Brain"))
        check("~/Brain gets nothing", rc == 0 and out == "", out)
        rc, out, err = run(os.path.join(tmp, "elsewhere"))
        check("a folder outside HOME gets nothing (the / root is refused)", rc == 0 and out == "", out)
        rc, out, err = run(None, raw="", cwd=J("alpha"))
        check("empty stdin: falls back to the process cwd", "project alpha." in out, out)
        rc, out, err = run(None, raw="{not json", cwd=J("beta"))
        check("malformed payload: process cwd, exit 0, no stderr", rc == 0 and "project beta." in out and err == "", out + err)
        rc, out, err = run(None, raw='{"cwd": 5}', cwd=J("beta"))
        check("cwd not a string: process cwd", rc == 0 and "project beta." in out and err == "", out + err)
        rc, out, err = run(None, raw='{"cwd": "mp/alpha"}', cwd=J("beta"))
        check("a relative cwd is not trusted: process cwd", rc == 0 and "project beta." in out, out)
        rc, out, err = run(None, raw='["a list"]', cwd=J("beta"))
        check("a payload that is not an object: process cwd", rc == 0 and "project beta." in out, out)
        rc, out, err = run(None, args=("--cwd", J("beta")))
        check("--cwd by hand", "project beta." in out, out)

        # a stdin that never closes: the hook answers within its wait, from the payload already sent
        p = subprocess.Popen([sys.executable, "-s", "-B", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env=env, cwd=tmp)
        p.stdin.write(json.dumps({"cwd": J("alpha")}).encode("utf-8"))
        p.stdin.flush()
        t0 = time.time()
        rc_wait = None
        while time.time() - t0 < STDIN_WAIT_S + 10 and rc_wait is None:
            rc_wait = p.poll()
            time.sleep(0.05)
        took = time.time() - t0
        if rc_wait is None:
            p.kill()
        o = p.stdout.read().decode("utf-8")
        p.stdin.close()
        check("stdin never closed: exits 0 within the wait, with the payload's project",
              rc_wait == 0 and took < STDIN_WAIT_S + 5 and "project alpha." in o, (rc_wait, round(took, 2), o))

        # a reader that closes stdout early: exit 0, nothing on stderr
        p = subprocess.Popen([sys.executable, "-s", "-B", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env=env, cwd=tmp)
        p.stdout.close()
        p.stdin.write(json.dumps({"cwd": J("alpha")}).encode("utf-8"))
        p.stdin.close()
        rc_bp = p.wait(timeout=30)
        e = p.stderr.read().decode("utf-8")
        check("stdout closed by its reader: exit 0, no stderr", rc_bp == 0 and e == "", (rc_bp, e))

        # a FIFO at superseded.tsv is never opened (no hang)
        tsv = os.path.join(h, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "dreaming", "superseded.tsv")
        os.rename(tsv, tsv + ".was")
        os.mkfifo(tsv)
        t0 = time.time()
        rc, out, err = run(J("beta"))
        check("a FIFO at superseded.tsv: no hang, beta still resolved by its own pointers",
              rc == 0 and rec_of(out) == "beta_2026_11_05_2" and time.time() - t0 < 10, out + err)
        os.rename(tsv, tsv + ".fifo")
        os.rename(tsv + ".was", tsv)

        # the corpus name: $BRAIN_SLUG first, then the marker, then the home fallback
        alt = os.path.join(h, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "memory")
        _rec(alt, "alpha_2026_12_01", "alpha in the env corpus")
        rc, out, err = run(J("alpha"), extra_env={"BRAIN_SLUG": "-env-slug"})
        check("$BRAIN_SLUG does not move the corpus: the brain home's memory is read", rec_of(out) == "alpha_2026_12_01" and os.path.join(alt, "alpha_2026_12_01.md") in out, out)
        fb = os.path.join(h, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "memory")
        _rec(fb, "alpha_2026_12_02", "alpha in the fallback corpus")
        os.rename(os.path.join(h, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "dreaming", "BRAIN_SLUG"), os.path.join(h, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "dreaming", "BRAIN_SLUG.was"))
        rc, out, err = run(J("alpha"))
        check("no env, no marker: still the brain home's memory", rec_of(out) == "alpha_2026_12_02", out + err)
        os.rename(os.path.join(h, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "dreaming", "BRAIN_SLUG.was"), os.path.join(h, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "dreaming", "BRAIN_SLUG"))

        # off switches
        offdir = os.path.join(h, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "brain_offline")
        os.makedirs(offdir)
        _write(os.path.join(offdir, "ALL.flag"), "")
        rc, out, err = run(J("alpha"))
        check("ALL.flag: silent", rc == 0 and out == "" and err == "", out + err)
        os.rename(os.path.join(offdir, "ALL.flag"), os.path.join(offdir, "ALL.flag.was"))
        _write(os.path.join(hookdir, "OFF"), "")
        rc, out, err = run(J("alpha"))
        check("OFF beside the script: silent", rc == 0 and out == "" and err == "", out + err)
        os.rename(os.path.join(hookdir, "OFF"), os.path.join(hookdir, "OFF.was"))
        rc, out, err = run(J("alpha"))
        check("switches cleared: speaks again", "project alpha." in out, out)

        # broken map: exit 0, no traceback
        os.rename(os.path.join(hookdir, "projects.json"), os.path.join(hookdir, "projects.json.was"))
        rc, out, err = run(J("alpha"))
        check("projects.json missing: silent, exit 0", rc == 0 and out == "" and err == "", out + err)
        _write(os.path.join(hookdir, "projects.json"), "{broken")
        rc, out, err = run(J("alpha"))
        check("projects.json malformed: silent, exit 0", rc == 0 and out == "" and err == "", out + err)
        os.rename(os.path.join(hookdir, "projects.json"), os.path.join(hookdir, "projects.json.broken"))
        os.rename(os.path.join(hookdir, "projects.json.was"), os.path.join(hookdir, "projects.json"))

        # the settings command form: a missing script or a missing Python exits 0 and prints nothing
        missing = os.path.join(tmp, "nowhere", "project_wake.py")
        for label, cmd in (("missing script", settings_cmd(missing, sys.executable)),
                           ("missing Python", settings_cmd(script, os.path.join(tmp, "nowhere", "python3"))),
                           ("Python path that is a directory", settings_cmd(script, os.path.join(tmp, "elsewhere")))):
            p = subprocess.run(["/bin/sh", "-c", cmd], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            check("settings command with a %s: exit 0, silent" % label,
                  p.returncode == 0 and not p.stdout and not p.stderr, (p.returncode, p.stdout, p.stderr))
    finally:
        if keep:
            print("kept: " + tmp)
        else:
            shutil.rmtree(tmp, ignore_errors=True)
    print("selftest: %s (%d failed)" % ("PASS" if not failures else "FAIL", len(failures)))
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
