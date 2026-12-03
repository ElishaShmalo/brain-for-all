# brain-data

The source of truth for the masters brain after the redo on the creator's systems (plan: `~/research/masters_projects/brain_improvement/plans/2026-11-17_redo_on_creator_plan.md`). Local only: never pushed.

- `bundles/`: our cards as draft bundles for his math store (A). The store, `~/Brain/math-brain-ours/local/population/brain.sqlite3`, is built from his export plus a replay of these bundles; it is never the source of truth.
- `records/`: what does not go to A (B): working lessons and decisions, as framework memory records.
- `library/`: the book library's metadata, `books.tsv` and `sources.tsv` (see `library/README.md`). The page index, `ocr/` and the PDFs are never tracked; until the cut-over they stay in `~/Brain/masters_brain/library/`.
- `tools/`: `library.py`, the library as a standalone tool (add, list, search, pages, set, ocr, remove, export-meta); `library_sources.py`, which writes `library/sources.tsv`; `test_library.py`.
- `hooks/`: our Mac compaction hook and the script that swaps it in after each install of his framework.
- `env.sh`: the environment that points his tools at our checkout; `bin/his`: runs one of his tools with a scratch HOME until the cut-over.
- `inbox/` (ignored): the integrator's staging folder, `<contributor>/bundle_*.json` plus `BUNDLE_SPEC.md`, a copy of the tracked `BUNDLE_SPEC.md` (itself a copy of `docs/adding-cards.md` in our checkout); copy it again if the inbox is remade.

`~/Brain/math-brain-public` is the creator's repository as he publishes it: pulled and checked, never written to. `~/Brain/math-brain-ours` is a clone of it (origin = that folder, push disabled) whose tracked files never change.
