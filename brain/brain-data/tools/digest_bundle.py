#!/usr/bin/env python3
"""digest_bundle.py - write /digest's draft bundles for the math store (spec mathbrain-draft-v1), check them (Claude's
entries go into the same bundle and land at once, marked unaudited), and keep the library's Digest checklists and
rows. Standard library only.

Modelled on the creator's literature_to_drafts.py (framework/dreaming): entries in the store's draft form, written under a
.part name and renamed whole (os.replace) only when complete, at most 200 entries a file, a new file name for every
rebuild (his ledger remembers every name it has seen, rejected ones included). It differs where his script cannot serve
/digest: his namespace is fixed to harvest.arxiv.<domain> (:149), his relations are always [] (:166), his kinds are
concept or definition only (:151), and he files only CC-licensed papers (:104-109).

The form is the final export's (redo plan v2 B3-B4d; the exporter is B4's layout.py 57d9f1cb + export.py 345c0304, with
B4d's title prefix): a plain name as the title; the claim as the statement's first sentence; a status label where the
export puts one; the citation [<source title>, <section, number, page>] at the end for a book card, at the head for a
paper card; the namespace masters.<area> for a book card, masters.sources for a source, masters.<project> for paper,
web and own-work cards; links mapped to his edge kinds, one edge per pair, written from the side that lands later.

    digest_bundle.py build  --drafts DIR --digest D_FILE --unit ch12 --date 2026-11-23 [--map] [--store S] [--ledger L]
                            [--inbox DIR] [--bundles DIR] [--sources TSV] [--dry]
    digest_bundle.py check  FILE...                          the bundle rules; exit 1 on any error
    digest_bundle.py pass   FILE.json.pending --key K --label "STATUS: checked (Audited <date> by ...)."
    digest_bundle.py release FILE.json.pending [--bundles DIR] [--ledger L]     rename to .json once every label is set
                            (pass and release serve only a bundle someone renamed to .json.pending to hold it back;
                            build writes none since 10 Dec 2026)
    digest_bundle.py landed FILE [--ledger L] [--bundles DIR]  after a run: the file's ledger line -> landed.jsonl
    digest_bundle.py lookup TARGET... [--store S]           a node id (or prefix), logical id or name -> logical id, head
    digest_bundle.py areas                                  the book areas in use (a new book picks one)
    digest_bundle.py reads-missing [--bundles DIR]          landed audited Claude entries with no reads.log line
    digest_bundle.py tick   --digest D_FILE --item "Ch. 12" --note "(2026-11-23, 8 entries: bundle_...json)" [--partial]
    digest_bundle.py row    --digest D_FILE [--sources TSV]  add or refresh the book's sources.tsv row from D_FILE

A draft is one Markdown file per card, <id>.md, in the masters brain's card form with three changes: `name:` (the plain
name, the store's title), `claim:` (the claim, the statement's first sentence; not for a source) and links whose target
is a draft id of this chapter, a node id or its first characters (claim_0f1bbc94), a logical id
(math:<namespace>:<name>) or a logical name that is unique in the store. See SKILL.md for the fields.
The store is only read (sqlite mode=ro). Paths default to ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data and ~/Brain/math-brain-ours.
"""
import argparse
import collections
import json
import os
import re
import sqlite3
import sys
import unicodedata

HOME = os.path.expanduser("~")
BRAIN_DATA = os.environ.get("BRAIN_DATA") or os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}", "brain-data")
OURS = os.environ.get("MATH_BRAIN_OURS") or os.path.join(HOME, "{{BRAIN_PARENT}}", "{{BRAIN_NAME}}")
STORE = os.environ.get("MATHBRAIN_STORE") or os.path.join(OURS, "local", "population", "brain.sqlite3")
CONTRIBUTOR = "masters-brain"                   # the inbox folder, as the export and D2/D4 use it
SPEC = "mathbrain-draft-v1"
MAX_ENTRIES = 200                               # BUNDLE_SPEC "A bundle holds at most 200 entries"
TITLE_MAX = 200                                 # his renderer's legacy-title limit (rendering.py:33; plan B4d)
IDENT = re.compile(r"[a-z0-9][a-z0-9.\-/]{0,255}\Z")   # his IDENTIFIER_RE (overlay.py:38) less "_": our kebab rule
LICENSES = ("cc-by-sa", "cc-by", "cc0", "apache-2.0", "gfdl", "public-domain", "mit", "arxiv-nonexclusive",
            "owner-own-work")                   # BUNDLE_SPEC rule 4
REL_KINDS = ("depends_on", "defines", "proves", "refutes", "generalizes", "specializes", "analogous_to", "cites",
             "semantic_association")             # BUNDLE_SPEC rule 6
SEM = "semantic_association"
# our relation -> (his kind, direction): layout.py REL_MAP (B4's copy :125-133); anything else is semantic_association
REL_MAP = {"uses": ("depends_on", "fwd"), "used_by": ("depends_on", "rev"), "cites": ("cites", "fwd"),
           "refutes": ("refutes", "fwd"), "derives": ("proves", "fwd"), "generalizes": ("generalizes", "fwd"),
           "special_case_of": ("specializes", "fwd"), "analogous_to": ("analogous_to", "sym"),
           "mentions": ("cites", "fwd"), "contradicts": ("refutes", "fwd")}
# contradicts is written as refutes from this bundle's card (the later one), as the store holds a contradiction; fails_under
# and distinct_from have no bundle kind and are not written as semantic_association, which would drop their sign: they go
# to the link-round file beside the inbox (link-round-staged.jsonl), fails_under turned to the store's direction (the
# claim fails under the condition the pitfall or mistake card states), for a link round to write (the creator's answer, 13 Dec 2026)
STAGED_RELS = ("fails_under", "distinct_from")
DIRECTIONAL = {"depends_on", "cites", "refutes", "proves"}
SYMMETRIC = {"analogous_to", SEM}
FOLD_ORDER = ("refutes", "proves", "depends_on", "cites", "generalizes", "specializes", "analogous_to")
UNAUDITED = "own-work draft; unaudited"
# The words a draft may use (S5b fix round, rows 1(a), 3(a), 3(e)); anything else is refused, never guessed.
ORIGINS = ("book", "paper", "web", "claude", "mine")
KINDS = ("theorem", "lemma", "definition", "equation", "model", "concept", "result", "derivation", "method", "question",
         "attempt", "mistake", "observation", "source")
STATUSES = ("established", "literature", "provisional", "checked", "open", "refuted")
RELATIONS = ("uses", "used_by", "supports", "contradicts", "refutes", "generalizes", "special_case_of", "analogous_to",
             "distinct_from", "fails_under", "cites", "answers", "derives", "reduces_to", "part_of", "has_part", "about",
             "subject_of", "supersedes", "related")       # the masters vocabulary (BRAIN.md "Links"); his words are refused
PASS_LABEL = re.compile(r"STATUS: (checked|established|literature) \(Audited .+\)\.?\Z", re.S)   # row 1(d)
# a [[...]] in running text is a link only when it has a target's form (row 4): a draft id is checked by the caller
LINK_FORM = re.compile(r"claim_[0-9a-f]{4,}|math:[a-z0-9._/\-]+:[a-z0-9._/\-]+|[a-z0-9]+(?:[.-][a-z0-9]+)+\Z")
PREFIX = {"attempt": "Attempt on ", "mistake": "Mistake about ", "refuted": "Refuted claim about ",
          "withdrawn": "Withdrawn claim about "}   # plan v2 2.3, decided 2026-11-21 23:40/23:55; B4d
