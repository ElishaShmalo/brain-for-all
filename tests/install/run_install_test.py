"""The install test: install into a fresh home folder, run the framework smoke tests from the installed copy,
uninstall, and check what is left. Exits non-zero on the first step that fails. Used by .github/workflows/install.yml
and by hand (it never touches the real home: HOME points at a new temporary folder).
"""
import json
import os
import re
import subprocess
import sys
import tempfile

PKG = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INSTALL = os.path.join(PKG, "installer", "install.py")


# the Windows runner's console is cp1252; a card's text (a script letter, a dash) would stop the test's own print
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def step(name, cmd, env, cwd=None):
    print("\n== %s\n$ %s" % (name, " ".join(cmd)), flush=True)
    r = subprocess.run(cmd, env=env, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (r.stdout + r.stderr).strip().splitlines()
    print("\n".join(out[-25:]), flush=True)
    if r.returncode:
        print("FAILED: %s (exit %d)" % (name, r.returncode))
        sys.exit(1)
    return out


TASK_NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"
# the creator's task exports the package maps (the framework's docs/brain_for_all/windows_tasks; the eleventh,
# FleetContinuitySupervisor, is the fleet kit's task), and the package's own tasks, which keep their files' names
CREATOR_TASKS = {"BrainDocExpand1h", "BrainDream", "BrainGraphBuild6h", "BrainGraphCapture1h", "BrainGraphFast5m",
                 "BrainHumannessWeekly", "BrainMathTransport15m", "BrainOwnerPromptsHourly", "FleetAutoRecover",
                 "HighMethodBroadcast"}
OWN_TASKS = {"brain-governor": "\\ComputeGovernor", "brain-governor-alivecheck": "\\ComputeGovernorAliveCheck",
             "brain-embeddingrefresh": "\\BrainEmbeddingRefresh", "brain-recallkeeper": "\\Brain\\brain-recallkeeper",
             "brain-slowprobe": "\\SlowProbe10m"}


def task_targets(text, brain, installed):
    """The launchers and scripts a task's command line names, as paths: as written in an installed copy; in a template,
    {{USERPROFILE}}\\{{BRAIN_PARENT}}\\{{BRAIN_NAME}} read as the installed brain folder, except the package's own
    launchers, which the install writes on Windows only (local\\scheduler, run_graph.vbs): those resolve to their
    source in the package."""
    sys.path.insert(0, os.path.join(PKG, "installer"))
    import install
    out = []
    for p in re.findall(r'"([^"]+\.(?:vbs|py|ps1))"', text):
        if installed:
            out.append(p)
            continue
        parts = p.split("{{BRAIN_NAME}}\\", 1)[-1].split("\\")
        if parts[:2] == ["local", "scheduler"] or tuple(parts[:-1]) == install.VBS_PLACES.get(parts[-1]):
            out.append(os.path.join(PKG, "installer", "schedulers", "windows", parts[-1]))
        else:
            out.append(os.path.join(brain, *parts))
    return out


def check_merge_env(install):
    """The session environment is merged into settings.json key by key: a file saved with a byte order mark is read
    and keeps its other keys; a file that is not JSON, or not an object, is left byte for byte as it was."""
    import shutil
    d = tempfile.mkdtemp(prefix="merge_env_")
    sp = os.path.join(d, "settings.json")
    env = {"A": "1", "B": "2"}
    cases = [("a byte order mark", b'\xef\xbb\xbf{"model": "x", "env": {"A": "0"}}', 1,
              {"model": "x", "env": {"A": "0", "B": "2"}}),
             ("no file", None, 2, {"env": {"A": "1", "B": "2"}}),
             ("not JSON", b'{"model": "x",', None, None),
             ("not an object", b'["x"]', None, None),
             ("env not an object", b'{"env": "x"}', None, None)]
    for label, raw, want, want_json in cases:
        for f in os.listdir(d):
            os.remove(os.path.join(d, f))
        if raw is not None:
            open(sp, "wb").write(raw)
        got = install.merge_env(sp, env)
        after = open(sp, "rb").read() if os.path.exists(sp) else None
        ok = got == want and (json.loads(after) == want_json if want_json is not None else after == raw)
        if not ok:
            print("FAILED: merging the settings environment, %s: got %r, file now %r" % (label, got, after))
            sys.exit(1)
    # top-level defaults (autoCompactWindow, advisorModel, promptSuggestionEnabled): added where absent, a value the
    # user set is kept (false counts as set), and a file that already has every key is not rewritten
    top = {"autoCompactWindow": 300000, "advisorModel": "fable", "promptSuggestionEnabled": False}
    tcases = [("no file", None, 5, {"env": {"A": "1", "B": "2"}, "autoCompactWindow": 300000, "advisorModel": "fable",
                                    "promptSuggestionEnabled": False}),
              ("a value of the user's", b'{"autoCompactWindow": 200000, "advisorModel": "opus", "env": {}}', 3,
               {"autoCompactWindow": 200000, "advisorModel": "opus", "promptSuggestionEnabled": False,
                "env": {"A": "1", "B": "2"}}),
              ("suggestions left on by the user", b'{"promptSuggestionEnabled": true, "env": {"A": "x", "B": "y"}}', 2,
               {"promptSuggestionEnabled": True, "autoCompactWindow": 300000, "advisorModel": "fable",
                "env": {"A": "x", "B": "y"}}),
              ("everything set", b'{"autoCompactWindow": 1, "advisorModel": "x", "promptSuggestionEnabled": false, '
                                 b'"env": {"A": "x", "B": "y"}}', 0, None)]
    for label, raw, want, want_json in tcases:
        for f in os.listdir(d):
            os.remove(os.path.join(d, f))
        if raw is not None:
            open(sp, "wb").write(raw)
        got = install.merge_env(sp, env, top)
        after = open(sp, "rb").read() if os.path.exists(sp) else None
        ok = got == want and (json.loads(after) == want_json if want_json is not None else after == raw) and \
            len(os.listdir(d)) == 1 + (raw is not None and want > 0)
        if not ok:
            print("FAILED: merging the top-level defaults, %s: got %r, file now %r" % (label, got, after))
            sys.exit(1)
    shutil.rmtree(d)
    print("settings environment: merged into a file with a byte order mark, unreadable files left alone, "
          "autoCompactWindow, advisorModel and promptSuggestionEnabled added only where absent (%d cases)"
          % (len(cases) + len(tcases)))


def check_settings_merge(env):
    """With merge_settings the installer itself writes settings.json: autoCompactWindow 300000, advisorModel "fable"
    and promptSuggestionEnabled false where the file has no value; a value the user set is kept, with one line that
    suggests the package's; "auto_compact_window": 0, "advisor_model": "" and "prompt_suggestions": true in the answers
    leave each unset, and another advisor_model sets that model. The interview's answer to the settings_merge feature
    counts as merge_settings and wins over the key. Each case is a separate scratch home (a merge install takes
    seconds; no jobs are loaded)."""
    import shutil
    absent = object()
    dflt = {"advisorModel": "fable", "promptSuggestionEnabled": False}
    # (label, settings.json before, answers, autoCompactWindow, the other two, suggestion lines printed)
    cases = [("no settings.json", None, {}, 300000, dflt, 0),
             ("values of the user's", {"autoCompactWindow": 200000, "model": "x", "advisorModel": "opus",
                                       "promptSuggestionEnabled": True}, {}, 200000,
              {"advisorModel": "opus", "promptSuggestionEnabled": True}, 2),
             ("the answers opt out", None, {"auto_compact_window": 0, "advisor_model": "", "prompt_suggestions": True},
              None, {"advisorModel": absent, "promptSuggestionEnabled": absent}, 0),
             ("the answers name another advisor", None, {"advisor_model": "opus"}, 300000,
              {"advisorModel": "opus", "promptSuggestionEnabled": False}, 0),
             ("the interview's yes to settings_merge", None,
              {"merge_settings": False, "features": {"settings_merge": "on"}}, 300000, dflt, 0)]
    for label, pre, extra, want, want2, n_suggest in cases:
        home = tempfile.mkdtemp(prefix="bfa_merge_")
        os.makedirs(os.path.join(home, "work"))
        sp = os.path.join(home, ".claude", "settings.json")
        if pre is not None:
            os.makedirs(os.path.dirname(sp))
            json.dump(pre, open(sp, "w", encoding="utf-8"))
        answers = dict({"system": "windows" if os.name == "nt" else "mac", "home": home, "brain_parent": "Minds",
                        "brain_name": "m", "project_dir": os.path.join(home, "work"), "timezone": "UTC",
                        "partner_name": "the tester", "gh_owner": "example", "merge_settings": True}, **extra)
        ans = os.path.join(home, "answers.json")
        json.dump(answers, open(ans, "w", encoding="utf-8"))
        out = step("merge install, %s" % label, [sys.executable, INSTALL, ans, "--apply"],
                   dict(env, HOME=home, USERPROFILE=home))
        got = json.load(open(sp, encoding="utf-8-sig")) if os.path.isfile(sp) else {}
        note = [ln for ln in out if re.match(r"(automatic compaction|advisor|prompt suggestions): not set up", ln)]
        suggest = [ln for ln in out if re.match(r"(advisor|prompt suggestions): yours is ", ln)]
        wrong = [k for k, v in want2.items() if got.get(k, absent) != v]
        if got.get("autoCompactWindow") != want or note or wrong or len(suggest) != n_suggest or \
                not got.get("hooks") or (pre and any(got.get(k) != v for k, v in pre.items())):
            print("FAILED: merge install, %s: autoCompactWindow %r (want %r), wrong: %s, setup notes: %s, "
                  "suggestions: %s" % (label, got.get("autoCompactWindow"), want, wrong, note, suggest))
            sys.exit(1)
        shutil.rmtree(home, ignore_errors=True)
    print("settings merge: autoCompactWindow, advisorModel and promptSuggestionEnabled set where absent, the user's "
          "values kept with a suggestion, the answers' opt-outs leave them unset (%d installs)" % len(cases))


# portable_hooks on Windows, run on any system: it is string work only, so a child process that says it is Windows
# (os.name) turns Windows-shaped wiring into what a Windows install writes. argv[1]: the framework installer to load.
PORTABLE_CHILD = r'''
import importlib.util, json, os, sys
spec = importlib.util.spec_from_file_location("fw_install", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
os.name = "nt"
home = "C:\\Users\\user name"
rt = home + "\\Brain\\b\\local\\runtime"
py = "C:\\Program Files\\Python313\\python.exe"
wiring = {"hooks": {
    "PreToolUse": [{"hooks": [{"type": "command", "command": "python -s " + rt + "\\dreaming/hook_dispatch.py"}]}],
    "SessionStart": [{"hooks": [
        {"type": "command", "command": "powershell",
         "args": ["-NoProfile", "-File", rt + "\\wake_brain.ps1", "-Part", "1"]},
        {"type": "command", "command": "python", "args": ["-s", rt + "\\dreaming\\job_cycle\\job_reseed.py"]}]}]}}
dl = {"PreToolUse": [{"hooks": [{"type": "command", "command": "python", "args": ["-s", rt + "\\dreaming\\x.py"]}]}]}
m.portable_hooks(wiring, py, "unused", keep=[home, rt])
m.portable_hooks(dl, py, "unused", fold=False)
print(json.dumps({"wired": [h["command"] for gs in wiring["hooks"].values() for g in gs for h in g["hooks"]],
                  "dispatch": dl["PreToolUse"][0]["hooks"][0]}))
'''


def check_windows_hook_paths(brain, env):
    """The hook commands a Windows install wires into settings.json have forward slashes only, the interpreter too
    (Claude Code runs them through Git Bash, which eats backslashes); the dispatch list keeps its backslashes (the
    dispatcher runs it as an argument list). Then verify_install's Windows pieces: the check that fails on a
    backslash command, and the Git Bash lookup (from CLAUDE_CODE_GIT_BASH_PATH, or beside git in either layout, never
    a bare bash)."""
    fw = os.path.join(brain, "framework", "bootstrap", "install.py")
    r = subprocess.run([sys.executable, "-c", PORTABLE_CHILD, fw], env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    try:
        got = json.loads(r.stdout)
    except ValueError:
        print("FAILED: portable_hooks on Windows did not run: %s" % (r.stderr or r.stdout)[-800:])
        sys.exit(1)
    first = '"C:/Program Files/Python313/python.exe" -s "C:/Users/user name/Brain/b/local/runtime/dreaming/hook_dispatch.py"'
    dsp = got["dispatch"]
    if any("\\" in c for c in got["wired"]) or got["wired"][0] != first or len(got["wired"]) != 3 or \
            dsp["command"] != "C:\\Program Files\\Python313\\python.exe" or "\\" not in dsp["args"][1]:
        print("FAILED: Windows hook commands: %s; dispatch entry %s" % (got["wired"], dsp))
        sys.exit(1)
    sys.path.insert(0, os.path.join(PKG, "tests", "install"))
    import verify_install as vi
    ok = {"E": [(None, first, 30)]}
    bad = {"E": [(None, first, 30), (None, "C:\\Py\\python.exe -s C:\\Users\\username\\hook.py", 30)]}
    if vi.backslash_commands(ok) or vi.backslash_commands(bad) != [bad["E"][1][1]]:
        print("FAILED: verify_install's backslash check: %s, %s" % (vi.backslash_commands(ok),
                                                                     vi.backslash_commands(bad)))
        sys.exit(1)
    import tempfile as tf
    d = tf.mkdtemp(prefix="gitbash_")
    try:
        def make(*parts):
            p = os.path.join(d, *parts)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").close()
            os.chmod(p, 0o755)
            return p
        git = "git.exe" if os.name == "nt" else "git"
        git_cmd = make("A", "Git", "cmd", git)
        bash_a = make("A", "Git", "bin", "bash.exe")
        git_mingw = make("B", "Git", "mingw64", "bin", git)
        bash_b = make("B", "Git", "usr", "bin", "bash.exe")
        own = make("C", "bash.exe")
        cases = [("git in Git/cmd", {"PATH": os.path.dirname(git_cmd)}, bash_a),
                 ("git in Git/mingw64/bin", {"PATH": os.path.dirname(git_mingw)}, bash_b),
                 ("CLAUDE_CODE_GIT_BASH_PATH", {"PATH": os.path.dirname(git_cmd), "CLAUDE_CODE_GIT_BASH_PATH": own},
                  own),
                 ("no git, a bash on PATH", {"PATH": os.path.dirname(own)}, None)]
        for label, e, want in cases:
            got_b = vi.git_bash(e)
            if (os.path.realpath(got_b) if got_b else None) != (os.path.realpath(want) if want else None):
                print("FAILED: Git Bash lookup, %s: %s, not %s" % (label, got_b, want))
                sys.exit(1)
    finally:
        import shutil
        shutil.rmtree(d, ignore_errors=True)
    print("Windows hook paths: settings.json commands have forward slashes only, the dispatch list keeps its own; "
          "verify fails on a backslash command and finds Git Bash beside git (%d layouts)" % len(cases))


def check_uninstall_stops(install):
    """What uninstall stops, with every outside program replaced by a fake, so this runs anywhere and touches no real
    job or process. Jobs: every name the package or a kit may have used is looked up, not only the recorded ones; a
    launchd job is booted out only when loaded from a plist inside the brain or one the record lists; a task is
    ended before it is deleted, and only when it runs from this brain. Processes: those whose program or script lies
    in the brain folder are stopped, never one that only mentions it, one in a folder whose name starts the same,
    this process or its ancestors; a dry run stops nothing."""
    import subprocess as sp
    brain = "/h/Minds/b"
    rec = {"brain_folder": brain, "files": {"/h/Library/LaunchAgents/local.brain.dream.plist": "x"},
           "jobs": {"launchd_loaded": [], "tasks_registered": []}}
    loaded = {"local.brain.dream": "/h/Library/LaunchAgents/local.brain.dream.plist",       # recorded
              "local.brain.clusterwatch": brain + "/local/scheduler/off/local.brain.clusterwatch.plist",   # a kit's
              "local.brain.governor": "/other/Library/LaunchAgents/local.brain.governor.plist"}   # another brain's

    def fake_launchctl(calls):
        def run(cmd, **kw):
            calls.append(cmd[1:])
            label = cmd[2].rsplit("/", 1)[-1]
            if cmd[1] == "print":
                p = loaded.get(label)
                return sp.CompletedProcess(cmd, 0 if p else 113, "\tpath = %s\n" % p if p else "", "")
            return sp.CompletedProcess(cmd, 0, "", "")
        return run
    for apply_ in (False, True):
        calls = []
        out = install.stop_jobs(rec, apply_, run=fake_launchctl(calls), system="mac")
        booted = sorted(c[1].rsplit("/", 1)[-1] for c in calls if c[0] == "bootout")
        looked = {c[1].rsplit("/", 1)[-1] for c in calls if c[0] == "print"}
        want = ["local.brain.clusterwatch", "local.brain.dream"] if apply_ else []
        if booted != want or not {"local.brain.governor", "local.brain.fleet.supervisor",
                                  "local.brain.recallkeeper"} <= looked or \
                not any("local.brain.governor: left loaded" in ln for ln in out):
            print("FAILED: stopping the launchd jobs (apply %s): booted out %s, looked up %d labels, said %s"
                  % (apply_, booted, len(looked), out))
            sys.exit(1)

    def xml(folder):
        return ('<Exec><Arguments>"%s\\local\\scheduler\\run_hidden.vbs" x</Arguments></Exec>' % folder).encode("utf-16")
    tasks = {"\\BrainDream": xml("D:\\Minds\\b"), "\\Brain\\brain-clusterwatch": xml("D:\\Minds\\b"),
             "\\ComputeGovernor": xml("D:\\Minds\\b10")}
    wrec = {"brain_folder": "D:\\Minds\\b", "files": {}, "jobs": {"tasks_registered": []}}
    for apply_ in (False, True):
        calls = []

        def run(cmd, **kw):
            calls.append((cmd[1], cmd[3]))
            if cmd[1] == "/query":
                x = tasks.get(cmd[3])
                return sp.CompletedProcess(cmd, 1 if x is None else 0, x or b"", b"")
            # /end of a task that is not running fails; the delete must still happen
            return sp.CompletedProcess(cmd, 1 if cmd[1] == "/end" else 0, "", "")
        install.stop_jobs(wrec, apply_, run=run, system="windows")
        acted = [c for c in calls if c[0] != "/query"]
        want = ([("/end", "\\BrainDream"), ("/delete", "\\BrainDream"), ("/end", "\\Brain\\brain-clusterwatch"),
                 ("/delete", "\\Brain\\brain-clusterwatch")] if apply_ else [])
        if sorted(acted) != sorted(want) or len([c for c in calls if c[0] == "/query"]) < 15 or \
                (apply_ and acted.index(("/end", "\\BrainDream")) > acted.index(("/delete", "\\BrainDream"))):
            print("FAILED: stopping the tasks (apply %s): %s" % (apply_, acted))
            sys.exit(1)
    # runs_from: (command line, Windows-shaped, folders, expected)
    mac, win = ["/h/Minds/b"], ["C:\\Users\\user name\\Minds\\b"]
    rf = [("/usr/bin/python3 -s /h/Minds/b/local/runtime/dreaming/recall_server.py --port 0", False, mac, True),
          ("/h/Minds/b/local/runtime/bin/tool --x", False, mac, True),
          ("/bin/bash /h/Minds/b/brain-data/tools/nightly_dream.sh", False, mac, True),
          ("/bin/zsh -c cd /h/Minds/b && python3 x.py", False, mac, False),
          ("/bin/bash -c /h/Minds/b/x.sh", False, mac, False),
          ("/bin/bash -lc cat /h/Minds/b/local/runtime/x.py", False, mac, False),
          ("/usr/bin/python3 -Bc import runpy /h/Minds/b/x.py", False, mac, False),
          ("/bin/bash -l /h/Minds/b/brain-data/tools/job.sh", False, mac, True),
          ("vim /h/Minds/b/local/runtime/x.py", False, mac, False),
          ("/usr/bin/python3 /h/Minds/b10/x.py", False, mac, False),
          ("/usr/bin/python3 /other/tool.py /h/Minds/b/x.py", False, mac, False),
          ("/usr/bin/python3 -c import x /h/Minds/b/x.py", False, mac, False),
          ("/usr/bin/python3 /H/MINDS/B/spread_server.py", False, mac, True),
          ('"C:\\Program Files\\Python313\\pythonw.exe" "C:\\Users\\user name\\Minds\\b\\local\\runtime\\dreaming\\'
           'brain_recall_server.py" --port 0', True, win, True),
          ('wscript.exe "C:/Users/user name/Minds/b/local/scheduler/run_hidden.vbs" pythonw x', True, win, True),
          ("powershell -NoProfile -ExecutionPolicy Bypass -File C:\\Users\\user name\\Minds\\b\\x.ps1", True, win, True),
          ('powershell -NoProfile -Command "Get-Item C:\\Users\\user name\\Minds\\b\\x.ps1"', True, win, False),
          ('notepad.exe "C:\\Users\\user name\\Minds\\b\\x.py"', True, win, False),
          ('"C:\\Program Files\\Python313\\python.exe" "C:\\Users\\user name\\Minds\\b-dev\\x.py"', True, win, False)]
    for cmd, w, folders, want in rf:
        if install.runs_from(cmd, folders, win=w) != want:
            print("FAILED: runs_from(%r) should be %s" % (cmd, want))
            sys.exit(1)
    me = os.getpid()
    parent = os.getppid()
    pb = "C:\\h\\Minds\\b" if os.name == "nt" else brain      # a full path on this system
    rows = [(parent, 1, "/usr/bin/python3 %s/brain.py uninstall" % pb),                # an ancestor: spared
            (me, parent, "/usr/bin/python3 %s/x.py" % pb),                             # this process: spared
            (900001, 1, "/usr/bin/python3 %s/local/runtime/recall_server.py" % pb),
            (900002, 1, "/usr/bin/python3 /h/Other/recall_server.py"),
            (900003, 1, "/bin/sh -c ls %s/x.py" % pb)]
    out = install.stop_processes(pb, True, procs=lambda: [], kill=lambda pid: None, win=False, wait_s=0)
    if not any("came back empty" in ln for ln in out):
        print("FAILED: an empty process list should be said, not taken for nothing to stop: %s" % out)
        sys.exit(1)
    for apply_ in (False, True):
        killed = []
        live = list(rows)

        def kill(pid):
            killed.append(pid)
            live[:] = [r for r in live if r[0] != pid]
        out = install.stop_processes(pb, apply_, procs=lambda: list(live), kill=kill, win=False, wait_s=2)
        if killed != ([900001] if apply_ else []) or not any("900001" in ln for ln in out) or \
                any("still running" in ln for ln in out):
            print("FAILED: stopping processes (apply %s): stopped %s, said %s" % (apply_, killed, out))
            sys.exit(1)
    calls = []

    def run(cmd, **kw):
        calls.append((cmd, kw.get("creationflags")))
        if cmd[0] == "powershell":
            return sp.CompletedProcess(cmd, 0, json.dumps({"ProcessId": 900004, "ParentProcessId": 4, "CommandLine":
                                                           "pythonw.exe C:\\Minds\\b\\spread_server.py"}), "")
        return sp.CompletedProcess(cmd, 0, "", "")
    install.stop_processes("C:\\Minds\\b" if os.name == "nt" else "/Minds/b", True, run=run, win=True, wait_s=0)
    if os.name != "nt":     # the folder is a Windows path only on Windows; elsewhere the listing alone is checked
        calls = [c for c in calls if c[0][0] == "powershell"]
    if not calls or any(flags != install.NO_WINDOW for _, flags in calls) or \
            install.list_processes(run, win=True) != [(900004, 4, "pythonw.exe C:\\Minds\\b\\spread_server.py")]:
        print("FAILED: the Windows process listing or taskkill: %s" % calls)
        sys.exit(1)
    if os.name == "nt" and not any(c[0][:2] == ["taskkill", "/pid"] and "/t" in c[0] for c in calls):
        print("FAILED: taskkill was not called: %s" % calls)
        sys.exit(1)

    def bom_run(cmd, **kw):
        return sp.CompletedProcess(cmd, 0, "﻿" + json.dumps([{"ProcessId": 7, "ParentProcessId": 4,
                                                                  "CommandLine": "x"}]), "")
    if install.list_processes(bom_run, win=True) != [(7, 4, "x")]:
        print("FAILED: a PowerShell listing that starts with a byte-order mark was not read")
        sys.exit(1)
    # a brain folder that is the home folder (or holds it) would match everything run from home: nothing is stopped
    home = os.path.expanduser("~")
    for wide in (home, os.path.dirname(home)):
        calls, killed = [], []
        out = install.stop_jobs({"brain_folder": wide, "files": {}, "jobs": {}}, True, run=fake_launchctl(calls),
                                system="mac")
        out += install.stop_processes(wide, True, procs=lambda: [(900005, 1, "/usr/bin/python3 %s/x.py" % wide)],
                                      kill=killed.append, win=False, wait_s=0)
        if calls or killed or sum("too wide" in ln for ln in out) != 2:
            print("FAILED: a brain folder of %s should stop no job or process: %s %s %s" % (wide, calls, killed, out))
            sys.exit(1)
    for name in (".", ".."):
        tmp = os.path.join(tempfile.mkdtemp(prefix="bfa_answers_"), "answers.json")
        json.dump({"system": "mac", "brain_parent": "x", "brain_name": name, "project_dir": "p", "timezone": "UTC"},
                  open(tmp, "w", encoding="utf-8"))
        try:
            install.load_answers(tmp)
            print("FAILED: brain_name %r was accepted" % name)
            sys.exit(1)
        except SystemExit as e:
            if "not '.' or '..'" not in str(e):
                raise
    print("uninstall stops: launchd jobs and tasks of this brain only (every package and kit name looked up, tasks "
          "ended before removal), processes run from the brain folder only, nothing in a dry run")


def check_switched_hooks(brain, env):
    """The citation, common-sense and paper-writing hooks are wired on their events, each gated on its flag, the flags
    are there after an install (the sets ship on, as the maker runs them), each script runs from the installed copy on
    a prompt payload, and `brain.py feature off` / `on` takes a flag away and puts it back."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("bfa_install", INSTALL)
    install = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(install)
    rt = os.path.join(brain, "local", "runtime", "dreaming")
    dl = json.load(open(os.path.join(rt, "hook_dispatch_list.json"), encoding="utf-8"))
    bad = []
    for folder, script, extra, events, status, flag in install.SWITCHED_HOOKS:
        gate = os.path.join(rt, flag)
        if not os.path.exists(gate):
            bad.append("%s: flag %s missing after install" % (script, flag))
        for ev in events:
            hs = [h for g in dl.get(ev, []) for h in g.get("hooks", []) if install._names(h, script)]
            if len(hs) != 1 or hs[0].get("enabled_if") != gate:
                bad.append("%s on %s: %d entries, gate %r" % (script, ev, len(hs), hs[0].get("enabled_if") if hs else None))
    payload = json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "delete every old run and cite the paper",
                          "session_id": "bfa-test", "cwd": brain})
    for script, args in (("citation_hooks/cite_hooks_run.py", []), ("common_sense/cs_core.py", ["--all"]),
                         ("paper_writing_hooks/pw_run.py", [])):
        r = subprocess.run([sys.executable, "-s", os.path.join(rt, *script.split("/"))] + args, input=payload,
                           env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        if r.returncode not in (0,) or "Traceback" in r.stderr:
            bad.append("%s exited %d: %s" % (script, r.returncode, r.stderr.strip()[-300:]))
    bp = [sys.executable, os.path.join(brain, "brain.py"), "feature"]
    for fid, flag in (("citation_hooks", "CITATION_HOOKS_ON"), ("common_sense_hooks", os.path.join("common_sense", "ENABLED")),
                      ("paper_writing_hooks", "PAPER_WRITING_HOOKS_ON")):
        subprocess.run(bp + ["off", fid], env=env, capture_output=True, text=True)
        off = not os.path.exists(os.path.join(rt, flag))
        subprocess.run(bp + ["on", fid], env=env, capture_output=True, text=True)
        if not (off and os.path.exists(os.path.join(rt, flag))):
            bad.append("brain.py feature off/on %s did not take %s away and back" % (fid, flag))
    if bad:
        print("FAILED: switched hook sets:\n  " + "\n  ".join(bad))
        sys.exit(1)
    print("switched hook sets: citation, common sense and paper writing wired and gated, run, switch both ways")


def check_jobs(brain, home):
    """installer/jobs.json names every scheduler file of both systems once; the choice follows the answers (a "jobs"
    map, where a job left out takes its core default, else the older install_jobs rule), for either system; an unknown
    job is refused; and this install wrote the jobs it chose where the scheduler reads them and every other job's file
    into local/scheduler/off."""
    sys.path.insert(0, os.path.join(PKG, "installer"))
    import install
    print("\n== scheduled jobs", flush=True)
    man = install.jobs_manifest()
    sched = os.path.join(PKG, "installer", "schedulers")
    have = {"mac": sorted(f for f in os.listdir(os.path.join(sched, "launchd")) if f.endswith(".plist")),
            "windows": sorted(f for f in os.listdir(os.path.join(sched, "windows")) if f.endswith(".xml"))}
    for s in have:
        listed = sorted(f for j in man for f in j.get(s, []))
        if listed != have[s]:
            print("FAILED: installer/jobs.json lists %s files %s; the scheduler folder has %s" % (s, listed, have[s]))
            sys.exit(1)
    core = {j["id"] for j in man if j.get("core")}
    if core != {"dream", "governor", "recall_keeper"} or not all(j.get("what") for j in man):
        print("FAILED: the core jobs are %s, or a job has no description" % sorted(core))
        sys.exit(1)
    for s in have:
        runs = {j["id"] for j in man if j.get(s)}
        for a, want in (({}, set()), ({"install_jobs": False}, set()), ({"install_jobs": True}, runs),
                        ({"jobs": {}}, core), ({"jobs": {}, "install_jobs": True}, core),
                        ({"jobs": {"dream": "off", "doc_expand": "on"}}, (core - {"dream"}) | {"doc_expand"})):
            got = set(install.chosen_jobs(a, s, man)[0])
            if got != want & runs:
                print("FAILED: %s answers %s choose %s, not %s" % (s, a, sorted(got), sorted(want & runs)))
                sys.exit(1)
    bad = os.path.join(home, "answers_bad_job.json")
    with open(bad, "w", encoding="utf-8") as fh:
        json.dump({"system": "mac", "brain_parent": "B", "brain_name": "b", "project_dir": "~", "timezone": "UTC",
                   "jobs": {"dreem": "on"}}, fh)
    try:
        install.load_answers(bad)
        print("FAILED: an answers file naming an unknown job was accepted")
        sys.exit(1)
    except SystemExit as e:
        if "dreem" not in str(e):
            raise
    os.remove(bad)
    with open(os.path.join(brain, "answers.json"), encoding="utf-8") as fh:
        answers = json.load(fh)
    system = answers["system"]
    on, files, off = install.chosen_jobs(answers, system, man)
    where = (os.path.join(home, "Library", "LaunchAgents") if system == "mac"
             else os.path.join(brain, "local", "scheduler"))
    off_dir = os.path.join(brain, "local", "scheduler", "off")
    wrong = [f for f in files if not os.path.isfile(os.path.join(where, f)) or os.path.exists(os.path.join(off_dir, f))]
    wrong += [f for f in off if not os.path.isfile(os.path.join(off_dir, f)) or os.path.exists(os.path.join(where, f))]
    wrong += [f for f in files | off for p in (os.path.join(where, f), os.path.join(off_dir, f))
              if os.path.isfile(p) and "{{" in open(p, encoding="utf-16" if p.endswith(".xml") else "utf-8").read()]
    if wrong:
        print("FAILED: jobs not where the answers put them, or holding a token: %s" % wrong)
        sys.exit(1)
    print("jobs.json covers every scheduler file; the choice follows the answers on both systems; installed here: "
          "on %s, off %d" % (", ".join(on) or "none", len(off)))


def check_retire_old_task(install):
    """An upgrade removes the task an earlier install gave the same job, whether the new task was just created or
    was already there, and only when the old task runs from this brain (another brain on the machine may own the
    name); a delete that fails is left for the next install. schtasks is replaced by a fake, so this runs anywhere."""
    import subprocess as sp
    dest, old, new = "D:\\brains\\b1", "\\Brain\\brain-graph-fast", "\\BrainGraphFast5m"

    def xml(folder, enc="utf-16"):
        return ('<Exec><Command>wscript.exe</Command><Arguments>"%s\\local\\scheduler\\run_hidden.vbs" x'
                '</Arguments></Exec>' % folder).encode(enc)
    ours, other, longer = xml("D:\\brains\\b1"), xml("D:\\brains\\b2", "utf-8"), xml("D:\\brains\\b10", "utf-8")

    def fake(tasks, delete_rc=0):
        calls = []

        def run(cmd, **kw):
            calls.append((cmd[1], cmd[3]))
            if cmd[1] == "/query":
                x = tasks.get(cmd[3])
                return sp.CompletedProcess(cmd, 1 if x is None else 0, x or b"", b"")
            return sp.CompletedProcess(cmd, delete_rc, "", "Access is denied." if delete_rc else "")
        return run, calls

    q, qn, rm = ("/query", old), ("/query", new), ("/delete", old)
    kept, kept_new = "kept: not this brain's", "kept: the new task is not this brain's"
    # (label, tasks on the machine, delete rc, new task was already there, dest, result, schtasks calls)
    cases = [("an old copy of ours", {old: ours}, 0, False, dest, "removed", [q, rm]),
             ("no old task", {}, 0, False, dest, None, [q]),
             ("another brain's task", {old: other}, 0, False, dest, kept, [q]),
             ("a brain in a longer folder name", {old: longer}, 0, False, dest, kept, [q]),
             ("a delete that fails", {old: ours}, 1, False, dest, "kept: Access is denied.", [q, rm]),
             ("ours, the new task already ours", {old: ours, new: ours}, 0, True, dest, "removed", [qn, q, rm]),
             ("ours, the new task another brain's", {old: ours, new: other}, 0, True, dest, kept_new, [qn]),
             ("UTF-16 without a byte order mark", {old: xml("D:\\brains\\b1", "utf-16-le")}, 0, False, dest,
              "removed", [q, rm]),
             ("an XML-escaped folder name", {old: xml("D:\\brains\\a&amp;b", "utf-8")}, 0, False,
              "D:\\brains\\a&b", "removed", [q, rm])]
    for label, tasks, rc, was_there, d, want, want_calls in cases:
        run, calls = fake(tasks, rc)
        got = install.retire_old_task("BrainGraphFast5m", new, d, run=run, new_was_there=was_there)
        if got != want or calls != want_calls:
            print("FAILED: retiring the old task, %s: got %r with calls %s" % (label, got, calls))
            sys.exit(1)
    run, calls = fake({old: ours})
    if install.retire_old_task("BrainDream", "\\BrainDream", dest, run=run) is not None or calls:
        print("FAILED: a task with no earlier name looked one up")
        sys.exit(1)
    # the install loop calls it on both branches: already registered (checking the new task too), and just created
    src = open(install.__file__, encoding="utf-8").read()
    if (src.count("retire_old_task(name, tn, dest, new_was_there=True)") != 1
            or src.count("retire_old_task(name, tn, dest)") != 1):
        print("FAILED: the install loop does not retire the old task on both branches")
        sys.exit(1)
    print("old task names: removed when ours (created, or already registered and ours), kept when another "
          "brain's, when the registered new task is another brain's, or when the delete fails (%d cases)"
          % (len(cases) + 1))


def check_task_xml(brain, home, env):
    """Every Task Scheduler template parses, on any system; each names the creator's task or one of the package's own,
    under the name the installer registers; no spelling of the creator's own machine is left (.claude\\ paths, his
    {{USER}} token, his Python folder); and every launcher or script a task runs is in the installed brain. On Windows
    the installed copies (UTF-16) pass the same checks, and EVERY task is registered from its installed file under a
    throwaway name, disabled, queried and deleted (the CI runner is a throwaway machine; this never runs on a Mac)."""
    import xml.etree.ElementTree as ET
    sys.path.insert(0, os.path.join(PKG, "installer"))
    import install
    print("\n== task XML", flush=True)
    tdir = os.path.join(PKG, "installer", "schedulers", "windows")
    names = sorted(f for f in os.listdir(tdir) if f.endswith(".xml"))
    stems = {f[:-4] for f in names}
    if stems != CREATOR_TASKS | set(OWN_TASKS):
        print("FAILED: the task files are %s; expected %s" % (sorted(stems), sorted(CREATOR_TASKS | set(OWN_TASKS))))
        sys.exit(1)
    for s in sorted(stems):
        want = OWN_TASKS.get(s, "\\" + s)
        if install.task_name(s) != want:
            print("FAILED: %s.xml registers as %s, not %s" % (s, install.task_name(s), want))
            sys.exit(1)
    ns = {"t": TASK_NS}
    missing = []
    for f in names + ["run_graph.vbs"]:
        text = open(os.path.join(tdir, f), encoding="utf-8").read()
        for bad in (".claude\\", "{{USER}}", "Python314", "%USERPROFILE%\\brain-repo"):
            if bad in text:
                print("FAILED: %s still holds %s" % (f, bad))
                sys.exit(1)
        if f.endswith(".xml"):
            ET.parse(os.path.join(tdir, f))
            args = ET.parse(os.path.join(tdir, f)).getroot().find("t:Actions/t:Exec/t:Arguments", ns).text
            missing += ["%s: %s" % (f, p) for p in task_targets(args, brain, False) if not os.path.isfile(p)]
    if missing:
        print("FAILED: tasks name files the install does not have:\n  " + "\n  ".join(missing))
        sys.exit(1)
    print("templates parsed: %d, task names as the installer registers them, every target present" % len(names))
    check_retire_old_task(install)
    check_merge_env(install)
    check_uninstall_stops(install)
    if os.name != "nt":
        return
    sched = os.path.join(brain, "local", "scheduler")
    rg = os.path.join(brain, *install.VBS_PLACES["run_graph.vbs"], "run_graph.vbs")
    vbs = open(rg, encoding="utf-8").read()
    if "{{" in vbs or not re.search(r'py = "[A-Za-z]:\\[^"/]+\.exe"', vbs):
        print("FAILED: the installed run_graph.vbs holds a token or no Windows Python path")
        sys.exit(1)
    # the launcher itself runs: its read-only mode (run_graph.py status prints the last state and changes nothing),
    # hidden, with the run's exit code as the launcher's
    step("run_graph.vbs status", ["cscript.exe", "//B", "//Nologo", rg, "status"], env)
    ET.register_namespace("", TASK_NS)
    failed = []
    for f in names:
        root = ET.parse(os.path.join(sched, f)).getroot()
        args = root.find("t:Actions/t:Exec/t:Arguments", ns).text
        if "{{" in args or "/" + "Minds" + "/" in args:
            print("FAILED: %s still holds a token or a forward-slash path: %s" % (f, args))
            sys.exit(1)
        gone = [p for p in task_targets(args, brain, True) if not os.path.isfile(p)]
        if gone:
            print("FAILED: the installed %s runs files that are not there: %s" % (f, gone))
            sys.exit(1)
        # registered disabled: the task-wide Enabled (in Settings), which the creator's exports mostly leave out
        st = root.find("t:Settings", ns)
        en = st.find("t:Enabled", ns)
        if en is None:
            en = ET.SubElement(st, "{%s}Enabled" % TASK_NS)
        en.text = "false"
        copy = os.path.join(home, "task_test_%s" % f)
        with open(copy, "w", encoding="utf-16") as fh:
            fh.write('<?xml version="1.0" encoding="UTF-16"?>\n' + ET.tostring(root, encoding="unicode"))
        tn = "\\BrainTest\\bfa-%s-%d" % (f[:-4], os.getpid())
        try:
            r = subprocess.run(["schtasks", "/create", "/tn", tn, "/xml", copy], capture_output=True, text=True,
                               stdin=subprocess.DEVNULL)
            q = subprocess.run(["schtasks", "/query", "/tn", tn, "/v", "/fo", "LIST"], capture_output=True, text=True,
                               stdin=subprocess.DEVNULL) if r.returncode == 0 else r
        finally:
            subprocess.run(["schtasks", "/delete", "/tn", tn, "/f"], capture_output=True, stdin=subprocess.DEVNULL)
        left = subprocess.run(["schtasks", "/query", "/tn", tn], capture_output=True, stdin=subprocess.DEVNULL)
        if r.returncode or q.returncode or left.returncode == 0 or "Disabled" not in q.stdout:
            failed.append(f)
            print("%s: create %d, query %d, still there after delete: %s\n%s" % (
                f, r.returncode, q.returncode, left.returncode == 0, ((r.stderr or r.stdout) + q.stdout)[-800:]))
        else:
            print("%s: registered disabled, queried, deleted" % f)
    if failed:
        print("FAILED: %d of %d tasks: %s" % (len(failed), len(names), ", ".join(failed)))
        sys.exit(1)
    print("every task (%d) registered from its installed file, queried and deleted" % len(names))


def check_wake_views(brain, env):
    """Windows only: the installed wake (wake_brain.ps1 -Part 2) reads the newer of the two CURIOSITY.md copies, the
    one the Windows dream writes (local/brain-repo/01_ai_consciousness/brain) and the views folder's, each way round."""
    import time
    wake = os.path.join(brain, "local", "runtime", "wake_brain.ps1")
    views = os.path.join(brain, "local", "brain-views")
    dream = os.path.join(brain, "local", "brain-repo", "01_ai_consciousness", "brain")
    os.makedirs(views, exist_ok=True)
    made = []
    d = dream
    while not os.path.isdir(d):
        made.append(d)
        d = os.path.dirname(d)
    os.makedirs(dream, exist_ok=True)
    vp, dp = os.path.join(views, "CURIOSITY.md"), os.path.join(dream, "CURIOSITY.md")
    saved = open(vp, encoding="utf-8").read() if os.path.exists(vp) else None
    try:
        for newer, older, want in ((dp, vp, "from the dream folder"), (vp, dp, "from the views folder")):
            for p, words in ((vp, "from the views folder"), (dp, "from the dream folder")):
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write("# Curiosity\n\n- **[gap] a test line %s**\n" % words)
            now = time.time()
            os.utime(older, (now - 3600, now - 3600))
            os.utime(newer, (now, now))
            cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", wake,
                   "-Part", "2"]
            print("\n== wake -Part 2 reads the newer CURIOSITY.md (%s)\n$ %s" % (want, " ".join(cmd)), flush=True)
            r = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               stdin=subprocess.DEVNULL, timeout=300)
            text = r.stdout + r.stderr
            lines = [ln for ln in text.splitlines() if "a test line" in ln]
            print("\n".join(lines) or "(no curiosity line printed)", flush=True)
            if want not in text or r.returncode:
                print("\n".join(text.splitlines()[-25:]))
                print("FAILED: the wake did not read the CURIOSITY.md %s (exit %d)" % (want, r.returncode))
                sys.exit(1)
    finally:
        if saved is None:
            os.remove(vp)
        else:
            with open(vp, "w", encoding="utf-8") as fh:
                fh.write(saved)
        os.remove(dp)
        for d in made:   # only the folders this check made, deepest first
            os.rmdir(d)


