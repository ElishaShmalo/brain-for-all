"""slow_probe_mac.py - the macOS half of slow_probe.py: measure what makes this Mac FEEL slow.

Writes ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/compute/slow_state.json every run (launchd local.brain.slowprobe,
every 10 minutes) and appends one row to slow_history.jsonl beside it, the same two files slow_probe.py writes on the
laptop. slow_sense.py (the hook) reads the state; slow_cycles.py reads the history.

The compute governor (compute_governor_posix.py, every 20 s) already publishes CPU, memory pressure, swap, swap
traffic and disk free, and compute_sense turns those into advice. This probe measures what the governor cannot see:

  open_ms_memory   cold OPEN (no read) of memory files, the hooks' hot path        0.08 ms quiet (30 Nov)
  open_ms_system   the same on /usr/share, on the sealed system volume              tells a folder problem from a disk one
  py_start_wall_s  wall time of one `python3 -s -c pass`, which every hook pays    0.02 s quiet (30 Nov)
  py_start_cpu_s   the CPU that start used: wall far above CPU means waiting, not working
  sh_start_ms      one /bin/sh -c : start                                           6 ms quiet (30 Nov)
  scanners_pct     Spotlight, XProtect, Time Machine and fseventsd CPU as a share of the whole Mac
  orphan_fragments sleep/grep/sed/head/tail... re-parented to launchd (ppid 1)
  scratch_gb       Claude Code's session scratch under /private/tmp/claude-<uid>
  thermal          pmset -g therm: a fanless Air slows itself when hot
  dispatcher       the hook dispatcher is wired and able to work (the laptop's check, unchanged)

Thresholds marked provisional are first guesses from one quiet Mac on 30 Nov 2026; slow_history.jsonl is the series
that should replace them. Hung producers, Defender, commit charge, CPU sets and the core-steer watchdog are Windows
mechanisms and have no Mac counterpart here.

    python3 slow_probe_mac.py [--print]
SLOW_PROBE_STATE_DIR moves the state folder (the test seam).
"""
import json, os, random, re, resource, shutil, subprocess, sys, time

if any(a in ("-h", "--help") for a in sys.argv[1:]):
    print(__doc__ or os.path.basename(__file__))
    raise SystemExit(0)

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
HOME = os.path.expanduser("~")
STATE_DIR = os.environ.get("SLOW_PROBE_STATE_DIR") or os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "local", "runtime", "compute")
OUT = os.path.join(STATE_DIR, "slow_state.json")
MEMORY_DIR = os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "memory")
SYSTEM_TREE = "/usr/share"   # on the sealed system volume; /System/Library/Frameworks is mostly symlinks
SCRATCH = "/private/tmp/claude-%d" % os.getuid()
SETTINGS = os.path.join(HOME, ".claude", "settings.json")
FRAGMENTS = {"sleep", "grep", "sed", "head", "tail", "wc", "find", "cat", "sort", "uniq"}
# Spotlight, XProtect / Gatekeeper, Time Machine, the FSEvents daemon: the Mac's on-access and indexing work
SCANNERS = {"mds", "mds_stores", "mdworker", "mdworker_shared", "mdsync", "corespotlightd", "XprotectService", "XProtect",
            "syspolicyd", "backupd", "backupd-helper", "fseventsd"}
PY_START_CAP_S = 35

# provisional thresholds (30 Nov 2026, one quiet Mac; see the docstring)
OPEN_SLOW_MS = 20.0          # 250x the quiet 0.08 ms
PY_START_SLOW_S = 1.0        # 50x the quiet 0.02 s; every hook pays it
SCANNERS_HOT_PCT = 20.0      # the laptop's scanner_hot line, as a share of the whole machine
ORPHANS_MANY = 30            # the laptop's line
SCRATCH_BIG_GB = float(os.environ.get("SLOW_PROBE_SCRATCH_BIG_GB", "10"))   # the laptop's line; 36-66 GB on 30 Nov


def sh(argv, timeout=20):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL).stdout
    except Exception:
        return ""


