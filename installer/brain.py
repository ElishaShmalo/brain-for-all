"""The user's command for an installed brain.

    python <brain folder>/brain.py feature list
    python <brain folder>/brain.py feature on <id>
    python <brain folder>/brain.py feature off <id>
    python <brain folder>/brain.py cards install <card export folder, or its .tar.gz release file>
    python <brain folder>/brain.py ingest --only masters-brain      land the inbox's bundles (bin/ingest on both systems)
    python <brain folder>/brain.py his <tool> [args]               one library tool on this store (bin/his)
    python <brain folder>/brain.py doctor
    python <brain folder>/brain.py fix-reports [off|ask|auto|collect]   show or change how fix reports go out
    python <brain folder>/brain.py report "<title>" --details "<text>" [--error "<text>"] [--fix "<text>"]
                                         [--file <package file>] [--yes]
    python <brain folder>/brain.py report list | report send [--yes]

A fix report tells the package's GitHub repository about a bug the brain met in one of the package's files and fixed
locally. It goes out as a public issue, scrubbed first (home folder, user, brain and partner names, secret-looking
lines), and only as the user chose at install (local/fix_reports/config.json): off (the default), ask, auto or collect.

A feature is flipped through the switch it already has (features.json, copied into the brain folder at install):
a flag file, a line in DREAM_STEPS_OFF.txt (keyed by the dream step's name), or on Windows the scheduled task
disabled or enabled. Settings keys are not flipped yet. Every flip is logged to <brain folder>/local/feature_log.jsonl.
A feature with no switch this tool can flip says so and changes nothing; the doctor lists those answers again.
"""
import io
import json
import re
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SYSTEM = "windows" if os.name == "nt" else "mac"


def load():
    with io.open(os.path.join(HERE, "features.json"), encoding="utf-8") as f:
        return json.load(f)


def place(p):
    """<brain> and <rt> placeholders to this brain folder."""
    p = p.replace("<rt>", os.path.join(HERE, "local", "runtime")).replace("<brain>", HERE)
    return os.path.normpath(os.path.expanduser(p))


def flag_state(sw):
    path = place(sw["path"].split(",")[0].strip())
    present = os.path.exists(path)
    off_when = "present" if "present" in sw.get("off", "").split(",")[0] else "absent"
    on = (not present) if off_when == "present" else present
    return path, on, off_when


def settings_path():
    return os.path.join(os.path.expanduser("~"), ".claude", "settings.json")


def site_filled(path):
    """A kit is set up once its site file is there and no value is still a <placeholder>, the rule the kits' own
    tools apply."""
    def walk(v):
        if isinstance(v, dict):
            return all(walk(x) for x in v.values())
        if isinstance(v, list):
            return all(walk(x) for x in v)
        return not (isinstance(v, str) and v.startswith("<") and v.endswith(">"))
    try:
        return walk(json.load(io.open(path, encoding="utf-8")))
    except (OSError, ValueError):
        return False


def state(f):
    if f.get("site_file") and not site_filled(place(f["site_file"])):
        return "not set up"
    if f.get("ready_file") and not os.path.isfile(place(f["ready_file"])):
        return "not set up"
    if f.get("ready_text"):         # the ready file must also name this brain (a runtime's own settings file)
        try:
            body = io.open(place(f["ready_file"]), encoding="utf-8").read().replace(chr(92), "/")
        except OSError:
            body = ""
        if place(f["ready_text"]).replace(chr(92), "/") not in body:
            return "not set up"
    sw = f["switch"].get(SYSTEM, {})
    kind = sw.get("kind", "")
    if "flag file" in kind and sw.get("path"):
        return "on" if flag_state(sw)[1] else "off"
    if kind == "dream step":
        return "off" if dream_line(sw.get("step") or f["id"]) else "on"
    if kind == "tool":
        return "on"
    return "?"


def dream_off_file():
    return os.path.join(HERE, "local", "runtime", "dreaming", "DREAM_STEPS_OFF.txt")


def dream_line(step):
    """The DREAM_STEPS_OFF.txt line for a step, keyed as run_dream.py reads it: by the step's name."""
    try:
        for ln in io.open(dream_off_file(), encoding="utf-8"):
            p = [x.strip() for x in ln.split("|")]
            if len(p) >= 2 and p[0] == step and p[1] in ("off", "report"):
                return ln
    except OSError:
        pass
    return None


