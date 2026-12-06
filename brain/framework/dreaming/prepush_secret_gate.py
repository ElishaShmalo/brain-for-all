"""Git pre-push gate: run scan_secrets.py on every range a push would publish, and refuse the push unless each scan
exits 0 (scan_secrets: 1 = possible secrets, 2 = the scan could not complete; both block). Installed as the
pre-push hook of a clone, it makes the rule "scan_secrets --range must print clean before the push" a property of
the push instead of the pusher's command line - pushed on a scanner error twice (MISTAKES 2026-09-17 00:34 and
2026-09-25 01:0x), both times from a chained command whose exit did not gate the push.

git calls the hook with the remote name and url as arguments and one line per ref on stdin:
    <local ref> <local oid> <remote ref> <remote oid>
The range is <remote oid>..<local oid>. A new remote ref (all-zero remote oid), or a remote oid this clone does not
have, scans from a base the remote advertises NOW: git ls-remote is read in the hook, and one rev-list --boundary of the
local commit against the advertised commits this clone has names the remote commits the new ones rest on; the one that
leaves the fewest commits to scan is the base. Since 4 Oct 2026: the merge-base search per advertised commit it
replaced started three git processes per ref, and a new branch on a remote with 776 refs waited 22 minutes; it remains
the fallback for any answer the batched search cannot read. Everything reachable from that base is already on the
remote, so every commit the new ref makes reachable is in the scan (it may scan more, never less). Until 28 Sep the base came from the local tracking refs, and a tracking ref left
ahead of the remote by a rewind (or behind it by a missed fetch) could leave a commit the push made reachable out of
the scan (account02/B06 r65, R24-B06-PREPUSH-NEW-REF-FALLBACK-CAN-NARROW-20260928). The push refuses when the remote
cannot be read or none of its advertised commits shares history with the pushed one. A deletion (all-zero local oid)
sends no content and is not scanned. Git's hook environment (GIT_DIR and friends) is removed before the scanner runs,
because the scanner refuses inherited repository overrides.

The gate reads the commit graph the way the scanner does and the remote will: no replace objects, no grafts, no shallow
file. Until 28 Sep 20:5x its merge-base honored refs/replace while the scanner disabled replacements, so a local
replacement that grafted an unrelated remote commit onto the pushed history certified one commit and published three
(account03/B19 r69, B19-R51-FRESH-BASE-REPLACE-REF-GRAPH-MISMATCH-20260928). Those three settings go only to the gate's
own git calls; the scanner sets them itself and refuses them inherited.

A new ref's base rests on some other ref of the remote (the witness), and that ref can move or be deleted while the scan
runs, which leaves commits the scan treated as already published newly reachable (account02/B06 r68,
R51-B06-NEWREF-WITNESS-DELETE-CUSTOMREF-20260928). After the scan the base is chosen again from what the remote advertises
then; a base the first range does not cover is scanned too, and after three moves the push is refused. What the hook
cannot close is the moment between its own exit and the remote's ref update: an update of an existing ref is guarded by
the old id git sends with it, a new ref by nothing but this re-check.
"""

import sys
if __name__ == "__main__" and any(arg in ("-h", "--help") for arg in sys.argv[1:]):
    print(__doc__ or "No command-line options.")
    raise SystemExit(0)

import os
import re
import subprocess
import sys

SCANNER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scan_secrets.py")
ZERO = re.compile(r"^0+$")
GIT_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
           "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT",
           "GIT_PREFIX", "GIT_QUARANTINE_PATH", "GIT_PUSH_OPTION_COUNT", "GIT_EXEC_PATH")
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def clean_env():
    env = dict(os.environ)
    for k in list(env):
        if k in GIT_ENV or k.startswith("GIT_CONFIG_KEY_") or k.startswith("GIT_CONFIG_VALUE_") or k.startswith("GIT_PUSH_OPTION_"):
            env.pop(k, None)
    return env


def graph_env(env):
    """The environment for the gate's own graph reads: the true object graph, as the scanner reads it."""
    g = dict(env)
    g["GIT_NO_REPLACE_OBJECTS"] = "1"
    g["GIT_GRAFT_FILE"] = os.devnull
    g["GIT_SHALLOW_FILE"] = os.path.join(os.devnull, "prepush-gate-disabled")
    return g


def git(args, env):
    p = subprocess.run(["git"] + args, capture_output=True, text=True, env=env, creationflags=NOWIN)
    return p.returncode, p.stdout.strip()


def scan(base, local_oid, env):
    # The scanner's own lines are captured and passed on: under CREATE_NO_WINDOW a child of the hook can lose its
    # inherited console, and a refused push then said only "exit 2" with no reason (12 Nov 2026).
    p = subprocess.run([sys.executable, SCANNER, "--range", "%s..%s" % (base, local_oid)], env=env,
                       capture_output=True, text=True, errors="replace", creationflags=NOWIN)
    for text in (p.stdout, p.stderr):
        if text and text.strip():
            print(text.rstrip(), file=sys.stderr)
    return p.returncode


