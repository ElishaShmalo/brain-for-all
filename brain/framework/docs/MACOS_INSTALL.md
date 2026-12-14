# Installing the brain on macOS

Every step below uses only files in the framework folder of the brain repository. The installer and
the checks were run on 5 December 2026 on a Mac (Apple silicon), from an export of that folder, into
a throwaway home folder, so nothing in the existing install was touched. The installer was started
with the system Python 3.9 and chose a newer interpreter itself; the checks ran with Python 3.13.

Everything the brain runs from sits under `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}`: the installed code in
`local/runtime`, the installed governor, mesh, workspace and tools in `local/framework-tree`, the
folders the brain fills as it runs in `local/brain-repo`, and the memories in `memory`. Only what
Claude Code itself reads stays in `~/.claude`.

## What you need

- git and a terminal (Terminal.app is enough).
- Python 3.11 or newer for the whole framework. The math brain declares `requires-python >= 3.11`.
  The `/usr/bin/python3` that ships with macOS is 3.9: the core brain installs and runs with it, but
  the math-brain checks fail on it (see "Check the install"). Install a newer Python from python.org or
  with Homebrew (`brew install python@3.13`) and use its absolute path everywhere below.
  Homebrew's Python is marked externally managed (PEP 668), so pip refuses the optional installs below,
  `--user` included; with it, add `--break-system-packages` to those pip lines (with `--user` they write
  only to your user site), or use the python.org build, which has no such mark.
  If you leave out `--python`, the installer looks for a 3.11 or newer interpreter itself (on PATH, in
  Homebrew, python.org, pyenv and uv locations), wires the hooks to it and prints which one it chose.
  It takes the newest it finds, so pass `--python` if you want a particular one. With
  `--merge-settings`, running the installer again with another interpreter moves the existing hook
  lines to it; it does not add a second copy.
- A math store, if you want the math hook to speak. The framework ships the math package, not a store.
  Point `MATHBRAIN_STORE` at that store's `brain.sqlite3` in the `env` object of
  `~/.claude/settings.json`. With `--merge-settings` the installer writes `MATHBRAIN_BUILD_SRC` there
  for you (the installed package, `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/mathbrain/src`), so the card
  command the math hook prints finds the package. A value already there is kept.
- Claude Code, if you want the hooks to run inside agent sessions.

## Get the checkout

```bash
cd ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/framework      # the framework folder of the brain repository
BRAIN_PY=/Library/Frameworks/Python.framework/Versions/3.13/bin/python3   # for example; use your own path
"$BRAIN_PY" --version
```

## Dry run, then apply

```bash
"$BRAIN_PY" bootstrap/install.py --project-dir "$HOME" --timezone "$(readlink /etc/localtime | sed 's#.*zoneinfo/##')" --python "$BRAIN_PY"
```

Without `--apply` this only prints the plan. Read the destinations. On the test run they were:

- `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming` (841 files), and beside it `brain_graph`, `fleet`
  and `mathbrain`, with the wake (`wake_brain.py`) and `brain_startup.md` in `local/runtime` itself;
- the slash commands in `~/.claude/commands`;
- `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/framework-tree/` for the governor, mesh, workspace and tools;
- `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo/` for the folders the brain fills as it runs;
- `~/CrashGuard`;
- the memory corpus at `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/memory`, seeded with the identity and method
  memories. Memories are written there by `brain.py remember`, whatever the project;
- `~/.claude/CLAUDE.md` for the agent instructions.

The installer also writes the project slug to `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/BRAIN_SLUG`.
It is Claude Code's name for the project's transcript folder, `~/.claude/projects/<slug>`: the project
path with every character other than a letter, digit or `-` turned into `-`. For
`/Users/<you>/research/my_project` it is `-Users-<you>-research-my-project`. The memories do not live
under that folder.

The installer does not register any launchd job or cron entry; nothing runs until an agent session
starts or you run a script yourself.

Back up `~/.claude` and `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local` before applying if you already have them:
applying copies files over what is there, it does not merge a customised install. Then:

```bash
"$BRAIN_PY" bootstrap/install.py --project-dir "$HOME" --timezone "$(readlink /etc/localtime | sed 's#.*zoneinfo/##')" --python "$BRAIN_PY" --apply
```

The test run installed 1,485 files. At the end it warns that the query-meaning lane is off: recall
then finds only memories that share a word with the question. To turn it on, either re-run the
install with `--fetch-models`, or:

```bash
"$BRAIN_PY" -m pip install --user onnxruntime tokenizers
"$BRAIN_PY" ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/fetch_bge_onnx.py        # the model, about 133 MB
```

## Build the reflex table

The reflex hook only reads `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/instincts.tsv`. The
installer compiles that table at the end of `--apply` and prints a `reflex table:` line; on the test
install it reported 17 starter reflexes (9 fire, 8 carry). If it prints `REFLEX TABLE NOT BUILT`
instead, or you installed with an older copy of the installer, build it by hand:

```bash
"$BRAIN_PY" ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/instincts.py
```

With a Python older than 3.11 the compiler also prints "TRIGGER COST: the check exited 1": the
trigger-cost check (`instinct_cost.py`) imports `re._constants`, which exists only from Python 3.11.
The table is still written; the check runs with 3.11 or newer. Your own reflexes go in
`~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/instincts_learned.json`, a JSON list that does not
exist on a fresh install. Run the compiler again after editing it; the table is a build output, so
edit the JSON, not the table.

## Wire the hooks into Claude Code

The installer writes `bootstrap/settings.hooks.generated.json`. On a Mac every command in it already
starts with the interpreter you passed (`--python`), with forward slashes and no PowerShell, so the
file can be merged as it is. Merge its `hooks` section into `~/.claude/settings.json`, keeping any
settings you already have, or re-run the installer with `--merge-settings`, which writes a dated
backup first, keeps the hooks already there and sets `autoMemoryDirectory` to the memory folder when
it is absent.

The dispatcher list the installer writes,
`~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/hook_dispatch_list.json` (84 entries on the test
install), is ready for a Mac as it stands: its commands use your interpreter and have no PowerShell
(the word appears only as a tool name in some matchers). Its two session-start wake entries call the
installed `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/wake_brain.py` by absolute path, with `--part 1` and
`--part 2`, so the wake does not depend on where the checkout is.

## Check the install

From the checkout:

```bash
nice -n 15 "$BRAIN_PY" scripts/smoke_framework.py
nice -n 15 "$BRAIN_PY" scripts/smoke_framework.py --installed "$HOME"
```

What the test run printed with Python 3.13:

| run | passed | failed |
|---|---|---|
| checkout | 24 of 24 | none |
| installed | 21 of 21 | the film brain is reported as not installed: it stays in the package as a standalone example |

With the system Python 3.9 the four math-brain checks (database initialises, claim accepted, claim
recalled, claim readable) fail as well: the math brain stops at `from enum import StrEnum`, which
Python added in 3.11. The film brain can be used from the checkout (`filmbrain/`, run
`python3 ingest/load_craft.py` there), which is why the checkout run passes its film checks.

To see what you have installed, layer by layer:

```bash
"$BRAIN_PY" tools/hook_census.py --families tools/hook_families.example.json
```

Its `--root` defaults to `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime` (where `dreaming/` is) and its
`--settings` to `~/.claude/settings.json`. On the test install, after the reflex table was built and
the hooks were merged into `settings.json`, it printed:

| layer | count |
|---|---|
| commands in `settings.json` | 12 |
| entries in `hook_dispatch_list.json` | 84 |
| hook program files | 98 |
| reflex rows (each with its own trigger) | 17 |
| motivation lines / compaction cards / paper-writing rules | 999 / 53 / 0 |
| rules in all | 1,069 |
| fire rows | 0 (nothing has run yet) |

The paper-writing family counts 0 here because its rule file is not part of the install.

## Further steps (not re-run in this test)

