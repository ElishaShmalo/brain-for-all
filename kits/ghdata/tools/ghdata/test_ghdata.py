"""Tests for ghdata.py and its hooks, against a fake site file, with no network.

    python3 test_ghdata.py

Every test runs in a temporary state folder (GHDATA_STATE), with the GitHub CLI pointed at a path that does not exist
(GHDATA_GH) and the token variables removed, so nothing can reach GitHub. What a guard decides from GitHub's answers
(a private or public repository, a tag already published, a half-uploaded file) is tested in this process with the
`gh api` call replaced by a table. Covered: the not-set-up gate of the tool and of every hook; pack, the manifest,
fetch over file:// URLs and verify, on a tiny tree (the source's round trip); the content scan; the audit's decisions
before a publish and on `gh release` commands; the post-publish check against the manifest; the log and the offer.
"""
import filecmp
import hashlib
import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

sys.dont_write_bytecode = True
TOOLS = os.path.dirname(os.path.abspath(__file__))
UP = os.path.dirname(os.path.dirname(TOOLS))                       # the kit folder, or the brain folder once installed
HOOKS = os.path.join(UP, "brain-data", "hooks", "ghdata")
TOOL = os.path.join(TOOLS, "ghdata.py")
PASS, FAIL, SKIP = [], [], []
TOKEN_VARS = ("GITHUB_TOKEN", "GH_TOKEN")


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append(name)
    if not ok:
        print(f"FAIL {name}: {str(detail)[:300]}")


def skip(name, why):
    SKIP.append(name)
    print(f"skip {name}: {why}")


def example_site():
    """site.example.json: beside the kit's folders in the repository, beside the site file once installed."""
    for p in (os.path.join(UP, "site.example.json"),
              os.path.join(UP, "local", "agents_work", "ghdata-agent", "site.example.json")):
        if os.path.isfile(p):
            return p
    return None


def fake_site(**over):
    s = {"account": "example-owner", "other_owners": ["example-lab"], "repo_name": "{project}-data", "public_ok": [],
         "manifest_dir": "data_manifest", "stage_root": "~/ghdata_stage", "big_data_dir": None, "big_data_gb": 1,
         "tasks_glob": None}
    s.update(over)
    return s


def write_site(state, s):
    os.makedirs(state, exist_ok=True)
    with open(os.path.join(state, "site.json"), "w", encoding="utf-8") as f:
        json.dump(s, f)


def env_for(state):
    e = {k: v for k, v in os.environ.items() if k not in TOKEN_VARS}
    e.update(GHDATA_STATE=state, GHDATA_GH=os.path.join(state, "no-such-gh"), GHDATA_PS_OUTPUT="",
             PYTHONDONTWRITEBYTECODE="1")
    return e


def run(argv, state, stdin=None, cwd=None):
    r = subprocess.run([sys.executable, "-s"] + argv, input=stdin, capture_output=True, text=True,
                       env=env_for(state), cwd=cwd, timeout=120)
    return r.returncode, r.stdout, r.stderr


def hook(name, payload, state):
    return run([os.path.join(HOOKS, name)], state, stdin=json.dumps(payload))


def bash(cmd, event="PreToolUse", response=None, cwd=None, session="s1"):
    d = {"hook_event_name": event, "tool_name": "Bash", "tool_input": {"command": cmd}, "session_id": session,
         "cwd": cwd or os.getcwd()}
    if response is not None:
        d["tool_response"] = {"stdout": response, "stderr": ""}
    return d


def tool_main(argv):
    """ghdata.main in this process: (return code or the SystemExit text, printed lines)."""
    import ghdata
    ghdata._SITE.clear()
    buf = io.StringIO()
    with redirect_stdout(buf):
        try:
            rc = ghdata.main(argv)
        except SystemExit as e:
            rc = e.code
    return rc, [l for l in buf.getvalue().splitlines() if l.strip()]