def advertised(where, env):
    """Every object id the remote advertises now (git ls-remote), peeled tags included; None when it cannot be read.
    Local tracking refs are not used: a rewind or a missed fetch leaves them where the remote no longer is."""
    rc, out = git(["ls-remote", where], env)
    if rc != 0:
        return None
    oids = set()
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 2 and re.match(r"^[0-9a-f]{40}([0-9a-f]{24})?$", parts[0]):
            oids.add(parts[0])
    return sorted(oids)


def git_input(args, text, env):
    p = subprocess.run(["git"] + args, input=text, capture_output=True, text=True, env=env, creationflags=NOWIN)
    return p.returncode, p.stdout.strip()


_OIDLINE = re.compile(r"^-?[0-9a-f]{40}([0-9a-f]{24})?$")

# git's --no-lazy-fetch arrived in 2.45; an older git exits 129 on it, and every probe then failed, so a plain update of
# an existing branch was refused with a message about the remote. main() sets this to [] on such a git, and refuses a
# partial clone there, where a probe without the flag downloads history.
NO_LAZY = ["--no-lazy-fetch"]


def lazy_fetch_check(env):
    """'' when the gate's probes are safe on this git; else why the push must be refused."""
    global NO_LAZY
    if git(["--no-lazy-fetch", "version"], env)[0] == 0:
        return ""
    NO_LAZY = []
    rc, out = git(["config", "--get-regexp", r"^(extensions\.partialclone|remote\..*\.promisor)$"], env)
    if rc == 0 and out:
        return ("this git (%s) has no --no-lazy-fetch (git 2.45 or newer has it), and in a partial clone the gate's "
                "probes would download history; upgrade git" % git(["version"], env)[1])
    return ""


EMPTY_BASE_ENV = {"GIT_AUTHOR_NAME": "prepush-gate", "GIT_AUTHOR_EMAIL": "prepush-gate@localhost",
                  "GIT_COMMITTER_NAME": "prepush-gate", "GIT_COMMITTER_EMAIL": "prepush-gate@localhost",
                  "GIT_AUTHOR_DATE": "1970-01-01T00:00:00 +0000", "GIT_COMMITTER_DATE": "1970-01-01T00:00:00 +0000"}


def empty_base(env):
    """(base, why) for a remote that advertises nothing: a parentless commit of the empty tree, the same object on
    every run, so base..local_oid names every object of the pushed history (the scanner takes commit..commit only)."""
    e = dict(env, **EMPTY_BASE_ENV)
    rc, tree = git_input(["mktree"], "", e)
    if rc == 0 and _OIDLINE.match(tree):
        rc, oid = git_input(["commit-tree", "--no-gpg-sign", tree, "-m", "empty base for the pre-push secret scan"],
                            "", e)
        if rc == 0 and _OIDLINE.match(oid):
            return oid, ""
    return "", "the remote is empty and an empty base commit could not be made for the scan"


def fresh_base(local_oid, where, env):
    """(base, why): a commit every object of which is on the remote now, chosen so base..local_oid is smallest (ties by
    object id, so the order the remote lists its refs in cannot change it). An advertised commit this clone lacks is
    skipped, which can only widen the scan.

    A handful of git processes for the whole advertisement, not three per advertised id (4 Oct 2026: research-repo
    advertised 776 refs, so a new branch's push started about 2,300 processes and ran for hours inside a
    process-creation stall). cat-file --batch-check peels the advertised ids this clone has to commits; rev-list
    --boundary of local_oid against them lists the commits the remote lacks and, prefixed '-', the remote commits they
    rest on. Each id goes in as a ^id line on stdin, because git does not apply a command-line --not to --stdin input.
    Every boundary commit is reachable from an advertised id, so boundary..local_oid holds every commit the push makes
    reachable. Any unexpected answer falls back to the one-id-at-a-time search below."""
    adv = advertised(where, env)
    if adv is None:
        return "", "the remote's refs could not be read (git ls-remote failed)"
    if not adv:
        return empty_base(env)   # an empty remote (a new repository's first push): the whole history is new
    # --no-lazy-fetch on both: in a partial clone an advertised id this clone lacks was downloaded with its whole
    # history (12 Nov 2026: a push sat 40 min while the hook fetched a 452,792-object pack). A missing id is skipped.
    rc, out = git_input(NO_LAZY + ["cat-file", "--batch-check=%(objectname) %(objecttype)"],
                        "".join(oid + "^{commit}\n" for oid in adv), env)
    if rc == 0:
        commits = sorted({line.split()[0] for line in out.splitlines()
                          if line.endswith(" commit") and _OIDLINE.match(line.split()[0])})
        rc, out = git_input(NO_LAZY + ["rev-list", "--ignore-missing", "--boundary", local_oid, "--stdin"],
                            "".join("^" + oid + "\n" for oid in commits), env)
        lines = out.splitlines() if rc == 0 else []
        if rc == 0 and all(_OIDLINE.match(line) for line in lines):
            new = [line for line in lines if not line.startswith("-")]
            bounds = sorted({line[1:] for line in lines if line.startswith("-")})
            if not new:
                return local_oid, ""
            if not bounds:
                return "", "no commit the remote advertises now shares history with it"
            best = None
            for b in bounds:
                rc, n = git(["rev-list", "--count", "%s..%s" % (b, local_oid)], env)
                if rc != 0 or not n.isdigit():
                    best = None
                    break
                if best is None or (int(n), b) < best:
                    best = (int(n), b)
            if best is not None:
                return best[1], ""
    return _fresh_base_by_id(local_oid, adv, env)


