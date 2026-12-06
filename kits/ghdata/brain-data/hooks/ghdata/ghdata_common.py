"""ghdata_common.py - what the ghdata hooks share: the site file (through the tool), finding a ghdata.py call in a
Bash command, reading the hook payload, the background-task output file, the state folder and `gh api`.

Each hook beside this file does one job (see its docstring) and has its own off switch in the state folder,
<brain folder>/local/agents_work/ghdata-agent/. Every hook stays silent while the kit is not set up (no site file, or
one still holding a placeholder). Nothing here prints; nothing here sends a token anywhere (`gh` keeps its own login).
"""
import glob
import json
import os
import re
import shlex
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))           # brain-data/hooks/ghdata/ -> brain
TOOL_PATH = os.path.join(BRAIN, "tools", "ghdata", "ghdata.py")
STATE = os.environ.get("GHDATA_STATE") or os.path.join(BRAIN, "local", "agents_work", "ghdata-agent")
SETUP = f"python {os.path.join(BRAIN, 'brain.py')} kit setup ghdata"
GH = os.environ.get("GHDATA_GH") or "gh"
_KIT = {}


def tool():
    """The ghdata tool as a module (its site reader and naming rule), loaded once."""
    if "m" not in _KIT:
        import importlib.util
        spec = importlib.util.spec_from_file_location("ghdata_kit_tool", TOOL_PATH)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _KIT["m"] = m
    return _KIT["m"]


def site():
    """The site when the kit is set up, else None (the hooks then stay silent)."""
    if "s" not in _KIT:
        _KIT["s"] = None
        if os.path.isfile(os.path.join(STATE, "site.json")) and os.path.isfile(TOOL_PATH):
            _KIT["s"], _ = tool().read_site()
    return _KIT["s"]


def tasks_glob():
    """Where the harness keeps a backgrounded Bash call's output. The site's tasks_glob (or GHDATA_TASKS_GLOB) wins;
    else /tmp/claude-<uid>/<project>/<session>/tasks/ on a Mac or Linux, and a guess under %TEMP% on Windows."""
    g = os.environ.get("GHDATA_TASKS_GLOB") or (site() or {}).get("tasks_glob")
    if g:
        return g
    if os.name == "nt":
        return os.path.join(tempfile.gettempdir(), "claude*", "*", "{session}", "tasks", "{task}.output")
    return "/tmp/claude-*/*/{session}/tasks/{task}.output"
TOOL_RE = re.compile(r"ghdata\.py\b")
VERBS = {"pack", "publish", "fetch", "verify", "status"}
# the line each verb prints when it finished well (ghdata.py prints nothing like it on a failure)
DONE = {
    "pack": re.compile(r"^\S+: \d+ files, [\d.]+ GB raw -> \d+ shard\(s\)", re.M),
    "publish": re.compile(r"^published (\S+) to (\S+) release (\S+); manifest (.+)$", re.M),
    "fetch": re.compile(r"^done; run `verify`", re.M),
    "verify": re.compile(r"^all directories match", re.M),
    "status": re.compile(r"\S"),
}
SECRETISH = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|(?:TOKEN|KEY|SECRET|PASSWORD)\w*=\S+)", re.I)


def off(flag):
    return os.path.exists(os.path.join(STATE, flag))


SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "(", "time"}
# wrappers that run the command after them, with the options of theirs that take a value
WRAPPERS = {"sudo": {"-u", "-g", "-C", "-h", "-p", "-U", "-D"}, "env": {"-u", "-C", "-S"}, "command": set(),
            "nohup": set(), "nice": {"-n"}, "exec": {"-a"}, "timeout": {"-s", "-k"}, "caffeinate": {"-t", "-w"},
            "xargs": {"-n", "-I", "-L", "-P", "-d", "-s", "-E", "-a"}, "builtin": set()}
