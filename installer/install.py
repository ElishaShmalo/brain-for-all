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
memories, cards, any file changed since and the dated backups of the user's settings. It first unloads the brain's
jobs and ends and removes its tasks, stops every process still running a program or script from the brain folder (the
recall servers, for one), and takes the hooks that run from the brain folder out of the settings files it leaves.
"""
import argparse
import hashlib
import html
import io
import json
import os
import plistlib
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
# two more top-level settings the package recommends, set where absent: the advisor model (the brain's checks use the
# advisor) and prompt suggestions off (so the automatic compaction works as the package expects). Each with the line
# printed when the user's settings lack it or hold another value.
ADVISOR_MODEL = "fable"
RECOMMENDED_WHY = {"advisorModel": "the brain's checks use the advisor",
                   "promptSuggestionEnabled": "recommended off so the automatic compaction works as the package expects"}
RECOMMENDED_NAME = {"advisorModel": "advisor", "promptSuggestionEnabled": "prompt suggestions"}
# every scheduled job, with what it does and its files on each system (the interview lists them; INSTALL.md step 3)
JOBS_FILE = os.path.join(PKG, "installer", "jobs.json")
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


# Hooks the source brain runs behind a flag it set by hand, which the package installs on like the rest (the maker's
# ruling, 7 Dec 2026: every hook the package places is equal). Each stays switchable: remove the file to turn it off.
# MATH_SUBAGENT_ADAPTER_ON (the maker's ruling, 8 Dec 2026): a subagent's brief goes through the math hook, and since 9 Dec
# the cards it finds are handed to the subagent when it starts (SubagentStart, math_subagent_start.py), not added to
# its prompt, which auto mode refuses.
# CARD_LINK_EXPLORER_ON (the maker's ask, 11 Dec 2026): an agent that has read two or more cards is offered a subagent
# that looks for links between them (card_link_explorer_hook.py, the card-link-explorer agent, card_link_write.py).
PACKAGE_ON_FLAGS = (os.path.join("error_graph_runtime", "ENABLED"), "CODEX_PROFILE_HOOK_ON", "FLEET_INBOX_HOOK_ON",
                    "COMPACT_ON_TASK_END_WINDOWS_ON", "MATH_SUBAGENT_ADAPTER_ON",
                    "CARD_LINK_EXPLORER_ON")


def package_on_flags(dest):
    """Create PACKAGE_ON_FLAGS under the installed dreaming folder; returns the files made."""
    rt = os.path.join(dest, "local", "runtime", "dreaming")
    made = []
    for f in PACKAGE_ON_FLAGS:
        p = os.path.join(rt, f)
        if not os.path.exists(p):
            os.makedirs(os.path.dirname(p), exist_ok=True)
            io.open(p, "w", encoding="utf-8").close()
            made.append(p)
    return made


def wire_switched_hooks(dest):
    """Install the SWITCHED_HOOKS folders beside the dispatcher and wire each script on its events, gated on its flag
    ("enabled_if"); an entry already wired gets the gate. The interpreter and its flags are taken from the wired pw1k
    entry, so each entry runs as the framework installer made the others run here. Returns (added, gated)."""
    rt = os.path.join(dest, "local", "runtime", "dreaming")
    lp = os.path.join(rt, "hook_dispatch_list.json")
    dl = json.load(io.open(lp, encoding="utf-8"))
    model = next((h for gs in dl.values() for g in gs for h in g.get("hooks", []) if _names(h, "pw1k.py")), None)
    if model is None:
        print("switched hook sets: not wired, the installed hook list has no pw1k.py entry to take the interpreter "
              "from (citation, common sense, paper writing)")
        return 0, 0
    margs = list(model.get("args") or [])
    lead = margs[:next((i for i, x in enumerate(margs) if re.split(r"[\\/]", str(x))[-1] == "pw1k.py"), 0)]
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


# dated backups of a user's file (settings.json.bak_<stamp> from merge_env, .bak-<stamp> and .bak-env-<stamp> from the
# framework installer, .bak_install_<stamp> from copy_tree): never counted as created, so uninstall never removes them
BACKUP_NAME = re.compile(r"\.bak[-_]")
# the runtimes' own settings files the install and the kits merge hooks into
HOOK_SETTINGS = {(".claude", "settings.json"), (".codex", "hooks.json"), (".gemini", "settings.json")}


def _names_folder(h, folder):
    """Whether a hook entry's command or arguments name a path inside `folder`, in either slash form."""
    f = os.path.normcase(os.path.normpath(folder)).replace("\\", "/").rstrip("/")
    text = " ".join(str(x) for x in [h.get("command", ""), h.get("commandWindows", "")] + list(h.get("args") or []))
    # a path passed hex-encoded (the Codex template's error-graph hook: bytes.fromhex('...'))
    for hx in re.findall(r"fromhex\(\s*['\"]([0-9a-fA-F]+)['\"]", text):
        try:
            text += " " + bytes.fromhex(hx).decode("utf-8", "replace")
        except ValueError:
            pass
    text = os.path.normcase(text).replace("\\\\", "/").replace("\\", "/")
    return re.search(re.escape(f) + r"(?=/|\"|'|\s|$)", text) is not None


