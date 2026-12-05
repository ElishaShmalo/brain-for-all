# Installing the brain

This is the script Claude follows when you type `/install` in this folder. It asks the questions, writes your
answers to `answers.json`, shows you what the installer will do, and runs it on your yes. Without Claude Code, copy
`answers.example.json` to `answers.json`, edit it, and run `python installer/install.py answers.json`, then the same
with `--apply`.

## For Claude: how to run the interview

Ask one question at a time and wait for the answer. Never bundle questions. Write each answer into `answers.json`
as you go, so an interrupted interview resumes where it stopped. Use plain words; when the user asks what a thing
does, explain it from `features.json` (its `what_it_does`, `what_can_go_wrong` and `safer_alternative`) and the code
it names under `evidence`. Do not install anything until step 8.

### 1. System

Detect the system (`sys.platform`) and confirm it: "This looks like a Mac. Is that right?" It sets `system` to
`mac` or `windows`, which fixes the file set, the scheduler (launchd or Task Scheduler) and the form of the wake.

### 2. What is already here (shown, not asked)

Check and show, one line each: the home folder, Python 3.11 or newer (`python3 --version`; the math store needs it, and the python3 macOS ships is 3.9), the time zone, git,
the GitHub CLI and whether it is logged in (`gh auth status`), and the Claude Code version. If Python or git is
missing, stop here with one line saying what to install and where to get it.

### 3. Yours to choose

Ask each on its own:
- Where the brain lives: `~/<brain_parent>/<brain_name>`, default `~/Brain/<name>`. Letters, digits, `.`, `_` and
  `-` only. Say that the folder name appears in every path the brain uses, so it is worth choosing well.
- The folder your sessions start in (`project_dir`): usually the home folder.
- What the brain should call you (`partner_name`).
- The hour of the nightly dream, if they keep it (step 4).
- Whether to keep private GitHub copies of the brain's own repositories, and under which account (`gh_owner`).
- Whether to get push notifications when a task finishes.

### 4. The risky features, one at a time

Before the first one, say this, in your own words: each of these is set the way the brain's maker runs it, but
their setting was chosen for their work and their machine, so please think about each one against your own needs
rather than taking the default on trust, and ask for more detail about any of them before answering.

Then go through the entries of `features.json` with `"ask": true`, in file order. For each:
1. what it does, in one or two plain sentences;
2. what can go wrong;
3. the safer alternative, and whether it has been tested yet (`safer_alternative_tested`; if false, say so);
4. the maker's setting (`live`) and the package's recommendation (`recommended`);
5. how to change it later: `python <brain folder>/brain.py feature on|off <id>`.
Write the answer to `answers.json` under `features` as `"<id>": "on"` or `"off"`. The nightly dream is the one the
package recommends strongly: most of what the brain learns, it learns there. Hooks approving tool calls and auto
permission mode are two separate questions.

Features in the `not set up` state (the cluster kit, ghdata, the cloud backup, the error-graph upload, the Lean
check, the Codex and Gemini runtimes, the fleet supervisor) are not asked about now; say that they exist and that
`brain kit setup <name>` walks through each when wanted.

### 5. The fundamental hook

The text the brain puts in front of every session at its first prompt, after each compaction and hourly. Show the
example in `templates/fundamental_hook.example.md` and help the user write their own: what they want every session
reminded of. Leaving it empty is allowed.

### 6. Who they are

A short conversation (five or six questions) about who the user is and how they like to work, to fill the seed
identity and relationship memories in `templates/`, instead of leaving them as templates.

### 7. Projects

Offer to register the folders they already work in, so a session started there wakes into its project.

### 8. Dry run, apply, doctor

1. Run `python installer/install.py answers.json` and show the plan: the brain folder, the number of files, what
   is written outside it (`~/.claude/settings.json`, the scheduled jobs) and that a dated backup is kept of any
   file that already exists. The settings get `"autoCompactWindow": 300000` (automatic compaction) unless the user
   has a value of their own; `"auto_compact_window": 0` in `answers.json` leaves it out.
2. Say, in one sentence, what leaves the machine: nothing, unless a remote, a backup or notifications were chosen,
   and then exactly those.
3. On the user's yes, run it again with `--apply`.
4. Install the math store from the package's card export, the release file `bfa-cards-v1.tar.gz`:
   `gh release download cards-v1 -R <this repository> -p bfa-cards-v1.tar.gz`, then
   `python <brain folder>/brain.py cards install bfa-cards-v1.tar.gz`. It checks every file against the export's
   manifest, builds the store and never replaces one that is already there.
5. Run the doctor and show one line per feature.
6. End with what starts empty and when it fills: reflexes after the first dreams, the association network after a
   few days of use.

Uninstall at any time: `python installer/install.py --uninstall <brain folder> --apply`. It removes what the
install created and was not changed since, and keeps your memories, your cards and any file you edited.
