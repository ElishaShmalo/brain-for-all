# Setting up the cluster kit

These are the steps Claude walks through with the user when they run `python3 <brain folder>/brain.py kit setup cluster`.
Every command here says `python3`; on Windows it is `python` (there `python3` may be another interpreter), in the
commands and in the permission rule.
One question at a time; the user types passwords and two-factor codes themselves, in their own terminal, and Claude
never sees, stores or types them. Nothing is installed until the last step, and the user says yes to it.

The result is one file, `<brain folder>/local/agents_work/cluster-agent/site.json`, made from
[site.example.json](site.example.json). Write it as you go, so an interrupted setup can resume, but leave a `<...>`
value in any field not yet answered: the kit stays not set up until every placeholder is gone.

## 1. What cluster, and can you reach it

Ask:

- Does the cluster run Slurm (`sbatch`, `squeue`)? The kit only speaks Slurm. If not, stop here.
- What is the login host's name (for example `login.hpc.example.edu`), and your user name there? These go in
  `other_host_names` and `login`. Pick a short name for it too (`name`), not the bare word "cluster".
- Does it need a VPN first? If so, which and how they connect, in words ("connect the university VPN"): that goes in
  `vpn`, and the tool shows it whenever the connection is down. If not, `vpn` is null.
- Does the login ask for a second factor (a phone prompt or a code) every time?

## 2. The ssh key and the host alias

Check for a key (`ls ~/.ssh/id_ed25519.pub`). If there is none, the user makes one: `ssh-keygen -t ed25519` (a
passphrase is fine). The public key goes onto the cluster the way the cluster says (often `ssh-copy-id <login>@<host>`,
sometimes a web form). Then add an alias to `~/.ssh/config`; its name is the site's `host`. Show the user the lines and
let them add them, or add them with their yes (keep a copy of the file first).

When the cluster asks for a second factor, or the user prefers to log in by hand (`connection: "shared"`, Mac and
Linux only):

```
Host <alias>
    HostName <login host>
    User <login>
    ControlMaster auto
    ControlPath ~/.ssh/cm-%r@%h:%p
    ControlPersist 10h
    ServerAliveInterval 60
```

The user then logs in once (`ssh <alias>`, password and second factor) and leaves that connection be; the tool rides
it and never opens or closes one. `ControlPersist` keeps it for ten hours after the last use.

When the key alone gets in, with no second factor (`connection: "direct"`; the only mode on Windows, whose OpenSSH
cannot share a connection):

```
Host <alias>
    HostName <login host>
    User <login>
    IdentityFile ~/.ssh/id_ed25519
```

If the key has a passphrase, it must be in the ssh agent (on a Mac `ssh-add --apple-use-keychain`; on Windows the
OpenSSH Authentication Agent service), because the tool connects in batch mode and cannot answer a prompt.

If the cluster needs a second factor on every login and the machine is Windows, the kit cannot run there; say so.

On Windows:

- Windows 10 and 11 come with an OpenSSH client (if `ssh` is missing: Settings, System, Optional features, OpenSSH
  Client). The tool uses that one, `C:\Windows\System32\OpenSSH\ssh.exe`, even from Claude Code's Git Bash, where
  Git's own ssh comes first on PATH. Both read the same `%USERPROFILE%\.ssh\config` and keys.
- There is no `ssh-copy-id`. Send the public key from PowerShell (the user types the password):
  `type $env:USERPROFILE\.ssh\id_ed25519.pub | ssh <login>@<host> "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"`,
  or paste it into the cluster's web form if it has one.
- The OpenSSH Authentication Agent service is off by default. For a key with a passphrase, turn it on once from an
  administrator PowerShell (`Get-Service ssh-agent | Set-Service -StartupType Automatic; Start-Service ssh-agent`),
  then run `ssh-add` as the user.
- Nothing else needs installing for the tool itself: on Windows `push` and `fetch` copy by streaming `tar` through
  ssh (the cluster's tar unpacks or packs), so no rsync is needed. An rsync installed by hand is not used there,
  since rsync reads a local `C:\...` path as a host named `C`. The kit's tests need Git for Windows (its bash stands in
  for the cluster).

## 3. A test connection

