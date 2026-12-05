"""Install brain-for-all from an answers file. Dry run unless --apply.

    python installer/install.py answers.json            # show what would be written
    python installer/install.py answers.json --apply    # write it
    python installer/install.py --uninstall <brain folder> [--apply]

It does every write and nothing else; the questions are asked by /install (INSTALL.md), which writes the answers
file. Steps:
  1. check the answers (folder names limited to letters, digits, '.', '_' and '-', since they land inside Python,
     shell, XML, JSON and regular expressions);
  2. copy brain/ into the brain folder (~/<brain_parent>/<brain_name>) with the package tokens expanded;
  3. run the framework's own installer from there (framework/bootstrap/install.py), which installs the runtime,
     the state folders, the seed memories and the hook wiring, and expands its own tokens;
  4. write install_record.json (every file written, with its sha256) and answers.json into the brain folder.
Uninstall removes the files the record lists whose content is unchanged since install and leaves everything else:
memories, cards and any file changed since.
"""
import argparse
import hashlib
import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(PKG, "brain")
SAFE = re.compile(r"^[A-Za-z0-9._-]+$")
BINARY_EXT = {".png", ".jpg", ".jpeg", ".gif", ".pdf", ".npz", ".npy", ".pkl", ".sqlite", ".sqlite3", ".db", ".gz",
              ".zip", ".onnx", ".bin", ".ico", ".woff", ".woff2", ".ttf"}
# Task Scheduler names (installer/schedulers/windows/README.md). A task file named as one of the creator's task
# exports registers under its own name at the root of the scheduler; the package's own files (brain-<job>.xml) under
# \Brain\, except these four, which the framework names as the creator does (the governor's installer and
# uninstaller look theirs up; the recall refresh is named in the liveness checks; the slowness probe's messages
# name its task).
KEPT_TASK_NAMES = {
    "brain-governor": "ComputeGovernor", "brain-governor-alivecheck": "ComputeGovernorAliveCheck",
    "brain-embeddingrefresh": "BrainEmbeddingRefresh", "brain-slowprobe": "SlowProbe10m",
}
# names an earlier install registered for the same job: removed once the new name is registered, so an upgraded
# install does not run the job twice
REPLACED_TASKS = {
    "BrainDocExpand1h": "\\Brain\\brain-docexpand", "BrainGraphBuild6h": "\\Brain\\brain-graph-build",
    "BrainGraphFast5m": "\\Brain\\brain-graph-fast", "brain-slowprobe": "\\Brain\\brain-slowprobe",
}
# launchers that go beside the scripts they start, not into local/scheduler: the creator's run_graph.vbs lives in
# brain_graph\bin, where the graph tasks' actions and the framework's run_graph.py name it
VBS_PLACES = {"run_graph.vbs": ("local", "runtime", "brain_graph", "bin")}
# Claude Code's autoCompactWindow, in tokens (framework/docs/COMPACTION.md)
AUTO_COMPACT_WINDOW = 300000
# Hook sets the maker's brain runs behind a flag file (features.json: citation_hooks, common_sense_hooks,
# paper_writing_hooks): (framework folder installed beside the dispatcher, script, arguments after it, events, status
# line, the flag under local/runtime/dreaming). The framework's own list wires only the paper hooks, ungated.
SWITCHED_HOOKS = (
    ("citation_hooks", "cite_hooks_run.py", [], ("PreToolUse", "PostToolUse", "UserPromptSubmit"), "Citation hooks",
     "CITATION_HOOKS_ON"),
    ("common_sense", "cs_core.py", ["--all"], ("PreToolUse", "UserPromptSubmit"), "Common-sense hooks",
     os.path.join("common_sense", "ENABLED")),
    ("paper_writing_hooks", "pw_run.py", [], ("PreToolUse", "UserPromptSubmit"), "Paper-writing hooks",
     "PAPER_WRITING_HOOKS_ON"),
    ("paper_writing_hooks", "pw1k.py", ["hook"], ("PreToolUse",), None, "PAPER_WRITING_HOOKS_ON"),
)
TOOL_MATCHER = "Bash|PowerShell|Edit|Write|MultiEdit"


def _names(h, script):
    return any(re.split(r"[\\/]", str(x))[-1] == script for x in [h.get("command", "")] + list(h.get("args") or []))


