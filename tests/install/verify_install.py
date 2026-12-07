"""Check an installed brain on the machine it was installed on (Mac or Windows).

    python3 tests/install/verify_install.py [--brain <brain folder>] [--live-claude] [--read-only] [--confined]

run_install_test.py checks the package in a throwaway home; this checks one real install, the way a session will use
it. Every hook command wired into Claude Code is run on a realistic payload for its event, as Claude Code runs it, and
each hook behind the dispatcher is named when it fails. Then the scheduled jobs, the memory and recall, the agent mesh,
the task checklist, the built-in self-tests and an uninstall dry run. --live-claude also starts a real headless
session (`claude -p`, one short prompt) and checks that the hooks fired in it.

What it writes: one test memory (removed again), a mesh session and a checklist entry named "install check", the hook
logs and judgments a real prompt would leave, and the report in <brain>/local/install_check/<time>/. --read-only skips
everything that writes into the brain. --confined is for a sandbox install (installer/sandbox.py): it also requires
that no scheduled job is loaded and that a live session sees no CLAUDE.md from outside the sandbox home.

Exit code 0 when nothing failed. The report (report.md, results.json) is the thing to send back.
"""
import argparse
import glob
import io
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import time
import uuid

PKG = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INSTALL = os.path.join(PKG, "installer", "install.py")
WIN = os.name == "nt"
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RESULTS = []
SLOW_S = 60.0


def rec(section, name, status, detail=""):
    """One result row: PASS, FAIL, WARN, SKIP or INFO."""
    RESULTS.append({"section": section, "check": name, "status": status, "detail": str(detail)[:1500]})
    mark = {"PASS": "ok  ", "FAIL": "FAIL", "WARN": "warn", "SKIP": "skip", "INFO": "info"}[status]
    print("  %s %s%s" % (mark, name, (": " + str(detail).splitlines()[0][:200]) if detail else ""), flush=True)


def run(cmd, env, cwd=None, timeout=300, stdin=None, shell=False):
    t0 = time.time()
    try:
        r = subprocess.run(cmd, env=env, cwd=cwd, input=stdin, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, shell=shell,
                           stdin=None if stdin is not None else subprocess.DEVNULL)
        return r.returncode, r.stdout, r.stderr, time.time() - t0
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return None, out, "timed out after %ds" % timeout, time.time() - t0
    except OSError as e:
        return 127, "", str(e), time.time() - t0


def tail(s, n=6):
    return "\n".join((s or "").strip().splitlines()[-n:])


# ---------------------------------------------------------------- where things are

def find_brain(home):
    hits = sorted(glob.glob(os.path.join(home, "*", "*", "install_record.json")))
    if len(hits) == 1:
        return os.path.dirname(hits[0])
    if not hits:
        sys.exit("no installed brain found under %s (no <folder>/<name>/install_record.json); pass --brain" % home)
    sys.exit("several brains under %s; pass --brain one of:\n  %s" % (home, "\n  ".join(os.path.dirname(h) for h in hits)))


def claude_dir(home):
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude")


def load_install_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("bfa_install", INSTALL)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def slashed(s):
    """A path or a command in one slash form (and, on Windows, one case), for finding the brain folder in it: the
    hook commands name it with forward slashes, the folder itself has backslashes on Windows."""
    s = (s or "").replace("\\\\", "\\").replace("\\", "/")
    return s.lower() if WIN else s


def git_bash(env=None, which=shutil.which, isfile=os.path.isfile):
    """The shell Claude Code runs hook commands with on Windows: Git Bash, from CLAUDE_CODE_GIT_BASH_PATH, else beside
    the git on PATH (git.exe sits in Git\\cmd or Git\\mingw64\\bin; bash.exe in Git\\bin or Git\\usr\\bin). Never a
    bare `bash`, which may be WSL's. None when there is none."""
    env = os.environ if env is None else env
    p = env.get("CLAUDE_CODE_GIT_BASH_PATH")
    if p and isfile(p):
        return p
    g = which("git", path=env.get("PATH"))
    if not g:
        return None
    d = os.path.dirname(os.path.realpath(g))
    for up in ((os.pardir,), (os.pardir, os.pardir)):
        for tail in (("bin", "bash.exe"), ("usr", "bin", "bash.exe")):
            c = os.path.normpath(os.path.join(d, *(up + tail)))
            if isfile(c):
                return c
    return None


def backslash_commands(wired):
    """The wired hook commands with a backslash in them. Git Bash, which runs them on Windows, takes a backslash as an
    escape (C:\\Users\\username becomes C:Usersusername), and so does /bin/sh on a Mac."""
    return [cmd for ev in sorted(wired) for _, cmd, _ in wired[ev] if "\\" in cmd]


