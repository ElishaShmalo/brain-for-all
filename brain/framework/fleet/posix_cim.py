"""posix_cim.py - the fleet tools' Win32_Process queries, answered from the process table on macOS/Linux.

The fleet tools (nudge, health, registry_hygiene, roster_A, fleet_learn, console, watch/fleet_watch) read processes
through one PowerShell shape:

    Get-CimInstance Win32_Process [-Filter "name='claude.exe' OR name='codex.exe'"]
        | Select-Object F1,F2,...  | ConvertTo-Json -Compress
    Get-CimInstance Win32_Process [-Filter ...] | ForEach-Object { $_.CommandLine }

run(cmd) answers exactly those with the same JSON (or lines) from dreaming/posix_proc.table(), so each tool keeps
its Windows parsing. Names are mapped to the Windows ones the filters use: a `claude` or `codex` executable (or a
node process running a codex script) is claude.exe / codex.exe. CPU times come from `ps -o time` only when a query
asks for KernelModeTime/UserModeTime (UserModeTime carries the total, in 100 ns units). Anything else raises
ValueError: an unrecognized query is never guessed at.
"""
import sys
if __name__ == "__main__" and ("-h" in sys.argv[1:] or "--help" in sys.argv[1:]):
    print(__doc__)
    sys.exit(0)
import json
import os
import re
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
for _up in (os.path.dirname(_HERE), os.path.dirname(os.path.dirname(_HERE))):
    if os.path.exists(os.path.join(_up, "dreaming", "posix_proc.py")):
        sys.path.insert(0, os.path.join(_up, "dreaming"))
        break
import posix_proc  # noqa: E402

FIELDS = ("ProcessId", "ParentProcessId", "Name", "CommandLine", "KernelModeTime", "UserModeTime")


def win_name(command):
    argv = command.split()
    base = os.path.basename(argv[0]) if argv else ""
    if base in ("claude", "codex"):
        return base + ".exe"
    if base == "node" and any(os.path.basename(a) == "codex" for a in argv[1:3]):
        return "codex.exe"
    return base


def _cpu_seconds():
    try:
        out = subprocess.run(["ps", "-axo", "pid=,time="], capture_output=True, text=True, timeout=30).stdout
    except (subprocess.TimeoutExpired, OSError):
        return {}
    cpu = {}
    for line in out.splitlines():
        m = re.match(r"\s*(\d+)\s+(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)\s*$", line)
        if m:
            days, hours, minutes, seconds = (float(x or 0) for x in m.group(2, 3, 4, 5))
            cpu[int(m.group(1))] = ((days * 24 + hours) * 60 + minutes) * 60 + seconds
    return cpu


def processes(names=None, cpu=False):
    """[{ProcessId, ParentProcessId, Name, CommandLine[, KernelModeTime, UserModeTime]}], optionally only those whose
    Windows-style name (lower case) is in names."""
    times = _cpu_seconds() if cpu else {}
    rows = []
    for pid, (ppid, _name, _age, command) in sorted(posix_proc.table(cmd_cap=65536).items()):
        name = win_name(command)
        if names and name.lower() not in names:
            continue
        row = {"ProcessId": pid, "ParentProcessId": ppid, "Name": name, "CommandLine": command}
        if cpu:
            row["KernelModeTime"] = 0
            row["UserModeTime"] = int(times.get(pid, 0.0) * 1e7)
        rows.append(row)
    return rows


def parse(cmd):
    """(names or None, fields or None, 'json'|'commandline') for a supported query, else ValueError."""
    if not re.match(r"\s*Get-CimInstance\s+Win32_Process\b", cmd) or re.search(r"Stop-Process|\$\w+\s*=", cmd):
        raise ValueError("not a supported Win32_Process query")
    names = None
    flt = re.search(r'-Filter\s+"([^"]*)"', cmd)
    if flt:
        names = set(n.lower() for n in re.findall(r"name\s*=\s*'([^']+)'", flt.group(1), re.I))
        if not names or re.sub(r"(?i)name\s*=\s*'[^']+'|\s+OR\s+|\s", "", flt.group(1)):
            raise ValueError("unsupported filter: " + flt.group(1))
    if re.search(r"ForEach-Object\s*\{\s*\$_\.CommandLine\s*\}", cmd):
        return names, ["CommandLine"], "commandline"
    sel = re.search(r"Select-Object\s+([\w,\s]+?)\s*\|\s*ConvertTo-Json", cmd)
    if not sel:
        raise ValueError("unsupported pipeline")
    fields = [f.strip() for f in sel.group(1).split(",") if f.strip()]
    if any(f not in FIELDS for f in fields):
        raise ValueError("unsupported field in: " + sel.group(1))
    return names, fields, "json"


def run(cmd):
    """A subprocess.CompletedProcess-like answer to one supported query (stdout as PowerShell would print it)."""
    names, fields, shape = parse(cmd)
    rows = processes(names, cpu=any(f.endswith("ModeTime") for f in fields))
    if shape == "commandline":
        stdout = "".join(r["CommandLine"] + "\n" for r in rows)
    else:
        picked = [{f: r.get(f) for f in fields} for r in rows]
        stdout = json.dumps(picked[0] if len(picked) == 1 else picked, separators=(",", ":")) if picked else ""
    return subprocess.CompletedProcess(["posix_cim", cmd], 0, stdout, "")
