# Build log

What was built, what was tested and how, what failed, and each place that waits on the creator. Newest last. Times
are local to the machine the work ran on.

## 3 December 2026

**Before the build.** The source brain finished its review (PLAN.md, Stage 1): the dream ran to the end on three
nights, nothing live reads outside the brain home, the waking check is clean but for one memory missing from the
recall index, the smoke tests pass 24 of 24, and the port tests pass 68 of 77 (the 9 that fail cannot run on a Mac
as written). Step 1 followed.

**Step 1 started.**
- The candidate list: of the 2,588 rows in `inventory/units.tsv`, 1,787 ship (all but LEAVE). Their paths were
  written before the brain moved into one home folder on 29 November; mapped through the framework's own
  `moved_paths.py`, 1,610 resolve to a file today. The 177 that do not are placeholders (`<cluster>`), generated
  state, settings keys, sections of instruction files and the two seed memory templates; none is code that exists
  today under another name.
- Of those, 748 are code (Python, PowerShell, shell, plists, tests left out). Each was searched for the six risk
  classes of PLAN.md: skips a permission prompt (14 files), starts Claude unattended (26), sends data off the machine
  (66), blocks a tool call or a stop (50), renames or deletes files (160), edits `~/.claude` (23). A pattern hit is
  only a candidate; every file is being read and given a row, including "not risky, because".
- The no-names gate runs: the checker's shapes plus a local rule file of literal names kept outside every repository.
  Its first run found the maker's name in this repository's `CLAUDE.md`; fixed. The git history still carries the
  author's account name in each commit; settled before the repository leaves private (TEST_PLAN.md, gate 1).
- `docs/LAYOUT.md` and `docs/TEST_PLAN.md` written.
- The probe workflow (`.github/workflows/probe.yml`) asks GitHub's Mac and Windows runners what they offer. On the
  Mac here: Python 3.13.7, git 2.49, a file and an SQLite database each replaced while open (both work on a Mac).
- Probe run 47054102310 (06:58 UTC): both jobs passed in under 30 seconds. The private repository
  gets hosted runners on both systems, so Windows tests run there, not on a virtual machine (PLAN.md, decided 2
  December, item 3).

  | | macos-latest | windows-latest |
  |---|---|---|
  | System | Darwin 25.6 | Windows Server 2025 |
  | Python | 3.13.17 | 3.13.17 |
  | git, gh | 2.56.1, 2.106.0 | 2.56.1, 2.105.0 |
  | Temp folder case-sensitive | no | no |
  | Replace a file held open | works | fails, PermissionError (WinError 5) |
  | Replace an SQLite database held open | works | fails, PermissionError (WinError 5) |
  | Scheduler answers | `launchctl print gui/501` | `schtasks /query`; PowerShell 5.1 |

**Noted for Windows.** The math prefilter keeps a per-token index beside its main index so a math prompt reads only
the words it needs (0.01 s instead of 1.5 to 4 s). A rebuild waits up to 45 seconds for readers to let go of the old
one. On a Mac the replace works while a reader holds the file; on Windows it does not, so a busy hook could leave a
stale index and every math prompt would fall back to the slow load until the next rebuild. The probe confirmed it:
on the Windows runner the replace fails while a reader holds the file. The install test will run a rebuild under a
held reader and time the math prompt after it.

**Waits on the creator** (PLAN.md, What waits on the creator): the dream git sync and the transport's priority lift,
the Windows scheduled tasks, his live hook list, the governor's install, his update with the four missing framework
folders, and proof_sense's knowledge file (no copy has it and nothing builds it, so proof_sense's notes on named
results never show).

**The switch table, first cut** (`features.json`, 32 features). Read from the machine today: the flag files, the hook
list, `settings.json`, the launchd jobs and `DREAM_STEPS_OFF.txt`. Three readers read every file the six class
searches found and gave each a row (321 rows, 80 risky or unsure); a sample of their claims was checked against the
code before use (the audit sessions' dontAsk and 6-dollar cap, the snapshot keep count, the Codex arm's full-access
sandbox, the dispatcher's allow switch).

Found on the way:
- The inventory of 29 November never saw 38 code files added since, most of them the Mac port: the fleet's Mac
  recovery, the memory history, the local backup, the error-graph upload, the transport job, the stale-lock cleaner.
  A fourth reader is going through them with the files a wider search added (below). The inventory gets their rows
  before step 2.
- The search for unattended Claude starts matched only a literal `claude -p`; a launch built from a variable
  (`cmd = [CLAUDE, "-p", ...]`) slipped past, so the hourly memory-question job (headless Haiku) was missed. The
  wider search found 43 more files, now being read.
- The framework's hook dispatcher lets every hook "allow" through on Windows with no switch and no
  irreversible-command filter; the Mac copy obeys `HOOK_ALLOW_ON`. The package makes both systems obey the flag.
- Several hooks that hold a stop or refuse a call have no off switch of their own (verify_gate, voice_guard,
  effort_guard, the GPU refusal, one branch of pre_report_check). `features.json` marks these `new_switch`. A switch
  for each is proposed to the maker; only the two for the fleet's resume and the dream's dontAsk are approved.
- The GPU refusal in compute_sense is one laptop's crash policy; on another machine it would block ordinary GPU
  work. Shipping it off is proposed to the maker; until he rules, the package runs it as the live brain does.
- The 38 files the inventory missed now have rows in `inventory/units.tsv` (13 KEEP, 12 ASK, 7 LEAVE, 6 VANILLA),
  each marked "row added 3 Dec". The ASK rows are the creator's Windows fleet launchers, three writing_brain files
  (his update brings that folder), and four whose purpose is to be read before a bucket is set.

**Step 1 closed** (37 features). The fourth reader went through the 73 files the inventory or the first search
missed: 29 risky, among them the hourly memory-question job, the error-graph upload, the weekly backup, the cluster
kit and the creator's weekly writing check. All 394 rows are in `inventory/risk_rows.tsv` (303 files, 110 risky or
unsure), paths written from the brain folder. Two fresh-install gaps for Windows: the framework's dispatch list wires
the Windows compaction typer and the task checklist hook with no gate, so a fresh Windows install would run them
whatever the user answered; the package gates them.