def strip_hooks(sp, folder, apply_):
    """Take out of the settings file `sp` every hook entry that runs something inside the brain folder `folder`
    (those entries would run a deleted script, and exit 2 refuses every tool call and prompt), with a dated backup
    first. Groups and events left empty go too; everything else in the file stays. Returns the entries taken out."""
    try:
        cur = json.load(io.open(sp, encoding="utf-8-sig"))
    except (OSError, ValueError):
        return 0
    hooks = cur.get("hooks") if isinstance(cur, dict) else None
    if not isinstance(hooks, dict):
        return 0
    n = 0
    for ev in list(hooks):
        groups = hooks[ev] if isinstance(hooks[ev], list) else []
        for g in groups:
            keep = [h for h in g.get("hooks", []) if not (isinstance(h, dict) and _names_folder(h, folder))]
            n += len(g.get("hooks", [])) - len(keep)
            g["hooks"] = keep
        hooks[ev] = [g for g in groups if g.get("hooks")]
        if not hooks[ev]:
            del hooks[ev]
    if n and apply_:
        shutil.copy2(sp, sp + ".bak_uninstall_" + time.strftime("%Y%m%d_%H%M%S"))
        tmp = sp + ".tmp_uninstall"
        io.open(tmp, "w", encoding="utf-8", newline="\n").write(json.dumps(cur, indent=2) + "\n")
        os.replace(tmp, sp)
    return n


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
        if not SAFE.match(a[k]) or set(a[k]) == {"."}:
            raise SystemExit("%s %r: use letters, digits, '.', '_' or '-' only, and not '.' or '..'" % (k, a[k]))
    if a["system"] not in ("mac", "windows"):
        raise SystemExit("system must be mac or windows, not %r" % a["system"])
    for k in ("gh_owner", "upstream_owner", "projects_folder"):
        if a.get(k) and not SAFE.match(a[k]):
            raise SystemExit("%s %r: use letters, digits, '.', '_' or '-' only" % (k, a[k]))
    if "advisor_model" in a and not isinstance(a["advisor_model"], str):
        raise SystemExit("advisor_model must be a model name, or \"\" to leave the advisor unset")
    if "prompt_suggestions" in a and not isinstance(a["prompt_suggestions"], bool):
        raise SystemExit("prompt_suggestions must be true (leave them alone) or false (turn them off)")
    if (a.get("fix_reports") or "off") not in ("off", "ask", "auto", "collect"):
        raise SystemExit("fix_reports must be off, ask, auto or collect, not %r" % a["fix_reports"])
    if "jobs" in a:
        known = {j["id"] for j in jobs_manifest()}
        if not isinstance(a["jobs"], dict):
            raise SystemExit("jobs must map job names to \"on\" or \"off\" (installer/jobs.json lists them)")
        bad = sorted(k for k, v in a["jobs"].items() if k not in known or v not in ("on", "off", True, False))
        if bad:
            raise SystemExit("jobs: unknown job or a value other than \"on\"/\"off\": %s (installer/jobs.json lists "
                             "the jobs)" % ", ".join(bad))
    return a


def jobs_manifest():
    with io.open(JOBS_FILE, encoding="utf-8") as f:
        return json.load(f)["jobs"]


def job_on(a, job):
    """Whether the answers ask for the scheduled job `job` (a row of installer/jobs.json). A "jobs" map decides job by
    job ("on" or "off"; a job it leaves out takes its core default: the dream, the governor and the recall keeper on,
    the rest off). Without one, the older rule: "install_jobs": true asks for every job, otherwise none."""
    pick = a.get("jobs")
    if isinstance(pick, dict):
        v = pick.get(job["id"])
        return bool(job.get("core")) if v is None else v in (True, "on")
    return bool(a.get("install_jobs"))


def chosen_jobs(a, system, manifest=None):
    """(ids of the jobs asked for that run on `system`, their scheduler file names, the other jobs' file names)."""
    on, files, off = [], set(), set()
    for j in manifest if manifest is not None else jobs_manifest():
        if not j.get(system):
            continue
        if job_on(a, j):
            on.append(j["id"])
            files.update(j[system])
        else:
            off.update(j[system])
    return on, files, off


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
        # the folder under home that holds the user's research projects (the contract route's research section)
        "{{PROJECTS_DIR}}": a.get("projects_folder") or "projects",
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


NOT_INSTALLED = ("filmbrain",)   # folders of brain/framework that stay in the package only


def copy_tree(dest, tok, apply_, existed=None):
    """brain/ -> dest with the package tokens expanded. Returns the files written (or that would be). A file already
    in dest (a folder left by an uninstall, or a brain this installer did not make) is added to `existed`, and when
    its content differs from the package's a dated backup of it is kept first (<file>.bak_install_<stamp>)."""
    out = []
    stamp = time.strftime("%Y%m%d_%H%M%S")
    for root, dirs, files in os.walk(SRC):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git")]
        if os.path.normpath(root) == os.path.normpath(os.path.join(SRC, "framework")):
            # the film brain is a standalone example in the package, not part of an install (the creator's answer, 13 Dec 2026)
            dirs[:] = [d for d in dirs if d not in NOT_INSTALLED]
        for fn in files:
            s = os.path.join(root, fn)
            d = os.path.join(dest, os.path.relpath(s, SRC))
            out.append(d)
            if not apply_:
                continue
            os.makedirs(os.path.dirname(d), exist_ok=True)
            old = None
            if os.path.isfile(d):
                if existed is not None:
                    existed.add(d)
                old = open(d, "rb").read()
            if os.path.splitext(fn)[1].lower() in BINARY_EXT:
                new = open(s, "rb").read()
            else:
                try:
                    text = io.open(s, encoding="utf-8").read()
                    rel = os.path.relpath(s, SRC).replace(os.sep, "/")
                    # framework/ keeps the framework installer's tokens: that installer expands them in what it
                    # copies, and its own source names them (install.py's token table)
                    use = ({k: v for k, v in tok.items() if k not in FRAMEWORK_TOKENS}
                           if rel.startswith("framework/") else tok)
                    new = expand(text, use).encode("utf-8")
                except UnicodeDecodeError:
                    new = open(s, "rb").read()
            if old is not None and old != new:
                shutil.copy2(d, d + ".bak_install_" + stamp)
            with open(d, "wb") as f:
                f.write(new)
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