def _tree_files(root, n, seed):
    """Random files from random subfolders of root, two levels deep at most: different files every run, so cold."""
    rnd = random.Random(seed)
    try:
        tops = [e.path for e in os.scandir(root) if e.is_dir(follow_symlinks=False)]
    except OSError:
        return []
    out, tries = [], 0
    while tops and len(out) < n and tries < n * 4:
        tries += 1
        d = rnd.choice(tops)
        for _ in range(2):
            try:
                ents = list(os.scandir(d))
            except OSError:
                break
            files = [e.path for e in ents if e.is_file(follow_symlinks=False)]
            subs = [e.path for e in ents if e.is_dir(follow_symlinks=False)]
            if files and (not subs or rnd.random() < 0.5):
                out.append(rnd.choice(files))
                break
            if not subs:
                break
            d = rnd.choice(subs)
    return out


def _flat_files(root, n, seed):
    try:
        names = [e.path for e in os.scandir(root) if e.name.endswith(".md") and e.is_file(follow_symlinks=False)]
    except OSError:
        return []
    random.Random(seed).shuffle(names)
    return names[:n]


def open_latency_ms(files, budget_s=20.0, enough=25, settle_s=3.0):
    """Mean open (no read) time over files, under the laptop probe's three rules: a hard time budget, whatever was
    measured is reported even when it is few, and stop once `enough` opens are in after settle_s. (mean_ms, count),
    mean None when nothing could be opened."""
    if len(files) < 20:
        return None, len(files)
    t, ok = time.perf_counter(), 0
    for f in files:
        try:
            os.close(os.open(f, os.O_RDONLY))
            ok += 1
        except OSError:
            pass
        el = time.perf_counter() - t
        if el > budget_s or (ok >= enough and el > settle_s):
            break
    if ok < 1:
        return None, ok
    return round((time.perf_counter() - t) * 1000.0 / ok, 3), ok


def start_cost(argv, cap=PY_START_CAP_S):
    """(wall_s, cpu_s, timed_out) of one start of argv. CPU from RUSAGE_CHILDREN around the wait: this process has
    no other child at that moment, so the difference is that child's user plus system time."""
    r0 = resource.getrusage(resource.RUSAGE_CHILDREN)
    t = time.perf_counter()
    timed_out = False
    try:
        subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=cap)
    except subprocess.TimeoutExpired:
        timed_out = True
    wall = time.perf_counter() - t
    r1 = resource.getrusage(resource.RUSAGE_CHILDREN)
    cpu = (r1.ru_utime - r0.ru_utime) + (r1.ru_stime - r0.ru_stime)
    return wall, (None if timed_out else cpu), timed_out


def mem_avail_gb():
    """Free + inactive + speculative + purgeable pages from vm_stat (the governor's mem_avail_mb rule), in GB."""
    out = sh(["vm_stat"], timeout=10)
    ps = re.search(r"page size of (\d+) bytes", out)
    vals = [re.search(r"Pages %s:\s+(\d+)" % k, out) for k in ("free", "inactive", "speculative", "purgeable")]
    if not ps or not all(vals):
        return None
    return round(sum(int(v.group(1)) for v in vals) * int(ps.group(1)) / 2**30, 2)


def processes(n=10):
    """(top, counts, cores_busy_sum, scanners_pct) from one `ps`. %cpu on macOS is a decaying average over recent
    seconds, per core (100 = one core), so `cores` is %cpu / 100."""
    rows = []
    for ln in sh(["ps", "-axww", "-o", "pid=,ppid=,%cpu=,rss=,comm="]).splitlines():
        p = ln.split(None, 4)
        if len(p) == 5:
            try:
                rows.append((int(p[0]), int(p[1]), float(p[2]), int(p[3]), p[4].strip()))
            except ValueError:
                pass
    cpus = os.cpu_count() or 1
    names = [os.path.basename(c) for _pid, _pp, _cpu, _rss, c in rows]
    counts = {"procs": len(rows)}
    for key, test in (("python", lambda s: s.lower().startswith("python")), ("node", lambda s: s == "node"),
                      ("claude", lambda s: s == "claude"), ("codex", lambda s: s == "codex"),
                      ("ffmpeg", lambda s: s == "ffmpeg"), ("julia", lambda s: s == "julia")):
        counts[key] = sum(1 for s in names if test(s))
    busy = round(sum(r[2] for r in rows) / 100.0, 2)
    scan = sum(r[2] for r, s in zip(rows, names) if s in SCANNERS)
    top = sorted(rows, key=lambda r: r[2], reverse=True)[:n]
    top = [{"pid": pid, "name": os.path.basename(c), "cores": round(cpu / 100.0, 2), "rss_mb": rss // 1024,
            "what": c[-120:]} for pid, _pp, cpu, rss, c in top]
    return top, counts, busy, round(scan / cpus, 1)


