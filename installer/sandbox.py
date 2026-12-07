"""Install the brain into one folder on a Mac, apart from everything else on the machine, to try it or test it beside
a brain you already run.

    python3 installer/sandbox.py <folder> init        make the sandbox and record the state outside it
    python3 installer/sandbox.py <folder> install     run the installer into it (and the card store, when it has the file)
    python3 installer/sandbox.py <folder> claude      start Claude Code inside it (log in once with /login)
    python3 installer/sandbox.py <folder> verify      run tests/install/verify_install.py on the sandbox brain
    python3 installer/sandbox.py <folder> leaks       check that nothing outside the folder changed or names it
    python3 installer/sandbox.py <folder> env         print the variables, for a shell of your own: eval "$(...)"
    python3 installer/sandbox.py <folder> status | stop | uninstall | wipe

What `verify` and `leaks` print is also saved under <folder>/reports/, with the check's report; `wipe` keeps that
folder and the downloaded card export, and deletes the rest.

How it is kept apart. Every command runs with the sandbox as the home folder (HOME), as Claude Code's configuration
folder (CLAUDE_CONFIG_DIR, which also holds Claude Code's state and gives the login its own keychain entry) and as the
temporary folder (TMPDIR, CLAUDE_CODE_TMPDIR); git, Codex, the GitHub CLI and the XDG folders are pointed inside it as
well. Variables that point at your real home are left out, and so are the SSH agent and the GitHub tokens, so nothing
run in the sandbox can push anywhere. The installer never loads a scheduled job here: the job files are written into
the sandbox's own Library/LaunchAgents, which launchd does not read. Claude Code reads every CLAUDE.md in the folders
above the one it starts in, so the sandbox's settings exclude those above the sandbox, and its work folder is its own
git repository.

How it is checked. `init` records the files outside that an install or a session could touch (Claude Code's settings,
the shell profiles, git's settings, LaunchAgents, the loaded launchd jobs, crontab) and gives the sandbox brain a name
with a random word in it. `leaks` compares those files again and reads every file outside the sandbox changed since
`init` for that word: a hit means something wrote the sandbox's path outside it. The word never appears in what these
commands print (it is shown as <canary>).

What is shared all the same: the Python and Claude Code programs themselves (read only), the network, and the
keychain, where a login inside the sandbox adds its own entry. The separation is by environment, not a jail: a
command run inside can still name any absolute path on the machine, and `leaks` is how to see whether one did.
"""
import argparse
import glob
import hashlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.request

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALL = os.path.join(PKG, "installer", "install.py")
VERIFY = os.path.join(PKG, "tests", "install", "verify_install.py")
REAL_HOME = os.path.expanduser("~")
CARDS_FILE = "bfa-cards-v1.tar.gz"
KEEP_WITH_HOME = ("PATH", "SHELL", "TERM_PROGRAM", "TERM", "LANG", "LC_ALL", "LC_CTYPE", "USER", "LOGNAME")
DROP_PREFIX = ("MATHBRAIN_", "BRAIN_", "MATH_RECALL_", "CLAUDE", "ANTHROPIC_", "CODEX_", "OPENAI_", "GIT_", "GH_",
               "GITHUB_", "SSH_", "XDG_", "HOOK_DISPATCH", "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "CONDA_",
               "TMPDIR", "GEMINI_")
OUTSIDE_FILES = (".claude/settings.json", ".claude/settings.local.json", ".claude/CLAUDE.md", ".claude.json.lock",
                 ".zshrc", ".zprofile", ".zshenv", ".zlogin", ".bashrc", ".bash_profile", ".profile", ".gitconfig",
                 ".config/git/ignore", ".config/git/config", ".ssh/config", ".codex/config.toml", ".codex/hooks.json",
                 ".gemini/settings.json", ".config/gh/hosts.yml")
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".Trash"}
SKIP_LIBRARY = {"Caches", "Containers", "Group Containers", "Mail", "Messages", "Photos", "Metadata", "Biome",
                "Calendars", "Safari", "Accounts", "Suggestions", "CloudStorage", "Mobile Documents", "IdentityServices",
                "Assistant", "Cookies", "HomeKit", "Sharing", "Trial", "DuetExpertCenter", "PersonalizationPortrait",
                "Daemon Containers", "Autosave Information", "Developer"}