# Claude Code's own folders under ~/.claude: a file that appears there while the install runs (a live session's
# transcript, todos, shell snapshots) is Claude Code's, not the install's
CLAUDE_CODE_OWN = {"projects", "todos", "shell-snapshots", "file-history", "statsig", "debug", "ide", "session-env",
                   "plans", "tasks", "telemetry", "paste-cache", "cache", "history.jsonl"}


def owned_by_install(p, dest, home):
    """Whether a file that appeared during the install is the install's to remove again."""
    if os.path.normcase(p).startswith(os.path.normcase(dest + os.sep)):
        return True
    if BACKUP_NAME.search(os.path.basename(p)):
        return False        # a dated backup of the user's own file
    rel = os.path.relpath(p, os.path.join(home, ".claude"))
    return rel.startswith("..") or rel.split(os.sep)[0] not in CLAUDE_CODE_OWN


def write_record(dest, home, copied, existed, before, watch, jobs, partial=False):
    """install_record.json: the files the install made (removed again by uninstall while unchanged) and the files
    that were there before (never removed). Written once right after the copy, so a failure later still leaves a
    record uninstall can use, and again at the end."""
    after = snapshot(watch) if before is not None else {}
    new = {p for p in after if p not in before} if before is not None else set()
    created = sorted(p for p in set(copied) | new if p not in existed and owned_by_install(p, dest, home))
    changed = sorted({p for p, v in after.items() if before and p in before and before[p] != v} | set(existed))
    record = {"installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "package": PKG, "brain_folder": dest, "home": home,
              "files": {p: sha(p) for p in created if os.path.isfile(p)}, "changed_not_owned": changed, "jobs": jobs}
    if partial:
        record["partial"] = True
    io.open(os.path.join(dest, "install_record.json"), "w", encoding="utf-8").write(json.dumps(record, indent=1))
    return record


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
    # every file already in the brain folder before the install is the user's: kept out of the record (uninstall
    # leaves it), and backed up first when the install writes over it with other content
    pre_install = set(snapshot([dest])) if apply_ else set()
    stamp = time.strftime("%Y%m%d_%H%M%S")

    def keep_users(path, new):
        if path in pre_install and os.path.isfile(path) and open(path, "rb").read() != new:
            shutil.copy2(path, path + ".bak_install_" + stamp)

    existed = set()
    copied = copy_tree(dest, tok, apply_, existed)
    print("package files %s: %d" % ("copied" if apply_ else "to copy", len(copied)))
    if existed:
        print("%d of them were already in %s: those that differed were backed up (.bak_install_<time>), and "
              "uninstall leaves all of them" % (len(existed), dest))
    watch = [dest, os.path.join(home, ".claude"), os.path.join(home, ".codex"), os.path.join(home, "CrashGuard")]
    jobs = {"launchd_loaded": [], "tasks_registered": []}
    if apply_:
        write_record(dest, home, copied, existed, None, watch, jobs, partial=True)
    # The math library ships once, in src/ (docs/INVENTORY.md section 5: framework/mathbrain is a duplicate). The
    # framework installer and the scripts look for it at framework/mathbrain/src, so it is placed there too.
    mb_src = os.path.join(dest, "framework", "mathbrain", "src", "math_brain")
    if apply_ and not os.path.isdir(mb_src) and os.path.isdir(os.path.join(dest, "src", "math_brain")):
        shutil.copytree(os.path.join(dest, "src", "math_brain"), mb_src,
                        ignore=shutil.ignore_patterns("__pycache__"))
        copied += [os.path.join(r, f) for r, _, fs in os.walk(mb_src) for f in fs]
    # the integrator reads the bundle spec from the inbox (tools/integrate_drafts.py SPEC_PATH); the package ships it
    # as brain-data/bundle_spec.md (BUNDLE_SPEC.md once the sync keeps the source's case), and brain-data/readme.md
    # asks for this copy
    spec_src = next((p for p in (os.path.join(dest, "brain-data", n) for n in ("BUNDLE_SPEC.md", "bundle_spec.md"))
                     if os.path.isfile(p)), None)
    spec_dst = os.path.join(dest, "brain-data", "inbox", "BUNDLE_SPEC.md")
    if apply_ and spec_src and not os.path.exists(spec_dst):
        os.makedirs(os.path.dirname(spec_dst), exist_ok=True)
        shutil.copy2(spec_src, spec_dst)
        copied.append(spec_dst)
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
        if apply_:
            write_record(dest, home, copied, existed, before, watch, jobs, partial=True)
        raise SystemExit("the framework installer failed (exit %d); what was written is in %s, and "
                         "install.py --uninstall %s --apply removes it" % (r.returncode, os.path.join(
                             dest, "install_record.json"), dest))
    if not apply_:
        on, _, _ = chosen_jobs(a, a["system"])
        print("scheduled jobs that would be on: %s" % (", ".join(on) or "none"))
        print("fix reports: %s" % (a.get("fix_reports") or "off"))
        print("\ndry run: nothing written")
        return 0
    wire_switched_hooks(dest)
    made = package_on_flags(dest)
    print("hook switches the package turns on: %d made (%s)" % (len(made), ", ".join(PACKAGE_ON_FLAGS)))
    # scheduled jobs: the ones the answers ask for (chosen_jobs, installer/jobs.json) are written where the scheduler
    # reads them; every other job's file is written, expanded, into <brain folder>/local/scheduler/off, where nothing
    # runs it and from where it can be turned on later (the doctor says how)
    manifest = jobs_manifest()
    job_ids, job_files, _ = chosen_jobs(a, a["system"], manifest)
    jobs["written"] = job_ids
    off_dir = os.path.join(dest, "local", "scheduler", "off")
    listed = {f for j in manifest for s in ("mac", "windows") for f in j.get(s, [])}

    def write_off(fn, body, enc="utf-8", newline=None):
        os.makedirs(off_dir, exist_ok=True)
        io.open(os.path.join(off_dir, fn), "w", encoding=enc, newline=newline).write(body)
        copied.append(os.path.join(off_dir, fn))
    # scheduled jobs (Mac): the package's launchd plists, expanded, into ~/Library/LaunchAgents. Loaded only when the
    # answers say so and this is the real home: a scratch install must never load jobs whose labels the user's
    # live brain may already use.
    if a["system"] == "mac":
        agents = os.path.join(home, "Library", "LaunchAgents")
        # launchd is one per user, outside any folder: a sandbox install (installer/sandbox.py) never loads a job
        load_here = bool(a.get("load_jobs")) and home == os.path.expanduser("~") and not os.environ.get("BFA_SANDBOX")
        jobs_dir = os.path.join(PKG, "installer", "schedulers", "launchd")
        for fn in sorted(os.listdir(jobs_dir)):
            if not fn.endswith(".plist"):
                continue
            if fn not in listed:
                print("job %s: not in installer/jobs.json, so written to %s and not scheduled" % (fn, off_dir))
            text = expand(io.open(os.path.join(jobs_dir, fn), encoding="utf-8").read(), tok)
            # launchd opens the log files before the job runs and does not make their folder: a job whose log folder
            # is missing never starts (made for a job left off too, so copying it in later is enough)
            try:
                spec = plistlib.loads(text.encode("utf-8"))
            except Exception:
                spec = {}
            for k in ("StandardOutPath", "StandardErrorPath"):
                if spec.get(k):
                    os.makedirs(os.path.dirname(spec[k]), exist_ok=True)
            if fn not in job_files:
                write_off(fn, text)
                continue
            os.makedirs(agents, exist_ok=True)
            d = os.path.join(agents, fn)
            if os.path.exists(d):
                print("job %s: already in LaunchAgents, left as it is" % fn)
                continue
            io.open(d, "w", encoding="utf-8").write(text)
            copied.append(d)
            if load_here:
                rb = subprocess.run(["launchctl", "bootstrap", "gui/%d" % os.getuid(), d], capture_output=True,
                                    text=True)
                if rb.returncode:
                    print("job %s: not loaded (launchctl exit %d): %s" % (fn, rb.returncode,
                                                                          (rb.stderr or rb.stdout).strip()))
                else:
                    jobs["launchd_loaded"].append(d)
        if job_files:
            print("launchd jobs written: %s" % ("loaded %d" % len(jobs["launchd_loaded"])
                                                if load_here
                                                else "not loaded"))
    off_ids = [j["id"] for j in manifest if j.get(a["system"]) and j["id"] not in job_ids]
    if job_ids:
        print("scheduled jobs on: %s" % ", ".join(job_ids))
    else:
        print("scheduled jobs: none written (the answers ask for none), so the dream, the compute governor and the "
              "recall keeper do not run on a schedule")
    if off_ids:
        print("scheduled jobs off: %s; their files are in %s, and brain.py doctor says how to turn one on"
              % (", ".join(off_ids), off_dir))
    # the shipped DREAM_STEPS_OFF.txt hands the math transport to its launchd job (local.brain.mathtransport); with
    # that job not written, the dream does the transport again
    steps_off = os.path.join(dest, "local", "runtime", "dreaming", "DREAM_STEPS_OFF.txt")
    if a["system"] == "mac" and "math_transport" not in job_ids and os.path.isfile(steps_off):
        lines = io.open(steps_off, encoding="utf-8").read().splitlines(True)
        kept = [l for l in lines if not l.startswith("math transport |")]
        if len(kept) != len(lines):
            io.open(steps_off, "w", encoding="utf-8").write("".join(kept))
            print("dream steps: the math transport goes back to the dream (its launchd job is off)")
    # scheduled jobs (Windows): the package's Task Scheduler XML and its hidden launchers, expanded, into
    # <brain folder>/local/scheduler (run_graph.vbs beside run_graph.py). Registered (task_name: the creator's task
    # names, the package's own under \Brain\) only when the answers say so and this is the real home, for the same
    # reason as on the Mac. A task already registered under the name is left as it is.
    if a["system"] == "windows":
        sched = os.path.join(dest, "local", "scheduler")
        jobs_dir = os.path.join(PKG, "installer", "schedulers", "windows")
        os.makedirs(sched, exist_ok=True)
        register = (bool(a.get("load_jobs")) and os.name == "nt" and not os.environ.get("BFA_SANDBOX")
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
            if fn.endswith(".xml") and fn not in listed:
                print("task %s: not in installer/jobs.json, so written to %s and not registered" % (fn, off_dir))
            if fn.endswith(".xml") and fn not in job_files:
                write_off(fn, expand(src_text, xml_tok).replace('encoding="UTF-8"', 'encoding="UTF-16"', 1),
                          "utf-16", "\r\n")
                continue
            if fn.endswith(".vbs"):
                os.makedirs(os.path.dirname(d), exist_ok=True)
                # wscript reads a script in the ANSI code page unless it starts with a UTF-16 byte order mark: a
                # Python path under a non-ASCII user name must be written in that code page, or as UTF-16 when the
                # code page cannot hold it
                vt, enc = expand(src_text, vbs_tok), "utf-8"
                if os.name == "nt":
                    try:
                        vt.encode("mbcs")
                        enc = "mbcs"
                    except UnicodeEncodeError:
                        enc = "utf-16"
                io.open(d, "w", encoding=enc, newline="\r\n").write(vt)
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
                jobs["tasks_registered"].append(tn)
                retire_old_task(name, tn, dest)
        if tasks:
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
    # the advisor and prompt suggestions, the same way: "advisor_model": "" leaves the advisor unset (another name
    # sets that model), "prompt_suggestions": true leaves suggestions alone
    if a.get("advisor_model", ADVISOR_MODEL):
        top["advisorModel"] = a.get("advisor_model", ADVISOR_MODEL)
    if not a.get("prompt_suggestions", False):
        top["promptSuggestionEnabled"] = False
    if not (merge and merge_env(sp, env, top) is not None):
        ep = os.path.join(dest, "settings_env.generated.json")
        body = json.dumps(dict({"env": env}, **top), indent=2) + "\n"
        keep_users(ep, body.encode("utf-8"))
        io.open(ep, "w", encoding="utf-8", newline="").write(body)
        copied.append(ep)
        print("settings environment written beside the brain: %s" % ep)
    try:
        cur = json.load(io.open(sp, encoding="utf-8-sig"))
    except (OSError, ValueError):
        cur = None
    cur = cur if isinstance(cur, dict) else {}
    if cur.get("autoCompactWindow") is None and want:
        print("automatic compaction: not set up. Add \"autoCompactWindow\": %s at the top level of %s, or every "
              "session opens with a setup warning (framework/hooks/README.md)" % (json.dumps(want), sp))
    for k in ("advisorModel", "promptSuggestionEnabled"):
        if k not in top:
            continue
        if k not in cur:
            print("%s: not set up. Add \"%s\": %s at the top level of %s (%s)" % (
                RECOMMENDED_NAME[k], k, json.dumps(top[k]), sp, RECOMMENDED_WHY[k]))
        elif cur[k] != top[k]:
            print("%s: yours is \"%s\": %s, kept; the package suggests %s (%s)" % (
                RECOMMENDED_NAME[k], k, json.dumps(cur[k]), json.dumps(top[k]), RECOMMENDED_WHY[k]))
    # the three-hourly recall refresh for either system (the Mac also has embedding_refresh_job.sh)
    jr = os.path.join(dest, "brain-data", "tools", "embedding_refresh_job.py")
    os.makedirs(os.path.dirname(jr), exist_ok=True)
    keep_users(jr, open(os.path.join(PKG, "installer", "jobs", "embedding_refresh_job.py"), "rb").read())
    shutil.copy2(os.path.join(PKG, "installer", "jobs", "embedding_refresh_job.py"), jr)
    copied.append(jr)
    # the fundamental hook: the user's own text (INSTALL.md step 5); an empty string: no line. Absent from the
    # answers: the package's example (templates/fundamental_hook.example.md), not the line written into the hook
    # itself, which is the maker's own; a fundamental_hook.md already in the folder is kept then
    fh = os.path.join(dest, "fundamental_hook.md")
    hook_text = a.get("fundamental_hook")
    if hook_text is None and not os.path.exists(fh):
        try:
            hook_text = io.open(os.path.join(PKG, "templates", "fundamental_hook.example.md"), encoding="utf-8").read()
        except OSError:
            hook_text = None
    if hook_text is not None:
        body = hook_text.strip() + "\n"
        keep_users(fh, body.encode("utf-8"))
        io.open(fh, "w", encoding="utf-8", newline="").write(body)
        copied.append(fh)
    # the switch table and the feature command go into the brain folder; the answers' feature choices are applied
    for name, src in (("features.json", os.path.join(PKG, "features.json")),
                      ("jobs.json", JOBS_FILE),
                      ("brain.py", os.path.join(PKG, "installer", "brain.py"))):
        keep_users(os.path.join(dest, name), open(src, "rb").read())
        shutil.copy2(src, os.path.join(dest, name))
        copied.append(os.path.join(dest, name))
    # a feature the answers leave out takes its row's "default" when it has one (the GPU refusal ships off)
    feats, shipped = {}, {}
    for row in json.load(io.open(os.path.join(PKG, "features.json"), encoding="utf-8"))["features"]:
        shipped[row["id"]] = row.get("state")
        if row.get("default") in ("on", "off"):
            feats[row["id"]] = row["default"]
    feats.update(a.get("features") or {})
    not_applied = []
    for fid, val in sorted(feats.items()):
        r2 = subprocess.run([sys.executable, os.path.join(dest, "brain.py"), "feature", val, fid],
                            capture_output=True, text=True)
        out = (r2.stdout or r2.stderr).strip()
        print(out)
        # an answer that asks for the state the feature ships in needs no switch
        if fid in (a.get("features") or {}) and "no switch this tool can flip" in out and val != shipped.get(fid):
            not_applied.append("%s %s" % (fid, val))
    # fix reports (INSTALL.md, "Fix reports"): the user's choice, off when the answers have none, and the GitHub
    # repository this package was cloned from, written to <brain folder>/local/fix_reports/config.json
    r4 = subprocess.run([sys.executable, os.path.join(dest, "brain.py"), "fix-reports", a.get("fix_reports") or "off",
                         "--from-install"], capture_output=True, text=True)
    print((r4.stdout or r4.stderr).strip())
    # created: removed again by uninstall when unchanged. changed: files that were there before (a merged
    # settings.json); uninstall never removes them, the framework installer kept a dated backup of each.
    io.open(os.path.join(dest, "answers.json"), "w", encoding="utf-8").write(json.dumps(a, indent=1))
    existed |= set(copied) & pre_install
    record = write_record(dest, home, copied, existed, before, watch, jobs)
    print("install record: %d files" % len(record["files"]))
    if not_applied:
        # an answer the switch tool cannot apply must not pass for applied (features.json says how each is set)
        print("\nNOT APPLIED: %d of your answers have no switch this installer can set; set each by hand as its "
              "features.json row says (switch, off), or brain.py doctor lists them again:\n  %s"
              % (len(not_applied), "\n  ".join(not_applied)))
    return 0


def launchd_job_path(label, run=subprocess.run):
    """The plist path launchd loaded the job `label` from, or None when it is not loaded (launchctl print, read
    only)."""
    try:
        r = run(["launchctl", "print", "gui/%d/%s" % (getattr(os, "getuid", lambda: 0)(), label)], capture_output=True,
                text=True)
    except OSError:         # no launchctl (not a Mac)
        return None
    if r.returncode:
        return None
    m = re.search(r"^\s*path = (.+)$", r.stdout or "", re.M)
    return m.group(1).strip() if m else None


def job_names(rec):
    """Every launchd label and Task Scheduler name this brain's jobs may run under: the package's job files
    (installer/jobs.json and the scheduler folders), the names earlier installs used (REPLACED_TASKS), the kits' jobs
    (kits/*/kit.json) and the jobs the record lists. A job turned on after the install, or a kit's job registered by
    hand, is not in the record. Returns (labels, task names)."""
    import glob
    labels, tasks = set(), set()
    try:
        for j in jobs_manifest():
            labels |= {f[:-len(".plist")] for f in j.get("mac", []) if f.endswith(".plist")}
            tasks |= {task_name(f[:-len(".xml")]) for f in j.get("windows", []) if f.endswith(".xml")}
    except (OSError, ValueError, KeyError):
        pass
    sched = os.path.join(PKG, "installer", "schedulers")
    for sub, ext in (("launchd", ".plist"), ("windows", ".xml")):
        try:
            names = [f[:-len(ext)] for f in os.listdir(os.path.join(sched, sub)) if f.endswith(ext)]
        except OSError:
            names = []
        if sub == "launchd":
            labels.update(names)
        else:
            tasks.update(task_name(n) for n in names)
    tasks.update(REPLACED_TASKS.values())
    for kj in glob.glob(os.path.join(PKG, "kits", "*", "kit.json")):
        try:
            jobs = json.load(io.open(kj, encoding="utf-8")).get("jobs") or {}
        except (OSError, ValueError, AttributeError):
            continue
        mac, win = jobs.get("mac") or {}, jobs.get("windows") or {}
        if str(mac.get("to", "")).endswith(".plist"):
            labels.add(re.split(r"[\\/]", mac["to"])[-1][:-len(".plist")])
        if win.get("task"):
            tasks.add(win["task"])
    jobs = rec.get("jobs") or {}
    labels.update(os.path.basename(d)[:-len(".plist")] for d in jobs.get("launchd_loaded", []))
    labels.update(os.path.basename(p)[:-len(".plist")] for p in rec.get("files") or {} if p.endswith(".plist"))
    tasks.update(jobs.get("tasks_registered", []))
    return sorted(labels), sorted(tasks)


def wide_folder(folder, home=None):
    """Why `folder` is too wide for the uninstall to stop jobs and processes by it (a root, the home folder or a
    folder that holds it: everything run from under home would match), or None."""
    n = os.path.normcase(os.path.realpath(os.path.expanduser(folder)))
    if os.path.dirname(n) == n:
        return "it is a root"
    for h in {home or "", os.path.expanduser("~")}:
        if h:
            hn = os.path.normcase(os.path.realpath(os.path.expanduser(h)))
            if hn == n or hn.startswith(n.rstrip(os.sep) + os.sep):
                return "it is the home folder or holds it"
    return None


def _inside(path, folder):
    f = os.path.normcase(os.path.normpath(folder))
    return os.path.normcase(os.path.normpath(path)).startswith(f + os.sep)


def stop_jobs(rec, apply_, run=subprocess.run, system=None, home=None):
    """Unload the launchd jobs and end and remove the scheduled tasks of this brain, so nothing keeps running files
    the uninstall deletes, and a later install can use the names. Every name the package or a kit may have used is
    looked up (job_names), not only those the record lists. The names are global and another brain may own one, so a
    launchd job is booted out only while launchd loaded it from a plist inside the brain folder or one the record
    lists, and a task only while it runs from this brain folder. A running task is ended first (schtasks /end):
    deleting a task does not stop it. Returns the lines printed."""
    system = system or ("windows" if os.name == "nt" else "mac")
    brain = rec["brain_folder"]
    why = wide_folder(brain, home or rec.get("home"))
    if why:
        out = ["jobs: none stopped, the brain folder %s is too wide to tell this brain's jobs by (%s)" % (brain, why)]
        print(out[0])
        return out
    labels, tasks = job_names(rec)
    jobs, out = rec.get("jobs") or {}, []
    if system == "mac":
        recorded = {os.path.normpath(p) for p in list(jobs.get("launchd_loaded", [])) + list(rec.get("files") or {})
                    if p.endswith(".plist")}
        for label in labels:
            loaded = launchd_job_path(label, run)
            if loaded is None:
                continue
            if os.path.normpath(loaded) not in recorded and not _inside(loaded, brain):
                out.append("job %s: left loaded, it runs from %s, not a plist of this install (unload it by hand if "
                           "it is this brain's)" % (label, loaded))
                continue
            if apply_:
                r = run(["launchctl", "bootout", "gui/%d/%s" % (getattr(os, "getuid", lambda: 0)(), label)],
                        capture_output=True, text=True)
                out.append("job %s: %s" % (label, "unloaded" if r.returncode == 0 else "not unloaded: " +
                                           ((r.stderr or r.stdout) or "").strip()))
            else:
                out.append("job %s: would be unloaded" % label)
    else:
        for tn in tasks:
            ours = task_runs_from(tn, brain, run)
            if not ours:
                if ours is False:
                    out.append("task %s: left as it is, it does not run from %s" % (tn, brain))
                continue
            if apply_:
                # /end fails when the task is not running, which is fine: the delete below is what counts
                run(["schtasks", "/end", "/tn", tn], capture_output=True, text=True, stdin=subprocess.DEVNULL)
                r = run(["schtasks", "/delete", "/tn", tn, "/f"], capture_output=True, text=True,
                        stdin=subprocess.DEVNULL)
                out.append("task %s: %s" % (tn, "ended and removed" if r.returncode == 0 else "not removed: " +
                                            ((r.stderr or r.stdout) or "").strip()))
            else:
                out.append("task %s: would be ended and removed" % tn)
    for ln in out:
        print(ln)
    return out


# no console window for the helper programs the uninstall starts on Windows (subprocess.CREATE_NO_WINDOW)
NO_WINDOW = 0x08000000
SCRIPT_EXT = (".py", ".pyw", ".sh", ".bash", ".zsh", ".ps1", ".vbs", ".js")
INTERPRETER = re.compile(r"^(python[0-9.]*w?|py|pyw|bash|sh|zsh|dash|ksh|fish|powershell|pwsh|wscript|cscript|node|"
                         r"perl|ruby|osascript)(\.exe)?$")
# a shell or interpreter given a command string, not a script: what follows only mentions paths
INLINE_FLAGS = {"-c", "-command", "/c", "/k", "-encodedcommand"}


def list_processes(run=subprocess.run, win=None):
    """[(pid, parent pid, command line)] of every process this user can see: ps on a Mac or Linux, Win32_Process
    through PowerShell on Windows (no console window)."""
    win = os.name == "nt" if win is None else win
    out = []
    if win:
        try:
            r = run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                     "[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-CimInstance Win32_Process | "
                     "Select-Object ProcessId,ParentProcessId,CommandLine | ConvertTo-Json -Compress"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                    creationflags=NO_WINDOW, timeout=120)
            # Windows PowerShell may start UTF-8 output with a byte-order mark, which json refuses
            rows = json.loads((r.stdout or "").lstrip("﻿") or "[]")
        except (ValueError, OSError, subprocess.TimeoutExpired):
            rows = []
        for d in [rows] if isinstance(rows, dict) else rows or []:
            try:
                out.append((int(d.get("ProcessId")), int(d.get("ParentProcessId") or 0), d.get("CommandLine") or ""))
            except (TypeError, ValueError, AttributeError):
                pass
        return out
    r = run(["ps", "-axww", "-o", "pid=,ppid=,command="], capture_output=True, text=True, errors="replace")
    for ln in (r.stdout or "").splitlines():
        parts = ln.split(None, 2)
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            out.append((int(parts[0]), int(parts[1]), parts[2] if len(parts) > 2 else ""))
    return out