HEREDOC = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def _strip_prefix(toks):
    """The words of a simple command from the command it runs: assignments, shell keywords, a subshell's '(' and the
    wrappers above (with their options) taken off the front."""
    i = 0
    while i < len(toks):
        t = toks[i].lstrip("({")
        if not t or t in KEYWORDS or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t):
            i += 1
            continue
        w = os.path.basename(t)
        if w in WRAPPERS:
            i += 1
            while i < len(toks) and (toks[i].startswith("-") or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[i])):
                i += 2 if toks[i] in WRAPPERS[w] else 1
            if w == "timeout" and i < len(toks):
                i += 1                                   # the duration
            continue
        return [t] + toks[i + 1:]
    return []


def _closing(cmd, i, opener):
    """Index just past the ')' or '`' that closes the substitution starting at i (after '$(' or '`')."""
    depth, q = 1, None
    while i < len(cmd):
        c = cmd[i]
        if q:
            if c == q:
                q = None
            elif c == "\\" and q == '"':
                i += 1
        elif c == "\\":
            i += 1
        elif c in "'\"" and opener == "(":
            q = c
        elif opener == "`" and c == "`":
            return i + 1
        elif opener == "(" and c == "(":
            depth += 1
        elif opener == "(" and c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(cmd)


def _split_top(cmd):
    """(segments, inner): the simple-command texts of a Bash command, split at ; & && || | and newlines outside quotes;
    each $( ... ) and `...` becomes a placeholder word in its segment and its text goes to inner, to be read as commands
    too. A here-document's body is data and is left out (`cat > f <<EOF` with a gh line in it is not a gh call), except
    when a shell reads it (`bash <<EOF`): then the body goes to inner. A comment is left out."""
    segs, inner, buf, q, i = [], [], [], None, 0
    pending = []                                  # here-documents opened on this line: (marker, read by a shell)
    while i < len(cmd):
        c = cmd[i]
        if q == "'":
            buf.append(c)
            if c == "'":
                q = None
            i += 1
            continue
        if c == "\\" and i + 1 < len(cmd):
            if cmd[i + 1] == "\n" and not q:
                i += 2                            # a line continued
                continue
            buf.append(cmd[i:i + 2])
            i += 2
            continue
        if q == '"':
            if c == '"':
                q = None
                buf.append(c)
                i += 1
                continue
        if c in "'\"" and not q:
            q = c
            buf.append(c)
            i += 1
            continue
        if cmd.startswith("$(", i) and not cmd.startswith("$((", i):
            j = _closing(cmd, i + 2, "(")
            inner.append(cmd[i + 2:j - 1])
            buf.append("_SUBST_")
            i = j
            continue
        if c == "`":
            j = _closing(cmd, i + 1, "`")
            inner.append(cmd[i + 1:j - 1])
            buf.append("_SUBST_")
            i = j
            continue
        if q:
            buf.append(c)
            i += 1
            continue
        if c == "#" and (not buf or buf[-1][-1:].isspace() or buf[-1][-1:] in ";|&("):
            while i < len(cmd) and cmd[i] != "\n":
                i += 1
            continue
        m = HEREDOC.match(cmd, i) if c == "<" else None
        if m:
            first = _strip_prefix("".join(buf).split())
            pending.append((m.group(2), bool(first) and os.path.basename(first[0]) in SHELLS))
            buf.append(m.group(0))
            i = m.end()
            continue
        if c == "\n" or c == ";" or c == "|" or (c == "&" and not (buf and buf[-1][-1:] in "<>")
                                                and not cmd.startswith("&>", i)):
            segs.append("".join(buf))
            buf = []
            i += 2 if cmd[i:i + 2] in ("&&", "||", "|&", ";;") else 1
            if c == "\n" and pending:
                for marker, shell in pending:
                    body = []
                    while i < len(cmd):
                        e = cmd.find("\n", i)
                        line = cmd[i:] if e < 0 else cmd[i:e]
                        i = len(cmd) if e < 0 else e + 1
                        if line.strip() == marker:
                            break
                        body.append(line)
                    if shell:
                        inner.append("\n".join(body))
                pending = []
            continue
        buf.append(c)
        i += 1
    segs.append("".join(buf))
    return [s for s in segs if s.strip()], inner


