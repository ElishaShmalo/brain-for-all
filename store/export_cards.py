#!/usr/bin/env python3
"""Choose the cards the package ships, export them, and rebuild a store from the export.

    export_cards.py [--report]                  counts only, no card text
    export_cards.py --export <out dir>          the selection, in the form tools/import_store.py replays
    export_cards.py --rebuild <export dir> --db <new store>    rebuild and measure

The rule (INVENTORY.md section 9, item 1, and the builder's calls of 3 December): rule D on the eligible
cards, at least 3 meaningful links and at least 10 next-nearest neighbours, both counted among eligible
cards only. Meaningful links are depends on, specializes, generalizes, analogous to, proves, defines,
refutes, fails under, bridges to and semantic association, between live claims (not superseded),
retracted links dropped. Eligible are our digests of textbooks and of published papers. Source entries
(the map entry of a book or paper) do not count toward the rule; they ship when a shipped card cites
them or names their book or paper. Digests of a paper written by the maker or the creator count as their
own research and stay out.

Which cards are digests is read from the store itself, never from a list of project names: every card
the digest writer lands carries a source block (brain-data/tools/digest_bundle.py, source_block), and
the creator's corpus carries a source marker (the prefix of source_id) and a namespace. --report prints
the kinds and how each is recognised.

The store is opened read-only (sqlite URI mode=ro) inside one read transaction and never written. The
export cleans the text it writes (names to roles, local paths to a neutral phrase, paper digests moved
from project namespaces to one papers namespace), recomputes the content digests that cover the changed
rows, and writes one JSONL file per table as tools/export_store.py does, so the library's own
tools/import_store.py (build_db) rebuilds a store from it; --rebuild does that. Names come from a local
rule file that never enters a repository (BFA_NAME_RULES, default ~/.config/brain-for-all/names.local,
the file installer/sync_from_source.py reads).
"""

from __future__ import annotations

import argparse
import collections
import getpass
import hashlib
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

MEANINGFUL = {
    "depends_on", "specializes", "generalizes", "analogous_to", "proves", "defines",
    "refutes", "fails_under", "bridges_to", "semantic_association",
}
RESEARCH_MARKERS = ("owner", "campaign", "memory", "record")   # source_id prefixes, any namespace
RESEARCH_TOPS = ("research", "openproblems")                    # namespace first part
RESEARCH_SUBS = ("research-audits", "open-problems", "openproblems")  # namespace second part
UPSTREAM_MARKERS = ("arxiv", "doi", "urn", "own-work", "rederived", "")

# kind -> (label, how it is recognised, eligible for rule D)
KINDS = {
    "textbook": ("our textbook digests",
                 "own namespace; source_revision says 'textbook cross-reference' (digest writer, origin book)", True),
    "paper": ("our paper digests",
              "own namespace; source_id arxiv:<id>, or rederived with 'citation given' and a paper locator "
              "(origin paper). The writer files them under a project namespace; the export moves them to "
              "'<own>.papers'", True),
    "source-entry": ("our source entries",
                     "own namespace '<own>.sources': the map entry of a book or paper; ships only by closure", False),
    "web": ("our web-page digests",
            "as a paper digest, but the bundle entry's locator is a web address (origin web)", False),
    "unrefereed": ("paper digests of papers not peer reviewed",
                   "a paper digest whose paper is a preprint in store/peer_review.json, or is not listed there", False),
    "arxiv-harvest": ("arXiv-harvest cards", "namespace harvest.arxiv", False),
    "upstream": ("upstream curated corpus",
                 "any other math: namespace (the creator's areas); split below by source marker", False),
    "wikipedia": ("Wikipedia", "source marker wikipedia, any namespace", False),
    "proofwiki": ("ProofWiki", "source marker proofwiki, any namespace", False),
    "research": ("research / owner / campaign / memory / record",
                 "source marker owner*, campaign, memory, record; own namespace with source own-work "
                 "(origin claude or mine); namespaces research.*, openproblems.*, *.research-audits, "
                 "*.open-problems; digests of the maker's or the creator's own papers (by the names file)", False),
    "other": ("other", "no math: logical id (vocabulary cards, cards with no namespace), or unrecognised", False),
}
ELIGIBLE = [k for k, v in KINDS.items() if v[2]]
EXPORTABLE = ("textbook", "paper", "web")       # what --kinds may name; everything else stays out
PEER_REVIEW = REPO / "store" / "peer_review.json"
CHECK_SCRIPT = "a check script (not shipped)"
LOCAL_FILE = "a local file (not shipped)"


def default_store() -> Path | None:
    v = os.environ.get("MATHBRAIN_STORE")
    return Path(v) if v else None


def brain_root(store: Path) -> Path:
    """<root>/local/population/brain.sqlite3 -> <root> (where tools/ and src/ live)."""
    return store.resolve().parents[2]


def library_tools(root: Path):
    """The library's own export/import code and models: tokenising, the table list, build_db, digests."""
    for p in (root / "tools", root / "src"):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))
    import export_store  # noqa: E402
    import import_store  # noqa: E402
    from math_brain import models  # noqa: E402
    return export_store, import_store, models


def names_file() -> Path:
    return Path(os.environ.get("BFA_NAME_RULES") or Path.home() / ".config" / "brain-for-all" / "names.local")