The source brain got one fix on the way: the creator refreshes the recall index and the memory embeddings every
3 hours (BrainEmbeddingRefresh), and the Mac had no counterpart, so a memory written after the dream was invisible to
lexical recall until the next night. The counterpart is written and ran once by hand (7 memories folded in, 4 s);
loading it as a scheduled job waits for the maker.

**Step 2 started: the installer core.** The plan for it, written before the code:
- The brain home is spelled out in about 1,000 places across 515 files (`os.path.join(HOME, "Brain",
  "mathandphys-brain", ...)` 700 times, `~/Brain/mathandphys-brain` 307 times). The package does what the
  creator's installer already does for per-machine values: `brain/` carries tokens, `{{BRAIN_PARENT}}` and
  `{{BRAIN_NAME}}`, in place of the two folder names, and `install.py` expands them as it copies, beside the
  tokens it already has (`{{BRAIN_SLUG}}`, `{{USERPROFILE}}`, `{{TIMEZONE}}`, `{{PYTHON}}`). No file's logic
  changes. The brain folder is therefore `~/<parent>/<name>`, chosen at install, default `~/Brain/<name>`.
- `brain/` is filled by a sync script (`installer/sync_from_source.py`) that copies the KEEP and MODIFY rows of
  `inventory/units.tsv` from the source brain, puts the tokens in, and refuses a file that still carries a private
  label; so the package can be rebuilt from the source brain at any time and the diff read.
- `install.py` grows from the creator's: it reads an answers file instead of flags, writes
  `install_record.json` (every file written, with its hash) and `answers.json` into the brain folder, and gains
  `--uninstall`, which removes what the record lists and nothing else.
- The source brain's three-hourly refresh job was loaded at 10:42 at the maker's request; its first run under the
  scheduler folded one new memory in. The six cluster-tool rows added this morning duplicated rows the inventory
  already holds under `<cluster>` and were taken out again.

**The sync, first dry run** (`installer/sync_from_source.py`, source framework e35d88169, brain-data c53c966).
1,451 shipping rows: KEEP 1,075, MODIFY 226, ASK 127, VANILLA 23. 144 have no source file (instruction-file sections,
templates, placeholders). Tokens would go in at 1,209 places: 516 path joins, 679 written paths, 13 lower-case paths,
1 slug. Three things before anything is copied:
- 12 files differ between the framework and the copy the source brain actually ran (among them the hook
  dispatcher, its hook list, math_sense and the mesh hook). The package takes what ran; each difference is read
  first, since some are Mac fixes that belong in the framework and some are the other way round.
- 51 files still carry a person's name or account after the tokens (most of them the creator's name in comments and
  provenance notes). The sync gets a rule per form that writes the role instead ("the creator", "the maker").
- The 127 ASK and 23 VANILLA rows wait for their decision in INVENTORY.md section 9.
- The 12 differences, read: in ten the framework file is the newer one (fixes committed to the framework and never
  copied into the running runtime, such as the mesh hook's parent naming and session_segments' second memory
  check), so the package takes the framework file. Two exceptions: the hook dispatcher, where the copy that ran
  obeys `HOOK_ALLOW_ON` on every system and the package applies that as a patch; and the hook list, which the
  installer generates from the answers instead of copying either.

**`brain/` filled** from the source brain (framework e35d88169, brain-data c53c966): 1,175 files, 17 MB, the KEEP and
MODIFY rows. The sync put in the brain-folder tokens (508 path joins, 77 pathlib joins, 671 written paths, 13
lower-case paths, 17 bare names), wrote the role for every name (the maker 43, the creator 17 and 4 full names, one
identifier), the user's own account token for the maker's account (8) and an upstream token for the creator's (77,
mostly links to his public repositories), dropped 69 dates tied to a person, and gave four placeholder homes the
names the checker allows. The names themselves come from a local file that never enters a repository, so the
script holds none. The no-names gate is clean over all 1,192 files of the repository. Left as found: one recall
vocabulary word that is the source brain's name (`recall_policy.json`, AI anchors) and one event date ("the 1 Dec
scan"). The one file with uncommitted changes in the source was taken as committed. The dispatcher patch (hook
approvals obey `HOOK_ALLOW_ON` on every system) is a sync rule that stops the sync if the source line changes.
Three test files are left out: their fixtures hold made-up secrets that would stop every push at the secret scan.