def simple_commands(cmd, cwd=None, depth=0):
    """[(words, cwd)] of every simple command a Bash command runs, the words from the command itself on (assignments,
    keywords and wrappers like sudo taken off), looking inside `bash -c '...'`, $( ... ), backticks and a here-document
    a shell reads; cwd follows any `cd DIR` before it. A script run by name (`bash publish.sh`) is not looked into."""
    cwd = cwd or os.getcwd()
    segs, inner = _split_top(cmd)
    out = []
    for seg in segs:
        try:
            toks = shlex.split(seg)
        except ValueError:
            toks = seg.split()
        toks = _strip_prefix(toks)
        if not toks:
            continue
        if len(toks) >= 2 and toks[0] in ("cd", "pushd"):
            cwd = resolve(toks[1], cwd)
            continue
        if (os.path.basename(toks[0]) in SHELLS and len(toks) >= 3 and re.match(r"^-[A-Za-z]*c[A-Za-z]*$", toks[1])
                and depth < 4):
            out += simple_commands(toks[2], cwd, depth + 1)
            continue
        out.append((toks, cwd))
    if depth < 4:
        for text in inner:
            out += simple_commands(text, cwd, depth + 1)
    return out


def calls(cmd, cwd=None):
    """Every ghdata.py call in a Bash command: [(verb, args, cwd)], args after the verb, env prefixes dropped; cwd is
    the folder the call runs in, following any `cd DIR` earlier in the command. Calls inside `bash -c`, $( ... ) and
    the like count (simple_commands)."""
    out = []
    if not TOOL_RE.search(cmd):
        return out
    for toks, ecwd in simple_commands(cmd, cwd or os.getcwd()):
        i = next((k for k, t in enumerate(toks) if t.endswith("ghdata.py")), None)
        if i is None or i + 1 >= len(toks) or toks[i + 1] not in VERBS:
            continue
        args = toks[i + 2:]
        k = next((j for j, t in enumerate(args) if re.match(r"^\d?[<>]", t)), None)
        out.append((toks[i + 1], args if k is None else args[:k], ecwd))      # redirections are not arguments
    return out


def opt(args, name):
    """--name X or --name=X."""
    for k, t in enumerate(args):
        if t == name and k + 1 < len(args):
            return args[k + 1]
        if t.startswith(name + "="):
            return t.split("=", 1)[1]
    return None


def positional(args, takes_value=("--repo", "--tag", "--manifest-dir", "--out", "--codec", "--target-mb", "--dest",
                                  "--only")):
    pos, skip = [], False
    for t in args:
        if skip:
            skip = False
            continue
        if t in takes_value:
            skip = True
            continue
        if t.startswith("-"):
            continue
        pos.append(t)
    return pos


def clean_args(args):
    return [SECRETISH.sub("<hidden>", a) for a in args[:30]]


def response_text(d):
    """The call's output. A call that exited non-zero arrives as PostToolUseFailure, with its output in `error`."""
    r = d.get("tool_response")
    if r is None and d.get("error") is not None:
        r = d.get("error")
    if isinstance(r, dict):
        r = (r.get("stdout") or "") + "\n" + (r.get("stderr") or "")
    elif not isinstance(r, str):
        r = json.dumps(r) if r is not None else ""
    # the harness adds this line to the output; it is not ghdata's
    return strip_harness(r)


def strip_harness(r):
    """Drop the lines the harness adds to a call's output; they are not ghdata's."""
    return "\n".join(l for l in r.splitlines() if not l.startswith("Shell cwd was reset")
                     and not re.match(r"Exit code \d+$", l) and not EXITED.match(l))


def background_task(d):
    r = d.get("tool_response")
    return r.get("backgroundTaskId") if isinstance(r, dict) else None


def task_output(session, task):
    """The output file of a backgrounded Bash call, or None."""
    hits = glob.glob(tasks_glob().format(session=glob.escape(session), task=glob.escape(task)))
    return hits[0] if hits else None


def read_tail(path, n=200_000):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - n))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


EXITED = re.compile(r"^\[exited with code (\d+)\]\s*$", re.M)


def exit_code(text):
    """The exit code the harness writes at the end of a background task's output, or None while it runs."""
    m = None
    for m in EXITED.finditer(text):
        pass
    return int(m.group(1)) if m else None