def person_literals(path: Path) -> list[str]:
    """The maker's, the creator's and the family's names from the local rule file (kept in memory only)."""
    out = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#") and "|" in line:
                kind, lit = (x.strip() for x in line.split("|", 1))
                if kind in ("maker", "creator", "family") and lit:
                    out.append(lit)
    except OSError:
        pass
    return out


def marker_of(source_id: str) -> str:
    s = source_id.strip()
    if not s:
        return ""
    head = s.split(":", 1)[0]
    return head if ":" in s and re.fullmatch(r"[A-Za-z0-9_.-]+", head) else "other"


def namespace_of(logical_id: str) -> str:
    if logical_id.startswith("math:"):
        parts = logical_id.split(":")
        return parts[1] if len(parts) > 2 else ""
    return ""


def classify(meta: dict, own: str, locator: str | None = None) -> tuple[str, str]:
    """(kind, sub-kind) of one claim from its metadata. No card text is read."""
    lid = str(meta.get("logical_id") or "")
    sid = str(meta.get("source_id") or "")
    rev = str(meta.get("source_revision") or "")
    mk = marker_of(sid)
    ns = namespace_of(lid)
    top, _, rest = ns.partition(".")
    sub = rest.split(".")[0] if rest else ""
    if mk.startswith(RESEARCH_MARKERS):
        return "research", "marker " + mk.split("-")[0]
    if mk in ("wikipedia", "proofwiki"):
        return mk, ""
    if top == own:
        if mk == "own-work":
            return "research", "own work (origin claude or mine)"
        if sub == "sources":
            return "source-entry", "book" if "textbook cross-reference" in rev else "paper or web"
        if "textbook cross-reference" in rev:
            return "textbook", ""
        if mk == "arxiv":
            return "paper", "arXiv id"
        if mk == "rederived" and "citation given" in rev:
            if locator and re.match(r"https?://", locator):
                return "web", ""
            return "paper", "citation only"
        return "other", "own namespace, unrecognised source block"
    if top in RESEARCH_TOPS or top.startswith("owner") or sub in RESEARCH_SUBS:
        return "research", "research namespace"
    if top == "harvest":
        return ("arxiv-harvest", "") if sub == "arxiv" else ("other", "harvest." + sub)
    if ns:
        return "upstream", "marker " + (mk if mk in UPSTREAM_MARKERS and mk else ("none" if not mk else "other"))
    if lid.startswith("vocab."):
        return "other", "vocabulary"
    return "other", "no namespace, marker " + (mk or "none")


