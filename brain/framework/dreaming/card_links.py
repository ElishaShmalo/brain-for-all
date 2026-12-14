#!/usr/bin/env python3
"""card_links.py - the dream's card-linking step (the owner's yes, 8 Dec 2026).

  propose   before the agenda. the creator's connection finder (math_brain.consolidation, the REM association pass that
            math_brain.nightly runs) over a read-only open of the math store; at most 25 pairs of unlinked cards a
            night (CARD_LINK_QUOTA), skipping pairs judged on an earlier night. Writes card_links/TONIGHT.md (both
            cards whole, for the dream session) and card_links/tonight.json (the pairs, for `land`).
  land      in the tail, after the dream session. Reads the session's verdicts (memory/dreams/card_links_<night>.jsonl),
            asks a second session on another model, with no tools, about every pair the dream would link, and lands
            the pairs both accept the way the creator linked his store (docs/linking-the-store.md): staged, one transaction,
            every new edge id written to card_links/landed_<night>.txt, then checked present. Every judged pair goes
            into card_links/ledger.jsonl, so it is not proposed again.
  undo N    retracts every edge night N landed (the ids in landed_N.txt).

Edges: semantic_association, weight 0.4 (no direction), unless the dream states that one card uses the other
(depends_on, weight 0.55, from the card that uses to the card used). Both are the weights of the creator's rounds.
the creator's finder pairs a card with itself when one formula fingerprint repeats inside the card (its own check then
raises); such self-pairs are skipped here instead of changing his package.
Off: touch CARD_LINKS_OFF beside this file.

Planted pairs (13 Dec 2026, so the dream's own judge is tested, not only the check): with CARD_LINKS_PLANT_ON beside
this file, propose swaps up to CARD_LINK_PLANT_N of tonight's pairs (default 8; the night keeps its 25) for pairs from
card_links_planted/PLANTED.json whose answer is known (truth "right" or "wrong"), each with the finder's own signals
line and placed at random, so the dream cannot tell them apart. Which labels were planted is written to
card_links_planted/planted_<night>.json, a folder the dream is never pointed to. land never stages a planted pair:
their verdicts, and the check's, go to card_links_planted/results.jsonl and not into the ledger. A planted pair is
used once; when PLANTED.json is used up, nothing is planted.
"""
import itertools, json, os, random, re, subprocess, sys, time, warnings
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(BASE, "..", "..", ".."))
MEM = os.path.join(ROOT, "memory")
STORE = os.environ.get("MATHBRAIN_STORE") or os.path.join(ROOT, "local", "population", "brain.sqlite3")
SRC = os.environ.get("MATHBRAIN_SRC") or os.path.join(BASE, "..", "mathbrain", "src")
DIR = os.path.join(BASE, "card_links")
TONIGHT_MD = os.path.join(DIR, "TONIGHT.md")
TONIGHT_JSON = os.path.join(DIR, "tonight.json")
LEDGER = os.path.join(DIR, "ledger.jsonl")
OFF = os.path.join(BASE, "CARD_LINKS_OFF")
QUOTA = int(os.environ.get("CARD_LINK_QUOTA", "25"))
CHECK_MODEL = os.environ.get("CARD_LINK_CHECK_MODEL", "claude-opus-5-5")
RELATIONS = ("semantic_association", "a_depends_on_b", "b_depends_on_a")
PLANT_ON = os.path.join(BASE, "CARD_LINKS_PLANT_ON")
PLANT_DIR = os.path.join(BASE, "card_links_planted")
PLANTED = os.path.join(PLANT_DIR, "PLANTED.json")
PLANT_RESULTS = os.path.join(PLANT_DIR, "results.jsonl")
PLANT_N = int(os.environ.get("CARD_LINK_PLANT_N", "8"))


def planted_file(night):
    return os.path.join(PLANT_DIR, "planted_%s.json" % night)


