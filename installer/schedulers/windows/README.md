# Scheduled tasks on Windows

The Windows half of the brain's scheduled jobs: one Task Scheduler XML file per job, and two launchers.
`run_graph.vbs` is the creator's hidden launcher for the graph tasks; `run_hidden.vbs` is the package's own, for the
jobs whose launcher he has not published.

Ten of the files are the creator's own task exports (the framework's `docs/brain_for_all/windows_tasks`), mapped to
this brain's layout and named as he names them, since the framework's scripts look tasks up by those names. The
eleventh export, `FleetContinuitySupervisor`, is the fleet kit's task (`kits/fleet`). Five more files are the
package's own tasks, for jobs his exports do not cover.

## How they are installed

On a Windows system `installer/install.py` writes the XML file of each job the answers ask for
(`installer/jobs.json` lists the jobs; the interview suggests the dream, the governor and the recall keeper on and
the rest off, and `"install_jobs": true` in an answers file without `"jobs"` asks for all of them) and
`run_hidden.vbs`, tokens expanded, into `<brain folder>\local\scheduler\`, and `run_graph.vbs` into
`<brain folder>\local\runtime\brain_graph\bin\`, beside `run_graph.py`, where the creator keeps it. The XML file of
every job left off goes into `<brain folder>\local\scheduler\off\`, where nothing registers it. The XML files are
written as UTF-16 with backslash paths and every value XML-escaped. With `load_jobs` as well, and only when the
install goes into the real home, each XML file in `local\scheduler` is registered:

    schtasks /create /tn "\<task name>" /xml "<brain folder>\local\scheduler\<file>.xml"

The task name is the file's name for the creator's tasks (`\BrainDream` from `BrainDream.xml`), the creator's name
for four of the package's own (`\ComputeGovernor`, `\ComputeGovernorAliveCheck`, `\BrainEmbeddingRefresh`, which the
framework's governor installer and recall refresh name, and `\SlowProbe10m`, which the probe's messages name), and
`\Brain\<file>` for the other one, `\Brain\brain-recallkeeper` (`install.py`, `task_name`). A task already
registered under the name is left as it is. To turn a job off, disable
its task (`schtasks /change /tn "\BrainDream" /disable`) or create its flag file (the table below); a job is never
removed from the package to turn it off. To remove a task, `schtasks /delete /tn "<task name>" /f`. Uninstalling the
brain removes the tasks this install registered, each only while it still runs from this brain folder, then the files
it wrote.

## Mapping the creator's exports

His exports name his own machine. The mapping changes only that, and keeps his triggers and settings as he
exported them:

- `%USERPROFILE%\.claude\dreaming`, `\.claude\brain_graph`, `\.claude\fleet` become
  `<brain folder>\local\runtime\dreaming`, `...\brain_graph`, `...\fleet`; `%USERPROFILE%\brain-repo` becomes
  `<brain folder>\local\brain-repo` (all through the install's `{{USERPROFILE}}`, `{{BRAIN_PARENT}}`,
  `{{BRAIN_NAME}}`). Every path in an action is quoted.
- His `{{USER}}` becomes `{{WIN_USER}}`, the installing account as `DOMAIN\user`, in the principal and the logon
  triggers. The principal also states `LeastPrivilege`, which his exports leave to the default (the same).
- His start times carry his machine's offset (`+02:00`); the offset is dropped, so a time is the user's local time.
  The repeating tasks keep his start date and time (so his minute past the hour); the daily and weekly tasks start on
  the day after install (`{{START_DATE}}`), so registering one never counts a slot already past today as a missed run.
- The descriptions are rewritten in plain words; `Author` and `URI` are dropped (Task Scheduler sets them).
- `run_graph.vbs`: his folder becomes the brain folder; his `C:\Python314\pythonw.exe` becomes the `pythonw.exe`
  beside the Python the brain was installed with (that Python itself when there is none); and it sets `BRAIN_SLUG`,
  the Claude Code project folder the graph capture reads, which the graph scripts would otherwise derive from the home
  folder, a different folder for most installs.

## The tasks

| Task | File | Schedule | Runs | Mac job |
|---|---|---|---|---|
| `\BrainDream` | `BrainDream.xml` | daily 02:30, 10:30, 18:30, wakes the machine, 8 h limit | `local\runtime\dreaming\launch_dream.vbs` (run_dream.ps1); off: `dreaming\STOP` | `local.brain.dream` |
| `\BrainDocExpand1h` | `BrainDocExpand1h.xml` | hourly at :37, 30 min limit | `local\runtime\brain_graph\bin\doc_expand_launcher.vbs` | `local.brain.docexpand` |
| `\BrainGraphBuild6h` | `BrainGraphBuild6h.xml` | every 6 h from 05:37, priority 6 | `run_graph.vbs build` | `local.brain.graph.build` |
| `\BrainGraphCapture1h` | `BrainGraphCapture1h.xml` | hourly at :07, priority 6 | `run_graph.vbs capture` | `local.brain.graph.capture` |
| `\BrainGraphFast5m` | `BrainGraphFast5m.xml` | every 5 min, priority 6 | `run_graph.vbs fast` | `local.brain.graph.fast` |
| `\BrainHumannessWeekly` | `BrainHumannessWeekly.xml` | Mondays 03:30; registered disabled | `local\runtime\dreaming\launch_humanness.vbs` (humanness_check.ps1, a headless Claude session) | none (feature `humanness_check`, off) |
| `\BrainMathTransport15m` | `BrainMathTransport15m.xml` | every 15 min, 20 min limit, priority 5 | `math_transport.py run` through `run_hidden.vbs`; off: `dreaming\MATH_TRANSPORT_OFF` | `local.brain.mathtransport` |
| `\BrainOwnerPromptsHourly` | `BrainOwnerPromptsHourly.xml` | hourly at :05, not on battery | `owner_prompts_hourly.py` through `run_hidden.vbs`; off: `dreaming\OWNER_PROMPTS_HOURLY_OFF` | none (`nightly_dream.sh` rebuilds the layers when stale) |
| `\FleetAutoRecover` | `FleetAutoRecover.xml` | at logon after 1 min, not on battery; registered disabled | `local\runtime\fleet\autorecover.vbs` (does nothing unless `fleet\AUTORECOVER_ON` exists) | `local.brain.fleet.autorecover` |
| `\HighMethodBroadcast` | `HighMethodBroadcast.xml` | hourly at :44, not on battery | `local\brain-repo\12_cognitive_architecture\delegation\high_broadcast_launcher.vbs` | `local.brain.highbroadcast` |
| `\ComputeGovernor` | `brain-governor.xml` | at logon, no time limit | `...\compute_governor\launch_compute_governor.vbs` | `local.brain.governor` |
| `\ComputeGovernorAliveCheck` | `brain-governor-alivecheck.xml` | every 30 min, 5 min limit | `...\compute_governor\launch_alive_check.vbs` | (the Mac job's KeepAlive) |
| `\BrainEmbeddingRefresh` | `brain-embeddingrefresh.xml` | every 3 hours | `brain-data\tools\embedding_refresh_job.py` through `run_hidden.vbs`; off: `dreaming\EMBEDDING_REFRESH_OFF` | `local.brain.embeddingrefresh` |
| `\Brain\brain-recallkeeper` | `brain-recallkeeper.xml` | at logon, no time limit | `recall_keeper.py` through `run_hidden.vbs`, with the Mac job's `MATHBRAIN_*` environment | `local.brain.recallkeeper` |
| `\SlowProbe10m` | `brain-slowprobe.xml` | every 10 min | `slow_probe.py` through `run_hidden.vbs` | `local.brain.slowprobe` |

Two of the creator's launchers are not public, `math_transport_launcher.vbs` and `owner_prompts_launcher.vbs`, so
those two tasks keep his name, triggers and settings and run through `run_hidden.vbs`, with the environment and off
flag the Mac runs the same job with. They change to his launchers when he publishes them.

Two tasks are registered disabled. His export of the weekly writing check is enabled; the package disables it,
because the check starts an unattended Claude session (`claude -p` with every permission skipped), the feature ships
off, and its PowerShell form does not read the `HUMANNESS_OFF` flag the Mac form reads, so the task is its only
switch; enable it to turn the check on. Fleet recovery is disabled in his export too, and is gated four times over (the opt-in flag, once per boot, unclean boot only, the relaunch lock); enable the
task and create the flag to use it.

The package's own five: the governor runs as two tasks, as the framework's `governor/install_compute_governor.ps1`
registers it (Task Scheduler has no "restart when it dies", so the second task checks the heartbeat every 30
minutes; registering does not start the governor, it starts at the next logon or the first alive check). The recall
refresh, the recall keeper and the slowness probe follow the framework's scripts (`bm25_refresh_if_stale.py`,
`recall_keeper.py`, `slow_probe.py`; the probe is registered as `SlowProbe10m`, the name its own messages use). An install over an earlier one removes
the names that install gave the same jobs (`\Brain\brain-docexpand`, `\Brain\brain-graph-build`,
`\Brain\brain-graph-fast`, `\Brain\brain-slowprobe`) once the new task is registered.

`run_hidden.vbs` takes `/dir:` (working folder), `/log:` (output appended there through `cmd /c`), `/off:` (a flag
file that skips the run) and `/env:` (variables, separated by `|`), then the program and its arguments. The Python
it runs is the one named in the answers file.

## The fleet kit's task

`FleetContinuitySupervisor` is written by `brain.py kit setup fleet` (`kits/fleet`), not by the install. The
creator's export runs `%USERPROFILE%\.claude\fleet\codex_continuity\launch_supervisor.vbs`, which is the framework's
`fleet/supervisor/launch_supervisor.vbs` installed where his `fleet/supervisor/install_task.ps1` puts it. In this
layout the supervisor is installed to `local\runtime\fleet\supervisor`, and that launcher takes `pythonw.exe` from
the PATH and passes no `--manifest`, so the kit's
task keeps his name, triggers and limits and runs the supervisor through `run_hidden.vbs`.

## Kit tasks

A kit's task is not written by the install. `brain.py kit setup <kit>` writes it into the same folder, the same
way (`brain-clusterwatch`, every 10 minutes, for the cluster kit; `brain-fleet-supervisor.xml`, registered as
`\FleetContinuitySupervisor`, for the fleet kit), and prints the `schtasks /create` line to run once the kit's site
file is filled.

## Tested

The install test (`tests/install/run_install_test.py`, run by `.github/workflows/install.yml`) checks on every system
that each file parses, registers under the name above, holds no spelling of the creator's machine, and runs only
launchers and scripts the installed brain has. On the Windows runner it registers every task from its installed
file under a throwaway name, disabled, queries it and deletes it, and runs the governor's PowerShell tests and the
dream sync's controls from the installed copy.

## Left out

- `local.brain.auditsample`, `local.brain.errorgraphupload`, `local.brain.localbackup`: tools of the Mac brain
  (shell scripts and `brain-data/tools`), with no Windows form in the framework. `features.json` marks them Mac
  only.
- The hook reaper (`dreaming/hook_reaper.py`, launched by `hook_reaper.vbs`; the framework docs say every 15
  minutes): the creator's exports have no task for it, so nothing registers it and orphaned hook processes are not
  reaped on Windows. The files ship; a task waits on the maker's word.

## Not checked yet

- Registration as a user who is not an administrator. GitHub's Windows runner account is an administrator.
- A task actually firing on schedule and running hidden: the runner registers the tasks disabled.
- The recall keeper serves only clients whose `MATHBRAIN_*` variables match its own byte for byte
  (`recall_protocol.py`). The task sets them with backslash paths; the session environment written on Windows has
  to use the same spelling.