def wire_switched_hooks(dest):
    """Install the SWITCHED_HOOKS folders beside the dispatcher and wire each script on its events, gated on its flag
    ("enabled_if"); an entry already wired gets the gate. The interpreter and its flags are taken from the wired pw1k
    entry, so each entry runs as the framework installer made the others run here. Returns (added, gated)."""
    rt = os.path.join(dest, "local", "runtime", "dreaming")
    lp = os.path.join(rt, "hook_dispatch_list.json")
    dl = json.load(io.open(lp, encoding="utf-8"))
    model = next(h for gs in dl.values() for g in gs for h in g.get("hooks", []) if _names(h, "pw1k.py"))
    margs = list(model.get("args") or [])
    lead = margs[:next(i for i, x in enumerate(margs) if re.split(r"[\\/]", str(x))[-1] == "pw1k.py")]
    added = gated = 0
    for folder, script, extra, events, status, flag in SWITCHED_HOOKS:
        src, dst = os.path.join(dest, "framework", folder), os.path.join(rt, folder)
        if not os.path.isdir(dst) and os.path.isdir(src):
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "state"))
        gate = os.path.join(rt, flag)
        for ev in events:
            groups = dl.setdefault(ev, [])
            have = [h for g in groups for h in g.get("hooks", []) if _names(h, script)]
            for h in have:
                if h.get("enabled_if") != gate:
                    h["enabled_if"] = gate
                    gated += 1
            if have:
                continue
            matcher = None if ev == "UserPromptSubmit" else TOOL_MATCHER
            g = next((g for g in groups if g.get("matcher") == matcher), None)
            if g is None:
                g = {"hooks": []} if matcher is None else {"matcher": matcher, "hooks": []}
                groups.append(g)
            h = {"type": "command", "command": model["command"], "args": lead + [os.path.join(dst, script)] + extra,
                 "timeout": 30}
            if status:
                h["statusMessage"] = status
            h["enabled_if"] = gate
            g["hooks"].append(h)
            added += 1
    io.open(lp, "w", encoding="utf-8", newline="\n").write(json.dumps(dl, indent=2) + "\n")
    print("switched hook sets: %d entries added, %d gated (citation, common sense, paper writing)" % (added, gated))
    return added, gated