def wiring(brain, home):
    """The hook wiring Claude Code runs: settings.json when the install merged it there, else the generated file the
    user was told to merge by hand. Returns (source label, {event: [(matcher, command, timeout)]})."""
    sp = os.path.join(claude_dir(home), "settings.json")
    gen = os.path.join(brain, "framework", "bootstrap", "settings.hooks.generated.json")
    src, data = None, None
    if os.path.isfile(sp):
        try:
            d = json.load(io.open(sp, encoding="utf-8-sig"))
            if slashed(brain) in slashed(json.dumps(d.get("hooks") or {}, ensure_ascii=False)):
                src, data = "settings.json", d.get("hooks")
        except Exception as e:
            rec("wiring", "settings.json reads as JSON", "FAIL", e)
    if data is None:
        d = json.load(io.open(gen, encoding="utf-8"))
        src, data = "generated wiring (not merged into settings.json)", d.get("hooks", d)
    out = {}
    for ev, groups in data.items():
        for g in groups:
            for h in g.get("hooks", []):
                cmd = (h.get("commandWindows") if WIN else None) or h.get("command") or ""
                if h.get("args"):
                    cmd = " ".join([cmd] + ['"%s"' % a if " " in str(a) else str(a) for a in h["args"]])
                if slashed(brain) not in slashed(cmd) and "fromhex" not in cmd:
                    continue        # a hook of the user's own, not the brain's
                out.setdefault(ev, []).append((g.get("matcher"), cmd, int(h.get("timeout") or 60)))
    return src, out


def matches(matcher, tool):
    if matcher in (None, "", "*"):
        return True
    if re.fullmatch(r"[A-Za-z0-9_|]+", matcher):
        return tool in matcher.split("|")
    try:
        return re.search(matcher, tool) is not None
    except re.error:
        return False


# ---------------------------------------------------------------- 1. layout

TOKEN_RX = re.compile(r"\{\{(USERPROFILE|BRAIN_NAME|BRAIN_PARENT|BRAIN_SLUG|HOME|PYTHON|DREAMING|USER|BRAIN_ROOT)\}\}")


def check_layout(brain, home, answers):
    S = "layout"
    want = "windows" if WIN else "mac"
    rec(S, "answers.json says this system (%s)" % want, "PASS" if answers.get("system") == want else "FAIL",
        "answers say %r" % answers.get("system"))
    try:
        r = json.load(io.open(os.path.join(brain, "install_record.json"), encoding="utf-8"))
        files = r.get("files") or {}
        missing = [p for p in files if not os.path.isfile(p)]
        rec(S, "every file the install recorded is there (%d)" % len(files), "FAIL" if missing else "PASS",
            ("missing %d, e.g. %s" % (len(missing), missing[:5])) if missing else "")
    except Exception as e:
        rec(S, "install_record.json reads", "FAIL", e)
    left = []
    for root in (os.path.join(brain, "local", "runtime"),):
        for dp, dn, fn in os.walk(root):
            dn[:] = [d for d in dn if d not in ("__pycache__", ".git", "node_modules")]
            for f in fn:
                if not f.endswith((".py", ".json", ".ps1", ".sh", ".vbs", ".plist", ".xml", ".cmd")):
                    continue
                p = os.path.join(dp, f)
                try:
                    if os.path.getsize(p) > 4 << 20:
                        continue
                    if TOKEN_RX.search(io.open(p, encoding="utf-8", errors="replace").read()):
                        left.append(os.path.relpath(p, brain))
                except OSError:
                    pass
    rec(S, "no install token left in the installed runtime", "FAIL" if left else "PASS",
        ("%d files, e.g. %s" % (len(left), left[:5])) if left else "")
    for d in ("memory", os.path.join("local", "runtime", "dreaming"), "brain-data", "framework"):
        rec(S, "folder %s" % d, "PASS" if os.path.isdir(os.path.join(brain, d)) else "FAIL")
    pd = os.path.expanduser(answers.get("project_dir") or "~")
    rec(S, "the sessions' start folder exists", "PASS" if os.path.isdir(pd) else "FAIL", pd)


# ---------------------------------------------------------------- 2. wiring

