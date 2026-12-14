"""brain_data_guard.py - brain data is never deleted raw; it leaves only through a checked GitHub copy.

9 Nov 2026 (a fleet message, the user's words): "brain records, images, anything made by ai get uploaded to github in the
correct place, added to the network and the brain, and deleted from the local computer". That overtakes the 26 Sep law
below for data whose GitHub copy is checked. This gate still refuses a RAW delete of brain data (no check happened);
the refusal points at gh_offload/gh_offload.py where it is installed, which uploads, verifies GitHub's sha256, writes a
restore stub and only then deletes. A `python gh_offload.py ...` command contains no delete call and is not refused.
The protected names are judged on the text of the command and, through the shell reader below, on the paths a delete
would act on after cd, variables and globs (6 Dec 2026: only the spelled-out form was refused before).

Original law, kept for the record:

Written at the author's request. A PreToolUse gate
on Bash and PowerShell: a command whose command word deletes (rm, rmdir, del, erase, rd, unlink, shred, Remove-Item,
Clear-Content, find -delete or -exec rm, git rm, git clean, or python calling os.remove, os.unlink, shutil.rmtree,
Path.unlink) and that names brain data is refused, with the reason. Protected:

  ~/.claude/projects (session transcripts and the memories)       ~/.codex/sessions (Codex rollouts)
  ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/brain_graph (events, live logs, learned edges, study)  ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming logs (reflex fires, served notes,
  outcomes, memory access, retrievals, judgments, math serves and fetches) and .math_sense_sessions
  brain-repo: 11_raw_session_transcripts, 01_ai_consciousness, and the brain_graph,
  brain_improvement, audits and dreaming trees of 12_cognitive_architecture
  math-brain-build/local/population, math-brain-main/export, bank_recall_keys_quarantine
  and, since 6 Dec 2026, the Mac's brain-data (the card store clone) and export/population
Things rebuilt from those sources stay deletable: *.tmp, *.new, *.old, *.lock, __pycache__, *.pyc, the rebuilt store
and sidecar, the study's cut stores, the hook's per-session state. A word inside an echo or a grep is not a command word
and does not trip it. Every refusal is logged to ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/brain_graph/logs/guard.log. There is no override: only his
words in a live session change the law.

The live math store on the Mac, ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/population (also reached as ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/...
and through $MATHBRAIN_STORE), is judged by what a command would act on, not by its text. Each argument of rm, rmdir,
unlink, shred, find -delete or -exec rm, xargs rm and git clean -x/-X is resolved the way the shell and rm see it:
quotes, ~, $VAR from the environment and from assignments and for-loops in the command, the last cd, globs, symlinks in
parent folders, and a trailing slash that follows a link. It is refused when it is the store, a folder that holds the
store, or a file in the store other than the ones the framework rebuilds (STORE_REBUILT and the rebuildable names
above). Overwriting a store file (>, truncate, cp onto it, dd of=, tee) is refused too. mv is not covered: store swaps
and renames are done with mv on the owner's go. This part is active only where the store folder exists.
"""

import sys
if __name__ == "__main__" and any(arg in ("-h", "--help") for arg in sys.argv[1:]):
    print(__doc__ or "No command-line options.")
    raise SystemExit(0)

import glob
import itertools
import json
import os
import re
import stat
import sys
import time