# Namespace areas of the books mapped before the move (layout.py BOOK_FIELD, B4's copy :111-122). A book mapped later
# records its area in its Digest file ("Area: `<area>`"), so every chapter of it gets the same namespace.
BOOK_FIELD = {
    "alligood-sauer-yorke-chaos": "dynamical-systems", "arveson-spectral-theory": "functional-analysis",
    "axler-linear-algebra-done-right": "linear-algebra", "ballentine-qm-modern-development": "quantum-mechanics",
    "berlyand-jabin-mathematics-deep-learning": "machine-learning", "blitzstein-hwang-probability": "probability",
    "bredon-topology-geometry": "topology", "bressan-functional-analysis": "functional-analysis",
    "burns-gidea-differential-geometry-topology": "differential-geometry", "carter-visual-group-theory": "algebra",
    "durrett-probability": "probability", "feynman-hibbs-path-integrals": "quantum-mechanics",
    "fisher-complex-variables": "complex-analysis", "gatheral-volatility-surface": "mathematical-finance",
    "goldenfeld-phase-transitions-rg": "statistical-mechanics", "griffiths-intro-electrodynamics": "electrodynamics",
    "ivancevic-applied-differential-geometry": "differential-geometry",
    "katok-hasselblatt-dynamical-systems": "dynamical-systems", "kauffman-knots-and-physics": "knot-theory",
    "knill-probability-stochastic-processes": "probability", "lancaster-blundell-general-relativity": "general-relativity",
    "lancaster-blundell-qft": "quantum-field-theory", "landau-lifshitz-classical-fields": "classical-field-theory",
    "logan-applied-pdes": "pde", "lyons-peres-trees-networks": "probability", "morris-topology-without-tears": "topology",
    "needham-visual-complex-analysis": "complex-analysis", "phillips-intro-qm": "quantum-mechanics",
    "pugh-real-mathematical-analysis": "real-analysis", "royden-fitzpatrick-real-analysis": "real-analysis",
    "rudin-real-complex-analysis": "real-analysis", "sethna-entropy-order-parameters": "statistical-mechanics",
    "shankar-principles-qm": "quantum-mechanics", "shreve-stochastic-calculus-finance-2": "stochastic-calculus",
    "stein-shakarchi-complex-analysis": "complex-analysis", "stein-shakarchi-fourier-analysis": "fourier-analysis",
    "strang-linear-algebra-applications": "linear-algebra", "strauss-pde-introduction": "pde",
    "zangwill-modern-electrodynamics": "electrodynamics",
}


class Refused(Exception):
    pass


# ----------------------------------------------------------------------------------------------- drafts
def _unquote(v):
    """A double-quoted front-matter value, unescaped as brain.py did (layout.py _bp_unquote)."""
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] == '"':
        out, i, s = [], 0, v[1:-1]
        while i < len(s):
            if s[i] == "\\" and i + 1 < len(s):
                out.append({"n": "\n", "t": "\t"}.get(s[i + 1], s[i + 1]))
                i += 2
                continue
            out.append(s[i])
            i += 1
        return "".join(out)
    return v


def parse_draft(path):
    """One card draft: front matter, sections in order (the text before the first heading is "_lead"), link lines."""
    text = open(path, encoding="utf-8").read()
    lines_all = text.split("\n")
    if not lines_all or lines_all[0].rstrip("\r") != "---":
        raise Refused("%s: no front matter (the file starts with a line '---')" % path)
    close = next((i for i in range(1, len(lines_all)) if lines_all[i].rstrip("\r") == "---"), None)
    if close is None:      # row 3(c): the front matter ends at a line that is exactly '---', never inside a value
        raise Refused("%s: the front matter has no closing line '---'" % path)
    fmtext, body = "\n".join(lines_all[1:close]), "\n".join(lines_all[close + 1:])
    fm = {}
    for line in fmtext.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        m = re.match(r"^([a-z_]+):(?:\s+(.*)|\s*)$", line)
        if not m:
            raise Refused("%s: front-matter line not understood (write 'key: value'): %r" % (path, line[:60]))
        if m.group(1) in fm:
            raise Refused("%s: front-matter key %s given twice" % (path, m.group(1)))
        fm[m.group(1)] = (m.group(2) or "").strip()
    def lval(k):
        v = fm.get(k, "").strip()
        return [x.strip().strip('"') for x in v[1:-1].split(",") if x.strip()] if v.startswith("[") else ([v] if v else [])
    sections, cur, buf = [], "_lead", []
    for line in body.splitlines():
        m = re.match(r"^## (.+?)\s*$", line)
        if m:
            sections.append((cur, "\n".join(buf).strip()))
            cur, buf = m.group(1), []
        else:
            buf.append(line)
    sections.append((cur, "\n".join(buf).strip()))
    links = []
    links_text = dict(sections).get("Links", "")
    for line in links_text.splitlines():          # row 3(d): every non-blank line under ## Links must be a link line
        if not line.strip():
            continue
        m = re.match(r"^- ([a-z_]+):\s*\[\[([^\]]+)\]\](.*)$", line)
        if not m:
            raise Refused("%s: a line under ## Links is not '- <relation>: [[<target>]] — <note>': %r" % (path, line[:80]))
        if m.group(1) not in RELATIONS:           # row 3(e)
            raise Refused("%s: relation %r is not one of the draft's words (%s); his edge kinds are not written here"
                          % (path, m.group(1), ", ".join(RELATIONS)))
        links.append((m.group(1), m.group(2).split("|")[0].strip(), re.sub(r"^[—–-]\s*", "", m.group(3).strip())))
    for k in ("name", "claim", "label", "source"):
        raw = fm.get(k, "").strip()
        # an unpaired backslash before a letter (a doubled one, \\sum, is the escaped form and lands as \sum)
        esc = (re.search(r"(?<!\\)(?:\\\\)*(\\[A-Za-z]+)", raw[1:-1])
               if len(raw) >= 2 and raw[0] == raw[-1] == '"' else None)
        if esc:    # 10 Dec 2026: a quoted value is unescaped, so LaTeX in it lands broken (\sum as sum, \nu as a new line)
            raise Refused("%s: %s: a backslash in a double-quoted value is an escape, so %s would lose its backslash; "
                          "write the value without the quotes, or double each backslash" % (path, k, esc.group(1)))
    d = {k: _unquote(fm.get(k, "")) for k in ("id", "name", "claim", "kind", "status", "origin", "source", "created",
                                              "label", "library")}
    # supersedes: (fix round 4) absent or empty: not a correction; `true` in any case, unquoted; or a logical id
    # math:<namespace>:<name>, bare or in double quotes. Any other value is refused, never read as "not a correction".
    sup_raw = fm.get("supersedes", "").strip()
    sup_lid = _unquote(sup_raw) if sup_raw.startswith("math:") or (sup_raw.startswith('"') and sup_raw.endswith('"')) else ""
    if sup_raw and sup_raw.lower() != "true" and not re.fullmatch(r"math:[a-z0-9._/\-]+:[a-z0-9._/\-]+", sup_lid):
        raise Refused("%s: supersedes: %r is not one of the accepted forms: true, or a logical id "
                      "math:<namespace>:<name> (bare or in double quotes); leave it out for a new entry" % (path, sup_raw))
    d.update({"project": lval("project"), "sections": [(n, t) for n, t in sections if n != "Links"], "links": links,
              # supersedes: true, or the logical id it supersedes (needed when the name is in more than one namespace)
              "supersedes": bool(sup_raw), "supersedes_lid": sup_lid or None,
              "withdrawn": fm.get("withdrawn", "").lower() == "true",
              "path": path})
    return d


def section(card, name):
    for n, t in card["sections"]:
        if n == name:
            return t
    return None


# ----------------------------------------------------------------------------------------------- the store (read only)
class Store:
    def __init__(self, path):
        self.path = path
        self.db = None
        if path and os.path.exists(path):
            self.db = sqlite3.connect("file:%s?mode=ro" % path, uri=True)

    def heads(self):
        """{logical id: (head node id, title)}: the node of each logical id that no supersedes edge retires."""
        if not hasattr(self, "_heads"):
            self._heads = {}
            if self.db:
                retired = {r[0] for r in self.db.execute("select target_id from edges where kind='supersedes'")}
                for nid, title, meta in self.db.execute("select id, title, metadata_json from nodes where kind='claim'"):
                    lid = json.loads(meta or "{}").get("logical_id")
                    if lid and nid not in retired:
                        self._heads[lid] = (nid, title)
        return self._heads

    def head_meta(self, lid):
        """The metadata of the current revision of a logical id ({} when it is not in the store)."""
        h = self.heads().get(lid)
        if not h or not self.db:
            return {}
        row = self.db.execute("select metadata_json from nodes where id = ?", (h[0],)).fetchone()
        return json.loads(row[0] or "{}") if row else {}

    def resolve(self, target):
        """A link target -> (logical id, title of its current revision); None when it is not in the store."""
        h = self.heads()
        if target.startswith("math:"):
            return (target, h[target][1]) if target in h else None
        if target.startswith("claim_") and self.db:
            rows = self.db.execute("select metadata_json from nodes where id like ?", (target + "%",)).fetchall()
            lids = {json.loads(m or "{}").get("logical_id") for (m,) in rows}
            if len(lids) == 1:
                lid = lids.pop()
                return (lid, h[lid][1]) if lid in h else None
            if len(lids) > 1:
                raise Refused("node id prefix %s fits %d cards; give more characters" % (target, len(lids)))
            return None
        hits = [l for l in h if l.rsplit(":", 1)[-1] == target]
        if len(hits) > 1:
            raise Refused("logical name %s is in %d namespaces (%s); give the logical id" % (target, len(hits), ", ".join(hits)))
        return (hits[0], h[hits[0]][1]) if hits else None