def make_tree(root):
    rng = random.Random(1)
    for L in (16, 32):
        for p in ("p0p1", "p0p2", "p0p3"):
            d = root / "toy" / f"L{L}" / p
            d.mkdir(parents=True)
            for k in range(40):
                (d / f"sample{k}.json").write_text(json.dumps({"L": L, "x": [rng.random() for _ in range(200)]}))
    (root / "toy" / "L16" / ".DS_Store").write_text("junk")


def same_tree(a, b, stamps):
    c = filecmp.dircmp(a, b, ignore=[stamps, ".DS_Store"])
    if c.left_only or c.right_only or c.diff_files or c.funny_files:
        return False
    return all(same_tree(Path(a) / d, Path(b) / d, stamps) for d in c.common_dirs)


# ---- not set up --------------------------------------------------------------------------------------------------------

def t_not_set_up(tmp):
    state = os.path.join(tmp, "state_none")
    data = os.path.join(tmp, "nodata")
    verbs = [["pack", data, "toy", "--out", os.path.join(tmp, "nostage")],
             ["publish", os.path.join(tmp, "nostage", "toy"), "--repo", "example-owner/p-data", "--tag", "toy-v1",
              "--manifest-dir", os.path.join(tmp, "nomf")],
             ["site"]]
    rc, out, err = run([TOOL, "status", os.path.join(tmp, "nomf"), "--dest", data], state)
    check("not set up: status reads only manifests and runs", rc == 0 and "kit setup ghdata" not in out + err,
          (rc, out, err))
    for argv in verbs:
        rc, out, err = run([TOOL] + argv, state)
        lines = [l for l in out.splitlines() if l.strip()]
        check(f"not set up: {argv[0]} refuses with one line", rc == 5 and len(lines) == 1 and
              "kit setup ghdata" in lines[0] and not err.strip(), (rc, out, err))
    check("not set up: nothing written", not any(os.path.exists(p) for p in
                                                 (state, data, os.path.join(tmp, "nostage"), os.path.join(tmp, "nomf"))))
    payloads = {
        "ghdata_audit.py": [bash("python3 ghdata.py publish st/toy --repo other/p-data --tag toy-v1 --manifest-dir m"),
                            bash("gh release delete toy-v1 -R example-owner/p-data -y"),
                            bash("python3 ghdata.py pack data toy --out st", "PostToolUse",
                                 "toy: 1 files, 0.00 GB raw -> 1 shard(s), 0.0 MB, in st")],
        "ghdata_log.py": [bash("python3 ghdata.py verify m/toy.json --dest data", "PostToolUse", "all directories match"),
                          {"hook_event_name": "Stop", "session_id": "s1"}],
        "ghdata_check.py": [bash("python3 ghdata.py publish st/toy --repo a/p-data --tag t --manifest-dir m",
                                 "PostToolUse", "published toy to a/p-data release t; manifest m/toy.json"),
                            {"hook_event_name": "Stop", "session_id": "s1"}],
        "ghdata_offer.py": [bash("python3 cluster.py fetch runs/r1 data/r1", "PostToolUse",
                                 "fetched 12.0 MB to data/r1 (where it came from: x)"),
                            {"hook_event_name": "Stop", "session_id": "s1"}],
    }

    def all_silent(tag):
        for name, ps in payloads.items():
            for p in ps:
                rc, out, err = hook(name, p, state)
                check(f"{tag}: {name} {p.get('hook_event_name')} silent", rc == 0 and out == "" and err == "",
                      (rc, out, err))

    all_silent("not set up")
    check("not set up: hooks wrote nothing", not os.path.exists(state), os.listdir(state) if os.path.exists(state) else "")
    rc, out, _ = run([os.path.join(HOOKS, "ghdata_audit.py"), "scan", os.path.join(tmp, "nostage", "toy")], state)
    check("not set up: scan by hand refuses with the setup line", rc == 5 and "kit setup ghdata" in out, (rc, out))
    rc, out, _ = run([os.path.join(HOOKS, "ghdata_check.py"), os.path.join(tmp, "nomf", "toy.json")], state)
    check("not set up: check by hand refuses with the setup line", rc == 5 and "kit setup ghdata" in out, (rc, out))

    os.makedirs(state, exist_ok=True)
    if example_site():
        shutil.copy(example_site(), os.path.join(state, "site.json"))
        rc, out, _ = run([TOOL, "site"], state)
        check("example site (placeholders) is not set up", rc == 5 and "placeholder" in out, out)
        all_silent("example site")
    else:
        skip("example site is not set up", "no site.example.json beside the kit or the site file")
    with open(os.path.join(state, "site.json"), "w") as f:
        f.write("{not json")
    rc, out, _ = run([TOOL, "site"], state)
    check("broken site file is not set up", rc == 5 and "JSON" in out, out)
    write_site(state, fake_site(repo_name="data-store"))
    rc, out, _ = run([TOOL, "site"], state)
    check("a naming rule without {project} is not set up", rc == 5 and "{project}" in out, out)
    write_site(state, fake_site(account="two words"))
    rc, out, _ = run([TOOL, "site"], state)
    check("an account that is not a GitHub name is not set up", rc == 5 and "account" in out, out)
    write_site(state, {"repo_name": "{project}-data"})
    rc, out, _ = run([TOOL, "site"], state)
    check("a site without an account is not set up", rc == 5 and "account" in out, out)
    all_silent("incomplete site")
    check("not set up: only the site file in the state folder", os.listdir(state) == ["site.json"], os.listdir(state))
    write_site(state, fake_site())
    rc, out, _ = run([TOOL, "site"], state)
    check("a filled site file is set up", rc == 0 and "example-owner/<project>-data" in out, out)