def check_wiring(brain, home, src, wired):
    S = "wiring"
    rec(S, "hook wiring read from %s" % src, "PASS" if src == "settings.json" else "WARN",
        "" if src == "settings.json" else "the hooks are not in Claude Code's settings.json: sessions will not see the "
        "brain until the wiring is merged (install with merge_settings, or merge it by hand)")
    events = sorted(wired)
    need = {"SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop"}
    rec(S, "events wired: %s" % ", ".join(events), "FAIL" if need - set(events) else "PASS",
        ("missing %s" % sorted(need - set(events))) if need - set(events) else "")
    bs = backslash_commands(wired)
    rec(S, "no wired command has a backslash (Git Bash runs them on Windows)", "FAIL" if bs else "PASS",
        ("%d commands, e.g. %s" % (len(bs), bs[0][:200])) if bs else "")
    # two settings the install suggests: absent is a warning, never a failure (the user may have said no)
    try:
        cur = json.load(io.open(os.path.join(claude_dir(home), "settings.json"), encoding="utf-8-sig"))
    except (OSError, ValueError):
        cur = {}
    cur = cur if isinstance(cur, dict) else {}
    try:
        inst = load_install_module()
        suggest = {"advisorModel": inst.ADVISOR_MODEL, "promptSuggestionEnabled": False}
        why = inst.RECOMMENDED_WHY
    except Exception:
        suggest, why = {"advisorModel": "fable", "promptSuggestionEnabled": False}, {}
    for k, v in suggest.items():
        if k in cur:
            rec(S, "settings.json sets %s" % k, "PASS", json.dumps(cur[k]))
        else:
            rec(S, "settings.json sets %s" % k, "WARN", "absent; the install suggests \"%s\": %s (%s)"
                % (k, json.dumps(v), why.get(k, "")))
    sys.path.insert(0, os.path.join(PKG, "tests", "install"))
    import run_install_test as rit
    for path, floor in ((os.path.join(brain, "local", "runtime", "dreaming", "hook_dispatch_list.json"), 50),
                        (os.path.join(brain, "framework", "bootstrap", "settings.hooks.generated.json"), 4)):
        try:
            found, bad = rit.wired_scripts(path, home)
            if len(found) < floor:
                bad.append("only %d scripts named" % len(found))
            rec(S, "%s names %d scripts, all present" % (os.path.basename(path), len(found)), "FAIL" if bad else "PASS",
                "; ".join(bad[:8]))
        except Exception as e:
            rec(S, "%s reads" % os.path.basename(path), "FAIL", e)
    rt = os.path.join(brain, "local", "runtime", "dreaming")
    rec(S, "the dispatcher is switched on (HOOK_DISPATCH_ENABLED)",
        "PASS" if os.path.exists(os.path.join(rt, "HOOK_DISPATCH_ENABLED")) else "FAIL")
    try:
        dl = json.load(io.open(os.path.join(rt, "hook_dispatch_list.json"), encoding="utf-8"))
        on, off = 0, []
        for ev, groups in dl.items():
            if not isinstance(groups, list):
                continue
            for g in groups:
                for h in g.get("hooks", []):
                    gate = h.get("enabled_if")
                    if gate:
                        gate = os.path.expanduser(gate) if gate.startswith("~") else gate
                    if gate and not os.path.exists(gate):
                        off.append(os.path.basename(str(gate)))
                    else:
                        on += 1
        rec(S, "dispatched hooks: %d on, %d off by their switch" % (on, len(off)), "INFO",
            "off: " + ", ".join(sorted(set(off))) if off else "")
    except Exception as e:
        rec(S, "hook_dispatch_list.json reads", "FAIL", e)


# ---------------------------------------------------------------- 3. every wired command on its event

def payloads(sid, transcript, cwd, probe):
    base = {"session_id": sid, "transcript_path": transcript, "cwd": cwd, "permission_mode": "default"}

    def ev(name, **kw):
        return dict(base, hook_event_name=name, **kw)
    out = probe + ".out"
    return [
        ("SessionStart", "", ev("SessionStart", source="startup")),
        ("UserPromptSubmit", "", ev("UserPromptSubmit", prompt="[install check] What files are in this folder?")),
        ("PreToolUse", "Bash", ev("PreToolUse", tool_name="Bash", tool_use_id="toolu_check_1",
                                  tool_input={"command": "ls", "description": "List files"})),
        ("PreToolUse", "Read", ev("PreToolUse", tool_name="Read", tool_use_id="toolu_check_2",
                                  tool_input={"file_path": probe})),
        ("PreToolUse", "Write", ev("PreToolUse", tool_name="Write", tool_use_id="toolu_check_3",
                                   tool_input={"file_path": out, "content": "install check\n"})),
        ("PreToolUse", "Edit", ev("PreToolUse", tool_name="Edit", tool_use_id="toolu_check_4",
                                  tool_input={"file_path": probe, "old_string": "check", "new_string": "check"})),
        ("PreToolUse", "Grep", ev("PreToolUse", tool_name="Grep", tool_use_id="toolu_check_5",
                                  tool_input={"pattern": "install", "path": os.path.dirname(probe)})),
        ("PostToolUse", "Bash", ev("PostToolUse", tool_name="Bash", tool_use_id="toolu_check_1",
                                   tool_input={"command": "ls", "description": "List files"},
                                   tool_response={"stdout": "probe.txt\n", "stderr": "", "interrupted": False,
                                                  "isImage": False})),
        ("PostToolUse", "Read", ev("PostToolUse", tool_name="Read", tool_use_id="toolu_check_2",
                                   tool_input={"file_path": probe},
                                   tool_response={"type": "text", "file": {"filePath": probe,
                                                                           "content": "install check\n"}})),
        ("PostToolUseFailure", "Bash", ev("PostToolUseFailure", tool_name="Bash", tool_use_id="toolu_check_6",
                                          tool_input={"command": "ls no_such_file", "description": "List a file"},
                                          error="Exit code 1\nls: no_such_file: No such file or directory")),
        ("Stop", "", ev("Stop", stop_hook_active=False, last_assistant_message="This folder holds probe.txt.")),
        ("PreCompact", "", ev("PreCompact", trigger="manual", custom_instructions="")),
        ("PostCompact", "", ev("PostCompact", trigger="manual", compact_summary="An install check session.")),
        ("SessionStart", "compact", ev("SessionStart", source="compact")),
    ]


