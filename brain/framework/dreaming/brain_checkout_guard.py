# -*- coding: utf-8 -*-
"""Refuse a full checkout of the brain repo (an agent, 10 Oct 2026).

brain-repo is about 252,000 files and 13 GB at origin/main. A `git worktree add` or a `git clone` of it
checks the whole tree out onto C:. It happened five times (23 Jul, 25 Jul, 28 Sep, 2 Oct, 10 Oct): on 10 Oct 03:19 a
worktree add for a five-file push wrote 215,106 files into a scratch folder before it was stopped, with the reflex
brain_repo_worktree_is_13gb_use_temp_index_2026_09_28 firing on the command. A reflex asks; this refuses.

Refused (PreToolUse, Bash and PowerShell, run by hook_dispatch): `git worktree add` in the brain repo (the command cds
into it, names it with -C, or the session's cwd is inside it) and `git clone` of it, unless the command says
--no-checkout (a clone may also say --sparse or --filter=). Allowed: any other repo, worktree list/remove/prune, and
text that only mentions the words inside a heredoc or here-string.

    python -s brain_checkout_guard.py            (reads the hook JSON on stdin)
    python -s brain_checkout_guard.py --selftest  (controls both ways)
"""
import sys as _sys
if __name__ == "__main__" and any(_a in ("-h", "--help") for _a in _sys.argv[1:]):
    # Asking for help must not run the script's real work.
    print((__doc__ or "").strip() or "usage: python " + _sys.argv[0])
    raise SystemExit(0)
import json
import os
import re
import sys
import time

REPO = "brain-repo"
LOG = os.path.expanduser("~").replace("\\", "/") + "/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/brain_graph/logs/guard.log"
GIT = r"\bgit(?:\.exe)?\b(?:\s+-[Cc]\s+(?:\"[^\"]*\"|'[^']*'|\S+))*"
WORKTREE_ADD = re.compile(GIT + r"\s+worktree\s+add\b(?P<rest>[^\n;&|]*)")
CLONE = re.compile(GIT + r"\s+clone\b(?P<rest>[^\n;&|]*)")
# The brain clone is a partial clone (blob:none). A plain write-tree checks every blob the index names and lazily
# fetches each missing one: on 10 Nov 19:11 and 19:15 two ad-hoc pushes started 76,500-object fetches, each landing as
# one more promisor pack (8,066 packs, 28 GB; a dry-run push spent 14 s just loading the pack index). --missing-ok
# writes the same tree without the download (memory dream_push_merge_locally_first_partial_clone_missing_ok_2026_11_10).
WRITE_TREE = re.compile(GIT + r"\s+write-tree\b(?P<rest>[^\n;&|)]*)")
# The working tree of the brain clone holds other agents' uncommitted work (about 1,000 files at any hour). pull, stash,
# rebase and reset --hard move or reset it: an autostash that is never popped left the tree at HEAD on 19 Sep, 2 Oct and
# 12 Nov 18:37 (1,053 files, the checklist store and four brain sources among them), each time with the reflex
# a_tree_touching_git_command_in_the_shared_brain_repo firing on the command. Refused here (an agent, 12 Nov).
TREE_MOVE = re.compile(GIT + r"\s+(?:-c\s+\S+\s+)*(?P<verb>pull\b|stash\b(?!\s+(?:list|show)\b)|rebase\b(?!\s+--abort\b)"
                             r"|reset\s+(?:\S+\s+)*--hard\b|merge\b[^\n;&|]*--autostash)(?P<rest>[^\n;&|]*)")
CD = re.compile(r"(?:\bcd|\bSet-Location|\bPush-Location|\bsl|\bpushd)\s+(?:-(?:Path|LiteralPath)\s+)?(\"[^\"]*\"|'[^']*'|[^\s;&|]+)",
                re.I)
DASH_C = re.compile(r"\s-C\s+(\"[^\"]*\"|'[^']*'|\S+)")


def git_target(m, norm, cwd):
    """Where this one git command runs: its -C, else the last cd before it in the command, else the session cwd."""
    c = DASH_C.search(m.group(0))
    if c:
        return c.group(1)
    cds = CD.findall(norm[:m.start()])
    if cds:
        return cds[-1]
    return cwd.replace("\\", "/")