LOG = os.path.join(os.path.expanduser("~"), "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "brain_graph", "logs", "guard.log")
PROTECTED = re.compile(
    r"(?i)(?:\.claude[\\/]+projects\b|{{BRAIN_NAME}}[\\/]+memory\b|\.codex[\\/]+sessions\b|(?:\.claude|[\\/]runtime)[\\/]+brain_graph\b|"
    r"(?:\.claude|[\\/]runtime)[\\/]+dreaming[\\/]+(?:instinct_fires|instinct_suppressed|surfaced|outcomes|memory_access|retrievals|"
    r"judged_nightly|shadow_fires|consciousness|salience|eligibility_credit|reality_log|mathbrain_fetches|"
    r"mathbrain_silence|coactivation|spread_edges|keyword_graph|keyword_nodes|\.math_sense_sessions)|"
    r"brain-repo[\\/]+(?:11_raw_session_transcripts|01_ai_consciousness|"
    r"12_cognitive_architecture[\\/]+(?:brain_graph|brain_improvement|audits|dreaming))|"
    r"math-brain-build[\\/]+local[\\/]+population|math-brain-main[\\/]+export|bank_recall_keys_quarantine|"
    r"codex_fleet[\\/]+movies[\\/]+out\b|"
    # 6 Dec 2026 (the owner's yes, Q46 of the sweep): the Mac's card store clone and the exported population
    r"{{BRAIN_NAME}}[\\/]+brain-data\b|{{BRAIN_NAME}}[\\/]+export[\\/]+population\b)")
# the film pictures, kept for reuse in later films; a runner deleted 1,954 of them on 11 Oct past an advisory reflex
PICTURES = re.compile(r"(?i)codex_fleet[\\/]+movies[\\/]+out\b")
# a path-like token is a run of non-separator characters that holds one of these words (split first, then tested: the
# single regex this replaces backtracked quadratically on a long token)
PATHTOK = re.compile(r"""[^\s'"`;|&()<>]+""")
PATHKEY = re.compile(r"(?i)\.claude|{{BRAIN_NAME}}|\.codex|brain-repo|math-brain-build|math-brain-main|bank_recall_keys_quarantine|"
                     r"codex_fleet")
DERIVED = re.compile(r"(?i)(?:\.tmp\b|\.new\b|\.old\b|\.lock\b|\.pyc\b|__pycache__|[\\/]store\.(?:new|old)\b|"
                     r"sidecar\.sqlite\.new|[\\/]study[\\/]+(?:store_wf|sidecar_wf|cut)|[\\/]live[\\/]+sessions\b|"
                     r"\.tmp\.\d+|(?:^|[\\/_.-])cache(?:[\\/_.-]|$)|"
                     # 9 Dec 2026, the owner's ruling (T-20261209-010, item 3 c): an unlanded draft bundle may be deleted, as
                     # /remember's FIX step says; only a file ending .json.pending directly under brain-data's inbox/<store>/
                     # or bundles/<store>/ (a landed .json, a folder or anything else there stays refused)
                     r"brain-data[\\/]+(?:inbox|bundles)[\\/]+[^\\/]+[\\/]+[^\\/]+\.json\.pending$)")
DELETE_WORDS = {"rm", "rmdir", "del", "erase", "rd", "unlink", "shred", "remove-item", "ri", "clear-content",
                "remove-itemproperty"}
PY_DELETE = re.compile(r"os\.remove|os\.unlink|shutil\.rmtree|\.unlink\(|os\.rmdir|send2trash|os\.removedirs")
LEAD_SKIP = {"sudo", "command", "builtin", "exec", "nohup", "time", "xargs", "&", "call", "cmd", "/c", "powershell",
             "powershell.exe", "pwsh", "-command", "-c", "-noprofile", "timeout",
             "do", "then", "else", "elif", "if", "while", "until", "{", "!", "env"}
OPT_ARG = {"xargs": {"-I", "-J", "-L", "-n", "-P", "-R", "-S", "-d", "-E", "-s", "-a"}, "env": {"-u", "-C", "-S", "-P"}}


def pipelines(cmd):
    """Split a command into pipelines at ; && || and newlines (quotes are not parsed: an approximation that errs
    toward seeing more pipelines, never fewer)."""
    return [p for p in re.split(r"\|\||&&|;|\n", cmd) if p.strip()]


def first_word(seg):
    toks = seg.strip().split()
    i = 0
    while i < len(toks) and (toks[i].lower() in LEAD_SKIP or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[i])
                             or toks[i].isdigit()):
        i += 1
        if toks[i - 1].lower() in OPT_ARG:   # xargs -0 rm, xargs -I {} rm, env -u X rm: the options are not the command
            takes = OPT_ARG[toks[i - 1].lower()]
            while i < len(toks) and toks[i].startswith("-") and len(toks[i]) > 1:
                i += 2 if toks[i] in takes else 1
    if i >= len(toks):
        return ""
    w = toks[i].strip("'\"`(").lower().replace("\\", "/").rsplit("/", 1)[-1]
    return w[:-4] if w.endswith(".exe") else w


PY_DELETE_ARG = re.compile(r"""(?:os\.remove|os\.unlink|shutil\.rmtree|os\.rmdir|os\.removedirs|send2trash(?:\.send2trash)?)"""
                           r"""\(\s*r?(['"])((?:(?!\1).)+)\1|Path\(\s*r?(['"])((?:(?!\3).)+)\3\s*\)\.unlink""")
REPO_REL = re.compile(r"(?i)(?:^|[\s'\"])(?:\./)?((?:11_raw_session_transcripts|01_ai_consciousness|"
                      r"12_cognitive_architecture[\\/]+(?:brain_graph|brain_improvement|audits|dreaming))"
                      r"[^\s'\"`;|&()<>]*)")

# PY_DELETE_ARG reads only a literal straight inside the call, so os.remove(os.path.expanduser('~/..')),
# os.remove(os.path.join(os.path.expanduser("~"), "Brain", ..)) and Path(os.path.expanduser('~/..')).unlink() passed.
# Read the call's whole argument instead and join its string literals (ported from the 5 Nov framework fix; its
# SANDBOX exception is not part of this guard). A join with no home anchor and no absolute start stays allowed.
PY_DEL_CALL = re.compile(r"(?:os\.remove|os\.unlink|shutil\.rmtree|os\.rmdir|os\.removedirs|send2trash(?:\.send2trash)?)\(")
PY_DEL_METHOD = re.compile(r"(?<!\bos)\.(?:unlink|rmdir)\(")
PY_LIT = re.compile(r"""r?(['"])(.*?)\1""")
PY_HOME = re.compile(r"expanduser|Path\.home\(\)|environ(?:\.get\(|\[)\s*['\"](?:HOME|USERPROFILE)|"
                     r"getenv\(\s*['\"](?:HOME|USERPROFILE)")


def _balanced(s, i):
    """Text from s[i] (just past an opening paren) to its closing paren, or 600 characters."""
    depth = 1
    for j in range(i, min(len(s), i + 600)):
        depth += {"(": 1, ")": -1}.get(s[j], 0)
        if depth == 0:
            return s[i:j]
    return s[i:i + 600]