def _plants(night, byid, superseded, C):
    """Tonight's planted pairs: unused pairs of PLANTED.json whose cards are current and which pass the finder's own
    bar (a shared formula fingerprint or two shared math tokens), right and wrong taken in turn. Each gets the
    signals line the finder would have written."""
    if not os.path.exists(PLANT_ON) or PLANT_N <= 0:
        return []
    try:
        pool = json.load(open(PLANTED, encoding="utf-8"))
    except (OSError, ValueError):
        return []
    used = set()
    for fn in os.listdir(PLANT_DIR):
        if fn.startswith("planted_") and fn.endswith(".json"):
            try:
                for q in json.load(open(os.path.join(PLANT_DIR, fn), encoding="utf-8")).get("pairs", {}).values():
                    used.add(tuple(sorted((q["a"], q["b"]))))
            except (OSError, ValueError, KeyError, AttributeError):
                continue
    by_truth = {"right": [], "wrong": []}
    for q in pool:
        a, b, truth = q.get("a"), q.get("b"), q.get("truth")
        if truth not in by_truth or a not in byid or b not in byid or a == b:
            continue
        if a in superseded or b in superseded or tuple(sorted((a, b))) in used:
            continue
        ta, tb = C._meaningful_math_tokens(byid[a]), C._meaningful_math_tokens(byid[b])
        fa = set(C.index_signals(byid[a].title + " " + byid[a].body).formula_fingerprints)
        fb = set(C.index_signals(byid[b].title + " " + byid[b].body).formula_fingerprints)
        shared = tuple(sorted(ta & tb))
        if not (fa & fb) and len(shared) < 2:
            continue
        summary = ", ".join(shared[:4]) or "an alpha-normalized formula"
        signals = "Shared formula structure may indicate an analogy; it does not establish one (signals: %s)." % summary
        by_truth[truth].append(dict(q, signals=signals))
    out = []
    while len(out) < PLANT_N and (by_truth["right"] or by_truth["wrong"]):
        for t in ("wrong", "right"):
            if by_truth[t] and len(out) < PLANT_N:
                out.append(by_truth[t].pop(0))
    return out


def _load_planted(night, pairs):
    """{label: planted record} for tonight, only where the label still names the same two cards."""
    try:
        rec = json.load(open(planted_file(night), encoding="utf-8")).get("pairs", {})
    except (OSError, ValueError, AttributeError):
        return {}
    return {p: r for p, r in rec.items()
            if p in pairs and (pairs[p]["a"], pairs[p]["b"]) == (r.get("a"), r.get("b"))}


def verdict_file(night):
    return os.path.join(MEM, "dreams", "card_links_%s.jsonl" % night)


def _math_brain():
    if SRC not in sys.path:
        sys.path.insert(0, SRC)
    from math_brain import consolidation
    from math_brain.models import EdgeKind, GraphEdge
    from math_brain.store import ResearchStore
    return consolidation, EdgeKind, GraphEdge, ResearchStore


def _judged():
    out = set()
    try:
        with open(LEDGER, encoding="utf-8") as f:
            for ln in f:
                try:
                    e = json.loads(ln)
                except ValueError:
                    continue
                out.add(tuple(sorted((e.get("a", ""), e.get("b", "")))))
    except OSError:
        pass
    return out


def propose(night):
    if not os.path.exists(STORE):
        print("card_links propose: no math store at %s - no card pairs tonight" % STORE)
        return 0
    try:
        C, _, _, ResearchStore = _math_brain()
    except ImportError as e:
        print("card_links propose: the math_brain package is not importable (%s) - no card pairs tonight" % e)
        return 0
    C.combinations = lambda it, r: ((x, y) for x, y in itertools.combinations(it, r) if x != y)
    t0 = time.time()
    with ResearchStore.open_read_only(STORE) as st:
        nodes = list(st.iter_nodes())
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            edges = list(st.iter_edges(skip_unknown=True))
    byid = {n.id: n for n in nodes}
    judged = _judged()
    # a card a newer revision supersedes is history: the hook and recall serve only the head (retrieval.py's revision
    # guard), so a link to it is never seen. Pairs are drawn from current revisions only (crawl 8 Dec, LIST line 21).
    superseded = {e.target_id for e in edges if getattr(e.kind, "value", e.kind) == "supersedes"}
    props = C._rem_candidates(tuple(nodes), tuple(edges), max_proposals=QUOTA * 8)
    plants = _plants(night, byid, superseded, C)
    planted_keys = {tuple(sorted((q["a"], q["b"]))) for q in plants}
    pairs = []
    for p in props:
        a, b = p.node_ids
        if tuple(sorted((a, b))) in judged or a in superseded or b in superseded:
            continue
        if tuple(sorted((a, b))) in planted_keys:
            continue
        pairs.append({"a": a, "b": b, "signals": p.hypothesis})
        if len(pairs) >= QUOTA - len(plants):
            break
    planted = {}
    if plants:
        rng = random.Random("plant-%s" % night)
        for q in plants:
            pairs.insert(rng.randint(0, len(pairs)), {"a": q["a"], "b": q["b"], "signals": q["signals"], "_plant": q})
    for i, q in enumerate(pairs):
        q["pair"] = "P%02d" % (i + 1)
        plant = q.pop("_plant", None)
        if plant is not None:
            planted[q["pair"]] = {"a": q["a"], "b": q["b"], "truth": plant["truth"],
                                  "relation": plant.get("relation"), "note": plant.get("why", "")}
    pairs = [{"pair": q["pair"], "a": q["a"], "b": q["b"], "signals": q["signals"]} for q in pairs]
    if planted:
        os.makedirs(PLANT_DIR, exist_ok=True)
        tmp = planted_file(night) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"night": night, "made": datetime.now().isoformat(timespec="seconds"), "pairs": planted}, f,
                      indent=1)
        os.replace(tmp, planted_file(night))
    os.makedirs(DIR, exist_ok=True)
    tmp = TONIGHT_JSON + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"night": night, "made": datetime.now().isoformat(timespec="seconds"), "pairs": pairs}, f, indent=1)
    os.replace(tmp, TONIGHT_JSON)
    out = ["# Card pairs for tonight's dream (%s)" % night, "",
           "the creator's connection finder proposed these pairs of unlinked cards from shared formula structure. Shared",
           "signals do not make a relation. Read both cards whole and judge each pair (agenda section B2).", ""]
    for q in pairs:
        out.append("## %s" % q["pair"])
        out.append("Finder: %s" % q["signals"])
        for side in ("a", "b"):
            n = byid[q[side]]
            kind = getattr(n.kind, "value", n.kind)
            out += ["", "### %s: %s (%s, id %s)" % (side.upper(), n.title.strip(), kind, n.id), "", n.body.strip()]
        out.append("")
    tmp = TONIGHT_MD + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    os.replace(tmp, TONIGHT_MD)
    print("card_links propose: %d nodes, %d edges, %d proposals, %d new pairs for night %s (%.0f s)%s"
          % (len(nodes), len(edges), len(props), len(pairs), night, time.time() - t0,
             "; %d of them planted (%s)" % (len(planted), os.path.basename(planted_file(night))) if planted else ""))
    return 0