def flip(f, want_on):
    sw = f["switch"].get(SYSTEM, {})
    kind = sw.get("kind", "")
    if "flag file" in kind and sw.get("path"):
        path, on, off_when = flag_state(sw)
        if on == want_on:
            return "already %s" % ("on" if on else "off")
        make = (off_when == "present") != want_on
        if make:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            io.open(path, "w").close()
        else:
            os.remove(path)
        return "%s %s" % ("created" if make else "removed", path)
    if kind == "dream step":
        step = sw.get("step") or f["id"]
        p = dream_off_file()
        lines = io.open(p, encoding="utf-8").read().splitlines() if os.path.exists(p) else []
        lines = [l for l in lines if l.split("|")[0].strip() != step]
        if not want_on:
            lines.append("%s | off | switched off with brain.py feature off %s, %s" % (step, f["id"],
                                                                                      time.strftime("%Y-%m-%d")))
        io.open(p, "w", encoding="utf-8").write("\n".join(lines) + "\n")
        return "DREAM_STEPS_OFF.txt updated (%s)" % step
    if kind == "scheduled task" and SYSTEM == "windows" and sw.get("job"):
        # the row's documented off: the task disabled (its name is the first word of "job", registered at the root
        # of the scheduler as the creator's export names it)
        import subprocess
        tn = "\\" + sw["job"].split()[0]
        r = subprocess.run(["schtasks", "/change", "/tn", tn, "/enable" if want_on else "/disable"],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r.returncode:
            return "no switch this tool can flip now: task %s not changed (%s); register the jobs, then run this " \
                   "again" % (tn, ((r.stderr or r.stdout) or "").strip())
        return "task %s %s" % (tn, "enabled" if want_on else "disabled")
    return "no switch this tool can flip (%s); see features.json" % (kind or "none")


def doctor():
    """One line per check: the install's own parts, then every feature with its state and whether its files are
    here. Prints and exits 0 when nothing is broken, 1 otherwise."""
    bad = 0

    def line(ok, what, detail=""):
        nonlocal bad
        bad += 0 if ok in (True, None) else 1
        print("%-5s %-46s %s" % ({True: "ok", False: "FAIL", None: "--"}[ok], what, detail))

    rt = os.path.join(HERE, "local", "runtime", "dreaming")
    line(sys.version_info >= (3, 11), "Python 3.11 or newer", sys.version.split()[0])
    line(os.path.isdir(rt), "runtime installed", rt)
    line(os.path.isfile(os.path.join(rt, "hook_dispatch.py")), "hook dispatcher present")
    try:
        wired = "hook_dispatch.py" in io.open(settings_path(), encoding="utf-8").read()
    except OSError:
        wired = False
    line(wired if wired else None, "hooks wired in ~/.claude/settings.json",
         "" if wired else "not merged: hooks generated beside it, merge by hand or reinstall with merge_settings")
    line(os.path.isdir(os.path.join(HERE, "memory")), "memory folder", os.path.join(HERE, "memory"))
    store = os.path.join(HERE, "local", "population", "brain.sqlite3")
    line(True if os.path.isfile(store) else None, "math store", store if os.path.isfile(store) else
         "none yet: brain.py cards install <card export folder>")
    try:
        import psutil  # noqa: F401
        has_psutil = True
    except ImportError:
        has_psutil = False
    line(True if has_psutil else None, "psutil (optional)", "present" if has_psutil else
         "missing: the Lean kit and the fleet supervisor kit need it; the rest of the brain runs without it")
    try:
        import fitz  # noqa: F401  (PyMuPDF)
        has_fitz = True
    except ImportError:
        has_fitz = False
    line(True if has_fitz else None, "PyMuPDF (optional)", "present" if has_fitz else
         "missing: the paper-writing hooks read a paper's compiled PDF with it and say so when it is absent; "
         "install it for the Python the hooks run with: %s -m pip install pymupdf" % sys.executable)
    # the scheduled jobs (jobs.json, copied in by the install): which ones the install wrote where the scheduler reads
    # them; the others wait in local/scheduler/off
    try:
        answers = json.load(io.open(os.path.join(HERE, "answers.json"), encoding="utf-8"))
    except (OSError, ValueError):
        answers = {}
    home = os.path.abspath(os.path.expanduser(answers.get("home") or "~"))
    try:
        manifest = json.load(io.open(os.path.join(HERE, "jobs.json"), encoding="utf-8"))["jobs"]
    except (OSError, ValueError, KeyError):
        manifest = [{"id": "dream", "core": True, "mac": ["local.brain.dream.plist"], "windows": ["BrainDream.xml"]}]

    def written(fn):
        if SYSTEM == "mac":
            try:
                return HERE.replace(os.sep, "/") in io.open(os.path.join(home, "Library", "LaunchAgents", fn),
                                                            encoding="utf-8").read()
            except OSError:
                return False
        return os.path.isfile(os.path.join(HERE, "local", "scheduler", fn))
    rows = [j for j in manifest if j.get(SYSTEM)]
    on = [j["id"] for j in rows if all(written(f) for f in j[SYSTEM])]
    off = [j for j in rows if j["id"] not in on]
    core_off = [j["id"] for j in off if j.get("core")]
    line(True if on and not core_off else None, "scheduled jobs on", ", ".join(on) if on else
         "none: the dream, the governor and the recall keeper do not run on a schedule")
    if off:
        od = os.path.join(HERE, "local", "scheduler", "off")
        how = ("to turn one on: cp %s/<file> ~/Library/LaunchAgents/ && launchctl bootstrap gui/$(id -u) "
               "~/Library/LaunchAgents/<file>" % od if SYSTEM == "mac" else
               'to turn one on: schtasks /create /tn "<task name>" /xml "%s\\<file>" (the task names are in the '
               "package's installer/schedulers/windows/README.md)" % od)
        line(None, "scheduled jobs off%s" % (" (core: %s)" % ", ".join(core_off) if core_off else ""),
             "%s; %s" % (", ".join("%s (%s)" % (j["id"], ", ".join(j[SYSTEM])) for j in off), how))
    # answers the install could not apply (feature_log.jsonl keeps every flip and what came of it)
    last = {}
    try:
        for ln in io.open(os.path.join(HERE, "local", "feature_log.jsonl"), encoding="utf-8"):
            try:
                e = json.loads(ln)
            except ValueError:
                continue
            if e.get("feature"):
                last[e["feature"]] = e
    except OSError:
        pass
    rows = {f["id"]: f for f in load()["features"]}
    for fid, e in sorted(last.items()):
        if "no switch this tool can flip" in str(e.get("result", "")) and e.get("to") != rows.get(fid, {}).get("state"):
            line(None, "%s: '%s' not applied" % (fid, e.get("to")), "set it by hand (features.json, switch)")
    line(None, "fix reports", fix_reports_state())
    for f in load()["features"]:
        st = state(f)
        missing = [e for e in f.get("evidence", []) if not e.startswith(("~", "docs/", "kits/"))
                   and "<" not in e and not os.path.exists(os.path.join(HERE, e.split(":")[0].split(" ")[0]))]
        shown = st if st != "?" else ("not set up" if f.get("state") == "not set up" else "state not read here")
        line(False if missing and st == "on" else None, "%s (%s)" % (f["id"], shown),
             ("missing: " + ", ".join(missing[:2])) if missing else "")
    return 1 if bad else 0


def package_dir():
    try:
        with io.open(os.path.join(HERE, "install_record.json"), encoding="utf-8") as f:
            return json.load(f)["package"]
    except (OSError, ValueError, KeyError):
        return None


def short_path(p):
    """The 8.3 short form of an existing Windows path, or p itself when there is none."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        n = ctypes.windll.kernel32.GetShortPathNameW(p, buf, len(buf))
        return buf.value if 0 < n < len(buf) else p
    except Exception:
        return p


def merge_hook_file(hf, to_path, tok, kd, answers):
    """Render a runtime's hook wiring (a template in the brain or in the kit) and merge it into that runtime's own
    settings file, as the framework installer does for Codex: tokens expanded, forward slashes off Windows and no
    commandWindows lines there, a Windows Python path with a space in its 8.3 form (the Codex hook host refuses a
    quoted executable). Hooks already present are kept and nothing is added twice. The settings file is backed up
    first and the backup kept (uninstall never touches it). Returns (path, "created" | "changed" | None)."""
    import shutil
    src = to_path(hf["template"]) if hf["template"].startswith("<brain>") else os.path.join(kd, hf["template"])
    t = dict(tok)
    t["{{DREAMING}}"] = os.path.join(HERE, "local", "runtime", "dreaming").replace(os.sep, "/")
    t["{{BRAIN}}"] = HERE.replace(os.sep, "/")
    dreaming = os.path.join(HERE, "local", "runtime", "dreaming")
    t["{{ERROR_GRAPH_HEX}}"] = os.path.join(dreaming, "error_graph").encode("utf-8").hex()
    py = t["{{PYTHON}}"]
    if os.name == "nt" and " " in py:
        short = short_path(py.replace("/", "\\")).replace("\\", "/")
        t["{{PYTHON}}"] = short if " " not in short else py
    text = io.open(src, encoding="utf-8").read()
    for k, v in t.items():
        text = text.replace(k, v)
    wiring = json.loads(text)
    # a hook whose script this package leaves out is dropped: a runtime would run it, fail, and could read the
    # failure's exit code as a refusal
    gone = []
    for event, groups in wiring.get("hooks", {}).items():
        for g in groups:
            keep = []
            for h in g.get("hooks", []):
                names = re.findall(r"dreaming[\\/]+([A-Za-z0-9_]+\.py)", h.get("command", "") + h.get("commandWindows", ""))
                if any(not os.path.isfile(os.path.join(dreaming, n)) for n in names):
                    gone.append("%s %s" % (event, ", ".join(sorted(set(names)))))
                    continue
                keep.append(h)
            g["hooks"] = keep
        groups[:] = [g for g in groups if g.get("hooks")]
    for x in gone:
        print("  left out (not in this package): " + x)
    for groups in wiring.get("hooks", {}).values():
        for g in groups:
            for h in g.get("hooks", []):
                if os.name != "nt":
                    h.pop("commandWindows", None)
                    if "-c " not in h.get("command", ""):
                        h["command"] = h.get("command", "").replace("\\", "/")
    dst = to_path(hf["to"])
    cur = {}
    if os.path.exists(dst):
        raw = io.open(dst, encoding="utf-8").read()
        if raw.strip():
            cur = json.loads(raw)       # a broken settings file stops here, before anything is written
    have = cur.setdefault("hooks", {})

    def key(h):
        return (h.get("command"), tuple(h.get("args") or ()))

    added = 0
    for event, groups in wiring.get("hooks", {}).items():
        mine = have.setdefault(event, [])
        present = {key(h) for g in mine for h in g.get("hooks", [])}
        for g in groups:
            if all(key(h) in present for h in g.get("hooks", [])):
                continue
            mine.append(g)
            present.update(key(h) for h in g.get("hooks", []))
            added += 1
    print("%s: %d hook group(s) added" % (dst, added))
    if not added:
        return dst, None
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    how = "created"
    if os.path.exists(dst):
        how = "changed"
        bak = dst + ".bak-" + time.strftime("%Y%m%d-%H%M%S")
        shutil.copy2(dst, bak)
        print("  backup: %s (uninstall leaves the merged file and this backup)" % bak)
    io.open(dst, "w", encoding="utf-8", newline="\n").write(json.dumps(cur, indent=2) + "\n")
    return dst, how


def kit(argv):
    """kit list | kit setup <name>: copy a kit into this brain (tokens expanded), wire its hooks into the installed
    hook list (a dated backup first, nothing added twice), write its scheduled job, and leave its site file to be
    filled (the kit stays 'not set up' until it is: the kit's SETUP.md is what Claude walks the user through)."""
    import shutil
    pkg = package_dir()
    if not pkg or not os.path.isdir(os.path.join(pkg, "kits")):
        print("the package folder this brain was installed from is not found (install_record.json)")
        return 2
    kits = sorted(d for d in os.listdir(os.path.join(pkg, "kits")) if os.path.isfile(os.path.join(pkg, "kits", d, "kit.json")))
    if argv[:1] == ["list"] or not argv:
        for k in kits:
            print(k)
        return 0
    if argv[0] != "setup" or len(argv) < 2 or argv[1] not in kits:
        print("brain.py kit list | brain.py kit setup <%s>" % "|".join(kits))
        return 2
    kd = os.path.join(pkg, "kits", argv[1])
    spec = json.load(io.open(os.path.join(kd, "kit.json"), encoding="utf-8"))
    sys.path.insert(0, os.path.join(pkg, "installer"))
    import install
    answers = json.load(io.open(os.path.join(HERE, "answers.json"), encoding="utf-8"))
    home = os.path.abspath(os.path.expanduser(answers.get("home") or "~"))
    tok = install.tokens(answers, home)

    def to_path(p):
        p = p.replace("<brain>", HERE)
        return os.path.join(home, p[2:]) if p.startswith("~/") else p

    made = []

    def put(src, dst):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if not os.path.exists(dst):
            made.append(dst)
        try:
            text = io.open(src, encoding="utf-8").read()
            io.open(dst, "w", encoding="utf-8").write(install.expand(text, tok))
        except UnicodeDecodeError:
            shutil.copy2(src, dst)
        print("  " + dst)

    print("copying the %s kit:" % argv[1])
    for s, d in spec.get("files", {}).items():
        sp, dp = os.path.join(kd, s), to_path(d)
        if os.path.isdir(sp):
            for r, _, fs in os.walk(sp):
                for fn in fs:
                    if "__pycache__" not in r:
                        put(os.path.join(r, fn), os.path.join(dp, os.path.relpath(os.path.join(r, fn), sp)))
        elif os.path.isfile(sp):
            put(sp, dp)
    site = to_path(spec["site_file"]) if spec.get("site_file") else None
    if site and not os.path.exists(site):
        put(os.path.join(kd, spec["site_example"]), site)
    hl = os.path.join(HERE, "local", "runtime", "dreaming", "hook_dispatch_list.json")
    if spec.get("hooks") and os.path.isfile(hl):
        lst = json.load(io.open(hl, encoding="utf-8"))
        added = 0
        for h in spec["hooks"]:
            script = os.path.join(HERE, h["script"])
            entries = lst.setdefault(h["event"], [])
            # compared as paths, not inside json.dumps (which doubles every Windows backslash)
            norm = os.path.normcase(os.path.normpath(script))
            if any(os.path.normcase(os.path.normpath(str(x))) == norm for e in entries for hk in e.get("hooks", [])
                   for x in [hk.get("command", "")] + list(hk.get("args") or [])):
                continue
            entries.append({"matcher": h.get("matcher", ".*"),
                            "hooks": [{"type": "command", "command": answers.get("python") or sys.executable,
                                       "args": ["-s", script], "timeout": 60}]})
            added += 1
        if added:
            made.append(hl + ".bak_" + time.strftime("%Y%m%d_%H%M%S"))
            shutil.copy2(hl, made[-1])
            io.open(hl, "w", encoding="utf-8").write(json.dumps(lst, indent=1))
        print("hooks wired: %d added" % added)
    changed = []
    for hf in spec.get("hook_files", []):
        dst, how = merge_hook_file(hf, to_path, tok, kd, answers)
        if how == "created":
            made.append(dst)        # a file the kit made: uninstall removes it while unchanged
        elif how == "changed":
            changed.append(dst)     # the user's own file: never removed
    job = (spec.get("jobs") or {}).get(SYSTEM) or {}
    if SYSTEM == "mac" and job.get("template"):
        put(os.path.join(kd, job["template"]), to_path(job["to"]))
        # launchd does not make a job's log folder, and a job whose log folder is missing never starts
        try:
            import plistlib
            pl = plistlib.load(open(to_path(job["to"]), "rb"))
        except Exception:
            pl = {}
        for k in ("StandardOutPath", "StandardErrorPath"):
            if pl.get(k):
                os.makedirs(os.path.dirname(pl[k]), exist_ok=True)
        print("  load it when the site file is filled: launchctl bootstrap gui/$(id -u) " + to_path(job["to"]))
    if SYSTEM == "windows" and job.get("template"):
        # as the install writes its own tasks: backslash paths, XML-escaped values, UTF-16; the hidden launcher
        # beside it when the install did not write the scheduler folder
        dst = os.path.normpath(to_path(job["to"]))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        vbs = os.path.join(os.path.dirname(dst), "run_hidden.vbs")
        if not os.path.exists(vbs):
            put(os.path.join(pkg, "installer", "schedulers", "windows", "run_hidden.vbs"), vbs)
        body = io.open(os.path.join(kd, job["template"]), encoding="utf-8").read()
        body = install.expand(body, install.windows_xml_tokens(tok)).replace('encoding="UTF-8"', 'encoding="UTF-16"', 1)
        if not os.path.exists(dst):
            made.append(dst)
        io.open(dst, "w", encoding="utf-16", newline="\r\n").write(body)
        print("  " + dst)
        print('  register it when the site file is filled: schtasks /create /tn "%s" /xml "%s"' % (job["task"], dst))
    # what the kit made goes into the install record, so uninstall removes it like the rest (a file changed since,
    # such as the filled site file, stays)
    rec_path = os.path.join(HERE, "install_record.json")
    rec = json.load(io.open(rec_path, encoding="utf-8"))
    rec["files"].update({p: install.sha(p) for p in made if os.path.isfile(p)})
    rec["changed_not_owned"] = sorted(set(rec.get("changed_not_owned", [])) | set(changed))
    io.open(rec_path, "w", encoding="utf-8").write(json.dumps(rec, indent=1))
    for mod in spec.get("needs_modules", []):
        try:
            __import__(mod)
        except ImportError:
            print("missing: the Python module %s, which this kit needs; install it for the Python the kit runs with "
                  "(%s -m pip install %s)" % (mod, sys.executable, mod))
    if site:
        print("next: fill %s (the kit's SETUP.md walks through it); until then the kit says 'not set up'" % site)
    else:
        print("next: the kit's SETUP.md (%s); until %s exists the kit says 'not set up'"
              % (os.path.join(kd, spec.get("setup", "SETUP.md")), to_path(spec.get("ready_file", "?"))))
    log = os.path.join(HERE, "local", "feature_log.jsonl")
    io.open(log, "a", encoding="utf-8").write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                                          "kit": argv[1], "to": "setup"}) + "\n")
    return 0


