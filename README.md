# brain-for-all

A version of the math-and-physics brain, and the framework around it, that anyone can set up quickly, without the weeks of careful setup ours took.

The aim, in three words:

- **Stable**: all the features and tools present and working, not a subset.
- **Universal**: easy to set up on a Mac and on Windows.
- **Light**: only the present store of cards, without the years of transcripts, logs, ledgers and scratch state that grew around ours.

## What is here

- [docs/how_the_brain_works.md](docs/how_the_brain_works.md) and [its PDF](docs/how_the_brain_works.pdf): a schematic of how the brain and framework are used on a research project. It covers how many sessions and agents work together without stepping on each other, and how long-running agent research stays straight over weeks. It is the map for what the package has to carry.

## What a working brain is made of

1. **The math store.** A SQLite database of cards (theorems, results, methods, derivations, mistakes, open questions), with recall tools. Cards are written only through bundles that a single launcher lands.
2. **Brain data.** The bundles that rebuild the store, the library of books and papers, the writers behind /digest and /remember, and a few hooks.
3. **The memory brain.** Memories about how the work goes, recall over them, reflexes learned from past mistakes, the task checklist, the compaction nodes and the nightly dream.
4. **The framework.** The hooks Claude Code runs at session start, on each prompt, around each tool call, at stop and around a compaction; the agent mesh; the skills.
5. **Project folders.** Each with its own git repository and a short CLAUDE.md that ties it to the brain.

## Open questions

- A clean user account on a real Mac and on a real Windows machine, installed with Claude walking through it. CI covers the half of the install test that needs no Claude (docs/TEST_PLAN.md).

## Settled so far

- What the store ships: cards digested from textbooks, and from papers that were peer reviewed (a journal or a proceedings); preprints and our own cards stay out. `store/peer_review.json` records each paper's status and `store/README.md` how the export applies it.
- The memory brain ships empty. Its machinery (recall, reflexes, the checklist, compaction nodes, the dream) installs; memories, prompts, transcripts and ledgers never enter the package (docs/INVENTORY.md, section 5).
- Mac and Windows: every feature has a switch for each system in `features.json`, and the install test runs on both on every change to the installer, the kits, the brain or the feature list.
- The card export is a release file of this repository (`cards-v1`, `bfa-cards-v1.tar.gz`), not a commit, so card
  text stays out of the history; a new export is a new tag. `brain.py cards install bfa-cards-v1.tar.gz` builds the
  store from it, and CI installs it on both systems.
- The installer installs no Python module. Two are optional: psutil, which the Lean and fleet supervisor kits need,
  is named by `brain.py doctor` and by those kits' setup when it is missing; PyMuPDF (`pip install pymupdf`), which
  the paper-writing hooks use to read a paper's compiled PDF, is named by `brain.py doctor`, and the hooks say when
  they could not read a PDF without it.
- Paths come from one answers file; the installer expands them into every file it writes, with the separators of the system it runs on.

- The reflex audits (precision, heed and the mistake graph) read which reflexes are live from the reflex list itself. They ship with an empty pattern file and name no one; a new user's own reflexes fill them in.
- The hook that refuses `python -` with a heredoc protects against a hang that only happens on Windows (Git Bash). It runs by default only on Windows, Git Bash, MSYS or Cygwin. `PYDASH_GUARD=1` turns it on anywhere, and `PYDASH_GUARD=0` turns it off.
- Hooks and tools find their neighbours beside their own file or under `~`, never through a Windows-style literal path.

The brain's own record of this project is the memory `brain_for_all_2026_11_25`.
