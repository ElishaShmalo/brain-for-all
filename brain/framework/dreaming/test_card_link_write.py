"""Tests for card_link_write.py: a made-up store in a temp folder, every path from the environment; the live store,
transport, mesh and brain-data are never touched.

    python test_card_link_write.py
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SRC = os.environ.get("MATHBRAIN_SRC") or next(
    (p for p in (os.path.join(HERE, "..", "mathbrain", "src"),
                 os.path.join(HERE, "..", "..", "local", "runtime", "mathbrain", "src")) if os.path.isdir(p)), "")
os.environ["MATHBRAIN_SRC"] = SRC
sys.path.insert(0, SRC)

A = "claim_" + "a1" * 32
B = "claim_" + "b2" * 32
C = "claim_" + "c3" * 32
OLD = "claim_" + "d4" * 32
NEW = "claim_" + "e5" * 32
AMB1 = "claim_" + "f6" * 31 + "01"
AMB2 = "claim_" + "f6" * 31 + "02"
WHY = "the source uses the target's definition of the object it studies"


def make_store(path):
    from math_brain.models import EdgeKind, GraphEdge, GraphNode, NodeKind
    from math_brain.store import ResearchStore
    with ResearchStore(path) as st:
        for nid, title in ((A, "Card A"), (B, "Card B"), (C, "Card C"), (OLD, "Old card"), (NEW, "New card"),
                           (AMB1, "Amb one"), (AMB2, "Amb two")):
            st.add_node(GraphNode(nid, NodeKind.CLAIM, title, "body of " + title))
        st.add_edge(GraphEdge(NEW, OLD, EdgeKind.SUPERSEDES, "a newer revision"))
        st.add_edge(GraphEdge(B, C, EdgeKind.SEMANTIC_ASSOCIATION, "already joined", weight=0.4))
        st.add_edge(GraphEdge(A, C, EdgeKind.GENERALIZES, "A generalizes C", weight=0.4))


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="clw_")
        self.store = os.path.join(self.d, "population", "brain.sqlite3")
        os.makedirs(os.path.dirname(self.store))
        make_store(self.store)
        self.bd = os.path.join(self.d, "brain-data")
        os.makedirs(self.bd)
        self.procs = os.path.join(self.d, "procs.txt")
        io.open(self.procs, "w").write("python something_else.py\n")
        self.transport = os.path.join(self.d, "math_transport.py")
        io.open(self.transport, "w").write(
            "import sys\nopen(%r, 'a').write(' '.join(sys.argv[1:2]) + '\\n')\n"
            "print('store held' if sys.argv[1] == 'hold' else 'released')\n" % os.path.join(self.d, "holds.txt"))
        self.mesh = os.path.join(self.d, "mesh.py")
        io.open(self.mesh, "w").write("import sys\nopen(%r, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
                                      "sys.exit(3 if 'agent-ok' not in sys.argv and sys.argv[1] in ('claim', 'assert') else 0)\n" % os.path.join(self.d, "mesh.txt"))
        self.scan = os.path.join(self.d, "scan.py")
        io.open(self.scan, "w").write("import sys\nsys.exit(0)\n")
        self.ledger = os.path.join(self.d, "card_links", "ledger.jsonl")
        self.env = {"MATHBRAIN_STORE": self.store, "BRAIN_DATA_DIR": self.bd, "MATH_TRANSPORT_LAND_PROCS": self.procs,
                    "MATH_TRANSPORT_LAND_TRANSPORT": self.transport, "MATH_TRANSPORT_LAND_MESH": self.mesh,
                    "MATH_TRANSPORT_LAND_SCAN": self.scan, "MATH_TRANSPORT_LAND_LOCK": os.path.join(self.d, "land.lock"),
                    "CARD_LINK_LEDGER": self.ledger}
        self.old = {k: os.environ.get(k) for k in self.env}
        os.environ.update(self.env)
        import card_link_write
        self.w = card_link_write

    def tearDown(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.d, ignore_errors=True)

    def links(self, links, name="links.json"):
        p = os.path.join(self.d, name)
        io.open(p, "w", encoding="utf-8").write(json.dumps({"by": "test", "links": links}))
        return p

    def checked(self, links):
        from math_brain.store import ResearchStore
        with ResearchStore.open_read_only(self.store) as st:
            return [err for _, err in self.w.check_all(st.connection, links)]

    def edges(self):
        from math_brain.store import ResearchStore
        with ResearchStore.open_read_only(self.store) as st:
            return st.connection.execute("SELECT source_id, target_id, kind, weight, metadata_json, id FROM edges "
                                         "WHERE kind != 'supersedes'").fetchall()

    def test_checks(self):
        L = lambda s, t, k="depends_on", why=WHY: {"source": s, "target": t, "kind": k, "why": why}
        errs = self.checked([
            L(A[:12], B),                               # 0 ok, by prefix
            L(A, "claim_0123456789"),                   # 1 not in the store
            L(A, A),                                    # 2 itself
            L(A, B, "supersedes"),                      # 3 kind
            L(A, B, why="too short"),                   # 4 reason
            L(OLD, A),                                  # 5 superseded
            L(C, B, "semantic_association"),            # 6 there already, other direction
            L(C, A, "specializes"),                     # 7 = A generalizes C
            L(A, C, "semantic_association"),            # 8 pair already linked
            L(A[:12], B),                               # 9 twice in the round
            L(AMB1[:20], A),                            # 10 ambiguous prefix
            L(A, B, why="one line\nand another line of words"),   # 11 two lines
            L("not-an-id", B),                          # 12 not an id
            L(C, A, "depends_on"),                      # 13 ok: no dependency between them yet
        ])
        self.assertEqual(errs[0], "")
        self.assertIn("not in the store", errs[1])
        self.assertIn("itself", errs[2])
        self.assertIn("is not one of", errs[3])
        self.assertIn("one line", errs[4])
        self.assertIn("superseded by %s" % NEW, errs[5])
        self.assertIn("already in the store", errs[6])
        self.assertIn("already in the store", errs[7])
        self.assertIn("already linked", errs[8])
        self.assertIn("twice", errs[9])
        self.assertIn("more than one card", errs[10])
        self.assertIn("one line", errs[11])
        self.assertIn("not a card id", errs[12])
        self.assertEqual(errs[13], "")

    def test_check_command_writes_nothing(self):
        p = self.links([{"source": A, "target": B, "kind": "depends_on", "why": WHY}])
        self.assertEqual(self.w.main(["check", p]), 0)
        self.assertEqual(len(self.edges()), 2)
        p2 = self.links([{"source": A, "target": A, "kind": "depends_on", "why": WHY}], "bad.json")
        self.assertEqual(self.w.main(["check", p2]), 1)

    def test_land_records_and_ledger(self):
        p = self.links([{"source": A[:14], "target": B, "kind": "depends_on", "why": WHY},
                        {"source": A, "target": A, "kind": "depends_on", "why": WHY}])
        self.assertEqual(self.w.main(["land", p]), 0)
        new = [e for e in self.edges() if e[2] == "depends_on"]
        self.assertEqual(len(new), 1)
        s, t, k, wgt, meta, eid = new[0]
        self.assertEqual((s, t, wgt), (A, B, 0.4))
        m = json.loads(meta)
        self.assertEqual((m["rule"], m["confidence"]), ("explorer_hand", "medium"))
        recs = os.listdir(os.path.join(self.bd, "links", "masters-brain"))
        self.assertEqual(len(recs), 1)
        rows = [json.loads(x) for x in io.open(os.path.join(self.bd, "links", "masters-brain", recs[0]))]
        self.assertEqual([r["landed"] for r in rows], [True, False])
        self.assertEqual(rows[0]["edge_id"], eid)
        led = [json.loads(x) for x in io.open(self.ledger)]
        self.assertEqual((led[0]["a"], led[0]["b"], led[0]["edge_id"]), (A, B, eid))
        holds = io.open(os.path.join(self.d, "holds.txt")).read().split()
        self.assertEqual(holds, ["hold", "release"])
        self.assertEqual(self.checked([{"source": B, "target": A, "kind": "depends_on", "why": WHY}])[0][:30],
                         "the store has the reverse depe")
        # landing the same link again is refused: nothing new
        self.assertEqual(self.w.main(["land", self.links([{"source": B, "target": A, "kind": "depends_on",
                                                           "why": WHY}, {"source": A, "target": B,
                                                                         "kind": "depends_on", "why": WHY}],
                                                         "again.json")]), 1)
        self.assertEqual(self.w.main(["land", self.links([{"source": A, "target": B, "kind": "depends_on",
                                                           "why": WHY}], "third.json")]), 1)

    def test_refused_while_dream_runs(self):
        io.open(self.procs, "w").write("/usr/bin/python3 /x/run_dream.py --night\n")
        p = self.links([{"source": A, "target": B, "kind": "depends_on", "why": WHY}])
        self.assertEqual(self.w.main(["land", p]), 2)
        self.assertEqual(len(self.edges()), 2)
        self.assertFalse(os.path.exists(os.path.join(self.bd, "links")))

    def test_refused_without_claims(self):
        p = self.links([{"source": A, "target": B, "kind": "depends_on", "why": WHY}])
        self.assertEqual(self.w.main(["land", p, "--agent", "agent-bad"]), 2)
        self.assertEqual(len(self.edges()), 2)
        self.assertEqual(self.w.main(["land", p, "--agent", "agent-ok"]), 0)
        self.assertEqual(len(self.edges()), 3)

    def test_claim_and_release(self):
        self.assertEqual(self.w.main(["claim", "--agent", "agent-bad"]), 3)
        self.assertEqual(self.w.main(["claim", "--agent", "agent-ok"]), 0)
        self.assertEqual(self.w.main(["release", "--agent", "agent-ok"]), 0)
        calls = io.open(os.path.join(self.d, "mesh.txt")).read().splitlines()
        claim = [x for x in calls if x.startswith("claim") and "agent-ok" in x][0]
        self.assertIn("--resource %s" % self.store, claim)
        self.assertIn("--resource git:%s" % self.bd, claim)
        self.assertTrue(any(x.startswith("bye --agent agent-ok") for x in calls))

    def test_commit_push_and_undo(self):
        origin = os.path.join(self.d, "origin.git")
        g = lambda *a: subprocess.run(["git"] + list(a), capture_output=True, text=True, check=True)
        g("init", "-q", "--bare", "-b", "main", origin)
        g("init", "-q", "-b", "main", self.bd)
        g("-C", self.bd, "config", "user.email", "t@example.invalid")
        g("-C", self.bd, "config", "user.name", "t")
        io.open(os.path.join(self.bd, "README.md"), "w").write("x\n")
        g("-C", self.bd, "add", "README.md")
        g("-C", self.bd, "commit", "-q", "-m", "init")
        g("-C", self.bd, "remote", "add", "origin", origin)
        g("-C", self.bd, "push", "-q", "origin", "main")
        p = self.links([{"source": A, "target": B, "kind": "cites", "why": WHY}])
        self.assertEqual(self.w.main(["land", p, "--push"]), 0)
        log = g("--git-dir", origin, "log", "--oneline", "main").stdout
        self.assertIn("link cards: round", log)
        rec = os.path.join(self.bd, "links", "masters-brain", os.listdir(os.path.join(self.bd, "links",
                                                                                      "masters-brain"))[0])
        self.assertEqual(self.w.main(["undo", rec]), 2)                 # no reason given
        self.assertEqual(self.w.main(["undo", rec, "--why", "the link was wrong", "--push"]), 0)
        from math_brain.store import ResearchStore
        with ResearchStore.open_read_only(self.store) as st:
            live = [e for e in st.iter_edges(skip_unknown=True) if e.kind.value == "cites"]
        self.assertEqual(live, [])
        self.assertIn("unlink cards", g("--git-dir", origin, "log", "--oneline", "main").stdout)


if __name__ == "__main__":
    unittest.main(verbosity=1)
