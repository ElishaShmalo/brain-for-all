"""test_dream_tree_replay.py - the dream's sync replay on throwaway git repos: a clean replay, a patch already
upstream skipped, a memory-mirror conflict settled from the live file, a generated view taking the local side, a
conflict whose working-tree copy equals the new base, an ordinary conflict kept at main's bytes with the local copy
carried, and a conflict it must decline (exit 3).

Since the 15 Nov 2026 copy (commit 7015b8179; the rules dated 10 Nov in dream_tree_replay.py) an ordinary path both sides
edited no longer declines: it keeps the new base's bytes and the local bytes go under CARRY_PREFIX (PUBLISHED and
CARRIED), a memory-mirror path with no memory folder given falls under the same rule, the generated-views prefix is the
module's GENERATED_PREFIX, and main() reads sys.argv. A conflict still declines when main's history of the path cannot
be read: a catch-up (DREAM_REPLAY_SINCE) onto an upstream that shares no merge base."""
if "-h" in __import__("sys").argv[1:] or "--help" in __import__("sys").argv[1:]:
    print((__doc__ or "").strip() or "usage: python %s" % __import__("os").path.basename(__file__))
    raise SystemExit(0)
import os
import shutil
import subprocess
import sys
import tempfile

import dream_tree_replay as R


def sh(repo, *args):
    p = subprocess.run(["git", "-C", repo] + list(args), capture_output=True, text=True)
    assert p.returncode == 0, (args, p.stderr)
    return p.stdout.strip()


def write(repo, path, text):
    f = os.path.join(repo, *path.split("/"))
    os.makedirs(os.path.dirname(f), exist_ok=True)
    with open(f, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def commit(repo, files, msg):
    for p, t in files.items():
        write(repo, p, t)
        sh(repo, "add", p)
    sh(repo, "commit", "-q", "-m", msg)
    return sh(repo, "rev-parse", "HEAD")


def show(repo, rev, path):
    return sh(repo, "show", "%s:%s" % (rev, path))


def make_repo():
    d = tempfile.mkdtemp(prefix="dtr_test_")
    sh(d, "init", "-q", "-b", "main")
    for k, v in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false"),
                 ("core.autocrlf", "false")):
        sh(d, "config", k, v)
    base = commit(d, {"memory/a.md": "a0\n", "brain/v.md": "v0\n", "f.txt": "f0\n"}, "base")
    return d, base


def upstream(d, base, files):
    """Make the 'advertised main': a commit on top of base, on a side branch, then return to the local branch."""
    sh(d, "checkout", "-q", "-b", "up", base)
    up = commit(d, files, "upstream")
    sh(d, "checkout", "-q", "main")
    return up


def run(d, up, memory_dir=None):
    head, why, resolved = R.replay(d, up, memory_dir, "memory/")
    return head, why, resolved