# ---- pack, manifest, fetch, verify (the source's round trip) --------------------------------------------------------------

def t_round_trip(tmp):
    import ghdata
    root = tmp / "data"
    make_tree(root)
    rc, _ = tool_main(["pack", str(root), "toy", "--out", str(tmp / "stage"), "--target-mb", "0.05"])
    stage = tmp / "stage" / "toy"
    m = json.loads((stage / "manifest.json").read_text())
    check("pack: exit 0", rc == 0, rc)
    check("pack: several shards at this target", len(m["shards"]) > 1, len(m["shards"]))
    check("manifest: format and counts", m["format"] == ghdata.FORMAT and m["dataset"] == "toy" and m["files"] == 240
          and m["repo"] is None and m["tag"] is None, m)
    check("manifest: .DS_Store not packed", all(".DS_Store" not in u for s in m["shards"] for u in s["units"]))
    check("manifest: each shard's sha256 and size are the file's", all(
        hashlib.sha256((stage / s["name"]).read_bytes()).hexdigest() == s["sha256"] and
        (stage / s["name"]).stat().st_size == s["bytes"] for s in m["shards"]))
    check("manifest: unit counts add up", sum(n for s in m["shards"] for n, _ in s["units"].values()) == 240)
    rc, _ = tool_main(["pack", str(root), "toy", "--out", str(tmp / "stage")])
    check("pack: refuses a stage that is not empty", isinstance(rc, str) and "not empty" in rc, rc)
    for s in m["shards"]:
        s["url"] = (stage / s["name"]).as_uri()
    mdir = tmp / "manifests"
    mdir.mkdir()
    (mdir / "toy.json").write_text(json.dumps(m))

    dest = tmp / "restore"
    tool_main(["fetch", str(mdir / "toy.json"), "--dest", str(dest), "--only", "L32/p0p2"])
    check("fetch --only: that directory is here", (dest / "toy/L32/p0p2").is_dir())
    tool_main(["fetch", str(mdir / "toy.json"), "--dest", str(dest)])
    rc, lines = tool_main(["verify", str(mdir / "toy.json"), "--dest", str(dest)])
    check("verify: all directories match", rc == 0 and lines[-1] == "all directories match", lines)
    os.remove(root / "toy" / "L16" / ".DS_Store")
    check("fetch: restored tree is the packed tree", same_tree(root, dest, ghdata.STAMPS))
    rc, lines = tool_main(["status", str(mdir), "--dest", str(dest)])
    check("status: every shard fetched", rc == 0 and f"{len(m['shards'])}/{len(m['shards'])} shards fetched" in lines[0],
          lines)

    rc, _ = tool_main(["pack", str(root), "toy", "--out", str(tmp / "stage_m"), "--match", "L32/p0p2",
                       "--match", "sample1.json"])
    mm = json.loads((tmp / "stage_m" / "toy" / "manifest.json").read_text())
    check("pack --match: part of a dataset", mm["files"] == 40 + 5 and mm["match"] == ["L32/p0p2", "sample1.json"],
          mm["files"])
    # verify counts only the matching files: the source tree holds the unmatched ones beside them
    rc, lines = tool_main(["verify", str(tmp / "stage_m" / "toy" / "manifest.json"), "--dest", str(root)])
    check("verify of a --match pack against the source tree", rc == 0 and lines[-1] == "all directories match", lines)
    link = root / "toy" / "L16" / "link.json"
    try:
        os.symlink(root / "toy" / "L16" / "p0p1" / "sample0.json", link)
    except (OSError, NotImplementedError) as e:
        skip("pack refuses a symbolic link", f"this system cannot make one here ({e})")
    else:
        rc, _ = tool_main(["pack", str(root), "toy", "--out", str(tmp / "stage_l")])
        check("pack refuses a symbolic link", isinstance(rc, str) and "symbolic link" in rc, rc)
        os.remove(link)

    victim = next((dest / "toy/L16/p0p1").iterdir())
    victim.write_text("changed")
    rc, _ = tool_main(["verify", str(mdir / "toy.json"), "--dest", str(dest)])
    check("verify: catches a changed file", isinstance(rc, str) and "differ" in rc, rc)

    # a shard altered after the manifest was written is refused before it is unpacked
    bad = json.loads(json.dumps(m))
    bad["shards"][0]["sha256"] = "0" * 64
    (mdir / "bad.json").write_text(json.dumps(bad))
    rc, _ = tool_main(["fetch", str(mdir / "bad.json"), "--dest", str(tmp / "restore2")])
    check("fetch: a checksum mismatch is refused", isinstance(rc, str) and "checksum mismatch" in rc, rc)

    # publish to an account outside the site: refused by the tool itself, before any token or network
    rc, _ = tool_main(["publish", str(stage), "--repo", "someone-else/proj-data", "--tag", "toy-v1",
                       "--manifest-dir", str(tmp / "mf_out")])
    check("publish: another account is refused by the tool", isinstance(rc, str) and "not in the site's accounts" in rc
          and not (tmp / "mf_out").exists(), rc)
    return stage, m