With the VPN up (if any), the user logs in by hand once: `ssh <alias> hostname`. Then, for a shared connection,
`ssh -O check <alias>` should say the master is running. For a direct one, `ssh -o BatchMode=yes <alias> true` should
return at once with no prompt. Do not go on until this works.

## 4. The cluster's facts

Ask the cluster, over that connection (these read only):

- Partitions and their time limits: `ssh <alias> sinfo -s` and `ssh <alias> 'sinfo -o "%P %l"'`. The user picks the
  ones agents may use (`partitions`), names the default (`default_partition`, marked with `*`) and any GPU ones
  (`gpu_partitions`). `max_hours` is the longest limit among the chosen ones, in hours.
- The account: `ssh <alias> 'sacctmgr -n show assoc user=$USER format=account'`. With one account, leave `account`
  empty (Slurm uses it). With several, ask which one agents should charge.
- Where agents' run folders go (`remote_root`, default `agent_runs` in the home) and a scratch folder for the disk
  report (`scratch`, often `/scratch/$USER`, or null), and the storage allowance in words (`disk_allowance`).
- The setup lines a submit script needs: `ssh <alias> module avail` and the user's existing submit scripts are the
  best guide (`module load ...`, `export OMP_NUM_THREADS=1`). These go in `setup_lines`.
- Julia, if they use it: where it is in the cluster home (`julia`, e.g. `julia-1.11.6/bin/julia`), else null.

## 5. The budget

Ask how many job-hours a day (or a week) agents may request on their own: `budget_job_hours` and `budget_window`. A job
costs its time limit in hours, whatever its size; a 10-hour limit costs 10 whether it uses 1 core or 250. Suggest a
small number to start (a day's budget of 24 is one day-long job), since it only counts what agents ask for. 0 means
agents cannot submit at all. The user can change it in the site file any time.

Also ask where data over 1 GB may land (`big_fetch_dir`, an external drive for instance, or null to refuse large
fetches) and leave `big_fetch_gb` at 1 unless they say otherwise.

## 6. Check the site file

Run `python3 <brain folder>/brain-data/tools/cluster.py site`: it prints what the kit understood, or the one line
saying what is still missing. Then `cluster.py check` (exit 0, the cluster's host name) and `cluster.py ledger`
(the budget, nothing requested). Run the kit's tests too: `python3 <brain folder>/brain-data/tools/test_cluster.py`.

## 7. Install, with the user's yes

Show what will change, then do it:

- copy the kit's files into the brain folder and the skill into `~/.claude/skills/cluster/` (the `kit.json` file map),
  if the setup command has not already;
- add the hooks to `~/.claude/settings.json` (keep a dated copy of the file first):

  | Event | Matcher | Script (under `<brain folder>/brain-data/hooks/cluster/`) |
  |---|---|---|
  | PreToolUse | Bash | `cluster_guard.py`, `cluster_stage.py` |
  | PostToolUse | Bash | `cluster_stage.py`, `cluster_record.py` |
  | PostToolUseFailure | Bash | `cluster_stage.py` |
  | UserPromptSubmit | (all) | `cluster_news.py` |
  | Stop | (all) | `cluster_stop.py` |

- the watcher, if they want it (one poll every 10 minutes while jobs are live): on a Mac the plist from
  `schedulers/launchd/`, written to `~/Library/LaunchAgents/` with the tokens expanded, after making
  `<brain folder>/local/agents_work/cluster-agent/logs/`, then loaded with
  `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.brain.clusterwatch.plist`; on Windows a scheduled task
  as `kit.json` describes. Without the watcher, sessions still learn of their jobs through `cluster.py wait`.
- optionally, an allow-list entry so agents can call the tool without a prompt each time
  (`Bash(python3 <brain folder>/brain-data/tools/cluster.py:*)`). Say what it means: agents may then submit within the
  budget without asking. Without it, every call asks.

Finish by telling the user the off switches (README.md, Switches) and that `cluster.py ledger` shows what agents
have spent.

On Windows, also tell them what differs (README.md, Windows): a fetch that breaks starts over instead of resuming,
files pushed from Windows arrive without the executable bit, a submit script saved with Windows line endings is
refused by `lint` and `submit` (sbatch would refuse it too), the stop hook never holds a stop, and `wait` does not
keep the machine awake.
