# Scheduled tasks on Windows

The Windows half of the brain's scheduled jobs: one Task Scheduler XML file per job, and `run_hidden.vbs`, the
hidden launcher for the jobs whose own launcher the framework does not ship.

Every task here is our reading of what the creator published in the framework. His own task exports are asked
for (docs/PLAN.md, "What waits on the creator"), so names, schedules and settings may change when they arrive.

## How they are installed

With `install_jobs` in the answers on a Windows system, `installer/install.py` writes every file in this folder,
tokens expanded, into `<brain folder>\local\scheduler\`. The XML files are written as UTF-16 with backslash paths
and every value XML-escaped; `run_hidden.vbs` goes beside them. With `load_jobs` as well, and only when the
install goes into the real home, each XML file is registered:

    schtasks /create /tn "\Brain\brain-<job>" /xml "<brain folder>\local\scheduler\brain-<job>.xml"

A task that already exists is left as it is. To turn a job off, disable its task
(`schtasks /change /tn "\Brain\brain-<job>" /disable`); to remove one, `schtasks /delete /tn "\Brain\brain-<job>" /f`.
Uninstalling the brain removes the files in `local\scheduler` but does not unregister the tasks.

## What every task has in common

- The action is `wscript.exe //B //Nologo <launcher>.vbs`, and the launcher starts its program with window style 0
  (hidden from the moment the process is created) and waits for it. No console window opens or flashes. This is
  the pattern of the framework's own launchers and of its task installers (`governor/install_compute_governor.ps1`,
  `fleet/supervisor/install_task.ps1`, `resilience/install_task.ps1`).
- The task runs as the logged-on user with an interactive token and the least privilege: never elevated, never
  with a stored password. The installer names the user as `DOMAIN\user` (`{{WIN_USER}}`, from `USERDOMAIN` and
  `USERNAME`) in the principal and in the logon triggers, as the framework's task installers do.
- The two daily tasks (`brain-dream`, `brain-graph-build`) start from the day after install (`{{START_DATE}}`), so
  registering one never counts an hour already past today as a missed run. The repeating tasks start from a fixed
  date in the past and run from their next slot.
- A new run is not started while one is still going (IgnoreNew). Tasks run on battery, start late when a run was
  missed, and run at Task Scheduler's priority 7 (below normal), except the three graph tasks at 6: the
  framework's `brain_graph/bin/run_graph.py` records that the creator registered them at 6 because 7 starved the
  hourly capture of disk access.

## The tasks

