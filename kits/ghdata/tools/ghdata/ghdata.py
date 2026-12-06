#!/usr/bin/env python3
"""ghdata: keep research data as release assets on GitHub, described by manifests kept in git.

A data tree (data/<dataset>/...) is packed into compressed tar shards. The shards are uploaded
as assets of one GitHub release per dataset version, in a repository that holds only data. A
manifest (JSON, small) records for every shard its URL, size, sha256 and which directories it
holds, and is committed next to the code that reads the data. Anyone with the code and read
access to the data repository can then fetch the data, and the fetch checks every byte.

Only the Python standard library is needed (Python 3.8 or later), so the same file runs on a
laptop and on a cluster login node. It reads the brain's site file (below), so a copy outside the brain folder needs
GHDATA_STATE pointing at a folder that holds a site.json.

    ghdata.py pack    DATA_ROOT DATASET --out STAGE [--match TEXT ...]   pack data/DATASET into shards
    ghdata.py publish STAGE/DATASET --repo OWNER/NAME --tag TAG --manifest-dir DIR
    ghdata.py fetch   DIR/DATASET.json ... --dest DATA_ROOT [--only TEXT]
    ghdata.py verify  DIR/DATASET.json ... --dest DATA_ROOT
    ghdata.py status  DIR --dest DATA_ROOT

The token for a private repository comes from GITHUB_TOKEN or GH_TOKEN, or from `gh auth token`
when the GitHub CLI is installed. Someone added to the data repository as a collaborator should
use `gh auth login` or a classic token with the `repo` scope: GitHub's docs list collaborator
repositories as a gap of fine-grained tokens. The owner can use a fine-grained token with
"Contents: read" to fetch, or "Contents: read and write" to publish.

    ghdata.py site                                                        what the site file says (no network)

The account the data repositories belong to, their naming rule and the folders the skill names are in one site
file, <brain folder>/local/agents_work/ghdata-agent/site.json (see site.example.json; GHDATA_STATE names another
state folder). With no site file, or one still holding a <...> placeholder, the kit is not set up: every command
refuses with one line naming the setup step. `publish` also refuses a repository outside the site's accounts.

Exit codes: 0 ok, 1 error, 5 the kit is not set up.
"""
import argparse
import gzip
import hashlib
import json
import lzma
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

FORMAT = "ghdata-manifest/1"
API = "https://api.github.com"
UPLOADS = "https://uploads.github.com"
ASSET_LIMIT = 2 * 1024**3          # GitHub: each release asset must be under 2 GiB
RAW_CAP = int(1.9 * 1024**3)       # so a shard stays under the limit even if nothing compresses
SKIP_NAMES = {".DS_Store", "Thumbs.db"}
STAMPS = ".ghdata"                 # inside DATA_ROOT: one empty file per extracted shard
CHUNK = 1 << 20
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # tools/ghdata/ -> brain
SETUP = f"{'python' if os.name == 'nt' else 'python3'} {os.path.join(BRAIN, 'brain.py')} kit setup ghdata"
NOT_SET_UP = 5
GATED = {"pack", "publish", "site"}   # the verbs that refuse while the kit is not set up; fetch, verify and status
                                     # read only a manifest, so a copy in a project or on a cluster runs them anywhere


def log(msg):
    print(msg, flush=True)


# ----------------------------------------------------------------------------- the site file

REQUIRED = ("account", "repo_name")
DEFAULTS = {"other_owners": [], "public_ok": [], "manifest_dir": "data_manifest", "stage_root": "~/ghdata_stage",
            "big_data_dir": None, "big_data_gb": 1, "tasks_glob": None}
ACCOUNT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$")   # a user or organisation; _ for managed accounts


class NotSetUp(Exception):
    pass


def state_dir():
    return os.environ.get("GHDATA_STATE") or os.path.join(BRAIN, "local", "agents_work", "ghdata-agent")


def site_path():
    return os.path.join(state_dir(), "site.json")


def placeholder(v):
    if isinstance(v, str):
        return "<" in v and ">" in v
    if isinstance(v, list):
        return any(placeholder(x) for x in v)
    return False