def runs_from(cmdline, folders, win=None):
    """Whether a process's command line runs a program or a script inside one of `folders`: its program word lies in
    the folder, or it is an interpreter (python, a shell, powershell, wscript) whose first script argument does. A
    shell given a command string (-c, -Command) only mentions what is in it and does not count; neither does an
    editor or a viewer of a file in the folder. Case and slashes are ignored, and the folder must be followed by a
    separator (b1 is not b10)."""
    import shlex
    win = os.name == "nt" if win is None else win
    t = (cmdline or "").replace("\\", "/").lower()
    hold = "\0brain\0"
    for f in folders:
        f = f.replace("\\", "/").rstrip("/").lower()
        if f:
            t = t.replace(f + "/", hold + "/")      # a folder with a space in it stays one word below
    try:
        words = shlex.split(t, posix=False) if win else t.split()
    except ValueError:
        words = t.split()
    words = [w.strip("\"'") for w in words]
    if not words:
        return False

    def under(w):
        return w.startswith(hold + "/")
    if under(words[0]):
        return True
    prog = INTERPRETER.match(words[0].rsplit("/", 1)[-1])
    if not prog:
        return False
    # bash -lc, sh -ec, python -Bc: a cluster of short flags with c in it takes a command string too (not PowerShell,
    # whose flags are whole words: -ExecutionPolicy is no -c)
    cluster = re.compile(r"^-[a-z]*c[a-z]*$") if prog.group(1) not in (
        "powershell", "pwsh", "wscript", "cscript") else None
    for w in words[1:]:
        if w in INLINE_FLAGS or (cluster and cluster.match(w)):
            return False
        if w.endswith(SCRIPT_EXT):
            return under(w)
    return False