def plain_name(title):
    """A card's name in prose: its title without "Open problem: " or a warning prefix (plan B4: the B3 name)."""
    for p in ("Open problem: ",) + tuple(PREFIX.values()):
        if title.startswith(p):
            return title[len(p):]
    return title


# ----------------------------------------------------------------------------------------------- the Digest file (D)
def read_digest(path):
    """The book's Digest file: its source card, logical id, library id and area, and its checklist lines."""
    text = open(path, encoding="utf-8").read()
    head = text.split("\n- [", 1)[0]
    card = re.search(r"card `([^`]+)`", head)
    lid = re.search(r"\((math:[a-z0-9.\-]+:[a-z0-9.\-]+)\)", head)
    lib = re.search(r"library id `([^`]+)`", head)
    area = re.search(r"Area: `([a-z0-9\-]+)`", head)
    if not (card and lid and lib):
        raise Refused("%s: the header does not name the card, its logical id and the library id" % path)
    items = [l for l in text.split("\n") if re.match(r"^- \[[ xX]\] ", l)]
    return {"card": card.group(1), "logical_id": lid.group(1), "library": lib.group(1),
            "area": area.group(1) if area else BOOK_FIELD.get(card.group(1)), "items": items, "text": text}


# ----------------------------------------------------------------------------------------------- statement and label
ABBREV = {"ex", "exs", "p", "pp", "sec", "secs", "thm", "thms", "eq", "eqs", "fig", "figs", "prop", "props", "cor",
          "ch", "cf", "i.e", "e.g", "al", "etc", "def", "no", "vs", "ref", "refs", "resp", "approx", "lem", "app",
          "vol", "ed", "eds", "rev", "phys", "math", "j", "ann", "proc", "st", "fn", "nos", "ibid", "op", "viz"}


def first_sentence(text, cap=200):
    """layout.py first_sentence(): the first sentence outside $...$ and brackets, capped. The cut is found on the text
    with each [[link]] written as its bare target (as the export cut it, B4's markers removed), and the links that fall
    whole inside the result get their brackets back, so mentions() then writes their names (S5b fix round, row 5)."""
    t = re.sub(r"\s+", " ", text or "").strip()
    t = re.sub(r"^(- |\d+\. |\*\*[^*]+\*\*:? )", "", t)
    spans, out, pos = [], [], 0
    for m in re.finditer(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]", t):
        if not LINK_FORM.fullmatch(m.group(1).strip()):
            continue
        out.append(t[pos:m.start()])
        start = sum(len(x) for x in out)
        out.append(m.group(1))
        spans.append((start, start + len(m.group(1))))
        pos = m.end()
    out.append(t[pos:])
    t = "".join(out)
    sent = _first_sentence_plain(t, cap)
    core = len(sent) - 4 if sent.endswith(" ...") else len(sent)
    for a, b in sorted(spans, reverse=True):
        if b <= core:
            sent = sent[:a] + "[[" + sent[a:b] + "]]" + sent[b:]
    return sent


def _first_sentence_plain(t, cap):
    depth, dollar, br, i = {}, 0, 0, 0
    while i < len(t):
        ch = t[i]
        if ch == "\\" and i + 1 < len(t):
            depth[i] = depth[i + 1] = dollar + br
            i += 2
            continue
        if ch == "$":
            if t.startswith("$$", i):
                dollar = 0 if dollar == 2 else 2
                depth[i] = depth[i + 1] = 1
                i += 2
                continue
            dollar = 0 if dollar == 1 else (dollar or 1)
            depth[i] = 1
            i += 1
            continue
        if not dollar:
            if ch in "([{":
                br += 1
            elif ch in ")]}" and br:
                br -= 1
                depth[i] = 1
                i += 1
                continue
        depth[i] = dollar + br
        i += 1
    end = len(t)
    for i, ch in enumerate(t):
        if ch in ".!?" and depth.get(i, 0) == 0 and (i + 1 == len(t) or t[i + 1] == " "):
            m = re.search(r"([A-Za-z.]+)$", t[:i])
            word = m.group(1).lower() if m else ""
            if ch == "." and (word.rstrip(".") in ABBREV or len(word) == 1 or re.search(r"\d$", t[:i])):
                continue
            end = i + 1
            break
    sent = t[:end]
    if len(sent) > cap:
        cut = next((i for i in range(min(cap, len(sent) - 1), 0, -1) if sent[i] == " " and depth.get(i, 0) == 0), None)
        if cut is None:
            cut = next((i for i in range(cap, len(sent)) if sent[i] == " " and depth.get(i, 0) == 0), len(sent))
        sent = sent[:cut].rstrip(" ,;:([{-") + " ..." if cut < len(sent) else sent
    return sent.rstrip(".") if not sent.endswith(" ...") else sent


def warning_class(c):
    if c["kind"] == "mistake":
        return "mistake"
    if c["status"] == "refuted":
        return "refuted"
    if c["kind"] == "attempt":
        return "attempt"
    if c["withdrawn"]:
        return "withdrawn"
    return None


def label_of(c):
    """The status label at the head of the statement, in the export's words (layout.py exporter_fields())."""
    k, st, o = c["kind"], c["status"], c["origin"]
    if c["label"]:
        return c["label"]
    if k == "mistake" or st == "refuted":
        raise Refused("%s: a %s card needs an explicit label: (FALSE ... / REFUTED (shown false by <name>) ...)"
                      % (c["id"], "mistake" if k == "mistake" else "refuted"))
    def how():
        for n in ("Evidence", "Checks"):
            if section(c, n):
                return first_sentence(section(c, n))
        return "see the Evidence of this card"
    words = {"checked": "STATUS: checked (%s)" % how() if st == "checked" else "", "provisional": UNAUDITED,
             "open": "open", "established": "textbook" if o == "book" else "established",
             "literature": "from the literature"}.get(st, st)
    sec = lambda n: section(c, n)
    if k == "source":
        return "Publication record."
    if k == "question":
        return "OPEN PROBLEM (masters brain; open)." if st == "open" else "QUESTION (masters brain; %s)." % words
    if k == "attempt":
        meth = next((sec(n) for n in ("What was done", "What was tried") if sec(n)), None) or sec("_lead")
        res = next((sec(n) for n in ("Outcome", "What happened", "Why it failed", "Why the proof breaks",
                                     "Where it got stuck", "Lesson") if sec(n)), None)
        term = lambda x: x if x.endswith("...") else x + "."
        return "ATTEMPT RECORD (%s). Method: %s Result: %s" % (words, term(first_sentence(meth)),
                                                              term(first_sentence(res) if res else "see below"))
    if k == "observation":
        ev = " ".join(sec(n) or "" for n in ("Setup", "Data", "Method", "Evidence"))
        m = re.search(r"`([^`]+)`", ev)
        return "Measured %s on %s (%s):" % (c["created"], m.group(1) if m else "project " + (c["project"] or ["unfiled"])[0], words)
    if k == "method":
        return "TECHNIQUE CARD (%s)." % words
    if st == "checked":
        return "STATUS: checked (%s)." % how()
    if st == "provisional":
        return "Own-work draft; unaudited."
    return ""


def title_of(c):
    name = re.sub(r"\s+", " ", c["name"]).strip()
    w = warning_class(c)
    if w:
        name = PREFIX[w] + name
    elif c["kind"] == "question" and c["status"] == "open":
        name = "Open problem: " + name
    return name


def assumptions_of(c):
    """The top-level bullets of ## Hypotheses; an indented or column-0 continuation joins its bullet (option H)."""
    out = []
    hyp = section(c, "Hypotheses")
    for line in (hyp or "").splitlines():
        if re.match(r"^- ", line):
            out.append(line[2:].strip())
        elif re.match(r"^\s+\S", line) and out:
            out[-1] += " " + line.strip().lstrip("- ").strip()
        elif line.strip() and not out:
            out.append(line.strip())
        elif line.strip():
            out[-1] += " " + line.strip()
    return [a for a in out if a.strip()]