def _read_verdicts(night, pairs):
    """The dream's verdicts by pair, only for tonight's pairs; ids always come from tonight.json."""
    out = {}
    try:
        with open(verdict_file(night), encoding="utf-8") as f:
            for ln in f:
                try:
                    v = json.loads(ln)
                except ValueError:
                    continue
                p = str(v.get("pair", "")).strip().upper()
                if p not in pairs:
                    continue
                verdict = str(v.get("verdict", "")).strip().lower()
                rel = str(v.get("relation", "semantic_association")).strip().lower()
                if verdict not in ("link", "false_echo") or (verdict == "link" and rel not in RELATIONS):
                    continue
                out[p] = {"verdict": verdict, "relation": rel, "why": str(v.get("why", "")).strip()[:500]}
    except OSError:
        pass
    return out


def _check(cands, byid, night):
    """The independent check: one session on CHECK_MODEL, no tools, card text in the prompt. {pair: (agree, why)}."""
    claude = None
    for c in (os.environ.get("CLAUDE_BIN"), os.path.expanduser("~/.local/bin/claude")):
        if c and os.path.exists(c):
            claude = c
            break
    if not claude:
        import shutil
        claude = shutil.which("claude")
    if not claude:
        return None
    lines = ["You are checking links another reader proposed between cards of a mathematics store. For each pair,",
             "decide whether a reader of one card should be pointed to the other: the two are about the same object,",
             "result or method (not merely sharing notation), and the stated relation is right. a_depends_on_b means",
             "card A uses the object or result of card B. Be strict: shared symbols alone are not a relation.",
             "Answer with only a JSON array, one object per pair: {\"pair\": \"P01\", \"agree\": true or false,",
             "\"why\": \"one sentence\"}. Do not use any tool.", ""]
    for p, (q, v) in cands.items():
        lines.append("## %s  proposed relation: %s; reason given: %s" % (p, v["relation"], v["why"]))
        for side in ("a", "b"):
            n = byid[q[side]]
            lines += ["### %s: %s" % (side.upper(), n.title.strip()), n.body.strip(), ""]
    os.makedirs(DIR, exist_ok=True)
    pf = os.path.join(DIR, "check_%s.prompt.md" % night)
    open(pf, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    # hooks off: the checker reads the cards and nothing else. With them on (8 Dec), the stop hooks had it end on a
    # status summary instead of the array, so every link read as rejected, and the checklist took its prompt as an ask.
    cmd = [claude, "-p", "--output-format", "json", "--model", CHECK_MODEL, "--permission-mode", "dontAsk",
           "--settings", '{"disableAllHooks": true, "advisorModel": ""}', "--disallowedTools", "Bash", "Read", "Write", "Edit", "Glob", "Grep", "Agent", "Task", "WebFetch",
           "WebSearch", "NotebookEdit"]
    env = dict(os.environ, PYTHONUTF8="1")
    env.pop("CLAUDECODE", None)
    try:
        with open(pf, "rb") as fin:
            r = subprocess.run(cmd, stdin=fin, capture_output=True, timeout=900, cwd=DIR, env=env)
        res = json.loads(r.stdout.decode("utf-8", "replace"))
    except Exception as e:
        print("card_links check failed: %r" % (e,))
        return None
    open(os.path.join(DIR, "check_%s.out.json" % night), "w", encoding="utf-8").write(json.dumps(res))
    text = str(res.get("result") or "")
    i, j = text.find("["), text.rfind("]")
    try:
        arr = json.loads(text[i:j + 1]) if 0 <= i < j else []
    except ValueError:
        arr = []
    out = {}
    for o in arr:
        if isinstance(o, dict) and str(o.get("pair", "")).upper() in cands:
            out[str(o["pair"]).upper()] = (o.get("agree") is True, str(o.get("why", ""))[:500])
    if not out:
        print("card_links check: no verdicts in the checker's answer (check_%s.out.json)" % night)
        return None
    return out


def land(night_arg=None):
    try:
        t = json.load(open(TONIGHT_JSON, encoding="utf-8"))
    except (OSError, ValueError):
        print("card_links land: no tonight.json - nothing to do")
        return 0
    night = t["night"]
    if night_arg and night_arg != night:
        print("card_links land: tonight.json is for %s, not %s" % (night, night_arg))
        return 1
    if os.path.exists(os.path.join(DIR, "landed_%s.txt" % night)) or os.path.exists(os.path.join(DIR, "done_%s" % night)):
        print("card_links land: night %s already landed" % night)
        return 0
    pairs = {q["pair"]: q for q in t["pairs"]}
    verdicts = _read_verdicts(night, pairs)
    if not verdicts:
        print("card_links land: no verdicts in %s - nothing judged tonight" % verdict_file(night))
        return 0
    _, EdgeKind, GraphEdge, ResearchStore = _math_brain()
    with ResearchStore.open_read_only(STORE) as st:
        byid = {}
        for q in pairs.values():
            for side in ("a", "b"):
                n = st.get_node(q[side])
                if n is not None:
                    byid[q[side]] = n
    # planted pairs go to the check like any other (it is not told which they are), and never further
    planted = _load_planted(night, pairs)
    cands = {p: (pairs[p], v) for p, v in verdicts.items()
             if v["verdict"] == "link" and pairs[p]["a"] in byid and pairs[p]["b"] in byid}
    checked = _check(cands, byid, night) if cands else {}
    if cands and checked is None:
        print("card_links land: the independent check did not run - nothing landed; verdicts kept for a later run")
        return 1
    stamp = datetime.now().isoformat(timespec="seconds")
    if planted:
        prow = []
        for p, r in sorted(planted.items()):
            v = verdicts.get(p)
            agree, cwhy = checked.get(p, (None, "")) if v and v["verdict"] == "link" else (None, "")
            prow.append({"at": stamp, "night": night, "pair": p, "a": r["a"], "b": r["b"], "truth": r["truth"],
                         "verdict": v["verdict"] if v else None, "relation": v["relation"] if v and v["verdict"] == "link" else None,
                         "why": v["why"] if v else "", "check_agree": agree, "check_why": cwhy})
        os.makedirs(PLANT_DIR, exist_ok=True)
        with open(PLANT_RESULTS, "a", encoding="utf-8") as f:
            for row in prow:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        verdicts = {p: v for p, v in verdicts.items() if p not in planted}
        cands = {p: c for p, c in cands.items() if p not in planted}
        checked = {p: c for p, c in checked.items() if p not in planted}
        pairs = {p: q for p, q in pairs.items() if p not in planted}
        tally = {}
        for row in prow:
            k = (row["truth"], row["verdict"] == "link", bool(row["check_agree"]))
            tally[k] = tally.get(k, 0) + 1
        nr = sum(1 for r in prow if r["truth"] == "right")
        nw = len(prow) - nr
        print("card_links land: planted %d (right %d, wrong %d): the dream linked %d of the right and %d of the wrong; "
              "the check agreed on %d of the right and %d of the wrong; none staged (%s)"
              % (len(prow), nr, nw, sum(v for (t, l, _), v in tally.items() if t == "right" and l),
                 sum(v for (t, l, _), v in tally.items() if t == "wrong" and l),
                 sum(v for (t, l, c), v in tally.items() if t == "right" and l and c),
                 sum(v for (t, l, c), v in tally.items() if t == "wrong" and l and c), os.path.basename(PLANT_RESULTS)))
    staged, ledger = [], []
    existing = set()
    with ResearchStore.open_read_only(STORE) as st:
        ends = [x for q in pairs.values() for x in (q["a"], q["b"])]
        if ends:
            qm = ",".join("?" * len(ends))
            existing = {tuple(r) for r in st.connection.execute(
                "SELECT source_id, target_id, kind FROM edges WHERE source_id IN (%s) AND target_id IN (%s)" % (qm, qm),
                ends + ends)}
    for p, v in sorted(verdicts.items()):
        q = pairs[p]
        agree, cwhy = checked.get(p, (False, "not checked")) if v["verdict"] == "link" else (None, "")
        landed = v["verdict"] == "link" and agree
        row = {"at": stamp, "night": night, "pair": p, "a": q["a"], "b": q["b"], "verdict": v["verdict"],
               "relation": v["relation"] if v["verdict"] == "link" else None, "why": v["why"],
               "check_agree": agree, "check_why": cwhy, "landed": False}
        if landed:
            meta = {"round": "dream-%s" % night, "by": "dream + independent check", "pair": p,
                    "check": cwhy}
            if v["relation"] == "semantic_association":
                e = GraphEdge(q["a"], q["b"], EdgeKind.SEMANTIC_ASSOCIATION, v["why"], weight=0.4, metadata=meta)
            elif v["relation"] == "a_depends_on_b":
                e = GraphEdge(q["a"], q["b"], EdgeKind.DEPENDS_ON, v["why"], weight=0.55, metadata=meta)
            else:
                e = GraphEdge(q["b"], q["a"], EdgeKind.DEPENDS_ON, v["why"], weight=0.55, metadata=meta)
            # semantic_association has no direction: an edge b->a already links a and b (8 Dec, T-013)
            if (e.source_id, e.target_id, e.kind.value) in existing or (
                    e.kind.value == "semantic_association" and (e.target_id, e.source_id, e.kind.value) in existing):
                # the store keeps one row per (source, target, kind), retracted or not: an edge there already, live
                # or retracted, is not added again (a retracted one comes back only by hand)
                row["check_why"] = (cwhy + " | not landed: an edge with these ends and kind is already in the store")[:600]
            else:
                staged.append(e)
                existing.add((e.source_id, e.target_id, e.kind.value))
                row["edge_id"] = e.id
        ledger.append(row)
    ids = []
    if staged:
        with ResearchStore(STORE) as st:
            for e in staged:
                st.add_edge(e, commit=False)
            st.connection.commit()
            ids = [e.id for e in staged]
            q = "SELECT COUNT(*) FROM edges WHERE id IN (%s)" % ",".join("?" * len(ids))
            present = st.connection.execute(q, ids).fetchone()[0]
        with open(os.path.join(DIR, "landed_%s.txt" % night), "w", encoding="utf-8") as f:
            f.write("\n".join(ids) + "\n")
        if present != len(ids):
            print("card_links land: WARNING only %d of %d landed edges found after commit" % (present, len(ids)))
        for row in ledger:
            row["landed"] = "edge_id" in row
    else:
        open(os.path.join(DIR, "done_%s" % night), "w").close()
    with open(LEDGER, "a", encoding="utf-8") as f:
        for row in ledger:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    n_link = sum(1 for v in verdicts.values() if v["verdict"] == "link")
    print("card_links land: night %s: %d judged, %d the dream would link, %d the check agreed, %d edges landed (%s)"
          % (night, len(verdicts), n_link, sum(1 for a, _ in checked.values() if a), len(ids),
             "landed_%s.txt" % night if ids else "none"))
    return 0


def undo(night):
    path = os.path.join(DIR, "landed_%s.txt" % night)
    ids = [x for x in open(path, encoding="utf-8").read().split() if x]
    _, _, _, ResearchStore = _math_brain()
    with ResearchStore(STORE) as st:
        for i in ids:
            st.retract_edge(i, "card_links night %s undone by hand" % night, commit=False)
        st.connection.commit()
    print("card_links undo: retracted %d edges of night %s" % (len(ids), night))
    return 0


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if os.path.exists(OFF):
        print("card_links: off (CARD_LINKS_OFF present)")
        return 0
    if a[0] == "propose":
        return propose(a[1] if len(a) > 1 else datetime.now().strftime("%Y%m%d"))
    if a[0] == "land":
        return land(a[1] if len(a) > 1 else None)
    if a[0] == "undo" and len(a) > 1:
        return undo(a[1])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
