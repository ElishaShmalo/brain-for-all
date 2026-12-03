"""Read-only scheduled-flow audit. Only --output-dir receives writes; no scripts execute.

Reads the brain's Windows scheduled tasks (names matching FLOW_SENTINEL_TASKS, default ^Brain), follows the
literal script paths in each action to the logs those scripts write, and reports tasks whose last result is
nonzero, whose last run is older than three cadences, or whose newest log lines end on a failure. Log text is
reduced to a short category, so no private line is copied into the report. Paths matching the secret patterns
below, or FLOW_SENTINEL_FORBIDDEN (an extra regex for folders the audit must never open), are never read.
On another system, give a recorded task list with --tasks-file (and --now to replay it).

On macOS the tasks are this user's loaded launchd jobs whose label matches FLOW_SENTINEL_TASKS (default
^local[.]brain[.]), read with launchctl print (state, runs, last exit code) and their plist (program arguments,
schedule, StandardOutPath); matching plists in ~/Library/LaunchAgents that are not loaded are listed as NotLoaded.
launchd keeps no last-run time, and these jobs write their launchd log only when they print, so no stale_run verdict
is made there (each task says so in last_run_note); nonzero exits and failing logs are judged as on Windows.
"""
from __future__ import annotations
import sys
sys.dont_write_bytecode = True
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import time

LAUNCHD = sys.platform == 'darwin'
TASKS = os.environ.get('FLOW_SENTINEL_TASKS', '^Brain').replace("'", "''")
FIRST = tuple(x for x in os.environ.get('FLOW_SENTINEL_FIRST', '').split(',') if x)
PS = r"""$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8
@(Get-ScheduledTask | Where-Object {$_.TaskName -match '""" + TASKS + r"""'} | ForEach-Object {
$t=$_; $i=$t | Get-ScheduledTaskInfo
[pscustomobject]@{name=$t.TaskName;path=$t.TaskPath;state=[string]$t.State;
last_run=$(if($i.LastRunTime){$i.LastRunTime.ToString('o')});next_run=$(if($i.NextRunTime){$i.NextRunTime.ToString('o')});last_result=$i.LastTaskResult;
actions=@($t.Actions | Select-Object Execute,Arguments,WorkingDirectory);
triggers=@($t.Triggers | ForEach-Object {[pscustomobject]@{interval=$_.Repetition.Interval;days=$_.DaysInterval;weeks=$_.WeeksInterval;start=$_.StartBoundary;class=$_.CimClass.CimClassName;enabled=$_.Enabled}})
}}) | ConvertTo-Json -Depth 6 -Compress"""
FORBIDDEN = re.compile(r'(?i)([\\/]\.ssh[\\/]|browser|auth\.json|client_secret|rclone\.conf|[\\/]\.env(?:[./\\]|$)|\.(?:pem|key)$|[\\/]tokens?[./\\]|[\\/]cookies?[./\\]|[\\/]\.codex[^/\\]*[\\/].*profile)')
EXTRA = re.compile(os.environ['FLOW_SENTINEL_FORBIDDEN'], re.I) if os.environ.get('FLOW_SENTINEL_FORBIDDEN') else None
ABS = re.compile(r'''[A-Za-z]:[\\/][^\s"'<>|]*?\.(?:vbs|ps1|py|cmd|bat|log)(?:\.child)?''', re.I)
QUOTED = re.compile(r'''["']([^"'\r\n]+\.(?:vbs|ps1|py|cmd|bat|log)(?:\.child)?)["']''', re.I)
if os.name != 'nt':
    # POSIX: shell scripts too, and absolute /paths beside drive paths (a recorded Windows list still replays);
    # the owner's prompt store is never opened.
    FORBIDDEN = re.compile(FORBIDDEN.pattern[:-1] + r'|/brain-data/prompts(?:/|$)|/memory/prompts(?:/|$))')
    ABS = re.compile(r'''(?:[A-Za-z]:[\\/][^\s"'<>|]*?|(?<![\w.$}~-])/[^\s"'<>|;&()$`]*?)'''
                     r'''\.(?:vbs|ps1|py|cmd|bat|log|sh|zsh)(?:\.child)?(?![\w.])''', re.I)
    QUOTED = re.compile(r'''["']([^"'\r\n]+\.(?:vbs|ps1|py|cmd|bat|log|sh|zsh)(?:\.child)?)["']''', re.I)

def allowed(path):
    return not FORBIDDEN.search(str(path)) and not (EXTRA and EXTRA.search(str(path)))

