# The ghdata kit

Keeps research data on GitHub: a data folder is packed into checksummed shards, the shards go up as the assets of a
release in a private repository that holds only data, and a small manifest committed with the code lists every
shard's URL, size and sha256. Anyone with the code and read access to the data repository can fetch the data, and the
fetch checks every byte. One file, Python's standard library only, so the same tool runs on a laptop and on a cluster
login node. Fetch, verify and status read only the manifest, so a copy of the tool taken into a project or onto a cluster runs
them with no setup. Pack and publish read this brain's site file and refuse without it.

It ships **not set up**. Until you run the setup step, pack, publish and site refuse with one line naming that step,
and its hooks say nothing. Set it up with Claude when you are ready:

    python <brain folder>/brain.py kit setup ghdata

Claude then walks you through [SETUP.md](SETUP.md): the GitHub CLI login, the account your data repositories belong
to, and a dry pack of a small folder. What it learns goes into one site file,
`<brain folder>/local/agents_work/ghdata-agent/site.json` ([site.example.json](site.example.json) lists every field
with what it means). No account name is written anywhere else.

## How the data is laid out

- **One data repository per project**, private, named by the site's rule (`{project}-data` by default). It holds a
  README and nothing in git; the data are the assets of its releases. Access to the data is access to that
  repository, separate from the code.
- **One release per dataset version**, tagged `<dataset>-v<N>`. A published release is never changed. New or
  regenerated data go out as a new version.
- **Shards.** A dataset (`data/<dataset>/...`) is packed into `.tar.gz` (or `.tar.xz`) shards of about 1 GiB packed,
  filled in sorted directory order; a directory can continue from one shard into the next, and the manifest records
  how many of its files each shard holds. Every shard stays under GitHub's 2 GiB asset limit.