def orphan_fragments():
    """Pipeline fragments whose parent died: on macOS an orphan is re-parented to launchd (pid 1)."""
    try:
        import posix_proc
        pm = posix_proc.parent_map()
    except Exception:
        return None
    if not pm:
        return None
    return sum(1 for _pid, (ppid, name) in pm.items() if ppid == 1 and os.path.basename(name) in FRAGMENTS)


def scratch_gb(prev):
    """Walk the session scratch at most once every 6 hours and never for more than 8 s; a partial walk is a lower
    bound (scratch_partial True). The laptop's rule, on /private/tmp/claude-<uid>."""
    if prev and time.time() - (prev.get("scratch_at") or 0) < 6 * 3600 and prev.get("scratch_gb") is not None:
        return prev.get("scratch_gb"), prev.get("scratch_at"), prev.get("scratch_partial", False)
    tot, partial, t0 = 0, False, time.perf_counter()
    for root, _dirs, files in os.walk(SCRATCH):
        for f in files:
            try:
                tot += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
        if time.perf_counter() - t0 > 8.0:
            partial = True
            break
    return round(tot / 2**30, 1), time.time(), partial


def thermal():
    """{'speed_limit': pct or None, 'warning': text or None} from pmset -g therm. On Apple silicon it prints 'No
    thermal warning level has been recorded' when nothing is wrong."""
    out = sh(["pmset", "-g", "therm"], timeout=10)
    m = re.search(r"CPU_Speed_Limit\s*=\s*(\d+)", out)
    w = re.search(r"(?im)^\s*(?:thermal|performance) warning level\s*=?\s*(\S+)", out)
    return {"speed_limit": int(m.group(1)) if m else None,
            "warning": w.group(1) if w else None}


def dispatcher_health(here=None, settings=None):
    """slow_probe.dispatcher_health, unchanged but for the paths: is the hook dispatcher wired AND able to work?
    Structural only, it never runs the hooks."""
    import py_compile
    here = here or HERE
    settings = settings or SETTINGS
    out = {"wired": [], "ok": True, "why": []}
    enabled = os.path.exists(os.path.join(here, "HOOK_DISPATCH_ENABLED"))
    disp = os.path.join(here, "hook_dispatch.py")
    lst = os.path.join(here, "hook_dispatch_list.json")
    try:
        s = json.load(open(settings, encoding="utf-8")).get("hooks", {})
    except Exception as e:
        return {"wired": [], "ok": False, "why": ["settings.json unreadable: %s" % str(e)[:60]]}
    for ev, blocks in s.items():
        for b in blocks:
            for h in b.get("hooks", []):
                if "hook_dispatch.py" in (h.get("command", "") + " ".join(h.get("args") or [])):
                    out["wired"].append(ev)
    out["enabled_flag"] = enabled
    if not out["wired"]:
        return out
    if not enabled:
        out["ok"] = False; out["why"].append("wired but HOOK_DISPATCH_ENABLED missing - every wired hook is silent")
    try:
        py_compile.compile(disp, cfile=os.path.join(STATE_DIR, "hook_dispatch.probe.pyc"), doraise=True)
    except Exception as e:
        out["ok"] = False; out["why"].append("hook_dispatch.py does not compile: %s" % str(e)[:80])
    try:
        d = json.load(open(lst, encoding="utf-8"))
        for ev in out["wired"]:
            if sum(len(b.get("hooks", [])) for b in d.get(ev, [])) == 0:
                out["ok"] = False; out["why"].append("list file has no hooks for %s" % ev)
    except Exception as e:
        out["ok"] = False; out["why"].append("hook_dispatch_list.json unreadable: %s" % str(e)[:60])
    try:
        out["log_age_min"] = round((time.time() - os.path.getmtime(os.path.join(STATE_DIR, "hook_dispatch.log"))) / 60)
    except Exception:
        out["log_age_min"] = None
    return out