def cards(argv):
    """brain.py cards install <export folder>: build this brain's math store from a card export (the folder
    store/export_cards.py --export writes: one JSONL file per table and MANIFEST.json with their sha256). Every file
    is checked against the manifest first; the store is built beside its place and moved there only when the
    library's own replay and its digest check pass. An existing store is never replaced.

    The install also writes the export's artifact inventory into the store and activates the store's artifact policy
    (local_store, root local/artifacts, where the launcher lands artifacts): without a policy the math hook refuses
    every card that declares an artifact. brain.py cards activate <the same export> does that step alone, for a store
    installed before it existed."""
    if len(argv) != 2 or argv[0] not in ("install", "activate"):
        print("usage: brain.py cards install <export folder or .tar.gz>\n"
              "       brain.py cards activate <the export the store was installed from>")
        return 2
    import hashlib
    src = os.path.abspath(os.path.expanduser(argv[1]))
    if os.path.isfile(src) and src.endswith((".tar.gz", ".tgz")):
        # the release file (docs/CARDS.md): unpacked into a scratch folder beside the store, every member checked to
        # stay inside it, then installed as a folder
        import shutil
        import tarfile
        import tempfile
        os.makedirs(os.path.join(HERE, "local"), exist_ok=True)
        tmp = tempfile.mkdtemp(prefix="cards_", dir=os.path.join(HERE, "local"))
        try:
            with tarfile.open(src, "r:gz") as tf:
                for m in tf.getmembers():
                    dest = os.path.abspath(os.path.join(tmp, m.name))
                    if not (m.isfile() or m.isdir()) or not dest.startswith(os.path.abspath(tmp) + os.sep):
                        print("refused: %s holds %s, which is not a plain file inside the archive" % (src, m.name))
                        return 1
                if hasattr(tarfile, "data_filter"):
                    tf.extractall(tmp, filter="data")
                else:
                    tf.extractall(tmp)
            found = [r for r, _, fs in os.walk(tmp) if "MANIFEST.json" in fs]
            if len(found) != 1:
                print("not a card export: %s holds %d MANIFEST.json files" % (src, len(found)))
                return 1
            return cards([argv[0], found[0]])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    target = os.path.join(HERE, "local", "population", "brain.sqlite3")
    if argv[0] == "install" and os.path.exists(target):
        print("a math store is already at %s; it is never replaced (move it away first to install these cards)"
              % target)
        return 1
    if argv[0] == "activate" and not os.path.exists(target):
        print("no math store at %s to activate; install one with brain.py cards install" % target)
        return 1
    try:
        with io.open(os.path.join(src, "MANIFEST.json"), encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError) as exc:
        print("not a card export (no readable MANIFEST.json in %s): %s" % (src, exc))
        return 1
    for table, digest in sorted(manifest.get("digests", {}).items()):
        p = os.path.join(src, table + ".jsonl")
        data = open(p, "rb").read() if os.path.isfile(p) else b""
        if hashlib.sha256(data).hexdigest() != digest:
            print("FAIL %s does not match the export's manifest; nothing was installed" % p)
            return 1
    for p in (os.path.join(HERE, "src"), os.path.join(HERE, "tools")):
        if p not in sys.path:
            sys.path.insert(0, p)
    import export_store  # noqa: E402 - the library's own export code, in <brain>/tools
    import import_store  # noqa: E402
    from pathlib import Path
    if argv[0] == "activate":
        return activate_artifacts(target, src)
    spellings = export_store.home_spellings(None, private={})
    rows = {}
    for table in export_store.TABLES:
        text = export_store.read_table(table, Path(src))
        rows[table] = [{k: export_store.detokenise(v, spellings) for k, v in json.loads(line).items()}
                       for line in text.splitlines() if line.strip()]
    part = target + ".part"
    if os.path.exists(part):
        os.remove(part)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    import_store.build_db(Path(part), rows)
    nodes_bad, manifests_bad = import_store.digest_failures(Path(part))
    if nodes_bad or manifests_bad:
        os.remove(part)
        print("FAIL %d cards and %d bundles do not match their digests; nothing was installed"
              % (len(nodes_bad), len(manifests_bad)))
        return 1
    os.replace(part, target)
    counts = manifest.get("counts", {})
    print("math store installed: %s (%.0f MB): %d cards, %d claims, %d links"
          % (target, os.path.getsize(target) / 1e6, counts.get("nodes", 0), counts.get("claims", 0),
             counts.get("edges", 0)))
    return activate_artifacts(target, src)


