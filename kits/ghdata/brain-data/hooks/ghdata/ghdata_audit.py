"""ghdata_audit.py - PreToolUse and PostToolUse (Bash): nothing goes up to GitHub with ghdata.py before it is audited.

Before `ghdata.py publish` (denied when any of these fails):
  owner      the data repository belongs to the user's account (the site file's account, or one of its
             other_owners)
  private    the repository exists and is private (a public one only when its name is in the site's public_ok,
             which is the user's to write); when GitHub cannot be asked, a warning instead
  version    the tag is not a version already published: an existing release whose files all match this stage by
             name and sha256 is a resumed upload and goes ahead; anything else needs a new tag
  contents   the stage has a clean content scan: file names that hold keys or tokens, and text that looks like a
             token or a private key, in every shard. What may be personal (an e-mail address, a home folder in a
             path, the word password) is shown, not denied. A stage with no scan is denied until it is scanned.
Also denied: `gh release delete`, `delete-asset`, `edit`, `upload --clobber`, and API DELETE, PATCH and PUT calls on its
releases or tags, on a repository whose name follows the site's naming rule (repo_name, e.g. {project}-data), in
any account: a published version is never changed; also when run inside its clone with no -R, or wrapped (sudo,
`bash -c`, `X=$(gh ...)`). A gh line in a quoted string or a here-document's text is not a call. A script run by
name (`bash publish.sh`) is not looked into.

After `ghdata.py pack` finishes: the new stage is scanned at once when it holds at most 1 GB and 100,000 files
unpacked; a larger one gets the command to scan it in the background (the scan's cost is mostly per file: about two
minutes for a million small files).

    python3 ghdata_audit.py scan STAGE/DATASET       scan a stage by hand (reads every shard)

Silent while the kit is not set up (no site file, or one with a placeholder); `scan` by hand then refuses with the
setup line. <state> is <brain folder>/local/agents_work/ghdata-agent.
Off: touch <state>/AUDIT_OFF. Fails open on an error of its own.
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tarfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PY = "python" if os.name == "nt" else "python3"    # the command a printed line names (Windows has no python3)
STATE = os.environ.get("GHDATA_STATE") or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))),
                                                       "local", "agents_work", "ghdata-agent")
SCANS = os.path.join(STATE, "scans.jsonl")
AUTO_SCAN_BYTES = int(os.environ.get("GHDATA_AUTO_SCAN_BYTES") or 1e9)      # unpacked
AUTO_SCAN_FILES = int(os.environ.get("GHDATA_AUTO_SCAN_FILES") or 100_000)
HEAD = 256 * 1024
UNPLAIN = re.compile(r"[$`*?\[]")
G = None

BLOCK_NAME = re.compile(
    r"^(\.env(\..+)?|id_(rsa|dsa|ecdsa|ed25519)|.+\.(pem|key|p12|pfx|kdbx|keychain|ovpn)|\.netrc|\.pgpass|"
    r"\.git-credentials|credentials(\.json)?|kaggle\.json|secrets?(\.(json|ya?ml|txt|env))?|.*token.*\.(txt|json))$",
    re.I)
BLOCK_DIR = {".ssh", ".git", ".aws", ".gnupg", ".docker", ".kube", ".kaggle"}
BLOCK_TEXT = [
    ("a GitHub token", re.compile(rb"gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,}")),
    ("a private key", re.compile(rb"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----")),
    # bounded on both sides so a run inside a base64 blob is not taken for a key (a real false hit once)
    ("an AWS key", re.compile(rb"(?<![A-Za-z0-9+/])AKIA[0-9A-Z]{16}(?![A-Za-z0-9+/=])")),
    ("an API key (sk-)", re.compile(rb"\bsk-(?:ant-)?[A-Za-z0-9_-]{32,}")),
    ("a Slack token", re.compile(rb"xox[abprs]-[A-Za-z0-9-]{10,}")),
    ("a Google API key", re.compile(rb"(?<![A-Za-z0-9+/_-])AIza[0-9A-Za-z_-]{35}(?![A-Za-z0-9+/=_-])")),
    ("a Kaggle key", re.compile(rb'"key"\s*:\s*"[0-9a-f]{32}"')),
]
WARN_TEXT = [
    ("an e-mail address", re.compile(rb"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")),
    ("a home folder in a path", re.compile(rb"/(?:Users|home|cache/home|scratch|projects)/[a-z][\w.-]{1,30}/")),
    ("the word password", re.compile(rb"(?i)passw(?:or)?d\s*[:=]")),
]


def load_common():
    global G
    sys.path.insert(0, HERE)
    import ghdata_common
    G = ghdata_common
    return G.site() is not None


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


# ----------------------------------------------------------------------------- the content scan

def scan(stage):
    """Read every shard of a packed stage; record what was found by kind and member name (never the text itself)."""
    stage = os.path.abspath(stage)
    m = json.load(open(os.path.join(stage, "manifest.json")))
    block, warn = [], []
    files = text = headonly = binary = 0
    t0 = time.time()
    for s in m["shards"]:
        mode = {"gz": "r|gz", "xz": "r|xz"}[s["codec"]]
        with tarfile.open(os.path.join(stage, s["name"]), mode) as tar:
            for mem in tar:
                parts = mem.name.split("/")
                if BLOCK_NAME.match(parts[-1]) or BLOCK_DIR & set(parts[:-1]) or BLOCK_DIR & {parts[-1]}:
                    block.append(["a file name that holds keys or tokens", mem.name])
                if not mem.isfile():
                    continue
                files += 1
                f = tar.extractfile(mem)
                head = f.read(HEAD) if f else b""
                if b"\0" in head[:8192]:
                    binary += 1
                    continue
                text += 1
                if mem.size > HEAD:
                    headonly += 1
                for kind, rx in BLOCK_TEXT:
                    if rx.search(head):
                        block.append([kind, mem.name])
                for kind, rx in WARN_TEXT:
                    if rx.search(head):
                        warn.append([kind, mem.name])
    rec = {"ts": now(), "stage": stage, "dataset": m["dataset"], "shards": {s["name"]: s["sha256"] for s in m["shards"]},
           "files": files, "text": text, "text_head_only": headonly, "binary": binary, "block": block, "warn": warn,
           "seconds": round(time.time() - t0, 1)}
    os.makedirs(STATE, exist_ok=True)
    with open(SCANS, "a") as fh:
        fh.write(json.dumps(rec) + "\n")
    return rec


def scope(rec):
    return (f"scanned {rec['files']} files: every name, and the first 256 KB of {rec['text']} text files "
            f"({rec['text_head_only']} of them longer than that); {rec['binary']} binary files by name only")


def summary(rec):
    out = [f"content scan of {rec['dataset']}: {scope(rec)}."]
    if rec["block"]:
        out.append(f"found {len(rec['block'])} thing(s) that must not go up: " + grouped(rec["block"]))
    if rec["warn"]:
        out.append(f"may be personal ({len(rec['warn'])}): " + grouped(rec["warn"]) +
                   ". A path or a name in a log is usually fine in the user's private repository; anything more, ask "
                   "them before publishing.")
    if not rec["block"] and not rec["warn"]:
        out.append("nothing found by those patterns (a pattern scan, not a proof that nothing private is there).")
    return out


def grouped(items, per=3):
    by = {}
    for kind, name in items:
        by.setdefault(kind, []).append(name)
    return "; ".join(f"{k} in {', '.join(v[:per])}" + (f" and {len(v) - per} more" if len(v) > per else "")
                     for k, v in by.items())


def last_scan(stage, shards):
    for rec in reversed(G.jsonl(SCANS)):
        if rec.get("stage") == stage and rec.get("shards") == shards:
            return rec
    return None


# ----------------------------------------------------------------------------- before publish

def owners():
    """The accounts data may go to: only what the site file names (there is no default account)."""
    return set(G.tool().owners(G.site()))


def public_ok():
    return {str(r) for r in G.site().get("public_ok") or []}


def before_publish(args, cwd):
    deny, notes = [], []
    repo, tag, mdir = G.opt(args, "--repo"), G.opt(args, "--tag"), G.opt(args, "--manifest-dir")
    pos = G.positional(args)
    if not (repo and tag and pos):
        return deny, notes                     # ghdata.py itself refuses a call missing these
    if any(UNPLAIN.search(x) for x in (pos[0], repo, tag, mdir or "")):
        deny.append("this publish names its stage, repository or tag through a variable, a glob or a command "
                    "substitution, so it cannot be audited before it runs. Publish one dataset per call with every "
                    "path and name written out.")
        return deny, notes
    stage = G.resolve(pos[0], cwd)
    try:
        m = json.load(open(os.path.join(stage, "manifest.json")))
    except (OSError, ValueError):
        deny.append(f"no packed stage at {stage} (no manifest.json), so nothing can be audited. Give the stage's "
                    f"path written out, from the folder the call runs in.")
        return deny, notes
    shards = {s["name"]: s for s in m["shards"]}

    owner = repo.split("/")[0]
    if owner not in owners():
        deny.append(f"{repo} is not in the user's account ({', '.join(sorted(owners()))}, from the site file). "
                    f"Data goes only to the user's own repositories.")
        return deny, notes

    st, info = G.gh_api(f"repos/{repo}")
    if st == "missing":
        deny.append(f"there is no repository {repo}, or this login cannot see it. Creating one is the user's call: "
                    f"ask them, and if they agree create it private (`gh repo create {repo} --private --add-readme`).")
        return deny, notes
    if st == "unknown":
        notes.append(f"could not ask GitHub whether {repo} is private (offline, or `gh` not logged in); check it "
                     f"before the upload goes far.")
    elif not info.get("private"):
        if repo in public_ok():
            notes.append(f"{repo} is public; the user allowed that (public_ok in the site file).")
        else:
            deny.append(f"{repo} is public. Research data goes to private repositories; a public one only when "
                        f"the user says so (they add it to public_ok in {os.path.join(STATE, 'site.json')}).")

    st, rel = G.gh_api(f"repos/{repo}/releases/tags/{tag}")
    if st == "ok" and rel:
        have = G.release_assets(repo, rel["id"])
        if have is None:
            notes.append(f"release {tag} exists and its files could not be listed; it may be a published version.")
        else:
            broken = sorted(n for n, x in have.items() if n in shards and x.get("state") != "uploaded")
            bad = [n for n, x in have.items() if n not in shards or (n not in broken and not same(x, shards[n]))]
            if broken and not bad:
                deny.append(f"{tag} holds {len(broken)} half-uploaded file(s) from an interrupted upload "
                            f"({', '.join(broken[:3])}); ghdata cannot resume past them. Remove each with "
                            f"`gh release delete-asset {tag} <name> -R {repo} -y` (allowed for a file that never "
                            f"finished uploading), then publish again.")
            elif bad:
                nxt = next_tag(tag)
                deny.append(f"{tag} is already a published version in {repo} ({len(have)} file(s)"
                            + (f", {len(bad)} not from this stage" if bad else "") + "). A published version is "
                            f"never changed: publish under a new tag" + (f", e.g. {nxt}" if nxt else "") + ".")
            else:
                notes.append(f"{tag} exists with {len(have)} of {len(shards)} shard(s) already up and matching "
                             f"by sha256: a resumed upload.")
    elif st == "unknown":
        notes.append(f"could not ask GitHub whether {tag} is already published.")

    if not G.tool().data_repo_re(G.site()).fullmatch(repo.split("/", 1)[-1]):
        notes.append(f"the site's naming rule for data repositories is {G.site()['repo_name']}; "
                     f"{repo.split('/', 1)[-1]} does not follow it.")
    if not re.fullmatch(re.escape(m["dataset"]) + r"-v\d+", tag):
        notes.append(f"the tag naming is <dataset>-v<N>; this would be {m['dataset']}-v1 or the next number, "
                     f"not {tag}.")
    if mdir:
        mf = os.path.join(G.resolve(mdir, cwd), m["dataset"] + ".json")
        try:
            old = json.load(open(mf))
            if old.get("tag") and old.get("tag") != tag:
                notes.append(f"this replaces {mf} (now {old.get('tag')}); that version stays on GitHub.")
        except (OSError, ValueError):
            pass

    rec = last_scan(stage, {n: s["sha256"] for n, s in shards.items()})
    if rec is None:
        deny.append(f"{stage} has no content scan. Run `{PY} {os.path.join(HERE, 'ghdata_audit.py')} scan "
                    f"{stage}` (it reads every shard; send it to the background when the stage is large), "
                    f"then publish.")
    elif rec["block"]:
        deny.append(f"the content scan found {len(rec['block'])} thing(s) that must not go up: "
                    f"{grouped(rec['block'])}. Take them out of the data, pack again, scan, then publish.")
    else:
        notes += summary(rec)
    return deny, notes


def same(asset, shard):
    dig = asset.get("digest")
    if dig:
        return dig == "sha256:" + shard["sha256"] and asset.get("state") == "uploaded"
    return asset.get("size") == shard["bytes"] and asset.get("state") == "uploaded"


def next_tag(tag):
    m = re.fullmatch(r"(.*-v)(\d+)", tag)
    return f"{m.group(1)}{int(m.group(2)) + 1}" if m else None


def gh_repo(toks):
    return G.opt(toks, "-R") or G.opt(toks, "--repo")


def api_method(toks):
    """The HTTP method of a `gh api` call: -X M, -XM, --method M, --method=M, any case; GET when none is given."""
    for k, t in enumerate(toks):
        m = re.match(r"^(?:-X|--method)(?:=)?(.*)$", t)
        if m:
            return (m.group(1) or (toks[k + 1] if k + 1 < len(toks) else "")).upper()
    return "GET"


def repo_here(cwd):
    """Where a gh call without -R takes its repository from: the folder and its git remotes."""
    try:
        r = subprocess.run(["git", "-C", cwd, "remote", "-v"], capture_output=True, text=True, timeout=5)
        return cwd + " " + r.stdout
    except Exception:
        return cwd


def before_gh(cmd, cwd=None):
    """A `gh` call that would change or delete a release of a *-data repository: the reason to deny it, or None.
    Deleting a file that never finished uploading is allowed: it is what an interrupted upload leaves behind."""
    for toks, ecwd in G.gh_calls(cmd, cwd):
        words = [t for t in toks[1:] if not t.startswith("-")]
        sub = words[:2]
        api_change = (sub[:1] == ["api"] and api_method(toks) in ("DELETE", "PATCH", "PUT")
                      and any(re.search(r"releases|git/refs/tags", t) for t in toks))
        mutate = sub in (["release", "delete"], ["release", "delete-asset"], ["release", "edit"]) or api_change or (
            sub == ["release", "upload"] and "--clobber" in toks)
        if not mutate:
            continue
        data_re = G.tool().data_repo_re(G.site())   # the site's naming rule for data repositories
        target = gh_repo(toks) or " ".join(toks)
        if not gh_repo(toks) and not data_re.search(target):
            target += " " + repo_here(ecwd)          # run inside a clone: gh takes the repository from there
        if not data_re.search(target):
            continue
        if sub == ["release", "delete-asset"] and len(words) >= 4 and gh_repo(toks):
            tag, name, repo = words[2], words[3], gh_repo(toks)
            st, rel = G.gh_api(f"repos/{repo}/releases/tags/{tag}")
            have = G.release_assets(repo, rel["id"]) if st == "ok" and rel else None
            if have and name in have and have[name].get("state") != "uploaded":
                continue
        return ("A published data version is never changed or deleted: publish a new tag with ghdata.py instead. "
                "(A file that never finished uploading may be deleted: `gh release delete-asset TAG NAME -R REPO`.) "
                "If the user asked in their own words to delete this, they can run it themselves (`! <command>`).")
    return None


# ----------------------------------------------------------------------------- after pack

def after_pack(args, cwd, text):
    if not G.DONE["pack"].search(text):
        return []
    pos = G.positional(args)
    out = G.opt(args, "--out")
    if len(pos) < 2 or not out:
        return []
    stage = os.path.join(G.resolve(out, cwd), pos[1])
    try:
        m = json.load(open(os.path.join(stage, "manifest.json")))
    except (OSError, ValueError):
        return []
    if m.get("raw_bytes", 0) > AUTO_SCAN_BYTES or m.get("files", 0) > AUTO_SCAN_FILES:
        return [f"{m['dataset']} holds {m['files']} files, {m['raw_bytes'] / 1e9:.1f} GB unpacked: too large to scan "
                f"here. Before publishing, run "
                f"`{PY} {os.path.join(HERE, 'ghdata_audit.py')} scan {stage}` with run_in_background."]
    return summary(scan(stage))


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "scan":
        if not load_common():
            print(f"the ghdata kit is not set up: run `{G.SETUP}`")
            sys.exit(5)
        for line in summary(scan(sys.argv[2])):
            print(line)
        return
    if os.path.exists(os.path.join(STATE, "AUDIT_OFF")):
        return
    try:
        d = json.load(sys.stdin)
        if d.get("tool_name") != "Bash":
            return
        cmd = str((d.get("tool_input") or {}).get("command") or "")
        if "ghdata.py" not in cmd and not re.search(r"\bgh\b", cmd):
            return
        if not load_common():
            return
        cwd = str(d.get("cwd") or os.getcwd())
        event = G.event_of(d)
        deny, notes = [], []
        if event == "PreToolUse":
            r = before_gh(cmd, cwd)
            if r:
                deny.append(r)
            for verb, args, ecwd in G.calls(cmd, cwd):
                if verb == "publish":
                    dn, nt = before_publish(args, ecwd)
                    deny += dn
                    notes += nt
            if deny:
                sys.stdout.write(json.dumps({"hookSpecificOutput": {
                    "hookEventName": "PreToolUse", "permissionDecision": "deny",
                    "permissionDecisionReason": "[ghdata audit] " + " ".join(deny) +
                    (" (Also: " + " ".join(notes) + ")" if notes else "")}}))
                return
        elif not G.background_task(d):
            for verb, args, ecwd in G.calls(cmd, cwd):
                if verb == "pack":
                    notes += after_pack(args, ecwd, G.response_text(d))
        if notes:
            sys.stdout.write(G.context(event, notes))
    except Exception:
        return


if __name__ == "__main__":
    main()