def check_windows_ps_tests(brain, home, env):
    """Windows only: the framework's own PowerShell tests from the installed copy (tokens expanded). The compute
    governor's two .ps1 tests, and the dream sync's controls, which drive dream_git_sync.ps1 through powershell.exe on
    scratch repositories (each in the case that checks the current version, not the old-version controls)."""
    if os.name != "nt":
        return
    gov = os.path.join(brain, "local", "framework-tree", "governor", "tests")
    for t in sorted(f for f in os.listdir(gov) if f.endswith(".ps1")):
        step("governor test " + t, ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                    "-File", os.path.join(gov, t)], env, cwd=gov)
    rt = os.path.join(brain, "local", "runtime", "dreaming")
    # the dream passes its own folder to the sync (installer/sync_from_source.py PATCHES), and the script still parses
    rd = os.path.join(rt, "run_dream.ps1")
    if "-MachineryDir $base" not in open(rd, encoding="utf-8").read():
        print("FAILED: the installed run_dream.ps1 does not pass -MachineryDir to the sync")
        sys.exit(1)
    step("run_dream.ps1 parses", ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                                  "$t = $null; $e = $null; [void][System.Management.Automation.Language.Parser]::"
                                  "ParseFile('%s', [ref]$t, [ref]$e); if ($e.Count) { $e; exit 1 }" % rd], env)
    # every installed PowerShell script parses (before 7 Dec 2026 only run_dream.ps1 was parsed here)
    step("every installed .ps1 parses", ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                                         "$bad = 0; $n = 0; Get-ChildItem -LiteralPath '%s' -Recurse -File -Filter "
                                         "*.ps1 | ForEach-Object { $n++; $t = $null; $e = $null; [void][System."
                                         "Management.Automation.Language.Parser]::ParseFile($_.FullName, [ref]$t, "
                                         "[ref]$e); if ($e.Count) { $bad++; $_.FullName; $e | Select-Object -First 3 "
                                         "| ForEach-Object { '  ' + $_.Message } } }; \"$n scripts, $bad with parse "
                                         "errors\"; if ($bad) { exit 1 }" % brain], env)
    check_wake_views(brain, env)
    work = os.path.join(home, "sync_tests")
    py = [sys.executable, "-X", "utf8"]
    # the sync skips its worktree rebase when the temp folder's drive has under 40 GB free (its disk gate); GitHub's
    # Windows runner has about 29 GB on C: and more on the drive of RUNNER_TEMP, so the controls' temp folder goes there
    env = dict(env)
    if os.environ.get("RUNNER_TEMP"):
        tmp = os.path.join(os.environ["RUNNER_TEMP"], "bfa_sync_tmp")
        os.makedirs(tmp, exist_ok=True)
        env.update(TEMP=tmp, TMP=tmp)
    import shutil
    print("temp folder for the dream sync controls: %s, %d GB free" % (
        env.get("TEMP", ""), shutil.disk_usage(env.get("TEMP") or home).free // 2 ** 30))
    runs = [("test_dream_sync_dropback.py", [rt, os.path.join(work, "dropback"), "fixed"]),
            ("test_dream_sync_present.py", [rt, os.path.join(work, "present"), "moved"]),
            ("test_dream_confirm_commit.py", [rt, os.path.join(work, "confirm")]),
            ("test_push_with_resync_lease.py", []),
            ("test_clear_stale_index_lock.py", [])]
    runs += [("test_dream_sync_late_commits.py", [rt, os.path.join(work, "late_" + c), c])
             for c in ("replay_window", "prep_disjoint", "prep_clash", "prep_edit", "scene_0621")]
    for script, args in runs:
        step("dream sync " + " ".join([script] + args[2:]), py + [os.path.join(rt, script)] + args, env, cwd=rt)


def check_cluster_kit(brain, home, env):
    """brain.py kit setup cluster in the installed brain, then the kit's own tests from the installed copy. On Windows
    the kit's watcher task is written as UTF-16, parsed, registered disabled under a throwaway name and deleted; on
    the Mac its launchd job lands in the scratch home's LaunchAgents and is never loaded."""
    import xml.etree.ElementTree as ET
    step("kit setup cluster", [sys.executable, os.path.join(brain, "brain.py"), "kit", "setup", "cluster"], env)
    step("cluster kit tests from the installed copy",
         [sys.executable, os.path.join(brain, "brain-data", "tools", "test_cluster.py")], env, cwd=brain)
    if os.name != "nt":
        job = os.path.join(home, "Library", "LaunchAgents", "local.brain.clusterwatch.plist")
        if not os.path.isfile(job) or "{{" in open(job, encoding="utf-8").read():
            print("FAILED: %s missing or still holds a token" % job)
            sys.exit(1)
        print("kit job written: %s" % job)
        return
    xml = os.path.join(brain, "local", "scheduler", "brain-clusterwatch.xml")
    with open(xml, encoding="utf-16") as fh:
        text = fh.read()
    args = ET.fromstring(text.encode("utf-16")).find(
        "t:Actions/t:Exec/t:Arguments", {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}).text
    if "{{" in args or "/" + "Minds" + "/" in args:
        print("FAILED: the kit task still holds a token or a forward-slash path: %s" % args)
        sys.exit(1)
    copy = os.path.join(home, "kit_task_test.xml")
    with open(copy, "w", encoding="utf-16") as fh:
        fh.write(text.replace("<Enabled>true</Enabled>", "<Enabled>false</Enabled>"))
    tn = "\\BrainTest\\bfa-kit-test-%d" % os.getpid()
    try:
        step("register the kit task", ["schtasks", "/create", "/tn", tn, "/xml", copy], env)
    finally:
        subprocess.run(["schtasks", "/delete", "/tn", tn, "/f"], capture_output=True)
    print("kit task registered and deleted")


def check_fleet_kit(brain, home, env):
    """brain.py kit setup fleet, then the kit's tests from the installed copy (they run copies of the installed
    supervisor in a scratch folder against a fake codex). On the Mac the supervisor's launchd job lands in the scratch
    home's LaunchAgents and is never loaded; on Windows its task is written as UTF-16, parsed, registered disabled
    under a throwaway name and deleted. The kit reads 'not set up' with only the example manifest."""
    import plistlib
    import xml.etree.ElementTree as ET
    step("kit setup fleet", [sys.executable, os.path.join(brain, "brain.py"), "kit", "setup", "fleet"], env)
    sup = os.path.join(brain, "local", "runtime", "fleet", "supervisor", "supervisor.py")
    site = os.path.join(brain, "local", "fleet", "supervisor", "manifest.json")
    for p in (sup, site):
        if not os.path.isfile(p) or "{{" in open(p, encoding="utf-8").read():
            print("FAILED: %s missing or still holds a token" % p)
            sys.exit(1)
    step("fleet kit tests from the installed copy",
         [sys.executable, os.path.join(brain, "brain-data", "tools", "test_fleet_supervisor.py")], env, cwd=brain)
    if os.name != "nt":
        job = os.path.join(home, "Library", "LaunchAgents", "local.brain.fleet.supervisor.plist")
        if not os.path.isfile(job) or "{{" in open(job, encoding="utf-8").read():
            print("FAILED: %s missing or still holds a token" % job)
            sys.exit(1)
        with open(job, "rb") as fh:
            argv = plistlib.load(fh)["ProgramArguments"]
        if argv[1:] != [sup, "--manifest", site]:
            print("FAILED: the fleet job runs %s" % argv)
            sys.exit(1)
        print("fleet job written: %s" % job)
    else:
        xml = os.path.join(brain, "local", "scheduler", "brain-fleet-supervisor.xml")
        with open(xml, encoding="utf-16") as fh:
            text = fh.read()
        args = ET.fromstring(text.encode("utf-16")).find(
            "t:Actions/t:Exec/t:Arguments", {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}).text
        if "{{" in args or "/" + "Minds" + "/" in args or '"%s" "--manifest" "%s"' % (sup, site) not in args:
            print("FAILED: the fleet task holds a token, a forward-slash path or the wrong command: %s" % args)
            sys.exit(1)
        copy = os.path.join(home, "fleet_task_test.xml")
        with open(copy, "w", encoding="utf-16") as fh:
            fh.write(text.replace("<Enabled>true</Enabled>", "<Enabled>false</Enabled>"))
        tn = "\\BrainTest\\bfa-fleet-test-%d" % os.getpid()
        try:
            step("register the fleet task", ["schtasks", "/create", "/tn", tn, "/xml", copy], env)
            step("query it", ["schtasks", "/query", "/tn", tn, "/v", "/fo", "LIST"], env)
        finally:
            subprocess.run(["schtasks", "/delete", "/tn", tn, "/f"], capture_output=True)
        print("fleet task registered and deleted")
    out = step("feature list", [sys.executable, os.path.join(brain, "brain.py"), "feature", "list"], env)
    if not any(ln.startswith("fleet_supervisor_kit") and "not set up" in ln for ln in out):
        print("FAILED: the fleet kit should read 'not set up' with only the example manifest")
        sys.exit(1)


SCRIPT_EXT = (".py", ".ps1", ".vbs", ".sh", ".cmd")


def wired_scripts(path, home):
    """The script files one installed hook file names, as {full path: event}, and what is wrong with them. Read from
    each hook's command, args and commandWindows (enabled_if is a switch file, not a script). A `python -c` runpy entry
    is resolved from its bytes.fromhex(...) folder and the file it runs. Every path must be absolute and inside the
    scratch home (a '~' is the scratch home, never this process's own), and no install token may be left."""
    import shlex
    with open(path, encoding="utf-8") as fh:
        wiring = json.load(fh)
    wiring = wiring.get("hooks", wiring)
    found, bad = {}, []
    root = os.path.normcase(os.path.realpath(home)) + os.sep
    for event, groups in wiring.items():
        for g in groups:
            for h in g.get("hooks", []):
                parts = []
                for key in ("command", "commandWindows"):
                    s = h.get(key) or ""
                    if "{{" in s:
                        bad.append("%s %s: a token is left: %s" % (event, key, s[:120]))
                    m = re.search(r"bytes\.fromhex\('([0-9a-fA-F]+)'\).*?'([A-Za-z0-9_]+\.py)'", s)
                    if m:
                        parts.append(os.path.join(bytes.fromhex(m.group(1)).decode("utf-8"), m.group(2)))
                        continue
                    try:
                        parts += [x.strip('"\'') for x in shlex.split(s, posix=False)]
                    except ValueError:
                        bad.append("%s %s: cannot be split: %s" % (event, key, s[:120]))
                for a in h.get("args") or []:
                    if "{{" in str(a):
                        bad.append("%s args: a token is left: %s" % (event, a))
                    parts.append(str(a))
                for p in parts:
                    if not p.lower().endswith(SCRIPT_EXT):
                        continue
                    if p.startswith("~"):
                        p = home + p[1:]
                    if not os.path.isabs(p):
                        bad.append("%s: not a full path: %s" % (event, p))
                        continue
                    if not (os.path.normcase(os.path.realpath(p)) + os.sep).startswith(root):
                        bad.append("%s: outside the scratch home: %s" % (event, p))
                    found.setdefault(p, event)
    for p, event in sorted(found.items()):
        if not os.path.isfile(p):
            bad.append("%s: missing: %s" % (event, p))
    return found, bad


def check_wired_scripts(brain, home, when):
    """Every script the installed hook wiring names exists in the scratch install: the dispatcher's list, the Claude
    settings wiring the installer generates and the Codex wiring it generates. A floor on the count keeps the check from
    passing on an empty or unread file. Then a control: with one wired script taken away the check must fail."""
    print("\n== wired scripts exist (%s)" % when, flush=True)
    files = ((os.path.join(brain, "local", "runtime", "dreaming", "hook_dispatch_list.json"), 50),
             (os.path.join(brain, "framework", "bootstrap", "settings.hooks.generated.json"), 4),
             (os.path.join(brain, "framework", "bootstrap", "hooks.codex.generated.json"), 20))
    failed = False
    for path, floor in files:
        found, bad = wired_scripts(path, home)
        if len(found) < floor:
            bad.append("only %d scripts named, expected at least %d" % (len(found), floor))
        print("%s: %d scripts named, %d problems" % (os.path.relpath(path, brain), len(found), len(bad)))
        for b in bad[:30]:
            print("  " + b)
        failed = failed or bool(bad)
    if failed:
        print("FAILED: the installed hook wiring names scripts the install does not have")
        sys.exit(1)
    # the control: take one dispatched script away and the check must name it
    victim = os.path.join(brain, "local", "runtime", "dreaming", "push_reminder.py")
    os.rename(victim, victim + ".control")
    try:
        _, bad = wired_scripts(files[0][0], home)
    finally:
        os.rename(victim + ".control", victim)
    if not any("missing" in b and b.endswith("push_reminder.py") for b in bad):
        print("FAILED: the control did not fail: with push_reminder.py gone the check reported %s" % bad[:3])
        sys.exit(1)
    print("control: with push_reminder.py taken away the check names it")


def hook_out(script, payload, env):
    """Run one installed hook as the dispatcher would (the payload on stdin) and return what it printed."""
    r = subprocess.run([sys.executable, script], input=json.dumps(payload), env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60)
    return r.stdout.strip()


def check_new_switches(brain, env):
    """The four off switches the package adds (GPU refusal, voice guard, effort guard, verify gate): the GPU refusal is
    off after a default install and refuses again when turned on; each switch is a flag file the feature command
    writes and removes, and a hook whose flag is present prints nothing."""
    rt = os.path.join(brain, "local", "runtime", "dreaming")
    feat = [sys.executable, os.path.join(brain, "brain.py"), "feature"]
    gpu = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": brain,
           "tool_input": {"command": "python3 -c \"import torch; d = torch.device('cuda')\""}}
    sense = os.path.join(rt, "compute_sense.py")
    if not os.path.isfile(os.path.join(rt, "GPU_REFUSAL_OFF")):
        print("FAILED: the GPU refusal should be off after a default install")
        sys.exit(1)
    if "deny" in hook_out(sense, gpu, env):
        print("FAILED: the GPU refusal refused while off")
        sys.exit(1)
    step("GPU refusal on", feat + ["on", "gpu_refusal"], env)
    if '"deny"' not in hook_out(sense, gpu, env):
        print("FAILED: the GPU refusal did not refuse a CUDA command while on")
        sys.exit(1)
    step("GPU refusal off", feat + ["off", "gpu_refusal"], env)
    print("GPU refusal: off by default, refuses when on")
    for fid, flag in (("voice_guard", "VOICE_GUARD_OFF"), ("effort_guard", "EFFORT_GUARD_OFF"),
                      ("codex_profile_hooks", "CODEX_PROFILE_HOOKS_OFF")):
        step("%s off" % fid, feat + ["off", fid], env)
        if not os.path.isfile(os.path.join(rt, flag)):
            print("FAILED: %s off wrote no %s" % (fid, flag))
            sys.exit(1)
        step("%s on" % fid, feat + ["on", fid], env)
        if os.path.exists(os.path.join(rt, flag)):
            print("FAILED: %s on left %s" % (fid, flag))
            sys.exit(1)
    top = "m" + "ax"        # built here so no guard reads this file as a launch
    quiet = [
        ("verify_gate.py", {"hook_event_name": "Stop", "session_id": "t", "transcript_path": "",
                            "last_assistant_message": "Fixed it and proved the theorem."}),
        ("voice_guard_hook.py", {"hook_event_name": "PreToolUse", "tool_name": "Write",
                                 # outside any Temp folder, which the guard skips on Windows; nothing is written
                                 "tool_input": {"file_path": os.path.join(os.path.splitdrive(brain)[0] + os.sep,
                                                                          "bfa_voice_test", "README.md"),
                                                "content": "We delve into a remarkably novel result.\n"}}),
        ("effort_guard.py", {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                             "tool_input": {"command": "claude -p --effort %s hello" % top}}),
        ("codex_profile_hooks.py", {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                                    "tool_input": {"command": "codex exec --disable hooks hello"}}),
    ]
    # the control: with no flag the voice guard and the effort guard refuse these same calls (the verify gate needs a
    # real transcript to hold a stop, so only its quiet side is checked)
    for script, payload in quiet[1:]:
        if '"deny"' not in hook_out(os.path.join(rt, script), payload, env):
            print("FAILED: %s did not refuse its test call with no off flag" % script)
            sys.exit(1)
    for flag in ("VERIFY_GATE_OFF", "VOICE_GUARD_OFF", "EFFORT_GUARD_OFF", "CODEX_PROFILE_HOOKS_OFF"):
        with open(os.path.join(rt, flag), "w") as fh:
            fh.write("test\n")
    for script, payload in quiet:
        out = hook_out(os.path.join(rt, script), payload, env)
        if out:
            print("FAILED: %s printed with its off flag present: %s" % (script, out[:200]))
            sys.exit(1)
    for flag in ("VERIFY_GATE_OFF", "VOICE_GUARD_OFF", "EFFORT_GUARD_OFF", "CODEX_PROFILE_HOOKS_OFF"):
        os.remove(os.path.join(rt, flag))
    print("off switches: each hook is quiet with its flag present")


def check_fix_reports(brain, env):
    """The install wrote the fix-report choice: off (the answers have none) and the repository of this clone's origin
    remote, read here on its own; then the fix-report test (tests/install/test_fix_reports.py: scrubbing, de-duplication,
    the rate limit, the modes, with a fake gh)."""
    try:
        with open(os.path.join(brain, "local", "fix_reports", "config.json"), encoding="utf-8") as fh:
            cfg = json.load(fh)
    except (OSError, ValueError) as e:
        print("FAILED: the install wrote no readable local/fix_reports/config.json (%s)" % e)
        sys.exit(1)
    r = subprocess.run(["git", "-C", PKG, "remote", "get-url", "origin"], capture_output=True, text=True)
    m = re.search(r"github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?/*$", r.stdout.strip()) if r.returncode == 0 else None
    want = "%s/%s" % (m.group(1), m.group(2)) if m else None
    if cfg.get("mode") != "off" or cfg.get("repo") != want:
        print("FAILED: fix reports should be off with repository %s, the config says %s" % (want, cfg))
        sys.exit(1)
    print("fix reports: off, repository %s (from this clone's remote)" % want)
    # the agent instructions the install rendered tell an agent to report a bug it fixed in a package file
    home = os.path.dirname(os.path.dirname(brain))      # <home>/<brain_parent>/<brain_name>
    try:
        with open(os.path.join(home, ".claude", "CLAUDE.md"), encoding="utf-8") as fh:
            ci = fh.read()
    except OSError as e:
        ci = ""
        print("could not read the rendered CLAUDE.md: %s" % e)
    want_cmd = os.path.join(brain, "brain.py").replace(os.sep, "/")
    if "brain.py report" not in ci or "{{" in ci or want_cmd.replace(home.replace(os.sep, "/"), "~") not in ci:
        print("FAILED: the rendered ~/.claude/CLAUDE.md should name %s report, with every token filled" % want_cmd)
        sys.exit(1)
    step("fix reports", [sys.executable, os.path.join(PKG, "tests", "install", "test_fix_reports.py")], env)


def check_cards(brain, env):
    """brain.py cards install from a card export named by BFA_CARDS_EXPORT: a folder store/export_cards.py --export
    writes, or the release file (CI downloads release cards-v1); without it this step is skipped. Then a second
    install refuses, and the installed math_recall finds a card in the new store."""
    export = os.environ.get("BFA_CARDS_EXPORT")
    if not export:
        print("cards: skipped (no BFA_CARDS_EXPORT)")
        return
    cmd = [sys.executable, os.path.join(brain, "brain.py"), "cards", "install", export]
    step("cards install", cmd, env)
    r = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if r.returncode == 0 or "never replaced" not in r.stdout:
        print("FAILED: a second cards install should refuse: %s" % r.stdout[-300:])
        sys.exit(1)
    with open(os.path.join(brain, "settings_env.generated.json"), encoding="utf-8") as fh:
        senv = json.load(fh)
    senv = senv.get("env", senv)
    renv = dict(env, **{k: str(v) for k, v in senv.items()})
    out = step("recall from the new store", [sys.executable, os.path.join(brain, "local", "runtime", "dreaming",
                                                                          "math_recall.py"), "Chernoff bound"], renv)
    if not any("Chernoff" in ln for ln in out):
        print("FAILED: math_recall found no Chernoff card in the installed store")
        sys.exit(1)
    # the install activates the store's artifact policy; without it the math hook refuses every card that declares
    # an artifact, so the hook itself must serve a card here, not only recall
    if not os.path.isfile(os.path.join(brain, "local", "population", "artifact_policy.json")):
        print("FAILED: cards install left no artifact_policy.json beside the store")
        sys.exit(1)
    ev = json.dumps({"prompt": "What does the Chernoff bound say about a sum of independent bounded random variables?",
                     "session_id": "install-test-cards-hook", "hook_event_name": "UserPromptSubmit"})
    h = subprocess.run([sys.executable, "-s", os.path.join(brain, "local", "runtime", "dreaming", "math_sense.py")],
                       input=ev, env=renv, capture_output=True, text=True, timeout=300)
    served = (json.loads(h.stdout).get("hookSpecificOutput", {}).get("additionalContext", "")
              if h.stdout.strip().startswith("{") else "")
    if "claim_" not in served:
        print("FAILED: the math hook served no card from the installed store: %s %s"
              % (h.stdout[-300:], h.stderr[-300:]))
        sys.exit(1)
    print("cards: installed, policy activated, a second install refused, recall and the math hook find a shipped card")


PROBE = """---
id: bfa-landing-probe
name: "Landing probe for a fresh install"
claim: "A one-entry test card written by a person lands in a store built from the package's card export"
kind: observation
status: provisional
origin: mine
project: bfa-landing-test
created: %s
---

A test card with no mathematics. It checks that a new user can write a card with the remember writer and land it
through the installed ingest; the Ising low-temperature expansion is named only to give it one link.

## Evidence

The install test's own ingest run.

## Links

- related: [[math:masters.statistical-mechanics:ising-low-temperature-expansion]] — a shipped card, to test that a link resolves
"""


def check_landing(brain, env):
    """A new user's card lands on the store the card export built, as the remember and digest skills land one: the
    remember writer builds the bundle, digest_bundle checks it, and the skill's own landing line runs
    (math_transport_land.py ingest, which lands through bin/ingest on the Mac and brain.py ingest on Windows). The ledger says ingested, the store has one more card, recall finds it by
    its title, and the derived indexes are not left pending."""
    import datetime
    import sqlite3
    if not os.environ.get("BFA_CARDS_EXPORT"):
        print("landing: skipped (no BFA_CARDS_EXPORT)")
        return
    with open(os.path.join(brain, "settings_env.generated.json"), encoding="utf-8") as fh:
        senv = json.load(fh)
    senv = senv.get("env", senv)
    renv = dict(env, **{k: str(v) for k, v in senv.items()})
    renv["MATH_RECALL_SERVER_DISABLE"] = "1"
    today = datetime.date.today().isoformat()
    bd = os.path.join(brain, "brain-data")
    store = os.path.join(brain, "local", "population", "brain.sqlite3")
    drafts = os.path.join(bd, "inbox", "remember-drafts", "bfa-landing-test-%s-landing-probe" % today)
    os.makedirs(drafts, exist_ok=True)
    with open(os.path.join(drafts, "bfa-landing-probe.md"), "w", encoding="utf-8") as fh:
        fh.write(PROBE % today)
    tools = os.path.join(bd, "tools")
    step("remember writer", [sys.executable, os.path.join(tools, "remember_bundle.py"), "--drafts", drafts,
                             "--project", "bfa-landing-test", "--unit", "landing-probe", "--date", today], renv)
    name = "bundle_%s-research-bfa-landing-test-landing-probe.json" % today
    bundle = os.path.join(bd, "inbox", "masters-brain", name)
    if not os.path.isfile(bundle):
        print("FAILED: the remember writer wrote no %s" % bundle)
        sys.exit(1)
    step("bundle check", [sys.executable, os.path.join(tools, "digest_bundle.py"), "check", bundle], renv)
    con = sqlite3.connect("file:%s?mode=ro" % store.replace(os.sep, "/"), uri=True)
    before = con.execute("select count(*) from nodes").fetchone()[0]
    con.close()
    # the skills' landing line: the landing tool holds the memory transport, runs one ingest through the launcher
    # (bin/ingest on the Mac, brain.py ingest on Windows) and records landed.jsonl
    land = [sys.executable, os.path.join(brain, "local", "runtime", "dreaming", "math_transport_land.py"), "ingest",
            bundle, "--push"]
    out = step("ingest", land, renv)
    if not any(("LANDED %s" % name) in ln for ln in out):
        print("FAILED: the landing tool did not say LANDED %s" % name)
        sys.exit(1)
    con = sqlite3.connect("file:%s?mode=ro" % store.replace(os.sep, "/"), uri=True)
    after = con.execute("select count(*) from nodes").fetchone()[0]
    con.close()
    with open(os.path.join(brain, "local", "population", "integration_ledger.jsonl"), encoding="utf-8") as fh:
        last = json.loads(fh.read().strip().splitlines()[-1])
    if last.get("status") != "ingested" or after != before + 1:
        print("FAILED: the probe did not land (ledger %s, cards %d -> %d)" % (last.get("status"), before, after))
        sys.exit(1)
    with open(os.path.join(brain, "local", "population", "derived_indexes.refresh.json"), encoding="utf-8") as fh:
        refresh = json.load(fh)
    if refresh.get("status") != "refreshed" or any(r.get("returncode") != 0 for r in refresh.get("runs") or [{}]):
        print("FAILED: the derived indexes were not refreshed: %s" % json.dumps(refresh)[:400])
        sys.exit(1)
    out = step("recall the landed card", [sys.executable, os.path.join(brain, "local", "runtime", "dreaming",
                                                                       "math_recall.py"),
                                          "Landing probe for a fresh install"], renv)
    if not any("Landing probe" in ln for ln in out):
        print("FAILED: math_recall did not find the landed card")
        sys.exit(1)
    # the reader under the store's own policy (local_store) must serve the card this brain just landed, with its
    # artifact hashed; the same card under a rootless_public_export policy built from the same inventory is refused,
    # which is why the install activates local_store and not the creator's public-import profile
    probe = ("import json, sys\n"
             "sys.path.insert(0, sys.argv[1])\n"
             "import sqlite3\n"
             "from math_brain.artifact_policy import load_policy, ArtifactPolicy\n"
             "from math_brain.current_note import read_current_note, NoteReadError\n"
             "db = sys.argv[2]\n"
             "con = sqlite3.connect('file:%s?mode=ro' % db, uri=True)\n"
             "nid = [r[0] for r in con.execute(\"select id from nodes where title like 'Landing probe%' \"\n"
             "       \"and metadata_json like '%artifact_path%'\")]\n"
             "con.close()\n"
             "own = load_policy(db)\n"
             "pub = ArtifactPolicy(own.path, 'rootless_public_export', own.store, None, own.inventory,\n"
             "                     own.manifest_sha256, own.inventory_sha256)\n"
             "out = {'profile': own.profile, 'ids': len(nid)}\n"
             "if nid:\n"
             "    out['own'] = read_current_note(db, nid[0], artifact_policy=own)['artifact']['verification']\n"
             "    try:\n"
             "        out['public'] = read_current_note(db, nid[0], artifact_policy=pub)['artifact']['verification']\n"
             "    except NoteReadError as exc:\n"
             "        out['public'] = 'refused:%s' % exc\n"
             "print(json.dumps(out))\n")
    r = subprocess.run([sys.executable, "-s", "-c", probe, os.path.join(brain, "src"), store], env=renv,
                       capture_output=True, text=True, timeout=120)
    got = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 and r.stdout.strip() else {}
    if got.get("profile") != "local_store" or got.get("ids", 0) < 1 or got.get("own") != "HASH_MATCHED" \
            or got.get("public") != "refused:local_artifact_in_rootless_profile":
        print("FAILED: the landed card under the store's policy: %s %s" % (r.stdout[-300:], r.stderr[-300:]))
        sys.exit(1)
    print("landing: a new card landed (%d -> %d cards), indexes refreshed, recall finds it, the reader serves it "
          "under local_store (artifact hash matched) and a rootless policy would refuse it" % (before, after))


def check_transport_backlog(brain, home, env):
    """The drafter's backlog line as installed: the dispatcher list wires transport_backlog_hook.py for /remember and
    /digest, the drafter and the landing tool keep no install token, the hook names the waiting bundles of a scratch
    inbox and the one command, and the drafter's health line runs (the switch stays off in the package)."""
    import shutil
    import tempfile
    rt = os.path.join(brain, "local", "runtime", "dreaming")
    with open(os.path.join(rt, "hook_dispatch_list.json"), encoding="utf-8") as fh:
        lst = json.load(fh)
    ups = json.dumps(lst.get("UserPromptSubmit", []))
    skill = json.dumps([m for m in lst.get("PreToolUse", []) if m.get("matcher") == "Skill"])
    if "transport_backlog_hook.py" not in ups or "transport_backlog_hook.py" not in skill:
        print("FAILED: the dispatcher list does not wire transport_backlog_hook.py for prompts and the Skill tool")
        sys.exit(1)
    for name in ("math_transport_draft.py", "math_transport_land.py", "transport_backlog_hook.py"):
        with open(os.path.join(rt, name), encoding="utf-8") as fh:
            if "{{" in fh.read():
                print("FAILED: %s keeps an install token" % name)
                sys.exit(1)
    if os.path.exists(os.path.join(rt, "MATH_TRANSPORT_DRAFT_ON")):
        print("FAILED: the package switched the drafter on")
        sys.exit(1)
    tmp = tempfile.mkdtemp(prefix="bfa_backlog_")
    try:
        bd = os.path.join(tmp, "brain-data")
        os.makedirs(os.path.join(bd, "inbox", "masters-brain"))
        with open(os.path.join(bd, "inbox", "masters-brain", "bundle_2026-01-01-research-x-t-a.json"), "w") as fh:
            fh.write("{}")
        e = dict(env, BRAIN_DATA_DIR=bd, MATH_TRANSPORT_LAND_INTEGRATION_LEDGER=os.path.join(tmp, "il.jsonl"),
                 MATHBRAIN_STORE=os.path.join(tmp, "brain.sqlite3"))
        r = subprocess.run([sys.executable, "-s", "-B", os.path.join(rt, "transport_backlog_hook.py")],
                           input=json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "/remember x"}),
                           capture_output=True, text=True, env=e, timeout=120)
        if "1 card bundle(s) wait in the inbox" not in r.stdout or "ingest-all" not in r.stdout:
            print("FAILED: the installed backlog hook said %r" % (r.stdout + r.stderr)[-300:])
            sys.exit(1)
        r = subprocess.run([sys.executable, "-s", "-B", os.path.join(rt, "math_transport_draft.py"), "status"],
                           capture_output=True, text=True, env=e, timeout=300)
        if r.returncode or not r.stdout.startswith("math transport drafter: off;"):
            print("FAILED: the drafter's health line: %r" % (r.stdout + r.stderr)[-300:])
            sys.exit(1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("transport backlog: hook wired and checked, health line runs, drafter off")


def check_card_link_explorer(brain, home, env):
    """The card-link explorer as installed: the agent definition in ~/.claude/agents with its tokens expanded, the
    switch on, the PostToolUse entry in the dispatcher list and the SubagentStart entry in settings.json; the hook
    offers the explorer after two card reads and hands it the cards at its start; and, on a store with cards, the
    writer checks, lands and undoes one link between two cards the store does not join."""
    import sqlite3
    rt = os.path.join(brain, "local", "runtime", "dreaming")
    agent = os.path.join(home, ".claude", "agents", "card-link-explorer.md")
    if not os.path.isfile(agent):
        print("FAILED: no %s" % agent)
        sys.exit(1)
    with open(agent, encoding="utf-8") as fh:
        text = fh.read()
    writer = os.path.join(rt, "card_link_write.py")
    if "{{" in text or "card_link_write.py" not in text or not os.path.isfile(writer):
        print("FAILED: the explorer's definition keeps a token or names no installed writer")
        sys.exit(1)
    if not os.path.isfile(os.path.join(rt, "CARD_LINK_EXPLORER_ON")):
        print("FAILED: CARD_LINK_EXPLORER_ON is not on after the install")
        sys.exit(1)
    with open(os.path.join(rt, "hook_dispatch_list.json"), encoding="utf-8") as fh:
        if "card_link_explorer_hook.py" not in fh.read():
            print("FAILED: the dispatcher list does not wire card_link_explorer_hook.py")
            sys.exit(1)
    # without merge_settings the hooks are written beside the brain, not into settings.json
    hooks = os.path.join(home, ".claude", "settings.json")
    if not os.path.isfile(hooks):
        hooks = os.path.join(brain, "framework", "bootstrap", "settings.hooks.generated.json")
    with open(hooks, encoding="utf-8") as fh:
        starts = json.dumps(json.load(fh).get("hooks", {}).get("SubagentStart", []))
    if "card_link_explorer_hook.py start" not in starts:
        print("FAILED: %s has no SubagentStart entry for the explorer" % hooks)
        sys.exit(1)
    hook = os.path.join(rt, "card_link_explorer_hook.py")
    ids = ["claim_" + c * 64 for c in ("a", "b")]

    def read(i):
        out = "[card] Probe card %s  (id: %s; claim)\n    text\n" % (i[-1], i)
        return {"hook_event_name": "PostToolUse", "session_id": "bfa-test", "tool_name": "Bash",
                "tool_input": {"command": "python math_recall.py --id %s" % i[:16]},
                "tool_response": {"stdout": out, "stderr": "", "interrupted": False}}
    run = lambda mode, ev: subprocess.run([sys.executable, hook, mode], input=json.dumps(ev), env=env,
                                          capture_output=True, text=True, timeout=60).stdout
    first, second = run("post", read(ids[0])), run("post", read(ids[1]))
    start = run("start", {"hook_event_name": "SubagentStart", "session_id": "bfa-test", "agent_id": "t",
                          "agent_type": "card-link-explorer"})
    if first.strip() or "card-link-explorer" not in second or ids[1] not in start:
        print("FAILED: the card-read offer or the start hand-over: %r / %r / %r" % (first[:100], second[:200],
                                                                                  start[:200]))
        sys.exit(1)
    try:
        os.remove(os.path.join(rt, "card_link_explorer", "bfa-test.json"))
    except OSError:
        pass
    store = os.path.join(brain, "local", "population", "brain.sqlite3")
    if not os.path.isfile(store):
        print("card-link explorer: installed and wired, offer and start checked (no store, no landing)")
        return
    con = sqlite3.connect("file:%s?mode=ro" % store.replace(os.sep, "/"), uri=True)
    pair = con.execute("select a.id, b.id from nodes a, nodes b where a.kind = 'claim' and b.kind = 'claim' and "
                       "a.id < b.id and not exists (select 1 from edges e where (e.source_id = a.id and e.target_id = "
                       "b.id) or (e.source_id = b.id and e.target_id = a.id) or e.target_id in (a.id, b.id) and "
                       "e.kind = 'supersedes') limit 1").fetchone()
    before = con.execute("select count(*) from edges").fetchone()[0]
    con.close()
    if not pair:
        print("card-link explorer: installed and wired, offer and start checked (no unlinked pair to land)")
        return
    links = os.path.join(home, "bfa_links.json")
    with open(links, "w", encoding="utf-8") as fh:
        json.dump({"by": "install test", "links": [{"source": pair[0], "target": pair[1], "kind": "semantic_association",
                                                    "why": "install test link, undone at once by the same test"}]}, fh)
    step("link check", [sys.executable, writer, "check", links], env)
    out = step("link land", [sys.executable, writer, "land", links], env)
    rec = next((ln.split("undo ", 1)[1].split(" --why")[0].strip() for ln in out if ln.startswith("LANDED 1 of 1")), "")
    con = sqlite3.connect("file:%s?mode=ro" % store.replace(os.sep, "/"), uri=True)
    after = con.execute("select count(*) from edges").fetchone()[0]
    con.close()
    if not rec or after != before + 1:
        print("FAILED: the link writer did not land the test link (%d -> %d edges)" % (before, after))
        sys.exit(1)
    step("link undo", [sys.executable, writer, "undo", rec, "--why", "the install test's own link"], env)
    print("card-link explorer: installed and wired, offer and start checked, one link landed and undone")


def main():
    home = tempfile.mkdtemp(prefix="bfa_home_")
    os.makedirs(os.path.join(home, "work"))
    answers = {"system": "windows" if os.name == "nt" else "mac", "home": home, "brain_parent": "Minds",
               "brain_name": "testbrain", "project_dir": os.path.join(home, "work"), "timezone": "UTC",
               "partner_name": "the tester", "gh_owner": "example", "merge_settings": False}
    # Windows: the task XML files are written into the brain folder. Never load_jobs here: HOME points at the
    # scratch folder, so the installer would take it for the real home.
    # On the Mac, the interview's suggestion (an empty "jobs" map: the core three on, the rest off): their plists land
    # in the scratch home's LaunchAgents and are never loaded, the rest in the brain's local/scheduler/off.
    if os.name == "nt":
        answers["install_jobs"] = True
    else:
        answers["jobs"] = {}
    ans = os.path.join(home, "answers.json")
    json.dump(answers, open(ans, "w", encoding="utf-8"))
    # the caller's own brain settings (MATHBRAIN_*, BRAIN_*) would point the installed copy at a live store
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MATHBRAIN_", "BRAIN_"))}
    env.update(HOME=home, USERPROFILE=home, PYTHONUTF8="1")
    fake_log = None
    if os.name != "nt":
        # launchd is one per user, and this Mac may run a brain with the same job labels: everything here sees a fake
        # launchctl that knows no job and refuses every change, and logs each call
        fake_bin, fake_log = os.path.join(home, "fakebin"), os.path.join(home, "fake_launchctl.log")
        os.makedirs(fake_bin)
        with open(os.path.join(fake_bin, "launchctl"), "w") as fh:
            fh.write('#!/bin/sh\necho "$@" >> "%s"\ncase "$1" in\n  print) echo "Could not find service" >&2; '
                     'exit 113;;\n  list) exit 0;;\n  *) echo "fake launchctl: $1 refused" >&2; exit 1;;\nesac\n'
                     % fake_log)
        os.chmod(os.path.join(fake_bin, "launchctl"), 0o755)
        env["PATH"] = fake_bin + os.pathsep + env.get("PATH", "")
    brain = os.path.join(home, "Minds", "testbrain")
    step("dry run", [sys.executable, INSTALL, ans], env)
    if os.path.exists(brain):
        print("FAILED: the dry run wrote %s" % brain)
        sys.exit(1)
    out = step("install", [sys.executable, INSTALL, ans, "--apply"], env)
    # not merged into settings.json here: the two suggested settings say they are not set up
    for k in ("advisor: not set up", "prompt suggestions: not set up"):
        if not any(ln.startswith(k) for ln in out):
            print("FAILED: the install did not say %r" % k)
            sys.exit(1)
    out = step("smoke tests from the installed copy",
               [sys.executable, os.path.join("framework", "scripts", "smoke_framework.py")], env, cwd=brain)
    print("smoke: %s" % (out[-1] if out else "?"))
    check_wired_scripts(brain, home, "after install")
    check_windows_hook_paths(brain, env)
    check_settings_merge(env)
    check_switched_hooks(brain, env)
    with open(os.path.join(brain, "settings_env.generated.json"), encoding="utf-8") as fh:
        g = json.load(fh)
        if g.get("autoCompactWindow") != 300000 or g.get("advisorModel") != "fable" or \
                g.get("promptSuggestionEnabled") is not False:
            print("FAILED: settings_env.generated.json should carry autoCompactWindow 300000, advisorModel fable and "
                  "promptSuggestionEnabled false by default: %s" % {k: v for k, v in g.items() if k != "env"})
            sys.exit(1)
    check_new_switches(brain, env)
    check_fix_reports(brain, env)
    check_cards(brain, env)
    check_landing(brain, env)
    check_card_link_explorer(brain, home, env)
    check_transport_backlog(brain, home, env)
    check_jobs(brain, home)
    check_task_xml(brain, home, env)
    check_windows_ps_tests(brain, home, env)
    check_cluster_kit(brain, home, env)
    step("kit setup ghdata", [sys.executable, os.path.join(brain, "brain.py"), "kit", "setup", "ghdata"], env)
    step("ghdata kit tests from the installed copy",
         [sys.executable, os.path.join(brain, "tools", "ghdata", "test_ghdata.py")], env, cwd=brain)
    out = step("kit setup lean", [sys.executable, os.path.join(brain, "brain.py"), "kit", "setup", "lean"], env)
    for f in ("lean-toolchain", "lakefile.toml", "lake-manifest.json"):
        if not os.path.isfile(os.path.join(brain, "local", "lean_verify", f)):
            print("FAILED: the Lean kit did not write %s" % f)
            sys.exit(1)
    out = step("feature list", [sys.executable, os.path.join(brain, "brain.py"), "feature", "list"], env)
    if not any(ln.startswith("lean_kit") and "not set up" in ln for ln in out):
        print("FAILED: the Lean kit should read 'not set up' with no Mathlib built")
        sys.exit(1)
    # the Codex and Gemini kits merge into the scratch home's runtime settings; every script a merged hook names must
    # exist in the installed brain, and a second setup adds nothing
    for k, f in (("codex", os.path.join(home, ".codex", "hooks.json")), ("gemini", os.path.join(home, ".gemini", "settings.json"))):
        step("kit setup " + k, [sys.executable, os.path.join(brain, "brain.py"), "kit", "setup", k], env)
        text = open(f, encoding="utf-8").read()
        scripts = set(re.findall(r"dreaming[\\/]+([A-Za-z0-9_]+\.py)", text))
        missing = [x for x in scripts if not os.path.isfile(os.path.join(brain, "local", "runtime", "dreaming", x))]
        if not scripts or missing or "{{" in text:
            print("FAILED: %s names %d scripts, missing %s, tokens left: %s" % (f, len(scripts), missing, "{{" in text))
            sys.exit(1)
        again = step("kit setup %s again" % k, [sys.executable, os.path.join(brain, "brain.py"), "kit", "setup", k], env)
        if not any("0 hook group(s) added" in ln for ln in again):
            print("FAILED: a second kit setup %s added hooks again" % k)
            sys.exit(1)
        print("%s: %d scripts named, all present" % (f, len(scripts)))
    out = step("feature list", [sys.executable, os.path.join(brain, "brain.py"), "feature", "list"], env)
    for k in ("codex_kit", "gemini_kit"):
        if not any(ln.startswith(k) and " on " in ln for ln in out):
            print("FAILED: %s should read on after its setup" % k)
            sys.exit(1)
    check_fleet_kit(brain, home, env)
    check_wired_scripts(brain, home, "after the kit setups")
    step("doctor", [sys.executable, os.path.join(brain, "brain.py"), "doctor"], env)
    # the check a user runs on a real install: every wired hook on its event, the jobs, memory and recall, the mesh,
    # the self-tests and an uninstall dry run, from the installed copy (no live Claude session in CI)
    step("install check (verify_install.py)", [sys.executable, os.path.join(PKG, "tests", "install",
                                                                            "verify_install.py"),
                                               "--brain", brain, "--home", home],
         dict(env, MATH_RECALL_SERVER_DISABLE="1"))
    import hashlib
    import shutil
    rec_path = os.path.join(brain, "install_record.json")
    with open(rec_path, encoding="utf-8") as fh:
        recorded = json.load(fh)["files"]
    # the skill and command folders the install and the kits made: the uninstall must not leave them empty
    cl_roots = [os.path.join(home, ".claude", d) for d in ("skills", "commands")]
    sub_before = [os.path.join(r, d) for r in cl_roots if os.path.isdir(r) for d in os.listdir(r)
                  if os.path.isdir(os.path.join(r, d))]
    if not sub_before:
        print("FAILED: no skill or command folder under %s before the uninstall, so the empty-folder check could not "
              "fail" % os.path.join(home, ".claude"))
        sys.exit(1)
    # the control for the processes: a sleeper started from a script inside the brain folder must be stopped, a decoy
    # from outside it (still in the scratch home) must not; the dry run stops neither
    sleeper_src = "import time\ntime.sleep(900)\n"
    inside = os.path.join(brain, "local", "runtime", "bfa_uninstall_sleeper.py")
    outside = os.path.join(home, "bfa_uninstall_decoy.py")
    for p in (inside, outside):
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(sleeper_src)
    procs = []
    try:
        procs = [subprocess.Popen([sys.executable, p], stdin=subprocess.DEVNULL) for p in (inside, outside)]
        sleeper, decoy = procs
        out = step("uninstall dry run", [sys.executable, INSTALL, "--uninstall", brain], env)
        said = [ln for ln in out if ln.startswith("process ")]
        if sleeper.poll() is not None or decoy.poll() is not None or \
                not any(("process %d: would be stopped" % sleeper.pid) in ln for ln in said) or \
                any(("process %d:" % decoy.pid) in ln for ln in said):
            print("FAILED: the uninstall dry run should name the sleeper %d and not the decoy %d, and stop neither: %s"
                  % (sleeper.pid, decoy.pid, said))
            sys.exit(1)
        step("uninstall", [sys.executable, INSTALL, "--uninstall", brain, "--apply"], env)
        try:
            sleeper.wait(timeout=15)
        except subprocess.TimeoutExpired:
            print("FAILED: the uninstall left the sleeper %d running from the brain folder" % sleeper.pid)
            sys.exit(1)
        if decoy.poll() is not None:
            print("FAILED: the uninstall stopped the decoy %d, which runs from outside the brain folder" % decoy.pid)
            sys.exit(1)
        print("uninstall: stopped the process run from the brain folder, left the one outside it")
    finally:
        for p in procs:      # only this test's own children
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    p.kill()
        if os.path.exists(inside):
            os.remove(inside)
    if fake_log:
        calls = open(fake_log, encoding="utf-8").read().split("\n") if os.path.exists(fake_log) else []
        changes = [c for c in calls if c.split(" ")[0] in ("bootout", "bootstrap", "load", "unload")]
        looked = [c for c in calls if c.startswith("print ")]
        if changes or len(looked) < 10:
            print("FAILED: launchctl (the fake) was asked to change %s, and looked up %d labels" % (changes, len(looked)))
            sys.exit(1)
    empty = [dp for r in cl_roots if os.path.isdir(r) for dp, dn, fn in os.walk(r) if dp != r and not dn and not fn]
    if empty:
        print("FAILED: the uninstall left empty folders: %s" % empty[:10])
        sys.exit(1)
    print("uninstall: no empty skill or command folder left (%d there before, %d still there: %s)"
          % (len(sub_before), sum(os.path.isdir(p) for p in sub_before),
             ", ".join(os.path.relpath(p, home) for p in sub_before[:6])))
    left = [os.path.join(r, f) for r, _, fs in os.walk(brain) for f in fs if "__pycache__" not in r]
    print("\nfiles left in the brain folder after uninstall: %d" % len(left))
    for p in left[:20]:
        print("  " + os.path.relpath(p, brain))
    # what the uninstall must take: every file the install recorded and nothing has changed since, and the record.
    # Files a run wrote after the install (logs, indexes, kit state) and files changed since may stay.
    missed = [p for p, h in recorded.items()
              if os.path.isfile(p) and hashlib.sha256(open(p, "rb").read()).hexdigest() == h]
    if missed or os.path.exists(rec_path):
        print("FAILED: the uninstall left %d unchanged installed files%s, e.g. %s" % (
            len(missed), " and its record" if os.path.exists(rec_path) else "", missed[:5]))
        print("the scratch install stays for a look: %s" % home)
        sys.exit(1)
    print("uninstall: all %d recorded files that were unchanged are gone" % len(recorded))
    shutil.rmtree(home, ignore_errors=True)    # the scratch home is this test's own (mkdtemp above)
    return 0


if __name__ == "__main__":
    sys.exit(main())