def read_site():
    """(site dict, None) when the kit is set up, else (None, why not). Keys starting with _ are comments."""
    p = site_path()
    if not os.path.isfile(p):
        return None, "no site file"
    try:
        with open(p, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError) as e:
        return None, f"{p} does not read as JSON ({str(e)[:80]})"
    if not isinstance(raw, dict):
        return None, f"{p} is not a JSON object"
    s = {k: v for k, v in raw.items() if not k.startswith("_")}
    missing = [k for k in REQUIRED if s.get(k) in (None, "", [])]
    if missing:
        return None, f"{p} has no {', '.join(missing)}"
    held = [k for k, v in s.items() if placeholder(v)]
    if held:
        return None, f"{p} still holds placeholder values ({', '.join(held)})"
    s = {**DEFAULTS, **s}
    for k in ("other_owners", "public_ok"):
        if not isinstance(s[k], list):
            return None, f"{p}: {k} must be a list"
    bad = [a for a in [s["account"]] + s["other_owners"] if not ACCOUNT_RE.match(str(a))]
    if bad:
        return None, f"{p}: not a GitHub account name: {', '.join(map(str, bad))}"
    if "{project}" not in str(s["repo_name"]):
        return None, f"{p}: repo_name must hold " + "{project}, e.g. {project}-data"
    return s, None


_SITE = {}


def site():
    """The site, read once per process. Raises NotSetUp when the kit is not set up."""
    if "s" not in _SITE:
        _SITE["s"], _SITE["why"] = read_site()
    if _SITE["s"] is None:
        raise NotSetUp(_SITE["why"])
    return _SITE["s"]


def owners(s):
    """The accounts data may be published to: the site's account and its other_owners."""
    return [s["account"]] + [o for o in s["other_owners"] if o != s["account"]]


def data_repo_re(s):
    """A pattern for a repository name that follows the site's naming rule (any project)."""
    rule = str(s["repo_name"])
    pat = re.escape(rule).replace(re.escape("{project}"), r"[\w.-]+")
    return re.compile(pat + (r"\b" if re.match(r"\w", rule[-1:]) else ""))


def data_repo(s, project, owner=None):
    return f"{owner or s['account']}/" + str(s["repo_name"]).replace("{project}", project)


# ----------------------------------------------------------------------------- pack

def units_of(dataset_dir, match=None):
    """Every directory under dataset_dir that holds files, with its files, sorted.

    match: a list of texts; when given, only files whose path below dataset_dir contains one of
    them are kept. Symbolic links are refused: tar would store the link, not the data, and
    os.walk does not descend into a linked directory, so either way data would go missing.
    """
    units = []
    for dirpath, dirnames, filenames in os.walk(dataset_dir):
        dirnames.sort()
        for name in dirnames + filenames:
            if os.path.islink(os.path.join(dirpath, name)):
                raise SystemExit(f"{os.path.join(dirpath, name)} is a symbolic link; "
                                 "pack the real files (use --match to pack part of a dataset)")
        files = sorted(f for f in filenames if f not in SKIP_NAMES and not f.startswith("._"))
        if match:
            rel = Path(dirpath).relative_to(dataset_dir).as_posix()
            files = [f for f in files if any(t in f"{rel}/{f}" for t in match)]
        if files:
            units.append((Path(dirpath), files))
    units.sort(key=lambda u: str(u[0]))
    return units