def command_part(cmd):
    """The command without heredoc and here-string bodies: text there is data, not a command."""
    for mark in ("<<", "@'", '@"'):
        i = cmd.find(mark)
        if i >= 0:
            cmd = cmd[:i]
    return cmd


def verdict(cmd, cwd=""):
    c = command_part(cmd)
    norm = c.replace("\\", "/")
    in_repo = REPO in norm or REPO in cwd.replace("\\", "/")
    for m in WORKTREE_ADD.finditer(norm):
        if in_repo and "--no-checkout" not in m.group(0):
            return True, "git worktree add"
    for m in CLONE.finditer(norm):
        rest = m.group("rest")
        if REPO in rest and not re.search(r"--no-checkout|--sparse|--filter=", rest):
            return True, "git clone"
    for m in WRITE_TREE.finditer(norm):
        if in_repo and "--missing-ok" not in m.group("rest"):
            return True, "git write-tree"
    for m in TREE_MOVE.finditer(norm):
        if REPO in git_target(m, norm, cwd):
            return True, "tree move: git " + m.group("verb").split()[0]
    return False, ""


def main():
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        return
    if data.get("tool_name") not in ("Bash", "PowerShell"):
        return
    cmd = str((data.get("tool_input") or {}).get("command") or "")
    deny, what = verdict(cmd, str(data.get("cwd") or ""))
    if not deny:
        return
    if what == "git write-tree":
        reason = ("REFUSED: plain git write-tree in the brain repo. It is a partial clone (blob:none), so write-tree "
                  "lazily downloads every blob the index names that is not local - 76,500 objects per call on 10 Nov, "
                  "each call one more pack, and every later push slows down. Use git write-tree --missing-ok (same tree, "
                  "no download) or git merge-tree --write-tree (memory "
                  "dream_push_merge_locally_first_partial_clone_missing_ok_2026_11_10).")
    elif what.startswith("tree move"):
        reason = ("REFUSED: %s in the brain repo. Its working tree is other agents' uncommitted work; pull, stash, rebase "
                  "and reset --hard move or reset it, and an autostash that is never popped (a timeout is enough) leaves "
                  "every tracked file at HEAD - 19 Sep, 2 Oct and 12 Nov 18:37 (1,053 files). Commit by explicit path "
                  "(git commit -m MSG -- PATHS) and push; if the push is rejected, build the commit on origin/main in a "
                  "temporary index: GIT_INDEX_FILE=scratch; git read-tree origin/main; h=$(git hash-object -w --path P "
                  "FILE); git update-index --add --cacheinfo 100644,$h,P; t=$(git write-tree --missing-ok); c=$(git "
                  "commit-tree $t -p origin/main -m MSG); git push origin $c:refs/heads/main. The tree is never touched "
                  "(memory checklist_reset_by_autostash_again_restored_from_stash_2026_11_12)." % what[11:])
    else:
        reason = None
    if reason is None:
        reason = ("REFUSED: %s of the brain repo checks out about 252,000 files (13 GB) onto C:. To push a few files, build "
              "the commit in a temporary index with no checkout: set GIT_INDEX_FILE to a scratch file; git read-tree "
              "origin/main; h=$(git hash-object -w --path P FILE); git update-index --add --cacheinfo 100644,$h,P; "
              "t=$(git write-tree --missing-ok); c=$(git commit-tree $t -p origin/main -m MSG); scan the range; git push origin "
              "$c:refs/heads/main (memory brain_repo_worktree_is_13gb_use_temp_index_2026_09_28). For a narrow checkout "
              "use --no-checkout, then git sparse-checkout set DIRS." % what)
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write("%s checkout refused (%s): %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"),
                                                         str(data.get("session_id"))[:8], cmd[:300].replace("\n", " ")))
    except Exception:
        pass
    sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                        "permissionDecisionReason": reason}}))