The files these steps use are all in the checkout or the install; the steps themselves were not
run on the test install.

**Wake hook.** The session-start wake runs the installed
`~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/wake_brain.py` (see "Wire the hooks" above). Run both parts
once by hand before opening a session:

```bash
"$BRAIN_PY" -s ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/wake_brain.py --part 1
"$BRAIN_PY" -s ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/wake_brain.py --part 2
```

A fresh install can warn that no dream or embedding audit has run yet; that is expected.

**Switching the dispatcher off.** The installer creates
`~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/HOOK_DISPATCH_ENABLED`. Renaming that file makes
every call through the dispatcher a silent no-op (hooks wired directly in `settings.json` still run).
Put it back once the wiring is fixed.

**Recall.** Once memories are in the memory folder, build the word and association indexes, then ask
a question whose answer you can check in a memory file:

```bash
D=~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming
nice -n 15 "$BRAIN_PY" -s "$D/bm25.py" build
nice -n 15 "$BRAIN_PY" -s "$D/build_spread_edges.py"
"$BRAIN_PY" -s "$D/brain.py" recall "a distinctive fact from one of your memories"
```

For meaning-based recall over the memories themselves, build the embeddings to a staging file,
publish it, and check coverage. The builder needs `sentence-transformers` in your interpreter:

```bash
"$BRAIN_PY" -m pip install --user sentence-transformers
D=~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming
BRAIN_MEMORY=~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/memory
nice -n 15 "$BRAIN_PY" "$D/build_memory_embeddings.py" "$BRAIN_MEMORY" --out "$D/memory_embeddings.next.npz"
"$BRAIN_PY" "$D/publish_memory_embeddings.py" --staged "$D/memory_embeddings.next.npz" --mem-dir "$BRAIN_MEMORY"
"$BRAIN_PY" "$D/embedding_coverage.py" --mem-dir "$BRAIN_MEMORY" --require-complete --write-status
```

These three run without `-s`: `-s` hides the user site, where `--user` put sentence-transformers, numpy
and onnxruntime.

Pass the memory folder explicitly; not every builder reads the same environment variable.

**A manual dream.** `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/run_dream.py --type nap` runs
one consolidation pass and changes derived brain state. When it rebuilds the agenda it also starts the
unattended REM session, a `claude -p --permission-mode dontAsk` run on your account that writes into
the memory folder; a `REM_OFF` file in the dreaming folder turns that off and keeps the mechanical
pass. It carries on past a failed step,
so read its log under `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/logs/` for `STEP FAILED`,
`STEP CAPPED` and `STEP SKIPPED` rather than trusting its exit code. A `STOP` file beside the runner
stops the next cycle, not the current one. The `dream.lock` file is always there; its presence does
not mean a dream is running.

**Film craft.** From `filmbrain/` in the checkout, `python3 ingest/load_craft.py` loads the craft
store and `python3 tools/verify_tools.py` lists which rendering tools this machine has.

**Tests.** `docs/EXERCISING.md` explains how to run the test suites against scratch state rather
than your live install.

**Two machines.** Before syncing a brain between machines, merge their ledgers (prompt shards, the
task checklist) as a union of rows. Copying one machine's files over the other's loses history.

## Optional pieces

- The compute governor can be observed once without installing anything:
  `"$BRAIN_PY" -s ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/framework-tree/governor/compute_governor_posix.py --once`.
  It reports load and does not kill or renice processes.
- Several agents on one Mac coordinate through the mesh: see `mesh/README.md` for hello, digest,
  claims and inbox.
- Before syncing a brain with a second machine, merge the ledgers rather than copying one machine's
  files over the other's.

## Running agents on it

Open Terminal, `cd` to the project folder you passed as `--project-dir`, and start Claude Code there.
The session-start hook hands the agent the brain;
`python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/brain.py recall "..."` asks it a question by
hand, and `brain.py remember` writes a memory into `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/memory`. A recurring task
in one session looks like:

```
/loop 10m check the open problems list, pick one, and record what you tried with brain.py remember
```
