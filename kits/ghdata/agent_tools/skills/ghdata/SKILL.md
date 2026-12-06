---
name: ghdata
description: Keep research data on GitHub with ghdata - pack a data folder into checksummed shards, publish them as a new release of the project's private data repository, commit the small manifest with the code, and fetch or verify the data anywhere from that manifest. Use when the user says "put this data on GitHub", "upload the data", "publish the dataset", "back up the data to github", "get the data from github", "fetch the data on this machine", or says yes to the offer made after a cluster fetch. Publishing only on the user's request. Needs the ghdata kit set up.
---

# Research data on GitHub with ghdata

One file, standard library only:

    python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/tools/ghdata/ghdata.py <verb> ...

On Windows the command is `python`, not `python3` (there `python3` may be another interpreter, and a permission
rule written for `python` does not match it). Below, `ghdata.py X` is short for that command with the verb X (write
it out in full in each call: the shell does not keep variables between calls).

The account the data repositories belong to, their naming rule, the manifest folder and the stage folder are in the
site file, `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/agents_work/ghdata-agent/site.json`. `ghdata.py site` prints them
without touching the network. Read it before publishing, and take every account and repository name from there, never
from memory. Below, `<account>/<project>-data` stands for what the site gives (`<project>` is the code repository's
folder name).

If the tool answers "the ghdata kit is not set up", stop and tell the user in one line: the kit needs its setup step
first (`python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain.py kit setup ghdata`, which walks through SETUP.md). Do not
write a site file yourself outside that step. Pack, publish and site refuse while the kit is not set up; fetch, verify
and status read only a manifest and run anywhere, from any copy of `ghdata.py`.

How the data is laid out:

- one private data repository per project, named by the site's rule, holding no git content, only releases;
- one release per dataset version, tagged `<dataset>-v<N>`; a published version is never changed, new data is a new tag;
- shards of about 1 GiB, each under GitHub's 2 GiB limit; a manifest `<dataset>.json` per dataset, committed in the
  code repository's manifest folder (the site's `manifest_dir`), lists every shard's URL, size and sha256.

Hooks follow every step (`~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/hooks/ghdata/`, state in
`~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/agents_work/ghdata-agent/`): every call is logged (`activity.jsonl`); `pack`
is followed by a content scan of the shards; `publish` is audited before it runs (an account the site names, a private
repository, not a version already published, a clean scan) and denied when any of these fails; when it finishes, what
is on GitHub is checked against the manifest file by file (size and sha256) and you are told whether the manifest
still needs committing. After a `cluster.py fetch` (the cluster kit) you are asked to offer the user, in one line, to
publish the data. Read the notes; a deny says what to do.

## Publish (only when the user asks)

Register the task, join the mesh, claim the project's manifest folder.

1. **Repository.** `gh api repos/<account>/<project>-data --jq .private` must say `true`. No repository yet: creating
   one is the user's call. Ask them in one line; on their yes,
   `gh repo create <account>/<project>-data --private --add-readme --description "Data for <project> (release assets)"`
   (an empty repository cannot hold a release: publish fails with HTTP 422).
2. **Version.** `gh release list -R <account>/<project>-data` shows the tags. A dataset already there gets the next
   `-v<N>`; never reuse a tag, never delete or replace a release.
3. **Pack** into a stage outside any repository (the site's `stage_root`, as `<stage_root>/<project>/`):
   `ghdata.py pack <data root> <dataset> --out <stage>`
   Only part of a folder (new runs beside old ones): add `--match <text>` (repeatable; a file is kept when its path
   below `<dataset>` contains one). Symbolic links are refused, so don't stage with links.
   The hook scans stages up to 1 GB and 100,000 files unpacked at once; a larger one gets the scan command
   (`python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/hooks/ghdata/ghdata_audit.py scan <stage>/<dataset>`): run
   it with `run_in_background`. Anything the scan says must not go up comes out of the data before packing again.
   What it calls possibly personal: tell the user if it is more than a path or a name in a log.
4. **Publish**, from the code repository's root:
   `ghdata.py publish <stage>/<dataset> --repo <account>/<project>-data --tag <dataset>-v<N> --manifest-dir <manifest_dir>`
   Over a few GB, send it to the background. An interrupted upload resumes when run again with the same tag (a file
   left half-uploaded is named by the audit, with the one delete it allows).
   One dataset per call, every path and name written out: a loop through `$variables` is denied because it cannot
   be audited, and a wrapper script that calls ghdata inside it is invisible to the hooks, so don't write one.
5. **Check and commit.** The hook's check must say every shard matches. Then commit `<manifest_dir>/<dataset>.json` by
   path with a short message, and push the code repository to its own remote.
6. **Report** in a few lines: the dataset, tag, shards, packed and raw size, the check result, the manifest commit.

The token comes from `gh auth token`; never put a token in a command, a file, a memory or the mesh.

## Fetch and verify (any machine with the code)

    ghdata.py fetch <manifest_dir>/<dataset>.json --dest data [--only <dir text>]
    ghdata.py verify <manifest_dir>/<dataset>.json --dest data
    ghdata.py status <manifest_dir> --dest data

Fetch checks every shard's sha256 before unpacking and skips what is already here. Run `verify` after it; data the
analysis reads goes in the project's data folder (ignored by git), or under the site's `big_data_dir/<project>/` when
it is over `big_data_gb` and the site names such a folder.

## By hand

- Check a published manifest against GitHub:
  `python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/hooks/ghdata/ghdata_check.py <manifest_dir>/<dataset>.json`
- Turn a hook off (the user's word): create `LOG_OFF`, `AUDIT_OFF`, `CHECK_OFF` or `OFFER_OFF` in
  `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/agents_work/ghdata-agent/`; on again: remove it. The tool itself has no
  off switch.