def _py_delete_targets(cmd):
    """The paths python delete calls in cmd would act on, as far as their string literals tell."""
    cmd = cmd.replace('\\"', '"').replace("\\'", "'")   # python -c "...\"x\"..." quoting
    spans = [_balanced(cmd, m.end()) for m in PY_DEL_CALL.finditer(cmd)]
    for m in PY_DEL_METHOD.finditer(cmd):
        head = re.split(r";|\n", cmd[max(0, m.start() - 400):m.start()])[-1]
        k = max(head.rfind("Path("), head.rfind("Path.home("))
        if k >= 0:
            spans.append(head[k:])
    out = []
    for sp in spans:
        home = PY_HOME.search(sp)
        lits = [x.group(2) for x in PY_LIT.finditer(sp)]
        lits = [x for x in lits if x and (x != "~" or not home) and x not in ("HOME", "USERPROFILE")]
        if not lits:
            continue
        p = "/".join(x.strip("/\\") if i else x.rstrip("/\\") for i, x in enumerate(lits))
        if home and not p.startswith(("~", "/")):
            p = "~/" + p
        if p.startswith(("~", "/")) or re.match(r"^[A-Za-z]:", p):
            out.append(p)
    return out


def text_verdict(cmd, cwd=""):
    """(deny, protected paths named) for one command string; cwd resolves a git path relative to the brain repo."""
    cmd = cmd or ""
    # python code is read whole (its own ';' are not shell separators): the path inside the delete call decides
    if re.search(r"(?i)\bpython[\w.]*\b|\bpy\s", cmd):
        for m in PY_DELETE_ARG.finditer(cmd):
            p = m.group(2) or m.group(4) or ""
            if PROTECTED.search(p) and not DERIVED.search(p):
                return True, [p]
        hit = [p for p in _py_delete_targets(cmd) if PROTECTED.search(p) and not DERIVED.search(p)]
        if hit:
            return True, hit
    in_repo = "brain-repo" in (cwd or "").replace("\\", "/").lower()
    for pl in pipelines(cmd):
        segs = pl.split("|")
        words = [first_word(s) for s in segs]
        deletes = any(w in DELETE_WORDS for w in words)
        if not deletes:
            for w, s in zip(words, segs):
                if w == "find" and (re.search(r"\s-delete\b", s) or re.search(r"-exec(?:dir)?\s+(?:rm|shred|unlink)\b", s)):
                    deletes = True
                elif w == "git":
                    g = re.search(r"\bgit\b(?:\s+-C\s+(\S+))?(?:\s+-c\s+\S+)*\s+(rm|clean)\b(.*)", s)
                    if g:
                        repo = (g.group(1) or "").replace("\\", "/").lower()
                        if "brain-repo" in repo or (not g.group(1) and (in_repo or
                                                                                          "brain-repo" in cmd.lower())):
                            rel = [m.group(1) for m in REPO_REL.finditer(g.group(3)) if not DERIVED.search(m.group(1))]
                            if g.group(2) == "clean" or rel:
                                return True, ["brain-repo/" + (rel[0] if rel else "(git clean)")]
                        deletes = True
        if not deletes:
            continue
        named = [t for t in PATHTOK.findall(pl) if PATHKEY.search(t)]
        hit = [p for p in named if PROTECTED.search(p) and not DERIVED.search(p)]
        if in_repo:
            hit += ["brain-repo/" + m.group(1) for m in REPO_REL.finditer(pl)
                    if not DERIVED.search(m.group(1))]
        if hit:
            return True, hit
    return False, []


# ---------------------------------------------------------------------------------------------------------------------
# The live math store: what would the command act on?