- **Manifests** (`<dataset>.json`, in the code repository's `data_manifest/` or whatever the site names) list every
  shard with its URL, size, sha256 and the directories it holds. Because the manifest stores URLs, the shards can be
  moved to another host later by rewriting the URLs, with no change to the fetch.

## Commands

```bash
# on the machine that has the data
python3 ghdata.py pack    data my_dataset --out ~/ghdata_stage/my-project
python3 ghdata.py publish ~/ghdata_stage/my-project/my_dataset --repo <account>/my-project-data \
                          --tag my_dataset-v1 --manifest-dir data_manifest
git add data_manifest/my_dataset.json && git commit -m "Add my_dataset manifest"

# anywhere else with the kit set up, from a checkout of the code
python3 ghdata.py fetch  data_manifest/*.json --dest data            # all of it
python3 ghdata.py fetch  data_manifest/my_dataset.json --dest data --only L512/
python3 ghdata.py verify data_manifest/*.json --dest data
python3 ghdata.py status data_manifest --dest data
python3 ghdata.py site                                                # what the site file says, no network
```

`fetch` checks each shard's sha256 before unpacking, refuses archive members with absolute paths or `..`, and records
what it has unpacked in `data/.ghdata/`, so running it again downloads only what is missing. `verify` compares the
file count and total bytes of every directory with the manifest; it catches missing and truncated files, not an edit
that keeps the size.

A private repository needs a token: `GITHUB_TOKEN` or `GH_TOKEN`, or `gh auth token` when the GitHub CLI is
installed. Someone added to the data repository as a collaborator should run `gh auth login` or use a classic token
with the `repo` scope, because GitHub's docs list collaborator repositories as a gap of fine-grained tokens. The owner
can fetch with a fine-grained token that has "Contents: read" on the data repository; publishing needs "Contents: read
and write".

Exit codes: 0 ok, 1 error, 5 the kit is not set up.

## The guards

Kept from the original, with the account and the naming rule now read from the site file:

- **Before a publish** (the audit hook denies it when any of these fails): the repository is in the site's account
  (or its `other_owners`); it exists and is private (a public one only when it is in `public_ok`, the user's to
  write); the tag is not a version already published (a release whose files all match the stage by name and sha256
  is a resumed upload and goes ahead); the stage has a clean content scan (file names that hold keys or tokens, and
  text that looks like a token or a private key; what may be personal, such as an e-mail address or a home folder in
  a path, is shown, not denied). A publish that names its stage, repository or tag through a variable or a glob is
  denied, because it cannot be audited.
- **No deleting or clobbering**: `gh release delete`, `delete-asset`, `upload --clobber` and API DELETEs on any
  repository whose name follows the naming rule are denied. The one exception is a file that never finished uploading.
- **After a publish**: what is on GitHub is checked against the manifest file by file (state, size, sha256 where
  GitHub gives a digest, URL), anything extra in the release is named, the repository must still be private, and the
  session is told whether the manifest still needs committing.
- The tool itself also refuses to publish to an account the site does not name, so the first guard holds even with
  the audit hook off.

## Where it came from

The brain's maker wrote this tool and its hooks for their own research data and ran them for real work. This kit is
the same code made general. The account that owns the data repositories, the repository naming rule, the list of
repositories allowed public and the folders the skill names all come from the site file. In the original the owner
list was a file of its own that fell back to the maker's account when missing; here there is no fallback, and with no
account there is no publish. The offer after a cluster fetch follows the cluster kit's `cluster.py fetch`. The logic
and every guard are kept. Changes beyond that:

- every verb refuses while the kit is not set up, and every hook stays silent (the by-hand `scan` and `check`
  refuse with the setup line);
- `publish` checks the account in the tool as well as in the hook;
- a `site` verb prints the site file;
- the naming rule is a check (a note when a repository does not follow it) and the reach of the delete guard;
- the folder where background calls leave their output is a site field with a default per system.

## What is in it

| Path in the kit | What it is |
|---|---|
| `tools/ghdata/ghdata.py` | The tool: `pack`, `publish`, `fetch`, `verify`, `status`, `site`. |
| `tools/ghdata/test_ghdata.py` | The tests, against a fake site file, with no network (below). |
| `brain-data/hooks/ghdata/ghdata_audit.py` | PreToolUse (Bash): the publish audit and the delete guard. PostToolUse (Bash): the content scan after a pack. By hand: `ghdata_audit.py scan STAGE/DATASET`. |
| `brain-data/hooks/ghdata/ghdata_check.py` | PostToolUse, PostToolUseFailure (Bash) and Stop: the check after a publish, at once or, for a publish sent to the background, at the next stop. By hand: `ghdata_check.py MANIFEST.json`. |
| `brain-data/hooks/ghdata/ghdata_log.py` | PostToolUse, PostToolUseFailure (Bash) and Stop: every ghdata.py call in `activity.jsonl`, token-shaped arguments hidden. |
| `brain-data/hooks/ghdata/ghdata_offer.py` | PostToolUse (Bash) and Stop: after the cluster kit's `cluster.py fetch`, the session offers, in one line, to publish the data. An offer only. |
| `brain-data/hooks/ghdata/ghdata_common.py` | What the hooks share: the site (read through the tool), finding a ghdata.py call in a command, `gh api`. |
| `agent_tools/skills/ghdata/SKILL.md` | The skill: publish, fetch and verify, with every account value taken from the site file. |
| `kit.json` | What the setup step installs where, the hook wiring, the off switches. |
| `site.example.json` | Every site field, with a comment for each. |

The kit's folders mirror the brain folder: `brain-data/...` lands at the same path in the brain folder, the skill in
`~/.claude/skills/ghdata/`. There is no scheduled job.

## Switches

In the state folder, `<brain folder>/local/agents_work/ghdata-agent/`: `LOG_OFF`, `AUDIT_OFF`, `CHECK_OFF` and
`OFFER_OFF` turn off one hook each. The tool has no off switch; without the site file it does nothing. The audit is a
guardrail for agents, not security: it reads commands, and a wrapper script that calls ghdata.py inside it is
invisible to it.

## Tests

    python3 tools/ghdata/test_ghdata.py

No network and no GitHub login: the state folder is a temporary one, the GitHub CLI is pointed at a path that does
not exist, and what a guard decides from GitHub's answers is tested with those answers from a table. Covered: the
not-set-up gate of every verb and every hook (no site file, the example's placeholders, a broken or incomplete site);
pack, the manifest, fetch over `file://` URLs and verify on a small tree; the content scan; the audit's decisions on
sample publishes and `gh release` commands; the check against a manifest; the log, the offer and the off switches.
On a system that cannot make a symbolic link (Windows without the privilege), that one check is skipped with the
reason.

Not covered: a real upload or download (the tests never reach GitHub). On Windows the hooks cannot list processes
with `ps`, so a background publish is reported once its output shows an exit code, and the folder where Claude Code
keeps background output there is a guess (`tasks_glob` in the site file overrides it).
