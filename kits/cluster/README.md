# The cluster kit

Lets Claude Code agents run numerics on a Slurm compute cluster for you: scripts go up through git (or a copy of a
folder), jobs are submitted within a job-hour budget you set, a watcher notices when they start and end, and the
data comes back with a record of where it came from. Every step goes through one tool, so there is one ledger of
what was asked, submitted, cancelled and fetched.

It ships **not set up**. Until you run the setup step, the tool refuses every command with one line naming that step,
and its hooks say nothing. Set it up with Claude when you are ready:

    python <brain folder>/brain.py kit setup cluster

Claude then walks you through [SETUP.md](SETUP.md): an ssh key, the VPN if your cluster needs one, a test
connection, the account and partitions, and the budget. What it learns goes into one site file,
`<brain folder>/local/agents_work/cluster-agent/site.json` ([site.example.json](site.example.json) lists every field
with what it means). Nothing about any particular cluster is written anywhere else.

## Where it came from

The brain's maker wrote these tools for the cluster they use, and ran them there for real work: the
tool, the five hooks, the skill and the watcher job. This kit is the same code made general. Every value that was
specific to that cluster (its name, host and login, the VPN step, partitions and their longest time limit, the
budget, remote paths, the Julia path and the module lines) now comes from the site file, and the names are generic
(`cluster.py`, `cluster_guard.py`, and so on). The logic and every guard are kept.

Changes beyond the renaming:

- The budget lives in the site file (`budget_job_hours`, per day or week) instead of a separate BUDGET file.
- An optional Slurm account: when the site names one and a script does not, `submit` adds `--account`.
- A second connection mode, `direct`, for clusters that take an ssh key with no second factor. The original only
  rides a connection the user opened by hand (`shared`, still the default); OpenSSH on Windows cannot share a
  connection, so `direct` is the mode for Windows. In `direct` mode each remote command is one ssh login.
- A `site` verb that prints the site file (no network), which the skill reads before writing scripts.
- Windows: file locks for Windows as well as the Mac; `push` and `fetch` copy by tar through ssh there (Windows has
  no rsync); cluster paths typed with backslashes are read as `/`; `push-repo` sends files as committed, whatever
  `core.autocrlf` says; `lint` refuses a script with Windows line endings. See Windows below.
- A watcher bug fixed: a job in the ledger that the watcher had never seen, and that had left both the queue and the
  accounting records, crashed the poll; it is now marked GONE.

## What is in it

| Path in the kit | What it is |
|---|---|
| `brain-data/tools/cluster.py` | The tool. `--help` lists every verb by stage. Exit codes: 0 ok, 1 error, 2 connection down, 3 refused, 4 off, 5 not set up. |
| `brain-data/tools/test_cluster.py` | The tests, against a fake site file and a fake cluster (Python stand-ins for ssh and rsync, bash scripts for Slurm). No network. |
| `brain-data/hooks/cluster/cluster_guard.py` | PreToolUse (Bash): denies raw `sbatch`, `srun`, `salloc`, `scancel`, `scontrol` and `rm` sent to the cluster by ssh, scp, rsync or sftp, `rsync --delete` to it, and `ssh -O exit/stop` (which would close your login). Other calls to the cluster get a pointer to the tool. |
| `brain-data/hooks/cluster/cluster_stage.py` | PreToolUse, PostToolUse and PostToolUseFailure (Bash): logs every tool call to `activity.jsonl` and adds the audit notes (budget and PLAN before a submit, unpushed commits before a pull, the wait to start after a submit, the output count after a wait). |
| `brain-data/hooks/cluster/cluster_record.py` | PostToolUse (Bash): records which session submitted which job. |
| `brain-data/hooks/cluster/cluster_news.py` | UserPromptSubmit: tells a session about its own jobs' changes, and gives a status line when the prompt is about the cluster. |
| `brain-data/hooks/cluster/cluster_stop.py` | Stop: holds a stop once when the session's jobs are still running and nothing is waiting on them. |
| `agent_tools/skills/cluster/SKILL.md` | The skill: the whole chain from plan to report, with every cluster value taken from the site file. |
| `schedulers/launchd/local.brain.clusterwatch.plist` | The watcher job for a Mac (one poll every 10 minutes). |
| `kit.json` | What the setup step installs where, the hook wiring, the watcher job on each system, the off switches. |
| `site.example.json` | Every site field, with a comment for each. |

The kit's folders mirror the brain folder: `brain-data/...` lands at the same path in the brain folder, the skill in
`~/.claude/skills/cluster/`.

## Switches

Everything is in the state folder, `<brain folder>/local/agents_work/cluster-agent/`:
`OFF` turns the tool off; `GUARD_OFF`, `STAGE_OFF`, `RECORD_OFF`, `NEWS_OFF`, `STOP_HOOK_OFF` turn off one hook each;
`WATCH_OFF` pauses the watcher; `AWAKE_OFF` stops `wait` from keeping a Mac awake. The guard is a guardrail for
agents, not security: it reads commands, and a determined process can get around it.

## Tests

    python3 brain-data/tools/test_cluster.py

They need bash and git (on Windows, Git for Windows, whose bash plays the cluster); without bash the fake-cluster
tests are skipped with that reason and the rest still run. None of them needs a real cluster. The install test runs
them on Windows and the Mac.

## Windows

What runs there, against the fake cluster in the tests (no real cluster has been used from Windows yet):

- `direct` connection only, through Windows' own OpenSSH (`C:\Windows\System32\OpenSSH\ssh.exe`). A cluster that
  asks for a second factor on every login cannot be used from Windows; with `shared`, the tool says the connection is
  down and names `direct`.
- `push` and `fetch` stream tar through ssh instead of rsync, with rsync's layout (a folder fetched without a trailing
  `/` lands inside the destination). No rsync to install. A fetch that breaks starts over rather than resuming, and
  files pushed from Windows arrive without the executable bit (run scripts in a job with `bash x.sh`). Symbolic links
  in fetched data are left out on Windows, and a file whose name Windows cannot hold (one with `:` or `?`, say) stops
  the fetch with that name.
- `CLUSTER_COPY=tar` (or `rsync`) chooses the copy on any system.

Not covered: the stop hook cannot list processes with `ps`, so it fails open (it never holds a stop there), and `wait`
does not keep a Windows machine awake.