def launchd_triggers(plist):
    """A launchd schedule in the trigger shape interval() reads: StartInterval as an ISO interval, and each
    StartCalendarInterval entry as hourly (Minute only), daily (Hour), weekly (Weekday) or monthly (Day)."""
    triggers = []
    if plist.get('StartInterval'):
        triggers.append({'interval': 'PT%dS' % int(plist['StartInterval']), 'days': None, 'weeks': None,
                         'start': None, 'class': 'StartInterval', 'enabled': True})
    calendar = plist.get('StartCalendarInterval')
    for entry in ([calendar] if isinstance(calendar, dict) else calendar or []):
        trigger = {'interval': None, 'days': None, 'weeks': None, 'start': None,
                   'class': 'StartCalendarInterval', 'enabled': True}
        if 'Day' in entry or 'Month' in entry:
            trigger['interval'] = 'P28D'
        elif 'Weekday' in entry:
            trigger['weeks'] = 1
        elif 'Hour' in entry:
            trigger['days'] = 1
            trigger['start'] = '2026-01-01T%02d:%02d:00' % (int(entry['Hour']), int(entry.get('Minute', 0)))
        else:
            trigger['interval'] = 'PT1H'
        triggers.append(trigger)
    return triggers

def launchd_task(label, printed, plist, disabled=False):
    """One launchd job as a task row: state, runs and last exit code from `launchctl print` text; the program,
    arguments, working directory, schedule and launchd log paths from its plist (a dict). A job ended by a signal
    has a nonzero result. printed=None: the plist is in LaunchAgents but not loaded."""
    def field(name):
        match = re.search(r'(?m)^\t' + name + r' = (.+)$', printed or '')
        return match.group(1).strip() if match else None
    state = ('NotLoaded' if printed is None else 'Disabled' if disabled else
             'Running' if field('state') == 'running' else 'Ready')
    result = None
    code, signal = field('last exit code'), field('last terminating signal')
    if code and re.fullmatch(r'-?\d+', code):
        result = int(code)
    if signal:
        result = 'signal: ' + signal
    args = [str(a) for a in plist.get('ProgramArguments') or ([plist['Program']] if plist.get('Program') else [])]
    workdir = plist.get('WorkingDirectory')
    actions = [{'Execute': args[0] if args else '', 'Arguments': ' '.join('"%s"' % a for a in args[1:]),
                'WorkingDirectory': workdir}]
    for log in dict.fromkeys(plist.get(k) for k in ('StandardOutPath', 'StandardErrorPath')):
        if log:
            actions.append({'Execute': '', 'Arguments': '"%s"' % log, 'WorkingDirectory': workdir})
    runs = field('runs')
    return {'name': label, 'path': field('path') or plist.get('_path') or '', 'state': state,
            'last_run': None, 'last_run_note': 'launchd keeps no last-run time; no stale check',
            'next_run': None, 'last_result': result, 'runs': int(runs) if runs and runs.isdigit() else None,
            'actions': actions, 'triggers': launchd_triggers(plist)}

def launchd_snapshot(timeout=6):
    """This user's loaded launchd jobs whose label matches FLOW_SENTINEL_TASKS, read-only (launchctl print and
    print-disabled, and each plist), plus matching plists in ~/Library/LaunchAgents that are not loaded."""
    import plistlib
    pattern = re.compile(os.environ.get('FLOW_SENTINEL_TASKS', r'^local\.brain\.'))
    domain = 'gui/%d' % os.getuid()
    def launchctl(*argv):
        return subprocess.run(['/bin/launchctl', *argv], capture_output=True, timeout=timeout,
                              encoding='utf-8', errors='replace')
    listing = launchctl('print', domain)
    if listing.returncode:
        raise RuntimeError('launchctl_print_failed: ' + listing.stderr[:240])
    labels = sorted({label for label in re.findall(r'(?m)^\s+(?:-|\d+)\s+(?:-|-?\d+)\s+(\S+)\s*$', listing.stdout)
                     if pattern.search(label)})
    disabled = set(re.findall(r'"([^"]+)" => (?:true|disabled)', launchctl('print-disabled', domain).stdout))
    agents = Path.home() / 'Library' / 'LaunchAgents'
    def load(path):
        try:
            with open(path, 'rb') as handle:
                return plistlib.load(handle)
        except (OSError, ValueError, plistlib.InvalidFileException):
            return None
    tasks, seen = [], set()
    for label in labels:
        printed = launchctl('print', domain + '/' + label)
        if printed.returncode:
            continue
        path = re.search(r'(?m)^\tpath = (.+)$', printed.stdout)
        plist = load(path.group(1).strip() if path else agents / (label + '.plist')) or {}
        tasks.append(launchd_task(label, printed.stdout, plist, label in disabled))
        seen.add(label)
    for path in sorted(agents.glob('*.plist')):
        plist = load(path)
        label = str((plist or {}).get('Label') or path.stem)
        if plist is not None and pattern.search(label) and label not in seen:
            tasks.append(launchd_task(label, None, dict(plist, _path=str(path)), label in disabled))
    return tasks