**The installer core** (`installer/install.py`, `answers.example.json`). It reads an answers file, checks the folder
names (letters, digits, '.', '_', '-'), copies `brain/` into `~/<parent>/<name>` with the package tokens expanded,
places the math library from `src/` where the framework expects it, runs the framework's own installer from the new
brain folder, and writes `install_record.json` (files it created, with hashes, and files that existed and were only
changed, which uninstall never removes) and `answers.json`. Tests, all in a scratch home with HOME pointed at it,
the real `~/.claude` and LaunchAgents hashed before and after (unchanged every time):
- Baseline: the creator's installer, unmodified, from the source brain: dry run, then 1,473 files installed.
- The package under a folder that is not the default (`~/Minds/testbrain`): 1,172 package files and 945 runtime
  files; no trace of the source brain's name or of a package token left (the framework's own tokens stay in the
  framework sources, as in the source brain, and are expanded in the runtime copies).
- The framework smoke tests run from the installed copy: 20 of 21 pass (the source brain: 24 of 24). The one
  failure is the film brain, not shipped yet (its row waits for a decision). The first run had the math brain
  failing too, before the library was placed.
- Uninstall: all 2,117 recorded files removed; the only files left were ones the smoke run made after the install.
- The optional organs now ship, as INVENTORY.md section 9 decided: proofswarm, filmbrain, project memory, the
  literature harvest, the dream git sync, the cloud backup (not set up), the writing brain (one of the four folders
  the creator cleared), the Windows fleet launchers and the dream extras; 1,287 files. A fresh install into the
  scratch home then passes the framework smoke tests 24 of 24, as the source brain does. Still waiting: the cluster
  tools (they become the cluster kit) and about a dozen single ASK rows, each to be read.
- **The install test on both systems** (`.github/workflows/install.yml`, `tests/install/run_install_test.py`; run
  47072181406): on GitHub's Windows Server 2025 runner and its Mac runner alike, the dry run writes nothing, the
  install succeeds, the framework smoke tests pass 24 of 24 from the installed copy, and uninstall leaves only the
  4 files the smoke run itself made. HOME points at a fresh folder throughout.
- **Feature switches** (`installer/brain.py`, copied into the brain folder with `features.json`):
  `brain.py feature list|on|off <id>` flips a feature through the switch it already has (flag files and
  `DREAM_STEPS_OFF.txt` lines so far; settings keys and scheduled jobs next) and logs each flip. The answers file's
  `features` are applied at install the same way: in the scratch test, `rem_pass: off` created `REM_OFF` and
  `feature list` read every state back.
- **The sync's path mapping** missed rows written with the old capital-B brain path (the move table holds lower-case
  names, and on a Mac `os.path.normcase` does not fold case); fixed, 45 more rows found their source, among them the
  Mac dream's own scripts (`nightly_dream.sh`, the audit sample, the snapshot prune). New rules on the way: agent
  session ids in notes become "an agent", a lower-case name inside a file name becomes the role word, and a
  cluster account in a test fixture becomes `username`. 1,329 files, gate clean.
- **The Mac's scheduled jobs**: the source brain's 15 launchd plists (the cluster watcher left for the cluster kit),
  tokenized into `installer/schedulers/launchd/`. With `install_jobs` in the answers, the installer writes them
  into the user's LaunchAgents, expanded, and loads them only when `load_jobs` is set and the target is the real
  home. In the scratch test all 15 pass `plutil -lint`, point into the new brain folder, and none was loaded.
- The installer now expands the framework's own slug, home, Python and time-zone tokens in every file, since the
  `brain-data` tools run in place and the framework installer expands only what it copies.
- **A Windows failure, fixed.** The second CI run failed on Windows: expanding the framework installer's own tokens
  in every file also rewrote that installer's token table, and a Windows home path in a Python string is an invalid
  escape (SyntaxError at install). Now `framework/` keeps the framework's tokens, as in the source brain, and only
  the files that run in place outside it get the slug, home, Python and time zone, written with forward slashes.
  The Mac test passes again (24 of 24); the next CI run checks Windows.
- **The interview** (`INSTALL.md`, `/install`): the eight steps of PLAN.md for Claude to follow, one question at a
  time, answers written to `answers.json` as it goes, nothing installed before the dry run and the user's yes.
- **The fundamental hook is the user's own**: a sync patch makes `primary_hook.py` read
  `<brain folder>/fundamental_hook.md` when it exists (an empty file means no line); the installer writes it from
  the answers. `templates/fundamental_hook.example.md` is the maker's, with the names and dates taken out. Tested in
  a scratch install: the hook's line became the text given in the answers.
- The date rule now also takes ISO dates beside a role and dates tied through a pronoun ("his order, 7 Oct"):
  97 dates taken out in all.
- CI run 47073759206: Windows and Mac both green again (24 of 24, uninstall clean) after the token fix.
- **The doctor** (`brain.py doctor`): the install's own parts (Python, runtime, dispatcher, hook wiring, memory
  folder), then every feature with its state and whether its files are in the brain folder; a missing file fails
  only for a feature that is on. Its first run found the three-hourly refresh job missing from the package (added
  to the source after the inventory); the row is in and the doctor is clean on a fresh install.