def test_clean_replay():
    d, base = make_repo()
    try:
        commit(d, {"g.txt": "g\n"}, "local")
        up = upstream(d, base, {"h.txt": "h\n"})
        head, why, _ = run(d, up)
        assert head and why == "ok", why
        assert sh(d, "rev-parse", head + "^") == up
        assert show(d, head, "g.txt") == "g" and show(d, head, "h.txt") == "h"
        assert sh(d, "log", "-1", "--format=%s", head) == "local"
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_patch_already_upstream_is_skipped():
    d, base = make_repo()
    try:
        commit(d, {"g.txt": "g\n"}, "local")
        up = upstream(d, base, {"g.txt": "g\n"})
        head, why, _ = run(d, up)
        assert head == up and R.replay.skipped == 1, (head, why)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_memory_mirror_conflict_takes_the_live_file():
    d, base = make_repo()
    live = tempfile.mkdtemp(prefix="dtr_mem_")
    try:
        commit(d, {"memory/a.md": "local\n"}, "local")
        up = upstream(d, base, {"memory/a.md": "upstream\n"})
        head, why, resolved = run(d, up)                  # no memory folder given: an ordinary path, carried
        assert head and resolved == ["carried:memory/a.md"], (why, resolved)
        with open(os.path.join(live, "a.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("live\n")
        head, why, resolved = run(d, up, live)
        assert head, why
        assert show(d, head, "memory/a.md") == "live" and resolved == ["memory/a.md"]
    finally:
        shutil.rmtree(d, ignore_errors=True)
        shutil.rmtree(live, ignore_errors=True)


def test_generated_view_takes_the_local_side():
    d, base = make_repo()
    try:
        v = R.GENERATED_PREFIX + "v.md"
        commit(d, {v: "v-local\n"}, "local")
        up = upstream(d, base, {v: "v-up\n"})
        head, why, resolved = run(d, up)
        assert head, why
        assert show(d, head, v) == "v-local" and resolved == ["generated:" + v]
    finally:
        shutil.rmtree(d, ignore_errors=True)


def main_rc(*args):
    old = sys.argv
    sys.argv = ["dream_tree_replay.py"] + list(args)
    try:
        return R.main()
    finally:
        sys.argv = old


def test_checkout_equal_to_base_takes_base_and_otherwise_carries():
    d, base = make_repo()
    try:
        local = commit(d, {"f.txt": "f-local\n"}, "local")
        up = upstream(d, base, {"f.txt": "f-up\n"})
        head, why, resolved = run(d, up)                  # working tree holds f-local: main's bytes, local carried
        assert head and why == "ok" and resolved == ["carried:f.txt"], (why, resolved)
        assert show(d, head, "f.txt") == "f-up"
        assert show(d, head, R.CARRY_PREFIX + local[:10] + "/f.txt") == "f-local"
        assert show(d, head, R.CARRY_PREFIX + "README.md").startswith("# sync_carried")
        write(d, "f.txt", "f-up\n")                       # the checkout already moved on to upstream's bytes
        head, why, resolved = run(d, up)
        assert head, why
        assert show(d, head, "f.txt") == "f-up" and resolved == ["checkout:f.txt"]
        assert sh(d, "rev-parse", head + "^{tree}") == sh(d, "rev-parse", up + "^{tree}")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_conflict_without_main_history_declines():
    d, base = make_repo()
    try:
        commit(d, {"f.txt": "f-local\n"}, "local")
        sh(d, "checkout", "-q", "--orphan", "up")         # an upstream with no merge base: main's history unreadable
        sh(d, "rm", "-rq", "--cached", ".")
        up = commit(d, {"f.txt": "f-up\n"}, "unrelated")
        sh(d, "checkout", "-q", "-f", "main")
        before = sh(d, "rev-parse", "HEAD")
        head, why, _ = run(d, up)                         # the whole local history replays, root commit first
        assert head is None and "not a plain single-parent commit" in why, why
        os.environ["DREAM_REPLAY_SINCE"] = base           # catch-up of the one local commit: it reaches the conflict
        try:
            head, why, _ = run(d, up)
            assert head is None and "conflicted on f.txt" in why, why
            assert main_rc(d, up) == 3
        finally:
            os.environ.pop("DREAM_REPLAY_SINCE", None)
        assert sh(d, "rev-parse", "HEAD") == before
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_merge_commit_declines_and_nothing_moves():
    d, base = make_repo()
    try:
        sh(d, "checkout", "-q", "-b", "side", base)
        commit(d, {"s.txt": "s\n"}, "side")
        sh(d, "checkout", "-q", "main")
        commit(d, {"g.txt": "g\n"}, "local")
        sh(d, "merge", "-q", "--no-edit", "side")
        before = sh(d, "rev-parse", "HEAD")
        head, why, _ = R.replay(d, base)
        assert head is None and "merge commit" in why
        assert sh(d, "rev-parse", "HEAD") == before
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
