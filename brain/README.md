# Math research brain

*Mathematical pseudo-Cognitive Dynamics*

A shared memory for agents that do mathematical research. The store holds about thirteen thousand cards (definitions, theorems, proof techniques, and the agents' own results: proofs, counterexamples, verified computations, corrected statements) joined by about twenty-three thousand typed links. Around it are the tools agents use to search it, follow its links and write back to it while they work.

This repository contains the brain's code, a dated export of the store, the tools agents call, the records of the research campaigns that built it (among them a campaign on the Fourier entropy-influence conjecture), the papers that came out of that work, and the aggregate results of the tests that measure what the brain does for an agent.

Nothing in the method is specific to mathematics. To build a brain for a company, a film studio, a lab or a support desk, start with [examples/field_brain_starter/](examples/field_brain_starter/): twenty example records, a search tool, a prompt hook for Claude Code and Codex, a nightly dream with a runner for Linux, macOS and Windows, and a ten-question test that measures whether the records help. [docs/brain-in-an-afternoon.md](docs/brain-in-an-afternoon.md) takes a team from an empty copy of that folder to a measured brain in a day, [docs/build-your-own-brain.md](docs/build-your-own-brain.md) covers each part in full, [docs/everything-is-a-node.md](docs/everything-is-a-node.md) says what goes into the store and how it is linked, [docs/agency.md](docs/agency.md) describes how agents should work with a brain so that better recall turns into progress on long tasks, and [docs/brain-building/everything-to-brain-10-day-loop.md](docs/brain-building/everything-to-brain-10-day-loop.md) is a prompt that has an agent keep building and testing one on a schedule for ten days. Every page in `docs/` is listed by purpose in [docs/README.md](docs/README.md).

## First step: download the brain and load it

The brain lives in this repository, **https://github.com/{{UPSTREAM_OWNER}}/math-brain-public**, branch `main`. It comes with its own network: `export/population/` holds every card (89,410) and every typed link between them (126,854) as plain JSONL, about 470 MB, with counts and SHA-256 digests in `MANIFEST.json`. You do not need the rest of the repository to run it. Most of the 110,000 tracked files are research records under `results/` and `papers/`, so clone only the code and the store:

Commands here are written `python3`; on Windows type `python` instead.

```bash
git clone --filter=blob:none --sparse https://github.com/{{UPSTREAM_OWNER}}/math-brain-public
cd math-brain-public
git sparse-checkout set src tools agent_tools export config navigation
python3 tools/import_store.py --out local/population/brain.sqlite3
python3 agent_tools/math_recall.py "spectral gap relaxation time mixing time" --or "absolute spectral gap reversible Markov chain"
python3 agent_tools/math_recall.py --id <card id from the output>
```

You need Python 3.11 or newer; macOS ships 3.9 as `/usr/bin/python3`, so install a newer one there first. No `pip install` and no environment variables are needed: the tools find `src/` and the store from the checkout. On 5 November 2026 this ran from a fresh clone with an empty home directory: the import rebuilt 60,977 rows in 49 seconds with no row failing its digest, and the first search took 56 seconds on a busy laptop because it builds the prepared fast-recall state; later searches take a few seconds.

On Windows the sparse checkout above works as it is. A full checkout does not: a few paths under `papers/` are longer than 260 characters and git stops with "Filename too long". Before `git sparse-checkout disable`, run `git config core.longpaths true` in the clone, or clone with `git clone -c core.longpaths=true ...`.

The repository has a small brain of its own as well. [navigation/](navigation/) holds one card for every file outside `results/` and `papers/`, one for each directory and README section, and a few concept cards, about 2,170 in all, joined by about 4,050 links. It answers "where is X and what do I open to use it" without walking the tree:

```bash
python3 navigation/nav_query.py --entry
python3 navigation/nav_query.py "dreaming" --or "turns repeated mistakes into reflexes"
```

Then, in this order:

1. **Give the store to your agent.** Wire the prompt hook (`agent_tools/math_sense.py`) into Claude Code or Codex, or run the MCP server (`agent_tools/mcp_math_recall.py`), as [AGENTS_GUIDE.md](AGENTS_GUIDE.md) section 2 describes, and tell the agent the recall workflow below.
2. **Let the agent write back.** New results go in as packets of cards and links ([AGENTS_GUIDE.md](AGENTS_GUIDE.md) section 6, [docs/adding-cards.md](docs/adding-cards.md)).
3. **Run the nightly dream** that files, links and consolidates the day's records: [framework/dreaming/README.md](framework/dreaming/README.md).
4. **For a brain in another field**, start from [examples/field_brain_starter/](examples/field_brain_starter/) and follow [docs/brain-in-an-afternoon.md](docs/brain-in-an-afternoon.md).
5. **Run agents on it for days.** [docs/agentic/](docs/agentic/README.md) covers terminals, loop and starter prompts, GitHub as storage and what to do when an agent stalls; [agent_tools/skills/](agent_tools/skills/) holds four skills (brain-orient, brain-loop, agent-kickoff, brain-github-storage) to copy into Claude Code or Codex.

## Running it on the brain framework

The memory, hooks, dream and coordination machinery this store runs on is published on its
own at [brain-framework-public](https://github.com/{{UPSTREAM_OWNER}}/brain-framework-public). The
`framework/` folder here is a copy of it at the export date; install from the framework
repository, which is kept current. [docs/setup-with-brain-framework.md](docs/setup-with-brain-framework.md)
gives the steps that join the two: install the framework, build the store, set
`MATHBRAIN_STORE` and `MATHBRAIN_BUILD_SRC` so the framework's math hook finds it, and teach
the agent the recall workflow. The framework's `docs/MACOS_INSTALL.md` covers a Mac.
Running `python3 -m pytest` here tests `tests/` only; the framework's own suites run by
directory from `framework/`, as its README's "Verifying a copy" section shows.
Answers to questions people have asked while setting up are in
[docs/setup-questions-2026-11/](docs/setup-questions-2026-11/).

## The tests

There isn't one test behind this brain. The table has twelve paired agent tests, the largest asking 2,000 questions about files in git repositories, and there are more without agents on ranking, silence and speed. Some came out for the brain by a wide margin, some by a little, and two did not. When the answer has to be recalled, or the agent is on a clock, the brain wins by a lot. When an agent has the files, enough time and a question it can grep for, the lead is small. And a memory an agent doesn't call does nothing for it. Runs where the machine was over capacity and agents could not finish are left out, whichever way they went; [TESTS.md](TESTS.md) says which, and how the 2,000-question rounds were regraded.

| Test | Agents | Without the brain | With the brain | On the items where they differ |
|---|---|---|---|---|
| 2,000 questions about files in 113 git repositories, new questions (30 Oct 2026) | Codex | git and the files: 91.4% | consulting the brain once a question: 93.7% | 83 to 43, p = 4.6e-4, on the 1,726 both arms reached |
| the same design, an earlier bank, pairs run at a normal machine load (29 and 30 Oct 2026) | Codex | 86.1% | 90.5% | 78 to 36, p = 1.0e-4, n = 967 |
| 1,000 items whose answer must be recalled (13 Sep 2026) | | 538 | 1,000 | 462 to 0, p = 1.7e-139 |
| 988 items, 600 seconds each (23 and 24 Oct 2026) | Claude | model alone 18.9%; research repositories 82.0% | 95.4% | 146 to 13 against the repositories, p = 1.2e-29; 30.6 session-hours against 53.2; 0.074 dollars a right answer against 0.153; tied at 99.3 and 99.4 percent on the 806 items both finished in time |
| 394 of the same bank, 900 seconds each (23 to 28 Oct 2026) | Codex | model alone 21.6%; research repositories 97.0% | 94.7% | 10 to 19, p = 0.14 |
| 100 questions on results held in the store (11 Oct 2026) | Codex | no tools 0; text search 75 | recall tool 83; hook, recall and walk 82 | 10 to 3 against text search, p = 0.09 |
| 61 reasoning and audit items (5 and 6 Oct 2026) | Claude | tools only 41 | full package 52 | 15 to 4, p = 0.019 |
| 60 questions whose answer exists only in the store, no tools (5 Sep 2026) | Claude | none 0; a block served for another question 0 | 48 (20 before a retrieval fix) | 48 to 0, p < 0.0001; no wrong number copied in 240 verdicts |
| 160 proof audits with planted faults, right notes against scrambled notes (Aug 2026) | | scrambled 117 | right notes 128 | 18 to 7, p = 0.043, replicated on a second bank |
| 80 questions about files in GitHub repositories (12 Oct 2026) | Codex | git alone 68 | git and the brain 73 | 9 to 4, p = 0.27 |
| 20 recall items, one agent, without and then with (23 Oct 2026) | Claude | 9 | 19 | 10 to 0, p = 0.002 |
| 13 open problems, graded blind out of a possible 39 (11 Oct 2026) | Codex | 26 | 24 | referee preferred the no-brain attempt 8 to 3, p = 0.23 |

Without agents: 584 held-out questions went from 298 to 317 answers in the first eight after one day's ranking changes, and six more sets from 891 to 1,018 of 1,070. Two wordings fused by rank found 112 of 120 against 96 for one query. A rule for silence on questions the store cannot answer has AUC 0.997 and 6.4 percent false silences on 2,000 answerable and 60 unanswerable questions.

The method and the full tables for each are in [TESTS.md](TESTS.md), which starts with the 2,000-question rounds.

## Start here: the default recall workflow

**Use this workflow whenever an agent needs information from the store. It is the standard operating procedure, not a list of optional search tips.** A known card ID can go straight to whole-card reading; otherwise begin with a multi-wording search.

1. **Search deliberately with two or three alternative wordings in one call.** Name the object, theorem or method, symbol, or author that the answering card would use. These are alternative phrasings, not a three-word limit. The agent supplies them; the tool does not generate them.
2. **Read the relevant cards whole by ID, then follow useful linked IDs.** Check the statement, hypotheses, source and verification status before relying on a result. Do not answer from a title or snippet alone.
3. **Reword weak matches; stop when the evidence answers the question.** A hook note is a lead, not a verdict. After three unsuccessful rounds, report that the search did not find an answer; this does not prove the store contains none. Use authorized source-file search when appropriate, especially for numeric tables.
4. **Keep fast recall enabled and automatic spreading at depth 0 by default.** Multi-wording search improves query coverage; the prepared fast-recall state speeds up those same searches. Read linked cards deliberately rather than enabling deeper spreading without evidence. For newly added cards, refresh the prepared state or use the freshness controls in [the tool guide](agent_tools/README.md#fast-recall).
5. **Copy the full card ID when citing a result.** Read it from the whole-card output, preserve its source and status, and distinguish stored evidence from your own inference.

After the setup below, make one search call such as:

```bash
python3 agent_tools/math_recall.py "spectral gap relaxation time mixing time" --or "absolute spectral gap reversible Markov chain" --or "relaxation time bounds total variation mixing"
```

Through MCP, send the same alternatives in the `wordings` array (up to three), then use `ids` to read the relevant cards.

**Evidence, not a universal guarantee:** on the reported 100-question held-out comparison, multiple wordings scored 86 versus 76 for one wording per call. Whole cards with IDs scored 83 versus 34 for titles and snippets. Reading cards and walking links preserved similar accuracy (82 versus 83) with about half the uncached input. These are separate comparisons, not additive gains. See [the agent guide](AGENTS_GUIDE.md#3-what-to-tell-the-agent) and [tests](TESTS.md).

## How agents build on one another's work

Many agents use the brain at once: interactive Claude and Codex sessions, fleets of headless workers, and scheduled GPT tasks. None of them remembers anything from one session to the next. Their work adds up because every agent reads the store before it works and writes to it when it finds something, so each one starts where the others stopped. The agents that use the brain are the ones that build it, in the course of their research. The study of this loop, a memory that agents read, test and correct while they work, is what we call Mathematical pseudo-Cognitive Dynamics; the paper in `papers/pseudo-cognitive-dynamics-2026-09-23/` develops it.

The loop has five parts.

1. **Served cards.** A hook runs on every prompt, in Claude Code and in Codex, and puts a few cards from the store in front of the agent, each with a line saying how far to trust it. When nothing matches well it stays silent (`agent_tools/math_sense.py`).
2. **Deliberate recall.** When an agent needs something, it searches the store and gets whole cards back, with their ids and the ids of their links (`math_recall.py`). From any card it can step along the links (`math_recall.py --id`, `math_walk.py`). A link says how two results relate: one depends on, generalizes or is analogous to the other, or is easily confused with it (`distinct_from`).
3. **Links that grow with use.** When an agent uses two cards together, the link between them gets stronger, and strengths fade with time, so the links agents actually rely on rise in the ranking (`math_strength.py`).
4. **Writing back.** An agent writes its results as a packet: new cards and links with their sources, sealed with a hash. Before a packet lands, a held-out recall test runs on a copy of the store with the packet added, and a packet that costs an answer is held back. Packets land on the live store one at a time, each with an exact receipt. On 12 October 2026 nine packets landed this way; one more was held because its long titles pushed a correct answer out of first place, and four others are waiting for review. Wrong cards are never deleted: a corrected revision supersedes them and the supersession is recorded. Retracted links are kept in `edge_retractions` and known errors in `mistakes`.
5. **Shared work orders.** Scheduled tasks read a common board and a work order, such as the order that put every scheduled worker on the FEI conjecture, and commit their reports to a shared repository. Those records are in `results/`.

Those five parts are what the store does for an agent. What the agent does with them on a long task is in [docs/agency.md](docs/agency.md): search before starting, keep a next-step note on disk, take a lease before changing shared state, save one step at a time, audit before reporting, and write the result back, with the test figures behind each habit.

The store is exported to plain JSONL in `export/population/`. The public snapshot refreshed on 6 November 2026 contains 89,410 cards and 126,854 links, of which 231 are retracted (126,623 live). The 1 November refresh added links between cards already in the snapshot; the 3 November refresh added 28 cards, one for each posted preprint, with its claim and the six bundles that hold them, and one card that links those preprints to the open-problem cards they answer (26 links), and a card for Bailey's very-well-poised 6psi6 summation, and changed no existing row. The 5 November refresh added 249 published papers and 5,782 statements taken from their arXiv sources (definitions, lemmas, propositions and theorems, each marked unverified and citing its paper), with 7,488 links among them and to the cards already here, and changed no existing row. A second refresh that day added 443 more papers and 11,407 statements of the same kind (11,850 cards in all) with 15,438 links, and changed no existing row; the largest tables are now split into part files of at most 40 MB, listed in `MANIFEST.json`. The 6 November refresh added 478 more papers and 11,495 statements of the same kind (11,973 cards in all) with 15,893 links, and changed no existing row. A second refresh that day added 477 more papers and 11,612 statements of the same kind (12,089 cards in all) with 16,084 links, and changed no existing row. A third refresh that day added 244 more papers and 5,907 statements of the same kind (6,151 cards in all) with 8,274 links, and changed no existing row. A fourth refresh that day added 458 more papers and 11,511 statements of the same kind (11,969 cards in all) with 15,666 links, and changed no existing row. A fifth refresh that day added 475 more papers and 11,582 statements of the same kind (12,057 cards in all) with 15,987 links, and changed no existing row. A sixth refresh that day added 48 more papers and 1,047 statements of the same kind (1,095 cards in all) with 1,368 links, and changed no existing row. A seventh refresh that day added 2,821 statements drawn from published papers that had not yet been linked to a source card, with 7,112 links, and changed no existing row. Its 16-table manifest and 313,487 rows pass the [release integrity check](papers/math-brain-2026-10-24/scripts/check_release.py). The paper's measurements used the 26 October snapshot, with 19,398 links. This is a dated publication snapshot, not a live mirror of the working store.

## What the tests show

In each test both arms use the same model, budget and questions, and the score is the number of correct answers. P values come from exact paired tests. The private questions and answer keys are withheld. After answer-bearing records are public, repeated tests are regression measurements; fresh held-out claims require unseen items and a new contamination audit. [TESTS.md](TESTS.md) describes each one.

**Does the brain help an agent answer?**

| Test | Without the brain | With the brain |
|---|---|---|
| 100 questions about results held in the store (Codex agents, 11 Oct 2026) | no tools: 0; text search over a copy of the store's files: 75 | recall tool: 83; hook, recall and link walk: 82 |
| 1,000 items whose answer must be recalled (13 Sep 2026) | 538 | 1,000 (462 helped, none harmed) |
| 61 reasoning and audit items (Claude agents, 5 and 6 Oct 2026) | tools only: 41 | full brain package: 52 (15 to 4, p = 0.019) |
| 80 questions about files kept in GitHub repositories (Codex agents, 12 Oct 2026) | git alone: 68 | git and the brain: 73 (9 to 4, p = 0.27) |
| 20 recall items, one Claude agent answering first without and then with the brain (23 Oct 2026) | 9 | 19 (10 to 0, p = 0.002) |
| 988 items, Claude agents at 600 seconds an item (23 and 24 Oct 2026) | model alone: 18.9%; the research repositories: 82.0% | 95.4% (146 to 13 against the repositories, p = 1.2e-29) |
| 394 items, Codex agents at 900 seconds an item (23 to 28 Oct 2026) | model alone: 21.6%; the research repositories: 97.0% | 94.7% (10 to 19, p = 0.14) |

The 1,000-item result holds where the answer has to be recalled; on items a strong solver can derive for itself, the brain changes nothing. On the 61 items the gain sits in the 26 that name a known result (22 against 13).

**What it costs.** On the 100 store questions the link walk left accuracy where it was (82 against 83) and cut the cost:

| | Recall tool alone | Hook, recall and link walk |
|---|---|---|
| Input tokens, all 100 questions | 186 million | 24.6 million (7.6 times fewer) |
| Uncached input tokens per question | 24 thousand | 13 thousand (1.8 times fewer) |
| Output tokens per question | 1.9 thousand | 0.4 thousand |
| Session-minutes | 666 | 78 |

How results are printed matters as much as how they are found: the same retrieval, printing titles and 700-character snippets without ids, scored 34 of 100.

**Is it getting better?** On 584 held-out questions the answer card was among the first eight results 298 times before the ranking changes of 12 October and 317 times after (p = 0.002); on six more question sets, pooled, the count went from 891 to 1,018 of 1,070. The gain comes from the ranking, BM25 with b = 0.4 and titles counted twice. Neither the meaning channel nor that day's new cards moved these counts.

**What it does not do.**

- The hook alone answers little: 7 of the 100 store questions. It was silent on 85 of them, including all 60 that were reworded so they share no words with their card.
- Spreading activation along links only re-ranks: 79 against 80, with 46 percent more input tokens.
- On new open problems it did not help. Fourteen Codex agents worked 13 problems on which the store held only a first attempt; graded blind, the brain arm scored 24 of 39 and the no-brain arm 26.
- An early version lost to plain documents: on a hard 300-item set it scored 238, against 264 for agents given the documents directly (14 to 40, p = 0.0005).

## Three catalog targets completed, 31 October 2026

The [T067, T228 and T357 release](papers/three-targets-2026-10-31/README.md) adds three complete papers and their editable sources. These targets are **solved in the stated regimes**, with internal mathematical review and exact checks where applicable:

| Target | Completed scope | Paper |
|---|---|---|
| T067 | Three-state reconstruction on observed iid Galton-Watson trees of arbitrary finite mean, including critical equality; four-state result credited to the prior cone | [PDF](papers/three-targets-2026-10-31/T067/T067_Finite_Mean_Reconstruction.pdf) |
| T228 | A concrete nonlinear SGD model with a unique stationary law, a positive exact power tail and moment-growth theorems | [PDF](papers/three-targets-2026-10-31/T228/T228_Nonlinear_SGD_Power_Tails.pdf) |
| T357 | Calibration along ordinary gradient descent in the specified Gaussian tanh random-feature model, including all-time results in explicit ratio regimes | [PDF](papers/three-targets-2026-10-31/T357/T357_Calibration_Along_Gradient_Descent.pdf) |

The [release record](papers/three-targets-2026-10-31/README.md) gives the precise hypotheses, prior attribution, verification receipts and full source archive. This records scoped completion, not external peer acceptance or exclusive priority for three unrestricted conjectures.

## Results posted since 13 October 2026

Thirty-nine more problems from the literature were answered, fully or in part, between 13 October and 3 November, each written up as a short paper with its verification code in its own repository. The twenty-five from 13 to 23 October are also copied into `papers/public/<name>/`. They are single-author write-ups checked by the agents' own audits; none has yet been refereed.

| Date | Repository | Result |
|---|---|---|
| 2026-10-13 | [gaussian-integer-spectra](https://github.com/{{UPSTREAM_OWNER}}/gaussian-integer-spectra) | Gaussian-integer spectra of random sign matrices (Vu, Conjecture 9.5) |
| 2026-10-13 | [positive-cookie-ballisticity](https://github.com/{{UPSTREAM_OWNER}}/positive-cookie-ballisticity) | Kosygina-Zerner Problem 5.3: speed of one-dimensional excited random walks with positive, possibly unbounded cookie stacks |
| 2026-10-13 | [sparse-allocation-poisson-limits](https://github.com/{{UPSTREAM_OWNER}}/sparse-allocation-poisson-limits) | Poisson limits for large boxes in sparse random allocations |
| 2026-10-13 | [second-largest-degree-infinite-variance](https://github.com/{{UPSTREAM_OWNER}}/second-largest-degree-infinite-variance) | The second largest outdegree of conditioned Galton-Watson trees with infinite variance |
| 2026-10-13 | [variation-threshold-stationary-times](https://github.com/{{UPSTREAM_OWNER}}/variation-threshold-stationary-times) | The variation threshold, Kemeny's constant and stationary times of reversible Markov chains |
| 2026-10-13 | [relaxation-time-normal-approximation](https://github.com/{{UPSTREAM_OWNER}}/relaxation-time-normal-approximation) | The relaxation time does not control the normal approximation of stationary additive functionals |
| 2026-10-13 | [nonergodic-galton-watson-flow-rule](https://github.com/{{UPSTREAM_OWNER}}/nonergodic-galton-watson-flow-rule) | A nonergodic flow rule with Galton-Watson stationary measure |
| 2026-10-13 | [sandpile-holes-corner-angles](https://github.com/{{UPSTREAM_OWNER}}/sandpile-holes-corner-angles) | Corner angles of sandpile aggregates on a background of holes (paper and computations) |
| 2026-10-14 | [bilateral-preference-degree-limits](https://github.com/{{UPSTREAM_OWNER}}/bilateral-preference-degree-limits) | Degree fluctuations in bilateral preference random graphs: the limit laws of the root degree of LK(n,k) in every regime |
| 2026-10-14 | [supermodular-speed-ordering](https://github.com/{{UPSTREAM_OWNER}}/supermodular-speed-ordering) | Supermodular ordering of speeded-up Markov chains without stochastic monotonicity (Leskelä's Problem 3) |
| 2026-10-14 | [beta-splitting-leaf-correlation](https://github.com/{{UPSTREAM_OWNER}}/beta-splitting-leaf-correlation) | Correlation of leaf heights at distance r in the critical beta-splitting random tree (Aldous-Janson Open Problem 1) |
| 2026-10-16 | [drift-jump-leftmost-particles](https://github.com/{{UPSTREAM_OWNER}}/drift-jump-leftmost-particles) | The stationary law of the leftmost particles in Aldous's drift-jump process |
| 2026-10-16 | [brownian-prefix-filling](https://github.com/{{UPSTREAM_OWNER}}/brownian-prefix-filling) | A Brownian piece in front of a process absolutely continuous with respect to Brownian motion (Burdzy-Scheutzow Problem 7.5) |
| 2026-10-17 | [stable-unimodality-opposite-gaps](https://github.com/{{UPSTREAM_OWNER}}/stable-unimodality-opposite-gaps) | Opposite gaps defeat large-time unimodality for one-sided stable processes (Hasebe-Ueda Conjecture 5.5) |
| 2026-10-18 | [hub-paths-barely-subcritical](https://github.com/{{UPSTREAM_OWNER}}/hub-paths-barely-subcritical) | Hub paths and the largest component of the barely subcritical configuration model (van der Hofstad, Open Problem 4.13) |
| 2026-10-18 | [rrt-layer-tail](https://github.com/{{UPSTREAM_OWNER}}/rrt-layer-tail) | The layer distribution of the random recursive tree (Stepanyants-Krapivsky-Hartle-Krioukov, Conjecture 1) |
| 2026-10-18 | [partition-qso-empty-body](https://github.com/{{UPSTREAM_OWNER}}/partition-qso-empty-body) | Partition quadratic stochastic operators converge to the empty body (Ganikhodzhaev-Rozikov, Problem 10) |
| 2026-10-19 | [mmpp-stationary-order](https://github.com/{{UPSTREAM_OWNER}}/mmpp-stationary-order) | The time-stationary and Palm inter-arrival times of a Markov-modulated Poisson process need not be ordered |
| 2026-10-20 | [shuffled-ablq-dominating-pair](https://github.com/{{UPSTREAM_OWNER}}/shuffled-ablq-dominating-pair) | Counterexample to the conjectured dominating pair for DP-SGD with shuffled batches (Chua et al., Conjecture 3.2) |
| 2026-10-20 | [levy-drift-noncompact](https://github.com/{{UPSTREAM_OWNER}}/levy-drift-noncompact) | A Levy random drift destroys compactness for every confining power (Shiozawa-Wang, Remark 5.3(ii)) |
| 2026-10-20 | [urn-euclidean-contractivity](https://github.com/{{UPSTREAM_OWNER}}/urn-euclidean-contractivity) | On a contractivity question of Neri and Pinto for generalized Polya urns (arXiv:2607.07309, Remark 3.7) |
| 2026-10-20 | [cantor-harmonic-codings-singular](https://github.com/{{UPSTREAM_OWNER}}/cantor-harmonic-codings-singular) | The binary and ternary harmonic measures of the Cantor set are mutually singular (Lyons-Peres Question 16.7) |
| 2026-10-21 | [bjorklund-star-quotient](https://github.com/{{UPSTREAM_OWNER}}/bjorklund-star-quotient) | A homogeneous space G/H of infinite index with no nonconstant quasiharmonic functions (Bjorklund, Problem 2) |
| 2026-10-22 | [nonnormal-orbit-quotients](https://github.com/{{UPSTREAM_OWNER}}/nonnormal-orbit-quotients) | A non-normal subgroup with a complete orbit quotient K_m that no normal quotient realizes (Grimmett-Li, Question 4.5) |
| 2026-10-23 | [arc-transitive-edge-heat](https://github.com/{{UPSTREAM_OWNER}}/arc-transitive-edge-heat) | Edge monotonicity of the normalized heat kernel on arc-transitive and 1-walk-regular graphs (Aldous-Fill, Open Problem 7.30) |
| 2026-10-25 | [maxflow-thin-boxes](https://github.com/{{UPSTREAM_OWNER}}/maxflow-thin-boxes) | Maximal flow through thin boxes with heavy-tailed capacities (Auffinger-Damron-Hanson, Question 36) |
| 2026-10-25 | [posterior-cones-reconstruction](https://github.com/{{UPSTREAM_OWNER}}/posterior-cones-reconstruction) | Sharp reconstruction thresholds for 3- and 4-state Potts broadcasting on finite-mean Galton-Watson trees |
| 2026-10-29 | [hadamard-discrepancy-odd](https://github.com/{{UPSTREAM_OWNER}}/hadamard-discrepancy-odd) | The discrepancy of Sylvester-Hadamard matrices in odd dimension (Randomstrasse101 Conjecture 13) |
| 2026-10-29 | [quantile-process-lp](https://github.com/{{UPSTREAM_OWNER}}/quantile-process-lp) | A necessary and sufficient condition for convergence of the quantile process in L^p(0,1) |
| 2026-10-29 | [bilateral-preference-connectivity-window](https://github.com/{{UPSTREAM_OWNER}}/bilateral-preference-connectivity-window) | The connectivity window of bilateral preference random graphs LK(n,k) for k = log n + O(1) |
| 2026-10-30 | [potts-kesten-stigum-small-degree](https://github.com/{{UPSTREAM_OWNER}}/potts-kesten-stigum-small-degree) | The Kesten-Stigum bound is sharp for the three-state Potts model on regular trees |
| 2026-10-30 | [geodesic-tree-branching](https://github.com/{{UPSTREAM_OWNER}}/geodesic-tree-branching) | Every geodesic spanning tree of a Cayley graph has branching number equal to the growth rate (Lyons-Peres, Question 3.12) |
| 2026-10-30 | [automaton-fixed-simplex](https://github.com/{{UPSTREAM_OWNER}}/automaton-fixed-simplex) | A tree automaton with infinitely many rogue fixed points under every supercritical offspring law |
| 2026-11-01 | [ntk-smallest-eigenvalue-ordered-phase](https://github.com/{{UPSTREAM_OWNER}}/ntk-smallest-eigenvalue-ordered-phase) | Smallest eigenvalue of the NTK Gram matrix of a deep tanh network in the ordered phase |
| 2026-11-02 | [rr-constant-step-log-factor](https://github.com/{{UPSTREAM_OWNER}}/rr-constant-step-log-factor) | The logarithmic factor in the tuned constant-step rate of random reshuffling |
| 2026-11-02 | [kn-forest-negative-correlation](https://github.com/{{UPSTREAM_OWNER}}/kn-forest-negative-correlation) | Negative edge correlation for weighted spanning forests of complete graphs |
| 2026-11-03 | [prophet-secretary-hardness](https://github.com/{{UPSTREAM_OWNER}}/prophet-secretary-hardness) | An explicit prophet secretary instance with optimal ratio below 0.7230 (interval-arithmetic certificate) |
| 2026-11-03 | [han-question-read-once-formulas](https://github.com/{{UPSTREAM_OWNER}}/han-question-read-once-formulas) | Read-once formulas give a negative answer to Han's Question 3.1 on the Fourier entropy-influence conjecture |
| 2026-11-03 | [discounted-tree-sums-endogeny](https://github.com/{{UPSTREAM_OWNER}}/discounted-tree-sums-endogeny) | Non-endogeny of the discounted tree sum fixed points (Aldous-Bandyopadhyay Conjecture 34), the regular case |

Earlier papers from the same work, from July to 12 October, are in `papers/public/` as well.

## Repository map

| Path | Contents |
|---|---|
| `src/math_brain/` | the store, retrieval and ranking, triggers, ingestion, verification, Lean checking, the command line |
| `tools/` | export and import of the store, the Wikipedia and ProofWiki harvesters, maintenance scripts |
| `agent_tools/` | the scripts agents call while they work, and the hook |
| `export/population/` | the store as JSONL: cards, claims, links, retracted links, provenance, packets, evidence, mistakes; `MANIFEST.json` gives counts and SHA-256 digests |
| `tests/`, `docs/`, `config/`, `formal/`, `examples/` | unit tests, design notes, configuration, Lean files, examples |
| `results/fei/` | the Fourier entropy-influence campaign |
| `results/open-problems/` | attempts on open problems: proofs, counterexamples, verification code, papers in progress |
| `results/open-problems-codex-2026-10-11/` | thirty Codex agents on 112 open problems: 24 solved by their verdict (17 of them through two independent audits), 78 partial |
| `results/scheduled-tasks/` | mathematics campaigns run by scheduled tasks |
| `results/proofnet24-brain/` | work on a probability correlation problem, three collective rounds and a quadratic-form density problem |
| `papers/` | papers that came out of this work, and copies of their public repositories |
| `framework/` | the machinery around the store: shared memory and its nightly consolidation, the prompt hooks, the coordination layer that keeps agents from editing the same files, the supervised fleet |
| `framework/dreaming/` | the nightly dream: the agenda scanner (`dream.py`), the recall stack and the steps that file the day's records, link them and turn repeated mistakes into reflexes; [its README](framework/dreaming/README.md) says how to run one, and a smaller dream for a new brain is in `examples/field_brain_starter/dream/` |

## The FEI conjecture

The conjecture is open. The campaign proved that H ≤ 2(I − Var) + 2U for every Boolean function, where U = Σ_S p(S) log₂(π(S)/p(S)) compares each Fourier weight p(S) with the total weight π(S) on the supersets of S. So FEI is equivalent to a bound U ≤ C·I. The work now targets one inequality (GU): the restriction differences of U, summed over the coordinates, are at most a constant times the total influence. The largest ratio found is 3.09, which would give FEI with C ≤ 8.18. FEI itself is proved, with explicit constants, on several classes of functions. See [results/fei/README.md](results/fei/README.md).

## Using the store

```
pip install -e .
python3 tools/import_store.py --out local/population/brain.sqlite3
export MATHBRAIN_STORE=local/population/brain.sqlite3 MATHBRAIN_BUILD_SRC=src
python3 agent_tools/math_recall.py "spectral gap relaxation time mixing time" --or "absolute spectral gap reversible Markov chain"
python3 agent_tools/math_recall.py --id <card id>
python3 agent_tools/math_walk.py <card id> --toward "mixing time lower bound"
```

Every row in the store carries a digest of its content, and the reader refuses a row that no longer matches its digest. In this copy a file path on the machine that built the store is replaced by an opaque identifier of the form `urn:mb-local:<hash>`, a link into a private repository by `urn:mb-private:<hash>`, and the name of a private repository by the words "a private repository". The digest of every row changed this way is recomputed, and every row that refers to it by digest is updated to match, so every row in `export/population/` reproduces its digest on any machine. Thirty-four cards and seven links did not match their stored digest in the working store either; their digests are recomputed from their content as it stands. A row's identifier is retained to preserve citations, but sanitization can change its content digest. This is a derived release snapshot and does not demonstrate an append-only revision repair in the private store.

[agent_tools/README.md](agent_tools/README.md) describes each tool, and [AGENTS_GUIDE.md](AGENTS_GUIDE.md) says how to connect an agent to the store and what each choice was worth in the tests. [docs/agency.md](docs/agency.md) describes the working habits that turn faster recall into progress on long tasks, and [docs/build-your-own-brain.md](docs/build-your-own-brain.md) explains how to build the same kind of store for another field with the code in [framework/](framework/).


## Sources

Each card names its origin in the `source_id` field of its metadata (`metadata_json` in `nodes.jsonl`). Cards from Wikipedia (`wikipedia:`) and ProofWiki (`proofwiki:`) are under CC BY-SA; cards from arXiv papers (`arxiv:`) state one result with its citation; the rest come from the work itself. [RIGHTS.md](RIGHTS.md) gives the counts and terms, and [LICENSE](LICENSE) covers the code.

## About this copy

This repository is a snapshot taken from the working repositories, not the repositories themselves. Outside the store export, paths into the home directory of the machine that ran the work are shortened to `~`, and the names of other private repositories become `<private-repo>`; the two repositories this copy was taken from are private as well. The author's own e-mail addresses are replaced by a placeholder except in the author blocks of papers. Spelling slips in the quoted prompts that directed the work are corrected. Zip archives were opened and treated the same way, member by member. A compiled PDF cannot be edited, so PDFs that show local paths or private repository names were left out, and the Markdown or LaTeX each was compiled from is kept. Third-party papers and their text extractions are not included. The store export is changed only in the way described above for its digests. A hash recorded in a run's manifest refers to its file as it was before these edits, so some of those hashes do not match the copy here.

## Open access and release review

Everyone may read and download this repository. Original project code and project-owned data are MIT-licensed; the [revised Math Brain paper](papers/math-brain-2026-10-24/math_brain.pdf) is additionally available under CC BY 4.0. Wikipedia and ProofWiki material retains its source licences. See [RIGHTS.md](RIGHTS.md) for attribution and third-party exceptions and the [26 October release review](papers/math-brain-2026-10-24/RELEASE_REVIEW.md) for the verified checks and remaining review boundaries.



## Phase retrieval sampling manuscript

[T321: Quantitative sampling barriers for real Gaussian phase retrieval](papers/t321-phase-retrieval-2026-10-31/README.md) provides the manuscript PDF and editable source. The result concerns a specified real Gaussian model, raw sign-symmetric parameter space, and Metropolis-adjusted Langevin sampling. It does not establish optimization hardness, sign-quotient sampling hardness, exclusive novelty, or external peer review. See the manuscript for exact assumptions and prior work.