def published_on_disk(args, cwd):
    """The manifest a `publish` call wrote, when the files on disk show it finished; else None.

    ghdata.py writes the repository, the tag and every shard's URL into the stage's manifest.json, and copies it to
    --manifest-dir, only at the end of a publish that went through. So this needs no output text: it holds when the
    output was redirected, filtered, or sent to the background."""
    repo, tag, mdir, pos = opt(args, "--repo"), opt(args, "--tag"), opt(args, "--manifest-dir"), positional(args)
    if not (repo and tag and mdir and pos):
        return None
    try:
        st = json.load(open(os.path.join(resolve(pos[0], cwd), "manifest.json")))
        mf = os.path.join(resolve(mdir, cwd), st["dataset"] + ".json")
        m = json.load(open(mf))
    except (OSError, ValueError, KeyError):
        return None
    for x in (st, m):
        if x.get("repo") != repo or x.get("tag") != tag or not all(s.get("url") for s in x.get("shards", [])):
            return None
    return mf


def ghdata_running():
    """True when some ghdata.py process is running on this machine. Where `ps` is missing (Windows) it answers True,
    so a pending background call is kept until its output shows an exit code."""
    ps = os.environ.get("GHDATA_PS_OUTPUT")
    if ps is None:
        try:
            ps = subprocess.run(["/bin/ps", "-axo", "command"], capture_output=True, text=True, timeout=5).stdout
        except Exception:
            return True
    return any(TOOL_RE.search(l) and "ghdata_" not in l for l in ps.splitlines())


def resolve(path, cwd):
    p = os.path.expanduser(path)
    return os.path.normpath(p if os.path.isabs(p) else os.path.join(cwd, p))


def jsonl(path):
    try:
        with open(path) as f:
            return [json.loads(l) for l in f if l.strip()]
    except (FileNotFoundError, ValueError):
        return []


def append(path, row):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(row) + "\n")


def gh_api(path, timeout=15):
    """(status, json or None). status: 'ok', 'missing' (404), or 'unknown' (no network, no login, anything else)."""
    try:
        r = subprocess.run([GH, "api", path], capture_output=True, text=True, timeout=timeout)
    except Exception:
        return "unknown", None
    if r.returncode == 0:
        try:
            return "ok", json.loads(r.stdout or "null")
        except ValueError:
            return "unknown", None
    if "404" in (r.stderr + r.stdout) or "Not Found" in (r.stderr + r.stdout):
        return "missing", None
    return "unknown", None


def release_assets(repo, rid):
    assets, page = {}, 1
    while True:
        st, batch = gh_api(f"repos/{repo}/releases/{rid}/assets?per_page=100&page={page}")
        if st != "ok" or not isinstance(batch, list):
            return None
        for x in batch:
            assets[x["name"]] = x
        if len(batch) < 100:
            return assets
        page += 1


def context(event, notes):
    return json.dumps({"hookSpecificOutput": {"hookEventName": event,
                                              "additionalContext": "[ghdata] " + "\n[ghdata] ".join(notes)}})


def pending_path(kind, session):
    """One pending file per session and hook, so sessions never rewrite each other's."""
    return os.path.join(STATE, "pending", kind, re.sub(r"[^A-Za-z0-9_-]", "_", session)[:80] + ".jsonl")


def write_rows(path, rows):
    if not rows:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    os.replace(tmp, path)


def gh_calls(cmd, cwd=None):
    """[(words, cwd)] of the simple commands that are themselves `gh ...` calls (not mentions of one: a quoted string,
    a here-document's text), wrapped ones too (sudo, bash -c, X=$(gh ...))."""
    return [(t, c) for t, c in simple_commands(cmd, cwd) if os.path.basename(t[0]) == "gh"]


def gh_segments(cmd):
    """The token lists of the `gh ...` calls in a command (gh_calls without the folders)."""
    return [t for t, _ in gh_calls(cmd)]


def event_of(d):
    return d.get("hook_event_name") or ("PostToolUse" if "tool_response" in d else "PreToolUse")