class ShardWriter:
    """Writes one shard; reports compressed bytes so far so the caller can roll over."""

    def __init__(self, path, codec):
        self.path = path
        self.raw = open(path, "wb")
        if codec == "gz":
            self.comp = gzip.GzipFile(filename="", mode="wb", fileobj=self.raw, compresslevel=6, mtime=0)
        elif codec == "xz":
            self.comp = lzma.LZMAFile(self.raw, mode="wb", preset=6)
        else:
            raise SystemExit(f"unknown codec {codec}")
        self.tar = tarfile.open(fileobj=self.comp, mode="w", format=tarfile.PAX_FORMAT)
        self.files = 0
        self.raw_bytes = 0
        self.units = {}

    def add(self, path, arcname, unit):
        info = self.tar.gettarinfo(str(path), arcname)
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        with open(path, "rb") as fh:
            self.tar.addfile(info, fh)
        self.files += 1
        self.raw_bytes += info.size
        n, b = self.units.get(unit, (0, 0))
        self.units[unit] = (n + 1, b + info.size)

    def compressed_bytes(self):
        return self.raw.tell()

    def close(self):
        self.tar.close()
        self.comp.close()
        self.raw.close()


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def cmd_pack(a):
    root = Path(a.data_root).resolve()
    src = root / a.dataset
    if not src.is_dir():
        raise SystemExit(f"no dataset directory {src}")
    out = Path(a.out).resolve() / a.dataset
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty; remove it or choose another --out")
    out.mkdir(parents=True, exist_ok=True)
    target = int(a.target_mb * 1024**2)
    ext = {"gz": "tar.gz", "xz": "tar.xz"}[a.codec]

    shards, writer = [], None

    def finish():
        writer.close()
        shards.append({
            "name": writer.path.name, "codec": a.codec, "bytes": writer.path.stat().st_size,
            "sha256": sha256_of(writer.path), "files": writer.files, "raw_bytes": writer.raw_bytes,
            "units": {u: list(v) for u, v in sorted(writer.units.items())}, "url": None,
        })
        log(f"  {writer.path.name}: {writer.files} files, {writer.raw_bytes / 1e6:.1f} MB raw, "
            f"{shards[-1]['bytes'] / 1e6:.1f} MB packed")

    def open_next():
        return ShardWriter(out / f"{a.dataset}.{len(shards):04d}.{ext}", a.codec)

    units = units_of(src, a.match)
    if not units:
        raise SystemExit(f"no files to pack under {src}" + (f" matching {a.match}" if a.match else ""))
    log(f"{a.dataset}: {len(units)} directories with files" + (f" (matching {a.match})" if a.match else ""))
    for unit_dir, files in units:
        unit = unit_dir.relative_to(root).as_posix()
        if writer is not None and writer.files and writer.compressed_bytes() >= target:
            finish()
            writer = None
        for f in files:
            p = unit_dir / f
            size = p.stat().st_size
            if size >= RAW_CAP:
                raise SystemExit(f"{p} is {size} bytes; single files must be under {RAW_CAP}")
            if writer is None:
                writer = open_next()
            elif writer.raw_bytes + size > RAW_CAP or writer.compressed_bytes() >= target:
                # a directory too big for one shard continues in the next
                finish()
                writer = open_next()
            writer.add(p, f"{unit}/{f}", unit)
    if writer is not None and writer.files:
        finish()
    elif writer is not None:
        writer.close()
        writer.path.unlink()

    manifest = {
        "format": FORMAT, "dataset": a.dataset,
        "packed": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repo": None, "tag": None, "match": a.match or None,
        "files": sum(s["files"] for s in shards), "raw_bytes": sum(s["raw_bytes"] for s in shards),
        "bytes": sum(s["bytes"] for s in shards), "shards": shards,
    }
    write_json(out / "manifest.json", manifest)
    log(f"{a.dataset}: {manifest['files']} files, {manifest['raw_bytes'] / 1e9:.2f} GB raw -> "
        f"{len(shards)} shard(s), {manifest['bytes'] / 1e6:.1f} MB, in {out}")


def write_json(path, obj):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1) + "\n")
    tmp.replace(path)


# ----------------------------------------------------------------------------- GitHub