def activate_artifacts(target, src):
    """Write the export's artifact inventory into the store (import_store.write_inventory: one sealed generation,
    named by the digest of its rows; writing it again adds nothing) and activate the store's artifact policy with
    tools/activate_artifact_generation.py, which recounts the rows against that digest before it writes
    <store folder>/artifact_policy.json. The profile is local_store with root local/artifacts, the folder the
    launcher lands artifacts in, so this brain's own cards can land."""
    import subprocess
    import import_store  # noqa: E402
    from pathlib import Path
    sha, n, counts = import_store.write_inventory(Path(target), Path(src))
    root = os.path.join(HERE, "local", "artifacts")
    os.makedirs(root, exist_ok=True)
    cmd = [sys.executable, "-B", os.path.join(HERE, "tools", "activate_artifact_generation.py"),
           "--policy", os.path.join(os.path.dirname(target), "artifact_policy.json"), "--store", target,
           "--profile", "local_store", "--artifact-root", root, "--inventory-table", "--expected-sha256", sha,
           "--manifest", os.path.join(src, "MANIFEST.json")]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([os.path.join(HERE, "src")] + (
        [os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else [])))
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if r.returncode != 0:
        print("FAIL the artifact policy was not activated (%s); the math hook refuses cards that declare an "
              "artifact until brain.py cards activate <this export> succeeds" % (r.stdout.strip() or r.stderr.strip())[-300:])
        return 1
    print("artifact policy activated: %d inventory rows, %d of them for cards missing from the export's artifact "
          "list (inventory %s)" % (n, counts.get("not_in_export", 0), sha[:12]))
    return 0