class Store:
    """Everything the selection needs, read in one read transaction."""

    def __init__(self, path: Path, own: str, persons: list[str]):
        self.path = path
        self.own = own
        self.conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA query_only = ON")
        self.conn.execute("BEGIN")          # one snapshot for every query that follows
        c = self.conn
        self.node_kind: dict[str, str] = {}
        self.meta: dict[str, dict] = {}      # claims: the few fields classification needs
        self.src_meta: dict[str, dict] = {}  # source nodes: bibliographic fields
        self.title: dict[str, str] = {}      # titles of our cards and of source nodes
        keep = ("logical_id", "source_id", "source_revision", "bundle_id", "bundle_entry_key")
        bib = ("authors", "title", "year", "arxiv", "doi", "venue", "key", "kind")
        for nid, kind, title, md in c.execute("SELECT id, kind, title, metadata_json FROM nodes"):
            self.node_kind[nid] = kind
            if kind == "claim":
                m = json.loads(md)
                self.meta[nid] = {k: m.get(k) for k in keep}
                if str(m.get("logical_id") or "").startswith(f"math:{own}."):
                    self.title[nid] = title
            elif kind in ("source", "external_reference"):
                m = json.loads(md)
                self.src_meta[nid] = {k: m.get(k) for k in bib}
                self.title[nid] = title
        self.retracted = {r[0] for r in c.execute("SELECT edge_id FROM edge_retractions")}
        self.successors = collections.defaultdict(set)   # old revision -> the revisions that supersede it
        self.edges = []          # (id, a, b, kind, builder-made)
        for eid, a, b, k, md in c.execute("SELECT id, source_id, target_id, kind, metadata_json FROM edges"):
            if k == "supersedes":
                if eid not in self.retracted:      # a supersedes link retracted as wrong supersedes nothing
                    self.successors[b].add(a)
                continue
            if eid in self.retracted:
                continue
            builder = k == "semantic_association" and "builder" in md and "builder" in json.loads(md)
            self.edges.append((eid, a, b, k, builder))
        self.superseded = set(self.successors)
        self.locators = self._locators()
        self.kind: dict[str, tuple[str, str]] = {
            nid: classify(m, own, self.locators.get(nid)) for nid, m in self.meta.items()
        }
        self.live = {n for n in self.meta if n not in self.superseded}
        # which source entry each of our cards digests, by locator (book or paper) or arXiv id
        self.entry_by_key: dict[str, set[str]] = collections.defaultdict(set)
        for n in self.live:
            if self.kind[n][0] == "source-entry":
                for key in self.source_keys(n):
                    self.entry_by_key[key].add(n)
        # a paper by the maker or the creator is their own research: its entry and its digests stay out
        self.own_papers = 0
        if persons:
            rx = re.compile(r"\b(?:%s)\b" % "|".join(re.escape(p) for p in persons), re.I)
            for n, (k, _) in list(self.kind.items()):
                if k not in ("paper", "web", "source-entry") or (k == "source-entry" and "book" == self.kind[n][1]):
                    continue
                entries = self.entries_for(n)
                names = [self.title.get(e, "") for e in entries] if entries else [self.title.get(n, "")]
                if any(rx.search(t) for t in names):
                    self.kind[n] = ("research", "digest of the maker's or the creator's own paper")
                    self.own_papers += 1
        # a paper digest ships only when its paper was peer reviewed (journal or proceedings); a paper not
        # yet looked up stays out until it is
        review = json.loads(PEER_REVIEW.read_text(encoding="utf-8"))
        ok = {k for k, v in review["papers"].items() if v["status"] in review["ships"]}
        self.unrefereed = collections.Counter()
        for n, (k, _) in list(self.kind.items()):
            if k != "paper":
                continue
            keys = self.source_keys(n)
            if keys & ok:
                continue
            why = "preprint" if keys & set(review["papers"]) else "not reviewed"
            self.kind[n] = ("unrefereed", why)
            if n in self.live:
                self.unrefereed[(why, ",".join(sorted(keys)) or "no key")] += 1

    def source_keys(self, nid: str) -> set[str]:
        keys = set()
        loc = self.locators.get(nid) or ""
        m = re.search(r"arxiv\.org/abs/([^\s?#]+)", loc)
        if m:
            keys.add("arxiv:" + re.sub(r"v\d+$", "", m.group(1)))
        elif re.match(r"urn:[^:]+:(book|paper):.+", loc):
            keys.add(loc)
        sid = str(self.meta.get(nid, {}).get("source_id") or "")
        if sid.startswith("arxiv:"):
            keys.add("arxiv:" + re.sub(r"v\d+$", "", sid.split(":", 1)[1]))
        return keys

    def entries_for(self, nid: str) -> set[str]:
        """Our source entries a card digests, found through its locator or arXiv id."""
        out = set()
        for key in self.source_keys(nid):
            out |= self.entry_by_key.get(key, set())
        out.discard(nid)
        return out

    def _locators(self) -> dict[str, str]:
        """Bundle-entry locators of our cards: they say which book or paper a card digests, and tell a
        paper from a web page (the digest writer puts the source in the locator, not in a cites link)."""
        want = collections.defaultdict(dict)
        for nid, m in self.meta.items():
            if str(m.get("logical_id") or "").startswith(f"math:{self.own}.") and m.get("bundle_id"):
                want[m["bundle_id"]][str(m.get("bundle_entry_key"))] = nid
        out = {}
        for bid, keys in want.items():
            row = self.conn.execute("SELECT payload_json FROM bundle_manifests WHERE id = ?", (bid,)).fetchone()
            if row is None:
                continue
            for e in json.loads(row[0]).get("entries", []):
                nid = keys.get(e.get("key"))
                if nid:
                    prov = (e.get("revision") or {}).get("provenance") or {}
                    out[nid] = str(prov.get("locator") or "")
        return out

    def head_of(self, nid: str) -> set[str]:
        """The live revisions a superseded claim's chain ends in (two or more means competing heads)."""
        seen, todo, heads = set(), [nid], set()
        while todo:
            x = todo.pop()
            if x in seen:
                continue
            seen.add(x)
            nxt = self.successors.get(x)
            if not nxt:
                heads.add(x)
            else:
                todo.extend(nxt)
        return heads


def adjacency(store: Store, universe: set[str], links: str) -> dict[str, set[str]]:
    adj: dict[str, set[str]] = collections.defaultdict(set)
    for _, a, b, k, builder in store.edges:
        if k not in MEANINGFUL or a == b or a not in universe or b not in universe:
            continue
        if links == "no-semantic" and k == "semantic_association":
            continue
        if links == "no-builder" and builder:
            continue
        adj[a].add(b)
        adj[b].add(a)
    return adj


def rule_d(store: Store, kinds: list[str], links: str = "all", n1: int = 3, n2: int = 10):
    universe = {n for n in store.live if store.kind[n][0] in kinds}
    adj = adjacency(store, universe, links)
    kept = set()
    for n in universe:
        first = adj.get(n, ())
        if len(first) < n1:
            continue
        second = set()
        for m in first:
            second |= adj[m]
        second -= first
        second.discard(n)
        if len(second) >= n2:
            kept.add(n)
    return universe, kept, adj


SCENARIOS = [
    ("shipped: textbook and paper digests", ELIGIBLE),
    ("for comparison: + source entries", ELIGIBLE + ["source-entry"]),
    ("for comparison: + arXiv harvest", ELIGIBLE + ["arxiv-harvest"]),
    ("for comparison: + upstream corpus", ELIGIBLE + ["upstream"]),
    ("29 Nov control (all but research)", [k for k in KINDS if k != "research"]),
]
LINKS = [("all", "all meaningful links"),
         ("no-builder", "without builder-made association links"),
         ("no-semantic", "without any semantic-association link")]