# ----------------------------------------------------------------------------------------------- one chapter -> entries
class Chapter:
    def __init__(self, drafts, digest, unit, date, store, is_map=False, fallback=None, allow_existing=False):
        self.store = store
        self.d, self.unit, self.date, self.store = digest, unit, date, store
        self.is_map, self.fallback, self.allow_existing = is_map, fallback, allow_existing
        self.cards = collections.OrderedDict((c["id"], c) for c in drafts)
        self.errors, self.notes = [], []
        self.staged = []          # link lines a bundle cannot carry with their sign (STAGED_RELS), for a link round
        ids = collections.Counter(c["id"] for c in drafts)
        for i, n in ids.items():
            if n > 1:                                   # row 3(b)
                self.errors.append("%s: %d drafts have this id (%s)" % (i, n, ", ".join(
                    os.path.basename(c["path"]) for c in drafts if c["id"] == i)))
        for c in drafts:
            if c["origin"] not in ORIGINS:              # row 1(a): never guess who wrote a card
                self.errors.append("%s: origin %r is not one of %s" % (c["id"], c["origin"], ", ".join(ORIGINS)))
            if c["kind"] not in KINDS:                  # row 3(a)
                self.errors.append("%s: kind %r is not one of %s" % (c["id"], c["kind"], ", ".join(KINDS)))
            if c["status"] not in STATUSES:
                self.errors.append("%s: status %r is not one of %s" % (c["id"], c["status"], ", ".join(STATUSES)))
            if c["kind"] == "source" and c["origin"] not in ("book", "paper", "web"):
                self.errors.append("%s: a source is a book, paper or web page (origin)" % c["id"])
            if c["supersedes"] and c["origin"] != "claude":
                # row 1(b), fix round 2 (R1-X): a correction of an own-work entry (source_id own-work:...) is Claude's,
                # whatever the draft says, unless the entry's revision records it as the maker's (origin mine). The head
                # read here is the one the correction supersedes: the same logical id the entry is written under
                # (superseded_lid(); his integrator binds supersedes_existing to math:<namespace>:<logical_name>).
                try:
                    lid = self.superseded_lid(c)
                except Refused as e:
                    self.errors.append(str(e))
                    lid = None
                meta = self.store.head_meta(lid) if lid else {}
                if str(meta.get("source_id", "")).startswith("own-work:") and \
                        not str(meta.get("source_revision", "")).rstrip().endswith("origin mine"):
                    self.notes.append("%s corrects an own-work entry not recorded as the maker's (%s; %s): it lands marked "
                                      "unaudited like any Claude entry (origin %s taken as claude)"
                                      % (c["id"], lid, meta.get("source_revision", ""), c["origin"]))
                    c["origin"] = "claude"
            if not IDENT.fullmatch(c["id"] or ""):
                self.errors.append("%s: id is not lowercase kebab (letters, digits, '-', '.'; no underscore)" % c["id"])
            if c["kind"] != "source" and not c["claim"]:
                self.errors.append("%s: no claim: (the statement's first sentence)" % c["id"])
            if not c["name"]:
                self.errors.append("%s: no name: (the plain name, the store's title)" % c["id"])
        # Every card Claude wrote, whatever its kind (a FALSE card, an attempt and an open question included), lands at
        # once as provisional and marked unaudited, as his cards land unverified (the owner's ruling of 10 Dec 2026, which
        # replaced D2's audit wait); a later read or review raises it, never the writer
        self.own = {cid for cid, c in self.cards.items() if c["origin"] == "claude"}
        for cid, c in self.cards.items():
            if c["origin"] == "mine":                   # row 2: lands without the mark; said aloud at every build
                self.notes.append("%s: origin mine, status %s: lands without the unaudited mark; write origin: mine only "
                                  "when the maker said so in this session, about this entry" % (cid, c["status"]))
        for cid in self.own:
            if self.cards[cid]["status"] in ("established", "literature", "checked"):
                self.errors.append("%s: a Claude card enters as provisional (or open, refuted); a later review raises it"
                                   % cid)

    def superseded_lid(self, c):
        """The logical id a correction supersedes: the one given in `supersedes: math:...`, or the only store head whose
        logical name is the draft's id. Two or more such heads (one name in several namespaces) are refused: name it."""
        heads = self.store.heads()
        if c.get("supersedes_lid"):
            lid = c["supersedes_lid"]
            if lid not in heads or lid.rsplit(":", 1)[-1] != c["id"]:
                raise Refused("%s: supersedes: %s is not a store entry with this logical name" % (c["id"], lid))
        else:
            hits = sorted(l for l in heads if l.rsplit(":", 1)[-1] == c["id"])
            if len(hits) != 1:
                raise Refused("%s: supersedes: true, but %d store entries have this logical name%s; write supersedes: "
                              "<the logical id>" % (c["id"], len(hits), (" (%s)" % ", ".join(hits)) if hits else ""))
            lid = hits[0]
        if not lid.split(":")[1].startswith("masters."):     # fix round 4 (Q2-X): only an entry of ours is corrected
            raise Refused("%s: %s is not an entry of ours (masters.*): a correction supersedes only our own entries. To "
                          "record that a source states it otherwise, write an entry of ours that links to his card "
                          "(contradicts, refutes or related)" % (c["id"], lid))
        return lid

    def namespace(self, c):
        if c["supersedes"]:
            return self.superseded_lid(c).split(":")[1]
        if c["kind"] == "source":
            return "masters.sources"
        if c["origin"] == "book":
            if not self.d.get("area"):
                raise Refused("%s: the book has no area: add a line Area: `<area>` to the header of its Digest file "
                              "(digest_bundle.py areas lists the areas in use)" % c["id"])
            return "masters." + self.d["area"]
        proj = (c["project"] or ["unfiled"])[0]       # paper, web, claude, mine: the project (layout.py :766-770)
        return "masters." + proj

    def lid(self, cid):
        return "math:%s:%s" % (self.namespace(self.cards[cid]), cid)

    def source_block(self, c):
        o = c["origin"]
        if o == "book" or (c["kind"] == "source" and o == "book"):
            return {"source_id": "rederived:masters-brain", "url": "urn:masters-brain:book:%s" % self.d["library"],
                    "revision": "read %s; textbook cross-reference given in the statement" % c["created"],
                    "license": "owner-own-work (attributed, not reproduced)", "excerpt": None}
        if o == "paper":     # layout.py source_fields() :1353-1394: the arXiv id from the library id, else the source line
            lib = self.d.get("library", "")
            m = re.search(r"(?:^|-)(math|cond-mat)-(\d{7})$", lib)
            m2 = re.search(r"(?:^|-)(\d{4})-(\d{4,5})$", lib)
            src = self.cards.get(self.d.get("card"))
            text = c["source"] + ("\n" + src["source"] + "\n" + "\n".join(x for _, x in src["sections"]) if src else "")
            if not src:            # row 7(c): the source landed earlier; its own source_id carries the version
                text += "\n" + str(self.store.head_meta(self.d.get("logical_id", "")).get("source_id", "")).replace("arxiv:", "arXiv:")
            ids = {"%s/%s" % m.groups()} if m else {"%s.%s" % m2.groups()} if m2 else \
                set(re.findall(r"arXiv:\s?((?:math|cond-mat)/\d{7}|\d{4}\.\d{4,5})", c["source"]))
            if len(ids) == 1:
                a = ids.pop()
                vers = sorted(set(re.findall(re.escape(a) + r"(v\d+)", text)))
                a += vers[0] if len(vers) == 1 else ""      # one version named, else none (as the export)
                return {"source_id": "arxiv:" + a, "url": "https://arxiv.org/abs/" + a, "revision": "read %s" % c["created"],
                        "license": "arxiv-nonexclusive", "excerpt": None}
            return {"source_id": "rederived:masters-brain", "url": "urn:masters-brain:paper:%s" % self.d["card"],
                    "revision": "read %s; citation given in the statement" % c["created"],
                    "license": "owner-own-work (attributed, not reproduced)", "excerpt": None}
        if o == "web":       # no web card was exported; proposed form (S5b report, open question)
            url = re.search(r"https?://\S+", c["source"])
            if not url:
                raise Refused("%s: a web card's source: must hold the page's URL and the date read" % c["id"])
            return {"source_id": "rederived:masters-brain", "url": url.group(0).rstrip(".,;)"),
                    "revision": "read %s; citation given in the statement" % c["created"],
                    "license": "owner-own-work (attributed, not reproduced)", "excerpt": None}
        proj = (c["project"] or ["unfiled"])[0]
        return {"source_id": "own-work:masters-brain:%s" % proj, "url": "urn:masters-brain:card:%s" % c["id"],
                "revision": "written %s; origin %s" % (c["created"], o or "unrecorded"),
                "license": "owner-own-work (masters brain research)", "excerpt": None}

    def target(self, cid, t):
        """A link target -> ("draft", draft id) or ("store", logical id, title); refuses when it does not resolve."""
        if t in self.cards:
            return ("draft", t)
        r = self.store.resolve(t)
        if r is None:
            raise Refused("%s: link target [[%s]] is neither a draft of this chapter nor a card in the store" % (cid, t))
        return ("store", r[0], r[1])

    def name_of(self, cid, t):
        tg = self.target(cid, t)
        return re.sub(r"\s+", " ", self.cards[t]["name"]).strip() if tg[0] == "draft" else plain_name(tg[2])

    def mentions(self, cid, text):
        """[[x]] in running text becomes x's name (plan B4); returns the text and the targets named."""
        named = []
        def sub(m):
            t = m.group(1).split("|")[0].strip()
            if t not in self.cards and not LINK_FORM.fullmatch(t):
                return m.group(0)              # mathematics ([[1,0],[0,1]], [[A,B],C], [[1,N]]), not a link
            named.append(t)
            return self.name_of(cid, t)
        return re.sub(r"\[\[([^\[\]]+)\]\]", sub, text), named

    def citation(self, c):
        if c["kind"] == "source" or c["origin"] not in ("book", "paper", "web"):
            return None, None
        for rel, t, note in c["links"]:
            if rel != "cites":
                continue
            tg = self.target(c["id"], t)
            src_lid = self.lid(t) if tg[0] == "draft" else tg[1]
            if src_lid.split(":")[1] != "masters.sources":
                continue
            title = self.cards[t]["name"] if tg[0] == "draft" else tg[2]
            note_txt = re.sub(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]", r"\1", note)
            cit = "[%s, %s]" % (title, note_txt) if note else "[%s]" % c["source"]
            return cit, ("end" if c["origin"] == "book" else "head")
        raise Refused("%s: a %s card needs a cites: link to its source entry, with section, number and page in the note"
                      % (c["id"], c["origin"]))

    def entry(self, c):
        k = c["kind"]
        proofs = [(n, t) for n, t in c["sections"] if n.startswith("Proof") and t]
        proof = "\n\n".join(t if n == "Proof" else "%s. %s" % (n, t) for n, t in proofs) if proofs else None
        # his four kinds (adding-cards.md rule 1): a theorem or lemma with a proof of 20 characters or more, a
        # definition as such (his hook ranks a definition below a result), everything else a concept
        proved = k in ("theorem", "lemma") and proof and len(proof.strip()) >= 20
        kind = k if proved else "definition" if k == "definition" else "concept"
        assumptions = assumptions_of(c)
        label = label_of(c)
        cit, place = self.citation(c)
        parts = []
        lead = None if k == "source" else re.sub(r"\s+", " ", c["claim"]).strip()
        if lead and not lead.endswith((".", "!", "?")):
            lead += "."
        if warning_class(c):
            parts += [x for x in (label, lead) if x]
        else:
            parts += [x for x in (lead, label) if x]
        if c["id"] in self.own and UNAUDITED not in label.lower():
            parts.append("Own-work draft; unaudited.")      # every Claude entry carries the mark (his "unverified")
        if cit and place == "head":
            parts.append(cit)
        for n, t in c["sections"]:
            if not t or (n.startswith("Proof") and proved) or (n == "Hypotheses" and assumptions):
                continue
            if k == "source" and n == "Digest":
                continue
            parts.append(t if n == "_lead" else "%s. %s" % (n, t))
        if cit and place == "end":
            parts.append(cit)
        statement, named = self.mentions(c["id"], "\n\n".join(parts).strip())
        if proof is not None and proved:
            proof, n2 = self.mentions(c["id"], proof.strip())
            named += n2
        conv = []
        for a in assumptions:
            a2, n3 = self.mentions(c["id"], a)
            conv.append(a2)
            named += n3
        title = title_of(c)
        ns = self.namespace(c)
        e = collections.OrderedDict([
            ("key", c["id"]), ("namespace", ns), ("logical_name", c["id"]), ("kind", kind), ("title", title),
            ("statement", statement), ("proof_text", proof if proved else None), ("assumptions", conv),
            ("domain", ns.split(".", 1)[1].replace("-", " ")), ("source", self.source_block(c))])
        if c["supersedes"]:
            e["supersedes_existing"] = True
        return e, named

    def edges(self, mentions):
        """Link lines -> his relations, one edge per pair, each written from a card of this bundle (layout.py :879-1188,
        :1192-1331, restricted to edges with an end here: every other end is already in the store)."""
        lines = []
        for cid, c in self.cards.items():
            for rel, t, note in c["links"]:
                if rel == "supersedes":
                    continue                      # the entry's supersedes_existing carries it (D3)
                lines.append({"src": cid, "rel": rel, "tgt": t, "note": note})
            for t in mentions.get(cid, ()):
                lines.append({"src": cid, "rel": "mentions", "tgt": t, "note": None, "mention": True})
        ends = {}
        def end(cid, t):
            tg = self.target(cid, t)
            return self.lid(t) if tg[0] == "draft" else tg[1]
        here = {self.lid(cid): cid for cid in self.cards}
        canon = collections.OrderedDict()
        linked = set()
        for ln in lines:
            if not ln.get("mention"):
                linked.add(frozenset((self.lid(ln["src"]), end(ln["src"], ln["tgt"]))))
        seen_m = set()
        for ln in lines:
            a0, b0 = self.lid(ln["src"]), end(ln["src"], ln["tgt"])
            if a0 == b0:
                continue
            if ln["rel"] in STAGED_RELS:
                src, tgt = (b0, a0) if ln["rel"] == "fails_under" else (a0, b0)
                self.staged.append({"kind": ln["rel"], "source": src, "target": tgt, "why": ln["note"] or "",
                                    "draft": ln["src"], "draft_line": "%s %s %s" % (ln["src"], ln["rel"], ln["tgt"])})
                self.notes.append("%s %s %s: no bundle kind carries it with its sign; staged for a link round, not "
                                  "written as %s" % (ln["src"], ln["rel"], ln["tgt"], SEM))
                continue
            if ln.get("mention"):
                pair = frozenset((a0, b0))
                if pair in linked or pair in seen_m:
                    continue
                seen_m.add(pair)
                ln["note"] = "The card names %s; the target is the store's card stating it." % self.name_of(ln["src"], ln["tgt"])
            kind, d = REL_MAP.get(ln["rel"], (SEM, "sym"))
            a, b = (a0, b0) if d in ("fwd", "sym") else (b0, a0)
            if kind == "specializes":
                kind, a, b = "generalizes", b, a
            if kind in SYMMETRIC:
                a, b = min(a, b), max(a, b)
            canon.setdefault((kind, a, b), []).append(ln)
        final = collections.OrderedDict()
        for (k, a, b), lns in canon.items():
            ina, inb = a in here, b in here
            sco = k == "generalizes" and any(l["rel"] == "special_case_of" for l in lns)
            if ina and inb:
                w, t, kind, via = a, b, k, "to_key"
                if sco:
                    w, t, kind = b, a, "specializes"
            elif ina or inb:
                via = "to_existing_logical"
                if k in DIRECTIONAL:
                    w, t, kind = (a, b, k) if ina else (b, a, SEM)
                    if not ina:
                        self.notes.append("%s %s %s: the store card cannot be given an edge from this bundle; "
                                          "written as %s from %s (the later side)" % (a, k, b, SEM, b))
                elif k == "generalizes":
                    w, t, kind = (a, b, k) if ina else (b, a, "specializes")
                else:
                    w, t, kind = (a, b, k) if ina else (b, a, k)
            else:
                continue
            final.setdefault((w, t, kind), {"kind": kind, "from": w, "to": t, "via": via, "lines": []})["lines"] += lns
        # the fold: a pair with a typed edge and a semantic_association keeps only the typed edge (layout.py :1192-1222)
        typed = collections.defaultdict(list)
        for fk, e in final.items():
            if e["kind"] != SEM:
                typed[frozenset(fk[:2])].append(fk)
        for fk in [fk for fk, e in final.items() if e["kind"] == SEM]:
            on = typed.get(frozenset(fk[:2]))
            if on:
                tk = min(on, key=lambda x: (FOLD_ORDER.index(x[2]), x))
                final[tk].setdefault("fold", []).extend(final.pop(fk)["lines"])
        rels = []
        for fk, e in final.items():
            r = collections.OrderedDict([("from_key", here[e["from"]]), ("kind", e["kind"]),
                                         ("rationale", self.rationale(e))])
            if e["via"] == "to_key":
                r["to_key"] = here[e["to"]]
            else:
                r["to_existing_logical"] = e["to"]
            rels.append(r)
        return sorted(rels, key=lambda r: (r["from_key"], r.get("to_key") or r.get("to_existing_logical"), r["kind"]))

    def rationale(self, e):
        """layout.py _edge_rationale(): the typed note, then each folded note not already contained, as sentences."""
        norm = lambda s: re.sub(r"\s+", " ", s).strip().rstrip(".").strip().casefold()
        def contained(n, text):
            n, text = norm(n), norm(text)
            return (not n) or re.search(r"(?<![\w])" + re.escape(n) + r"(?![\w])", text) is not None
        clean = lambda s: re.sub(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]", r"\1", s)
        base = "; ".join(sorted({clean(l["note"]) for l in e["lines"] if l["note"]}))
        moved = []
        for l in e.get("fold", []):
            n = re.sub(r"^reverse of its (?:[A-Za-z_]+ )?links?\s*[:—–-]?\s*", "", (l["note"] or "").strip(), flags=re.I).strip()
            n = clean(n)
            if n and not contained(n, base) and not any(contained(n, m) for m in moved):
                moved.append(n)
        sent = lambda s: s if s.endswith((".", "!", "?")) else s + "."
        if moved:
            keep = [base] if base and not any(contained(base, m) for m in moved) else []
            return " ".join(sent(s) for s in keep + moved)
        if base:
            return base
        rels = ", ".join(sorted({l["rel"] for l in e["lines"]}))
        if self.fallback:
            return self.fallback % rels
        raise Refused("link %s -> %s (%s) has no note; say what connects the two cards" % (e["from"], e["to"], rels))

    def bundles(self, slug_base):
        """The chapter's one bundle: its book, source and own-work (Claude) cards together, so that every link between
        them is a relation inside the bundle (his integrator reads the store once a run, so a link to a card landing in
        the same run from another bundle is lost; adding-cards.md). Claude's cards land at once, marked unaudited, as his
        land unverified (the owner's ruling of 10 Dec 2026, which replaced the audit wait of D2)."""
        if self.errors:
            raise Refused("; ".join(self.errors))
        entries, mentions = {}, {}
        for cid, c in self.cards.items():
            entries[cid], mentions[cid] = self.entry(c)
        rels = self.edges(mentions)
        ents = [entries[c] for c in self.cards]
        if len(ents) > MAX_ENTRIES:
            raise Refused("%d entries: split the chapter (at most %d a bundle)" % (len(ents), MAX_ENTRIES))
        return collections.OrderedDict([("spec", SPEC), ("author_agent", CONTRIBUTOR), ("bundle_slug", slug_base),
                                        ("entries", ents), ("relations", rels)])


