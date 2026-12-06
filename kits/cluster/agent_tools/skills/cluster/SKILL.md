---
name: cluster
description: Run numerics on the user's Slurm compute cluster from start to finish - write the program and sbatch scripts, push them to GitHub, pull on the cluster, submit within the job-hour budget, wait for the jobs, resubmit what hit its time limit, fix what failed, fetch the data, run the analysis and report. Use when the user says "do the numerics on the cluster", "run this on the cluster", "submit the jobs", "check on the cluster jobs", "get the data back from the cluster", or asks for any part of that chain. Only on the user's request, never on your own initiative. Needs the cluster kit set up.
---

# Numerics on the cluster, start to finish

Everything on the cluster goes through one tool:

    python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/tools/cluster.py --agent <your mesh id> --help   # every verb, by stage

On Windows the command is `python`, not `python3` (there `python3` may be another interpreter, and a permission
rule written for `python` does not match it). Below, `cluster.py X` is short for that command with the verb X (write
it out in full in each call: the shell does not keep variables between calls).

The cluster itself (its name, host, how the user logs in, the account, the partitions and their longest time limit,
the job-hour budget, where run folders go, the Julia path, the module lines a submit script needs, where large data
may land) is in the site file, `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/agents_work/cluster-agent/site.json`.
`cluster.py site` prints it without touching the network. Read it before writing any script, and take every
cluster-specific value from there, never from memory.

If the tool answers "the cluster kit is not set up", stop and tell the user in one line: the kit needs its setup step
first (`python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain.py kit setup cluster`, which walks through SETUP.md). Do not
write a site file yourself outside that step.

Raw `ssh <host> sbatch/scancel/srun` is blocked by a hook; the tool does the same with a ledger and the budget.
The budget is the site's `budget_job_hours` per day (or per week): each job costs its time limit in hours, whatever
its size, over a rolling window. `cluster.py ledger` shows what is left.

Hooks follow every step (`~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/hooks/cluster/`): each cluster.py call is logged to
`activity.jsonl` in the kit's state folder; before a submit you are shown the budget and whether the project has a
PLAN; before a pull, local commits not yet on GitHub; after a submit, the wait to start; after a wait, the
output-count audit; after a fetch, the provenance to record. Your jobs' state changes reach you at each prompt, and a
stop with live jobs and nothing waiting on them is held once. On a Mac `wait` keeps the machine awake while it runs (a
sleeping machine drops the login). Read those notes; they are hints from the record, and you decide.

Run the whole chain when asked for the whole chain. When asked for one part ("check on the jobs", "get the data
back"), do that part. Steps you cannot do (the login, a budget refusal you cannot wait out, a decision about the
science) go to the user in one line, then carry on with what you can.

## 0. Before anything

- `cluster.py check`. On exit 2 the connection is down: the tool's message says what the user must do (the VPN step
  and the login from the site file). Ask them, and wait. Never try to log in yourself, store a password or close the
  connection.
- Register the task on the checklist, join the mesh and claim the project files you will write.
- Recall first: `brain.py recall` and `math_recall.py` for the question; the project's CLAUDE.md, STATUS and any
  cluster instructions file the project keeps. Copy the project's existing conventions; don't invent new ones.
- Write the plan to a file in the project before any run (`PLAN.txt`): the question, the observable, the parameters,
  the sizes and samples, every comparator and how each result will be scored, the expected run time and job-hours.
  (A plan that leaves a comparator open invites choosing it after seeing the data.)

## 1. Scripts, here on this machine