# ---- the content scan, the audit and the check, in this process with a fake `gh api` ----------------------------------

class FakeGH:
    """`gh api PATH` answered from a table: PATH -> ('ok', json) or ('missing', None); anything else 'unknown'."""

    def __init__(self, table=None):
        self.table = table or {}
        self.asked = []

    def __call__(self, path, timeout=15):
        self.asked.append(path)
        return self.table.get(path, ("unknown", None))


def t_audit_and_check(tmp, state, stage, m):
    sys.path.insert(0, HOOKS)
    import ghdata_common as G
    import ghdata_audit as A
    import ghdata_check as C
    for mod in (A, C):
        check(f"{mod.__name__} reads the test state folder", mod.STATE == state, mod.STATE)
        mod.load_common()
    check("hooks see the fake site", G.site() and G.site()["account"] == "example-owner", G.site())
    real = G.gh_api
    repo, tag = "example-owner/proj-data", "toy-v1"
    shards = {s["name"]: s for s in m["shards"]}

    def publish_args(r=repo, t=tag, st=str(stage)):
        return [st, "--repo", r, "--tag", t, "--manifest-dir", str(tmp / "data_manifest")]

    def asset(s, state_="uploaded", digest=True, url=None):
        a = {"name": s["name"], "size": s["bytes"], "state": state_, "url": url or f"https://api.example/{s['name']}"}
        if digest:
            a["digest"] = "sha256:" + s["sha256"]
        return a

    def gh(private=True, release=None, assets=None, repo_=repo):
        t = {f"repos/{repo_}": ("ok", {"private": private})}
        if release is not None:
            t[f"repos/{repo_}/releases/tags/{tag}"] = ("ok", {"id": 7})
            t[f"repos/{repo_}/releases/7/assets?per_page=100&page=1"] = ("ok", assets or [])
        else:
            t[f"repos/{repo_}/releases/tags/{tag}"] = ("missing", None)
        return FakeGH(t)

    try:
        G.gh_api = gh()
        deny, notes = A.before_publish(publish_args(), str(tmp))
        check("audit: a stage with no scan is denied", any("no content scan" in d for d in deny), deny)

        rec = A.scan(str(stage))
        check("scan: the clean toy stage has nothing to block or warn", rec["files"] == 240 and not rec["block"]
              and not rec["warn"], rec)
        deny, notes = A.before_publish(publish_args(), str(tmp))
        check("audit: own private repository, new tag, clean scan goes ahead", deny == [], deny)

        deny, _ = A.before_publish(publish_args(r="someone-else/proj-data"), str(tmp))
        check("audit: another account is denied", any("not in the user's account" in d for d in deny), deny)
        G.gh_api = gh(repo_="example-lab/proj-data")
        deny, _ = A.before_publish(publish_args(r="example-lab/proj-data"), str(tmp))
        check("audit: one of the site's other_owners goes ahead", deny == [], deny)

        G.gh_api = FakeGH({f"repos/{repo}": ("missing", None)})
        deny, _ = A.before_publish(publish_args(), str(tmp))
        check("audit: a repository that is not there is denied", any("no repository" in d for d in deny), deny)
        G.gh_api = FakeGH()
        deny, notes = A.before_publish(publish_args(), str(tmp))
        check("audit: GitHub unreachable is a warning, not a deny", deny == [] and
              any("could not ask GitHub whether" in n for n in notes), (deny, notes))

        G.gh_api = gh(private=False)
        deny, _ = A.before_publish(publish_args(), str(tmp))
        check("audit: a public repository is denied", any("is public" in d for d in deny), deny)
        write_site(state, fake_site(public_ok=[repo]))
        G._KIT.pop("s", None)
        deny, notes = A.before_publish(publish_args(), str(tmp))
        check("audit: a public repository in public_ok goes ahead with a note", deny == [] and
              any("public_ok" in n for n in notes), (deny, notes))
        write_site(state, fake_site())
        G._KIT.pop("s", None)

        G.gh_api = gh(release=True, assets=[asset(s) for s in m["shards"][:1]] +
                      [{"name": "other.tar.gz", "size": 5, "state": "uploaded", "url": "u"}])
        deny, _ = A.before_publish(publish_args(), str(tmp))
        check("audit: a tag already published is denied, the next one named",
              any("already a published version" in d and "toy-v2" in d for d in deny), deny)
        G.gh_api = gh(release=True, assets=[asset(s) for s in m["shards"][:1]])
        deny, notes = A.before_publish(publish_args(), str(tmp))
        check("audit: matching shards already up is a resumed upload", deny == [] and
              any("resumed upload" in n for n in notes), (deny, notes))
        G.gh_api = gh(release=True, assets=[asset(m["shards"][0], state_="new")])
        deny, _ = A.before_publish(publish_args(), str(tmp))
        check("audit: a half-uploaded file is denied with the one delete allowed",
              any("half-uploaded" in d and "delete-asset" in d for d in deny), deny)

        deny, _ = A.before_publish(publish_args(st="$STAGE/toy"), str(tmp))
        check("audit: a variable in the stage path is denied", any("cannot be audited" in d for d in deny), deny)
        G.gh_api = gh(repo_="example-owner/proj-archive")
        deny, notes = A.before_publish(publish_args(r="example-owner/proj-archive"), str(tmp))
        check("audit: a name off the naming rule is a note", deny == [] and any("naming rule" in n for n in notes),
              (deny, notes))
        G.gh_api = gh()
        deny, notes = A.before_publish(publish_args(t="toy-latest"), str(tmp))
        check("audit: a tag off <dataset>-v<N> is a note", any("<dataset>-v<N>" in n for n in notes), notes)

        # the gh release commands
        G.gh_api = gh(release=True, assets=[asset(m["shards"][0], state_="new"), asset(m["shards"][1])])
        cases = [
            ("gh release delete toy-v1 -R example-owner/proj-data -y", True),
            ("gh release delete toy-v1 -R stranger/other-data -y", True),
            (f"gh release delete-asset toy-v1 {m['shards'][1]['name']} -R {repo} -y", True),
            (f"gh release delete-asset toy-v1 {m['shards'][0]['name']} -R {repo} -y", False),
            ("gh release upload toy-v1 x.tar.gz --clobber -R example-owner/proj-data", True),
            ("gh api -X DELETE repos/example-owner/proj-data/releases/7", True),
            ("cd /tmp && GH_DEBUG=1 gh release delete toy-v1 --repo example-owner/proj-data", True),
            ("gh release list -R example-owner/proj-data", False),
            ("gh release upload toy-v1 x.tar.gz -R example-owner/proj-data", False),
            ("gh release delete v1.0 -R example-owner/website -y", False),
            ("echo gh release delete toy-v1 -R example-owner/proj-data", False),
        ]
        for cmd, want in cases:
            got = A.before_gh(cmd) is not None
            check(f"gh guard: {'deny' if want else 'allow'} `{cmd[:60]}`", got == want, A.before_gh(cmd))
        write_site(state, fake_site(repo_name="data-{project}"))
        G._KIT.pop("s", None)
        check("gh guard follows the site's naming rule",
              A.before_gh("gh release delete v1 -R example-owner/data-proj -y") is not None and
              A.before_gh("gh release delete v1 -R example-owner/proj-data -y") is None)
        write_site(state, fake_site())
        G._KIT.pop("s", None)

        # a scan that finds a token blocks the publish
        bad_root = tmp / "bad_data"
        (bad_root / "leak" / "run1").mkdir(parents=True)
        (bad_root / "leak" / "run1" / "log.txt").write_text("token " + "gh" + "p_" + "a1B2" * 9 + "\nmail someone@example.org\n")
        (bad_root / "leak" / "run1" / "ok.txt").write_text("1 2 3\n")
        tool_main(["pack", str(bad_root), "leak", "--out", str(tmp / "bad_stage")])
        rec = A.scan(str(tmp / "bad_stage" / "leak"))
        check("scan: a GitHub token is blocked", any(k == "a GitHub token" for k, _ in rec["block"]), rec["block"])
        check("scan: an e-mail address is a warning", any(k == "an e-mail address" for k, _ in rec["warn"]), rec["warn"])
        check("scan: the record never holds the text", "a1B2a1B2" not in json.dumps(rec) and "someone@" not in json.dumps(rec))
        G.gh_api = gh()
        deny, _ = A.before_publish([str(tmp / "bad_stage" / "leak"), "--repo", repo, "--tag", "leak-v1",
                                    "--manifest-dir", "m"], str(tmp))
        check("audit: a stage whose scan found a token is denied", any("must not go up" in d for d in deny), deny)

        # the post-publish check against the manifest
        pm = json.loads(json.dumps(m))
        pm["repo"], pm["tag"] = repo, tag
        for s in pm["shards"]:
            s["url"] = f"https://api.example/{s['name']}"
        mf = tmp / "published.json"
        mf.write_text(json.dumps(pm))
        G.gh_api = gh(release=True, assets=[asset(s) for s in pm["shards"]])
        ok, lines = C.check(str(mf))
        check("check: every shard matches by size and sha256", ok is True and "match the manifest by size and sha256"
              in lines[0], lines)
        G.gh_api = gh(release=True, assets=[asset(s) for s in pm["shards"][1:]])
        ok, lines = C.check(str(mf))
        check("check: a missing shard is a mismatch", ok is False and "is missing" in lines[0], lines)
        wrong = [asset(s) for s in pm["shards"]]
        wrong[0]["digest"] = "sha256:" + "f" * 64
        G.gh_api = gh(release=True, assets=wrong)
        ok, lines = C.check(str(mf))
        check("check: a wrong sha256 is a mismatch", ok is False and "has sha256" in lines[0], lines)
        G.gh_api = gh(release=True, assets=[asset(s) for s in pm["shards"]] +
                      [{"name": "stray.bin", "size": 1, "state": "uploaded", "url": "u"}])
        ok, lines = C.check(str(mf))
        check("check: an extra file in the release is a mismatch", ok is False and "not in the manifest" in lines[0],
              lines)
        G.gh_api = gh(private=False, release=True, assets=[asset(s) for s in pm["shards"]])
        ok, lines = C.check(str(mf))
        check("check: a public repository is a mismatch", ok is False and "is public" in lines[0], lines)
        G.gh_api = FakeGH()
        ok, lines = C.check(str(mf))
        check("check: GitHub unreachable is undecided, not a pass", ok is None, (ok, lines))
        ok, lines = C.check(str(stage / "manifest.json"))
        check("check: an unpublished manifest is not a pass", ok is False and "never published" in lines[0], lines)
    finally:
        G.gh_api = real