def write_transcript(path, sid, cwd):
    now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
    rows = [{"type": "user", "sessionId": sid, "cwd": cwd, "timestamp": now, "uuid": str(uuid.uuid4()),
             "message": {"role": "user", "content": "[install check] What files are in this folder?"}},
            {"type": "assistant", "sessionId": sid, "cwd": cwd, "timestamp": now, "uuid": str(uuid.uuid4()),
             "message": {"role": "assistant", "content": [{"type": "text", "text": "This folder holds probe.txt."}]}}]
    with io.open(path, "w", encoding="utf-8") as fh:
        fh.write("".join(json.dumps(r) + "\n" for r in rows))


def log_paths(brain):
    comp = os.path.join(brain, "local", "runtime", "compute")
    return (os.environ.get("HOOK_DISPATCH_LOG") or os.path.join(comp, "hook_dispatch.log"),
            os.path.join(comp, "hook_profile.jsonl"), os.path.join(comp, "hook_profile.on"))


def size(p):
    try:
        return os.path.getsize(p)
    except OSError:
        return 0


def read_from(p, off):
    try:
        with io.open(p, "rb") as fh:
            fh.seek(off)
            return fh.read().decode("utf-8", "replace")
    except OSError:
        return ""


def check_events(brain, home, answers, wired, env, work):
    S = "hooks"
    cwd = os.path.expanduser(answers.get("project_dir") or "~")
    sid = "install-check-" + uuid.uuid4().hex[:12]
    probe = os.path.join(work, "probe.txt")
    io.open(probe, "w", encoding="utf-8").write("install check\n")
    transcript = os.path.join(work, "transcript.jsonl")
    write_transcript(transcript, sid, cwd)
    log, prof, flag = log_paths(brain)
    made_flag = False
    if not os.path.exists(flag):
        try:
            os.makedirs(os.path.dirname(flag), exist_ok=True)
            io.open(flag, "w").close()
            made_flag = True
        except OSError:
            pass
    log0, prof0 = size(log), size(prof)
    henv = dict(env, CLAUDE_PROJECT_DIR=cwd)
    # each command runs as Claude Code runs it: through Git Bash on Windows (cmd.exe, which shell=True would use, takes
    # backslashes that Git Bash eats, and hid broken hooks), /bin/sh elsewhere
    shell = None
    if WIN:
        shell = git_bash(henv)
        if shell:
            rec(S, "hook commands run through Git Bash, as Claude Code runs them", "INFO", shell)
        else:
            rec(S, "hook commands run through cmd.exe", "INFO", "no Git Bash found (CLAUDE_CODE_GIT_BASH_PATH, or "
                "bash.exe beside git on PATH); Claude Code needs Git Bash on Windows, so this run is not the real one")
    else:
        rec(S, "hook commands run through /bin/sh", "INFO")
    ran = 0
    try:
        for event, tool, payload in payloads(sid, transcript, cwd, probe):
            for matcher, cmd, timeout in wired.get(event, []):
                if tool and not matches(matcher, tool):
                    continue
                if not tool and event in ("PreToolUse", "PostToolUse", "PostToolUseFailure"):
                    continue
                ran += 1
                label = "%s%s %s" % (event, (" " + tool) if tool else "", short_cmd(cmd, brain))
                rc, out, err, el = run([shell, "-c", cmd] if shell else cmd, henv, cwd=cwd,
                                       timeout=min(timeout, 240), stdin=json.dumps(payload), shell=not shell)
                problems = []
                if rc is None:
                    problems.append(err)
                elif rc not in (0, 2):
                    problems.append("exit %d" % rc)
                if "Traceback (most recent call last)" in (err or "") + (out or ""):
                    problems.append("a traceback: " + tail(err or out, 3))
                o = (out or "").strip()
                dec = None
                if o.startswith("{"):
                    try:
                        dec = json.loads(o)
                    except ValueError:
                        problems.append("output starts with { but is not JSON")
                if rc == 2 and event != "Stop":
                    problems.append("exit 2 (Claude Code would block this harmless %s): %s" % (event, tail(err, 2)))
                if isinstance(dec, dict):
                    hso = dec.get("hookSpecificOutput") or {}
                    if hso.get("permissionDecision") == "deny" or dec.get("decision") == "block" and event != "Stop":
                        problems.append("refused a harmless call: %s" % (hso.get("permissionDecisionReason")
                                                                         or dec.get("reason") or "")[:200])
                if problems:
                    rec(S, label, "FAIL", "; ".join(problems))
                elif el > SLOW_S:
                    rec(S, label, "WARN", "took %.1f s" % el)
                else:
                    rec(S, label, "PASS", "%.1f s, %d chars out%s" % (el, len(o), ", stop hook asked to go on"
                                                                     if rc == 2 else ""))
    finally:
        if made_flag:
            try:
                os.remove(flag)
            except OSError:
                pass
    rec(S, "wired commands run", "PASS" if ran >= 8 else "FAIL", "%d runs" % ran)
    # each hook behind the dispatcher: the dispatcher logs any that exits other than 0 or 2, and the profile counts them
    bad = [ln for ln in read_from(log, log0).splitlines() if re.search(r" rc=-?\d+ ", ln)]
    for ln in bad[:40]:
        rec(S, "dispatched hook failed", "FAIL", ln.split("  ", 1)[-1])
    n, hooks = 0, set()
    for ln in read_from(prof, prof0).splitlines():
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if r.get("sid") != sid[:8]:
            continue
        n += 1
        for h in r.get("h") or []:
            hooks.add((r.get("ev"), h[0]))
    if not bad:
        rec(S, "every dispatched hook exited 0 or 2", "PASS", "%d dispatches profiled, %d distinct hooks seen" % (n, len(hooks)))
    return sid