# ----------------------------------------------------------------------------------------------- checks
def title_key(title):
    """His hook's title-twin key (math_sense.py _title_key(fold=True); layout.py title_key :280-285): NFKD without
    combining marks, casefold, every run of characters other than [a-z0-9] one space."""
    t = "".join(ch for ch in unicodedata.normalize("NFKD", title or "") if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", t.casefold()).strip()


def check_bundle(b, store=None, allow_existing=False):
    """The integrator's refusals (integrate_drafts.py parse_draft :146-243, build_bundle :266-370; layout.py refusals()),
    plus the silent losses turned into errors: a target not in the store, a logical id already there."""
    errs = []
    for f in ("spec", "author_agent", "bundle_slug", "entries", "relations"):
        if f not in b:
            errs.append("bundle: field %s missing" % f)
    if b.get("spec") != SPEC:
        errs.append("bundle: spec must be %s" % SPEC)
    if not IDENT.fullmatch("population." + str(b.get("bundle_slug", ""))):
        errs.append("bundle_slug %r: lowercase letters, digits, '-' and '.' only (no underscore)" % b.get("bundle_slug"))
    ents, rels = b.get("entries", []), b.get("relations", [])
    if not ents:
        errs.append("bundle: no entries")
    if len(ents) > MAX_ENTRIES:
        errs.append("bundle: more than %d entries" % MAX_ENTRIES)
    heads = store.heads() if store else {}
    twins = collections.defaultdict(set)
    for l, (_, title) in heads.items():
        twins[title_key(title)].add(l)
    keys, lids, mine_keys = set(), set(), {}
    for e in ents:
        k = e.get("key", "")
        for f in ("key", "namespace", "logical_name", "kind", "title", "statement", "assumptions", "domain", "source"):
            if f not in e:
                errs.append("%s: field %s missing" % (k, f))
        if k in keys:
            errs.append("%s: duplicate key" % k)
        keys.add(k)
        for f in ("key", "namespace", "logical_name"):
            if not IDENT.fullmatch(str(e.get(f, ""))):
                errs.append("%s: %s %r is not lowercase kebab (no underscore)" % (k, f, e.get(f)))
        lid = "math:%s:%s" % (e.get("namespace"), e.get("logical_name"))
        if lid in lids:
            errs.append("%s: duplicate logical name" % k)
        lids.add(lid)
        if e.get("kind") not in ("definition", "lemma", "theorem", "concept"):
            errs.append("%s: kind %r" % (k, e.get("kind")))
        if len(str(e.get("statement", "")).strip()) < 20:
            errs.append("%s: statement missing or under 20 characters" % k)
        t = str(e.get("title", "")).strip()
        if not t or len(t) >= TITLE_MAX:
            errs.append("%s: title empty or %d characters (under %d)" % (k, len(t), TITLE_MAX))
        tk = title_key(t)
        other = sorted(twins.get(tk, set()) - {lid})
        if other or mine_keys.get(tk, lid) != lid:
            errs.append("%s: title folds to the same key as %s (his hook drops one of two title twins): rename"
                        % (k, ", ".join(other) or mine_keys[tk]))
        mine_keys.setdefault(tk, lid)
        if e.get("kind") in ("theorem", "lemma"):
            if not (isinstance(e.get("proof_text"), str) and len(e["proof_text"].strip()) >= 20):
                errs.append("%s: a theorem needs proof_text of 20 characters or more" % k)
        elif e.get("proof_text") not in (None, ""):
            errs.append("%s: only a theorem or lemma carries proof_text" % k)
        a = e.get("assumptions", [])
        if not all(isinstance(x, str) and x.strip() for x in a) or len(set(a)) != len(a):
            errs.append("%s: assumptions must be distinct non-empty strings" % k)
        s = e.get("source") or {}
        for f in ("source_id", "url", "revision", "license"):
            if not str(s.get(f, "")).strip():
                errs.append("%s: source.%s missing" % (k, f))
        if not any(str(s.get("license", "")).lower().startswith(p) for p in LICENSES):
            errs.append("%s: licence %r not in the allowlist" % (k, s.get("license")))
        texts = [str(e.get(f) or "") for f in ("title", "statement", "proof_text")] + [str(x) for x in e.get("assumptions", [])]
        if any(re.search(r"\[\[(claim_[0-9a-f]{4,}|math:[^\]\s]+)\]\]", x) for x in texts):
            errs.append("%s: a [[link]] is left in the text" % k)
        if any("\x00" in x or "\x01" in x for x in texts):     # row 7(b): test the strings, not their JSON
            errs.append("%s: a control marker is left in the text" % k)
        if store and store.db:
            if lid in heads and not e.get("supersedes_existing") and not allow_existing:
                errs.append("%s: %s is already in the store (a CONFLICT or a skip); a correction sets supersedes: true" % (k, lid))
            if e.get("supersedes_existing") and lid not in heads:
                errs.append("%s: supersedes_existing, but %s is not in the store" % (k, lid))
    seen, adj = set(), collections.defaultdict(set)
    for r in rels:
        fk, tk, tl = r.get("from_key"), r.get("to_key"), r.get("to_existing_logical")
        if fk not in keys:
            errs.append("relation from %r: not an entry key" % fk)
        if (tk is None) == (tl is None):
            errs.append("relation from %r: give exactly one of to_key, to_existing_logical" % fk)
        if tk is not None and tk not in keys:
            errs.append("relation %s -> %r: to_key not an entry key" % (fk, tk))
        if tl is not None:
            if not str(tl).startswith("math:"):
                errs.append("relation %s -> %r: to_existing_logical must be math:<namespace>:<name>" % (fk, tl))
            elif store and store.db and tl not in heads:
                errs.append("relation %s -> %s: not in the store (the integrator would skip it for good)" % (fk, tl))
        if r.get("kind") not in REL_KINDS:
            errs.append("relation %s: kind %r" % (fk, r.get("kind")))
        if not str(r.get("rationale", "")).strip():
            errs.append("relation %s -> %s: empty rationale" % (fk, tk or tl))
        if tk == fk:
            errs.append("relation %s: to itself" % fk)
        sk = (fk, tk or tl, r.get("kind"))
        if sk in seen:
            errs.append("relation %s: duplicate" % (sk,))
        seen.add(sk)
        if r.get("kind") == "depends_on" and tk:
            adj[fk].add(tk)
    state = {}
    def cyc(v):
        state[v] = 1
        for w in adj.get(v, ()):
            if state.get(w, 0) == 1 or (state.get(w, 0) == 0 and cyc(w)):
                return True
        state[v] = 2
        return False
    if any(state.get(v, 0) == 0 and cyc(v) for v in list(adj)):
        errs.append("depends_on relations form a cycle in this bundle: make one of them a semantic link")
    return errs


DELIMITED = re.compile(r"\$\$.+?\$\$|\$[^$]+\$|\\\[.+?\\\]|\\\(.+?\\\)", re.S)
BARE_TEX = re.compile(r"\\[A-Za-z]{2,}|[A-Za-z0-9)\]}]\s*[\^_]\{")


def bare_tex(text):
    r"""The first LaTeX left outside $...$, $$...$$, \[...\] or \(...\) (his rule 2: only a delimited formula is
    fingerprinted for exact-formula search), or None."""
    m = BARE_TEX.search(DELIMITED.sub(" ", text or ""))
    return m.group(0) if m else None


def spent_names(ledger, bundles_dir):
    names = set()
    if ledger and os.path.exists(ledger):
        for line in open(ledger, encoding="utf-8"):
            try:
                names.add(json.loads(line)["draft"].split("/", 1)[1])
            except (ValueError, KeyError, IndexError):
                continue
    if bundles_dir and os.path.isdir(bundles_dir):
        names |= set(os.listdir(bundles_dir))
    return names


def write_atomic(payload, final_path):
    tmp = re.sub(r"\.json(\.pending)?$", ".part", final_path)
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, final_path)