def stop_processes(folder, apply_, run=subprocess.run, procs=None, kill=None, win=None, wait_s=5.0, home=None):
    """Stop every process that runs a program or script inside the brain folder (runs_from): the recall servers, the
    spread server, a task's pythonw that outlived its task. Never this process or one of its ancestors (the shell or
    session that started the uninstall). SIGTERM on a Mac or Linux; taskkill /t /f on Windows, with no console window.
    Without apply_ it only says what it would stop. procs, when given, is called for the process list. Returns the
    lines printed."""
    win = os.name == "nt" if win is None else win
    out = []
    norm = os.path.normpath(folder or ".")
    if not folder or not os.path.isabs(folder) or os.path.dirname(norm) == norm:
        out.append("processes: not looked for, the brain folder %r is not a full path below a root" % folder)
        print(out[0])
        return out
    why = wide_folder(folder, home)
    if why:
        out.append("processes: none stopped, the brain folder %s is too wide to tell this brain's processes by (%s)"
                   % (folder, why))
        print(out[0])
        return out
    folders = {folder, os.path.realpath(folder)}
    lister = procs or (lambda: list_processes(run, win))
    rows = lister()
    if not rows:        # never empty when it works: this process is in it
        out.append("processes: the process list came back empty, so none was stopped; stop any left from %s by hand"
                   % folder)
    parent = {pid: ppid for pid, ppid, _ in rows}
    spare, p = set(), os.getpid()
    while p and p not in spare:         # the seen-set guards against a stale parent id that points back
        spare.add(p)
        p = parent.get(p)
    hits = [(pid, cmd) for pid, _, cmd in rows if pid not in spare and runs_from(cmd, folders, win)]

    def short(cmd):     # the end of a long command line names the script
        return cmd if len(cmd) <= 160 else "..." + cmd[-157:]
    for pid, cmd in hits:
        if not apply_:
            out.append("process %d: would be stopped (%s)" % (pid, short(cmd)))
            continue
        try:
            if kill is not None:
                kill(pid)
            elif win:
                run(["taskkill", "/pid", str(pid), "/t", "/f"], capture_output=True, text=True,
                    stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
            else:
                import signal
                os.kill(pid, signal.SIGTERM)
            out.append("process %d: stopped (%s)" % (pid, short(cmd)))
        except OSError as e:
            out.append("process %d: not stopped: %s (%s)" % (pid, e, short(cmd)))
    if apply_ and hits:
        # a moment for them to exit, so the files they hold open can be removed (Windows)
        want, deadline = {pid for pid, _ in hits}, time.time() + wait_s
        left = want
        while left and time.time() < deadline:
            time.sleep(0.5)
            left = want & {pid for pid, _, cmd in lister() if runs_from(cmd, folders, win)}
        for pid in sorted(left):
            out.append("process %d: still running" % pid)
    for ln in out:
        print(ln)
    return out


def remove_empty_parents(paths, roots):
    """Remove the folders the removed files `paths` left empty, up to (not including) whichever of `roots` holds them:
    a kit's skill folder under ~/.claude/skills, a command folder under ~/.claude/commands, an agent under
    ~/.claude/agents. Returns the folders
    removed."""
    gone = []
    for p in paths:
        root = next((r for r in roots if _inside(p, r)), None)
        d = os.path.dirname(p)
        while root and _inside(d, root) and os.path.isdir(d) and not os.listdir(d):
            os.rmdir(d)
            gone.append(d)
            d = os.path.dirname(d)
    return gone


def uninstall(folder, apply_, run=subprocess.run, procs=None, kill=None):
    rec_path = os.path.join(os.path.abspath(os.path.expanduser(folder)), "install_record.json")
    rec = json.load(io.open(rec_path, encoding="utf-8"))
    dest = rec["brain_folder"]
    gone, kept = [], []
    for p, h in rec["files"].items():
        if not os.path.isfile(p):
            continue
        # a dated backup of the user's settings, which records written before this rule listed as created
        if not os.path.normcase(p).startswith(os.path.normcase(dest + os.sep)) and BACKUP_NAME.search(
                os.path.basename(p)):
            continue
        (gone if sha(p) == h else kept).append(p)
    print("%s %d files; %d changed since install stay" % ("removing" if apply_ else "would remove", len(gone),
                                                           len(kept)))
    # the jobs first, so none starts a server again, then every process still running from the brain folder
    stop_jobs(rec, apply_, run, home=rec.get("home"))
    stop_processes(dest, apply_, run, procs=procs, kill=kill, home=rec.get("home"))
    # the hooks the install (and the kits) merged into the runtimes' settings files run scripts in this folder; a
    # settings file that stays must lose them, or every tool call and prompt runs a deleted script
    gone_set = set(gone)
    for p in sorted(set(rec["files"]) | set(rec.get("changed_not_owned", []))):
        if (os.path.basename(os.path.dirname(p)), os.path.basename(p)) in HOOK_SETTINGS and os.path.isfile(p) \
                and p not in gone_set:
            n = strip_hooks(p, dest, apply_)
            if n:
                print("%s: %d hook entries that run from %s %s (a dated backup kept)" % (
                    p, n, dest, "taken out" if apply_ else "would be taken out"))
    if apply_:
        failed = []
        for p in gone:
            try:
                os.remove(p)
            except OSError as e:
                failed.append("%s (%s)" % (p, e))
        claude = os.path.join(rec.get("home") or os.path.expanduser("~"), ".claude")
        for d in remove_empty_parents(gone, [os.path.join(claude, d) for d in ("skills", "commands", "agents")]):
            print("removed the empty folder %s" % d)
        if failed:
            # the record stays, so running the uninstall again finishes the job
            print("%d files could not be removed (still in use?); the record stays, run the uninstall again:\n  %s"
                  % (len(failed), "\n  ".join(failed[:20])))
            return 1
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