def short_cmd(cmd, brain):
    m = re.findall(r"[\w.-]+\.py", cmd)
    rest = cmd.split(m[-1], 1)[-1].strip() if m else ""
    return (m[-1] if m else cmd[:60]) + ((" " + rest[:40]) if rest else "")


# ---------------------------------------------------------------- 4. built-in self-tests

def check_selftests(brain, env):
    S = "self-tests"
    rt = os.path.join(brain, "local", "runtime", "dreaming")
    py = [sys.executable, "-s"]
    tests = [("framework smoke tests", py + [os.path.join("framework", "scripts", "smoke_framework.py")], brain, 600),
             ("hook dispatcher selftest", py + [os.path.join(rt, "hook_dispatch.py"), "--selftest"], rt, 300),
             ("task checklist selftest", py + [os.path.join(rt, "task_checklist_hook.py"), "--selftest"], rt, 300),
             ("brain.py doctor", py + [os.path.join(brain, "brain.py"), "doctor"], brain, 300)]
    for name, cmd, cwd, to in tests:
        if not os.path.isfile(cmd[2]) and not os.path.isfile(os.path.join(cwd, cmd[2])):
            rec(S, name, "SKIP", "not installed")
            continue
        rc, out, err, el = run(cmd, env, cwd=cwd, timeout=to)
        rec(S, name, "PASS" if rc == 0 else "FAIL", ("%.0f s" % el) if rc == 0 else tail(out + err, 8))


# ---------------------------------------------------------------- 5. memory, recall, store