def _task_xml(raw):
    """The text of `schtasks /query /xml` output, whichever encoding the console gave it: UTF-16 with or without a
    byte order mark, UTF-8, else the console's OEM code page (Windows only), else UTF-8 with bad bytes dropped."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "ignore")
    if raw[:2] in (b"<\x00", b"\x00<"):
        return raw.decode("utf-16-le" if raw[:1] == b"<" else "utf-16-be", "ignore")
    for enc in ("utf-8", "oem"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            pass
    return raw.decode("utf-8", "ignore")


def merge_env(sp, env, top=None):
    """Add the keys of `env` that settings.json `sp` lacks to its "env", and the keys of `top` it lacks to its top
    level, with a dated backup first. A file saved with a byte order mark (Windows editors) is read; one that cannot
    be read or is not a JSON object is left as it is. Returns the number of keys added, or None when the file was
    left alone."""
    try:
        cur = json.load(io.open(sp, encoding="utf-8-sig"))
    except FileNotFoundError:
        cur = {}
    except (OSError, ValueError) as e:
        print("settings environment: %s could not be read (%s), left as it is" % (sp, e))
        return None
    if not (isinstance(cur, dict) and isinstance(cur.get("env", {}), dict)):
        print("settings environment: %s is not a settings object, left as it is" % sp)
        return None
    have = cur.setdefault("env", {})
    new = {k: v for k, v in env.items() if k not in have}
    new_top = {k: v for k, v in (top or {}).items() if k not in cur}
    if new or new_top:
        if os.path.exists(sp):
            shutil.copy2(sp, sp + ".bak_" + time.strftime("%Y%m%d_%H%M%S"))
        have.update(new)
        cur.update(new_top)
        os.makedirs(os.path.dirname(sp), exist_ok=True)
        io.open(sp, "w", encoding="utf-8").write(json.dumps(cur, indent=2) + "\n")
    print("settings environment: %d keys added, %d already set" % (len(new), len(env) - len(new)))
    for k, v in new_top.items():
        print("settings: %s set to %s" % (k, json.dumps(v)))
    return len(new) + len(new_top)


def task_runs_from(tn, dest, run=subprocess.run):
    """Whether the registered task `tn` runs from the brain folder `dest`: None when there is no such task. The
    folder must end where the match ends (b1 is not b10, brain is not brain-dev); XML escapes are undone first."""
    q = run(["schtasks", "/query", "/tn", tn, "/xml"], capture_output=True, stdin=subprocess.DEVNULL)
    if q.returncode:
        return None
    here = os.path.normpath(dest).replace("/", "\\").lower().rstrip("\\")
    text = html.unescape(_task_xml(q.stdout or b"")).replace("/", "\\").lower()
    return re.search(re.escape(here) + r'(?=\\|"|<|\s|$)', text) is not None


def retire_old_task(name, tn, dest, run=subprocess.run, new_was_there=False):
    """Remove the task an earlier install registered for the job `name` (REPLACED_TASKS), now that `tn` exists.
    Only a task whose XML names this brain's folder is removed: the names are global, and a second brain on the
    machine may own one. When `tn` was already registered, it too must be this brain's, or the old task is all this
    brain has for the job. Returns what was done: None (nothing to retire), "removed", "kept: <why>"."""
    was = REPLACED_TASKS.get(name)
    if not was:
        return None
    if new_was_there and not task_runs_from(tn, dest, run):
        print("task %s: left as it is, the registered %s does not run from %s (another brain's?)" % (was, tn, dest))
        return "kept: the new task is not this brain's"
    ours = task_runs_from(was, dest, run)
    if ours is None:
        return None
    if not ours:
        print("task %s: left as it is, it does not run from %s (another brain's?); remove it by hand if it is "
              "this brain's old copy of %s" % (was, dest, tn))
        return "kept: not this brain's"
    r = run(["schtasks", "/delete", "/tn", was, "/f"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode:
        why = ((r.stderr or r.stdout) or "").strip()
        print("task %s: not removed, the next install tries again: %s" % (was, why))
        return "kept: " + why
    print("task %s: removed, replaced by %s" % (was, tn))
    return "removed"


def task_name(stem):
    """The Task Scheduler path a task file <stem>.xml is registered under."""
    if stem in KEPT_TASK_NAMES:
        return "\\" + KEPT_TASK_NAMES[stem]
    return "\\Brain\\" + stem if stem.startswith("brain-") else "\\" + stem


FRAMEWORK_TOKENS = {"{{BRAIN_SLUG}}", "{{brain_slug}}", "{{USERPROFILE}}", "{{TIMEZONE}}", "{{PYTHON}}"}
REQUIRED = ("system", "brain_parent", "brain_name", "project_dir", "timezone")


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def load_answers(path):
    with io.open(path, encoding="utf-8") as f:
        a = json.load(f)
    bad = [k for k in REQUIRED if not a.get(k)]
    if bad:
        raise SystemExit("answers file is missing: %s" % ", ".join(bad))
    for k in ("brain_parent", "brain_name"):
        if not SAFE.match(a[k]):
            raise SystemExit("%s %r: use letters, digits, '.', '_' or '-' only" % (k, a[k]))
    if a["system"] not in ("mac", "windows"):
        raise SystemExit("system must be mac or windows, not %r" % a["system"])
    for k in ("gh_owner", "upstream_owner"):
        if a.get(k) and not SAFE.match(a[k]):
            raise SystemExit("%s %r: use letters, digits, '.', '_' or '-' only" % (k, a[k]))
    return a


def slug_for(project_dir):
    # Claude Code's transcript folder name, as the framework installer builds it (framework/bootstrap/install.py,
    # slug_for): every character other than a letter, digit or '-' becomes '-', so '_' and '.' do too
    return re.sub(r"[^A-Za-z0-9-]", "-", project_dir)


def tokens(a, home):
    proj = os.path.abspath(os.path.expanduser(a["project_dir"]))
    return {
        # the framework installer's own tokens, for files that run in place outside framework/ (copy_tree); paths
        # with forward slashes, which Python, shells and JSON all take on either system without escaping
        "{{BRAIN_SLUG}}": slug_for(proj), "{{brain_slug}}": slug_for(proj).lower(),
        "{{USERPROFILE}}": home.replace(os.sep, "/"), "{{TIMEZONE}}": a["timezone"],
        "{{PYTHON}}": (a.get("python") or sys.executable).replace(os.sep, "/"),
        "{{BRAIN_PARENT}}": a["brain_parent"], "{{BRAIN_NAME}}": a["brain_name"],
        "{{brain_parent}}": a["brain_parent"].lower(), "{{brain_name}}": a["brain_name"].lower(),
        "{{GH_OWNER}}": a.get("gh_owner") or "<your-github-account>",
        "{{UPSTREAM_OWNER}}": a.get("upstream_owner") or "<upstream>",
    }


def windows_xml_tokens(tok):
    """The tokens for the Task Scheduler XML files: paths with backslashes (wscript and Task Scheduler are given
    Windows paths) and every value XML-escaped. Two more, for these files only: {{WIN_USER}}, the account the tasks
    run as and whose logon starts them (DOMAIN\\user, as the framework's task installers name it), and
    {{START_DATE}}, tomorrow, for the daily tasks, so registering one never counts today's hour as a missed run."""
    import datetime
    import getpass
    from xml.sax.saxutils import escape
    out = {}
    for k, v in tok.items():
        if k in ("{{USERPROFILE}}", "{{PYTHON}}"):
            v = v.replace("/", "\\")
        out[k] = escape(v)
    user = os.environ.get("USERNAME") or getpass.getuser()
    domain = os.environ.get("USERDOMAIN")
    out["{{WIN_USER}}"] = escape(domain + "\\" + user if domain else user)
    out["{{START_DATE}}"] = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
    return out


def expand(text, tok):
    for k, v in tok.items():
        text = text.replace(k, v)
    return text


def copy_tree(dest, tok, apply_):
    """brain/ -> dest with the package tokens expanded. Returns the files written (or that would be)."""
    out = []
    for root, dirs, files in os.walk(SRC):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git")]
        for fn in files:
            s = os.path.join(root, fn)
            d = os.path.join(dest, os.path.relpath(s, SRC))
            out.append(d)
            if not apply_:
                continue
            os.makedirs(os.path.dirname(d), exist_ok=True)
            if os.path.splitext(fn)[1].lower() in BINARY_EXT:
                shutil.copy2(s, d)
                continue
            try:
                text = io.open(s, encoding="utf-8").read()
            except UnicodeDecodeError:
                shutil.copy2(s, d)
                continue
            rel = os.path.relpath(s, SRC).replace(os.sep, "/")
            # framework/ keeps the framework installer's tokens: that installer expands them in what it copies, and
            # its own source names them (install.py's token table)
            use = {k: v for k, v in tok.items() if k not in FRAMEWORK_TOKENS} if rel.startswith("framework/") else tok
            io.open(d, "w", encoding="utf-8", newline="").write(expand(text, use))
            shutil.copymode(s, d)
    return out


def snapshot(roots):
    """{path: (size, mtime_ns)} under the given folders, for telling which files the framework installer wrote."""
    seen = {}
    for r in roots:
        for root, dirs, files in os.walk(r):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for fn in files:
                p = os.path.join(root, fn)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                seen[p] = (st.st_size, st.st_mtime_ns)
    return seen


def merge_wanted(a):
    """Whether settings.json is merged: the interview's answer to the settings_merge feature (INSTALL.md step 4
    writes it under "features") when there is one, otherwise the answers' merge_settings."""
    ans = (a.get("features") or {}).get("settings_merge")
    if ans in ("on", "off"):
        return ans == "on"
    return bool(a.get("merge_settings"))


def install(a, apply_):
    home = os.path.abspath(os.path.expanduser(a.get("home") or "~"))
    dest = os.path.join(home, a["brain_parent"], a["brain_name"])
    tok = tokens(a, home)
    merge = merge_wanted(a)
    print("brain folder: %s\nsystem: %s\napply: %s\nmerge settings: %s\n" % (dest, a["system"], apply_,
                                                                            "yes" if merge else "no"))
    if apply_ and os.path.exists(os.path.join(dest, "install_record.json")):
        raise SystemExit("%s already holds an install; uninstall it first, or choose another folder" % dest)
    copied = copy_tree(dest, tok, apply_)
    print("package files %s: %d" % ("copied" if apply_ else "to copy", len(copied)))
    # The math library ships once, in src/ (docs/INVENTORY.md section 5: framework/mathbrain is a duplicate). The
    # framework installer and the scripts look for it at framework/mathbrain/src, so it is placed there too.
    mb_src = os.path.join(dest, "framework", "mathbrain", "src", "math_brain")
    if apply_ and not os.path.isdir(mb_src) and os.path.isdir(os.path.join(dest, "src", "math_brain")):
        shutil.copytree(os.path.join(dest, "src", "math_brain"), mb_src,
                        ignore=shutil.ignore_patterns("__pycache__"))
        copied += [os.path.join(r, f) for r, _, fs in os.walk(mb_src) for f in fs]
    # the integrator reads the bundle spec from the inbox (tools/integrate_drafts.py SPEC_PATH); the package ships it
    # as brain-data/bundle_spec.md, and brain-data/readme.md asks for this copy
    spec_src = os.path.join(dest, "brain-data", "bundle_spec.md")
    spec_dst = os.path.join(dest, "brain-data", "inbox", "BUNDLE_SPEC.md")
    if apply_ and os.path.isfile(spec_src) and not os.path.exists(spec_dst):
        os.makedirs(os.path.dirname(spec_dst), exist_ok=True)
        shutil.copy2(spec_src, spec_dst)
        copied.append(spec_dst)
    watch = [dest, os.path.join(home, ".claude"), os.path.join(home, ".codex"), os.path.join(home, "CrashGuard")]
    before = snapshot(watch) if apply_ else {}
    inner = os.path.join(dest if apply_ else SRC, "framework", "bootstrap", "install.py")
    cmd = [sys.executable, inner, "--home", home, "--project-dir", os.path.expanduser(a["project_dir"]),
           "--timezone", a["timezone"], "--python", a.get("python") or sys.executable,
           "--partner", a.get("partner_name") or "your partner"]
    if apply_:
        cmd.append("--apply")
        if merge:
            cmd.append("--merge-settings")
        r = subprocess.run(cmd, capture_output=True, text=True)
    else:
        r = subprocess.CompletedProcess(cmd, 0, "framework installer runs here with --apply:\n  " + " ".join(cmd), "")
    print(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "")
    if r.returncode:
        print(r.stdout[-2000:], r.stderr[-2000:], sep="\n")
        raise SystemExit("the framework installer failed (exit %d)" % r.returncode)
    if not apply_:
        print("\ndry run: nothing written")
        return 0
    wire_switched_hooks(dest)
    # scheduled jobs (Mac): the package's launchd plists, expanded, into ~/Library/LaunchAgents. Loaded only when the
    # answers say so and this is the real home: a scratch install must never load jobs whose labels the user's
    # live brain may already use.
    if a["system"] == "mac" and a.get("install_jobs"):
        agents = os.path.join(home, "Library", "LaunchAgents")
        jobs_dir = os.path.join(PKG, "installer", "schedulers", "launchd")
        os.makedirs(agents, exist_ok=True)
        for fn in sorted(os.listdir(jobs_dir)):
            if not fn.endswith(".plist"):
                continue
            d = os.path.join(agents, fn)
            if os.path.exists(d):
                print("job %s: already in LaunchAgents, left as it is" % fn)
                continue
            io.open(d, "w", encoding="utf-8").write(expand(io.open(os.path.join(jobs_dir, fn), encoding="utf-8").read(), tok))
            copied.append(d)
            if a.get("load_jobs") and home == os.path.expanduser("~"):
                subprocess.run(["launchctl", "bootstrap", "gui/%d" % os.getuid(), d])
        print("launchd jobs written: %s" % ("loaded" if a.get("load_jobs") and home == os.path.expanduser("~")
                                            else "not loaded"))
    # scheduled jobs (Windows): the package's Task Scheduler XML and its hidden launchers, expanded, into
    # <brain folder>/local/scheduler (run_graph.vbs beside run_graph.py). Registered (task_name: the creator's task
    # names, the package's own under \Brain\) only when the answers say so and this is the real home, for the same
    # reason as on the Mac. A task already registered under the name is left as it is.
    if a["system"] == "windows" and a.get("install_jobs"):
        sched = os.path.join(dest, "local", "scheduler")
        jobs_dir = os.path.join(PKG, "installer", "schedulers", "windows")
        os.makedirs(sched, exist_ok=True)
        register = (bool(a.get("load_jobs")) and os.name == "nt"
                    and os.path.normcase(home) == os.path.normcase(os.path.expanduser("~")))
        xml_tok = windows_xml_tokens(tok)
        # the launchers get Windows paths too, not XML-escaped
        vbs_tok = dict(tok, **{k: tok[k].replace("/", "\\") for k in ("{{USERPROFILE}}", "{{PYTHON}}")})
        tasks, failed = [], []
        for fn in sorted(os.listdir(jobs_dir)):
            if not fn.endswith((".vbs", ".xml")):
                continue
            src_text = io.open(os.path.join(jobs_dir, fn), encoding="utf-8").read()
            d = os.path.join(dest, *VBS_PLACES[fn], fn) if fn in VBS_PLACES else os.path.join(sched, fn)
            if fn.endswith(".vbs"):
                os.makedirs(os.path.dirname(d), exist_ok=True)
                io.open(d, "w", encoding="utf-8", newline="\r\n").write(expand(src_text, vbs_tok))
            else:
                # Task Scheduler and wscript get backslash paths; every value is XML-escaped (a home may hold '&');
                # UTF-16 with a BOM, as Task Scheduler writes its own exports
                body = expand(src_text, xml_tok).replace('encoding="UTF-8"', 'encoding="UTF-16"', 1)
                io.open(d, "w", encoding="utf-16", newline="\r\n").write(body)
                tasks.append((fn[:-4], d))
            copied.append(d)
        done = 0
        for name, d in tasks if register else []:
            tn = task_name(name)
            if subprocess.run(["schtasks", "/query", "/tn", tn], capture_output=True,
                              stdin=subprocess.DEVNULL).returncode == 0:
                print("task %s: already registered, left as it is" % tn)
                retire_old_task(name, tn, dest, new_was_there=True)
                continue
            r3 = subprocess.run(["schtasks", "/create", "/tn", tn, "/xml", d], capture_output=True, text=True,
                                stdin=subprocess.DEVNULL)
            if r3.returncode:
                failed.append(name)
                print("task %s: not registered: %s" % (tn, (r3.stderr or r3.stdout).strip()))
            else:
                done += 1
                retire_old_task(name, tn, dest)
        print("scheduled tasks written to %s: %s" % (
            sched, "registered %d of %d%s" % (done, len(tasks), (", failed: " + ", ".join(failed)) if failed else "")
            if register else "not registered"))
    # the session environment (installer/settings_env.json): merged into ~/.claude/settings.json key by key, only
    # where the user's file lacks the key, with a dated backup first; without merge_settings it is written beside
    # the brain for the user to merge
    env = {k: expand(v, tok) for k, v in json.load(io.open(os.path.join(PKG, "installer", "settings_env.json"),
                                                            encoding="utf-8")).items()}
    if a["system"] == "windows":
        # the recall keeper serves only clients whose MATHBRAIN_* values match its own byte for byte, and its task
        # sets them with backslash paths
        fwd = home.replace(os.sep, "/")
        env = {k: (v.replace("/", "\\") if v.startswith(fwd) else v) for k, v in env.items()}
    sp = os.path.join(home, ".claude", "settings.json")
    # automatic compaction at 300,000 tokens, the window framework/docs/COMPACTION.md is written for; without it the
    # framework's compaction_guard warns at every session's first prompt (framework/hooks/README.md). Set by default
    # where settings.json has no value of its own; "auto_compact_window": 0 in the answers leaves it unset.
    want = a.get("auto_compact_window", AUTO_COMPACT_WINDOW)
    top = {"autoCompactWindow": want} if want else {}
    if not (merge and merge_env(sp, env, top) is not None):
        ep = os.path.join(dest, "settings_env.generated.json")
        io.open(ep, "w", encoding="utf-8").write(json.dumps(dict({"env": env}, **top), indent=2) + "\n")
        copied.append(ep)
        print("settings environment written beside the brain: %s" % ep)
    try:
        acw = json.load(io.open(sp, encoding="utf-8-sig")).get("autoCompactWindow")
    except (OSError, ValueError, AttributeError):
        acw = None
    if acw is None and want:
        print("automatic compaction: not set up. Add \"autoCompactWindow\": %s at the top level of %s, or every "
              "session opens with a setup warning (framework/hooks/README.md)" % (json.dumps(want), sp))
    # the three-hourly recall refresh for either system (the Mac also has embedding_refresh_job.sh)
    jr = os.path.join(dest, "brain-data", "tools", "embedding_refresh_job.py")
    os.makedirs(os.path.dirname(jr), exist_ok=True)
    shutil.copy2(os.path.join(PKG, "installer", "jobs", "embedding_refresh_job.py"), jr)
    copied.append(jr)
    # the fundamental hook: the user's own text (INSTALL.md step 5). Absent from the answers: the example line stays;
    # an empty string: no line.
    if a.get("fundamental_hook") is not None:
        fh = os.path.join(dest, "fundamental_hook.md")
        io.open(fh, "w", encoding="utf-8").write(a["fundamental_hook"].strip() + "\n")
        copied.append(fh)
    # the switch table and the feature command go into the brain folder; the answers' feature choices are applied
    for name, src in (("features.json", os.path.join(PKG, "features.json")),
                      ("brain.py", os.path.join(PKG, "installer", "brain.py"))):
        shutil.copy2(src, os.path.join(dest, name))
        copied.append(os.path.join(dest, name))
    # a feature the answers leave out takes its row's "default" when it has one (the GPU refusal ships off)
    feats = {}
    for row in json.load(io.open(os.path.join(PKG, "features.json"), encoding="utf-8"))["features"]:
        if row.get("default") in ("on", "off"):
            feats[row["id"]] = row["default"]
    feats.update(a.get("features") or {})
    for fid, val in sorted(feats.items()):
        r2 = subprocess.run([sys.executable, os.path.join(dest, "brain.py"), "feature", val, fid],
                            capture_output=True, text=True)
        print((r2.stdout or r2.stderr).strip())
    after = snapshot(watch)
    # created: removed again by uninstall when unchanged. changed: files that were there before (a merged
    # settings.json); uninstall never removes them, the framework installer kept a dated backup of each.
    created = sorted(set(copied) | {p for p in after if p not in before})
    changed = sorted(p for p, v in after.items() if p in before and before[p] != v)
    record = {"installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "package": PKG, "brain_folder": dest,
              "files": {p: sha(p) for p in created if os.path.isfile(p)}, "changed_not_owned": changed}
    io.open(os.path.join(dest, "install_record.json"), "w", encoding="utf-8").write(json.dumps(record, indent=1))
    io.open(os.path.join(dest, "answers.json"), "w", encoding="utf-8").write(json.dumps(a, indent=1))
    print("install record: %d files" % len(record["files"]))
    return 0


def uninstall(folder, apply_):
    rec_path = os.path.join(os.path.abspath(os.path.expanduser(folder)), "install_record.json")
    rec = json.load(io.open(rec_path, encoding="utf-8"))
    gone, kept = [], []
    for p, h in rec["files"].items():
        if not os.path.isfile(p):
            continue
        (gone if sha(p) == h else kept).append(p)
    print("%s %d files; %d changed since install stay" % ("removing" if apply_ else "would remove", len(gone),
                                                           len(kept)))
    if apply_:
        for p in gone:
            os.remove(p)
        os.remove(rec_path)
        ans = os.path.join(os.path.dirname(rec_path), "answers.json")
        if os.path.isfile(ans):
            os.remove(ans)
        for root, dirs, files in os.walk(rec["brain_folder"], topdown=False):
            if not os.listdir(root):
                os.rmdir(root)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("answers", nargs="?")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--uninstall", metavar="BRAIN_FOLDER")
    a = ap.parse_args()
    if not a.uninstall and sys.version_info < (3, 11):
        # the hooks and jobs run with the Python that installs them, and the math store needs 3.11
        print("Python 3.11 or newer is needed; this is %d.%d (the python3 macOS ships is 3.9). Install a newer one "
              "(python.org or Homebrew) and run the installer with it." % sys.version_info[:2])
        return 1
    if a.uninstall:
        return uninstall(a.uninstall, a.apply)
    if not a.answers:
        ap.error("give an answers file, or --uninstall <brain folder>")
    return install(load_answers(a.answers), a.apply)


if __name__ == "__main__":
    sys.exit(main())
