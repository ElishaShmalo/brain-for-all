# Test plan

What has to pass before the package is called working, on each system, and where each test runs. A test is written
down here before the code it tests, and its result goes in BUILD_LOG.md with the date, the system and the command.

## Where tests run

- **The maker's Mac, in a scratch home.** `HOME` pointed at a fresh temporary folder, so nothing reads or writes the
  live brain. Every test that installs, flips a switch or runs a hook runs this way first. One check before each
  run: no file under the live brain home changed during it (the review of 3 December found that a hand test with a
  fake home can still write into the live folder when it runs a script from there, so scripts run from the scratch
  copy, never from the live one).
- **GitHub's hosted runners**, Mac and Windows, for everything that needs no Claude: the installer from an answers
  file, the doctor's offline checks, the framework smoke tests, the no-names gate. First the probe
  (`.github/workflows/probe.yml`): does the private repository get Windows runners, what Python and git they have,
  whether a file can be replaced while a reader holds it open, and whether the scheduler command answers.
- **A clean Mac user account**, for the full install with Claude Code (build step 6).
- **Windows**: the hosted runner if the probe says it can do the job; otherwise a Windows virtual machine on the
  Mac. The interview itself (Claude asking the questions) is tested by hand on each.

## The gates

1. **No names.** Before every commit and in every test run:
   `BRAIN_PRIVATE_LABELS=~/.config/brain-for-all/private_labels.local python3 <framework>/scripts/check_no_private_labels.py <repo>`
   must print `clean`. The rule file holds the literal names and never enters a repository; the published checker
   holds only shapes. On a runner, without the rule file, the shapes still run. A hit fails the commit.
   Also checked by hand before the repository leaves private: the PDF (skipped as binary), and the git history
   (author names and commit messages), which the checker does not read.
2. **Secret scan** before every push, as its own step, its exit code read.
3. **Nothing private**: no prompts, transcripts, memories, ledgers or card text until the card rules ship them
   (PLAN.md, The cards).

## The tests, by build step

**Step 2, installer core.**
- `install.py` with `answers.example.json`, dry run: prints the plan, writes nothing (a file listing of the scratch
  home before and after is identical).
- The same with `--apply`: every file it writes is in `install_record.json`, and nothing else changed.
- Run twice: the second run changes nothing.
- Uninstall from the record: the scratch home is back to its first listing, except memories and cards made since,
  which stay.
- The settings merge: a `~/.claude/settings.json` with the user's own hooks and keys keeps them all, and a dated
  backup of the original exists.
- The same answers on Mac and Windows produce the same file set except the per-system files named in INVENTORY.md
  section 7.

**Step 3, the interview.** By hand, on each system: every risky item in `features.json` is asked on its own, with the
maker's state shown and the safer alternative offered; the answers file written matches what was answered; an empty
fundamental hook is allowed.

**Step 4, schedulers and kits.**
- The launchd writer's plists load (`launchctl bootstrap` in the scratch account) and run their job once.
- The Task Scheduler writer's XML imports (`schtasks /create /xml`) and the task runs hidden (no window). In CI
  (windows-latest) every task is registered from its installed file, disabled, queried and deleted, and every
  launcher or script a task names is checked to exist; the governor's PowerShell tests and the dream sync's controls
  run from the installed copy. A task firing on schedule is not tested there.
- Each kit in "not set up" refuses with one line naming `brain kit setup <name>`.

**Step 5, the cards.** The exporter's bundles rebuild a store in a scratch home; cards, links, megabytes and recall
on the recall bank are recorded. No card outside rule D ships (a check over the export, not a sample).

**Step 6, the fresh install.** On each system: install, then `brain doctor` prints one line per feature and every
line is ok, off or not set up; the 25 framework smoke tests pass; one session starts, wakes and answers a prompt with
the hooks running; one dream runs to the end (or, if the user chose no nightly dream, `/dream` does).

## Every switch, both ways

For each entry in `features.json`, in a scratch home:
- `brain feature off <id>`, then show the feature is off: its hook does not fire, its job does not run, its dream
  step logs "off".
- `brain feature on <id>`, then show it is on the same way.
- The flip is logged.
- Where the entry offers a safer alternative, run the alternative and show it does what it says; until that run,
  `safer_alternative_tested` stays false and the interview says the alternative is untested.

Per feature (generated from `features.json` on 3 December; regenerate when it changes):

| Feature | Show it off, then on (scratch home) |
|---|---|
| `hook_approvals` | HOOK_ALLOW_ON; a firing allow reaches Claude Code or is logged "dropped" by the dispatcher, on both systems |
| `auto_permission_mode` | the key in a scratch settings.json; a fresh session shows the mode |
| `allowed_commands` | the key in a scratch settings.json; a fresh session shows the mode |
| `nightly_dream` | the STOP flag; the next quarter-hour check logs the skip |
| `rem_pass` | REM_OFF; the dream log says "mechanical-only dream" and no claude process starts |
| `dream_dontask` | the new switch: the launch command line has or lacks the flag |
| `fleet_autorecover` | its flag; the job's next run logs the skip |
| `fleet_resume_skip_permissions` | the new switch: the launch command line has or lacks the flag |
| `audit_sample` | its flag; the job's next run logs the skip |
| `doc_expansion` | its flag; the job's next run logs the skip |
| `compaction_typer` | COMPACT_OFF, then COMPACT_DRY: the helper logs and never types |
| `math_transport` | its flag; the job's next run logs the skip |
| `store_snapshot_prune` | SNAP_KEEP=1 and a dream; one snapshot left |
| `embedding_generation_prune` | the DREAM_STEPS_OFF.txt line |
| `settings_merge` | install.py with and without --merge-settings: settings.json unchanged without it, a dated backup with it |
| `summary_hook` | SUMMARY_HOOK_ON; a stop is or is not held for the summary |
| `keep_working_after_compact` | the Stop entry; a session stopping after a compaction is or is not sent back |
| `work_timer` | a timed ask, then a stop phrase |
| `stop_checks` | each hook's switch in turn; a closing message that should trip it |
| `reflex_denies` | the two flags; a twice-read hazard note refuses or only notes |
| `proof_deny` | PROOF_DENY_LIVE; a mangled backslash path is refused or only logged |
| `voice_guard` | the new switch, once approved |
| `effort_guard` | the new switch, once approved |
| `gpu_refusal` | the env var |
| `fleet_mailbox` | DISABLED; waiting mail no longer holds a stop |
| `memory_history` | the DREAM_STEPS_OFF.txt line; the dream log says off |
| `brain_pushes` | no remote: the push tool refuses |
| `push_notifications` | the key in a scratch settings.json; a fresh session shows the mode |
| `graph_release` | not run; the doctor says so |
| `fleet_board` | the env var |
| `coordination_hub` | unconfigured: the tool refuses with its setup command |
| `disaster_backup` | unconfigured: the tool refuses with its setup command |

The two new switches (the fleet's skipped-permission resume and the dream's `dontAsk`) get one more check each: with
the switch off, the command line that starts Claude does not carry the flag.

## Known risks to test on Windows

- A file held open by a reader cannot be replaced on Windows. The math prefilter's per-token index waits up to 45
  seconds for its readers and then gives up, leaving the old one, which every math prompt then ignores (a slow full
  load until the next rebuild). The probe measures the replace; the install test then runs a rebuild while a hook
  holds the index.
- The creator's `Clear-StaleIndexLock` and the dream git sync: our Mac port follows his tests; the Windows form waits
  on his files.
- Literal `~` and backslash paths (a known class: a `~\...` that is never expanded makes a folder named `~`).
