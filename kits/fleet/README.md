# The fleet kit

The framework's continuity supervisor (`framework/fleet/supervisor/supervisor.py`, installed to
`<brain>/local/runtime/fleet/supervisor`) keeps chosen Codex threads working after their terminal stops. A stopped
process cannot be typed into, so the supervisor resumes the thread's saved session headlessly with
`codex exec resume` and a fixed continuation prompt, inside codex's read-only sandbox with approvals set to never and
the user's own codex config ignored. It never picks up a thread on its own: only threads listed in its manifest, each
with an end time, are served.

What it promises, on both systems:

- one roster row a minute in `events.jsonl` beside it, and state in `state.json`;
- at most two turns at once (one while the owner is at the keyboard), and none while the compute governor reports
  throttle or distress, or reports nothing;
- a codex process already running for a thread is adopted, never duplicated and never killed;
- one supervisor at a time (a named mutex on Windows, a lock file in its folder on the Mac), and one launch per
  thread at a time (a lock file created atomically);
- a turn counts as finished only when its saved transcript ends with the checkpoint footer the prompt asks for.

The creator built it for Windows. This kit adds the Mac twin and the pieces a user sets up:

- `manifest.example.json`, copied to `<brain>/local/fleet/supervisor/manifest.json`, the enrollment list. The kit
  reads "not set up" until no `<...>` value is left in it.
- The scheduled job. On the Mac a launchd job, `local.brain.fleet.supervisor`, every minute and at login. On Windows
  a Task Scheduler task registered as `\FleetContinuitySupervisor` (the creator's name, which the supervisor looks
  up to disable itself), at logon and every minute, started hidden through the package's `run_hidden.vbs`, as the
  creator's `install_task.ps1` sets it up. Setup writes the job and never loads or registers it.
- `test_fleet_supervisor.py`, the tests, run against a fake codex.

## How the Mac twin differs

Only where Windows has no Mac equivalent, behind an `os.name` check, so the Windows path is the creator's:

| Windows | Mac |
|---|---|
| named mutex `Local\...FleetContinuitySupervisor` | `fcntl.flock` on `supervisor.singleton.lock` in the supervisor's folder |
| the `codex.exe` the npm package vendors | the native binary `codex` on PATH resolves to (the Homebrew cask's), or the one the npm package vendors; more than one, or none, is refused |
| `-c windows.sandbox="unelevated"` | left out; codex's own read-only sandbox applies |
| `CREATE_NO_WINDOW` and below-normal priority for each turn | each turn in its own session, at nice 10 |
| when every worker is done, the scheduled task is disabled | the supervisor writes its own `STOP` file |

The Mac lock guards one supervisor folder; the Windows mutex guards the whole login session. Both refuse a second
supervisor started by the job.

## Off

- Everything: create `STOP` in `<brain>/local/runtime/fleet/supervisor`. A running supervisor exits within seconds and
  every later run exits at once. On Windows the supervisor then disables its task too. Remove `STOP` (and on Windows
  enable the task again) to resume. `brain.py feature off fleet_supervisor_kit` makes the file.
- One worker: `"enabled": false` on its row. A disabled worker is never launched again.
- The job itself: `launchctl bootout gui/$(id -u)/local.brain.fleet.supervisor` on the Mac,
  `schtasks /change /tn "\FleetContinuitySupervisor" /disable` on Windows.

## Not tested here

The tests run the supervisor against a fake codex. A real `codex exec resume` under the supervisor has not been run on
the Mac: that the flags it passes (`--ignore-user-config`, `--strict-config`, `--ignore-rules`) are accepted by a
given codex, and that codex's Mac sandbox denies the writes, is what the framework's `integration_probe.py` checks on
the user's machine (SETUP.md, step 5). The npm package's Mac layout is read from its Windows layout, not seen.