def store_env():
    """What brain-data/env.sh and bin/ingest set, in Python, so the library's tools run on this brain's store on
    both systems: every store path pinned to this brain folder, HOME moved to brain-data/sandbox_home, and the
    bundle spec in the inbox, where the integrator reads it."""
    import shutil
    bd = os.path.join(HERE, "brain-data")
    sandbox = os.path.join(bd, "sandbox_home")
    os.makedirs(sandbox, exist_ok=True)
    link = os.path.join(sandbox, "math-brain-build")
    if not os.path.lexists(link):
        try:
            os.symlink(HERE, link)
        except OSError:     # Windows without the symlink right: math_note then reads MATHBRAIN_STORE
            pass
    spec = os.path.join(bd, "inbox", "BUNDLE_SPEC.md")
    shipped = next((p for p in (os.path.join(bd, n) for n in ("BUNDLE_SPEC.md", "bundle_spec.md"))
                    if os.path.isfile(p)), None)
    if not os.path.exists(spec) and shipped:
        os.makedirs(os.path.dirname(spec), exist_ok=True)
        shutil.copy2(shipped, spec)
    env = dict(os.environ)
    env.update({"BRAIN_DATA": bd, "MATH_BRAIN_OURS": HERE, "MATH_BRAIN_BUILD": HERE, "MATHBRAIN_BUILD": HERE,
                "MATHBRAIN_BUILD_SRC": os.path.join(HERE, "src"),
                "MATHBRAIN_STORE": os.path.join(HERE, "local", "population", "brain.sqlite3"),
                "MATH_BRAIN_INBOX": os.path.join(bd, "inbox"),
                "MATH_BRAIN_DRAFT_INBOX": os.path.join(bd, "inbox", "masters-brain"),
                "HOME": sandbox, "USERPROFILE": sandbox, "MATH_STRENGTH_NOLOG": "1"})
    return env


def run_store_tool(argv, ingest):
    """brain.py ingest [args]: bin/ingest (the launcher, one integrator pass); brain.py his <tool> [args]: bin/his
    (one of the library's tools, by its path inside this brain folder)."""
    import subprocess
    if ingest:
        cmd = [sys.executable, "-B", os.path.join(HERE, "brain-data", "bin", "integrate_launch.py")] + argv
    else:
        if not argv:
            print("usage: brain.py his <tool path inside the brain folder> [args]")
            return 2
        tool = os.path.normpath(argv[0])
        if os.path.isabs(tool) or tool.split(os.sep)[0] == "..":
            print("his: give a path inside %s, not %s" % (HERE, argv[0]))
            return 2
        cmd = [sys.executable, tool] + argv[1:]
    env = store_env()
    if ingest:
        env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.call(cmd, cwd=HERE, env=env)


# ---- fix reports ----------------------------------------------------------------------------------------------------
# The user chooses at install (INSTALL.md, "Fix reports"); nothing goes out while the mode is off, the default.
FIX_MODES = ("off", "ask", "auto", "collect")
AUTO_PER_DAY = 3                    # auto mode: at most this many reports sent a day; the rest wait in the queue
FIELD_CAP = {"title": 100, "details": 3000, "error": 2000, "fix": 1500}
BODY_CAP = 6000                     # an issue body
LINK_BODY_CAP = 1500                # a prefilled link (browsers and GitHub refuse very long URLs)
# where the framework installer puts framework subfolders (installer/sync_from_source.py, INSTALLED): a file fixed in
# the installed place is reported under the package path it came from
INSTALLED_PLACES = (("local/runtime/dreaming/", "framework/dreaming/"),
                    ("local/runtime/brain_graph/", "framework/brain_graph/"),
                    ("local/runtime/fleet/", "framework/fleet/"), ("local/runtime/mathbrain/", "framework/mathbrain/"),
                    ("local/framework-tree/", "framework/"))
TOP_FILES = {"brain.py": "installer/brain.py", "jobs.json": "installer/jobs.json", "features.json": "features.json"}
# used when the framework's own secret scanner (framework/dreaming/scan_secrets.py) cannot be loaded, and always
# alongside it
FALLBACK_SECRETS = (
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"\bgh[pousr]_[A-Za-z0-9]{20,}", r"github_pat_[A-Za-z0-9_]{20,}",
    r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_\-]{16,}",
    r"AKIA[0-9A-Z]{16}", r"xox[baprs]-[A-Za-z0-9-]{10,}", r"AIza[0-9A-Za-z_\-]{30,}",
    r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}",
    r"(?i)\bbearer\s+[A-Za-z0-9._~+/\-]{16,}",
    r"(?i)(api[_-]?key|secret|token|passw(or)?d|credential)['\"]?\s*[:=]\s*\S{8,}",
    r"[A-Za-z][A-Za-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@",
    r"(?i)\bauthorization\s*:\s*\S+\s+\S{8,}",
    # base64 after "Basic": a digit, + or / in it, or = padding (so "basic configuration" stays)
    r"(?i)\bbasic\s+(?:(?=[A-Za-z0-9+/]*[0-9+/])[A-Za-z0-9+/]{12,}={0,2}|[A-Za-z0-9+/]{12,}={1,2})",
)
# words too common to stand in for a name (a brain called "brain" is not private, and scrubbing it would garble text)
GENERIC_NAMES = {"brain", "brains", "mind", "minds", "home", "user", "users", "test", "projects", "documents",
                 "desktop", "your", "partner", "the", "and", "laptop", "macbook", "local", "localhost", "computer",
                 "workstation", "win", "mac", "imac", "macmini", "pro", "air", "research", "work", "code", "src"}


