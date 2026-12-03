# Plan

What the package carries is in README.md and INVENTORY.md. This file is the order of the work and the shape of the
installer. Rewritten on 2 December 2026 from the maker's description of the package (20:33 that day); the plan of
29 November is in the git history.

## What the package is

An easy-to-set-up copy of the maker's brain: the same tools, hooks and behaviour, with a smaller store. Someone
clones one GitHub repository, opens Claude Code in it and asks it to install the brain. Claude asks a few questions,
shows what it is about to write, writes it, and checks that every part answers. The differences from the maker's
brain are these:

1. A smaller store: only cards from digests of textbooks and published papers (section 9, item 1, of INVENTORY.md).
2. Mac or Windows, chosen at the very start of the install.
3. Every risky hook, feature or setting is asked about at install, one at a time, with a safer alternative on
   offer, and can be flipped later with one command.
4. The settings that belong to the user are chosen by the user: the brain's folder, their projects folder, the name
   the brain calls them, their GitHub account if any, the dream's hour. What the machine can tell (home, system,
   Python, time zone) is found, shown and not asked. The user writes their own fundamental hook, with the maker's as
   an example. Everything else is the brain as it runs today.
5. Tools that need personal setup (the cluster kit, built from the Amarel tools, is the example) ship in a third
   state, "not set up", and are set up later, each with its own guided step.

## Stage 1: the source brain works on its own

The package is copied from a working brain, so the maker's brain comes first. The three-day clock ends on
3 December at 23:06; the review is that morning. The brain is stable for this purpose when:

1. the nightly dream ran to the end on each of the three nights, every step ok or off by its switch;
2. nothing reads outside the brain home: a scan of the framework, brain-data and the runtime finds no path into the
   frozen older brains, the upstream clones or a Windows literal;
3. the waking check is clean and every hook answers;
4. the framework smoke tests and the port tests pass;
5. every hole still open is listed with the maker's ruling on it.

Building in this repository does not touch the live brain, so the build can begin after the review.

## Stage 2: the build

### How the installer is put together

The upstream framework already has an installer, `framework/bootstrap/install.py`: dry run by default, install
tokens, the hook settings merged with a dated backup, the seed identity memories, the CLAUDE.md template. The
package's installer is that one, extended; it is not rewritten.

It has two halves.

- `install.py` does every write and nothing else. It reads one answers file, so the same answers always give the
  same install, and it can be tested without Claude. It runs as a dry run unless told to apply, and it records
  every file it writes in an install record, which is what makes uninstall and upgrade possible.
- The interview is a slash command in this repository (`/install`, with `INSTALL.md` behind it). Claude asks the
  questions, explains each risky item in plain words, writes the answers file, runs the dry run, shows the plan
  and applies it on the user's yes. The split is forced: Claude Code runs commands without a terminal to type into,
  so the script cannot ask questions itself.

A user without Claude Code can copy `answers.example.json`, edit it and run `install.py` directly.

### The interview, in order

1. **System.** Mac or Windows: detected and confirmed. This fixes the file set, the scheduler (launchd or Task
   Scheduler), the form of the wake and the Python interpreter (section 7 of INVENTORY.md).
2. **Found, shown, not asked.** Home folder, Python, time zone, git, the `gh` login if there is one, the Claude Code
   version. A missing requirement stops the install here with one line saying what to get.
3. **Theirs to choose.** The brain's folder (default `~/Brain/<name>`), the root of their research projects, the
   name the brain calls them, the hour of the nightly dream, whether to keep private GitHub mirrors and under which
   account, whether to get push notifications.
4. **The risky items**, one at a time from the switch table below: what it does, what can go wrong, the safer
   alternative, and the command that flips it later. The default answer is the maker's live setting, but the
   interview presses the user not to take defaults on trust: before the first item it asks them to think about
   each choice against their own needs, and it says that they can ask for more detail about any tool before
   answering. Each item is its own question; none are bundled.
5. **The fundamental hook.** The text the brain puts in front of every session at its first prompt, after each
   compaction and hourly. Claude shows the maker's as an example and helps the user write their own. Leaving it
   empty is allowed.
6. **Who they are.** The seed identity and relationship memories, filled from a short conversation instead of left
   as templates.
7. **Projects.** Offer to register the folders they already work in, so a session started there wakes into its
   project.