def token():
    for k in ("GITHUB_TOKEN", "GH_TOKEN"):
        if os.environ.get(k):
            return os.environ[k]
    gh = os.environ.get("GHDATA_GH") or "gh"     # the CLI the hooks use too (ghdata_common.GH); the tests point it away
    if shutil.which(gh):
        r = subprocess.run([gh, "auth", "token"], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    return None


def request(method, url, tok=None, body=None, headers=None, accept="application/vnd.github+json",
            retries=4):
    """One HTTP request with retries. The token is never sent on to a redirect target."""
    headers = dict(headers or {})
    for attempt in range(retries):
        data = body
        if hasattr(body, "seek"):
            body.seek(0)
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        req.add_header("Accept", accept)
        req.add_header("User-Agent", "ghdata")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        if tok and urllib.parse.urlparse(url).hostname in ("api.github.com", "uploads.github.com"):
            req.add_unredirected_header("Authorization", f"Bearer {tok}")
        try:
            return urllib.request.urlopen(req, timeout=600)
        except urllib.error.HTTPError as e:
            if e.code in (500, 502, 503, 504) or (e.code == 403 and "rate" in str(e.reason).lower()):
                wait = 5 * 2**attempt
                log(f"  HTTP {e.code} on {method} {url}; retrying in {wait}s")
                time.sleep(wait)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            wait = 5 * 2**attempt
            log(f"  {e} on {method} {url}; retrying in {wait}s")
            time.sleep(wait)
    raise SystemExit(f"giving up on {method} {url}")


def api_json(method, path, tok, payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    hdr = {"Content-Type": "application/json"} if body else {}
    with request(method, API + path, tok, body=body, headers=hdr) as r:
        return json.loads(r.read() or b"null")


def get_or_create_release(repo, tag, tok, dataset):
    try:
        return api_json("GET", f"/repos/{repo}/releases/tags/{urllib.parse.quote(tag)}", tok)
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
    log(f"creating release {tag} in {repo}")
    try:
        return api_json("POST", f"/repos/{repo}/releases", tok, {
            "tag_name": tag, "name": tag,
            "body": f"Data shards of `{dataset}`. Fetch them with ghdata.py and the manifest kept "
                    f"with the code; the manifest lists each shard's sha256.",
        })
    except urllib.error.HTTPError as e:
        if e.code != 422:
            raise
        detail = e.read().decode(errors="replace")[:400]
        empty = api_json("GET", f"/repos/{repo}", tok).get("size") == 0
        hint = ("; the repository has no commits, and a release needs one to tag: give it a README "
                "first (gh repo create ... --add-readme)") if empty else ""
        raise SystemExit(f"GitHub refused to create release {tag} in {repo} (HTTP 422){hint}. {detail}")


def release_assets(repo, rid, tok):
    assets, page = {}, 1
    while True:
        batch = api_json("GET", f"/repos/{repo}/releases/{rid}/assets?per_page=100&page={page}", tok)
        for x in batch:
            assets[x["name"]] = x
        if len(batch) < 100:
            return assets
        page += 1


def cmd_publish(a):
    stage = Path(a.stage).resolve()
    m = json.loads((stage / "manifest.json").read_text())
    own = owners(site())
    if a.repo.split("/")[0] not in own:
        raise SystemExit(f"{a.repo} is not in the site's accounts ({', '.join(own)}); data goes only to the user's "
                         f"own repositories ({site_path()})")
    tok = token()
    if not tok:
        raise SystemExit("no token: set GITHUB_TOKEN or log in with `gh auth login`")
    rel = get_or_create_release(a.repo, a.tag, tok, m["dataset"])
    have = release_assets(a.repo, rel["id"], tok)
    if len(have) + len(m["shards"]) > 1000 and not all(s["name"] in have for s in m["shards"]):
        raise SystemExit("a release holds at most 1000 assets; pack with a larger --target-mb")
    for s in m["shards"]:
        f = stage / s["name"]
        old = have.get(s["name"])
        if old and old["size"] == s["bytes"] and old.get("state") == "uploaded":
            log(f"  {s['name']}: already uploaded")
            s["url"] = old["url"]
            continue
        if old:
            raise SystemExit(f"{s['name']} exists in {a.tag} with a different size; delete it "
                             "there or use a new tag (published shards are never replaced)")
        if s["bytes"] >= ASSET_LIMIT:
            raise SystemExit(f"{s['name']} is {s['bytes']} bytes, over the 2 GiB asset limit")
        url = (f"{UPLOADS}/repos/{a.repo}/releases/{rel['id']}/assets?"
               f"name={urllib.parse.quote(s['name'])}")
        log(f"  {s['name']}: uploading {s['bytes'] / 1e6:.1f} MB")
        with open(f, "rb") as fh:
            with request("POST", url, tok, body=fh, headers={
                    "Content-Type": "application/octet-stream",
                    "Content-Length": str(s["bytes"])}) as r:
                s["url"] = json.loads(r.read())["url"]
    m["repo"], m["tag"] = a.repo, a.tag
    write_json(stage / "manifest.json", m)
    dest = Path(a.manifest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    write_json(dest / f"{m['dataset']}.json", m)
    log(f"published {m['dataset']} to {a.repo} release {a.tag}; manifest {dest / (m['dataset'] + '.json')}")


# ----------------------------------------------------------------------------- fetch / verify

def download(url, path, tok, want_sha, want_bytes):
    if url.startswith("file://"):
        src = urllib.request.url2pathname(urllib.parse.urlparse(url).path)
        shutil.copyfile(src, path)
    else:
        with request("GET", url, tok, accept="application/octet-stream") as r, open(path, "wb") as out:
            shutil.copyfileobj(r, out, CHUNK)
    got = sha256_of(path)
    if path.stat().st_size != want_bytes or got != want_sha:
        path.unlink()
        raise SystemExit(f"{path.name}: checksum mismatch after download (got {got})")


def safe_extract(archive, codec, dest):
    mode = {"gz": "r:gz", "xz": "r:xz"}[codec]
    with tarfile.open(archive, mode) as tar:
        members = tar.getmembers()
        for mem in members:
            p = Path(mem.name)
            if p.is_absolute() or ".." in p.parts or not (mem.isfile() or mem.isdir()):
                raise SystemExit(f"{archive.name}: refusing member {mem.name!r}")
        if hasattr(tarfile, "data_filter"):
            tar.extractall(dest, members=members, filter="data")
        else:
            tar.extractall(dest, members=members)


def load_manifests(paths):
    out = []
    for p in paths:
        m = json.loads(Path(p).read_text())
        if m.get("format") != FORMAT:
            raise SystemExit(f"{p}: not a {FORMAT} manifest")
        out.append(m)
    return out


def cmd_fetch(a):
    dest = Path(a.dest).resolve()
    stamps = dest / STAMPS
    (stamps / "partial").mkdir(parents=True, exist_ok=True)
    tok = token()
    for m in load_manifests(a.manifests):
        todo = [s for s in m["shards"]
                if not a.only or any(a.only in u for u in s["units"])]
        log(f"{m['dataset']}: {len(todo)} of {len(m['shards'])} shard(s), "
            f"{sum(s['bytes'] for s in todo) / 1e6:.1f} MB")
        for s in todo:
            stamp = stamps / s["sha256"]
            if stamp.exists() and not a.force:
                log(f"  {s['name']}: already here")
                continue
            if not s.get("url"):
                raise SystemExit(f"{s['name']} has no URL; the manifest was never published")
            part = stamps / "partial" / s["name"]
            log(f"  {s['name']}: downloading {s['bytes'] / 1e6:.1f} MB")
            download(s["url"], part, tok, s["sha256"], s["bytes"])
            safe_extract(part, s["codec"], dest)
            part.unlink()
            stamp.write_text(f"{m['dataset']} {s['name']}\n")
    log("done; run `verify` to check file counts")


def cmd_verify(a):
    dest = Path(a.dest).resolve()
    bad = 0
    for m in load_manifests(a.manifests):
        want = {}
        for s in m["shards"]:
            for u, (n, b) in s["units"].items():
                if a.only and a.only not in u:
                    continue
                w = want.setdefault(u, [0, 0])
                w[0] += n
                w[1] += b
        match = m.get("match")
        for u, (n, b) in sorted(want.items()):
            d = dest / u
            files = [f for f in (d.iterdir() if d.is_dir() else []) if f.is_file()
                     and f.name not in SKIP_NAMES and not f.name.startswith("._")]
            if match:
                # a --match pack holds only the matching files of a directory: count those, as pack chose them
                rel = PurePosixPath(u).relative_to(m["dataset"]).as_posix()
                files = [f for f in files if any(t in f"{rel}/{f.name}" for t in match)]
            got_n, got_b = len(files), sum(f.stat().st_size for f in files)
            if (got_n, got_b) != (n, b):
                bad += 1
                log(f"  {u}: have {got_n} files / {got_b} B, manifest says {n} / {b}")
        log(f"{m['dataset']}: {len(want)} directories checked")
    if bad:
        raise SystemExit(f"{bad} director(y/ies) differ from the manifests")
    log("all directories match")


def cmd_status(a):
    dest = Path(a.dest).resolve()
    for p in sorted(Path(a.manifest_dir).glob("*.json")):
        m = json.loads(p.read_text())
        here = sum((dest / STAMPS / s["sha256"]).exists() for s in m["shards"])
        log(f"{m['dataset']:<48} {m['files']:>9} files {m['raw_bytes'] / 1e9:7.2f} GB raw "
            f"{m['bytes'] / 1e6:8.1f} MB packed  {here}/{len(m['shards'])} shards fetched  "
            f"[{m.get('repo')} {m.get('tag')}]")


def cmd_site(a):
    s = site()
    log(f"site file: {site_path()}")
    log(f"account: {s['account']}" + (f"  (also: {', '.join(s['other_owners'])})" if s["other_owners"] else ""))
    log(f"data repository: {data_repo(s, '<project>')}  (one per project, private)")
    log(f"public allowed: {', '.join(s['public_ok']) or 'none'}")
    log(f"manifests in the code repository: {s['manifest_dir']}/")
    log(f"stages: {s['stage_root']}/<project>/")
    log(f"fetched data over {s['big_data_gb']} GB: " + (f"under {s['big_data_dir']}/<project>/" if s["big_data_dir"]
                                                         else "no folder named; in the project's data folder"))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ghdata", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack", help="pack DATA_ROOT/DATASET into shards")
    p.add_argument("data_root"); p.add_argument("dataset"); p.add_argument("--out", required=True)
    p.add_argument("--codec", choices=["gz", "xz"], default="gz")
    p.add_argument("--target-mb", type=float, default=1024, help="packed size per shard (default 1024)")
    p.add_argument("--match", action="append",
                   help="pack only files whose path below DATASET contains this text (repeatable)")
    p.set_defaults(fn=cmd_pack)
    p = sub.add_parser("publish", help="upload a packed dataset as release assets")
    p.add_argument("stage"); p.add_argument("--repo", required=True); p.add_argument("--tag", required=True)
    p.add_argument("--manifest-dir", required=True, help="where the code keeps its manifests")
    p.set_defaults(fn=cmd_publish)
    p = sub.add_parser("fetch", help="download, check and unpack shards")
    p.add_argument("manifests", nargs="+"); p.add_argument("--dest", required=True)
    p.add_argument("--only", help="only shards holding a directory whose path contains this text")
    p.add_argument("--force", action="store_true", help="fetch again even if already here")
    p.set_defaults(fn=cmd_fetch)
    p = sub.add_parser("verify", help="compare file counts and bytes with the manifests")
    p.add_argument("manifests", nargs="+"); p.add_argument("--dest", required=True)
    p.add_argument("--only")
    p.set_defaults(fn=cmd_verify)
    p = sub.add_parser("status", help="list manifests and what is fetched")
    p.add_argument("manifest_dir"); p.add_argument("--dest", required=True)
    p.set_defaults(fn=cmd_status)
    p = sub.add_parser("site", help="what the site file says (no network)")
    p.set_defaults(fn=cmd_site)
    a = ap.parse_args(argv)
    # not set up comes first: nothing is read, written or sent before the site file is there
    if a.cmd in GATED:
        try:
            site()
        except NotSetUp as e:
            log(f"the ghdata kit is not set up ({e}): run `{SETUP}`")
            return NOT_SET_UP
    a.fn(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