def report(store: Store) -> None:
    allc = collections.Counter(store.kind[n] for n in store.meta)
    live = collections.Counter(store.kind[n] for n in store.live)
    print(f"store: {len(store.meta)} claims, {len(store.live)} live (not superseded), "
          f"{len(store.edges)} non-retracted links besides supersedes, {len(store.retracted)} retracted")
    print()
    print("Kinds of card, and how each is recognised (live claims; all revisions in brackets)")
    for k, (label, how, elig) in KINDS.items():
        tot = sum(v for (kk, _), v in live.items() if kk == k)
        tot_all = sum(v for (kk, _), v in allc.items() if kk == k)
        tag = "eligible" if elig else ("ships by closure" if k == "source-entry" else "stays out")
        print(f"  {label:48s} {tot:7d} ({tot_all})  [{tag}]")
        print(f"      recognised by: {how}")
        subs = sorted(((s, v) for (kk, s), v in live.items() if kk == k and s), key=lambda x: -x[1])
        for s, v in subs:
            print(f"      {s:52s} {v:7d}")
    print()
    print("Rule D (>= 3 meaningful links, >= 10 next-nearest), counted inside each eligible set")
    for links, llabel in LINKS:
        print(f"  -- {llabel}")
        for name, kinds in SCENARIOS:
            universe, kept, adj = rule_d(store, kinds, links)
            by = collections.Counter(store.kind[n][0] for n in kept)
            lonely = sum(1 for n in kept if not (adj.get(n, set()) & kept))
            parts = ", ".join(f"{k} {by[k]}" for k in KINDS if by.get(k))
            print(f"  {name:40s} eligible {len(universe):6d}  pass {len(kept):6d}  ({parts}); "
                  f"no link to another kept card: {lonely}")
    print()
    print("Passing rule D by sub-kind (all meaningful links)")
    for name, kinds in SCENARIOS[:4]:
        _, kept, _ = rule_d(store, kinds, "all")
        by = collections.Counter(store.kind[n] for n in kept)
        print(f"  {name}: " + "; ".join(f"{k}/{s or '-'} {v}" for (k, s), v in sorted(by.items())))


def select(store: Store, kinds: list[str], links: str):
    """The kept cards and their closure: cited sources, evidence, revision heads, kept links."""
    _, kept, _ = rule_d(store, kinds, links)
    stats = collections.Counter()
    ship = set(kept)
    # current revision of each chain a kept card links to through an old revision
    for _, a, b, k, _ in store.edges:
        if a in kept and b in store.superseded and store.node_kind.get(b) == "claim":
            stats["links from kept cards to superseded revisions (dropped)"] += 1
            for h in store.head_of(b):
                if h in store.live and store.kind[h][0] in kinds and h not in ship:
                    ship.add(h)
                    stats["current revisions added"] += 1

    # sources: source / external-reference nodes and our source entries that a shipped card cites or
    # names in its locator, then what those source entries cite in turn (one more step)
    def source_like(n):
        return store.node_kind.get(n) in ("source", "external_reference") or \
            (n in store.kind and store.kind[n][0] == "source-entry")
    frontier, sources = set(ship), set()
    for _ in range(2):
        new = {e for n in frontier if n in store.kind for e in store.entries_for(n)} - ship - sources
        for _, a, b, k, _ in store.edges:
            if a in frontier and k in ("cites", "bridges_to") and source_like(b):
                for h in (store.head_of(b) if b in store.superseded else {b}):
                    if h not in ship and h not in sources and source_like(h):
                        new.add(h)
        sources |= new
        frontier = {n for n in new if n in store.kind}
    ship |= sources
    stats["sources added by closure"] = len(sources)
    ev = [(eid, cid) for eid, cid in store.conn.execute("SELECT id, claim_id FROM evidence") if cid in ship]
    ship |= {eid for eid, _ in ev}
    stats["evidence rows"] = len(ev)
    stats["kept cards"] = len(kept)
    return kept, ship, sources, stats


