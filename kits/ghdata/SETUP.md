# Setting up the ghdata kit

These are the steps Claude walks through with the user when they run `python3 <brain folder>/brain.py kit setup ghdata`.
Every command here says `python3`; on Windows it is `python` (there `python3` may be another interpreter), in the
commands and in the permission rule.
One question at a time; the user logs in to GitHub themselves, in their own terminal, and Claude never sees, stores or
types a password or a token. Nothing goes to GitHub during the setup: no repository is created and nothing is
published.

The result is one file, `<brain folder>/local/agents_work/ghdata-agent/site.json`, made from
[site.example.json](site.example.json). Write it as you go, so an interrupted setup can resume, but leave a `<...>`
value in any field not yet answered: the kit stays not set up until every placeholder is gone.

## 1. The GitHub CLI and its login

The hooks ask GitHub through `gh`, and the tool takes its token from `gh auth token`.

- Is `gh` installed? `gh --version`. If not: on a Mac `brew install gh`; on Windows `winget install GitHub.cli`; other
  systems as cli.github.com says.
- Is it logged in? `gh auth status` names the account and the token's scopes. If not, the user runs `gh auth login`
  themselves (it opens a browser; the defaults are fine) and comes back.
- Publishing needs write access to the data repositories: the classic `repo` scope that `gh auth login` gives, or a
  fine-grained token with "Contents: read and write" on them. Fetching needs only read.

Never ask for the token, and never put one in a command, a file, the site file or a memory.

## 2. The account

Ask which GitHub account (or organisation) the data repositories will belong to. `gh api user --jq .login` prints the
logged-in account; when the install was given a GitHub account, offer that one. This is `account`.

- If some data should go to an organisation as well (a lab's, say), its name goes in `other_owners`. Publishing to
  any account not named in these two fields is refused, by the tool and by the audit hook.
- `public_ok` stays empty: every data repository must be private. Only the user adds to it, by hand, if they ever
  want one public.

## 3. The naming rule and the folders

The defaults suit most people; say what each means and keep them unless the user wants otherwise.

- `repo_name`: one data repository per project, `{project}-data`, where `{project}` is the code repository's folder
  name. The rule must keep `{project}`. Every repository that follows it is protected from release deletes and
  overwrites.
- `manifest_dir`: `data_manifest`, the folder inside each code repository where the manifests are committed.
- `stage_root`: where packed stages wait before a publish, outside any git repository (`~/ghdata_stage`).
- `big_data_dir` and `big_data_gb`: a folder for fetched data over that size (an external drive, say), or null to
  keep all data in each project's own data folder.
- `tasks_glob`: leave null. Change it only if a background publish is never checked at the next stop.

## 4. Check the site file

Run `python3 <brain folder>/tools/ghdata/ghdata.py site`: it prints what the kit understood (the account, the
repository a project `<project>` would use, the folders), or the one line saying what is still missing.

## 5. A dry pack

Show the tool working on something small, with nothing sent anywhere:

1. Make a scratch folder with a dataset in it, e.g. `<scratch>/data/demo/run1/` holding two or three small text
   files (or use a small real folder the user names).
2. `python3 <brain folder>/tools/ghdata/ghdata.py pack <scratch>/data demo --out <scratch>/stage`
   It prints the shards and their sizes; `<scratch>/stage/demo/manifest.json` lists them with their sha256.
3. When the hooks are wired, the content scan reports on the stage right after the pack. By hand:
   `python3 <brain folder>/brain-data/hooks/ghdata/ghdata_audit.py scan <scratch>/stage/demo`.
4. Remove the scratch folder.

Then run the kit's tests: `python3 <brain folder>/tools/ghdata/test_ghdata.py` (no network).

Do not publish as part of the setup, and do not create a data repository: the first one is made, with the user's yes,
when they first ask to put a project's data on GitHub (the skill says how).

## 6. Install, with the user's yes

Show what will change, then do it:

- copy the kit's files into the brain folder and the skill into `~/.claude/skills/ghdata/` (the `kit.json` file map),
  if the setup command has not already;
- add the hooks (the setup command wires them into the brain's hook list, after a dated copy; by hand, into
  `~/.claude/settings.json`):

  | Event | Matcher | Script (under `<brain folder>/brain-data/hooks/ghdata/`) |
  |---|---|---|
  | PreToolUse | Bash | `ghdata_audit.py` |
  | PostToolUse | Bash | `ghdata_log.py`, `ghdata_audit.py`, `ghdata_check.py`, `ghdata_offer.py` |
  | PostToolUseFailure | Bash | `ghdata_log.py`, `ghdata_check.py` |
  | Stop | (all) | `ghdata_log.py`, `ghdata_check.py`, `ghdata_offer.py` |

- optionally, an allow-list entry so agents can call the tool without a prompt each time
  (`Bash(python3 <brain folder>/tools/ghdata/ghdata.py:*)`). Say what it means: agents may then pack, fetch and
  publish without asking each time, with the audit hook still checking every publish. Without it, every call asks.

Finish by telling the user the off switches (README.md, Switches) and that `activity.jsonl` in the state folder logs
every call.