def selftest():
    W = "~/AppData/Local/Temp/claude/x/scratchpad/brain_push"
    refuse = [
        ('cd ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo && W="%s" && timeout 180 git fetch -q origin main && '
         'git worktree add -q --detach "$W" origin/main && cp a b' % W, ""),          # the 10 Oct 03:19 command
        ("git -C ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo worktree add C:/tmp/wt origin/main", ""),
        ("git worktree add ../wt origin/main", "~\\{{BRAIN_PARENT}}\\{{BRAIN_NAME}}\\local\\brain-repo"),
        ('git -C "~\\{{BRAIN_PARENT}}\\{{BRAIN_NAME}}\\local\\brain-repo" worktree add -f D:/wt HEAD', ""),
        ("git clone https://github.com/{{UPSTREAM_OWNER}}/brain-repo.git brain", ""),
        ("export GIT_INDEX_FILE=$(mktemp -u) && git read-tree $O && T=$(git write-tree) && git diff --stat $O $T",
         "~\\{{BRAIN_PARENT}}\\{{BRAIN_NAME}}\\local\\brain-repo"),                       # the 10 Nov 19:11 command
        ("git -C ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo write-tree", ""),
        ("cd ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo && git pull --autostash origin main && git push", ""),
        ("git pull --rebase", "~\\{{BRAIN_PARENT}}\\{{BRAIN_NAME}}\\local\\brain-repo"),
        ("git -C ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo rebase --autostash origin/main", ""),
        ("cd ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo; git stash; git pull; git stash pop", ""),
        ("git -C \"~\\{{BRAIN_PARENT}}\\{{BRAIN_NAME}}\\local\\brain-repo\" reset --hard origin/main", ""),
        ("Set-Location ~\\{{BRAIN_PARENT}}\\{{BRAIN_NAME}}\\local\\brain-repo; git -c pull.rebase=true pull", ""),
        ("git merge --autostash origin/main", "~\\{{BRAIN_PARENT}}\\{{BRAIN_NAME}}\\local\\brain-repo\\12_cognitive_architecture"),
    ]
    allow = [
        ("git -C ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo worktree add --no-checkout C:/tmp/wt origin/main", ""),
        ("git -C ~/math-brain-main worktree add C:/tmp/mb origin/main", ""),
        ("git worktree list", "~\\{{BRAIN_PARENT}}\\{{BRAIN_NAME}}\\local\\brain-repo"),
        ("git -C ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo worktree prune", ""),
        ("git clone --filter=blob:none --sparse https://github.com/{{UPSTREAM_OWNER}}/brain-repo.git b", ""),
        ("cat >> MISTAKES.md <<'EOF'\nran git worktree add of brain-repo\nEOF", ""),
        ("export GIT_INDEX_FILE=/c/tmp/idx && git -C ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo read-tree origin/main", ""),
        ("T=$(git write-tree --missing-ok) && git commit-tree $T -p HEAD -m x", "~\\{{BRAIN_PARENT}}\\{{BRAIN_NAME}}\\local\\brain-repo"),
        ("git -C ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo merge-tree --write-tree A B", ""),
        ("git -C ~/math-brain-main write-tree", ""),
        ("git -C ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo stash list", ""),
        ("git stash show -p stash@{0}", "~\\{{BRAIN_PARENT}}\\{{BRAIN_NAME}}\\local\\brain-repo"),
        ("git -C ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo rebase --abort", ""),
        ("cd ~/math-brain-main && git pull && cp a ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo/x", ""),
        ("git -C ~/vanilla-brain pull --ff-only", "~\\{{BRAIN_PARENT}}\\{{BRAIN_NAME}}\\local\\brain-repo"),
        ("git -C ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo commit -m 'pull request notes' -- a.md", ""),
        ("git -C ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo reset -q HEAD -- a.md", ""),
        ("git -C ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo push origin HEAD:main", ""),
        ("git -C ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo fetch origin main", ""),
        ("git -C ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/brain-repo log --oneline -3 --grep rebase", ""),
    ]
    ok = all(verdict(c, d)[0] for c, d in refuse) and not any(verdict(c, d)[0] for c, d in allow)
    for c, d in refuse:
        if not verdict(c, d)[0]:
            print("MISSED:", c[:100])
    for c, d in allow:
        if verdict(c, d)[0]:
            print("FALSE REFUSAL:", c[:100])
    print("selftest %s (%d refused, %d allowed)" % ("PASS" if ok else "FAIL", len(refuse), len(allow)))
    return 0 if ok else 1


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        sys.exit(selftest())
    try:
        main()
    except Exception:
        pass