def paths(root):
    root = os.path.abspath(os.path.expanduser(root))
    home = os.path.join(root, "home")
    st = os.path.join(root, "state")
    return {"root": root, "home": home, "claude": os.path.join(home, ".claude"), "work": os.path.join(home, "work"),
            "tmp": os.path.join(root, "tmp"), "state": st, "logs": os.path.join(root, "logs"),
            "downloads": os.path.join(root, "downloads"), "reports": os.path.join(root, "reports"),
            "answers": os.path.join(st, "answers.json"),
            "meta": os.path.join(st, "sandbox.json"), "before": os.path.join(st, "outside_before.json")}


def meta(P):
    if not os.path.isfile(P["meta"]):
        sys.exit("%s is not a sandbox yet: run `init` first" % P["root"])
    return json.load(io.open(P["meta"], encoding="utf-8"))


def mask(text, M):
    return (text or "").replace(M["canary"], "<canary>")


def sandbox_env(P):
    real = os.path.realpath(REAL_HOME)
    env = {}
    for k, v in os.environ.items():
        if k.startswith(DROP_PREFIX):
            continue
        if k not in KEEP_WITH_HOME and (REAL_HOME in v or real in v):
            continue
        env[k] = v
    h = P["home"]
    env.update(HOME=h, USERPROFILE=h, CLAUDE_CONFIG_DIR=P["claude"], CLAUDE_CODE_TMPDIR=P["tmp"], TMPDIR=P["tmp"],
               XDG_CONFIG_HOME=os.path.join(h, ".config"), XDG_CACHE_HOME=os.path.join(h, ".cache"),
               XDG_DATA_HOME=os.path.join(h, ".local", "share"), XDG_STATE_HOME=os.path.join(h, ".local", "state"),
               CODEX_HOME=os.path.join(h, ".codex"), GH_CONFIG_DIR=os.path.join(h, ".config", "gh"),
               GIT_CONFIG_GLOBAL=os.path.join(h, ".gitconfig"), GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
               GIT_SSH_COMMAND="false", DISABLE_AUTOUPDATER="1", PYTHONUTF8="1", BFA_SANDBOX=P["root"])
    return env


# ---------------------------------------------------------------- the outside state