def verdicts(st):
    """The verdict list from a state dict; its own function so each rule can be checked without a probe run."""
    v = []
    py_wall, py_cpu = st.get("py_start_wall_s") or 0, st.get("py_start_cpu_s")
    if py_wall > PY_START_SLOW_S or st.get("py_start_timeout"):
        v.append("mac_process_start_slow")
    om, osys = st.get("open_ms_memory") or 0, st.get("open_ms_system") or 0
    if om > OPEN_SLOW_MS or osys > OPEN_SLOW_MS:
        v.append("mac_open_slow")
    if (st.get("scanners_pct") or 0) > SCANNERS_HOT_PCT:
        v.append("mac_indexer_hot")
    th = st.get("thermal") or {}
    if (th.get("speed_limit") is not None and th["speed_limit"] < 100) or th.get("warning") not in (None, "0"):
        v.append("mac_thermal_throttled")
    if (st.get("orphan_fragments") or 0) > ORPHANS_MANY and st.get("orphan_basis") == "ppid1":
        v.append("orphan_fragments")
    if (st.get("scratch_gb") or 0) > SCRATCH_BIG_GB:
        v.append("mac_scratch_big")
    if not (st.get("dispatcher") or {}).get("ok", True):
        v.append("hook_dispatch_broken")
    return v