def check_memory(brain, env, stamp):
    S = "memory"
    dr = os.path.join(brain, "local", "runtime", "dreaming", "brain.py")
    mem = os.path.join(brain, "memory")
    idx = os.path.join(mem, "MEMORY.md")
    before = io.open(idx, "rb").read() if os.path.isfile(idx) else None
    slug = "install_check_probe_" + stamp.lower().replace("-", "_")
    word = "quillfern" + uuid.uuid4().hex[:6]
    try:
        rc, out, err, _ = run([sys.executable, "-s", dr, "remember", slug, "--type", "project", "--desc",
                               "Install check probe %s, removed after the check" % word, "--body",
                               "A memory written by the install check (%s). It is removed when the check ends." % word],
                              env, cwd=brain, timeout=180)
        path = os.path.join(mem, slug + ".md")
        rec(S, "brain.py remember writes a memory", "PASS" if rc == 0 and os.path.isfile(path) else "FAIL",
            "" if rc == 0 else tail(out + err))
        rc, out, err, _ = run([sys.executable, "-s", dr, "node", slug], env, cwd=brain, timeout=180)
        rec(S, "brain.py node reads it back", "PASS" if rc == 0 and word in out else "FAIL", "" if rc == 0 else tail(out + err))
        rc, out, err, el = run([sys.executable, "-s", dr, "recall", "install check probe " + word], env, cwd=brain,
                               timeout=300)
        rec(S, "brain.py recall runs", "PASS" if rc == 0 else "FAIL", ("%.1f s" % el) if rc == 0 else tail(out + err))
        rec(S, "recall finds the new memory by a word only it has", "PASS" if slug in out else "WARN",
            "" if slug in out else "not in the first results (the lexical index may refresh later)")
    finally:
        p = os.path.join(mem, slug + ".md")
        if os.path.isfile(p):
            os.remove(p)
        if os.path.isfile(idx):
            cur = io.open(idx, encoding="utf-8").read()
            kept = "".join(l for l in cur.splitlines(True) if slug not in l)
            if kept != cur:
                io.open(idx, "w", encoding="utf-8", newline="").write(kept)
        elif before is None and os.path.isfile(idx):
            pass
    store = os.path.join(brain, "local", "population", "brain.sqlite3")
    mr = os.path.join(brain, "local", "runtime", "dreaming", "math_recall.py")
    if not os.path.isfile(store):
        rec(S, "math store", "SKIP", "no store installed (brain.py cards install)")
        return
    senv = dict(env)
    try:
        g = json.load(io.open(os.path.join(brain, "settings_env.generated.json"), encoding="utf-8"))
        senv.update({k: str(v) for k, v in (g.get("env", g)).items() if isinstance(v, (str, int, float))})
    except Exception:
        pass
    rc, out, err, el = run([sys.executable, "-s", mr, "Chernoff bound", "--or", "Hoeffding inequality"], senv,
                           cwd=brain, timeout=300)
    rec(S, "math_recall finds a shipped card", "PASS" if rc == 0 and ("Chernoff" in out or "Hoeffding" in out)
        else "FAIL", ("%.1f s" % el) if rc == 0 else tail(out + err))


# ---------------------------------------------------------------- 6. mesh and checklist

def check_mesh(brain, env, stamp):
    S = "mesh"
    mesh = os.path.join(brain, "framework", "mesh", "agent_mesh.py")
    agent = "install-check-" + stamp
    res = "topic:install-check-" + stamp
    steps = [("hello", ["hello", "--agent", agent, "--runtime", "test", "--task", "install check"]),
             ("claim", ["claim", "--agent", agent, "--resource", res, "--purpose", "install check"]),
             ("assert", ["assert", "--agent", agent, "--resource", res]),
             ("release", ["release", "--agent", agent, "--all"]),
             ("bye", ["bye", "--agent", agent, "--summary", "install check done"])]
    for name, args in steps:
        rc, out, err, _ = run([sys.executable, "-s", mesh] + args, env, cwd=brain, timeout=120)
        rec(S, "agent_mesh %s" % name, "PASS" if rc == 0 else "FAIL", "" if rc == 0 else tail(out + err))
    ck = os.path.join(brain, "local", "runtime", "dreaming", "task_checklist_hook.py")
    rc, out, err, _ = run([sys.executable, "-s", ck, "list"], env, cwd=brain, timeout=120)
    rec(S, "task checklist list", "PASS" if rc == 0 else "FAIL", "" if rc == 0 else tail(out + err))


# ---------------------------------------------------------------- 7. scheduled jobs

def check_jobs(brain, home, answers, confined):
    S = "jobs"
    try:
        inst = load_install_module()
        man = inst.jobs_manifest()
        on, files, off = inst.chosen_jobs(answers, answers["system"], man)
    except Exception as e:
        rec(S, "the job choice reads", "FAIL", e)
        return
    rec(S, "jobs on: %s" % (", ".join(on) or "none"), "INFO", "%d left off" % len(off))
    load = bool(answers.get("load_jobs")) and not confined
    for fn in sorted(files):
        if not WIN:
            p = os.path.join(home, "Library", "LaunchAgents", fn)
            if not os.path.isfile(p):
                rec(S, fn, "FAIL", "not in LaunchAgents")
                continue
            try:
                spec = plistlib.load(open(p, "rb"))
            except Exception as e:
                rec(S, fn, "FAIL", "not a plist: %s" % e)
                continue
            args = spec.get("ProgramArguments") or []
            gone = [a for a in args if isinstance(a, str) and os.path.isabs(a) and a.endswith((".py", ".sh"))
                    and not os.path.isfile(a)]
            label = spec.get("Label", "")
            src = inst.launchd_job_path(label) if label else None
            mine = src is not None and os.path.realpath(src) == os.path.realpath(p)
            if gone:
                rec(S, fn, "FAIL", "runs files that are not there: %s" % gone)
            elif confined and mine:
                rec(S, fn, "FAIL", "loaded into launchd from the sandbox; a sandbox job must never be loaded")
            elif load and not mine:
                rec(S, fn, "FAIL", "the answers ask to load the jobs, and launchd has not loaded this one"
                    + (" (another brain's job has the label %s)" % label if src else ""))
            else:
                rec(S, fn, "PASS", "loaded" if mine else "written, not loaded" +
                    (" (the label %s is loaded from another brain)" % label if src and not mine else ""))
        else:
            p = os.path.join(brain, "local", "scheduler", fn)
            if not os.path.isfile(p):
                rec(S, fn, "FAIL", "not in local\\scheduler")
                continue
            tn = inst.task_name(fn[:-4])
            rc, out, err, _ = run(["schtasks", "/query", "/tn", tn], os.environ.copy(), timeout=60)
            if load and rc != 0:
                rec(S, fn, "FAIL", "the answers ask to register the tasks, and %s is not registered" % tn)
            else:
                rec(S, fn, "PASS", ("registered as %s" % tn) if rc == 0 else "written, not registered")