class Cleaner:
    """Cleans every string the export writes: local paths, names, project namespaces."""

    def __init__(self, store: Store, ship: set[str], own: str, names_path: Path):
        sys.path.insert(0, str(REPO / "installer"))
        from sync_from_source import name_rules  # noqa: E402  the package's own name -> role rules
        self.rules = name_rules(str(names_path))
        if not self.rules:
            raise SystemExit(f"no name rules in {names_path}: the export will not write names it cannot clean")
        # the family name alone (a paper cited by its author's surname) is not one person: "the author"
        for line in Path(names_path).read_text(encoding="utf-8").splitlines():
            kind, _, lit = line.partition("|")
            if kind.strip() == "family" and lit.strip():
                self.rules.append((re.compile(r"\b%s\b" % re.escape(lit.strip())), "the author", "family name alone"))
        self.counts = collections.Counter()
        home = re.escape(str(Path.home()))
        # a Windows home (C:\Users\<name>\..., either slash) is a local path too
        self.path_rx = re.compile(r"(`?)((?:~|\$HOME|\{HOME\}|%s|/Users/[^/\s`'\"]+|/home/[^/\s`'\"]+)"
                                  r"/[^\s`'\")\]]*"
                                  r"|[A-Za-z]:[\\/]+Users[\\/]+[^\\/\n`'\"]+[\\/][^\s`'\")\]]*)(`?)" % home)
        # paper digests leave their project namespaces for one papers namespace
        self.ns_map: dict[str, str] = {}
        target = f"{own}.papers"
        names = collections.Counter()
        for n in ship:
            if n in store.kind and store.kind[n][0] in ("paper", "web"):
                lid = str(store.meta[n].get("logical_id") or "")
                ns = namespace_of(lid)
                if ns and ns != target:
                    self.ns_map[ns] = target
                    names[lid.split(":", 2)[2]] += 1
        clash = sum(1 for v in names.values() if v > 1)
        if clash:
            raise SystemExit(f"{clash} paper digests share a name across project namespaces; "
                             f"the papers namespace would merge them")
        self.domain_map = {ns.split(".", 1)[1].replace("-", " "): "published papers" for ns in self.ns_map}
        ns_alt = "|".join(re.escape(ns) for ns in sorted(self.ns_map, key=len, reverse=True))
        self.ns_rx = re.compile(r"(?<![\w.-])(%s)(?![\w-])" % ns_alt) if ns_alt else None
        # bundle names of the paper digests carry the project too ("...-papers-<project>-<first>-to-<last>")
        slugs = "|".join(re.escape(ns.split(".", 1)[1]) for ns in sorted(self.ns_map, key=len, reverse=True))
        self.bundle_rx = re.compile(r"(papers)-(?:%s)-" % slugs) if slugs else None

    def _path(self, m):
        b1, p, b2 = m.group(1), m.group(2), m.group(3)
        tail = ""
        while p and p[-1] in ".,;:":
            tail, p = p[-1] + tail, p[:-1]
        script = "/checks/" in p or "/audits/" in p or re.search(r"\.(py|jl|ipynb|sh|m|nb|wl)$", p)
        self.counts["local path -> " + ("check script" if script else "local file")] += 1
        word = CHECK_SCRIPT if script else LOCAL_FILE
        return (word if (b1 and b2) else b1 + word + b2) + tail

    def text(self, s: str, field: str = "") -> str:
        if field == "domain" and s in self.domain_map:
            self.counts["domain of a paper digest -> 'published papers'"] += 1
            return self.domain_map[s]
        out = self.path_rx.sub(self._path, s)
        if self.ns_rx is not None:
            out, n = self.ns_rx.subn(lambda m: self.ns_map[m.group(1)], out)
            self.counts["project namespace -> papers namespace"] += n
            out, n = self.bundle_rx.subn(r"\1-", out)
            self.counts["project in a bundle name dropped"] += n
        for rx, rep, what in self.rules:
            out, n = rx.subn(rep, out)
            if n:
                self.counts["name -> role: " + what] += n
        return out

    def value(self, v, field: str = ""):
        if isinstance(v, str):
            return self.text(v, field)
        if isinstance(v, dict):
            return {k: self.value(x, k) for k, x in v.items()}
        if isinstance(v, list):
            return [self.value(x, field) for x in v]
        return v


