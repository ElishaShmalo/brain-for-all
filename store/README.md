# The card exporter

`export_cards.py` chooses the cards the package ships from a population store, writes them out in the form the
library's `tools/import_store.py` replays, and rebuilds a store from that export so it can be measured. The rule
is the one decided on 29 November (docs/INVENTORY.md, section 9, item 1), with the builder's calls of
3 December: rule D on our digests of textbooks and of published papers.

It reads the store read-only (an sqlite URI with `mode=ro`, one read transaction) and never writes it. It finds
the store through `--store` or `MATHBRAIN_STORE`, and the library's export and import code in the `tools/` and
`src/` folders beside the store's `local/` folder.

## What ships

- Eligible for rule D: our textbook digests and our paper digests. A paper digest whose paper was written by the
  maker or the creator is their own research and stays out (the names come from the local names file, below).
- A paper digest ships only when its paper was peer reviewed: `peer_review.json` gives each digested paper (by
  arXiv id or library locator) a status, and only `journal` and `proceedings` ship. A preprint, a project note,
  or a paper not yet in the table stays out, and `--report` names each one. The statuses were set on 3 December
  from the arXiv journal reference and DOI, Semantic Scholar, Crossref and the venue the source entry states;
  `proceedings` covers refereed conference papers and chapters of edited volumes (lecture notes in a school's
  proceedings, the ICM proceedings). A new digest needs its paper added before it can ship.
- Out: Wikipedia, ProofWiki, research, owner, campaign, memory and record cards, the arXiv harvest, the upstream
  curated corpus, cards with no namespace and vocabulary cards. Web-page digests are recognised but stay out.
- Rule D: at least 3 meaningful links and at least 10 next-nearest neighbours, both counted among eligible cards.
- With a kept card ship: the current revision of a chain it links to through an older revision (the link to the
  old revision is dropped); the source entries and source records it cites or names in its bundle locator (source
  entries do not count toward the rule themselves); the evidence rows of shipped claims; the links whose two ends
  both ship, retracted links left out; a bundle manifest only when every card in it ships, with its relations to
  cards that do not ship removed.

## Cleaning

The live store is never changed. The export cleans every string it writes:

- a path under a home folder becomes "a check script (not shipped)" or "a local file (not shipped)";
- the maker's and the creator's names become roles, by the rules `installer/sync_from_source.py` uses, read from
  the local names file (`BFA_NAME_RULES`, default `~/.config/brain-for-all/names.local`; it never enters a
  repository, and the export refuses to run without it);
- paper digests move from their project namespaces to `<own>.papers`, and their domain becomes "published
  papers"; project names in their bundle names are dropped, consistently in every table.

Then it recomputes the content digests that cover the changed rows (node, claim, edge, evidence and bundle
manifest digests, and the bundle digest recorded on member cards) with the library's own models. Card ids are
kept. What cannot be recomputed is the release authorization inside each bundle manifest (a keyed MAC over the
original release); nothing on the read path checks it, but re-ingesting a shipped bundle would. `--no-bundles`
leaves the bundle tables out, and `--raw` skips the cleaning for comparison only.

## Running it

Counts only, no card text:

    python3 store/export_cards.py --store <brain>/local/population/brain.sqlite3

The export goes to a folder outside this repository (the script refuses any other):

    python3 store/export_cards.py --store <store> --export <out dir>

The folder gets one JSONL file per table, as `tools/export_store.py` writes them, a `MANIFEST.json` with counts
and digests, and `SOURCES.md`: the books and papers the shipped cards digest, then those they only cite.

To rebuild and check a store from the export (point `HOME` at a scratch folder):

    python3 store/export_cards.py --store <store> --rebuild <out dir> --db <scratch>/brain.sqlite3

The rebuild reports the tables, the size, foreign-key problems, digests that fail and the kinds of card found.
Before shipping, also run the private-label check on the export folder
(`BRAIN_PRIVATE_LABELS=<labels file> python3 <brain>/framework/scripts/check_no_private_labels.py <out dir>`).