def fr_dir():
    return os.path.join(HERE, "local", "fix_reports")


def fr_config():
    try:
        with io.open(os.path.join(fr_dir(), "config.json"), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    if cfg.get("mode") not in FIX_MODES or (cfg.get("mode") != "off" and not cfg.get("repo")):
        cfg["mode"] = "off"
    return cfg


def fr_write(name, data):
    os.makedirs(fr_dir(), exist_ok=True)
    p = os.path.join(fr_dir(), name)
    tmp = p + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="\n") as f:
        if isinstance(data, list):
            f.write("".join(json.dumps(x) + "\n" for x in data))
        else:
            f.write(json.dumps(data, indent=1) + "\n")
    os.replace(tmp, p)


def fr_read(name):
    out = []
    try:
        for ln in io.open(os.path.join(fr_dir(), name), encoding="utf-8"):
            try:
                out.append(json.loads(ln))
            except ValueError:
                pass
    except OSError:
        pass
    return out


def quiet_run(cmd, **kw):
    """A child process with its output captured and, on Windows, no console window."""
    import subprocess
    if os.name == "nt":
        kw["creationflags"] = kw.get("creationflags", 0) | 0x08000000      # CREATE_NO_WINDOW
    if "input" not in kw:
        kw.setdefault("stdin", subprocess.DEVNULL)
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)