def sha(p):
    try:
        with open(p, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return None


def outside_state():
    s = {"files": {f: sha(os.path.join(REAL_HOME, f)) for f in OUTSIDE_FILES}}
    la = os.path.join(REAL_HOME, "Library", "LaunchAgents")
    s["launch_agents"] = {f: sha(os.path.join(la, f)) for f in sorted(os.listdir(la))} if os.path.isdir(la) else {}
    s["launchd_labels"], s["crontab"] = [], None
    if sys.platform == "darwin":
        r = subprocess.run(["launchctl", "list"], capture_output=True, text=True)
        s["launchd_labels"] = sorted({ln.split("\t")[-1] for ln in r.stdout.splitlines()[1:] if "\t" in ln})
    r = subprocess.run(["crontab", "-l"], capture_output=True, text=True) if shutil.which("crontab") else None
    if r is not None:
        s["crontab"] = hashlib.sha256(r.stdout.encode()).hexdigest() if r.returncode == 0 else "none"
    return s


def canary_scan(M, P, since, excludes):
    """Files outside the sandbox changed since `since` whose bytes hold the canary."""
    word = M["canary"].encode()
    root = os.path.realpath(P["root"])
    skip = {os.path.realpath(os.path.expanduser(e)) for e in excludes} | {root}
    roots = [REAL_HOME, "/private/tmp" if os.path.isdir("/private/tmp") else "/tmp"]
    t = os.environ.get("TMPDIR")
    if t and os.path.isdir(t) and not os.path.realpath(t).startswith(root):
        roots.append(t)
    hits, read, denied = [], 0, {}
    lib = os.path.join(os.path.realpath(REAL_HOME), "Library")
    seen = set()
    for top in roots:
        stack = [os.path.realpath(top)]
        while stack:
            d = stack.pop()
            if d in seen or d in skip:
                continue
            seen.add(d)
            try:
                it = list(os.scandir(d))
            except OSError:
                k = os.path.relpath(d, os.path.realpath(REAL_HOME)).split(os.sep)
                k = "~/" + "/".join(k[:2]) if k[0] != ".." else d
                denied[k] = denied.get(k, 0) + 1
                continue
            for e in it:
                try:
                    if e.is_symlink():
                        continue
                    if e.is_dir():
                        if e.name in SKIP_DIRS or (d == lib and e.name in SKIP_LIBRARY):
                            continue
                        stack.append(e.path)
                        continue
                    st = e.stat()
                    if st.st_mtime < since or st.st_size > 64 << 20 or not e.is_file():
                        continue
                    with open(e.path, "rb") as fh:
                        data = fh.read()
                    read += 1
                    if word in data:
                        hits.append(e.path)
                except OSError:
                    denied["files"] = denied.get("files", 0) + 1
    return hits, read, denied


# ---------------------------------------------------------------- commands

def ancestors_claude_md(root):
    found, d = [], os.path.dirname(os.path.abspath(root))
    while True:
        for name in ("CLAUDE.md", "CLAUDE.local.md", os.path.join(".claude", "CLAUDE.md")):
            p = os.path.join(d, name)
            if os.path.isfile(p):
                found.append(p)
        rules = os.path.join(d, ".claude", "rules")
        if os.path.isdir(rules):
            found.append(rules + "/**")
        nd = os.path.dirname(d)
        if nd == d:
            return found
        d = nd


def local_timezone():
    try:
        link = os.path.realpath("/etc/localtime")
        return link.split("zoneinfo/", 1)[1] if "zoneinfo/" in link else "UTC"
    except OSError:
        return "UTC"


def cmd_init(P, a):
    if os.path.isfile(P["meta"]):
        print("already a sandbox: %s" % P["root"])
        return 0
    real = os.path.realpath(REAL_HOME)
    if os.path.realpath(P["root"]) in (real, os.path.realpath(os.path.join(REAL_HOME, ".claude"))) or \
            real.startswith(os.path.realpath(P["root"]) + os.sep):
        sys.exit("refused: the sandbox folder may not be the home folder or hold it")
    if os.path.isdir(P["root"]) and set(os.listdir(P["root"])) - {"reports", "downloads"}:
        sys.exit("refused: %s exists and holds more than reports/ and downloads/" % P["root"])
    for k in ("home", "claude", "work", "tmp", "state", "logs", "downloads"):
        os.makedirs(P[k], exist_ok=True)
    canary = hashlib.sha256(os.urandom(32)).hexdigest()[:12]
    M = {"canary": canary, "brain_name": "bfa-sandbox-" + canary, "created": time.time(),
         "created_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    json.dump(outside_state(), io.open(P["before"], "w", encoding="utf-8"), indent=1)
    io.open(os.path.join(P["home"], ".gitconfig"), "w", encoding="utf-8").write(
        "[user]\n\tname = Sandbox Tester\n\temail = sandbox@example.invalid\n[init]\n\tdefaultBranch = main\n")
    excl = ancestors_claude_md(P["root"])
    json.dump({"claudeMdExcludes": excl, "env": {"DISABLE_AUTOUPDATER": "1"}},
              io.open(os.path.join(P["claude"], "settings.json"), "w", encoding="utf-8"), indent=2)
    subprocess.run(["git", "init", "-q", P["work"]], env=sandbox_env(P), check=True)
    ans = {}
    if a.answers:
        ans = json.load(io.open(a.answers, encoding="utf-8"))
    ans.update({"system": "mac", "home": P["home"], "brain_parent": "Brain",
                "brain_name": M["brain_name"], "project_dir": P["work"], "merge_settings": True})
    ans.setdefault("timezone", local_timezone())
    ans.setdefault("partner_name", "Sandbox Tester")
    ans.setdefault("gh_owner", "example")
    ans.setdefault("projects_folder", "projects")
    ans.setdefault("jobs", {})
    for k in ("load_jobs", "install_jobs"):
        ans.pop(k, None)
    json.dump(ans, io.open(P["answers"], "w", encoding="utf-8"), indent=1)
    json.dump(M, io.open(P["meta"], "w", encoding="utf-8"), indent=1)
    print("sandbox made: %s\n  home %s\n  brain %s\n  CLAUDE.md files above it excluded for Claude Code: %d" % (
        P["root"], P["home"], os.path.join(P["home"], "Brain", "bfa-sandbox-<canary>"), len(excl)))
    return 0


def logged(P, M, name, cmd, env, cwd=None, show=12):
    log = os.path.join(P["logs"], name + ".log")
    with io.open(log, "w", encoding="utf-8") as fh:
        r = subprocess.run(cmd, env=env, cwd=cwd, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    text = io.open(log, encoding="utf-8", errors="replace").read()
    print("\n== %s (exit %d, full log logs/%s.log)" % (name, r.returncode, name))
    print(mask("\n".join(text.strip().splitlines()[-show:]), M))
    return r.returncode


def find_cards(P, a, M):
    if a.no_cards:
        return None
    if a.cards:
        return os.path.abspath(a.cards)
    dst = os.path.join(P["downloads"], CARDS_FILE)
    if os.path.isfile(dst):
        return dst
    r = subprocess.run(["git", "-C", PKG, "remote", "get-url", "origin"], capture_output=True, text=True)
    m = re.search(r"github\.com[:/]([^/]+/[^/.\s]+?)(?:\.git)?\s*$", r.stdout or "")
    if not m:
        print("cards: no GitHub remote to fetch %s from; pass --cards <file> (the store is left out)" % CARDS_FILE)
        return None
    url = "https://github.com/%s/releases/download/cards-v1/%s" % (m.group(1), CARDS_FILE)
    try:
        with urllib.request.urlopen(url, timeout=120) as resp, open(dst + ".part", "wb") as fh:
            shutil.copyfileobj(resp, fh)
        os.replace(dst + ".part", dst)
        print("cards: fetched %s" % url)
        return dst
    except Exception as e:
        err = e
    # a private repository answers 404 to a plain download; the GitHub CLI, run here with your own login (not the
    # sandbox's), can still fetch it
    if shutil.which("gh"):
        r = subprocess.run(["gh", "release", "download", "cards-v1", "-R", m.group(1), "-p", CARDS_FILE, "-D",
                            P["downloads"], "--clobber"], capture_output=True, text=True)
        if r.returncode == 0 and os.path.isfile(dst):
            print("cards: fetched %s from %s with gh" % (CARDS_FILE, m.group(1)))
            return dst
    print("cards: could not fetch %s (%s); pass --cards <file> (the store is left out)" % (url, err))
    return None


def cmd_install(P, a):
    if not os.path.isfile(P["meta"]):
        cmd_init(P, a)
    M = meta(P)
    ans = json.load(io.open(P["answers"], encoding="utf-8"))
    if ans.get("load_jobs") or ans.get("home") != P["home"]:
        sys.exit("refused: the sandbox answers must keep home inside it and never load jobs")
    env = sandbox_env(P)
    brain = os.path.join(P["home"], "Brain", M["brain_name"])
    if logged(P, M, "install_dry_run", [sys.executable, INSTALL, P["answers"]], env):
        return 1
    if os.path.exists(brain):
        sys.exit("the dry run wrote the brain folder; stopped")
    if logged(P, M, "install", [sys.executable, INSTALL, P["answers"], "--apply"], env, show=20):
        return 1
    cards = find_cards(P, a, M)
    if cards:
        logged(P, M, "cards_install", [sys.executable, os.path.join(brain, "brain.py"), "cards", "install", cards], env)
    print("\ninstalled. Next: `%s %s claude` to start a session in it, `verify` to check it, `leaks` to check the "
          "outside." % (os.path.relpath(__file__), a.folder))
    return 0


def cmd_env(P, a):
    for k, v in sorted(sandbox_env(P).items()):
        if k in ("HOME", "USERPROFILE", "TMPDIR", "BFA_SANDBOX", "DISABLE_AUTOUPDATER", "PYTHONUTF8") or \
                k.startswith(("CLAUDE", "XDG_", "CODEX_", "GH_", "GIT_")):
            print("export %s=%s" % (k, shlex_quote(v)))
    for k in os.environ:
        if k not in sandbox_env(P):
            print("unset %s" % k)
    print("cd %s" % shlex_quote(P["work"]))
    return 0


def shlex_quote(s):
    import shlex
    return shlex.quote(s)


def cmd_claude(P, a):
    M = meta(P)
    exe = shutil.which("claude")
    if not exe:
        sys.exit("claude is not on PATH")
    if not os.path.exists(os.path.join(P["claude"], ".claude.json")):
        print("first session in this sandbox: log in with /login (the login is kept apart from your own)")
    os.chdir(P["work"])
    os.execve(exe, [exe] + a.rest, sandbox_env(P))


def cmd_verify(P, a):
    M = meta(P)
    brain = os.path.join(P["home"], "Brain", M["brain_name"])
    cmd = [sys.executable, VERIFY, "--brain", brain, "--home", P["home"], "--confined"] + a.rest
    p = subprocess.Popen(cmd, env=sandbox_env(P), cwd=P["work"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace")
    for ln in p.stdout:
        sys.stdout.write(mask(ln, M))
        sys.stdout.flush()
    rc = p.wait()
    # the check's own report lives in the sandbox brain, which `wipe` deletes: keep a copy beside the printed output
    runs = sorted(glob.glob(os.path.join(brain, "local", "install_check", "*")))
    if runs and os.path.getmtime(runs[-1]) >= a.started - 5:
        for fn in ("report.md", "results.json"):
            src = os.path.join(runs[-1], fn)
            if os.path.isfile(src):
                keep(P, M, "verify_%s" % fn, io.open(src, encoding="utf-8", errors="replace").read())
    return rc


def keep(P, M, name, text):
    """Save `text` (the word masked) under reports/, which `wipe` leaves in place."""
    os.makedirs(P["reports"], exist_ok=True)
    path = os.path.join(P["reports"], "%s_%s" % (time.strftime("%Y%m%d-%H%M%S", time.localtime(P["t0"])), name))
    io.open(path, "w", encoding="utf-8").write(mask(text, M))
    return path


class Tee(object):
    """Print as usual and keep what was printed, so a command's output can be saved to reports/."""

    def __init__(self, out):
        self.out, self.parts = out, []

    def write(self, s):
        self.out.write(s)
        self.parts.append(s)

    def flush(self):
        self.out.flush()


def cmd_leaks(P, a):
    M = meta(P)
    before = json.load(io.open(P["before"], encoding="utf-8"))
    now = outside_state()
    changed = []
    for f, h in before["files"].items():
        if now["files"].get(f) != h:
            changed.append("~/%s %s" % (f, "appeared" if h is None else "removed" if now["files"].get(f) is None
                                       else "changed"))
    for f in sorted(set(before["launch_agents"]) | set(now["launch_agents"])):
        if before["launch_agents"].get(f) != now["launch_agents"].get(f):
            changed.append("~/Library/LaunchAgents/%s %s" % (f, "appeared" if f not in before["launch_agents"]
                                                             else "removed" if f not in now["launch_agents"]
                                                             else "changed"))
    # macOS starts and stops its own helpers (Spotlight's mdworker, for one) all the time: Apple's labels are not ours
    new_labels = sorted(l for l in set(now["launchd_labels"]) - set(before["launchd_labels"])
                        if not l.startswith("com.apple."))
    if new_labels:
        changed.append("launchd jobs loaded since init: %s" % ", ".join(new_labels))
    if now["crontab"] != before["crontab"]:
        changed.append("crontab changed")
    print("scanning files outside the sandbox changed since %s for the sandbox's word ..." % M["created_at"], flush=True)
    # the control: two files outside that hold the word, one in the home folder and one in the temporary folder; the
    # scan must find both, or a scan that finds nothing proves nothing
    import tempfile
    controls = [os.path.join(REAL_HOME, ".bfa_sandbox_control_%d" % os.getpid()),
                os.path.join(tempfile.gettempdir(), "bfa_sandbox_control_%d" % os.getpid())]
    try:
        for c in controls:
            with open(c, "w") as fh:
                fh.write("control " + M["canary"] + "\n")
        hits, read, denied = canary_scan(M, P, M["created"], a.exclude)
    finally:
        for c in controls:
            try:
                os.remove(c)
            except OSError:
                pass
    found = [c for c in controls if os.path.realpath(c) in {os.path.realpath(h) for h in hits}]
    hits = [h for h in hits if os.path.realpath(h) not in {os.path.realpath(c) for c in controls}]
    if len(found) != len(controls):
        print("CONTROL FAILED: the scan did not find the planted files %s; its result cannot be trusted"
              % sorted(set(controls) - set(found)))
        return 2
    print("control: both planted files found (home folder and temporary folder)")
    procs = sandbox_processes(P)
    out = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "changed_outside": changed, "canary_hits": hits,
           "files_read": read, "unreadable": denied, "excluded": a.exclude, "sandbox_processes": len(procs)}
    json.dump(out, io.open(os.path.join(P["state"], "leaks_%s.json" % time.strftime("%Y%m%d_%H%M%S")), "w",
                           encoding="utf-8"), indent=1)
    print("outside files and jobs changed since init: %d" % len(changed))
    for c in changed:
        print("  " + c)
    print("files outside that name the sandbox: %d (of %d changed files read; %d folders or files unreadable)" % (
        len(hits), read, sum(denied.values())))
    if denied:
        print("  not readable (macOS privacy or permissions): " + ", ".join(
            "%s (%d)" % kv for kv in sorted(denied.items(), key=lambda kv: -kv[1])[:12]))
    for h in hits:
        print("  " + h)
    print("processes running from the sandbox: %d%s" % (len(procs), " (`stop` ends them)" if procs else ""))
    clean = not hits and not changed
    print("\nVERDICT: %s" % ("CONFINED - nothing outside the sandbox changed or names it" if clean else
                             "LOOK AT THE LINES ABOVE - a change outside may be yours (an edit, a job of your own) "
                             "or the sandbox's"))
    return 0 if clean else 1


def sandbox_processes(P):
    """Processes running a program or script that lives in the sandbox home (a recall server, a hook, a job). A shell,
    an editor or a `tail` that only names the sandbox in its arguments is not one; nor is this process or any of its
    parents."""
    homes = {os.path.realpath(P["home"]) + os.sep, os.path.abspath(P["home"]) + os.sep}
    r = subprocess.run(["ps", "-axww", "-o", "pid=,ppid=,command="], capture_output=True, text=True)
    rows = {}
    for ln in r.stdout.splitlines():
        parts = ln.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            rows[int(parts[0])] = (int(parts[1]), parts[2])
    mine, p = set(), os.getpid()
    while p and p not in mine:
        mine.add(p)
        p = rows.get(p, (0, ""))[0]
    out = []
    for pid, (_, cmd) in rows.items():
        if pid in mine:
            continue
        words = cmd.split()
        script = next((w for w in words[:4] if w.endswith((".py", ".sh"))), words[0] if words else "")
        if any(script.startswith(h) for h in homes):
            out.append(pid)
    return out


def cmd_stop(P, a):
    procs = sandbox_processes(P)
    for pid in procs:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    print("asked %d process(es) running from the sandbox to stop" % len(procs))
    return 0


def cmd_status(P, a):
    M = meta(P)
    brain = os.path.join(P["home"], "Brain", M["brain_name"])
    print("sandbox %s (made %s)" % (P["root"], M["created_at"]))
    print("brain installed: %s" % ("yes" if os.path.isfile(os.path.join(brain, "install_record.json")) else "no"))
    print("card store: %s" % ("yes" if os.path.isfile(os.path.join(brain, "local", "population", "brain.sqlite3"))
                              else "no"))
    print("a Claude Code session has run here: %s (the first one needs /login)" % (
        "yes" if os.path.exists(os.path.join(P["claude"], ".claude.json")) else "no"))
    print("processes running from it: %d" % len(sandbox_processes(P)))
    return 0


def cmd_uninstall(P, a):
    M = meta(P)
    brain = os.path.join(P["home"], "Brain", M["brain_name"])
    return logged(P, M, "uninstall", [sys.executable, INSTALL, "--uninstall", brain, "--apply"], sandbox_env(P))


def cmd_wipe(P, a):
    meta(P)
    if sandbox_processes(P):
        sys.exit("processes still run from the sandbox: run `stop` first")
    if not a.yes:
        sys.exit("this deletes %s and everything in it but reports/ and downloads/; add --yes" % P["root"])
    for fn in os.listdir(P["root"]):
        if fn not in ("reports", "downloads"):
            p = os.path.join(P["root"], fn)
            shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
    print("deleted the sandbox in %s; kept reports/ (what verify and leaks printed) and downloads/" % P["root"])
    return 0


def main():
    ap = argparse.ArgumentParser(description="Install the brain into one folder, apart from the rest of the machine.")
    ap.add_argument("folder")
    ap.add_argument("command", choices=["init", "install", "env", "claude", "verify", "leaks", "status", "stop",
                                        "uninstall", "wipe"])
    ap.add_argument("--answers", help="init/install: an answers file to start from (home, brain and jobs are set here)")
    ap.add_argument("--cards", help="install: the card export file (%s)" % CARDS_FILE)
    ap.add_argument("--no-cards", action="store_true", help="install: leave the card store out")
    ap.add_argument("--exclude", action="append", default=[], help="leaks: a folder not to read (repeatable)")
    ap.add_argument("--yes", action="store_true")
    a, rest = ap.parse_known_args()
    a.rest = rest
    if sys.platform != "darwin":
        sys.exit("the sandbox is for a Mac; elsewhere install as usual (INSTALL.md)")
    P = paths(a.folder)
    P["t0"] = a.started = time.time()
    if a.command in ("verify", "leaks") and os.path.isfile(P["meta"]):
        M, sys.stdout = meta(P), Tee(sys.stdout)
        try:
            return run(P, a)
        finally:
            out, sys.stdout = sys.stdout, sys.stdout.out
            print("(this output is kept in %s)" % os.path.relpath(keep(P, M, a.command + ".txt", "".join(out.parts))))
    return run(P, a)


def run(P, a):
    return {"init": cmd_init, "install": cmd_install, "env": cmd_env, "claude": cmd_claude, "verify": cmd_verify,
            "leaks": cmd_leaks, "status": cmd_status, "stop": cmd_stop, "uninstall": cmd_uninstall,
            "wipe": cmd_wipe}[a.command](P, a)


if __name__ == "__main__":
    sys.exit(main())