8. **Dry run, apply, doctor.** The doctor calls every feature once and prints one line each. The last screen says
   what starts empty and when it fills: reflexes after the first dreams, the association network after a few days
   of events.

### The switch table

One file, `features.json`, lists every feature the user may want to flip: what it does, its risk, how it is
switched today (a flag file, an environment variable, a line in `DREAM_STEPS_OFF.txt`, a scheduled job, a settings
key), the safer alternative, the maker's live state and the package's recommendation. `brain feature list`,
`brain feature on <id>` and `brain feature off <id>` flip a feature through the switch it already has. No new
switch mechanism is added; the table only names the existing ones, and every flip is logged.

The first cut of the risky items is below. Step 1 of the build completes it from `inventory/units.tsv`, class by
class: what skips a permission prompt, what starts Claude without a person watching (and spends tokens), what sends
data off the machine, what blocks a tool call or a stop, what renames or deletes files, what edits `~/.claude`. No
safer alternative is taken as working until it has been run in a scratch home.

| Feature | What can go wrong | Safer alternative |
|---|---|---|
| Hooks approving tool calls (`HOOK_ALLOW_ON`) | a firing reflex skips Claude Code's permission prompt | off: reflexes advise only (approved 29 Nov) |
| Auto permission mode, skipped dangerous-mode prompt | commands run without asking | Claude Code's default mode (approved 29 Nov) |
| Nightly dream (strongly recommended on) | starts Claude unattended with `--permission-mode dontAsk`, spends tokens every night, writes memories and reflexes | dream only on `/dream`, or nightly with only the steps that do not call Claude |
| Session recovery (fleet) | resumes crashed sessions with `--dangerously-skip-permissions` | a list of sessions to resume by hand |
| Pushes of the brain to GitHub mirrors | data leaves the machine | local history only (the memory mirror already works this way) |
| Error-graph daily upload | session records go to a GitHub repository each day | keep them local, compressed |
| Cloud backup | the brain, encrypted, leaves the machine | local backup only |
| Push notifications | a line about each finished task goes to the phone | off |
| Stop guards and the keep-working hooks | a session can be held from stopping | to be read: whether each has an advise-only mode |
| Hook settings merged into `~/.claude/settings.json` | the user's own settings file changes | written beside it for the user to merge; the merge itself keeps a dated backup either way |
| Prompt ledger | every prompt is kept verbatim on disk | stays local; never in a mirror unless asked |
| Allowed commands in settings (pushes, cluster tool) | commands run without asking | none allowed by default |

Hooks approving tool calls and auto permission mode are two separate questions. The dream is the one item the
interview recommends strongly: most of what the brain learns, it learns there.

The fleet's resume and the dream's `dontAsk` have no switch in the live brain. The package adds one for each
(approved 2 December, for the package only; the live brain keeps them as they are).

The deny hooks (secret scan, data guard, danger mode) and the compute governor (it only watches) are safety, not
risk; they ship on and are not asked about.

### Tools that start "not set up"

Approved as listed (2 December). Three states instead of two: on, off and not set up. A tool that is not set up refuses with one line that names its
setup command, `brain kit setup <name>`, which Claude walks through when the user is ready. Proposed members:

- the cluster kit: the Amarel tools made general, with one site file (host, login, VPN step, account, partitions,
  job-hour budget) and a template skill;
- ghdata (data releases on GitHub);
- the cloud backup;
- the error-graph upload;
- the Lean check (needs elan and a Mathlib project);
- the Codex and Gemini runtimes;
- the fleet supervisor.

### The cards

The subset exporter applies rule D to the eligible cards (textbook and published-paper digests only), closes over
the cited sources, their evidence, the links between kept cards and the current revision of each chain, and writes
`SOURCES.md`, the list of every book and paper behind the shipped cards. The store is rebuilt from the exported
bundles in a scratch home and measured (cards, links, megabytes, recall on the recall bank) before it ships. A
user's own cards land under their own namespace from the first day, and `/digest` lets them grow the store from
their own library.

### No names