- **The single ASK rows**, read against INVENTORY.md section 9: the numpy-only fallback for semantic recall, the
  Git-bytes transport, the prompt-shard fetch, the unarmed Windows sidecar refresh and a graph test fixture ship as
  they are (item 9). The two permission settings are `features.json` questions (item 6), and `COMPACT_NO_SPAWN`
  ships as the maker runs it (item 6). Left for step 5, the cards, because each carries card text or the maker's
  vocabulary: the learned reflexes, the card bundles and the upstream export, the licence text (`RIGHTS.md`), the
  card aliases and the math gate's anchor list. 1,335 files.
- **Windows scheduled tasks** (`installer/schedulers/windows/`, written by a builder agent and reviewed): 12 Task
  Scheduler templates for 11 of the 15 Mac jobs (the dream, memory-question expansion, the high broadcast, fleet
  recovery, the governor and its alive check, graph build, capture and fast, the math transport, the slow probe,
  the recall keeper), every one started hidden through `wscript` as the logged-on user with least privilege. The
  framework's own launchers are used where it ships one; otherwise `run_hidden.vbs`. With `install_jobs` the
  installer writes them (UTF-16, backslash paths, values XML-escaped) into the brain folder; with `load_jobs`, and
  only in the real home, it registers them. The daily tasks start tomorrow, so registering at install cannot count
  today's dream as missed and start one unattended. Every task is our reading of what the creator published
  (README there). Open: the embedding refresh needs a job script that runs on Windows; some framework scripts look
  for the creator's own task names (HighMethodBroadcast, ComputeGovernor, FleetWakeAfterLimit), so the tasks should
  carry those names; registration by a user who is not an administrator is untested.
- CI run 47076515308: green on both systems; on the Windows runner a task from the installed XML was registered,
  queried and deleted.
- **The session environment**: the framework installer merges the hooks but not the 14 environment keys the source
  brain's sessions run with (the store and library paths, `COMPACT_NO_SPAWN`, the math sense options). The sync now
  carries them, tokenized, in `installer/settings_env.json`; with `merge_settings` the installer adds each key the
  user's `settings.json` lacks, after a dated backup, and never overwrites one; without it, it writes them beside
  the brain. Tested on a scratch settings file holding a key of its own and a theme: 13 keys added, the user's
  value and theme kept, the hooks merged. `MATHBRAIN_LEAD_POPULATIONS` names the source store's populations and is
  revisited with the cards (step 5).
- Windows task names: seven tasks register under the creator's own names at the root of the scheduler
  (`BrainDream`, `ComputeGovernor`, `ComputeGovernorAliveCheck`, `HighMethodBroadcast`, `FleetAutoRecover`,
  `BrainMathTransport15m`, `BrainGraphCapture1h`), since the framework's scripts look them up by name. On Windows
  the session environment's paths are written with backslashes, because the recall keeper serves only clients whose
  `MATHBRAIN_*` values match its own task's byte for byte.