def copy_to(path, bundles_dir):
    if bundles_dir:
        os.makedirs(bundles_dir, exist_ok=True)
        with open(path, "rb") as f, open(os.path.join(bundles_dir, os.path.basename(path)), "wb") as g:
            g.write(f.read())


# ----------------------------------------------------------------------------------------------- commands
def cmd_build(a):
    d = read_digest(a.digest)
    store = Store(a.store)
    if not store.db:
        raise Refused("the store %s cannot be read" % a.store)
    drafts = [parse_draft(os.path.join(a.drafts, f)) for f in sorted(os.listdir(a.drafts)) if f.endswith(".md")]
    if not drafts:
        raise Refused("no drafts in %s" % a.drafts)
    if a.map and [c for c in drafts if c["kind"] != "source"]:
        raise Refused("--map takes the source draft only")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", a.date) or not IDENT.fullmatch(a.unit):
        raise Refused("--date YYYY-MM-DD and a lowercase --unit (ch12, app-a, map)")
    unit = "map" if a.map else a.unit
    base = "%s-%s-%s" % (a.date, d["card"], unit)
    allow = getattr(a, "allow_existing", False)       # no such flag in the installed tool (row 6); a test copy adds it
    ch = Chapter(drafts, d, unit, a.date, store, is_map=a.map, fallback=getattr(a, "fallback_rationale", None),
                 allow_existing=allow)
    b = ch.bundles(base)
    spent = spent_names(a.ledger, a.bundles)
    errs = check_bundle(b, store, allow)
    if errs:
        raise Refused("bundle %s: %d error(s):\n  %s" % (b["bundle_slug"], len(errs), "\n  ".join(errs)))
    name = "bundle_%s.json" % b["bundle_slug"]
    stem = name.split(".json")[0]
    if any(s.split(".json")[0] == stem for s in spent):
        raise Refused("%s was used before (ledger or bundles/); his ledger skips a reused name without a word: "
                      "pick another --unit or --date" % name)
    path = os.path.join(a.inbox, name)
    for e in b["entries"]:
        t = bare_tex("\n".join(str(e.get(f) or "") for f in ("statement", "proof_text")))
        if t:
            ch.notes.append("%s: LaTeX outside $...$ (%s): put each formula between $...$, or exact-formula search "
                            "will not find it" % (e["key"], t))
    for n in ch.notes:          # notes: a link written from this chapter's side, a Claude correction, an origin mine
        print("note: " + n)
    print("%s %s: %d entries, %d relations" % ("would write" if a.dry else "wrote", path, len(b["entries"]), len(b["relations"])))
    if not a.dry:
        os.makedirs(a.inbox, exist_ok=True)
        write_atomic(b, path)
        copy_to(path, a.bundles)
    if ch.staged:
        sf = os.path.join(os.path.dirname(os.path.abspath(a.inbox)), "link-round-staged.jsonl")
        print("%s %d link(s) for a link round in %s" % ("would stage" if a.dry else "staged", len(ch.staged), sf))
        if not a.dry:
            with open(sf, "a", encoding="utf-8") as fh:
                for r in ch.staged:
                    fh.write(json.dumps(dict(r, bundle=name, staged=a.date), ensure_ascii=False) + "\n")
    if ch.own:
        print("%d Claude entr%s land%s with the bundle, marked unaudited; a check afterwards is a recorded read or a "
              "correction (/remember step 6)" % (len(ch.own), "y" if len(ch.own) == 1 else "ies",
                                                 "s" if len(ch.own) == 1 else ""))
    return 0


