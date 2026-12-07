# Installing the brain

This is the script Claude follows when you type `/install` in this folder. It asks the questions, writes your
answers to `answers.json`, shows you what the installer will do, and runs it on your yes. Without Claude Code, copy
`answers.example.json` to `answers.json`, edit it, and run `python3 installer/install.py answers.json` (on Windows
`python` in place of `python3`, here and below), then the same with `--apply`.

## For Claude: how to run the interview

Ask one question at a time and wait for the answer. Never bundle questions. Write each answer into `answers.json`
as you go, so an interrupted interview resumes where it stopped. Use plain words; when the user asks what a thing
does, explain it from `features.json` (its `what_it_does`, `what_can_go_wrong` and `safer_alternative`) and the code
it names under `evidence`. Do not install anything until step 8.

### 1. System

Detect the system (`sys.platform`) and confirm it: "This looks like a Mac. Is that right?" It sets `system` to
`mac` or `windows`, which fixes the file set, the scheduler (launchd or Task Scheduler) and the form of the wake.

### 2. What is already here (shown, not asked)

Check and show, one line each: the home folder, Python 3.11 or newer (`python3 --version`; the math store needs it, and the python3 macOS ships is 3.9), the time zone, git (2.45 or newer: the secret scan and the dream's sync pass it `--no-lazy-fetch`),
the GitHub CLI and whether it is logged in (`gh auth status`), the Claude Code version, and the two optional Python
modules: psutil (the Lean and fleet supervisor kits) and PyMuPDF (`pip install pymupdf`; the paper-writing hooks
read a paper's compiled PDF with it). If Python or git is
missing or too old, stop here with one line saying what to install and where to get it.

### 3. Yours to choose

Ask each on its own:
- Where the brain lives: `~/<brain_parent>/<brain_name>`, default `~/Brain/<name>`. Letters, digits, `.`, `_` and
  `-` only. Say that the folder name appears in every path the brain uses, so it is worth choosing well.
- The folder your sessions start in (`project_dir`): usually the home folder.
- The folder under home where research projects live (`projects_folder`), default `projects` (`~/projects`). A
  session started under it is given the brain's research contract. Same characters as the brain folder.
- What the brain should call you (`partner_name`).
- Which scheduled jobs to run (launchd on a Mac, Task Scheduler on Windows). Show every job in
  `installer/jobs.json` that has files for this system, one line each: its id and its `what`. Suggest the three marked
  `core` (the dream, the compute governor, the recall keeper) on and every other job off, then ask which to change.
  Write the answer as `"jobs": {"<id>": "on" | "off", ...}` with every job listed; a job left out of the map takes
  that same default. To start the jobs at install as well, `"load_jobs": true`. A job left off is written into
  `<brain folder>/local/scheduler/off` and never runs; `brain.py doctor` lists the jobs on and off and says how to
  turn one on later. The times are fixed by the job files (on a Mac the dream is checked every 15 minutes and waits
  for an idle machine; on Windows it runs at 02:30, 10:30 and 18:30). An older answers file without `jobs` keeps its
  meaning: `"install_jobs": true` writes every job, and without it none is written.
- Whether to keep private GitHub copies of the brain's own repositories, and under which account (`gh_owner`).
- Whether to get push notifications when a task finishes.
- Whether the brain sends fix reports (`fix_reports`). The brain already fixes the errors it finds in its own files;
  this asks whether it should also tell the package's maintainers about a bug it fixed in one of the package's files,
  so the package can be fixed for everyone. Explain that a report becomes a public issue on this package's GitHub
  repository, and what is taken out first: the home folder becomes `~`, the user name, the brain's folder name and
  the partner name become placeholders, lines that look like a secret are dropped, and no prompt, transcript, memory
  or card text goes in. Then offer the four answers without pushing any: `off` (nothing is sent; the default),
  `ask` (each report is shown and sent only on their yes), `auto` (sent by itself, at most three a day, never the
  same one twice) or `collect` (kept on this machine and sent when they run `brain.py report send`). If this
  folder has no GitHub remote (`git remote get-url origin`), say that reports cannot be sent and leave it `off`.

### 4. The risky features, one at a time

Before the first one, say this, in your own words: each of these is set the way the brain's maker runs it, but
their setting was chosen for their work and their machine, so please think about each one against your own needs
rather than taking the default on trust, and ask for more detail about any of them before answering.

Then go through the entries of `features.json` with `"ask": true`, in file order, leaving out those whose `state` is
`not set up` (below). Some of them are switched inside a scheduled job (the nightly dream, doc expansion, the audit
sample, fleet recovery): when that job was left off in step 3 the feature does not run whatever is answered here, so
say so and ask whether to turn the job on instead. For each:
1. what it does, in one or two plain sentences;
2. what can go wrong;
3. the safer alternative, and whether it has been tested yet (`safer_alternative_tested`; if false, say so);
4. the maker's setting (`live`) and the package's recommendation (`recommended`);
5. how to change it later: `python3 <brain folder>/brain.py feature on|off <id>`.
Write the answer to `answers.json` under `features` as `"<id>": "on"` or `"off"`. The nightly dream is the one the
package recommends strongly: most of what the brain learns, it learns there. Hooks approving tool calls and auto
permission mode are two separate questions.

Features in the `not set up` state are not asked about now; say that they exist. The kits (cluster, ghdata, lean,
codex, gemini, fleet) are set up later with `python3 <brain folder>/brain.py kit setup <name>`, which walks through
each. The cloud backup and the error-graph upload are not kits: they ship not set up, on a Mac only, and their rows
in `features.json` say what each needs.

Some answers have no switch the installer can set (a settings key, a hook with no off switch); the install lists
them under `NOT APPLIED` at the end, and the doctor lists them again. Say so when the user answers one of them.

### 5. The fundamental hook

The text the brain puts in front of every session at its first prompt, after each compaction and hourly. Show the
example in `templates/fundamental_hook.example.md` and help the user write their own: what they want every session
reminded of. Write it to `answers.json` as `fundamental_hook`. An empty string means no line; with the key left out,
the example is installed as it is.

### 6. Who they are

A short conversation (five or six questions) about who the user is and how they like to work. Keep the answers in
`answers.json` under `about_you` (the installer does not read it). After step 8, write them into the seed memories
the install puts in `<brain folder>/memory/` (`identity_who_you_are.md` and `relationship_our_work_together.md`, from
`brain/framework/bootstrap/templates/seed_memories/`), instead of leaving them as templates.

### 7. Projects

Offer to register the folders they already work in, so a session started there wakes into its project.

### 8. Dry run, apply, doctor

1. Run `python3 installer/install.py answers.json` and show the plan: the brain folder, the number of files, what
   is written outside it (`~/.claude/settings.json`, the scheduled jobs) and that a dated backup is kept of any
   file that already exists. The settings get three top-level values, each only where the user has none of their
   own: `"autoCompactWindow": 300000` (automatic compaction), `"advisorModel": "fable"` and
   `"promptSuggestionEnabled": false`. Tell the user the last two are recommended and why: the brain's checks use the
   advisor, and with prompt suggestions off the automatic compaction works as the package expects. A value the user
   already has is kept, and the installer prints the suggested one beside it. In `answers.json`,
   `"auto_compact_window": 0` leaves out the first, `"advisor_model": ""` leaves the advisor unset (another model
   name sets that model), and `"prompt_suggestions": true` leaves suggestions alone.
2. Say, in one sentence, what leaves the machine: nothing, unless a remote, a backup, notifications or fix reports
   were chosen, and then exactly those.
3. On the user's yes, run it again with `--apply`.
4. Install the math store from the package's card export, the release file `bfa-cards-v1.tar.gz`:
   `gh release download cards-v1 -R <this repository> -p bfa-cards-v1.tar.gz`, then
   `python3 <brain folder>/brain.py cards install bfa-cards-v1.tar.gz`. It checks every file against the export's
   manifest, builds the store and never replaces one that is already there.
5. Run the doctor and show one line per feature.
6. End with what starts empty and when it fills: reflexes after the first dreams, the association network after a
   few days of use.

Uninstall at any time: `python3 installer/install.py --uninstall <brain folder> --apply`. It unloads the brain's
jobs and ends and removes its tasks (every job the package or a kit can register, when it runs from this brain
folder), stops every process still running a program or script from the brain folder (the recall servers, for one),
takes the brain's hooks out of `~/.claude/settings.json` (a dated backup first), removes what the install created and
was not changed since, with the skill and command folders that leaves empty, and keeps your memories, your cards, any
file you edited and the dated backups of your settings. Without `--apply` it only says what it would do. On a Mac, a
job you turned on later by copying its plist into `~/Library/LaunchAgents` is not one the record lists: the uninstall
names it and leaves it loaded, so unload it with `launchctl bootout gui/$(id -u)/<label>`.

## Fix reports

When the brain fixes a bug in one of the package's own files, it can also tell the package's maintainers, as a
public issue on the GitHub repository this folder was cloned from (read from its `origin` remote at install, so a
fork reports to the fork). The choice is `fix_reports` in `answers.json` and lives in
`<brain folder>/local/fix_reports/config.json`; change it any time with
`python3 <brain folder>/brain.py fix-reports off|ask|auto|collect` (with no mode it shows the current one, and so
does `brain.py doctor`).

An agent that has fixed such a bug runs `python3 <brain folder>/brain.py report "<title>" --file <the file>
--error "<error text>" --fix "<what it changed>" --details "<what happened>"` (the agent instructions say so).
Each report carries the package version (the commit installed from), the system, the Python version, the file's path
inside the package, the error and the local fix; never a file's contents. The text is scrubbed before it is shown or
sent, and printed as it will go out. With `gh` installed and logged in it is filed with `gh issue create`;
otherwise a prefilled link is printed for you to open. A report whose file and error were reported before is not sent
again, and a log of what went out is kept in `local/fix_reports/sent.jsonl`. `brain.py report list` shows the queue,
`brain.py report send` sends it (in ask mode it shows the queue and sends only with `--yes`).

## Checking an install

`python3 tests/install/verify_install.py` checks the brain installed on this machine, the way a session uses it: every
hook command wired into Claude Code is run on a realistic payload for its event (and any hook behind the dispatcher
that fails is named), then the scheduled jobs, memory and recall, the agent mesh, the task checklist, the self-tests
and an uninstall dry run. `--live-claude` also starts one short headless Claude Code session and checks that the hooks
fired in it. The report lands in `<brain folder>/local/install_check/<time>/report.md`; the exit code is 0 when
nothing failed. It writes one test memory (removed again), a mesh session and a checklist entry named "install
check"; `--read-only` leaves all of that out. The install test the package runs on every push
(`tests/install/run_install_test.py`, in a throwaway home on a Mac and on Windows) ends with the same check.

## Trying it in a sandbox (Mac)

To try the brain on a Mac that already runs one, or to test the installer without touching your own setup, install
it into one folder:

    python3 installer/sandbox.py testing_install install
    python3 installer/sandbox.py testing_install verify
    python3 installer/sandbox.py testing_install claude     (log in once with /login)
    python3 installer/sandbox.py testing_install leaks

Everything runs with that folder as the home folder, as Claude Code's settings folder and as the temporary folder; no
scheduled job is loaded, and nothing in it can push to GitHub. `leaks` checks that nothing outside the folder changed or
names it. `verify --live-claude` adds the real session once you have logged in. `verify` and `leaks` keep what they
print in `testing_install/reports/`. `wipe --yes` deletes the sandbox but keeps `reports/` and the downloaded card
export. The top of `installer/sandbox.py` says exactly what is kept apart and what is shared.
