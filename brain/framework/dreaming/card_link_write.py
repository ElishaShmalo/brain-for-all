#!/usr/bin/env python3
"""card_link_write.py - land links between cards already in the math store, the way the creator links his store by
hand (the creator's docs/linking-the-store.md, the rounds from r32 on): stage, check, land in one transaction under the store's
write lease, keep the id of every landed edge, verify, and undo a round by retracting its ids.

A bundle cannot carry such a link: the integrator refuses a relation between two cards already in the store (the
creator's tools/integrate_drafts.py, "existing->existing relations are FORBIDDEN"). This is the writer for them. The card-link
explorer (an agent another agent starts while reading cards) lands its links through it; anyone may.

    card_link_write.py check <links.json>                     every link checked, nothing written (exit 1 if any refused)
    card_link_write.py land  <links.json> [--agent ID] [--push]
    card_link_write.py undo  <round_....jsonl> --why "<reason>" [--agent ID] [--push]
    card_link_write.py claim   --agent ID     join the agent mesh and claim the store and git:<brain-data> for 30
                                              minutes (exit 3: another agent holds one; stop and land later)
    card_link_write.py release --agent ID     release those claims and leave the mesh

links.json: {"by": "<who proposes them>", "links": [{"source": "claim_...", "target": "claim_...",
             "kind": "depends_on", "why": "<one line in your own words>"}, ...]}
  Direction is source -> target: depends_on = the source uses the target's object or result; generalizes = the source
  generalizes the target; specializes = the source is a special case of the target; cites, proves, refutes, defines
  read the same way; fails_under = the source claim fails under the condition the target card states (a pitfall,
  attempt or mistake card; the store's 160 imported fails_under edges read so); semantic_association and analogous_to
  have no direction. Ids may be any unique prefix.

The checks, per link: both ids resolve to one card in the store; neither is superseded by a newer revision; the two
differ; the kind is one of the store's relation kinds (BUNDLE_SPEC rule 6); the reason is one line of 20 to 600
characters; the link is not there already (either direction for a kind without one, generalizes A->B the same as
specializes B->A, a retracted row included, a dependency whose reverse is in the store, and a plain association
where any live link already joins the pair).

Landing: the landing tool's guards (math_transport_land.py: its lock, busy(): no ingest, recorded read, memory
transport or dream running; the hold on the memory transport, the creator's write lease), weight 0.4 and the metadata
of the creator's hand rounds, one transaction, every id checked present after. The round's record goes to
<brain-data>/links/<contributor>/round_<time>.jsonl (landed and refused rows), committed by path; the guard and the
secret scan run, and with --push the push. Landed pairs are also written to the dream's card_links ledger, so the
nightly finder does not offer them again. With --agent the mesh claims on the store and git:<brain-data> are asserted.
"""
import io
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import math_transport_land as mtl          # noqa: E402  the guards and paths of the landing tool, one copy

KINDS = ("depends_on", "defines", "proves", "refutes", "generalizes", "specializes", "analogous_to", "cites",
         "semantic_association", "fails_under")   # fails_under: a store kind no bundle carries, written in link rounds
SYMMETRIC = ("semantic_association", "analogous_to")
WEIGHT = 0.4                                # the creator's hand rounds (r32 on): 0.4 whatever the kind
MAX_LINKS = 25
WHY_MIN, WHY_MAX = 20, 600


class Stop(mtl.Stop):
    pass


def ledger_path():
    return os.environ.get("CARD_LINK_LEDGER") or os.path.join(HERE, "card_links", "ledger.jsonl")


def links_dir(c):
    return os.path.join(c["bd"], "links", mtl.CONTRIBUTOR)


