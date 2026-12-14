# What brain-for-all carries over

An inventory of the live brain, taken on 29 November 2026, sorted into what the package brings over unchanged,
what it brings with a small change, what it replaces with a generic version, what it ships empty, and what it
leaves out. The row-level table is [inventory/units.tsv](inventory/units.tsv).

## How the list was made

A script walked every place the brain lives and wrote one row per file: the framework source and each installed
copy of it, the math-store repository outside `framework/`, our own layer (tools, hooks, skills, the library and
bundle writers), the rest of `~/.claude`, the scheduled jobs, the views and the state folders. That gave 9,783 rows.
For each it recorded whether the installed copy differs from the source, how the live system reaches the file (a
hook event, a dream step, a scheduled job, a skill or command, a CLAUDE.md, or a script or import from one of
those), which OS it needs, and which personal markers it carries. Installed copies were folded into their source
and a folder of backups into one row, leaving 2,475 units. To these were added one row per non-hook settings key,
per practice in the instruction files, per memory file the wake or the dream reads by name, and per external
requirement: 2,588 rows. Seven readers took a share each and gave every row exactly one bucket; four read the files
one by one, three read them by family and then wrote their buckets as rules over the family. A cross-check of the
merged table (every live hook, scheduled job, command and skill has a row; no shipped file depends on a left-out
one except where noted) is in the private working folder. The bucket of a row is a reader's judgement, not a test
result: nothing was run.

| Bucket | Meaning | Rows |
|---|---|---:|
| KEEP | brought over unchanged | 1,062 |
| MODIFY | brought over with a minor change, named in the row | 226 |
| VANILLA | replaced by a generic version the user configures | 23 |
| EMPTY | the machinery ships, its store starts empty | 361 |
| LEAVE | left out entirely | 801 |
| ASK | needs the maker's decision | 115 |

The MODIFY changes are almost all of six kinds: an install token instead of a home path or interpreter path; a
personal name or account taken out; a Windows path literal (`~\.claude\...`) made portable; a Mac-port fix folded
back from the installed copy into the source; a default changed; an OS twin added. Of the 51 installed files that
differ from their source, 46 differ only by the installer's slug token. The real Mac-port changes are in four files:
`hook_dispatch.py`, `compact_hooks.py`, `compact_index.py` and `server_safety.py`.

| Feature group | KEEP | MODIFY | VANILLA | EMPTY | LEAVE | ASK | all |
|---|---|---|---|---|---|---|---|
| Hooks: wiring, dispatcher, runtime | 26 | 8 | 0 | 8 | 8 | 0 | 50 |
| Wake ritual, startup, project wake | 15 | 7 | 0 | 3 | 1 | 0 | 26 |
| Memory corpus and recall | 167 | 30 | 0 | 86 | 28 | 12 | 323 |
| Reflexes, mistakes, guards | 124 | 13 | 0 | 122 | 29 | 1 | 289 |
| Math store, math hook, cards | 255 | 57 | 1 | 26 | 351 | 9 | 699 |
| Association network and brain graph | 104 | 4 | 0 | 29 | 103 | 0 | 240 |
| Dream | 39 | 14 | 1 | 11 | 5 | 6 | 76 |
| Task checklist, owner-prompt ledger, summaries | 33 | 10 | 1 | 55 | 5 | 1 | 105 |
| Compaction nodes | 9 | 3 | 0 | 6 | 1 | 1 | 20 |
| Mesh, fleet, delegation, coordination, workspace | 91 | 20 | 2 | 4 | 15 | 0 | 132 |
| Governor and machine care | 16 | 6 | 0 | 5 | 91 | 0 | 118 |
| Cluster kit | 0 | 0 | 10 | 1 | 1 | 0 | 12 |
| GitHub: data, pushes, secret scan | 22 | 10 | 2 | 1 | 1 | 0 | 36 |
| Papers: citation and writing hooks | 36 | 7 | 1 | 0 | 0 | 14 | 58 |
| Codex and Gemini runtimes | 14 | 5 | 0 | 0 | 1 | 0 | 20 |
| Commands, skills, other | 13 | 4 | 0 | 0 | 5 | 0 | 22 |
| Installer, settings, requirements, docs | 98 | 28 | 5 | 4 | 156 | 71 | 362 |
| **All** | 1,062 | 226 | 23 | 361 | 801 | 115 | 2,588 |

## 1. Brought over unchanged