def already_running():
    """True when another probe is mid-run (the laptop's pid-file rule: a dead pid or a file over an hour old is
    stale, and a lock problem never stops the probe)."""
    lock = os.path.join(STATE_DIR, "slow_probe.lock")
    try:
        if os.path.exists(lock):
            age = time.time() - os.path.getmtime(lock)
            other = int(open(lock, encoding="utf-8").read().strip() or 0)
            if age < 3600 and other and other != os.getpid():
                try:
                    os.kill(other, 0)
                    alive = True
                except ProcessLookupError:
                    alive = False
                except PermissionError:
                    alive = True
                if alive and "slow_probe" in sh(["ps", "-p", str(other), "-o", "command="], timeout=10):
                    return True
        with open(lock, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass
    return False


def _append(name, row):
    with open(os.path.join(STATE_DIR, name), "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=True) + "\n")


def main():
    os.makedirs(STATE_DIR, exist_ok=True)
    if already_running():
        print("slow_probe_mac: another probe is mid-run; standing down so two do not measure each other.", file=sys.stderr)
        row = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "at_epoch": time.time(), "stood_down": True,
               "reason": "another probe mid-run"}
        try:
            _append("slow_history.jsonl", row)
        except Exception as exc:
            try:
                _append("slow_history_lost.jsonl", {"at": row["at"], "at_epoch": row["at_epoch"], "path": "stand_down",
                                                    "exc": type(exc).__name__, "detail": " ".join(str(exc).split())[:160]})
            except Exception:
                pass
        return
    t_all = time.perf_counter()
    prev = None
    try:
        prev = json.load(open(OUT, encoding="utf-8"))
    except Exception:
        pass
    st = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "at_epoch": time.time(), "platform": sys.platform,
          "probe": "slow_probe_mac.py"}
    stage = {}

    def mark(name, t0):
        stage[name] = round(time.perf_counter() - t0, 1)

    seed = int(time.time()) // 60
    t0 = time.perf_counter(); st["open_ms_memory"], st["open_n_memory"] = open_latency_ms(_flat_files(MEMORY_DIR, 80, seed)); mark("open_memory", t0)
    t0 = time.perf_counter(); st["open_ms_system"], st["open_n_system"] = open_latency_ms(_tree_files(SYSTEM_TREE, 80, seed)); mark("open_system", t0)
    t0 = time.perf_counter()
    try:
        w, c, to = start_cost([sys.executable, "-s", "-c", "pass"])
        st["py_start_wall_s"], st["py_start_cpu_s"] = round(w, 3), (None if c is None else round(c, 3))
        if to:
            st["py_start_timeout"] = True
    except Exception as e:
        st["py_start_error"] = str(e)[:80]
    mark("py_start", t0)
    t0 = time.perf_counter()
    try:
        w, _c, _to = start_cost(["/bin/sh", "-c", ":"], cap=15)
        st["sh_start_ms"] = round(w * 1000.0, 1)
    except Exception:
        pass
    mark("sh_start", t0)
    t0 = time.perf_counter()
    st["load"] = [round(x, 2) for x in os.getloadavg()]
    st["cores"] = os.cpu_count()
    st["ram_avail_gb"] = mem_avail_gb()
    try:
        st["disk_free_gb"] = round(shutil.disk_usage(HOME).free / 1e9, 1)
    except OSError:
        st["disk_free_gb"] = None
    st["thermal"] = thermal()
    mark("sysreads", t0)
    t0 = time.perf_counter()
    try:
        st["top"], st["counts"], st["cores_busy_sum"], st["scanners_pct"] = processes()
    except Exception as e:
        st["top_error"] = str(e)[:80]
    mark("top", t0)
    t0 = time.perf_counter(); st["orphan_fragments"] = orphan_fragments(); st["orphan_basis"] = "ppid1"; mark("orphans", t0)
    t0 = time.perf_counter()
    try:
        st["dispatcher"] = dispatcher_health()
    except Exception as e:
        st["dispatcher"] = {"ok": False, "why": ["probe error: " + str(e)[:60]], "wired": []}
    mark("dispatcher", t0)
    try:
        cs = json.load(open(os.path.join(STATE_DIR, "compute_state.json"), encoding="utf-8"))
        st["governor"] = {k: cs.get(k) for k in ("status", "mode", "owner_active", "cpu_pct", "mem_free_pct",
                                                  "mem_avail_mb", "swap_used_mb", "swap_io_ps", "ts")}
    except Exception:
        pass
    # Everything timed is done. The launchd job runs at normal priority so the timings match what the hooks see; the
    # one heavy stage left, the scratch walk (8 s at most, every 6 hours), yields as background work should.
    try:
        os.nice(10)
    except OSError:
        pass
    t0 = time.perf_counter(); st["scratch_gb"], st["scratch_at"], st["scratch_partial"] = scratch_gb(prev); mark("scratch", t0)
    st["stage_s"] = stage
    st["verdict"] = verdicts(st)
    st["probe_s"] = round(time.perf_counter() - t_all, 1)
    st["fires_suppressed"] = int(st["probe_s"] // 600)
    try:
        st["stage_unaccounted_s"] = round(st["probe_s"] - sum(x for x in stage.values() if isinstance(x, (int, float))), 1)
    except Exception:
        pass
    tmp = OUT + ".tmp%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    # a run that started later owns the file (the laptop's 2026-09-18 rule); the history takes every run
    try:
        _cur = json.load(open(OUT, encoding="utf-8"))
        _newer = (_cur.get("at_epoch") or 0) > (st.get("at_epoch") or 0)
    except Exception:
        _newer = False
    if _newer:
        st["state_write_skipped"] = "a run that started later already wrote this file"
        try:
            os.remove(tmp)
        except OSError:
            pass
    else:
        os.replace(tmp, OUT)
    try:
        _append("slow_history.jsonl", st)
    except Exception as exc:
        try:
            _append("slow_history_lost.jsonl", {"at": st.get("at"), "at_epoch": st.get("at_epoch"),
                                                "exc": type(exc).__name__, "detail": " ".join(str(exc).split())[:160]})
        except Exception:
            pass
    if "--print" in sys.argv:
        print(json.dumps(st, indent=1))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        try:
            os.makedirs(STATE_DIR, exist_ok=True)
            with open(os.path.join(STATE_DIR, "slow_probe.err"), "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n" + traceback.format_exc() + "\n")
        except Exception:
            pass
        raise