def _fresh_base_by_id(local_oid, adv, env):
    """(base, why): a commit every object of which is on the remote now, chosen so base..local_oid is smallest (ties by
    object id, so the order the remote lists its refs in cannot change it). An advertised commit this clone lacks is
    skipped, which can only widen the scan."""
    best = None
    for oid in adv:
        # --no-lazy-fetch: a plain probe on a commit this partial clone lacks downloads its whole history (10 Nov 2026)
        if git(NO_LAZY + ["cat-file", "-e", oid + "^{commit}"], env)[0] != 0:
            continue
        rc, mb = git(["merge-base", local_oid, oid], env)
        if rc != 0 or not mb:
            continue
        rc, n = git(["rev-list", "--count", "%s..%s" % (mb, local_oid)], env)
        if rc != 0 or not n.isdigit():
            continue
        if best is None or (int(n), mb) < best:
            best = (int(n), mb)
    if best is None:
        return "", "no commit the remote advertises now shares history with it"
    return best[1], ""


def main():
    remote = sys.argv[1] if len(sys.argv) > 1 else "origin"
    where = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else remote
    env = clean_env()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    genv = graph_env(env)
    lines = [l.split() for l in sys.stdin.read().splitlines() if l.strip()]
    why = lazy_fetch_check(genv)
    if why:
        print("pre-push secret gate: %s - push refused" % why, file=sys.stderr)
        return 1
    for parts in lines:
        if len(parts) != 4:
            print("pre-push secret gate: an unreadable ref line - push refused", file=sys.stderr)
            return 1
        local_ref, local_oid, remote_ref, remote_oid = parts
        if ZERO.match(local_oid):
            continue
        base = remote_oid
        have = lambda oid: git(NO_LAZY + ["cat-file", "-e", oid + "^{commit}"], genv)[0] == 0
        if not ZERO.match(remote_oid) and not have(remote_oid):
            # The remote ref moved after this clone's last fetch. Fetch that one commit by a normal fetch (a minute on
            # a slow box) instead of searching the other branches' tips for a base: on 12 Nov 2026 that search picked
            # a base 14,074 commits back on research-repo and the scan timed out on every try.
            try:
                subprocess.run(["git", "fetch", "--no-tags", "--no-write-fetch-head", "--recurse-submodules=no", where,
                                remote_oid], capture_output=True, env=env, creationflags=NOWIN, timeout=600)
            except (OSError, subprocess.SubprocessError):
                pass   # the search below still runs; a failed fetch can only widen the scan
        from_witness = ZERO.match(remote_oid) or not have(remote_oid)
        if from_witness:
            base, why = fresh_base(local_oid, where, genv)
            if not base:
                print("pre-push secret gate: %s: %s - push refused; fetch, or scan it by hand (scan_secrets.py --range "
                      "<base>..<oid>) and push once it is clean" % (local_ref, why), file=sys.stderr)
                return 1
        if base == local_oid:
            continue
        rc = scan(base, local_oid, env)
        for _ in range(3 if from_witness else 0):
            if rc != 0:
                break
            again, why = fresh_base(local_oid, where, genv)
            if not again:
                print("pre-push secret gate: %s: after the scan, %s - push refused" % (local_ref, why), file=sys.stderr)
                return 1
            if again == base or git(["merge-base", "--is-ancestor", base, again], genv)[0] == 0:
                break   # the range from the base chosen now lies inside the one already scanned
            base = again
            rc = scan(base, local_oid, env) if base != local_oid else 0
        else:
            if from_witness and rc == 0:
                print("pre-push secret gate: %s: the remote's refs kept moving while the scan ran - push refused"
                      % local_ref, file=sys.stderr)
                return 1
        if rc != 0:
            print("pre-push secret gate: scan_secrets exit %d on %s - push refused (1 = possible secrets, 2 = the scan "
                  "could not complete; both block)" % (rc, local_ref), file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