Every feature below ships whole; the MODIFY items inside a feature are listed in section 2.

- **Hooks.** The dispatcher that runs every hook on one event in one process, its on and off flag files, the
  process helpers (`posix_proc.py` is the Mac half of the Windows process calls), the hook reaper and the liveness
  checks that notice when a hook goes quiet, the agent-launch save hook, the edit-collision and running-script guards.
- **Wake ritual.** The two-part session start: the waking check, the newest memories, the last dream's reflection,
  the load-bearing reflexes, the open checklist, and the project table that maps a folder to a project and its
  memory record.
- **Memory and recall.** `brain.py` (remember, recall, node, neighbors); the lexical index and its incremental fold;
  spreading recall over the association graph; semantic recall with the local bge model (fetched by
  `fetch_bge_onnx.py`, not copied); feeling-of-knowing; supersession with old ids pointing to new; salience and
  growth views; the memory and graph views; the recall server and its keeper (not running on the Mac today, see
  section 7).
- **Reflexes and guards.** The reflex compiler and the inbox through which the dream adds reflexes; the graph-fired
  reflex engine; the mistake graph; the precision and heed audits and the nightly reflex judge; danger mode; the
  felt-error monitor; the stop guards (reality monitor, pre-report check, conscience, claim check, retraction guard,
  report guards, verify gate, sourced memory, clock stamp); the test-rigor and voice guards; the common-sense hooks.
- **Math store.** The store package (`src/math_brain`, shipped once, see section 2); `math_recall.py`, walk, note,
  strength and the prefilter; the prompt hook with its pointer wrapper; the launcher, the landing tool and the bundle tools;
  Claude's cards landing at once, marked unaudited, with a later check recorded as a read or a correction; `/remember` and `/digest` with the
  library; the MCP recall server; the Lean check; the store's tests except those tied to the upstream benchmarks.
- **Association network and brain graph.** `dreaming/network` (the copy in `framework/network` is an older drift and
  stays behind), the capture, build and live layer of `brain_graph`, the membrane, and the three scripts that tune
  its bars on a user's own data.
- **Dream.** The runner, the mechanical steps (index, graph growth, communities, mistake weights, reflex precision,
  near duplicates, link suggestions, predictions), the REM session, the journal, the three inboxes through which
  sessions hand the dream judged fires, prompt classes and reflexes, and the store snapshot with retention.
