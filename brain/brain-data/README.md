# brain-data

The source of truth for the masters brain after the redo on the creator's systems. Pushed to its private mirror once its changes are audited (`PUSH_ROUTING.md` at the brain root; the digest skill's "Committing").

- `bundles/`: our cards as draft bundles for his math store (A). The store, `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/population/brain.sqlite3`, is built from his export plus a replay of these bundles; it is never the source of truth.
- `records/`: what does not go to A (B): working lessons and decisions, as framework memory records.
- `library/`: the book library's metadata, `books.tsv` and `sources.tsv` (see `library/README.md`). The page index, `ocr/` and the PDFs are never tracked; until the cut-over they stay in `~/Brain/masters_brain/library/`.
- `tools/`: `library.py`, the library as a standalone tool (add, list, search, pages, set, ocr, remove, export-meta); `library_sources.py`, which writes `library/sources.tsv`; `test_library.py`.
- `hooks/`: our Mac compaction hook and the script that swaps it in after each install of his framework.
- `env.sh`: the environment that points his tools at our checkout; `bin/his`: runs one of his tools with a scratch HOME until the cut-over.
- `inbox/` (ignored): the integrator's staging folder, `<contributor>/bundle_*.json` plus `BUNDLE_SPEC.md`, a copy of the tracked `BUNDLE_SPEC.md` (itself a copy of `docs/adding-cards.md` in our checkout); copy it again if the inbox is remade.

`~/Brain/math-brain-public` is the creator's repository as he publishes it: pulled and checked, never written to. The store is built in `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}`, the checkout this folder sits in (it was `~/Brain/math-brain-ours`, a clone of that repository, until 2026-11-24).