def clean_rows(store: Store, ship: set[str], full: set[str], cleaner: Cleaner | None, models):
    """Yield (table, row dict) for every shipped row, cleaned, with the digests that cover it recomputed."""
    c = store.conn
    stats = collections.Counter()
    new_bundle_digest: dict[str, str] = {}

    def js(text, field=""):
        v = json.loads(text)
        return v if cleaner is None else cleaner.value(v, field)

    out = collections.defaultdict(list)
    # bundle manifests first: their new digests go into the members' metadata
    for row in c.execute("SELECT * FROM bundle_manifests ORDER BY id"):
        if row["id"] not in full:
            continue
        r = dict(row)
        if cleaner is not None:
            r["id"] = cleaner.text(r["id"])
        payload = json.loads(r["payload_json"])
        rels = payload.get("relations", [])
        kept_rels = [x for x in rels if not (isinstance(x.get("target"), dict)
                                            and x["target"].get("scope") == "existing_node"
                                            and x["target"].get("value") not in ship)]
        stats["bundle relations to cards that do not ship (dropped)"] += len(rels) - len(kept_rels)
        payload["relations"] = kept_rels
        if cleaner is not None:
            payload = cleaner.value(payload)
        r["payload_json"] = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        digest = models.content_hash(payload)
        if digest != r["digest"]:
            stats["bundle manifests changed"] += 1
            new_bundle_digest[r["digest"]] = digest
        r["digest"] = digest
        out["bundle_manifests"].append(r)
    for row in c.execute("SELECT * FROM bundle_members ORDER BY bundle_id, entry_key"):
        if row["bundle_id"] in full:
            r = dict(row)
            if cleaner is not None:
                r["bundle_id"], r["entry_key"] = cleaner.text(r["bundle_id"]), cleaner.text(r["entry_key"])
            out["bundle_members"].append(r)
    for row in c.execute("SELECT * FROM nodes ORDER BY id"):
        if row["id"] not in ship:
            continue
        r = dict(row)
        md = js(r["metadata_json"])
        if md.get("bundle_digest") in new_bundle_digest:
            md["bundle_digest"] = new_bundle_digest[md["bundle_digest"]]
        if cleaner is not None:
            r["title"], r["body"] = cleaner.text(r["title"]), cleaner.text(r["body"])
        r["metadata_json"] = json.dumps(md, ensure_ascii=False, sort_keys=True)
        node = models.GraphNode(id=r["id"], kind=models.NodeKind(r["kind"]), title=r["title"], body=r["body"],
                                metadata=md, created_at=r["created_at"])
        digest = node.digest()
        if digest != r["digest"]:
            stats["node rows changed"] += 1
        r["digest"] = digest
        out["nodes"].append(r)
    for row in c.execute("SELECT * FROM claims ORDER BY id"):
        if row["id"] not in ship:
            continue
        r = dict(row)
        payload = js(r["payload_json"])
        r["payload_json"] = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        p = dict(payload)
        p["kind"], p["status"] = models.ClaimKind(p["kind"]), models.RecordStatus(p["status"])
        p["assumptions"] = tuple(p["assumptions"])
        digest = models.Claim(**p).digest()
        if digest != r["digest"]:
            stats["claim rows changed"] += 1
        r["digest"] = digest
        out["claims"].append(r)
    for row in c.execute("SELECT * FROM edges ORDER BY id"):
        if row["id"] in store.retracted or row["source_id"] not in ship or row["target_id"] not in ship:
            continue
        r = dict(row)
        md = js(r["metadata_json"])
        if cleaner is not None:
            r["rationale"] = cleaner.text(r["rationale"])
        r["metadata_json"] = json.dumps(md, ensure_ascii=False, sort_keys=True)
        edge = models.GraphEdge(id=r["id"], source_id=r["source_id"], target_id=r["target_id"],
                                kind=models.EdgeKind(r["kind"]), rationale=r["rationale"], weight=r["weight"],
                                metadata=md, created_at=r["created_at"])
        digest = edge.digest()
        if digest != r["digest"]:
            stats["edge rows changed"] += 1
        r["digest"] = digest
        out["edges"].append(r)
    for row in c.execute("SELECT * FROM evidence ORDER BY id"):
        if row["id"] not in ship or row["claim_id"] not in ship:
            continue
        r = dict(row)
        payload = js(r["payload_json"])
        r["payload_json"] = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        p = dict(payload)
        p["kind"] = models.EvidenceKind(p["kind"])
        p["limitations"] = tuple(p["limitations"])
        digest = models.Evidence(**p).digest()
        if digest != r["digest"]:
            stats["evidence rows changed"] += 1
        r["digest"] = digest
        out["evidence"].append(r)
    for row in c.execute("SELECT * FROM claim_provenance ORDER BY claim_id"):
        if row["claim_id"] in ship:
            r = dict(row)
            out["claim_provenance"].append({k: (cleaner.text(v) if cleaner and isinstance(v, str) else v)
                                            for k, v in r.items()})
    out["schema_meta"] = [dict(r) for r in c.execute("SELECT * FROM schema_meta ORDER BY version")]
    return out, stats