No person's name, and no dates tied to a person, appears anywhere in the package: code, hook text, templates,
documents, commit messages. The upstream author is "the creator" wherever he has to be mentioned, the person whose brain the package is
copied from is "the maker", and the agent that builds it is "the builder". The maker's
fundamental hook ships as the example with his name and dates taken out. The rule is enforced, not hoped for:
the framework's `scripts/check_no_private_labels.py` (shapes in the published file, literal names in a local rule
file that never leaves the machine) runs before every commit and in the test runs, and a hit fails them.

### What waits on the creator

The full package cannot be finished before the creator answers the questions sent to him (the dream git sync and
the transport's priority lift, the Windows scheduled tasks, his live hook list, the governor's install, the
update with the four framework folders missing from his public copy, and proof_sense's knowledge file, which is in
no copy and which nothing builds). Most of the package does not depend on
them, so the build makes everything else and marks each place that waits: until his files arrive, the Windows
dream sync, the Task Scheduler entries and the hook template are our best reading of what he published, and say
so.

The questions go to him only once most of the package is built. The message then points his agents at this
repository, this plan and the build log, so they can see the holes for themselves instead of reading a list of
them. The build therefore keeps `docs/BUILD_LOG.md` from its first day: what was built, what was tested and how,
what failed, and each place that waits on him. The log follows the no-names rule like every other file. How the
repository reaches his agents (an invitation to the private repository, or making it public) is the maker's call.

### Order of the work

Target: Friday 11 December.

1. After the review, which the maker starts on his word on the morning of 3 December: the repository layout, `features.json` filled from the inventory, the risky list completed,
   the test plan written, `docs/BUILD_LOG.md` started.
2. The installer core, from `bootstrap/install.py`: the system choice, the answers file, an own Python environment
   under the brain folder, the install record, uninstall.
3. The interview: `/install`, `INSTALL.md`, the fundamental hook, the seed memories, projects.
4. The scheduler writers for both systems, and the kits in their "not set up" state.
5. The card exporter, `SOURCES.md` and the store built in a scratch home.
6. A fresh install on a clean Mac account, then on Windows; the doctor on each. Windows runs on GitHub's Windows
   runners if they can do the job, otherwise on a Windows virtual machine on the Mac.
7. Fixes, then a second clean install on each system.
8. The repository goes up private. Making it public is the maker's call. Then the maker sends the creator his
   questions, with the repository for his agents to read.

### Further suggestions

- `brain doctor`, kept after install: the first thing to run when something seems off.
- Uninstall and upgrade from the install record: the machinery is replaced or removed, while memories, the user's
  cards, their switches and their hook stay unless they ask otherwise.
- The cost of each feature that calls Claude without a person watching, shown at install (the dream's tokens per
  night above all).
- A test on GitHub's Mac and Windows runners for the half that needs no Claude: `install.py` with an answers file,
  then the doctor's offline checks.
- One sentence at install that says what leaves the machine: nothing, unless a remote, a backup or notifications
  were chosen, and then exactly those.

## What the 2 December description changes

The earlier decisions (INVENTORY.md section 9) said the package ships every feature as the maker's brain runs it,
with two exceptions, and ships the fundamental hook as it is. From 2 December:

- each risky feature in the switch table is asked about at install, with the maker's live state shown and the safer
  alternative offered; features that are not risky still ship as they run live;
- the fundamental hook is the user's own, with the maker's shown as the example;
- the two approved exceptions (hooks approving tool calls, auto permission mode) stand, now as the recommended
  answers to their questions.

## Decided 2 December (maker, 20:55)

1. The default at a risky item is the maker's live setting, and the interview urges the user to think through
   each one and to ask for detail.
2. The fundamental hook ships without the maker's name and dates; no names anywhere, enforced (see "No names").
3. Windows tests on GitHub's Windows runners if they work for this, otherwise a virtual machine on the Mac.
4. Switches for the fleet's skipped-permission resume and the dream's `dontAsk`: added in the package, not in the
   live brain.
5. The "not set up" list as proposed.
6. Hooks approving tool calls and auto permission mode are asked separately; the dream is strongly recommended.

## Decided 2 December (maker, 21:00)

1. Names, where a role must be named at all: the creator is the upstream author, the maker is the person whose
   brain the package is copied from, the builder is the agent that builds it (corrected 21:03).
2. The questions to the creator wait until most of the package is built, so his agents can read the package, this
   plan and the build log and find the holes themselves.
3. The scan for reads outside the brain home is not run ahead of the review.
4. The live brain is left alone until the review.