- A program (a `.jl` generator, say) and a submit script (`.sh`) in the project repository, beside the ones already
  there. Model the submit script on an existing one if the project has one; otherwise: `#!/bin/bash`, then
  `#SBATCH --partition=<one of the site's partitions>`, `--requeue`, `--nodes`, `--ntasks`, `--cpus-per-task=1`,
  `--mem`, `--time` (at most the site's `max_hours`; give it a margin of a third over the estimate),
  `--output=slurm.%N.%j.out`, `--error=slurm.%N.%j.err`; then `cd "$SLURM_SUBMIT_DIR"`, the site's `setup_lines`, and
  the program (for Julia, `~/<the site's julia path> <generator>.jl $args`). The tool adds the site's account when the
  script names none. Jobs are submitted from the repository root of the clone.
- Make the program resumable: each sample writes its own file, and a sample whose file exists is skipped. Then a
  job that hits its time limit or is preempted continues where it stopped when resubmitted. Without this, a resubmit
  starts over: say so in the plan.
- Test it locally first on a small size with `nice -n 10`, and time it: the local time per sample, scaled, is the
  estimate for `--time`.
- No job arrays, no `--exclusive`, no `sbatch` inside a script, no `rm -r`: `lint` refuses them.

## 2. GitHub, then the cluster

- Commit by path in the project repository and push to its own GitHub remote (never force; on a rejected push stop
  and tell the user).
- `cluster.py pull <clone>` (a path in the cluster home, such as `projects/thesis`). The tool refuses a pull that
  changes files a running job of that clone may use (a requeued job would restart on the new code); new files only
  are fine. Use `--anyway` only when the change cannot touch the running jobs, and say so.
- A repository with no clone on the cluster yet: `cluster.py run "git clone <url> <folder>"`. A separate copy for a
  one-off run: `cluster.py push-repo <repo> <run>` (the committed state, its commit recorded).
- Julia packages: `cluster.py env --pkg CSV --pkg DataFrames ...`. A missing one:
  `cluster.py run "~/<julia path> -e 'using Pkg; Pkg.add(\"Name\")'"`.

## 3. Submit

- `cluster.py lint <clone> <script> --arg <a>` then
  `cluster.py submit <clone> <script> --arg <a> --why "<what it answers, who asked>" --test-only` (Slurm checks it;
  nothing is queued), then the same without `--test-only`. `--time`, `--ntasks`, `--nodes` override the script's own
  values when given.
- A refusal for the budget says how much is left: shorten `--time` if the estimate allows, split the run, or wait for
  the window; if the plan needs more than the budget, tell the user.
- Note the job ids on your checklist task (`task_checklist_hook.py note`).

## 4. Watch and manage to completion

- Start `cluster.py wait <jobid> [<jobid> ...]` with the Bash tool's `run_in_background`; the session wakes when every
  job has ended, and the output says how each ended and what to do next. Do other work meanwhile, or end the turn
  saying what is running and when it should end.
- About an hour after a job starts, check it is healthy: `cluster.py tail <clone>/slurm.<node>.<jobid>.out`,
  `cluster.py count <clone>/data/<run> --name '*.csv'` against the expected total,
  `cluster.py errors <clone> --job <jobid>`. A job that will not finish inside its limit is better fixed now than
  resubmitted three times.
- When `wait` returns:
  - COMPLETED: check the output count against the plan; a shortfall is a failure, not a success.
  - TIMEOUT, PREEMPTED, NODE_FAIL: `cluster.py resubmit <jobid> --why "..."` (works for the user's own jobs too, from
    the submit line Slurm kept). Only when the program skips finished work; otherwise fix that first.
  - FAILED, OUT_OF_MEMORY: `cluster.py errors`, `cluster.py job <jobid>` (seff shows memory), fix the code or `--mem`,
    test locally, commit, push, pull, resubmit.
  - CANCELLED: find out who cancelled it before resubmitting.
  Then `wait` again on the new ids, until every job has completed.
- When the machine sleeps or the VPN drops, the login dies; the jobs keep running on the cluster and `wait` keeps
  waiting, says once that it needs the user's login, and goes on when the connection is back. Tell the user if it
  lasts.
- If the session must stop while jobs run, say so to the user: the watcher (every 10 minutes, if the setup step
  installed it) records each change, this session hears of its jobs at the next prompt, and "check on the cluster
  jobs" in any session picks it up from `cluster.py status` and `cluster.py ledger`.
- `cluster.py cancel <jobid>` cancels; a job this tool did not submit needs `--why`. Do not cancel the user's own jobs
  unless asked.

## 5. Data back

- `cluster.py run "du -sh <clone>/data/<run>"` first. Under the site's `big_fetch_gb`: fetch into the project's data
  folder (ignored by git). Larger: under the site's `big_fetch_dir` (the tool refuses otherwise, and refuses when that
  folder is not there: then ask the user to plug the drive in).
- `cluster.py fetch <clone>/data/<run> <local dest> --job <jobid>` writes `PROVENANCE.json` beside the data (source,
  job, commit). Never delete data on the cluster; that space is the user's to manage.

## 6. Analysis and report

- Run the analysis scripts locally with `nice -n 10`; save figures and tables in the project as it already does.
- Report to the user, short: what ran (job ids, job-hours), what completed, what was resubmitted or fixed and why, the
  numbers with their units and errors, the figure paths, and what the data does and does not show. Numerics are not
  a proof; say which claims they support and how strongly.
- Save what lasts: results as cards with /remember, project state and lessons with `brain.py remember`; commit and
  push the analysis; mark the checklist task done with the result in one line.