def task_snapshot(timeout=6):
    if LAUNCHD:
        return launchd_snapshot(timeout)
    completed = subprocess.run(['powershell', '-NoProfile', '-Command', PS],
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), capture_output=True,
        timeout=timeout, encoding='utf-8', errors='replace')
    if completed.returncode:
        raise RuntimeError('scheduled_task_query_failed: ' + completed.stderr[:240])
    data = json.loads(completed.stdout.lstrip('\ufeff'))
    return data if isinstance(data, list) else [data]

def date(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        parsed = datetime.strptime(value, '%m/%d/%Y %H:%M:%S')
    return parsed.astimezone(timezone.utc)

def duration(value):
    match = re.fullmatch(r'P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?', value or '')
    if not match:
        return None
    days, hours, minutes, seconds = (float(x or 0) for x in match.groups())
    return days*86400 + hours*3600 + minutes*60 + seconds or None

def interval(task):
    values = []
    for trigger in task.get('triggers', []):
        if trigger.get('enabled') is False:
            continue
        value = duration(trigger.get('interval'))
        days = trigger.get('days', trigger.get('DaysInterval'))
        weeks = trigger.get('weeks', trigger.get('WeeksInterval'))
        if value:
            values.append(value)
        elif days:
            values.append(int(days)*86400)
        elif weeks:
            values.append(int(weeks)*604800)
    # Multiple daily start times can make the cadence shorter than a day.
    starts = sorted({date(t.get('start')).hour*3600 + date(t.get('start')).minute*60
                     for t in task.get('triggers', [])
                     if t.get('days') == 1 and t.get('start') and t.get('enabled') is not False})
    if len(starts) > 1:
        values.append(max(b-a for a,b in zip(starts, starts[1:]+[starts[0]+86400])))
    return min(values) if values else None

def references(text, parent):
    found = set()
    for raw in ABS.findall(text):
        found.add(Path(raw.replace('\\\\', '\\')))
    for raw in QUOTED.findall(text):
        raw = raw.replace('\\\\', '\\')
        if ':' in raw and re.match(r'^[A-Za-z]:[\\/]',raw) and not re.search(r'\.(?:exe|py)\s+[-\w]',raw):
            found.add(Path(raw))
        elif not re.search(r'[\s$%{}*]',raw):
            found.add(parent / raw)
    return sorted((p for p in found if allowed(p)), key=str)

def expand_shell(code, parent):
    """POSIX: substitute the simple path variables a zsh/sh runner sets (NAME=$HOME/..., NAME=${X:-default},
    ${0:A:h} for the script's own folder) so the literal paths they build can be followed. Nothing is executed."""
    values = {'HOME': str(Path.home())}
    sub = lambda text: re.sub(r'\$\{0:A:h\}', str(parent), re.sub(
        r'\$\{?(\w+)\}?', lambda m: values.get(m.group(1), m.group(0)), text))
    for name, value in re.findall(r'(?m)^\s*(?:export\s+|local\s+)?([A-Za-z_]\w*)=(\S+)', code):
        default = re.fullmatch(r'\$\{\w+:-(.+)\}', value)
        value = sub((default.group(1) if default else value).strip('"\''))
        if value.startswith('/') and '$' not in value:
            values[name] = value
    return sub(code)

def launcher_references(text, parent):
    code = '\n'.join(line for line in text.splitlines()
                     if not line.lstrip().startswith(("'", '#', 'REM ')))
    if os.name != 'nt':
        code = expand_shell(code, parent)
    # Expand only the current user's home literal, never arbitrary environment secrets.
    code = re.sub(r'(?i)["\']\s*&\s*home\s*&\s*["\']',str(Path.home()).replace('\\','/'),code)
    refs = references(code,parent)
    refs.extend(parent/filename for filename in re.findall(r'(?<![\\/\w])([\w.-]+\.py)\b',code))
    refs.extend(parent/filename for filename in re.findall(r'>>?\s*([\w.-]+\.log)\b',code,re.I))
    variables = {name.casefold():value for name,value in re.findall(
        r'(?m)^\s*\$(\w+)\s*=\s*["\']([A-Za-z]:[^"\']+)["\']',code)}
    for variable,literal in re.findall(r'Join-Path\s+\$(\w+)\s+["\']([^"\']+\.log)["\']',code,re.I):
        if variable.casefold() in variables:
            refs.append(Path(variables[variable.casefold()])/literal)
    return [p for p in refs if allowed(p)]

def discover(task, deadline, cache):
    """Follow literal script references, never execute or import their contents."""
    pending = []
    for action in task.get('actions', []):
        parent = Path(action.get('WorkingDirectory') or '.')
        pending.extend((p, 0) for p in references(
            (action.get('Execute') or '')+' '+(action.get('Arguments') or ''), parent))
    visited, logs, gaps = set(), set(), []
    while pending and time.monotonic() < deadline and len(visited) < 12:
        path, depth = pending.pop(0)
        if path in visited:
            continue
        visited.add(path)
        if '.log' in path.name.lower():
            if path.is_file():
                logs.add(path)
            else:
                alternatives = [path.parent.parent/path.name,path.parent/'logs'/path.name,
                                path.parent.parent/'logs'/path.name]
                found = next((p for p in alternatives if allowed(p) and p.is_file()),None)
                if found:
                    logs.add(found)
                else:
                    gaps.append('missing_log:' + str(path))
            continue
        if depth > 3:
            continue
        try:
            if path not in cache:
                with path.open('rb') as handle:
                    cache[path] = handle.read(256*1024).decode('utf-8-sig', 'replace')
            text = cache[path]
            parent = path.parent
            # Launchers often cd before invoking a relative child.
            directory = re.search(r'(?im)^\s*(?:sh\.CurrentDirectory|Set-Location)\s*=?\s*["\']([^"\']+)["\']',text)
            if directory:
                parent = Path(directory.group(1))
            # Comments and Python docstrings contain example commands, unrelated logs,
            # and old paths. Follow launcher code only; Python children contribute logs.
            if path.suffix.lower() == '.py':
                import ast
                try:
                    tree = ast.parse(text)
                    literals = [n.value for n in ast.walk(tree) if isinstance(n,ast.Constant)
                                and isinstance(n.value,str) and '\n' not in n.value]
                    refs = []
                    for literal in literals:
                        if re.search(r'\.log(?:\.child)?$',literal,re.I):
                            refs.extend(references('"'+literal+'"',parent))
                except SyntaxError:
                    refs = []
            else:
                refs = launcher_references(text,parent)
            pending.extend((p, depth+1) for p in refs if allowed(p))
        except OSError:
            gaps.append('unreadable_script:' + str(path))
    if pending:
        gaps.append('discovery_budget_exhausted')
    return sorted(logs, key=str), gaps

FAIL = re.compile(r'(?i)\b(refused|error|failed|failure|exception|traceback|RuntimeError|ValueError|PermissionError|BREACH|timeout|timed out|past its .*cap|hourly_runner_already_active)\b|exited [1-9]\d*|\b(?:rc|exit_code|returncode)\s*[=:]\s*[1-9]\d*')
SUCCESS = re.compile(r'(?i)\b(published|succeeded|success|healthy|completed successfully|uploaded|pushed)\b|\bdone:|push: nothing changed|cycle completed|verdict:\s*\*?\*?PASS\b|\bfailed\s+0\b|exited 0\b|\b(?:rc|exit_code|returncode)\s*(?:[=:]\s*)?0\b')

def signature(line):
    # Avoid copying private log text into machine artifacts: use a short category.
    exception = re.search(r'\b(?:RuntimeError|ValueError|PermissionError): ([\w_]+)', line)
    if exception:
        return exception.group(1)
    refused = re.search(r'REFUSED:\s*([^:]+)', line)
    if refused:
        value = refused.group(1).split(' near ')[0]
        if 'private label' in value:
            return 'private_labels_refused'
        value = re.sub(r'\d+', '#', value).strip()
        return value[:100]
    match = FAIL.search(line)
    return re.sub(r'\d+', '#', match.group(0).lower()) if match else None

def analyze_log(path):
    try:
        with Path(path).open('rb') as handle:
            handle.seek(0, 2)
            size = handle.tell()
            offset = max(0, size-65536)
            handle.seek(offset)
            text = handle.read(65536).decode('utf-8', 'replace')
        lines = text.splitlines()[1 if offset else 0:][-300:]
    except OSError as exc:
        return {'path': str(path), 'error': type(exc).__name__}
    failures = []
    last_failure = None
    for line in lines:
        # JSON booleans/null and counters named error/failed are healthy diagnostics.
        if re.search(r'(?i)["\'](?:error|failure|failed)["\']\s*:\s*(?:null|false|0)\b',line) and not re.search(r'(?i)REFUSED|Traceback|Exception',line):
            continue
        if SUCCESS.search(line) and not re.search(r'(?i)REFUSED|\bERROR:|\bBREACH:',line):
            failures = []
            last_failure = None
        elif FAIL.search(line):
            key = signature(line)
            failures.append(key)
            stamp = re.search(r'\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d', line)
            last_failure = stamp.group(0) if stamp else None
    count = Counter(failures)
    key = failures[-1] if failures else None
    repeats = count[key] if key else 0
    return {'path': str(path), 'mtime': datetime.fromtimestamp(Path(path).stat().st_mtime, timezone.utc).isoformat(),
            'failure': failures[-1] if failures else None, 'last_failure_at': last_failure,
            'repeating_failure': key if repeats >= 3 else None, 'repeats': repeats}

def audit(tasks, now, deadline, inspect_logs=True):
    findings, coverage, cache, log_cache = [], [], {}, {}
    ordered = sorted(tasks, key=lambda t: (t['name'] not in FIRST,
                                          t.get('last_result') in (0,None), t.get('state')=='Disabled'))
    for task in ordered:
        name = task['name']
        state = task.get('state', '')
        result = task.get('last_result')
        cadence = interval(task)
        last = date(task.get('last_run'))
        item = {'name': name, 'state': state, 'last_result': result,
                'last_run': task.get('last_run'), 'interval_seconds': cadence}
        # Record all nonzero values; running/disabled status is context, not proof of failure.
        if result not in (0, None):
            findings.append({**item, 'kind': 'nonzero_result',
                'classification': 'running_status' if state == 'Running' else
                                  'disabled_status' if state == 'Disabled' else 'failure'})
        if cadence and last and (now-last).total_seconds() > cadence*3:
            findings.append({**item, 'kind': 'stale_run', 'age_seconds': round((now-last).total_seconds()),
                             'classification': 'disabled_status' if state == 'Disabled' else 'failure'})
        logs, gaps = discover(task, min(deadline,time.monotonic()+0.4), cache) if inspect_logs else ([], [])
        for path in logs:
            if time.monotonic() >= deadline:
                gaps.append('log_budget_exhausted')
                break
            if path not in log_cache:
                log_cache[path] = analyze_log(path)
            evidence = log_cache[path]
            if evidence.get('failure'):
                findings.append({**item, 'kind': 'log_failure', 'classification':
                    'disabled_status' if state == 'Disabled' else 'failure', **evidence})
        coverage.append({'name': name, 'logs': [str(p) for p in logs], 'gaps': gaps,
                         'interval_known': cadence is not None})
    return findings, coverage

def hook_lines(report):
    failed = sorted({f['name'] for f in report['findings'] if f['classification']=='failure'})
    repeats = sum(bool(f.get('repeating_failure')) for f in report['findings'])
    gaps = sum(not c['logs'] or bool(c['gaps']) for c in report['coverage'])
    return [f"flow_sentinel: {len(report['tasks'])} tasks; {len(failed)} flows need review; {report['elapsed_seconds']:.2f}s",
            'flows: ' + (', '.join(failed) or 'none'),
            f"logs: {repeats} repeating failures; {gaps} flows with coverage gaps; sentinel.json has evidence"]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--tasks-file', type=Path)
    parser.add_argument('--no-logs', action='store_true')
    parser.add_argument('--now', help='ISO timestamp for replaying recorded snapshots only')
    args = parser.parse_args()
    start = time.monotonic()
    if args.now and not args.tasks_file:
        parser.error('--now requires --tasks-file')
    now = date(args.now) if args.now else datetime.now(timezone.utc)
    error = None
    try:
        tasks = json.loads(args.tasks_file.read_text(encoding='utf-8-sig')) if args.tasks_file else task_snapshot()
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        tasks, error = [], str(exc)
    findings, coverage = audit(tasks, now, start+16, not args.no_logs)
    report = {'observed_at': datetime.now(timezone.utc).isoformat(), 'task_evaluation_at': now.isoformat(),
              'task_source': str(args.tasks_file) if args.tasks_file else 'live_launchctl' if LAUNCHD else 'live_powershell',
              'elapsed_seconds': round(time.monotonic()-start, 3),
              'query_error': error, 'tasks': tasks, 'findings': findings, 'coverage': coverage}
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir/'sentinel.json').write_text(json.dumps(report, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
    lines = hook_lines(report)
    if error:
        lines[0] = f"flow_sentinel: task query unavailable; {report['elapsed_seconds']:.2f}s"
        lines[1] = 'flows: task query unavailable; see sentinel.json'
    print('\n'.join(lines))
    return 2 if error else 0

if __name__ == '__main__':
    raise SystemExit(main())
