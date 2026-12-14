#!/usr/bin/env python3
"""fetch_prompt_shards.py - bring the brain repo's monthly prompt shards up to origin/main before a union publish.

Run this command before shard_prompt_archive.py --union-existing. It fetches main and reads
the fetched revision directly, so narrow clones also see the latest archive. A tracked local
edit stays in place. The command stops if a new remote shard conflicts with an untracked or
ignored local file. Earlier shards may already have been refreshed.

Check the exit code before publishing, including after a dry run. Reconcile any conflicts
and rerun the refresh. This command never commits or pushes.

usage: python3 fetch_prompt_shards.py [--dry-run]
"""
import os
import stat
import tempfile
import subprocess
import sys

if any(a in ("-h", "--help") for a in sys.argv[1:]):
    print(__doc__)
    raise SystemExit(0)

REPO = os.path.realpath(os.path.expanduser("~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo"))
REL = "01_ai_consciousness/claude/memory/prompts/archive"
DRY = "--dry-run" in sys.argv[1:]


def git(*args, check=True):
    return subprocess.run(["git", "-C", REPO] + list(args), capture_output=True, text=True, check=check)


def fetch_latest():
    # Git diagnostics can contain private remote URLs. Emit a useful, bounded
    # reason even when a wrapper discards stderr or a process dies by signal.
    try:
        result = git("fetch", "-q", "origin", "main", check=False)
    except OSError as exc:
        reason = f"cannot start git in the configured repository ({type(exc).__name__}, errno {exc.errno})"
    else:
        if result.returncode == 0:
            return True
        code = result.returncode
        reason = f"signal {-code}" if code < 0 else f"exit {code}"
        error = (result.stderr or "").casefold()
        for marker, label in (
            ("not a git repository", "invalid repository"),
            ("cannot change to", "repository unavailable"),
            ("could not resolve host", "host lookup failed"),
            ("authentication failed", "authentication failed"),
            ("permission denied", "permission denied"),
            ("couldn't find remote ref", "remote branch missing"),
        ):
            if marker in error:
                reason += f", {label}"
                break
    print(f"git fetch origin main failed ({reason}). No prompt shards were updated.", file=sys.stderr)
    return False


def _state(path):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("expected a regular shard")
    return st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size, st.st_ctime_ns


def _install(local, content, before):
    directory = os.path.dirname(local)
    os.makedirs(directory, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(dir=directory, prefix=".shard-", delete=False)
    stage = tmp.name
    try:
        with tmp as stream:
            stream.write(content)
        if before is None:
            # This path was missing. A new local writer wins even after the check.
            os.link(stage, local)
        else:
            if _state(local) != before:
                raise ValueError("local shard changed")
            os.replace(stage, local)
            stage = None
    finally:
        if stage is not None:
            os.unlink(stage)


def _refresh():
    # Use the fetched commit even in a narrow clone where origin/main may be stale.
    revision = git("rev-parse", "--verify", "FETCH_HEAD^{commit}").stdout.strip()
    if len(revision) not in (40, 64) or any(c not in "0123456789abcdef" for c in revision):
        raise ValueError("missing revision")

    def paths(ref):
        listed = git("ls-tree", "-z", "--name-only", ref, "--", REL + "/").stdout
        return [p for p in listed.split("\0")
                if p.startswith(REL + "/PROMPTS_") and p.endswith(".jsonl")
                and "/" not in p[len(REL) + 1:] and "\\" not in p]

    remote = paths(revision)
    tracked = set(paths("HEAD"))
    updated, kept, same = [], [], 0
    for path in remote:
        local = os.path.join(REPO, path)
        before = _state(local)
        diff = git("diff", "--quiet", "HEAD", "--", path, check=False)
        if diff.returncode not in (0, 1):
            print(f"git diff could not check a prompt shard (exit {diff.returncode}). Refresh stopped.",
                  file=sys.stderr)
            return 1
        if diff.returncode == 1:
            kept.append(path)
            continue
        new = subprocess.run(["git", "-C", REPO, "show", revision + ":" + path],
                             capture_output=True, check=True).stdout
        if before is not None:
            with open(local, "rb") as stream:
                identical = stream.read() == new
            if _state(local) != before:
                raise ValueError("local shard changed")
            if identical:
                same += 1
                continue
            # git diff HEAD does not see untracked or ignored files.
            if path not in tracked:
                print("A new remote shard conflicts with a local file. Both copies were kept. "
                      "Reconcile them before publishing.", file=sys.stderr)
                return 1
        if not DRY:
            _install(local, new, before)
        updated.append(os.path.basename(path))
    print("prompt shards: %d on origin/main, %d already current, %s %d (%s), %d locally modified kept (%s)"
          % (len(remote), same, "would update" if DRY else "updated", len(updated), ", ".join(updated) or "-",
             len(kept), ", ".join(os.path.basename(k) for k in kept) or "-"))
    return 0


def main():
    # the same test run_dream.py makes before this step: a folder inside another repository (the brain's ignored
    # local/) is not a checkout, and git -C there would fetch and list the enclosing repository instead
    if not os.path.isdir(os.path.join(REPO, ".git")):
        print("not a git checkout; shards left as they are:", REPO)
        return 0
    if not fetch_latest():
        return 1
    try:
        return _refresh()
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        print(f"Shard refresh stopped ({type(exc).__name__}). Check local changes before publishing.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