STORE = os.path.join(os.path.expanduser("~"), "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "population")
# files in the store the framework rebuilds from the store itself: math_prefilter.py build writes the prefilter, lexdf
# and signals sidecars, build_signal_cache.py the signal cache. The -wal/-shm of brain.sqlite3 itself, the integration
# ledger, mb_aliases.json and derived_indexes.refresh.json are not rebuilt and stay protected.
STORE_REBUILT = re.compile(r"^brain\.sqlite3\.(?:prefilter\.pkl|lexdf\.pkl|signals\.sqlite(?:-wal|-shm|-journal)?)$|"
                           r"^brain_signal_cache\.pkl$")
DELETE_CMDS = {"rm", "rmdir", "unlink", "shred", "srm"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "}", "time", "nohup", "command", "builtin",
            "noglob"}
WRAPPERS = {"sudo": {"-u", "-g", "-C", "-p", "-U", "-h", "-r", "-t"}, "doas": {"-u"}, "nice": {"-n"}, "exec": {"-a"},
            "env": {"-u", "-C", "-S", "-P"}, "timeout": {"-s", "-k"}, "caffeinate": {"-t", "-w"},
            "xargs": OPT_ARG["xargs"]}
MAXLEN = 4096    # a word longer than a path can be is not resolved
MAXALT = 64      # at most this many expansions of one word (braces, loop values)
GLOBCAP = 2000   # at most this many glob matches are checked one by one
LOOPCAP = GLOBCAP + 1   # values of one loop variable (a GLOBCAP glob plus its fallback folder)

# one shell token: a redirection, an operator, or a word (quotes and escapes kept); a stray quote is skipped
LEX = re.compile(r"""(?P<redir>\d*(?:&>>|&>|>>|>\||>&|>|<<<|<<-|<<|<>|<&|<)(?:\d+-?|-)?)"""
                 r"""|(?P<op>&&|\|\||\|&|;;|[;&|()\n])"""
                 r"""|(?P<word>(?:[^\s'"`;&|()<>\\]+|\\.|'[^']*'|"(?:[^"\\]|\\.)*"|`[^`]*`)+)""", re.S)
PIECE = re.compile(r"""'([^']*)'|"((?:[^"\\]|\\.)*)"|\\(.)|(`[^`]*`)|([^'"\\`]+)""", re.S)
VAR = re.compile(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*)|(\{|\(|[0-9@*#?$!-]|$))")
BRACE = re.compile(r"\{([^{}]*,[^{}]*)\}")
GLOBCH = re.compile(r"[*?\[]")
ASSIGN = re.compile(r"^[A-Za-z_]\w*\+?=")
PYTHON = re.compile(r"^(?:python[\d.]*|py)$")
# a python delete call on a literal path (group 1: expanduser( or Path.home()/ before it; 2 or 3: the path)
PY_STORE_ARG = (re.compile(r"""(?:os\.remove|os\.unlink|shutil\.rmtree|os\.rmdir|os\.removedirs|send2trash(?:\.send2trash)?)"""
                           r"""\(\s*(os\.path\.expanduser\(\s*|Path\.home\(\)\s*/\s*|Path\(\s*)?r?(?:'([^']*)'|"([^"]*)")"""),
                re.compile(r"""(Path\.home\(\)\s*/\s*|Path\(\s*(?:os\.path\.expanduser\(\s*)?)r?(?:'([^']*)'|"([^"]*)")"""
                           r"""[^;\n]{0,40}?\.unlink\("""))


def _fid(st):
    return st.st_dev, st.st_ino


def store_ids():
    """(store id, ids of the store and every folder above it, ids from the store up to its git repo root), or None
    when there is no store here. Ids are (device, inode): case, symlinks and the /System/Volumes/Data firmlink all
    reach the same folder."""
    try:
        st = os.stat(STORE)
    except OSError:
        return None
    if not stat.S_ISDIR(st.st_mode):
        return None
    chain, repo, d, found = set(), set(), os.path.realpath(STORE), False
    while True:
        try:
            fid = _fid(os.stat(d))
        except OSError:
            break
        chain.add(fid)
        if not found:
            repo.add(fid)
            found = os.path.exists(os.path.join(d, ".git"))
        up = os.path.dirname(d)
        if up == d:
            break
        d = up
    return _fid(st), chain, (repo if found else set())


def _rebuilt(rel):
    return bool(DERIVED.search("/" + rel) or STORE_REBUILT.match(rel))


class Ctx:
    """What the shell knows at one point of the command: the folder relative paths start from, and the variables."""

    def __init__(self, base):
        self.base = base if base and os.path.isabs(base) else None
        self.env = {k: [v] for k, v in os.environ.items() if k not in ("PWD", "OLDPWD")}
        self.sourced = False   # after `source x` an unset variable may have been set there
        self.dirs = []

    def copy(self):
        c = object.__new__(Ctx)
        c.base, c.env, c.sourced, c.dirs = self.base, dict(self.env), self.sourced, list(self.dirs)
        return c

    def lookup(self, name):
        """the values a variable can have, or None when they cannot be known here"""
        if name in self.env:
            v = self.env[name]
            if callable(v):                 # a for-loop list, globbed only when the variable is used
                v = self.env[name] = v()
            return v
        if name == "PWD":
            return [self.base] if self.base else None
        if name == "MATHBRAIN_STORE":   # exported to every Bash command by settings.json
            try:
                with open(os.path.join(os.path.expanduser("~"), ".claude", "settings.json"), encoding="utf-8") as fh:
                    v = (json.load(fh).get("env") or {}).get(name)
                if v:
                    return [v]
            except Exception:
                pass
        return None if self.sourced else [""]


def _subst(s, ctx):
    """$VAR and ${VAR} in s -> the possible results, or None"""
    outs, pos = [""], 0
    for m in VAR.finditer(s):
        if m.group(3) is not None:          # $(...), ${x:-y}, $1, $@ ...: not known before the command runs
            return None
        vals = ctx.lookup(m.group(1) or m.group(2))
        if vals is None:
            return None
        mid, cap = s[pos:m.start()], LOOPCAP if len(outs) == 1 or len(vals) == 1 else MAXALT
        outs = list(itertools.islice((o + mid + v for o in outs for v in vals), cap))
        pos = m.end()
    return [o + s[pos:] for o in outs]


def _braces(s):
    outs = [s]
    for _ in range(8):
        new, changed = [], False
        for o in outs:
            m = BRACE.search(o)
            if m:
                changed = True
                new.extend(o[:m.start()] + part + o[m.end():] for part in m.group(1).split(","))
            else:
                new.append(o)
        outs = new[:MAXALT]
        if not changed:
            break
    return outs


def _tilde(s, ctx):
    head, sep, rest = s.partition("/")
    if head == "~":
        home = ctx.lookup("HOME")
        return (home[0] + sep + rest) if home else s
    return os.path.expanduser(head) + sep + rest     # ~user


def decode(raw, ctx, tilde=True):
    """One shell word -> [(text, glob pattern or None)], each way it can expand; None when it cannot be known."""
    if len(raw) > MAXLEN:
        return None
    alts = [("", "", False)]
    for k, m in enumerate(PIECE.finditer(raw)):
        sq, dq, esc, bq, bare = m.groups()
        if bq is not None:
            return None
        if sq is not None:
            parts = [(sq, glob.escape(sq), False)]
        elif esc is not None:
            parts = [("", "", False)] if esc == "\n" else [(esc, glob.escape(esc), False)]
        elif dq is not None:
            if "`" in dq:
                return None
            vals = _subst(re.sub(r'\\([$`"\\\n])', lambda e: "\0" if e.group(1) == "$" else e.group(1).strip("\n"), dq),
                          ctx)
            if vals is None:
                return None
            parts = [(v.replace("\0", "$"), glob.escape(v.replace("\0", "$")), False) for v in vals]
        else:
            parts = []
            for b in _braces(bare):
                if k == 0 and tilde and b.startswith("~"):
                    b = _tilde(b, ctx)
                vals = _subst(b, ctx)
                if vals is None:
                    return None
                parts.extend((v, v, bool(GLOBCH.search(v))) for v in vals)
        cap = LOOPCAP if len(alts) == 1 or len(parts) == 1 else MAXALT
        alts = list(itertools.islice(((a + p, ap + pp, ag or pg) for a, ap, ag in alts for p, pp, pg in parts), cap))
        if any(len(a) > MAXLEN for a, _, _ in alts):
            return None
    return [(a, ap if ag else None) for a, ap, ag in alts]


def lit(raw, ctx):
    """the one text a word expands to (globs not expanded), or None"""
    alts = decode(raw, ctx)
    return alts[0][0] if alts and len(alts) == 1 else None


def _paths(raw, ctx, base, J, alts=None):
    """the absolute paths a word names after expansion and globbing, or [] when it cannot be known"""
    out = []
    for text, pat in (decode(raw, ctx) if alts is None else alts) or []:
        if pat is not None:
            full = pat if os.path.isabs(pat) else (os.path.join(glob.escape(base), pat) if base else None)
            found = []
            if full and J.globs > 0:
                J.globs -= 1
                try:
                    found = list(itertools.islice(glob.iglob(full), GLOBCAP))
                except (OSError, ValueError):
                    found = []
            if full and (len(found) == GLOBCAP or J.globs <= 0):
                # too many to check one by one: judge the folder the pattern lists, as if all of it went
                found.append(full[:GLOBCH.search(full).start()].rsplit("/", 1)[0] + "/")
            if found:
                out.extend(found)
                continue
        if text and (os.path.isabs(text) or base):
            out.append(os.path.join(base or "", text))
    return out


def _data_hit(path):
    """A resolved path the text gate refuses when it is spelled out: a PROTECTED name that is not DERIVED."""
    p = os.path.normpath(path).replace("\\", "/") + ("/" if path.endswith(("/", "\\")) else "")
    # PATHKEY first, as text_verdict reads only path tokens that hold one: /tmp/x/runtime/brain_graph stays deletable
    return bool(PATHKEY.search(p) and PROTECTED.search(p)) and not DERIVED.search(p)


class Judge:
    def __init__(self, ids):
        self.live, self.chain, self.repo = ids or (None, set(), set())   # no store here: only the brain-data test
        self.hits, self.memo = [], {}
        self.data = []                      # brain-data paths (PROTECTED) a delete would act on
        self.globs = 32                     # glob calls per command; past that a pattern counts as its whole folder

    def hit(self, path, mode, follow):
        """mode delete: the store, a folder holding it, or a store file not rebuilt; clean: the same but only up to
        the store's repo root (git clean -x); wipe: an existing store file not rebuilt (it would be overwritten)"""
        key = (path, mode, follow)
        if key not in self.memo:
            self.memo[key] = self._hit(path, mode, follow or mode == "wipe" or path.endswith(("/", "/.", "/..")))
        return self.memo[key]

    def _hit(self, path, mode, follow):
        if len(path) > MAXLEN:
            return False
        try:
            if follow:                      # a trailing slash (and open() for an overwrite) follows a final symlink
                real = os.path.realpath(path)
                st = os.stat(real)
            else:                           # rm removes a final symlink itself, but follows links in parent folders
                head, last = os.path.split(path)
                real = os.path.join(os.path.realpath(head), last)
                st = os.lstat(real)
        except (OSError, ValueError):
            return False                    # nothing there to delete
        if mode == "delete" and _fid(st) in self.chain or mode == "clean" and _fid(st) in self.repo:
            return True
        if mode == "wipe" and not stat.S_ISREG(st.st_mode):
            return False
        rel, d = os.path.basename(real), os.path.dirname(real)
        while True:                         # walk up to the first folder that is the store or above it
            try:
                fid = _fid(os.stat(d))
            except OSError:
                return False
            if fid in self.chain:
                return fid == self.live and not _rebuilt(rel)
            up = os.path.dirname(d)
            if up == d:
                return False
            rel, d = os.path.basename(d) + "/" + rel, up

    def check(self, raw, ctx, mode="delete", follow=False, base=False):
        base = ctx.base if base is False else base
        for p in _paths(raw, ctx, base, self):
            if self.hit(p, mode, follow):
                self.hits.append("%s (%s)" % (raw, p))
                return True
            if mode == "delete" and _data_hit(p):
                self.data.append("%s (%s)" % (raw, p))
                return True
        return False


def _options_end(args, ctx, takes=()):
    """index of the first non-option word (after a --)"""
    i = 0
    while i < len(args):
        a = lit(args[i], ctx) or ""
        if a == "--":
            return i + 1
        if not a.startswith("-") or a == "-":
            return i
        i += 2 if a in takes else 1
    return i


def _find(args, ctx):
    """(start paths, follows links, deletes, its name tests pick only rebuildable files)"""
    lits = [lit(a, ctx) or "" for a in args]
    i, follow = 0, False
    while i < len(lits) and lits[i] in ("-H", "-L", "-P", "-E", "-X", "-d", "-s", "-x"):
        follow, i = follow or lits[i] in ("-H", "-L"), i + 1
    starts = []
    while i < len(lits) and not lits[i].startswith("-") and lits[i] not in ("(", "!", ")"):
        starts.append(args[i])
        i += 1
    expr = lits[i:]
    deletes = "-delete" in expr or any(e in ("-exec", "-execdir", "-ok", "-okdir") and k + 1 < len(expr) and
                                       os.path.basename(expr[k + 1]) in DELETE_CMDS for k, e in enumerate(expr))
    tests = [expr[k + 1] for k, e in enumerate(expr[:-1]) if e in ("-name", "-iname", "-path", "-ipath", "-wholename",
                                                                    "-regex", "-iregex")]
    rebuilt = bool(tests) and all(_rebuilt(t) for t in tests) and not set(expr) & {"-o", "-or", "!", "-not"}
    return starts or ["."], follow, deletes, rebuilt


def _git_clean(args, ctx, J):
    lits = [lit(a, ctx) for a in args]
    d, i = ctx.base, 0
    while i < len(lits) and (lits[i] or "").startswith("-"):
        if lits[i] == "-C" and i + 1 < len(lits):
            c = lits[i + 1]
            d = os.path.normpath(os.path.join(d or "", c)) if c is not None and (d or os.path.isabs(c)) else None
            i += 2
        else:
            i += 2 if lits[i] in ("-c", "--git-dir", "--work-tree", "--namespace") else 1
    if i >= len(lits) or lits[i] != "clean" or d is None:
        return
    flags, specs, k, rest = "", [], i + 1, False
    while k < len(args):
        a = lits[k] or ""
        if not rest and a == "--":
            rest = True
        elif not rest and a in ("-e", "--exclude"):
            k += 1
        elif not rest and a == "--dry-run":
            flags += "n"
        elif not rest and a.startswith("-") and not a.startswith("--"):
            flags += a[1:]
        elif rest or not a.startswith("-"):
            specs.append(args[k])
        k += 1
    if "n" in flags or not set(flags) & {"x", "X"}:
        return
    for s in specs or ["."]:
        if J.check(s, ctx, "clean", True, base=d):
            return


def _python(code, ctx, J):
    """python code run by python -c or from a heredoc: a delete call on a literal store path"""
    for m in itertools.chain(*(rx.finditer(code) for rx in PY_STORE_ARG)):
        p, how = m.group(2) if m.group(2) is not None else m.group(3), m.group(1) or ""
        if "home" in how:
            p = os.path.join((ctx.lookup("HOME") or [""])[0], p)
        elif "expanduser" in how or ".expanduser()" in m.group(0):
            p = _tilde(p, ctx) if p.startswith("~") else p
        if p and (os.path.isabs(p) or ctx.base) and J.hit(os.path.join(ctx.base or "", p), "delete", False):
            J.hits.append("python: " + p)
            return


def _simple(words, redirs, ctx, J, pipe, depth):
    """Judge one simple command; return (command name, its argument words) for the pipeline that follows."""
    for op, target in redirs:               # > file, >| file, &> file overwrite it
        if target is not None and op.lstrip("0123456789") in (">", ">|", "&>"):
            J.check(target, ctx, "wipe")
    i = 0
    while i < len(words) and ASSIGN.match(words[i]):
        i += 1
    if i == len(words):                     # only assignments: they set shell variables
        for w in words:
            name, _, value = w.partition("=")
            alts = decode(value, ctx) if not name.endswith("+") else None
            ctx.env[name.rstrip("+")] = [a for a, _ in alts] if alts else None
        return "", []
    fed, name = False, ""
    while i < len(words):                   # past keywords and wrappers to the command itself
        w = lit(words[i], ctx)
        if w is None:
            return "", []
        name = os.path.basename(w).lower()
        i += 1
        if name in KEYWORDS:
            continue
        if name in WRAPPERS:
            fed = fed or name == "xargs"
            while i < len(words) and name == "env" and ASSIGN.match(words[i]):
                i += 1
            i += _options_end(words[i:], ctx, WRAPPERS[name])
            if name == "timeout":
                i += 1                      # the duration
            continue
        break
    else:
        return "", []
    args = words[i:]
    if name in ("for", "select"):
        if len(args) >= 2 and lit(args[1], ctx) == "in":
            def values(items=args[2:], at=ctx.copy()):
                vals = []
                for a in items:
                    got = decode(a, at)
                    if got is None:
                        return None
                    vals.extend(p for text, pat in got for p in (_paths(a, at, at.base, J, [(text, pat)]) if pat
                                                                 else [text]))
                return vals[:LOOPCAP]
            ctx.env[args[0]] = values
        elif args:
            ctx.env[args[0]] = None
    elif name in ("read", "mapfile", "readarray", "getopts"):
        for a in args:
            if not a.startswith("-"):
                ctx.env[a] = None
    elif name in ("export", "declare", "typeset", "local", "readonly"):
        for a in args:
            if ASSIGN.match(a):
                _simple([a], [], ctx, J, [], depth)
    elif name == "unset":
        for a in args:
            ctx.env[a] = [""]
    elif name in ("source", "."):
        ctx.sourced = True
    elif name in ("cd", "pushd", "popd", "chdir"):
        if name == "pushd":
            ctx.dirs.append(ctx.base)
        rest = args[_options_end(args, ctx):]
        if name == "popd":
            ctx.base = ctx.dirs.pop() if ctx.dirs else None
        elif not rest:
            ctx.base = (ctx.lookup("HOME") or [None])[0]
        else:
            d = lit(rest[0], ctx)
            ctx.base = (os.path.normpath(os.path.join(ctx.base or "", d))
                        if d and d != "-" and (ctx.base or os.path.isabs(d)) else None)
    elif name in SHELLS or name == "eval":
        if depth < 3:
            if name == "eval":
                parts = [lit(a, ctx) for a in args]
                script = None if None in parts else " ".join(parts)
            else:
                k = _options_end(args, ctx)
                has_c = any((lit(a, ctx) or "").startswith("-") and "c" in (lit(a, ctx) or "")[1:] and
                            not (lit(a, ctx) or "").startswith("--") for a in args[:k])
                script = lit(args[k], ctx) if has_c and k < len(args) else None
            if script:
                _walk(script, ctx.copy(), J, depth + 1)
    elif name in DELETE_CMDS:
        for a in args[_options_end(args, ctx):]:
            J.check(a, ctx)
        if fed:                             # xargs rm: the paths come from the commands before it in the pipeline
            for pname, pargs in pipe:
                if pname == "find":
                    starts, follow, _, rebuilt = _find(pargs, ctx)
                    for s in ([] if rebuilt else starts):
                        J.check(s, ctx, "delete", follow)
                elif pname in ("echo", "printf", "ls"):
                    for a in pargs[_options_end(pargs, ctx):]:
                        J.check(a, ctx)
    elif name == "find":
        starts, follow, deletes, rebuilt = _find(args, ctx)
        if deletes and not rebuilt:
            for s in starts:
                J.check(s, ctx, "delete", follow)
    elif PYTHON.match(name):
        lits = [lit(a, ctx) for a in args]
        if "-c" in lits and lits.index("-c") + 1 < len(lits) and lits[lits.index("-c") + 1]:
            _python(lits[lits.index("-c") + 1], ctx, J)
    elif name == "git":
        _git_clean(args, ctx, J)
    elif name == "truncate":
        for a in args[_options_end(args, ctx, ("-s", "-r")):]:
            J.check(a, ctx, "wipe")
    elif name == "tee":
        if not any(lit(a, ctx) in ("-a", "--append") for a in args):
            for a in args[_options_end(args, ctx):]:
                J.check(a, ctx, "wipe")
    elif name == "dd":
        for a in args:
            if a.startswith("of="):
                J.check(a[3:], ctx, "wipe")
    elif name == "cp":
        files = args[_options_end(args, ctx):]
        if len(files) >= 2:
            dest = files[-1]
            dl = lit(dest, ctx)
            dpath = os.path.join(ctx.base or "", dl) if dl and (ctx.base or os.path.isabs(dl)) else None
            if dpath and os.path.isdir(dpath):  # cp a b dir/ writes dir/a and dir/b
                for s in files[:-1]:
                    onto = os.path.join(dpath, os.path.basename((lit(s, ctx) or "").rstrip("/")))
                    if onto != os.path.join(dpath, "") and J.hit(onto, "wipe", True):
                        J.hits.append("cp onto %s" % onto)
            else:
                J.check(dest, ctx, "wipe")
    return name, args


def _walk(cmd, ctx, J, depth=0):
    """Read the command token by token, keeping the folder and the variables up to date, and judge each simple
    command. Heredoc bodies are data, read as commands only when a shell reads them."""
    words, redirs, pipe, stack, heredocs = [], [], [], [], []
    pos, comment = 0, False
    while not (J.hits or J.data):
        m = LEX.search(cmd, pos)
        if not m:
            break
        pos, kind, tok = m.end(), m.lastgroup, m.group()
        if comment and tok != "\n":
            continue
        comment = False
        if kind == "word":
            if tok.startswith("#"):
                comment = True
            elif redirs and redirs[-1][1] is None:
                redirs[-1] = (redirs[-1][0], tok)
                if redirs[-1][0].lstrip("0123456789") in ("<<", "<<-"):
                    reader = [lit(w, ctx) or "" for w in words[:3]]
                    reader = [os.path.basename(r).lower() for r in reader]
                    kind = ("shell" if any(r in SHELLS | {"eval", "source", "."} for r in reader) else
                            "python" if any(PYTHON.match(r) for r in reader) else "")
                    heredocs.append((lit(tok, ctx) or tok, redirs[-1][0].endswith("-"), m.start(), kind))
            else:
                words.append(tok)
            continue
        if kind == "redir":
            redirs.append((tok, None))
            continue
        if redirs and redirs[-1][1] is None:
            redirs[-1] = (redirs[-1][0], "")
        name, args = _simple(words, redirs, ctx, J, pipe, depth)
        words, redirs = [], []
        if tok in ("|", "|&"):
            pipe.append((name, args))
        else:
            pipe = []
        if tok == "(":
            stack.append(ctx.copy())
        elif tok == ")" and stack:
            ctx.__dict__.update(stack.pop().__dict__)
        elif tok == "\n" and heredocs:
            for end, dash, at, kind in heredocs:
                start = pos
                while pos < len(cmd):
                    nl = cmd.find("\n", pos)
                    nl = len(cmd) if nl < 0 else nl
                    line, body_end, pos = cmd[pos:nl], pos, nl + 1
                    if (line.lstrip("\t") if dash else line) == end:
                        break
                else:
                    body_end = len(cmd)
                if kind == "python":
                    _python(cmd[start:body_end], ctx, J)
                elif depth < 3 and (kind or re.search(r"\|\s*(?:\S*/)?(?:bash|sh|zsh|dash|ksh)\b", cmd[at:start])):
                    _walk(cmd[start:body_end], ctx.copy(), J, depth + 1)
            heredocs = []
    if not (J.hits or J.data):
        _simple(words, [(o, t if t is not None else "") for o, t in redirs], ctx, J, pipe, depth)


def store_verdict(cmd, cwd=""):
    """the store paths the command would delete or overwrite ([] when none, or when there is no store here)"""
    ids = store_ids()
    if not ids or not cmd:
        return []
    J = Judge(ids)
    _walk(cmd, Ctx(cwd), J)
    return J.hits


def resolved_verdict(cmd, cwd=""):
    """(store hits, brain-data hits): what the command's deletes act on after cd, variables and globs. The store part
    is active only where the store exists; the brain-data part (the PROTECTED names) everywhere. A reader error
    leaves the text verdict alone in charge."""
    if not cmd:
        return [], []
    J = Judge(store_ids())
    try:
        _walk(cmd, Ctx(cwd), J)
    except Exception:
        return J.hits, J.data
    return J.hits, J.data


def verdict(cmd, cwd=""):
    deny, hit = text_verdict(cmd, cwd)
    if deny:
        return deny, hit
    store, data = resolved_verdict(cmd or "", cwd or "")
    hit = store or data
    return bool(hit), hit


OFFLOAD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gh_offload", "gh_offload.py")


def _offload_advice():
    """The checked offload command where gh_offload.py is installed; where it is not, no command that would fail."""
    if os.path.exists(OFFLOAD):
        return ('Use instead: %s "%s" <folder> --repo {{UPSTREAM_OWNER}}/brain-repo --release <tag> (uploads, checks GitHub\'s '
                "sha256, writes a restore stub, then deletes; ghstore.py get <old path> restores). "
                % ("python" if os.name == "nt" else "python3", OFFLOAD))
    return ("No checked offload tool (gh_offload.py) is installed on this machine: leave the files where they are, "
            "or ask the owner. ")


def main():
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        return
    if data.get("tool_name") not in ("Bash", "PowerShell"):
        return
    cmd = str((data.get("tool_input") or {}).get("command") or "")
    cwd = str(data.get("cwd") or "")
    deny, hit = text_verdict(cmd, cwd)
    store, dhits = ([], []) if deny else resolved_verdict(cmd, cwd)
    if dhits and not store:
        deny, hit = True, dhits
    if not deny and not store:
        return
    if store:
        reason = ("THE LIVE MATH STORE IS NOT DELETED OR OVERWRITTEN BY A RAW COMMAND. This command would delete or "
                  "overwrite %s: the live store %s (also reached as ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/population and "
                  "$MATHBRAIN_STORE), a file in it, or a folder that holds it; a symlink in a parent folder counts. "
                  "Work on a scratch copy (cp -c -R), and leave store resets and swaps to the owner's explicit go. "
                  "Rebuilt files stay deletable: *.tmp *.new *.old *.lock, brain.sqlite3.prefilter.pkl, .lexdf.pkl, "
                  ".signals.sqlite and brain_signal_cache.pkl." % (", ".join(store[:3]), STORE))
    else:
        reason = ("BRAIN DATA LEAVES THIS COMPUTER ONLY THROUGH A CHECKED GITHUB COPY. His 9 Nov 2026 order "
              "(a fleet message) sends brain records and AI outputs to GitHub and then deletes them here, but never a "
              "file whose GitHub copy has not been checked. This raw command deletes %s with no check. %s"
              "Keep what a running job reads now (memory files and indexes, a live transcript). "
              "Rebuildable files (.tmp .new .old .lock, the rebuilt store and sidecar) are not protected."
              % (", ".join(sorted(set(hit))[:3]), _offload_advice()))
    if not store and any(PICTURES.search(h) for h in hit):
        reason = ("PICTURES ARE NEVER DELETED LOCALLY (they are kept for reuse in later films). This command deletes, moves out or "
                  "truncates %s. That holds after an upload and after a sha256 check, and to free disk: free it "
                  "somewhere else, or tell the owner." % ", ".join(sorted(set(hit))[:3]))
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write("%s refused (%s): %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), str(data.get("session_id"))[:8],
                                                cmd[:300].replace("\n", " ")))
    except Exception:
        pass
    sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                        "permissionDecisionReason": reason}}))


if __name__ == "__main__":
    main()