def cmd_check(a):
    store = Store(a.store)
    bad = 0
    for p in a.files:
        b = json.load(open(p, encoding="utf-8"))
        errs = check_bundle(b, store if store.db else None, getattr(a, "allow_existing", False))
        if not re.match(r"^bundle_[^/]+\.json(\.pending)?$", os.path.basename(p)):
            errs.append("file name must be bundle_<slug>.json (or .json.pending for a bundle held back by hand)")
        print("%s: %s" % (p, "OK" if not errs else "%d error(s)" % len(errs)))
        for e in errs:
            print("  " + e)
        bad += bool(errs)
    return 1 if bad else 0


def cmd_pass(a):
    """Write the audit's label into one waiting entry (D2 step 1): the unaudited words become the auditor's STATUS."""
    if not a.file.endswith(".json.pending"):
        raise Refused("pass takes a .json.pending bundle")
    if not PASS_LABEL.match(a.label.strip()):
        raise Refused("the label is 'STATUS: <checked|established|literature> (Audited <date> by <who>: <what was "
                      "redone>; <script> (checks commit <sha>)[; corrected: <what>])'")
    b = json.load(open(a.file, encoding="utf-8"))
    hit = [e for e in b["entries"] if e["key"] == a.key]
    if len(hit) != 1:
        raise Refused("no entry %s" % a.key)
    e = hit[0]
    st = e["statement"]
    inner = a.label.rstrip(".")
    if st.count("Own-work draft; unaudited.") == 1:
        e["statement"] = st.replace("Own-work draft; unaudited.", inner + ".")
    elif st.count(UNAUDITED) == 1:          # inside a kind label: ATTEMPT RECORD (own-work draft; unaudited). ...
        e["statement"] = st.replace(UNAUDITED, inner)
    else:
        raise Refused("%s: the unaudited label is not there exactly once" % a.key)
    write_atomic(b, a.file)
    copy_to(a.file, a.bundles)          # D2: replace the saved copy whenever the waiting file changes
    print("labelled %s in %s" % (a.key, a.file))
    return 0


def cmd_release(a):
    """For a bundle held back by hand, after its audit: rename .json.pending to .json once no entry is unaudited; replace the copy in bundles/."""
    if not a.file.endswith(".json.pending"):
        raise Refused("release takes a .json.pending bundle")
    b = json.load(open(a.file, encoding="utf-8"))
    left = [e["key"] for e in b["entries"] if UNAUDITED in e["statement"].lower()]
    if left:
        raise Refused("still unaudited: %s (pass each, or move it to a new waiting bundle)" % ", ".join(left))
    errs = check_bundle(b, Store(a.store) if a.store else None)
    if errs:
        raise Refused("; ".join(errs))
    new = a.file[: -len(".pending")]
    if os.path.basename(new) in spent_names(a.ledger, None):
        raise Refused("%s is in the ledger already" % os.path.basename(new))
    os.replace(a.file, new)
    if a.bundles:
        old_copy = os.path.join(a.bundles, os.path.basename(a.file))
        copy_to(new, a.bundles)
        if os.path.exists(old_copy):
            os.remove(old_copy)
    print("released %s; land it with math_transport_land.py ingest %s --agent <id> --push, then record the audit with "
          "record_review.py --role agent per entry" % (new, os.path.basename(new)))
    return 0


def cmd_landed(a):
    """After a run: append the file's ledger line (status ingested) to bundles/masters-brain/landed.jsonl, the landing
    order a replay follows (one new bundle per run)."""
    name = "%s/%s" % (CONTRIBUTOR, os.path.basename(a.file))
    if not os.path.exists(a.ledger):
        raise Refused("no ledger at %s" % a.ledger)

    def rows(path):     # a blank or half-written line (an integrator stopped mid-append) is passed over, as spent_names does
        out = []
        for l in open(path, encoding="utf-8"):
            try:
                o = json.loads(l)
            except ValueError:
                continue
            if isinstance(o, dict):
                out.append(l)
        return out
    hits = [l for l in rows(a.ledger) if json.loads(l).get("draft") == name]
    if not hits or json.loads(hits[-1]).get("status") != "ingested":
        raise Refused("%s has no 'ingested' line in %s (%s)" % (name, a.ledger, json.loads(hits[-1]).get("status") if hits else "no line"))
    out = os.path.join(a.bundles, "landed.jsonl")
    done = [json.loads(l).get("draft") for l in rows(out)] if os.path.exists(out) else []
    if name in done:
        raise Refused("%s is in landed.jsonl already" % name)
    line = json.loads(hits[-1])
    if line.get("skipped"):
        print("warning: the run skipped %d item(s): %s" % (len(line["skipped"]), "; ".join(line["skipped"][:5])))
    with open(out, "a", encoding="utf-8") as f:
        f.write(hits[-1].rstrip("\n") + "\n")
    print("landed.jsonl: + %s (%s entries)" % (name, line.get("entries")))
    return 0


