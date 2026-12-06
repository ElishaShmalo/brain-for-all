"""The user's command for an installed brain.

    python <brain folder>/brain.py feature list
    python <brain folder>/brain.py feature on <id>
    python <brain folder>/brain.py feature off <id>
    python <brain folder>/brain.py cards install <card export folder, or its .tar.gz release file>
    python <brain folder>/brain.py ingest --only masters-brain      land the inbox's bundles (bin/ingest on both systems)
    python <brain folder>/brain.py his <tool> [args]               one library tool on this store (bin/his)
    python <brain folder>/brain.py doctor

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
    library's own replay and its digest check pass. An existing store is never replaced."""
    if len(argv) != 2 or argv[0] != "install":
        print("usage: brain.py cards install <export folder or .tar.gz>")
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
            return cards(["install", found[0]])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    target = os.path.join(HERE, "local", "population", "brain.sqlite3")
    if os.path.exists(target):
        print("a math store is already at %s; it is never replaced (move it away first to install these cards)"
              % target)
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


def main(argv):
    if argv[:1] == ["doctor"]:
        return doctor()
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
