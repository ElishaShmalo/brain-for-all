#!/usr/bin/env python3
"""remember_bundle.py - /remember's build: research entries of one project into a draft bundle, with no book behind them.

    remember_bundle.py --drafts DIR --project ergodicity-1d --unit <topic> --date 2026-11-25 [--store S] [--ledger L]
                       [--inbox DIR] [--bundles DIR] [--dry]

It is digest_bundle.py's build (the same writer, checks and file names) with two changes, kept in this file
so the pinned digest_bundle.py stays as the cut-over verified it:
- no Digest file: the bundle is named bundle_<date>-research-<project>-<unit>.json, as the research bundles
  bundle_014 and bundle_030 were (Claude's entries go in it, marked unaudited, since 10 Dec 2026);
- every draft must be origin claude, mine or web and of this project (a draft with no project: line is given it); a
  source, book or paper entry goes through /digest.
The entries' namespace is masters.<project>, as for every own-work card. check, landed and lookup are
digest_bundle.py's own commands.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import digest_bundle as db  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--drafts", required=True)
    ap.add_argument("--project", required=True, help="the project or course id (projects.json), e.g. ergodicity-1d")
    ap.add_argument("--unit", required=True, help="a short kebab topic; a file name once used is spent")
    ap.add_argument("--date", required=True)
    ap.add_argument("--store", default=db.STORE)
    ap.add_argument("--ledger", default=os.path.join(os.path.dirname(db.STORE), "integration_ledger.jsonl"))
    ap.add_argument("--inbox", default=os.path.join(db.BRAIN_DATA, "inbox", db.CONTRIBUTOR))
    ap.add_argument("--bundles", default=os.path.join(db.BRAIN_DATA, "bundles", db.CONTRIBUTOR))
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args(argv)
    proj = a.project
    try:
        if not db.IDENT.fullmatch(proj or "") or "." in proj:
            raise db.Refused("--project %r: the project id in lowercase kebab (ergodicity-1d)" % proj)
        parse = db.parse_draft

        def parse_research(path):
            c = parse(path)
            if c["kind"] == "source" or c["origin"] in ("book", "paper"):
                raise db.Refused("%s: a source, book or paper entry goes through /digest, not /remember" % c["id"])
            if not c["project"]:
                c["project"] = [proj]
            elif c["project"][0] != proj:
                raise db.Refused("%s: project: %s, but --project %s" % (c["id"], c["project"][0], proj))
            return c

        db.parse_draft = parse_research
        db.read_digest = lambda _path: {"card": "research-" + proj, "logical_id": "", "library": "", "area": None,
                                        "items": [], "text": ""}
        a.digest, a.map = "(research:%s)" % proj, False
        return db.cmd_build(a)
    except db.Refused as e:
        print("remember_bundle.py: REFUSED: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