def parse_github(url):
    """owner/name of a GitHub remote URL (https, ssh or scp form), or None for any other host."""
    m = re.match(r"^(?:https?://(?:[^@/\s]+@)?github\.com/|ssh://git@github\.com(?::\d+)?/|git@github\.com:)"
                 r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/*$", (url or "").strip(), re.I)
    return "%s/%s" % (m.group(1), m.group(2)) if m else None


def repo_from_remote(pkg):
    """The GitHub repository the package clone at `pkg` came from (its origin remote), or None."""
    if not pkg or not os.path.isdir(pkg):
        return None
    try:
        # the package folder must be the top of its own clone: git walks up, so a package unpacked inside some
        # other repository (a dotfiles home, another project) would otherwise report that repository's origin
        top = quiet_run(["git", "-C", pkg, "rev-parse", "--show-toplevel"], timeout=30)
        if top.returncode != 0 or not top.stdout.strip():
            return None
        same = os.path.normcase(os.path.realpath(top.stdout.strip())) == os.path.normcase(os.path.realpath(pkg))
        if not same:
            return None
        r = quiet_run(["git", "-C", pkg, "remote", "get-url", "origin"], timeout=30)
    except (OSError, ValueError):
        return None
    return parse_github(r.stdout) if r.returncode == 0 else None


def git_head(pkg):
    if not pkg or not os.path.isdir(pkg):
        return None
    try:
        r = quiet_run(["git", "-C", pkg, "rev-parse", "HEAD"], timeout=30)
    except (OSError, ValueError):
        return None
    h = r.stdout.strip()
    return h if r.returncode == 0 and re.match(r"^[0-9a-f]{40,64}$", h) else None


def fix_reports_state():
    cfg = fr_config()
    queued, sent = len(fr_read("queue.jsonl")), len(fr_read("sent.jsonl"))
    if cfg["mode"] == "off":
        why = (" (wanted %s, but the package has no GitHub remote to send to)" % cfg["wanted"]
               if cfg.get("wanted") not in (None, "off") else "")
        return "off: nothing is sent%s; brain.py fix-reports ask|auto|collect turns them on" % why
    return "%s, to github.com/%s; %d queued, %d sent" % (cfg["mode"], cfg["repo"], queued, sent)


def fix_reports_cmd(argv):
    """fix-reports: show the mode; fix-reports <mode> [--from-install]: set it. --from-install (the installer's
    call) reads the repository and the commit from the package clone again; otherwise the repository is read only
    while none is known."""
    if not argv:
        print("fix reports: " + fix_reports_state())
        return 0
    mode = argv[0]
    if mode not in FIX_MODES:
        print("brain.py fix-reports %s" % "|".join(FIX_MODES))
        return 2
    from_install = "--from-install" in argv[1:]
    cfg = fr_config()
    pkg = package_dir()
    if from_install or not cfg.get("repo"):
        cfg["repo"] = repo_from_remote(pkg)
    if from_install or not cfg.get("package_commit"):
        cfg["package_commit"] = git_head(pkg) or cfg.get("package_commit")
    cfg.pop("wanted", None)
    if mode != "off" and not cfg["repo"]:
        print("fix reports cannot be sent: the package folder this brain was installed from (%s) has no GitHub remote "
              "(git remote get-url origin), so they stay off" % (pkg or "not recorded"))
        cfg["wanted"], mode = mode, "off"
    cfg["mode"] = mode
    fr_write("config.json", cfg)
    print("fix reports: " + fix_reports_state())
    return 0


def _answers():
    try:
        with io.open(os.path.join(HERE, "answers.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _record():
    try:
        with io.open(os.path.join(HERE, "install_record.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def secret_patterns():
    """The framework's secret scanner's patterns, used raw (stricter than its scan(), which lets placeholder-looking
    values through), plus FALLBACK_SECRETS."""
    import importlib.util
    pats = []
    for d in (os.path.join(HERE, "local", "runtime", "dreaming"), os.path.join(HERE, "framework", "dreaming")):
        p = os.path.join(d, "scan_secrets.py")
        if not os.path.isfile(p):
            continue
        try:
            spec = importlib.util.spec_from_file_location("_fix_report_scan_secrets", p)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = mod        # its dataclasses look their module up there
            spec.loader.exec_module(mod)
            pats = [re.compile(x) for _, x in mod.PATTERNS]
            break
        except Exception:
            pats = []
        finally:
            sys.modules.pop("_fix_report_scan_secrets", None)
    return pats + [re.compile(x) for x in FALLBACK_SECRETS]


def scrubber():
    """A function that scrubs a text for a report: secret-looking lines dropped, then the home folder made ~, then
    the user, brain folder and partner names made placeholders, and e-mail addresses removed."""
    import getpass
    ans, rec = _answers(), _record()
    homes = set()
    for h in (os.path.expanduser("~"), ans.get("home"), rec.get("home")):
        if h:
            h = os.path.expanduser(h)
            for v in (h, os.path.realpath(h), os.path.abspath(h)):
                v = v.rstrip("\\/")
                if len(v) > 3:
                    # both slash forms, and the doubled backslashes of a path quoted in JSON
                    homes.update({v, v.replace("\\", "/"), v.replace("/", "\\"),
                                  v.replace("\\", "\\\\").replace("/", "\\\\")})
    names = {}
    users = {os.environ.get(k) for k in ("USER", "USERNAME", "LOGNAME")}
    try:
        users.add(getpass.getuser())
    except Exception:
        pass
    users.update(os.path.basename(h.replace("\\", "/").rstrip("/")) for h in list(homes))
    for u in users:
        names[u] = "<user>"
    for k in ("brain_name", "brain_parent"):
        names[ans.get(k)] = "<brain-folder>"
    names[os.path.basename(HERE)] = "<brain-folder>"
    for k in ("gh_owner", "upstream_owner"):
        names[ans.get(k)] = "<github-account>"
    for k in ("project_dir", "projects_folder"):
        v = (ans.get(k) or "").replace("\\", "/").rstrip("/")
        names[os.path.basename(v)] = "<project-folder>"
    try:
        import socket
        host = socket.gethostname().split(".")[0]
    except Exception:
        host = ""
    if host:
        names[host] = "<computer>"
        for w in re.split(r"[-_\s']+", host):
            if not w.isdigit():
                names.setdefault(w, "<computer>")
    partner = (ans.get("partner_name") or "").strip()
    if partner and partner.lower() != "your partner":
        names[partner] = "<partner>"
        for w in re.split(r"\s+", partner):
            names.setdefault(w, "<partner>")
    names = {n: v for n, v in names.items() if n and len(n) >= 3 and n.lower() not in GENERIC_NAMES}
    path_rx = [re.compile(re.escape(h), re.I) for h in sorted(homes, key=len, reverse=True)]
    name_rx = [(re.compile(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(n), re.I), v)
               for n, v in sorted(names.items(), key=lambda kv: len(kv[0]), reverse=True)]
    secrets = secret_patterns()
    email = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

    def scrub(text):
        lines, in_key = [], False
        for ln in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            # a private key goes whole, from its BEGIN line through its END line (or the end of the text)
            if in_key or re.search(r"-----BEGIN [A-Z ]*PRIVATE KEY", ln):
                in_key = not re.search(r"-----END [A-Z ]*PRIVATE KEY", ln)
                ln = "[a line was removed here: it looked like a secret]"
            elif any(rx.search(ln) for rx in secrets):
                ln = "[a line was removed here: it looked like a secret]"
            lines.append(ln)
        text = email.sub("<email>", "\n".join(lines))
        for rx in path_rx:
            text = rx.sub(lambda m: "~", text)
        for rx, v in name_rx:
            text = rx.sub(lambda m, v=v: v, text)
        return text
    return scrub


def cap(text, n):
    text = (text or "").strip()
    return text if len(text) <= n else text[:n].rstrip() + "\n[cut at %d characters]" % n


def package_rel(path):
    """(package-relative path of a file this brain was installed with, None) or (None, why not)."""
    ap = os.path.normpath(os.path.abspath(os.path.expanduser(path)))
    pkg, rec = package_dir(), _record()
    rel = None
    for base, lead in ((HERE, "brain/"), (pkg, "")):
        if not base:
            continue
        try:
            r = os.path.relpath(ap, os.path.normpath(base))
        except ValueError:          # another drive (Windows)
            continue
        if r == os.curdir or r.split(os.sep)[0] == os.pardir:
            continue
        r = r.replace(os.sep, "/")
        if lead and r in TOP_FILES:
            rel = TOP_FILES[r]
            break
        if lead:
            for inst, fw in INSTALLED_PLACES:
                if r.startswith(inst):
                    r = fw + r[len(inst):]
                    break
        rel = lead + r
        break
    if rel is None:
        return None, "%s is not inside this brain folder or the package it was installed from" % path
    recorded = {os.path.normcase(os.path.normpath(p)) for p in rec.get("files", {})}
    shipped = pkg and os.path.isfile(os.path.join(pkg, *rel.split("/")))
    if not shipped and os.path.normcase(ap) not in recorded:
        return None, "%s is not a file the package installed; fix reports are for the package's own files" % path
    return rel, None


def package_version():
    v = _record().get("package_commit") or fr_config().get("package_commit")
    if v:
        return "commit %s" % v
    try:
        text = io.open(os.path.join(HERE, "pyproject.toml"), encoding="utf-8").read()
        m = re.search(r'(?m)^version\s*=\s*"([^"]+)"', text)
        if m:
            return "version %s (pyproject.toml; no commit recorded)" % m.group(1)
    except OSError:
        pass
    return "unknown"


def fingerprint(rel, text):
    """The same file and the same error, whatever the numbers, paths and ids in it: one fingerprint."""
    import hashlib
    t = (text or "").lower()
    t = re.sub(r"0x[0-9a-f]+|\b[0-9a-f]{7,}\b", "h", t)
    t = re.sub(r"\d+", "0", t)
    t = re.sub(r"\s+", " ", t).strip()
    return hashlib.sha256(("%s\n%s" % (rel or "", t)).encode("utf-8")).hexdigest()[:16]


def draft(args):
    """(report dict, None) or (None, why). Only the named fields go in, each scrubbed and capped; the file is a path,
    never its contents."""
    import platform
    rel = None
    if args.file:
        rel, why = package_rel(args.file)
        if why:
            return None, why
    scrub = scrubber()
    title = cap(" ".join(scrub(args.title).split()), FIELD_CAP["title"]).replace("\n", " ")
    title = re.sub(r"[^A-Za-z0-9 .,:;()\[\]_\-/'+#=]", "", title.replace("<", "[").replace(">", "]")).strip()
    details = cap(scrub(args.details), FIELD_CAP["details"]).replace("```", "'''")
    error = cap(scrub(args.error), FIELD_CAP["error"]).replace("```", "'''")
    fix = cap(scrub(args.fix), FIELD_CAP["fix"]).replace("```", "'''")
    if not title:
        return None, "a report needs a title"
    fp = fingerprint(rel, error or details or title)
    parts = ["A report from a brain-for-all install (brain.py report), scrubbed before it left the machine.", "",
             "Package: " + package_version(),
             "System: %s %s, Python %s" % (platform.system(), platform.release(), platform.python_version()),
             "File: " + (scrub(rel) if rel else "not named"),
             "Fingerprint: " + fp]
    if details:
        parts += ["", "What happened:", "", "```text", details, "```"]
    if error:
        parts += ["", "Error:", "", "```", error, "```"]
    if fix:
        parts += ["", "What the brain did locally to fix it:", "", "```text", fix, "```"]
    body = cap("\n".join(parts), BODY_CAP)
    return {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "fingerprint": fp, "file": rel, "title": title,
            "body": body}, None


def issue_link(repo, title, body):
    from urllib.parse import urlencode, quote
    b = body if len(body) <= LINK_BODY_CAP else body[:LINK_BODY_CAP] + "\n\n[cut to fit a link]"
    return "https://github.com/%s/issues/new?%s" % (repo, urlencode({"title": "[brain report] " + title, "body": b},
                                                                     quote_via=quote))


def send_one(repo, rep, link_ok=True):
    """Send a report: with gh when it is installed and logged in, else print a prefilled link (never a token read from
    a file). Returns (how, where) when it went out or was handed over as a link; None when gh failed, or when gh is
    not usable and link_ok is false (auto mode: nobody may be there to open a link, so the report waits)."""
    import shutil
    gh = shutil.which("gh")
    ok = False
    if gh:
        try:
            ok = quiet_run([gh, "auth", "status"], timeout=60).returncode == 0
        except Exception:
            ok = False
    if ok:
        try:
            r = quiet_run([gh, "issue", "create", "-R", repo, "--title", "[brain report] " + rep["title"],
                           "--body-file", "-"], input=rep["body"], timeout=120)
        except Exception as e:
            r = None
            err = str(e)
        if r is not None and r.returncode == 0:
            out = r.stdout.strip().splitlines()
            return "gh", (out[-1] if out else "")
        err = ((r.stderr or r.stdout) if r is not None else err).strip()
        print("gh could not file the report (%s); it stays queued, and brain.py report send tries again" % err[-300:])
        return None
    if not link_ok:
        print("gh is not %s, so the report waits in the queue: brain.py report send gives a link for it"
              % ("logged in" if gh else "installed"))
        return None
    url = issue_link(repo, rep["title"], rep["body"])
    print("gh is not %s, so here is a link that opens the report on GitHub for you to submit:\n%s"
          % ("logged in" if gh else "installed", url))
    return "link", url


def record_sent(rep, how, where, mode):
    os.makedirs(fr_dir(), exist_ok=True)
    with io.open(os.path.join(fr_dir(), "sent.jsonl"), "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "fingerprint": rep["fingerprint"],
                            "title": rep["title"], "file": rep.get("file"), "how": how, "where": where,
                            "mode": mode}) + "\n")


def show(rep, repo):
    print("The report as it would go to github.com/%s, a public issue:\n" % repo)
    print("Title: [brain report] " + rep["title"])
    print("")
    print(rep["body"])
    print("")


def report(argv):
    import argparse
    cfg = fr_config()
    mode, repo = cfg["mode"], cfg.get("repo")
    sent = {e.get("fingerprint"): e for e in fr_read("sent.jsonl")}
    queue = fr_read("queue.jsonl")
    if argv == ["list"]:
        print("fix reports: " + fix_reports_state())
        for q in queue:
            print("\n--- queued %s (%s)" % (q["at"], q["fingerprint"]))
            print("Title: [brain report] " + q["title"] + "\n")
            print(q["body"])
        for e in list(sent.values())[-5:]:
            print("sent %s: %s (%s %s)" % (e.get("at"), e.get("title"), e.get("how"), e.get("where")))
        return 0
    if argv in (["send"], ["send", "--yes"]):
        if mode == "off":
            print("fix reports are off, so nothing is sent (%d queued stay); brain.py fix-reports ask|auto|collect "
                  "turns them on" % len(queue))
            return 0
        if mode == "ask" and "--yes" not in argv:
            # in ask mode each report goes out on a yes; the queue may hold reports made in another mode
            todo = [q for q in queue if q["fingerprint"] not in sent]
            for q in todo:
                show(q, repo)
            print("%d queued; nothing sent. In ask mode the queue goes out with brain.py report send --yes, once the "
                  "user has read these and said yes" % len(todo))
            return 0
        left, n = [], 0
        for q in queue:
            if q["fingerprint"] in sent:
                continue
            show(q, repo)
            r = send_one(repo, q)
            if r:
                record_sent(q, r[0], r[1], mode)
                sent[q["fingerprint"]] = q
                n += 1
                if r[0] == "gh":
                    print("sent: " + r[1])
            else:
                left.append(q)
        fr_write("queue.jsonl", left)
        print("%d sent, %d left in the queue" % (n, len(left)))
        return 0
    ap = argparse.ArgumentParser(prog="brain.py report")
    ap.add_argument("title")
    ap.add_argument("--details", default="", help="what happened, in plain words (never a prompt, transcript, "
                                                   "memory or card text)")
    ap.add_argument("--error", default="", help="the error text")
    ap.add_argument("--fix", default="", help="what the brain changed locally to fix it")
    ap.add_argument("--file", help="the package file the bug was in")
    ap.add_argument("--yes", action="store_true", help="the user said yes to sending it (ask mode)")
    a = ap.parse_args(argv)
    if mode == "off":
        print("fix reports are off: nothing drafted or sent (%s)" % fix_reports_state())
        return 0
    rep, why = draft(a)
    if why:
        print("no report: " + why)
        return 2
    if rep["fingerprint"] in sent:
        e = sent[rep["fingerprint"]]
        print("already reported on %s (%s %s); not sent again" % (e.get("at"), e.get("how"), e.get("where")))
        return 0
    show(rep, repo)
    if mode == "collect" or (mode == "auto" and sum(
            1 for e in sent.values() if e.get("mode") == "auto" and str(e.get("at", "")).startswith(
                time.strftime("%Y-%m-%d"))) >= AUTO_PER_DAY):
        if any(q["fingerprint"] == rep["fingerprint"] for q in queue):
            print("already in the queue; brain.py report send sends the queue")
            return 0
        queue.append(rep)
        fr_write("queue.jsonl", queue)
        print("queued%s (%d in the queue); brain.py report send sends them, brain.py report list shows them"
              % ("" if mode == "collect" else ": %d already sent today, the most auto mode sends a day" % AUTO_PER_DAY,
                 len(queue)))
        return 0
    if mode == "ask" and not a.yes:
        print("Not sent. It goes out only on the user's yes: run the same command again with --yes.")
        return 0
    r = send_one(repo, rep, link_ok=mode != "auto")
    if not r:
        queue.append(rep)
        fr_write("queue.jsonl", queue)
        return 0
    record_sent(rep, r[0], r[1], mode)
    if r[0] == "gh":
        print("sent: " + r[1])
    return 0


def main(argv):
    if argv[:1] == ["doctor"]:
        return doctor()
    if argv[:1] == ["fix-reports"]:
        return fix_reports_cmd(argv[1:])
    if argv[:1] == ["report"]:
        return report(argv[1:])
    if argv[:1] == ["cards"]:
        return cards(argv[1:])
    if argv[:1] in (["ingest"], ["his"]):
        return run_store_tool(argv[1:], argv[0] == "ingest")
    if argv[:1] == ["kit"]:
        return kit(argv[1:])
    if len(argv) < 2 or argv[0] != "feature" or argv[1] not in ("list", "on", "off"):
        print(__doc__)
        return 2
    feats = {f["id"]: f for f in load()["features"]}
    if argv[1] == "list":
        for fid, f in feats.items():
            print("%-32s %-4s %s" % (fid, state(f), f["name"]))
        return 0
    if len(argv) < 3 or argv[2] not in feats:
        print("unknown feature; brain.py feature list shows them")
        return 2
    f = feats[argv[2]]
    what = flip(f, argv[1] == "on")
    print("%s %s: %s" % (argv[2], argv[1], what))
    log = os.path.join(HERE, "local", "feature_log.jsonl")
    os.makedirs(os.path.dirname(log), exist_ok=True)
    io.open(log, "a", encoding="utf-8").write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "feature": argv[2],
                                                          "to": argv[1], "result": what}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