def math_brain():
    src = os.environ.get("MATHBRAIN_SRC") or os.path.join(HERE, "..", "mathbrain", "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from math_brain.models import EdgeKind, GraphEdge
    from math_brain.store import ResearchStore
    return EdgeKind, GraphEdge, ResearchStore


def load_links(path):
    try:
        with io.open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as ex:
        raise Stop("links: cannot read %s (%s)" % (path, ex))
    if isinstance(doc, list):
        doc = {"links": doc}
    links = doc.get("links") if isinstance(doc, dict) else None
    if not isinstance(links, list) or not links:
        raise Stop("links: %s holds no list of links" % path)
    if len(links) > MAX_LINKS:
        raise Stop("links: %d links; at most %d a round" % (len(links), MAX_LINKS))
    return str(doc.get("by") or "").strip()[:80], links


# ------------------------------------------------------------------------------------------------ checks
def resolve(con, ident):
    """(full id, title, '') or (None, None, why)."""
    ident = str(ident or "").strip()
    if not re.match(r"[a-z]+_[0-9a-f]{6,}\Z", ident):
        return None, None, "%r is not a card id" % ident[:80]
    row = con.execute("SELECT id, title FROM nodes WHERE id = ?", (ident,)).fetchone()
    if row:
        return row[0], row[1], ""
    rows = con.execute("SELECT id, title FROM nodes WHERE id LIKE ? LIMIT 3", (ident + "%",)).fetchall()
    if not rows:
        return None, None, "%s is not in the store" % ident
    if len(rows) > 1:
        return None, None, "%s names more than one card; give more of the id" % ident
    return rows[0][0], rows[0][1], ""


def retracted(con):
    try:
        return {r[0] for r in con.execute("SELECT edge_id FROM edge_retractions")}
    except Exception:
        return set()


def superseder(con, nid, gone):
    for eid, src in con.execute("SELECT id, source_id FROM edges WHERE kind = 'supersedes' AND target_id = ?", (nid,)):
        if eid not in gone:
            return src
    return ""


def equivalents(s, t, kind):
    out = [(s, t, kind)]
    if kind in SYMMETRIC:
        out.append((t, s, kind))
    if kind == "generalizes":
        out.append((t, s, "specializes"))
    if kind == "specializes":
        out.append((t, s, "generalizes"))
    return out


def check_all(con, links):
    """[(row, why_refused or '')]: each link with its full ids and titles."""
    gone = retracted(con)
    seen = set()
    out = []
    for i, ln in enumerate(links):
        ln = ln if isinstance(ln, dict) else {}
        kind = str(ln.get("kind") or "").strip()
        why = str(ln.get("why") or "").strip()
        row = {"n": i + 1, "kind": kind, "why": why}
        s, st, e1 = resolve(con, ln.get("source"))
        t, tt, e2 = resolve(con, ln.get("target"))
        row.update({"source": s or str(ln.get("source") or "")[:80], "target": t or str(ln.get("target") or "")[:80],
                    "source_title": st, "target_title": tt})
        err = e1 or e2
        if not err and s == t:
            err = "a card cannot be linked to itself"
        if not err and kind not in KINDS:
            err = "kind %r is not one of %s" % (kind, ", ".join(KINDS))
        if not err and ("\n" in why or not (WHY_MIN <= len(why) <= WHY_MAX)):
            err = "the reason must be one line of %d to %d characters" % (WHY_MIN, WHY_MAX)
        if not err:
            for end in (s, t):
                newer = superseder(con, end, gone)
                if newer:
                    err = "%s is superseded by %s; link the current revision" % (end, newer)
                    break
        if not err:
            for a, b, k in equivalents(s, t, kind):
                r = con.execute("SELECT id FROM edges WHERE source_id = ? AND target_id = ? AND kind = ?",
                                (a, b, k)).fetchone()
                if r:
                    err = "already in the store as %s %s -> %s (%s%s)" % (k, a[:16], b[:16], r[0][:21],
                                                                          ", retracted: comes back only by hand"
                                                                          if r[0] in gone else "")
                    break
        if not err and kind == "depends_on" and con.execute(
                "SELECT 1 FROM edges WHERE source_id = ? AND target_id = ? AND kind = 'depends_on'", (t, s)).fetchone():
            err = "the store has the reverse dependency %s -> %s; two cards cannot each use the other" % (t[:16], s[:16])
        if not err and kind == "semantic_association":
            for eid, k in con.execute("SELECT id, kind FROM edges WHERE (source_id = ? AND target_id = ?) OR "
                                      "(source_id = ? AND target_id = ?)", (s, t, t, s)):
                if eid not in gone:
                    err = "the pair is already linked (%s); a plain association adds nothing" % k
                    break
        if not err:
            key = frozenset(equivalents(s, t, kind))
            if any(x in seen for x in key):
                err = "the same link twice in this round"
            seen.update(key)
        out.append((row, err))
    return out


def say_checks(checked):
    for row, err in checked:
        mtl.say("%2d %s %s %s -> %s%s" % (row["n"], "REFUSED" if err else "OK     ", row["kind"] or "?",
                                         row["source"][:22], row["target"][:22], (": " + err) if err else ""))


def cmd_check(c, path):
    _, links = load_links(path)
    _, _, ResearchStore = math_brain()
    with ResearchStore.open_read_only(c["store"]) as st:
        checked = check_all(st.connection, links)
    say_checks(checked)
    bad = sum(1 for _, e in checked if e)
    mtl.say("%d of %d links pass the checks" % (len(checked) - bad, len(checked)))
    return 1 if bad else 0


# ------------------------------------------------------------------------------------------------ land
def assert_claims(c, agent):
    if not agent:
        return
    if not c["mesh"]:
        raise Stop("claims: no agent_mesh.py found for --agent")
    for r in resources(c):
        rc, out = mtl.py(c["mesh"], "assert", "--agent", agent, "--resource", r)
        if rc:
            raise Stop("claims: %s holds no live claim on %s (%s)" % (agent, r, out[-200:]))


def resources(c):
    return [c["store"], "git:" + c["bd"]]


def cmd_claim(c, agent):
    if not agent or not c["mesh"]:
        raise Stop("claim: give --agent ID (and the mesh must be installed)")
    rc, out = mtl.py(c["mesh"], "hello", "--agent", agent, "--runtime", "claude-code", "--task", "card links")
    if rc:
        raise Stop("claim: mesh hello failed (%s)" % out[-200:])
    args = ["claim", "--agent", agent, "--purpose", "card links (card_link_write.py)", "--ttl", "30m"]
    for r in resources(c):
        args += ["--resource", r]
    rc, out = mtl.py(c["mesh"], *args)
    mtl.say(out[-600:])
    return rc


def cmd_release(c, agent):
    if not agent or not c["mesh"]:
        raise Stop("release: give --agent ID (and the mesh must be installed)")
    args = ["release", "--agent", agent]
    for r in resources(c):
        args += ["--resource", r]
    rc, out = mtl.py(c["mesh"], *args)
    rc2, out2 = mtl.py(c["mesh"], "bye", "--agent", agent, "--summary", "card links done")
    mtl.say((out + "\n" + out2)[-400:])
    return rc or rc2


def guard_writers(c, ctx):
    if os.path.exists(c["objects"]):
        raise Stop("%s: %s exists (an ingest is running); nothing written" % (ctx, c["objects"]))
    w = mtl.busy(c)
    if w:
        raise Stop("%s: a writer or the dream is running (%s); run the command again later" % (ctx, w))


def commit_record(c, path, msg, push):
    bd = c["bd"]
    rc, out = mtl.git(bd, "rev-parse", "--is-inside-work-tree")
    if rc or out.strip() != "true":
        mtl.say("not committed: %s is not a git repository" % bd)
        return
    rel = os.path.relpath(path, bd).replace(os.sep, "/")
    rc, out = mtl.git(bd, "add", "--", rel)
    if rc:
        raise Stop("commit: git add: %s" % out[-300:])
    rc, out = mtl.git(bd, "commit", "-q", "-m", msg, "--", rel)
    if rc:
        raise Stop("commit: %s" % out[-300:])
    rc, head = mtl.git(bd, "rev-parse", "--short", "HEAD")
    mtl.say("committed %s: %s" % (head.strip(), rel))
    rc, out = mtl.git(bd, "remote")
    if not push and "origin" not in out.split():
        mtl.say("not pushed: %s has no remote origin" % bd)
        return
    mtl.publish(c, push)


def cmd_land(c, path, agent, push):
    by, links = load_links(path)
    assert_claims(c, agent)
    EdgeKind, GraphEdge, ResearchStore = math_brain()
    stamp = time.strftime("%Y%m%d_%H%M%S")
    with mtl.Lock(c):
        guard_writers(c, "land")
        release = mtl.transport_hold(c, "card links %s" % stamp)
        try:
            guard_writers(c, "land")        # a transport pass begun before the hold
            with ResearchStore(c["store"]) as st:
                con = st.connection
                checked = check_all(con, links)
                say_checks(checked)
                ok = [row for row, err in checked if not err]
                if not ok:
                    mtl.say("nothing landed: every link was refused")
                    return 1
                staged = []
                for row in ok:
                    meta = {"builder": "explorer.hand.%s" % stamp, "confidence": "medium", "rule": "explorer_hand",
                            "by": (agent or by or "unnamed")[:80]}
                    e = GraphEdge(row["source"], row["target"], EdgeKind(row["kind"]), row["why"], weight=WEIGHT,
                                  metadata=meta)
                    staged.append((row, e))
                for _, e in staged:
                    st.add_edge(e, commit=False)
                con.commit()
                ids = [e.id for _, e in staged]
                q = "SELECT COUNT(*) FROM edges WHERE id IN (%s)" % ",".join("?" * len(ids))
                present = con.execute(q, ids).fetchone()[0]
                gone = retracted(con)
        finally:
            release()
        if present != len(ids) or any(i in gone for i in ids):
            raise Stop("verify: %d of %d landed edges found live after the commit" % (present, len(ids)))
        os.makedirs(links_dir(c), exist_ok=True)
        rec = os.path.join(links_dir(c), "round_%s.jsonl" % stamp)
        k = 1
        while os.path.exists(rec):
            k += 1
            rec = os.path.join(links_dir(c), "round_%s_%d.jsonl" % (stamp, k))
        at = time.strftime("%Y-%m-%dT%H:%M:%S")
        with io.open(rec, "w", encoding="utf-8", newline="\n") as fh:
            for row, e in staged:
                fh.write(json.dumps(dict(row, at=at, landed=True, edge_id=e.id, weight=WEIGHT, by=e.metadata["by"]),
                                    ensure_ascii=False) + "\n")
            for row, err in checked:
                if err:
                    fh.write(json.dumps(dict(row, at=at, landed=False, refused=err, by=(agent or by or "")[:80]),
                                        ensure_ascii=False) + "\n")
        for row, e in staged:
            mtl.append(ledger_path(), {"at": at, "night": "explorer", "pair": None, "a": row["source"],
                                       "b": row["target"], "verdict": "link", "relation": row["kind"],
                                       "why": row["why"], "check_agree": None, "check_why": "card_link_write.py",
                                       "landed": True, "edge_id": e.id, "round": os.path.basename(rec)})
        mtl.say("LANDED %d of %d links (%s); undo: card_link_write.py undo %s --why ..." % (
            len(ids), len(checked), os.path.basename(rec), rec))
        commit_record(c, rec, "link cards: round %s (%d)" % (stamp, len(ids)), push)
    return 0


def cmd_undo(c, path, why, agent, push):
    if not why or len(why) < 10:
        raise Stop("undo: give --why with the reason (10 characters or more)")
    rows = mtl.rows(path)
    ids = [r["edge_id"] for r in rows if r.get("landed") and r.get("edge_id")]
    if not ids:
        raise Stop("undo: %s lists no landed edge" % path)
    assert_claims(c, agent)
    _, _, ResearchStore = math_brain()
    with mtl.Lock(c):
        guard_writers(c, "undo")
        n = 0
        with ResearchStore(c["store"]) as st:
            gone = retracted(st.connection)
            for i in ids:
                if i not in gone:
                    st.retract_edge(i, "card_link_write round %s undone: %s" % (os.path.basename(path), why),
                                    commit=False)
                    n += 1
            st.connection.commit()
        mtl.append(path, {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "undone": ids, "why": why,
                          "by": (agent or "")[:80]})
        mtl.say("retracted %d edge(s) of %s" % (n, os.path.basename(path)))
        commit_record(c, path, "unlink cards: round %s" % os.path.basename(path)[6:-6], push)
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0

    def opt(name):
        if name in argv:
            i = argv.index(name)
            if i + 1 < len(argv):
                return argv[i + 1]
        return ""
    c = mtl.cfg()
    try:
        if argv[0] == "claim":
            return cmd_claim(c, opt("--agent"))
        if argv[0] == "release":
            return cmd_release(c, opt("--agent"))
        if argv[0] == "check" and len(argv) > 1:
            return cmd_check(c, argv[1])
        if argv[0] == "land" and len(argv) > 1:
            return cmd_land(c, argv[1], opt("--agent"), "--push" in argv)
        if argv[0] == "undo" and len(argv) > 1:
            return cmd_undo(c, argv[1], opt("--why"), opt("--agent"), "--push" in argv)
    except mtl.Stop as ex:
        mtl.say("STOPPED: %s" % ex)
        return 2
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