def write_export(store: Store, args) -> int:
    root = brain_root(store.path)
    export_store, _, models = library_tools(root)
    out = args.export.resolve()
    if out == REPO or REPO in out.parents:
        raise SystemExit(f"refusing to write inside the repository ({REPO}); choose a folder outside it")
    if out.exists() and any(out.iterdir()) and not (out / "MANIFEST.json").exists():
        raise SystemExit(f"{out} is not empty and holds no earlier export; choose an empty folder")
    kinds = args.kinds
    kept, ship, sources, stats = select(store, kinds, args.links)
    claims_shipped = {n for n in ship if store.node_kind.get(n) == "claim"}
    bad = collections.Counter(store.kind[n][0] for n in claims_shipped
                              if store.kind[n][0] not in EXPORTABLE + ("source-entry",))
    # bundles: a manifest holds every entry of its bundle, so one ships only when all its members do
    members = collections.defaultdict(set)
    for bid, nid in store.conn.execute("SELECT bundle_id, node_id FROM bundle_members"):
        members[bid].add(nid)
    touched = {b for b, ns in members.items() if ns & ship}
    full = set() if args.no_bundles else {b for b in touched if members[b] <= ship}
    stats["bundles touched"], stats["bundles shipped whole"] = len(touched), len(full)

    cleaner = None if args.raw else Cleaner(store, ship, args.own_namespace, names_file())
    rows, row_stats = clean_rows(store, ship, full, cleaner, models)
    stats.update(row_stats)

    spellings = export_store.home_spellings()
    texts, home_hits, private_hits = {}, 0, 0
    for table, keys in sorted(export_store.TABLES.items()):
        lines = []
        for r in rows.get(table, []):
            d = {}
            for k, v in r.items():
                t = export_store.tokenise(v, spellings)
                if isinstance(t, str):
                    home_hits += "{HOME" in t
                    private_hits += export_store.PRIVATE_TOKEN_PREFIX in t
                d[k] = t
            lines.append(json.dumps(d, sort_keys=True, ensure_ascii=False) + "\n")
        texts[table] = "".join(lines)   # tables the selection does not carry are written empty
    counts = {t: x.count("\n") for t, x in texts.items()}
    out.mkdir(parents=True, exist_ok=True)
    parts = {}
    for table, text in texts.items():
        files = export_store.split_parts(table, text)
        for old in export_store.table_files(table, out):
            if old.name not in files:
                old.unlink()
        for name, t in files.items():
            (out / name).write_text(t, encoding="utf-8", newline="\n")
        if len(files) > 1:
            parts[table] = list(files)
    manifest = {
        "source": "a subset of the population store (store/export_cards.py)",
        "selection": {"rule": "D: >= 3 meaningful links and >= 10 next-nearest neighbours among eligible cards",
                      "kinds": kinds, "links": args.links, "cleaned": cleaner is not None,
                      "bundles": "none" if args.no_bundles else "whole bundles only, relations to unshipped cards dropped"},
        "path_tokens": {export_store.HOME_TOKEN: "the exporting machine's home directory, before a path separator",
                        export_store.HOME_KEY_TOKEN: "that home as a project key"},
        "counts": counts,
        "digests": {t: hashlib.sha256(x.encode("utf-8")).hexdigest() for t, x in sorted(texts.items())},
    }
    if parts:
        manifest["parts"] = parts
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                                       encoding="utf-8", newline="\n")
    unresolved, sections = write_sources(store, kept, ship, out / "SOURCES.md", cleaner)
    home, user = str(Path.home()), getpass.getuser()
    leaks = collections.Counter()
    for p in out.iterdir():
        if p.is_file():
            t = p.read_text(encoding="utf-8", errors="replace")
            leaks["home path"] += t.count(home)
            leaks["/Users/"] += t.count("/Users/")
            leaks["Windows home"] += len(re.findall(r"[A-Za-z]:[\\/]+Users[\\/]+", t))
            leaks["user name"] += len(re.findall(r"(?<![A-Za-z])" + re.escape(user) + r"(?![A-Za-z])", t))
    print(f"wrote {sum(counts.values())} rows to {out}")
    for t in sorted(counts):
        if counts[t]:
            print(f"  {t:24s} {counts[t]:7d}")
    for k, v in sorted(stats.items()):
        print(f"  {k}: {v}")
    print("  shipped claims by kind: " + ", ".join(
        f"{k} {v}" for k, v in collections.Counter(store.kind[n][0] for n in claims_shipped).most_common()))
    print(f"  kinds that may not ship among shipped claims: {dict(bad) or 0}")
    if cleaner is not None:
        print("  cleaning:")
        for k, v in sorted(cleaner.counts.items()):
            print(f"      {k}: {v}")
    print(f"  values still carrying a home token: {home_hits}; a private-name token: {private_hits}")
    print("  SOURCES.md: " + ", ".join(f"{k} {v}" for k, v in sections.items()))
    print(f"  kept cards whose source resolves to no line of SOURCES.md: {sum(unresolved.values())}")
    for key, v in unresolved.most_common():
        print(f"      {key}: {v}")
    print(f"  in the written files: {dict(leaks)}")
    print(f"  size on disk: {sum(p.stat().st_size for p in out.iterdir() if p.is_file()) / 1e6:.1f} MB")
    return 0


def bib_line(store: Store, nid: str) -> tuple[str, str]:
    """(section, line) for one source; bibliographic fields only."""
    if nid in store.kind:      # our source entry: its name is "Author(s) (year): Title, edition"
        return ("Books" if store.kind[nid][1] == "book" else "Papers"), store.title.get(nid, "").strip()
    m = store.src_meta.get(nid, {})
    title = str(m.get("title") or store.title.get(nid, "")).strip()
    auth = m.get("authors")
    if isinstance(auth, list):
        auth = ", ".join(str(a) for a in auth)
    bits = [str(auth).strip()] if auth else []
    if m.get("year"):
        bits.append(f"({m['year']})")
    line = (" ".join(bits) + ": " if bits else "") + title
    ids = [f"arXiv:{m['arxiv']}" if m.get("arxiv") and "arxiv" not in title.lower() else "",
           f"doi:{m['doi']}" if m.get("doi") else ""]
    ids = [i for i in ids if i]
    if ids:
        line += " [" + ", ".join(ids) + "]"
    return "Other works", line


def write_sources(store: Store, kept: set[str], ship: set[str], path: Path, cleaner: Cleaner | None):
    """SOURCES.md: the books and papers the shipped cards digest, then those they only cite."""
    digest_kinds = ("textbook", "paper", "web")
    shipped_sources = {n for n in ship if store.node_kind.get(n) in ("source", "external_reference")
                       or (n in store.kind and store.kind[n][0] == "source-entry")}
    digested, cited_by = set(), collections.defaultdict(set)
    for n in ship:
        if n in store.kind and store.kind[n][0] in digest_kinds:
            digested |= store.entries_for(n)
    for _, a, b, k, _ in store.edges:
        if a in ship and b in shipped_sources and k in ("cites", "bridges_to"):
            cited_by[a].add(b)
    cited = {b for bs in cited_by.values() for b in bs}
    sections = collections.defaultdict(set)
    for s in shipped_sources:
        if s not in digested and s not in cited:
            continue           # a map entry with no shipped card behind it is not listed
        kind, line = bib_line(store, s)
        if cleaner is not None:
            line = cleaner.text(line)
        sec = (kind + " digested") if s in digested else \
            ("Other works the shipped cards cite" if kind == "Other works" else kind + " cited by the shipped cards")
        if line:
            sections[sec].add(line)
    unresolved = collections.Counter()
    for n in kept:
        if cited_by.get(n) or store.entries_for(n) & ship:
            continue
        sid = str(store.meta[n].get("source_id") or "")
        if sid.startswith("arxiv:"):
            sections["Papers named only by the cards' source field"].add("arXiv:" + sid.split(":", 1)[1])
        else:
            unresolved[",".join(sorted(store.source_keys(n))) or store.kind[n][0] + ", no locator"] += 1
    order = ("Books digested", "Papers digested", "Papers named only by the cards' source field",
             "Books cited by the shipped cards", "Papers cited by the shipped cards", "Other works the shipped cards cite")
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write("# Sources\n\nThe books and papers behind the shipped cards.\n")
        for sec in order:
            if sections.get(sec):
                f.write(f"\n## {sec}\n\n")
                for line in sorted(sections[sec], key=str.lower):
                    f.write(f"- {line}\n")
    return unresolved, {s: len(sections[s]) for s in order if sections.get(s)}