- **The recall refresh on Windows**: a Python twin of the Mac's refresh script (`installer/jobs/
  embedding_refresh_job.py`, installed into `brain-data/tools/` on both systems: same off flag, stands aside while
  a dream holds `dream.lock`, the same three steps) and a thirteenth Windows task, registered as the creator's
  `BrainEmbeddingRefresh`, every 3 hours. Run once in a scratch install: the build and the publish succeeded and the
  fresh index was left alone.
- **The cluster kit** (`kits/cluster/`, written by a builder agent and reviewed): the maker's cluster tools made
  general. Every cluster-specific value (host, login, the VPN or login step, account, partitions, hour limits, the
  job-hour budget, remote paths, module lines) comes from one site file; with no site file, or one still holding a
  placeholder, the tool refuses with one line naming its setup step and every hook stays silent. A `direct` connection
  mode is added for clusters that take a key with no second factor (the only mode Windows can use). The original
  checks are kept and new ones cover the not-set-up gate and the site values: 155 pass, none skipped; breaking the
  gate on purpose fails 26 of them. On the way the agent found and fixed a bug in the source's watcher (it crashed on
  a job that had left both the queue and the accounting records). Still to wire: `brain.py kit setup`, copying the
  kit at setup, and a Windows watcher task.
- **`brain.py kit list|setup <name>`**: copies a kit into the brain with the install tokens expanded, wires its hooks
  into the installed hook list (a dated backup first, nothing added twice), writes its scheduled job unloaded, and
  places the site file from the example, so the kit keeps saying "not set up" until the user fills it. Tested with
  the cluster kit in a scratch install: 7 hooks wired, the watcher written, the tool refusing with its setup line,
  no token left.

- The cluster kit's watcher on Windows: `kits/cluster/schedulers/windows/brain-clusterwatch.xml` (every 10 minutes,
  through `run_hidden.vbs`, off flag `WATCH_OFF`). `brain.py kit setup` writes it as the install writes its tasks and
  prints the `schtasks /create` line; it is not registered until the site file is filled. Files a kit setup makes go
  into `install_record.json`, so uninstall removes them. The install test now runs kit setup and the kit's tests from
  the installed copy (155/155 on the Mac), and on Windows registers the kit task disabled and deletes it.

- The ghdata kit (`kits/ghdata`): the brain's research-data tool and its five hooks, with the account and the
  repository naming rule read from a site file, not set up until that file is filled. Pack, publish and site refuse
  until then; fetch, verify and status read only a manifest and run anywhere, as the source tool does. The tool
  installs at `<brain>/tools/ghdata/ghdata.py`, where the weekly backup and the error-graph upload look for it
  (`features.json` marks both as needing the kit). The sync leaves the brain's own ghdata folders out of `brain/`
  (KIT_OWNED). `brain.py` reports a kit as not set up until its site file has no placeholder left, and the doctor no
  longer looks for the package's kit documents inside the brain folder. The cluster kit's skill went to a folder
  named with a trailing note; fixed. Install test on the Mac: both kits set up, 155 and 117 tests from the installed
  copy, the doctor clean.

- The card exporter (`store/export_cards.py`, `store/README.md`). Rule D on textbook and published-paper digests only
  (the 29 Nov ruling); source entries ship only when a shipped card cites them. Out: the arXiv harvest, the upstream
  corpus, cards with no namespace, vocabulary, and the digests of the maker's family's own papers. Paper digests move
  to one neutral namespace. Names become roles, dates tied to a person go, and local paths become "a check script (not
  shipped)", all at export time; the live store is only read. Every digest is recomputed with the library's models.
  Result: 3,690 cards (3,567 by rule D, 2 current revisions, 121 source entries), 20,106 links, 57 MB, and a store
  rebuilt from it in a scratch home with 0 foreign-key problems and 0 failing digests. The names check over the
  export finds only a section number shaped like an IP address. Not done: recall on a question bank (none on this
  machine); bundle release signatures stay as they were and would fail a re-ingest; project names still appear in
  about 240 card bodies in passing.

**Paper digests: peer reviewed only.** The maker's rule for cards: what comes from a peer-reviewed source ships.
Textbook digests pass as they are. The 108 papers our digests read were looked up (arXiv journal reference and DOI,
Semantic Scholar, Crossref, the source entry's stated venue) and recorded in `store/peer_review.json`: 89 in
journals, 11 in proceedings or edited volumes, 8 not refereed (six arXiv preprints with no journal version found
and two notes to a stream-cipher project). The exporter now reclassifies a paper digest as not refereed before
rule D runs, so cards that passed only through those digests drop too, and a paper missing from the table stays
out. The export: 3,508 kept (textbook 3,005, paper 503; 563 before), 3,624 claims, 19,753 links, 45 whole
bundles, 56 MB. Rebuilt in a scratch home: 0 foreign-key problems, 0 failing digests; every shipped paper card
maps to a journal (446) or proceedings (58) paper, and no unrefereed paper is listed in `SOURCES.md`.

**The cluster kit on Windows.** Landed from its branch (bc563ae..73571a7). The kit's tests had failed 29 of 106 on
the Windows runner: the fake ssh and rsync were shell scripts Windows cannot run, and a cluster path joined with a
backslash was refused. The fakes are now Python, a backslash in a cluster path reads as `/`, and on Windows `push`
and `fetch` stream tar through the system's own OpenSSH (no rsync there), laid out as rsync lays it out. Found on the
way, on every system: `git archive` applies `core.autocrlf`, which Git for Windows turns on, so `push-repo` now
archives with LF endings, and `lint` refuses a CRLF script, which sbatch would. 165 of 165 on both runners (run
47089075829, main). Only `direct` mode works on Windows, and nothing has run against a real cluster from Windows yet.
The install workflow now also runs when a kit changes.

**The Lean kit.** The Lean check already ships (`lean_check.py`; its Mac process runner landed with the port). The kit
adds what each user must set up: a checker project pinned to the creator's versions (Lean 4.33.1, Mathlib at the
same tag, the exact package revisions) copied to `local/lean_verify`, and `SETUP.md` (elan, `lake exe cache get`,
the self-test). Kits gained `ready_file`, so the Lean kit reads "not set up" until Mathlib is built there. The sync
patch drops the maker's own project folder from the checker's candidates, and a setup failure now names the kit.
Tested: the packaged checker's self-test passes against the live checker project (3 of 3 core cases), its message with
no project names the kit, and the install test sets the kit up, sees it "not set up" and removes it at uninstall.

**The Codex and Gemini kits.** Two kits connect the other runtimes a user may have. `kit setup codex` renders the
framework's own Codex wiring (`framework/hooks/hooks.codex.template.json`, as the framework installer does with
`--merge-codex`: tokens, no `commandWindows` and forward slashes off Windows, a Python path with a space in its 8.3
form) and merges it into `~/.codex/hooks.json`; `kit setup gemini` merges the creator's adapter
(`gemini_brain_hook.py`) into `~/.gemini/settings.json` for BeforeAgent, BeforeTool and AfterAgent. Both keep what is
there, add nothing twice and back up an existing file. One hook in the Codex wiring names `push_reminder.py`, which
waits for its decision (VANILLA) and is not in the package; a runtime would read its failure as a refusal, so setup
leaves it out and says so. Tested in the install test's scratch home: 25 Codex hook groups naming 25 scripts, all
present in the installed brain, 3 Gemini groups, a second setup adds 0, and both kits read "on" after. Neither
runtime is installed on this Mac, so no live Codex or Gemini session has run with them; trusting the hooks in Codex
(`/hooks`) is a step in its SETUP.md.

**The fleet kit.** The creator's continuity supervisor (`framework/fleet/supervisor`) resumes enrolled Codex threads
headlessly in codex's read-only sandbox; it was Windows only. Its Mac twin sits beside each Windows piece behind an
`os.name` check: an `fcntl.flock` on a lock file in the supervisor's folder for the named mutex, the native binary the
`codex` on PATH resolves to (or the npm package's vendored one, refused when ambiguous) for the vendored `codex.exe`,
no `windows.sandbox` setting, each turn in its own session at nice 10, and the supervisor's own `STOP` file where
Windows disables its task once every worker is done. Process listing was already psutil and works on the Mac
unchanged. A turn started with Windows-only creation flags would have raised on the Mac before any of this. The kit
(`brain.py kit setup fleet`) adds the enrollment manifest at `local/fleet/supervisor/manifest.json`, reading "not set
up" while a placeholder is left, a launchd job and a Task Scheduler task under the creator's name
`\FleetContinuitySupervisor` (neither loaded by setup), and its own tests against a fake codex, since the creator's
are left out for their secret-looking fixtures. Tested: the kit's tests from the install test's scratch home, 43 of
43 on the Mac and 38 of 38 on Windows (run 47093564078, branch fleet-kit), the task registered disabled and deleted on
the Windows runner; breaking each Mac piece in turn fails a test. The creator's `install_task.ps1` and
`launch_supervisor.vbs` still name a `codex_continuity` folder the install does not make; the kit's task does not use
them. No real `codex exec resume` has run under the supervisor on the Mac; SETUP.md's sandbox probe is that check.

**The maker's rulings of 3 December, afternoon.**
- The GPU refusal ships off and is asked about at install. Off is a flag file, `GPU_REFUSAL_OFF`, beside
  `compute_sense.py`; the install writes it unless the answers turn the feature on (`default` in its row).
- Four hooks that hold a stop or refuse a call get an off switch in the package only: `VERIFY_GATE_OFF`,
  `VOICE_GUARD_OFF`, `EFFORT_GUARD_OFF` and `GPU_REFUSAL_OFF`, each a flag file in the runtime's dreaming folder,
  checked first in the hook. They are patches in `installer/sync_from_source.py`, so a new sync keeps them; the
  live brain is unchanged. The install test checks that the GPU refusal is off after a default install and refuses a
  CUDA command when turned on, and that each hook prints nothing with its flag present.
- psutil is not installed by the installer. `brain.py doctor` says whether it is there, and a kit whose code imports
  it (`needs_modules`: the Lean kit and the fleet supervisor kit) names it at setup with the install command. In the
  source brain about 30 framework files import psutil; most fall back without it, and the ones that do not are the
  fleet supervisor, the Lean check's memory cap and admission off Windows, the paper-audit run check, the useless-work
  report and the creator's Windows watchdogs.
- Kept as built: the Mac fleet supervisor parks itself with its STOP file; the Windows task runs the supervisor
  through the package's `run_hidden.vbs`, and the creator's launcher goes on the questions for him;
  `MATHBRAIN_LEAD_POPULATIONS` stays as the source brain has it (none of its populations is in the shipped store, so
  for a new user it changes nothing until such cards are added).
- The fleet supervisor's two ported files are the package's own version (`PACKAGE_OWN` in the sync), so a new sync
  does not overwrite the Mac port.

**The store at install.** The install wrote no math store, so a new user had the brain and none of its cards.
`brain.py cards install <export folder>` builds `<brain>/local/population/brain.sqlite3` from the folder
`store/export_cards.py --export` writes. It checks each table file against the sha256 in the export's manifest,
replays the rows with the library's own `tools/import_store.py` (the schema the code creates, the foreign-key check)
into a `.part` file, checks the digests and only then moves it into place; a store already there is never replaced.
Tested in the install test's scratch home with the 3 December export (`BFA_CARDS_EXPORT`): 3,626 nodes, 3,624
claims, 19,753 links, 72 MB, a second install refused, and the installed `math_recall.py` finds the Chernoff bound
card. CI skips the step until the export has a home in or beside the repository, which is the maker's call. The
install test now strips the caller's `MATHBRAIN_*` and `BRAIN_*` keys, which would point the installed copy at a
live store.
- The store library needs Python 3.11 (`StrEnum`), the package said 3.10, and the installer ran under the 3.9 macOS
  ships. The installer now refuses below 3.11 (the hooks and jobs run with the Python that installs them), and the
  doctor and the interview say 3.11.

**Where the cards live, and landing a card.** The card export is the release file `bfa-cards-v1.tar.gz` of release
`cards-v1` (18 MB, sha256 fa781c5ad063980a10a52b6f6fac66cfd2b6827bca06b2ac2d4296e2312c3da3), not a commit: a
release can be replaced by the next tag, and the card text stays out of the git history. Before upload the export
passed the secret scan; the private-label check's one hit was a four-part section number in a book citation,
read as an address. `brain.py cards install` takes the release file as well as a folder, and CI downloads it, so the cards step
now runs on both systems.
A card written by a new user did not land on a fresh install. Four causes, all fixed:
- `bin/ingest`, `bin/his` and `integrate_launch.py` were not executable (git mode 100644); the skill runs `bin/ingest`
  itself. Now 100755.
- The integrator reads its spec from `brain-data/inbox/BUNDLE_SPEC.md`; the package ships `bundle_spec.md` only. The
  installer copies it into the inbox, and `brain.py ingest` does when it is missing.
- After each ingest the lexical prefilter was never rebuilt (`INDEX_REFRESH_PENDING` every time): the integrator
  looked in `agent_tools`, which does not ship it, then under the sandbox HOME `bin/ingest` sets. A patch adds the
  installed hooks' copy beside the brain.
- `env.sh` named the python.org 3.13 path; it now names the Python the installer ran with. Windows had no ingest at
  all (both scripts are bash): `brain.py ingest` and `brain.py his` do what they do on both systems, and the digest
  skill names them.
The digest and remember skills were also stored as `skill.md`; renamed `SKILL.md`, as the source has them. The install
test now writes a one-entry card with the remember writer, checks it, lands it with the skill's own line (`bin/ingest`
on the Mac, `brain.py ingest` on Windows), and checks the ledger, the card count, the index refresh and recall.
Still open: the source brain's `brain-data` is a git repository and has the remember skill's `projects.json`; a new
install has neither, so the skills' commit steps do not apply there. The audited route (pass, release, a recorded
read through `brain.py his`) ran by hand on the Mac only, not in the test.

## 5 December 2026

The creator answered the open questions (brain-framework-public 8836660). What came in directly:

- `proof_audit_knowledge.json`, proof_sense's notes on 299 named results, ships beside proof_sense.py.
- `dream_git_sync.ps1` is his current copy, with Clear-StaleIndexLock. It calls `merge_branch_api.py`, which is not
  public; without it the script logs that the tool is missing and keeps the dream commit local.
- On Windows the governor has one tree, `local/brain-repo/12_cognitive_architecture/compute_governor`. The installer,
  both launchers and both tasks now use it (the Mac's launchd job runs the second copy the framework installer makes,
  `local/framework-tree/governor`), and the launchers start PowerShell by its full path, which is what the
  install's 60-second identity check expects. `azure_poll` is retired: the governor no longer starts it and the
  install no longer requires it, which on a new machine had stopped the install before it began.
- `codex_profile_hooks.py` and `push_reminder.py` are public, and the hook list already named them, so they ship.
  `push_reminder.py` is the package's own version, a plain reminder that names `<brain>/PUSH_ROUTING.md`.
  `codex_profile_hooks.py` refuses a Codex launch with its hooks turned off, so it gets an off switch like the other
  hooks that refuse a call (`CODEX_PROFILE_HOOKS_OFF`, in `features.json`); the install test checks it refuses with
  no flag and is quiet with one.
- No task in `installer/schedulers/windows` starts `fleet/wake_after_limit.ps1`, and on his machine nothing does.

The two governor tasks now start in that same folder.

Tested: the install test on the Mac, and the install CI on both systems (green). The Windows CI does not run the
governor's or the dream sync's own PowerShell tests, so those changes were read, not run.
Still to do: his Windows task exports, the merge of his `math_transport.py` into the Mac port, the hook template
against his 60 public hooks, and the rest of his two repositories.

Later the same day, the rest of his reply:

- **Windows tasks.** `installer/schedulers/windows` now holds his eleven task exports, mapped to the brain folder,
  with his task names, his `run_graph.vbs` and his trigger and limit settings. Two of his launchers are not public
  (math transport, owner prompts), so those two tasks start through the package's `run_hidden.vbs`. The five tasks
  his exports lack keep their files; the slowness probe registers as `SlowProbe10m`, the name its messages use. An
  install over an earlier one removes the four task names the old install gave the same jobs. The Windows CI now
  registers, queries and deletes all fifteen from the installed files, runs `run_graph.vbs status`, and runs the
  governor's and the dream sync's own PowerShell tests. `run_dream.ps1` passes its dreaming folder to the dream
  sync, which otherwise falls back to his folder layout.
- **math_transport.py.** His new lines (`_lift_priority` among them) are merged into the Mac port, with a
  three-way merge read hunk by hunk and an independent review.
- **Hooks.** The dispatch list wires error_graph through `error_graph_hook.py` and his new hooks:
  `compaction_guard`, `here_and_now_hook`, `motivation_hooks` (prompt and failed-call events, plus a SessionStart
  line in the settings template, which now routes every failed tool call to the dispatcher), `advisor_nudge` (off
  until an `ENABLED` file exists), `submission_capture_hook`, and `pw1k` beside `pw_run`. The keep-working hook runs
  from settings only. The install test checks that every script the installed hook lists name exists (65 after a
  plain install).
- **The rest of both repositories.** Each changed file was read against our copy and taken, merged or left with a
  reason: his licence, two lessons documents, `hook_census`, the citation hooks C27 to C62, the paper hooks'
  readability rules and submissions record, the no-window guard only on Windows, and neutral wording throughout.
  `install.py` builds the project slug as Claude Code names its folders (every character outside letters, digits
  and `-` becomes `-`); the package installer does the same.
- **Memory-age check.** It reads every Claude project folder and counts a successful `brain.py remember` as a
  memory's creation record, since memories here are written that way. It stays report-only in the dream.

The paper hook W73 (a cloud-credits reminder) was held back for the maker and, on his yes the same evening, put
back as the creator has it. After an independent check of the day's own work: an upgrade now removes an
old task name whenever the new task is there (just created or registered before), and only when the old task
runs from this brain, since the names are global and a second brain may own one; a failed removal is tried again
at the next install. The test covers these cases with a stand-in for schtasks. The installer also says when
automatic compaction is not set up, which the framework warns about at every session. Tested: the install test on the Mac after
the sync; the install CI on both systems. A later check found that "runs from this brain" was a plain text match, so a
brain in `D:\brains\b1` would also have removed the task of one in `D:\brains\b10`; the folder must now end where the
match ends, and the test has that case. A review of both changes found that an upgrade which met the new task already
registered by another brain would still remove its own old task and be left with neither; the new task must now run
from this brain too. Task XML without a byte order mark, in the console's code page, or with `&amp;` in the folder
is read correctly, and a settings.json saved with a byte order mark no longer reads as missing autoCompactWindow.
The same review found an older fault in the settings merge: a settings.json it could not read (a byte order mark,
or broken JSON) was replaced by the environment block alone, with only the backup keeping the rest. It now reads
the byte order mark and leaves any other unreadable file untouched, writing the environment beside the brain.

Automatic compaction is now set by the installer: where `~/.claude/settings.json` has no `autoCompactWindow`, the
merge adds 300000, the window the framework's COMPACTION.md is written for, and a value the user already set is kept.
The creator's installer leaves this key to the user; the maker chose the default. Without `merge_settings` the key
goes into `settings_env.generated.json` with the environment, and `"auto_compact_window": 0` in the answers leaves it
out. Tested: the merge helper (top-level keys added only where absent, a file with every key not rewritten) and
three merge installs in scratch homes (no settings file, a user's own value, the answers saying 0); dropping the
key at the call site fails the test.
The interview records its answer about merging the settings as the `settings_merge` feature, but the installer read
only `merge_settings`, so a yes given in the interview left settings.json untouched. The feature answer now decides
the merge, and the key is used when there is no answer. Tested: a merge install answered that way, with
`merge_settings` false beside it; reading only the key fails the test.

The citation hooks, the common-sense hooks and the paper-writing hooks now install as the maker's brain runs them:
each set on, behind its own flag file, with a row in features.json so `brain.py feature off` turns it off. The
framework's list wires only the paper hooks, without a flag, and neither the citation nor the common-sense folder
reached the runtime, so a new brain had no citation or common-sense hooks. The installer copies both folders beside
the dispatcher, wires them on the events the maker's brain uses, gates the paper hooks on `PAPER_WRITING_HOOKS_ON`,
and adds the paper hooks' prompt entry. Tested: each script wired once per event with its gate, each run on a prompt
payload from the installed copy, each switch off and on again, the dispatcher firing a common-sense line on a broad
delete and not with the flag gone; the same check fails on an install made before the change.

Four small fixes. The framework installer, comparing hook commands without their interpreter, did not take
`python3.13t` for an interpreter, so the same hook under a free-threaded Python counted as a new one. The check of
which memories already live in the store read the provenance table and the node metadata in one try, so a store
without that table skipped the node read too; each read now has its own. The paper-writing hooks told the agent to run
`python ...pw1k.py`, and a Mac has no `python`; they now name the interpreter running them there, and `python` on
Windows, the rule the math pointer already follows. The math pointer's selftest held the whole line under 400
characters, path included, so a long interpreter path failed it; the interpreter now counts as `python`. Tested: each
on a case the old code gets wrong (a `python3.13t` command, a store with nodes and no provenance table, the selftest
run through a long interpreter path), the old files failing each.

## 14 December 2026

The creator's framework moved on after our fixes reached it, and five of his changes are taken here before the source
brain has them (installer/sync_from_source.py lists each, so a sync does not undo them). The framework installer keys a
wired hook by its matcher and its command, so the same script under two matchers is two hooks, and a re-install
refreshes the Windows command line as well as the command; a new group wires each command once. The literature tools
write under the integrator's inbox (`MATH_BRAIN_INBOX`, with `MATHBRAIN_INBOX` kept as the exact older override), and
with no setting they use the package's `brain-data/inbox`, the folder the integrator reads first; before, a draft
written with no setting went to `~/math-brain-inbox`, where the integrator here never looks. The prompt-shard refresh
fails closed when its fetch fails and replaces a shard only when nothing changed it locally, and the union step checks
the merged archive before and after writing; the package keeps its own paths and its test that the folder is a git
checkout. The math store importer is the creator's copy, which activates a clean public import's artifact inventory
itself (`--activate-existing` for an older one); `brain.py cards` keeps its own activation, the local_store profile with
local/artifacts, because a brain that lands its own cards needs that root. The seeded mistakes ledger now asks each
entry to end with `reflex: <id>` or `reflex: none`, as the source brain's ledger does, since foresight reads only
tagged entries. Tested on the Mac: the creator's tests for each change (the fetch test given a checkout), a test that
the package's inbox is found, the library tests (805 passed, 2 skipped), and the install test. Windows was not run.