- **Task checklist, owner-prompt ledger, summaries.** The checklist hook (the seen mark stays the user's own), the
  prompt archive and its views, the job-cycle readmes, the summary hook, the keep-working hook, the work timer.
- **Compaction nodes.** The pre-compaction instruction, the node saved after it, its links to the session's earlier
  nodes and to its tasks, the post-compaction lines.
- **Mesh and coordination.** The agent mesh unchanged (hello, digest, claim, assert, pulse, handoff, bye),
  delegation, the global workspace, the optional cross-computer task board, the fleet's mailbox and registry.
- **GitHub.** ghdata with its log, pre-publish audit, after-publish check, after-fetch offer and skill; the safe
  push and the pre-push secret scan.
- **Papers.** The citation hooks (26 warn-only reminders on paper edits and uploads) and the paper-writing lint
  engine; the paper lint and paper shelf from the writing brain.
- **Tests.** The tests of shipped code ship with it: 243 of the 286 tests and evals in `dreaming`. Twenty-five of
  them run in seconds on standard-library Python with temporary fixtures on both systems and become the
  fresh-install smoke test, led by `test_task_checklist_fresh_install`.
- **Practices.** Nearly all of `~/.claude/CLAUDE.md` is general research practice and ships: wake into the brain;
  recall with two or three wordings and read whole cards; a note is a hint, not a verdict; the checklist; the
  compaction node; mesh claims before writing; plain writing in anything published; growing the network; compute
  politeness. So do the audit rule (the writer is not the auditor), corrections by supersession never deletion,
  evidence by pointer, commit by path, and stamping times from a clock.

## 2. Brought over with a minor change

- **Hook wiring is generated, not copied.** `settings.json` and `hook_dispatch_list.json` are written by the
  installer with the user's interpreter and home; today every entry carries a literal Python 3.13 path and our
  home. The upstream template lacks the SessionStart dispatcher entry (why the checklist and the crash breadcrumb
  never ran at start until we added it) and the PostToolUseFailure entry we added on 29 Nov for failed calls.
- **The Mac port, folded back into the sources:** `expanduser` paths and the `CREATE_NO_WINDOW` guard in the
  dispatcher; the no-approve rule while `HOOK_ALLOW_ON` is absent (needs the maker's yes as a default); the sweep
  interval in `compact_hooks.py`; the POSIX branch of `server_safety.py`; the POSIX `spawn()` in `runtime.py` from
  the agent_tools copy; the wake installed at `~/.claude/wake_brain.py`.
- **Windows path literals.** About 30 framework files hold bare `r"~\.claude\..."` strings that resolve on neither
  system as written: the dispatcher's control, land and wire tools, `compact_index`, the slow-sense tools, the
  referee failsafe and about a dozen evals. Seven more expand a home token followed by backslashes (`/high` among
  them). All become `os.path.join(home, ...)`.
- **Personal text in generic code** is taken out or made config: the maker's and the creator's names in
  hook messages (primary directive, summary, work timer, rem_dream, effort guard); the creator's finance
  reflex seeds and finance-shaped report checks; the upstream GitHub handle in a common-words list the math hook
  reads.
- **The math hook.** One hook built from the installed copy (framework source plus our patch), with the user's
  bundle prefix as a setting, the term lists shipped empty (ours are drawn from our cards and projects), the
  `MB_OPT_*` experiment switches off by default, and the pointer wrapper under its own name (`mb_pointer.py`).
  `MATHBRAIN_SRC` points at the single `src/math_brain`; today two copies of the library load at once.
- **Card writers.** `/remember`, `/digest` and the bundle writers hard-wire `CONTRIBUTOR = "masters-brain"` and the
  `masters.` namespace; both come from config. `bin/his`, `bin/ingest` and `env.sh` are zsh with a literal
  interpreter and need a Python form.
- **Library.** `library.py` defaults to a fixed folder; the package gives it one under the brain's data root.
- **Compaction on task end** is an OS pair: the upstream file types into a Windows console, our `compact_mac`
  drives Terminal.app. The installer wires the right one. iTerm and VS Code terminals have no driver yet.
- **Dream.** The Mac runner skips about a dozen steps the Windows runner has (attribution, eligibility credit,
  memory access, reflex audit, eval gates, calibration): port them or record them as Windows-only. The REM prompts
  carry Windows paths and `run_dream.ps1` text. `eval_recall_signals`, which the dream prompt calls the decisive
  recall gate, has a Windows memory path and probably stops early on the Mac (read from the code, not run).
  `shard_prompt_archive.py` is called with a flag it does not have.
- **Slash commands** rendered with the interpreter token and forward slashes, with a per-OS body for `/dream`; ours
  were rewritten by hand.
- **Instructions.** The CLAUDE.md template gets per-OS sections in place of the long Windows console section, and
  `python3` where the system needs it. The maker's own practices (PUSH_ROUTING's repositories and frozen brains,
  the namespace line) become examples.
- **Codex and Gemini** ship, wired only when their CLI is found. `codex_profile_hooks.py` leaves the Claude hook
  list: it syncs account profiles that exist on one Windows machine.
- **ghdata.** The installer writes `OWNERS` from `gh api user` and the built-in default handle goes, so a missing
  file denies. The task-output glob and the `ps` probe get Windows forms.
- **Exact-name index.** `exact_name.py` starts its rebuild with Windows-only flags and swallows the error, so the
  exact-name trigger has never fired on the Mac. Guard the flags.
- **Settings.** `autoMemoryDirectory` is load-bearing (Claude Code's auto-memory is the corpus) and the installer
  sets it. Two `env` switches for the frozen outer brain are dropped; `autoMode.environment` is ours and is
  rewritten; `MATHBRAIN_STORE` uses one store name.
- **Seed memories.** Use the upstream templates (identity, relationship, the two methods, shared language, values),
  not ours.

## 3. Generic versions in place of personal tools

- **Cluster kit, from our own cluster tool.** The machinery stays and is generic SLURM: the ledger and job-hour budget, lint and
  `sbatch --test-only` before submit, submit, resubmit, wait, count, errors, fetch with provenance, the guard that
  refuses raw `sbatch`/`scancel`/`rm` over ssh and `ssh -O exit`, per-session news, the stop hold for live jobs,
  and the watcher. What belongs to our cluster moves into one site file the user fills in: host alias and host pattern,
  login instructions (our VPN and two-factor wording), partitions and maximum hours, the daily budget, module and
  runtime lines, remote root, and where large data goes. The files are renamed `cluster_*` and the skill becomes a
  template with an example. The kit rests on ssh connection sharing (ControlMaster), which Windows OpenSSH reportedly
  lacks (not verified), so on Windows it may need WSL.
- **GitHub account.** Every tool and hook for saving data to GitHub stays (section 1); the maker's handle goes from
  the defaults, the skill, the push reminder (which names our mirror), the paper-release guard (which requires links
  to the creator's repos) and the graph-release script (which pushes to his repo). The three git pre-push
  guards (secret gate, push-cost guard, paper-release guard) are in the framework and installed nowhere today; the
  installer does not set them up either (an open question: which repositories they would guard).
- **Paper audit.** It launches through a pool of Claude accounts set up on one machine; it becomes a plain
  `claude -p` call.
- **Backup.** The two-account cloud backup is generic code with every identifier the user's; it ships as an option,
  off by default. ghdata and the private mirror push cover most researchers.

## 4. Ships empty

Every ledger, log, cache and generated view starts empty and is built on first use: the memory corpus, the dated
memories, the dream journal, the maker-prompt ledger, the checklist store, the compaction nodes, reflex and fire
telemetry, the hook state, the lexical index, the embeddings, the graph stores, the brain views, the dream inboxes,
the cluster and ghdata state, the library. The memory files the wake and the dream read by name (MEMORY, MISTAKES,
INSTINCTS, STATE_OF_MIND, OPEN_QUESTIONS, AUTOBIOGRAPHY, PREDICTIONS and the rest) ship as empty templates. Two
catches: the switch files `SUMMARY_HOOK_ON` and `TASK_CHECKLIST_HOOK_ON` are not created by the upstream installer,
so those two hooks would start off; the package's installer creates them. And an existing but empty
`instincts_learned.json` breaks the reflex compile, so ship a curated set or no file.

## 5. Left out entirely

- **Everything personal:** memories, prompts, transcripts, the checklist and compaction history, our ledgers,
  logs and caches, the frozen old brains and their snapshots, our library's PDFs, the hook overflow archive in
  `~/.claude/compute` (it keeps every hook's untrimmed output), our cluster and ghdata records.
- **One-off scripts:** our migrations and cut-over (the Mac port kit, once folded in), backfills of our history,
  replays and studies of our prompts and corpus.
- **Upstream records:** papers, results, benchmark and challenge studies, sealed evaluation banks, the field-brain
  starter, the navigation cards of the upstream tree.
- **Duplicates:** `framework/mathbrain` (the library ships once from `src`), `framework/network`, the duplicate
  `agent_tools` copies.
- **Machine-bound code:** CrashGuard (built for one laptop), the production-server sentinels, one laptop's CPU-core
  steering, GPU, audio and Windows-update scripts, the process-killing watchdogs, finance and film-cleanup scripts,
  the creator's own fleet group and Codex profiles.
- **Claude Code's own folders:** plugins, synced skills, projects, sessions, file history.
- **Settings that are the maker's risk choices** (`defaultMode: auto`, skipping the dangerous-mode prompt), listed
  in section 9 instead.

## 6. The cards

On 29 November the store held about 94,000 nodes and 151,349 links. 85,757 of the links are citations, so a raw link count mostly counts
how often a card cites a book or paper, and a raw next-nearest-neighbour count is no filter at all (its median is
39). The counts below use only meaningful links (depends on, specializes, generalizes, analogous to, proves,
defines, refutes, fails under, bridges to, semantic association), on live claims that are not superseded, with
retracted links dropped.

**Step 1, before any threshold: what may ship.** A link count would let through our research cards, which are the
most densely linked. The research-project namespaces (ours and the creator's, with the open-problem lists)
hold 1,857 live cards; a further 1,362 carry a source marker of owner, campaign, memory or record. Both groups stay
out whatever the threshold. The markers `own-work` and `rederived` are not enough to exclude a card: our textbook
digests carry them too, and those are the general cards the package wants, so these two need a reading, not a rule.
Then the licence calls for the maker: our textbook digests (summaries with page references), arXiv-derived cards
(they carry openings of the papers' own proofs), and Wikipedia and ProofWiki cards (CC BY-SA, attribution and
share-alike).

**Step 2, the threshold, counted on the eligible cards only.** A card qualifies through links to other eligible
cards, not through links to cards that stay out.

| Rule D (links and next-nearest neighbours, both among eligible cards) | Cards | our digests | arXiv | the rest |
|---|---:|---:|---:|---:|
| at least 3 links, at least 10 next-nearest | 6,265 | 3,152 | 1,757 | 1,356 |
| at least 5 links, at least 10 next-nearest | 3,791 | 2,623 | 433 | 735 |
| at least 3, without machine-made association links | 4,941 | 2,416 | 1,342 | 1,183 |
| at least 5, without machine-made association links | 2,526 | 1,617 | 304 | 605 |

About half the semantic-association links (10,517) were made by a builder from quotes; 8,687 came with bundles
their authors wrote. The last two rows count without the semantic-association kind altogether.

The earlier, coarser counts on the whole store (before the eligibility filter and the subgraph rule) were:

| Rule | Cards | Sources they cite | Cards with no link to another shipped card |
|---|---:|---:|---:|
| A: at least 2 meaningful links | 16,015 | 2,043 | 525 |
| A: at least 3 | 9,015 | 1,363 | 512 |
| A: at least 5 | 4,880 | 824 | 392 |
| A: at least 8 | 2,492 | 439 | 282 |
| B: at least 2 links to another topic | 7,995 | 1,514 | 220 |
| C: at least 10 next-nearest neighbours (meaningful links) | 27,091 | 2,877 | 3,959 |
| D: at least 3 links and at least 10 next-nearest neighbours | 7,534 | 1,113 | 131 |

At rule A with 3, the split by provenance is: our course and book digests 3,266, the upstream curated corpus 3,006,
the arXiv harvest 2,385, no namespace 252, Wikipedia 106.

Suggestion: rule D on the eligible cards, at least 3 links and at least 10 next-nearest neighbours: about 6,300
cards, half of them our course and book digests. It keeps the connected core of each subject and drops cards that
hang off a single hub. If the machine-made links should not count, the same rule gives about 4,900. Rule B (links
to another topic) is the alternative if the aim is cards that tie subjects together.
The selection then closes over the source cards the kept cards cite, their evidence, the links between kept cards
only, and the current revision of any superseded chain.

No tool builds a subset yet. `export_store.py` dumps the whole store, and the export on disk came from a redaction
step no tool in the repository performs, so a subset exporter that closes over claims, links, evidence, provenance
and bundles has to be written. After import, the derived files beside the store (prefilter, signal cache, claim
vectors, fastrecall, the alias sidecar) are rebuilt by their builders; the alias sidecar has none today.

## 7. Mac and Windows: the one switch

Proposed, for the maker to confirm (section 9). The installer decides the system once, writes it to the install
config, and uses it to choose: the file set per
subsystem (no CrashGuard or Windows fleet launchers on a Mac, no `compact_mac` on Windows); the wake (`wake_brain.py`
on both, the PowerShell form only on Windows); the scheduler writer (launchd plists and `launchctl bootstrap` on a
Mac, Task Scheduler through a hidden launcher on Windows); and the template sections (CLAUDE.md, slash commands, REM
prompts). The runtime code keeps its existing `os.name` branches (87 files have one): a branch costs nothing, while
calling a tool the system lacks does, and the install-time file choice is what removes those calls.

Scheduled jobs the package must install on both systems: the nightly dream; the store snapshot; the hourly
owner-prompt rebuild; graph capture (hourly) and build (four a day), plus the five-minute live job that was never set
up; the weekly blind audit sample; the recall-server keeper and the math-recall prebuild; the compute governor (its
Mac half, `compute_governor_posix.py`, exists and was never installed; proofswarm and the project-memory step refuse
to run without its state file); the cluster watcher if the kit is configured.

Mechanisms with only one half today. Windows only: `lean_process` (raises off Windows), the dream git sync,
`brain_digest.ps1`, `humanness_check.ps1`, the flow sentinel (reads Task Scheduler), the fleet's relaunch layer, the
slow-sense producers. Mac only: `crash_breadcrumb` (sysctl, last), `compact_mac`, the audit sample,
`snapshot_prune.sh`, the cluster kit's `fcntl`/`caffeinate`.

## 8. New, to be written

- The installer: OS switch, config file, hook generation, scheduler writers, switch files, `OWNERS`,
  `autoMemoryDirectory`, a dry run by default.
- One config file for paths, names, namespace and contributor.
- The card subset exporter and the alias builder.
- The cluster site file and its template skill.
- The Windows and Mac twins listed in section 7.
- A fresh-install test: a clean user account on each system, the installer, the 25 smoke tests, and one call of each
  feature.

## 9. Decisions (settled 29 November)

1. Cards. Rule D on the eligible cards: at least 3 meaningful links and at least 10 next-nearest neighbours.
   Only digests of textbooks and of published papers ship; encyclopedia cards (Wikipedia, ProofWiki) and research,
   owner, campaign, memory and record cards stay out. The package also ships a list of the sources digested into
   the shipped cards.
2. Hooks may approve tool calls in the maker's brain from now on (`HOOK_ALLOW_ON` is set there). The package ships
   the switch off: with it on, a firing reflex skips Claude Code's permission prompt.
3. Optional organs all ship, each behind its switch: proofswarm, the fiction tools, project memory, the
   literature harvest, the dream git sync, the cloud backup. Each ships on or off as it runs in the maker's brain
   (item 9).
4. Licence. The creator has cleared shipping the framework, the four folders missing from his public copy
   and the store's outside material. The build starts now, from the brain as it works today, before the upstream
   update's new features go in (maker, 29 Nov 19:59).
5. The summary, primary-directive and keep-working hooks ship as they are. Amended 2 December: the
   primary-directive hook is the user's own, written at install with the maker's as an example (PLAN.md).
6. `defaultMode: auto` and the skipped dangerous-mode prompt are not package defaults. `COMPACT_NO_SPAWN` stays as
   the maker runs it.
7. The OS switch of section 7 as proposed: the expensive choices once at install, the existing `os.name` branches
   kept.
8. `codex_profile_hooks.py` ships, set as the maker's brain sets it (item 9).
9. The package runs as the maker's brain runs: on there means on in the package, off there means off, and nothing is
   left out without the maker's approval (29 Nov 19:59). The only approved differences are items 2 and 6. Any other
   difference is a suggestion and waits for him (section 10).

Amended 2 December (PLAN.md, "What the 2 December description changes"): item 9 still holds for features that
carry no risk; each risky feature is asked about at install, with the maker's live state shown and a safer
alternative offered, and items 2 and 6 become the recommended answers.

## 10. Live state and package default

Read from the live brain on 29 Nov 2026, 20:0x: the hook switches, the launchd jobs, the dream's step list
(`DREAM_STEPS_OFF.txt`) and the dream log. The package default is the live state (section 9, item 9).

| Feature | Live state | Package default |
|---|---|---|
| Recall server (starts on first call, leaves after 20 idle minutes) | on | on |
| Recall keeper and math-recall prebuild | installed, not loaded (memory) | as live |
| Compute governor | on (observe only) | on |
| Card meaning search (claim vectors) | built, 88,088 | built after import |
| Lean check | on, with elan and a Mathlib project | on if Lean is installed |
| Exact-name trigger | on | on |
| Five-minute live graph job | on | on |
| `/high` and its broadcaster | on | on |
| Dream memory history (`memory_mirror.py`, the Mac form of the dream git sync) | on, local only, no remote | on |
| Projects: the project hook that points a session to its project's record | on | on |
| Graph membrane, fleet inbox, live inbox | off by switch | off |
| Strong-node watch | off (maker) | off |
| Upstream project memory (`project_memory_cli.py hourly`) | off since 25 Nov, on the maker's "skip what isn't vital" | off |
| Regression gate | report only since 25 Nov, same word | report only |
| Wake cache | Windows only (the Mac wake takes 0.03 s) | Windows on, Mac as live |
| Brain home | everything the brain depends on under one folder (maker, 29 Nov 20:3x; the move is under way) | one folder |
| Error graph | on, shadow mode (maker, 29 Nov 20:3x); each day its files go to a private GitHub repo and are compressed locally | on, same |
| Codex profile sync on each prompt | off (maker approved, 29 Nov 20:3x) | off |
| Proofswarm, fiction tools, filmbrain, literature harvest, cloud backup | not wired | ship, off |
| Film brain | not wired | in the package as a standalone example, not installed (the creator's answer, 13 Dec 2026: it is not part of a complete install) |
| Hooks approving tool calls | on | off (approved) |
| Auto permission mode | on | not default (approved) |

Problems the reading found in the live brain itself, outside the package, are listed in the private working
folder.