def cmd_areas(a):
    """The book areas in use (row 9(j)): BOOK_FIELD's, and any Area: line in the Digest files."""
    seen = collections.Counter(BOOK_FIELD.values())
    if os.path.isdir(a.digests):
        for f in sorted(os.listdir(a.digests)):
            if f.endswith(".md"):
                m = re.search(r"Area: `([a-z0-9\-]+)`", open(os.path.join(a.digests, f), encoding="utf-8").read().split("\n- [", 1)[0])
                if m:
                    seen[m.group(1)] += 1
    for area, n in sorted(seen.items()):
        print("%-24s %d book(s)" % (area, n))
    return 0


def cmd_reads_missing(a):
    """M4 (the check, not a runner): every landed Claude entry that claims an audit (landed.jsonl, its bundle copy in
    bundles/) whose logical id has no '# <logical id> (...)' line in reads.log. Exit 1 when one is missing. An entry
    still marked unaudited is left out: since 10 Dec 2026 Claude's cards land so and a read comes later, if at all."""
    landed = os.path.join(a.bundles, "landed.jsonl")
    reads = os.path.join(a.bundles, "reads.log")
    done = set()
    if os.path.exists(reads):
        for line in open(reads, encoding="utf-8"):
            m = re.match(r"^#\s*(math:\S+)", line)
            if m:
                done.add(m.group(1))
    missing = []
    for line in (open(landed, encoding="utf-8") if os.path.exists(landed) else []):
        name = json.loads(line)["draft"].split("/", 1)[1]
        path = os.path.join(a.bundles, name)
        if not os.path.exists(path):
            missing.append("%s: no copy in bundles/" % name)
            continue
        for e in json.load(open(path, encoding="utf-8"))["entries"]:
            if (str((e.get("source") or {}).get("revision", "")).rstrip().endswith("origin claude")
                    and UNAUDITED not in str(e.get("statement") or "").lower()):
                lid = "math:%s:%s" % (e["namespace"], e["logical_name"])
                if lid not in done:
                    missing.append("%s (%s): no record_review line in reads.log" % (lid, name))
    for m in missing:
        print(m)
    print("%d landed audited Claude entr%s without a logged read" % (len(missing), "y" if len(missing) == 1 else "ies"))
    return 1 if missing else 0


def cmd_lookup(a):
    store = Store(a.store)
    for t in a.targets:
        r = store.resolve(t)
        print("%s\t%s" % (t, "not in the store" if r is None else "%s\t%s\t%s" % (r[0], store.heads()[r[0]][0], r[1])))
    return 0


def progress(items):
    done = sum(1 for l in items if re.match(r"^- \[[xX]\]", l))
    return "%d/%d digested" % (done, len(items)) if items else "not mapped"


def cmd_tick(a):
    d = read_digest(a.digest)
    pat = re.compile(r"^- \[[ xX]\] " + re.escape(a.item) + r"[:.\s]")
    lines = d["text"].split("\n")
    hit = [i for i, l in enumerate(lines) if pat.match(l)]
    if len(hit) != 1:
        raise Refused("%d checklist lines start with %r" % (len(hit), a.item))
    i = hit[0]
    # fix round 4 (Q5-X): --partial adds the note and leaves the box as it finds it; a plain tick sets it
    box = lines[i][:5]
    lines[i] = (lines[i] if a.partial else re.sub(r"^- \[[ xX]\]", "- [x]", lines[i])).rstrip() + " " + a.note.strip()
    tmp = a.digest + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    os.replace(tmp, a.digest)
    print(("note added (box left as it was, %s): " % box if a.partial else "ticked: ") + lines[i][:120])
    return cmd_row(a)


def cmd_row(a):
    """Add or refresh the book's row in sources.tsv: library id, card, title, logical id, progress from D_FILE."""
    d = read_digest(a.digest)
    title = a.title
    rows = open(a.sources, encoding="utf-8").read().split("\n")
    found = False
    for i, line in enumerate(rows):
        cols = line.split("\t")
        if cols and cols[0] == d["library"]:
            cols += [""] * (5 - len(cols))
            cols[4] = progress(d["items"])
            rows[i] = "\t".join(cols[:5])
            found = True
    if not found:
        if not title:
            raise Refused("a new book's row needs --title (the source entry's title)")
        if rows and rows[-1] == "":
            rows.pop()
        rows.append("\t".join([d["library"], d["card"], title, d["logical_id"], progress(d["items"])]))
        rows.append("")
    new_text = "\n".join(rows)
    if new_text == open(a.sources, encoding="utf-8").read():
        print("sources.tsv: unchanged %s (%s)" % (d["library"], progress(d["items"])))
        return 0
    tmp = a.sources + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(new_text)
    os.replace(tmp, a.sources)
    print("sources.tsv: %s %s (%s)" % ("refreshed" if found else "added", d["library"], progress(d["items"])))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sp = ap.add_subparsers(dest="cmd", required=True)
    inbox = os.path.join(BRAIN_DATA, "inbox", CONTRIBUTOR)
    bundles = os.path.join(BRAIN_DATA, "bundles", CONTRIBUTOR)
    ledger = os.path.join(os.path.dirname(STORE), "integration_ledger.jsonl")
    sources = os.path.join(BRAIN_DATA, "library", "sources.tsv")
    p = sp.add_parser("build")
    p.add_argument("--drafts", required=True)
    p.add_argument("--digest", required=True, help="the book's Digest file, library/digest/<library id>.md")
    p.add_argument("--unit", required=True, help="the chapter: ch12, app-a, part-ii (lowercase, '-')")
    p.add_argument("--date", required=True)
    p.add_argument("--map", action="store_true", help="the map bundle: the source entry alone")
    p.add_argument("--store", default=STORE)
    p.add_argument("--ledger", default=ledger)
    p.add_argument("--inbox", default=inbox)
    p.add_argument("--bundles", default=bundles)
    p.add_argument("--dry", action="store_true")
    p = sp.add_parser("check")
    p.add_argument("files", nargs="+")
    p.add_argument("--store", default=STORE)
    p = sp.add_parser("pass")
    p.add_argument("file")
    p.add_argument("--key", required=True)
    p.add_argument("--label", required=True)
    p.add_argument("--bundles", default=bundles)
    p = sp.add_parser("release")
    p.add_argument("file")
    p.add_argument("--store", default=STORE)
    p.add_argument("--ledger", default=ledger)
    p.add_argument("--bundles", default=bundles)
    p = sp.add_parser("landed")
    p.add_argument("file")
    p.add_argument("--ledger", default=ledger)
    p.add_argument("--bundles", default=bundles)
    p = sp.add_parser("areas")
    p.add_argument("--digests", default=os.path.join(BRAIN_DATA, "library", "digest"))
    p = sp.add_parser("reads-missing")
    p.add_argument("--bundles", default=bundles)
    p = sp.add_parser("lookup")
    p.add_argument("targets", nargs="+")
    p.add_argument("--store", default=STORE)
    for name in ("tick", "row"):
        p = sp.add_parser(name)
        p.add_argument("--digest", required=True)
        p.add_argument("--sources", default=sources)
        p.add_argument("--title", default=None, help="row: a new book's source title")
        if name == "tick":
            p.add_argument("--item", required=True, help='the checklist item, e.g. "Ch. 12" or "App. A"')
            p.add_argument("--note", required=True, help='"(YYYY-MM-DD, Sec. <s>, N entries: bundle_<slug>.json; still '
                           'undone: <sections>)"; with no new entry: "(YYYY-MM-DD, Sec. <s>, 0 entries: already held by '
                           '<logical ids>; still undone: <sections>)" and --partial')
            p.add_argument("--partial", action="store_true", help="add the note and leave the box as it is ([x] or [ ])")
    a = ap.parse_args(argv)
    try:
        return {"build": cmd_build, "check": cmd_check, "pass": cmd_pass, "release": cmd_release,
                "landed": cmd_landed, "lookup": cmd_lookup, "tick": cmd_tick, "row": cmd_row, "areas": cmd_areas,
                "reads-missing": cmd_reads_missing}[a.cmd](a)
    except Refused as e:
        print("digest_bundle.py: REFUSED: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