def rebuild(args) -> int:
    src = args.rebuild.resolve()
    db = args.db.resolve()
    if db.exists():
        raise SystemExit(f"{db} exists; choose a new path")
    store_path = (args.store or default_store())
    if store_path is None:
        raise SystemExit("name the live store with --store (or MATHBRAIN_STORE) so the library's code can be found")
    export_store, import_store, _ = library_tools(brain_root(Path(store_path)))
    spellings = export_store.home_spellings(args.home)
    rows = {}
    for table in export_store.TABLES:
        text = export_store.read_table(table, src)
        rows[table] = [{k: export_store.detokenise(v, spellings) for k, v in json.loads(line).items()}
                       for line in text.splitlines() if line.strip()]
    db.parent.mkdir(parents=True, exist_ok=True)
    import_store.build_db(db, rows)          # the library's own replay: schema, inserts, foreign-key check
    nodes_bad, manifests_bad = import_store.digest_failures(db)
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    counts = {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in export_store.TABLES}
    fk = conn.execute("PRAGMA foreign_key_check").fetchall()
    kinds = collections.Counter()
    for md, in conn.execute("SELECT metadata_json FROM nodes WHERE kind = 'claim'"):
        kinds[classify(json.loads(md), args.own_namespace)[0]] += 1
    conn.close()
    print(f"rebuilt {db}: {db.stat().st_size / 1e6:.1f} MB")
    for t in sorted(counts):
        if counts[t]:
            print(f"  {t:24s} {counts[t]:7d}")
    print(f"  foreign-key problems: {len(fk)}; digests failing: {len(nodes_bad)} nodes, {len(manifests_bad)} bundles")
    print(f"  claims by kind (reclassified in the rebuilt store): {dict(kinds)}")
    print(f"  kinds that may not ship: {sum(v for k, v in kinds.items() if k not in EXPORTABLE + ('source-entry',))}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--report", action="store_true", help="counts only (the default)")
    mode.add_argument("--export", type=Path, metavar="DIR", help="write the selection to DIR (outside the repository)")
    mode.add_argument("--rebuild", type=Path, metavar="DIR", help="rebuild a store from the export in DIR")
    ap.add_argument("--db", type=Path, help="with --rebuild: the new store's path")
    ap.add_argument("--store", type=Path, help="the population store (default: $MATHBRAIN_STORE)")
    ap.add_argument("--own-namespace", default="masters", help="the namespace the digest writer files our cards under")
    ap.add_argument("--kinds", default=",".join(ELIGIBLE),
                    help="with --export: the eligible kinds, among %s (default: %%(default)s)" % ", ".join(EXPORTABLE))
    ap.add_argument("--links", choices=[x for x, _ in LINKS], default="all", help="with --export: which links count")
    ap.add_argument("--no-bundles", action="store_true", help="with --export: leave the bundle tables out")
    ap.add_argument("--raw", action="store_true",
                    help="with --export: skip the cleaning (for comparison only; such an export may not ship)")
    ap.add_argument("--home", help="with --rebuild: the home put back for the path tokens (default: this one)")
    args = ap.parse_args()
    if args.rebuild:
        if not args.db:
            ap.error("--rebuild needs --db")
        return rebuild(args)
    store_path = args.store or default_store()
    if store_path is None or not Path(store_path).exists():
        ap.error("no store: pass --store or set MATHBRAIN_STORE")
    args.kinds = [k.strip() for k in args.kinds.split(",") if k.strip()]
    bad = [k for k in args.kinds if k not in EXPORTABLE]
    if args.export and bad:
        ap.error(f"only {', '.join(EXPORTABLE)} may be exported; refused: {', '.join(bad)}")
    store = Store(Path(store_path).resolve(), args.own_namespace, person_literals(names_file()))
    try:
        if args.export:
            return write_export(store, args)
        print(f"digests of the maker's or the creator's own papers set aside as research: {store.own_papers}")
        for (why, key), v in sorted(store.unrefereed.items()):
            print(f"paper digests set aside, {why}: {key} ({v})")
        report(store)
        return 0
    finally:
        store.conn.rollback()
        store.conn.close()


if __name__ == "__main__":
    sys.exit(main())