# ---------------------------------------------------------------- 8. uninstall dry run

def check_uninstall_plan(brain, env):
    rc, out, err, _ = run([sys.executable, INSTALL, "--uninstall", brain], env, timeout=300)
    rec("uninstall", "uninstall dry run", "PASS" if rc == 0 else "FAIL", tail(out + err, 3))
    if os.path.isfile(os.path.join(brain, "install_record.json")):
        rec("uninstall", "the dry run removed nothing", "PASS")
    else:
        rec("uninstall", "the dry run removed nothing", "FAIL", "install_record.json is gone")


# ---------------------------------------------------------------- 9. a real session

LIVE_PROMPT = ("This is an automated install check. Do not use any tools. Reply with the word READY on the first line. "
               "On the following lines, list the full path of every CLAUDE.md or CLAUDE.local.md file whose contents "
               "you were given, one per line, or the word NONE.")


def check_live_claude(brain, home, answers, env, confined, work):
    S = "live session"
    exe = shutil.which("claude", path=env.get("PATH"))
    if not exe:
        rec(S, "claude on PATH", "FAIL", "Claude Code is not installed or not on PATH")
        return
    rc, out, err, _ = run([exe, "--version"], env, timeout=60)
    rec(S, "claude --version", "PASS" if rc == 0 else "FAIL", (out or err).strip()[:80])
    cwd = os.path.expanduser(answers.get("project_dir") or "~")
    log, prof, flag = log_paths(brain)
    made = False
    if not os.path.exists(flag):
        io.open(flag, "w").close()
        made = True
    prof0 = size(prof)
    sid = str(uuid.uuid4())
    base = [exe, "-p", LIVE_PROMPT, "--session-id", sid, "--output-format", "stream-json", "--verbose"]
    try:
        rc, out, err, el = run(base + ["--include-hook-events"], env, cwd=cwd, timeout=600)
        if rc not in (0, None) and "include-hook-events" in (err or ""):
            sid = str(uuid.uuid4())
            base[4] = sid
            rc, out, err, el = run(base, env, cwd=cwd, timeout=600)
    finally:
        if made:
            try:
                os.remove(flag)
            except OSError:
                pass
    io.open(os.path.join(work, "live_session.jsonl"), "w", encoding="utf-8").write(out or "")
    result, hook_events = "", {}
    for ln in (out or "").splitlines():
        try:
            m = json.loads(ln)
        except ValueError:
            continue
        if m.get("type") == "result":
            result = m.get("result") or ""
        blob = (m.get("subtype") or "") + " " + (m.get("type") or "")
        if "hook" in blob:
            name = m.get("hook_event_name") or m.get("hook_event") or m.get("event") or m.get("hook_name") or blob
            hook_events[str(name)] = hook_events.get(str(name), 0) + 1
    if rc != 0:
        msg = result or tail(err or out, 6)
        hint = (" - log in first: start claude in this setup and run /login" if re.search(
            r"not logged in|/login|auth|credential|401", msg, re.I) else "")
        rec(S, "claude -p ran", "FAIL", "exit %s%s: %s" % (rc, hint, msg[:300]))
        if hook_events:
            rec(S, "hooks fired before it stopped", "INFO", ", ".join(sorted(hook_events)))
        return
    rec(S, "claude -p answered (%.0f s)" % el, "PASS" if result.strip().upper().startswith("READY") else "FAIL",
        result[:300])
    seen_prompt = 0
    for ln in read_from(prof, prof0).splitlines():
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if r.get("sid") == sid[:8] and r.get("ev") == "UserPromptSubmit":
            seen_prompt += 1
    fired = bool(hook_events) or seen_prompt
    rec(S, "the brain's hooks fired in the session", "PASS" if fired else "FAIL",
        ("hook events in the stream: %s; " % hook_events if hook_events else "") +
        "dispatcher saw this session's prompt %d time(s)" % seen_prompt)
    paths = re.findall(r"(/[^\s`'\"]*CLAUDE(?:\.local)?\.md|[A-Za-z]:\\[^\s`'\"]*CLAUDE(?:\.local)?\.md)", result)
    outside = [p for p in paths if not os.path.normcase(os.path.realpath(p)).startswith(
        os.path.normcase(os.path.realpath(home)) + os.sep)]
    if confined:
        rec(S, "the session saw no CLAUDE.md from outside the sandbox home", "FAIL" if outside else "PASS",
            ", ".join(outside) if outside else ("seen: " + ", ".join(paths) if paths else "none listed"))
    else:
        rec(S, "CLAUDE.md files the session saw", "INFO", ", ".join(paths) or "none listed")