# ---- the hooks as the harness runs them (subprocesses; no gh) ---------------------------------------------------------

def t_hooks(tmp, state, stage):
    rc, out, _ = hook("ghdata_audit.py", bash(f"python3 ghdata.py publish {stage.as_posix()} --repo someone-else/proj-data "
                                              f"--tag toy-v1 --manifest-dir m"), state)
    d = json.loads(out or "{}").get("hookSpecificOutput", {})
    check("audit hook: denies a publish to another account", d.get("permissionDecision") == "deny" and
          "not in the user's account" in d.get("permissionDecisionReason", ""), out)
    rc, out, _ = hook("ghdata_audit.py", bash("gh release delete toy-v1 -R example-owner/proj-data -y"), state)
    check("audit hook: denies deleting a published release", '"deny"' in out, out)
    rc, out, _ = hook("ghdata_audit.py", bash("ls -la"), state)
    check("audit hook: silent on an unrelated command", out == "", out)

    data = tmp / "hook_data"
    make_tree(data)
    rc, lines = tool_main(["pack", str(data), "toy", "--out", str(tmp / "hook_stage")])
    rc, out, _ = hook("ghdata_audit.py", bash(f"python3 ghdata.py pack {data.as_posix()} toy --out "
                                              f"{(tmp / 'hook_stage').as_posix()}",
                                              "PostToolUse", "\n".join(lines)), state)
    check("audit hook: a finished pack is scanned at once", "content scan of toy" in out, out)

    rc, out, _ = hook("ghdata_log.py", bash("python3 ghdata.py verify m/toy.json --dest data --only L1",
                                            "PostToolUse", "toy: 1 directories checked\nall directories match"), state)
    rows = [json.loads(l) for l in open(os.path.join(state, "activity.jsonl"))]
    check("log hook: the call is logged ok", out == "" and rows and rows[-1]["verb"] == "verify" and
          rows[-1]["outcome"] == "ok", rows[-1:])
    fake_token = "gh" + "p_" + "x9Y8" * 9                  # token-shaped, made here so no scanner trips on this file
    rc, out, _ = hook("ghdata_log.py", bash(f"python3 ghdata.py fetch m/toy.json --dest data --only {fake_token}",
                                            "PostToolUseFailure"), state)
    rows = [json.loads(l) for l in open(os.path.join(state, "activity.jsonl"))]
    check("log hook: a failed call is logged as an error", rows[-1]["verb"] == "fetch" and rows[-1]["outcome"] == "error",
          rows[-1:])
    check("log hook: a token-shaped argument is hidden", fake_token not in json.dumps(rows), rows[-1:])

    rc, out, _ = hook("ghdata_offer.py", bash("python3 ~/brain/brain-data/tools/cluster.py --agent a1 fetch runs/r1 "
                                              "data/r1", "PostToolUse",
                                              "fetched 12.0 MB to data/r1 (where it came from: data/r1/PROV.json)",
                                              cwd=tmp.as_posix()), state)
    check("offer hook: offers to publish, naming the site's repository",
          "example-owner/<project>-data" in out and "Publish only on their yes" in out, out)
    rc, out, _ = hook("ghdata_offer.py", bash("python3 tools/other.py fetch x y", "PostToolUse",
                                              "fetched 12.0 MB to y (where it came from: z)"), state)
    check("offer hook: silent after another tool", out == "", out)

    rc, out, _ = hook("ghdata_check.py", bash(f"python3 ghdata.py publish {stage.as_posix()} --repo example-owner/proj-data "
                                              f"--tag toy-v1 --manifest-dir m", "PostToolUseFailure", "boom"), state)
    check("check hook: a failed publish says nothing", out == "", out)
    for flag, name, p in (("AUDIT_OFF", "ghdata_audit.py", bash("gh release delete t -R example-owner/proj-data")),
                          ("LOG_OFF", "ghdata_log.py", bash("python3 ghdata.py status m --dest d", "PostToolUse", "x"))):
        open(os.path.join(state, flag), "w").close()
        before = os.path.getsize(os.path.join(state, "activity.jsonl"))
        rc, out, _ = hook(name, p, state)
        check(f"off switch {flag}: silent", out == "" and
              os.path.getsize(os.path.join(state, "activity.jsonl")) == before, out)
        os.remove(os.path.join(state, flag))


