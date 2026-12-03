# Adding a project

Adding a project takes three steps. None of them changes a pinned file or needs a new hash reference.

1. Make the repository and its private mirror: `git init -b main`, a `.gitignore` that lists `.claude/settings.local.json`, a README, a first commit, then `gh repo create {{GH_OWNER}}/<id> --private --source . --remote origin --push`.
2. Write the project's first memory record with `python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/brain.py remember <id_with_underscores>_<YYYY_MM_DD> --type project --desc "..."`.
3. Add a row to `projects.json` beside this file, with `id`, `roots`, `record` and `active`. Check it with `project_wake.py --cwd <folder>`, which should print the record. Commit BD by path.

Two things are not pinned:

- The day driver (`day/day_cutover.v3.sh`) and part A v11 no longer pin `projects.json`. Part A only checks that the file parses.
- The recheck's hash reference skips a repository's `.git/info/exclude` when it holds only comments. That is git's stock file, so a new repository under `~/research` makes no difference to the recheck. Both changes were made 2026-11-25 (T-20261125-009).

## The brain search tools: allowed everywhere, unless a project opts out

`~/.claude/settings.json` lets every session run `brain.py recall`, `brain.py node` and `math_recall.py` without asking.

To make a project ask first, copy `no_brain_search.settings.local.json` from this folder to `<project>/.claude/settings.local.json`. If that file already exists, merge the file's `ask` list into it. Claude Code checks `ask` rules from every settings file before `allow` rules, so the project's `ask` wins over the global `allow`.

Keep that file out of git. `.claude/settings.local.json` belongs in the project's `.gitignore`.