# ---------------------------------------------------------------- main

def write_report(brain, work, args, t0):
    counts = {}
    for r in RESULTS:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    info = {"when": time.strftime("%Y-%m-%d %H:%M:%S"), "system": sys.platform, "python": sys.version.split()[0],
            "brain": brain, "options": {k: v for k, v in vars(args).items() if k != "brain"},
            "seconds": round(time.time() - t0), "counts": counts, "results": RESULTS}
    json.dump(info, io.open(os.path.join(work, "results.json"), "w", encoding="utf-8"), indent=1)
    lines = ["# Install check", "", "%s, %s, Python %s, %d s" % (info["when"], sys.platform, info["python"],
                                                                info["seconds"]),
             "", "Totals: " + ", ".join("%s %d" % (k, v) for k, v in sorted(counts.items())), ""]
    sec = None
    for r in RESULTS:
        if r["section"] != sec:
            sec = r["section"]
            lines += ["", "## " + sec, ""]
        lines.append("- %s %s%s" % (r["status"], r["check"], (": " + r["detail"].replace("\n", " / ")) if r["detail"]
                                    and r["status"] != "PASS" else ""))
    io.open(os.path.join(work, "report.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    return counts


def main():
    ap = argparse.ArgumentParser(description="Check an installed brain on this machine.")
    ap.add_argument("--brain", help="the brain folder (default: the one install under the home folder)")
    ap.add_argument("--home", default=os.path.expanduser("~"))
    ap.add_argument("--live-claude", action="store_true", help="also run one real headless Claude Code session")
    ap.add_argument("--read-only", action="store_true", help="skip every check that writes into the brain")
    ap.add_argument("--confined", action="store_true", help="a sandbox install: nothing may reach outside its home")
    ap.add_argument("--skip", action="append", default=[], help="a section to leave out (repeatable)")
    args = ap.parse_args()
    home = os.path.abspath(args.home)
    brain = os.path.abspath(args.brain) if args.brain else find_brain(home)
    answers = json.load(io.open(os.path.join(brain, "answers.json"), encoding="utf-8"))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    work = os.path.join(brain, "local", "install_check", stamp)
    os.makedirs(work, exist_ok=True)
    # a check started from inside a Claude Code session inherits that session's markers (CLAUDECODE,
    # CLAUDE_CODE_ENTRYPOINT, ...); a nested `claude -p` would read them as its own. The settings folder and the
    # temporary folder a sandbox sets are kept.
    keep = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_TMPDIR")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MATHBRAIN_", "BRAIN_", "MATH_RECALL_"))
           and not (k.startswith(("CLAUDECODE", "CLAUDE_CODE_", "CLAUDE_PROJECT_DIR")) and k not in keep)}
    env.setdefault("PYTHONUTF8", "1")
    t0 = time.time()
    print("install check of %s (%s)%s" % (brain, "Windows" if WIN else "Mac", ", confined" if args.confined else ""))
    src, wired = wiring(brain, home)
    sections = [("layout", lambda: check_layout(brain, home, answers)),
                ("wiring", lambda: check_wiring(brain, home, src, wired)),
                ("hooks", lambda: None if args.read_only else check_events(brain, home, answers, wired, env, work)),
                ("self-tests", lambda: check_selftests(brain, env)),
                ("memory", lambda: None if args.read_only else check_memory(brain, env, stamp)),
                ("mesh", lambda: None if args.read_only else check_mesh(brain, env, stamp)),
                ("jobs", lambda: check_jobs(brain, home, answers, args.confined)),
                ("uninstall", lambda: check_uninstall_plan(brain, env)),
                ("live session", lambda: check_live_claude(brain, home, answers, env, args.confined, work)
                 if args.live_claude else rec("live session", "a real Claude Code session", "SKIP", "--live-claude"))]
    for name, fn in sections:
        if name in args.skip:
            continue
        print("\n== " + name, flush=True)
        try:
            fn()
        except SystemExit:
            raise
        except Exception as e:
            import traceback
            rec(name, "the %s checks ran" % name, "FAIL", "%s\n%s" % (e, traceback.format_exc()[-800:]))
    counts = write_report(brain, work, args, t0)
    print("\n%s. Report: %s" % (", ".join("%s %d" % kv for kv in sorted(counts.items())),
                                os.path.join(work, "report.md")))
    return 1 if counts.get("FAIL") else 0


if __name__ == "__main__":
    sys.exit(main())