| Task | Mac job | Schedule | Runs | Based on |
|---|---|---|---|---|
| `brain-dream` | `local.brain.dream` | daily 03:30 | `local\runtime\dreaming\launch_dream.vbs` | `framework/dreaming/launch_dream.vbs`, `run_dream.ps1`; the 03:30 time from `framework/docs/COGNITIVE_ARCHITECTURE.md` (task BrainDream) |
| `brain-docexpand` | `local.brain.docexpand` | hourly | `local\runtime\brain_graph\bin\doc_expand_launcher.vbs` | `framework/brain_graph/bin/doc_expand_launcher.vbs` (its header asks for an hourly task) |
| `brain-highbroadcast` | `local.brain.highbroadcast` | hourly | `local\brain-repo\12_cognitive_architecture\delegation\high_broadcast_launcher.vbs` | `framework/delegation/high_broadcast_launcher.vbs`, `high_broadcast.py` (task HighMethodBroadcast) |
| `brain-fleet-autorecover` | `local.brain.fleet.autorecover` | at logon | `local\runtime\fleet\autorecover.vbs` | `framework/fleet/autorecover.vbs`, `autorecover.ps1` (does nothing unless `fleet\AUTORECOVER_ON` exists) |
| `brain-governor` | `local.brain.governor` | at logon, no time limit | `...\compute_governor\launch_compute_governor.vbs` | `framework/governor/install_compute_governor.ps1` (task ComputeGovernor) |
| `brain-governor-alivecheck` | (the Mac job's KeepAlive) | every 30 min, 5 min limit | `...\compute_governor\launch_alive_check.vbs` | the same installer (task ComputeGovernorAliveCheck) |
| `brain-graph-build` | `local.brain.graph.build` | 00:37, 06:37, 12:37, 18:37 | `run_graph.py build` through `run_hidden.vbs` | `framework/brain_graph/bin/run_graph.py` (its docstring gives the schedule and names a `run_graph.vbs` that does not ship) |
| `brain-graph-capture` | `local.brain.graph.capture` | hourly at :07 | `run_graph.py capture` through `run_hidden.vbs` | the same |
| `brain-graph-fast` | `local.brain.graph.fast` | every 5 min | `run_graph.py fast` through `run_hidden.vbs` | the same |
| `brain-mathtransport` | `local.brain.mathtransport` | every 15 min | `math_transport.py run` through `run_hidden.vbs`, with the Mac job's environment and its off flag `dreaming\MATH_TRANSPORT_OFF` | `framework/dreaming/run_dream.py` (the creator runs the transport every 15 minutes from Task Scheduler); task BrainMathTransport15m in `features.json` |
| `brain-slowprobe` | `local.brain.slowprobe` | every 10 min | `slow_probe.py` through `run_hidden.vbs` | `framework/dreaming/slow_probe.py` (a ten-minute windowless task; on Windows it is the probe itself, on the Mac it hands over to `slow_probe_mac.py`) |
| `brain-recallkeeper` | `local.brain.recallkeeper` | at logon, no time limit | `recall_keeper.py` through `run_hidden.vbs`, with the Mac job's `MATHBRAIN_*` environment | `framework/dreaming/recall_keeper.py` (on Windows: windowless, from a launcher at logon, never with `python -s`) |
| `brain-embeddingrefresh` | `local.brain.embeddingrefresh` | every 3 hours | `brain-data\tools\embedding_refresh_job.py` through `run_hidden.vbs`, off flag `dreaming\EMBEDDING_REFRESH_OFF` | the creator's BrainEmbeddingRefresh (named in `features.json`); the job script does what the Mac's `embedding_refresh_job.sh` does: the incremental build, the publish only after a good build, the word index only when stale, and nothing while a dream holds `dream.lock` |

The governor runs as two tasks, as the framework's installer registers it: Task Scheduler has no "restart when it
dies", so a second task checks the heartbeat every 30 minutes. Registering does not start the governor; it starts
at the next logon or at the first alive check.

`run_hidden.vbs` takes `/dir:` (working folder), `/log:` (output appended there through `cmd /c`), `/off:` (a flag
file that skips the run) and `/env:` (variables, separated by `|`), then the program and its arguments. The Python
it runs is the one named in the answers file.

## Kit tasks

A kit's task is not written by the install. `brain.py kit setup <kit>` writes it into the same folder, the same
way (`brain-clusterwatch`, every 10 minutes, for the cluster kit), and prints the `schtasks /create` line to run once
the kit's site file is filled.

## Left out

- `local.brain.auditsample`, `local.brain.errorgraphupload`, `local.brain.localbackup`: tools of the Mac brain
  (shell scripts and `brain-data/tools`), with no Windows form in the framework. `features.json` marks them Mac
  only.

## Not checked yet

- Registration as a user who is not an administrator. The install test registers `brain-governor` on GitHub's
  Windows runner, whose account is an administrator.
- Task names: seven tasks are registered under the creator's own names at the root of the scheduler
  (`BrainDream`, `ComputeGovernor`, `ComputeGovernorAliveCheck`, `HighMethodBroadcast`, `FleetAutoRecover`,
  `BrainMathTransport15m`, `BrainGraphCapture1h`), because the framework's scripts look them up by those names
  (the high-method self-test, the governor's uninstall). The rest go under `\Brain\brain-<job>`.
- The recall keeper serves only clients whose `MATHBRAIN_*` variables match its own byte for byte
  (`recall_protocol.py`). The task sets them with backslash paths; the session environment written on Windows has
  to use the same spelling.