def t_brain_folder(tmp):
    """Copied into a brain folder, the tool and the hooks find the site file there with no GHDATA_STATE."""
    brain = tmp / "brain"
    (brain / "tools" / "ghdata").mkdir(parents=True)
    shutil.copy(TOOL, brain / "tools" / "ghdata" / "ghdata.py")
    shutil.copytree(HOOKS, brain / "brain-data" / "hooks" / "ghdata", ignore=shutil.ignore_patterns("__pycache__"))
    env = env_for("unused")
    env.pop("GHDATA_STATE")
    tool, audit = brain / "tools" / "ghdata" / "ghdata.py", brain / "brain-data" / "hooks" / "ghdata" / "ghdata_audit.py"

    def go(argv, stdin=None):
        r = subprocess.run([sys.executable, "-s"] + argv, input=stdin, capture_output=True, text=True, env=env,
                           timeout=60)
        return r.returncode, r.stdout

    rc, out = go([str(tool), "site"])
    check("brain folder: not set up names that brain's setup step",
          rc == 5 and os.path.join(str(brain), "brain.py") in out and "kit setup ghdata" in out, out)
    payload = json.dumps(bash("python3 ghdata.py publish st/toy --repo someone-else/p-data --tag toy-v1 "
                              "--manifest-dir m"))
    rc, out = go([str(audit)], payload)
    check("brain folder: the audit is silent before setup", out == "", out)
    write_site(str(brain / "local" / "agents_work" / "ghdata-agent"), fake_site())
    rc, out = go([str(tool), "site"])
    check("brain folder: the site file there is found", rc == 0 and "example-owner/<project>-data" in out, out)
    rc, out = go([str(audit)], payload)
    check("brain folder: the audit reads the site there (silent before, a deny now)", '"deny"' in out, out)


def main():
    for k in TOKEN_VARS:
        os.environ.pop(k, None)
    kit_local = os.path.join(UP, "local")
    had_local = os.path.exists(kit_local)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        t_not_set_up(str(tmp))
        t_brain_folder(tmp)
        state = str(tmp / "state")
        write_site(state, fake_site())
        os.environ.update(GHDATA_STATE=state, GHDATA_GH=str(tmp / "no-such-gh"), GHDATA_PS_OUTPUT="")
        sys.path.insert(0, TOOLS)
        rc, lines = tool_main(["site"])
        check("site verb: prints the account and the naming rule", rc == 0 and any(
            "example-owner/<project>-data" in l for l in lines), lines)
        stage, m = t_round_trip(tmp)
        t_audit_and_check(tmp, state, stage, m)
        t_hooks(tmp, state, stage)
    check("nothing written into the kit or brain folder's local/", os.path.exists(kit_local) == had_local)
    print(f"test_ghdata: {len(PASS)} passed, {len(FAIL)} failed, {len(SKIP)} skipped")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
