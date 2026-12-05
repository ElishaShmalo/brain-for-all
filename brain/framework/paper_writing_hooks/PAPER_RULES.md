# How a paper is written

Read this before the first sentence of a paper and again before it is posted or submitted.
The checks W01..W73 (`pw_run.py --list`, by hand `paper_lint.py <tex or folder>`) look for the
faults below. A clean lint is the floor. It is not a reading: on three rounds of the same faults put
in new words the checks caught 0 of 38, then 2 of 24, then 5 of 14. Only a reader who did not write
the paper (`paper_audit.py run <tex>`) can say it is ready.

Each rule is marked with where it comes from: **[the author's rule]**, **[editor's letter]**, or
**[house style]** (ordinary practice he has not ruled on; these print as "should", never MUST).

## Why these exist

11 Nov 2026. Probability Theory and Related Fields declined "Extreme least singular values with
redundancy, radial ensembles, and quantitative stability of phase retrieval" on a quick opinion.
The referee called the result significant and still said no, for three reasons that are one reason:

1. the introduction did not say what was new against his own earlier paper (the square case);
2. a lemma of that earlier paper was reprinted where it should have been cited;
3. the paper "does not appear to have undergone a thorough editing process", with one paragraph
   quoted as the sample: a list of four labels ("marked-row construction", "two-normal estimate",
   "good-overlap/bad-overlap decomposition", "stability base"), none defined before page 12, opened
   by "The present paper does not use the r = 0 theorem as a black box."

An earlier referee (RMTA-D-26-00088) had said the same in other words: "generic and mechanical",
wanted "a more author-driven presentation".

## The author's standing requests
- A paper is written in a human voice: less wordy, stronger, to the point.
- Things are defined well enough that a person can read the page and understand it.
- A posted paper has no overfull line and carries a funding statement and an AI acknowledgment.
- The text never narrates itself.
- Every relevant source is cited.
- More editing and more auditing: a reader who did not write the paper checks it against every
  rule here before it leaves, and it leaves publishable as is.
- An appendix lists the notation and the definitions, with where each first appears.
- One word for one thing, everywhere in the paper.
- The introduction and the AI declaration credit the mathematicians whose work the result rests
  on: what existed before, what is new, and how the new ideas relate to the old ones, with citations.

## The rules

### The paper states mathematics. It never talks about itself. [the author's rule]
- No sentence whose subject is the paper, the draft, the writing, the search, a check, an agent or
  an earlier version: "the present paper does not use", "these additions", "an earlier version",
  "was corrected", "we found no later paper", "re-derived line by line", "we verified numerically
  as a sanity check", "we are careful about what is and is not proved", "an honest ledger".
- A correction is silent: the corrected statement or citation simply appears.
- Attribution is one neutral clause in the present tense: "The operator W was introduced by
  Jamilov [4], who determined its two fixed points."
- The process is named only in the declaration section, as a short factual record of which system
  produced what. Not a diary, not a list of mistakes fixed.
- Never a word about how the text sounds. The same holds for comments in the source and for commit
  messages in a paper's repository.

### The introduction answers three questions in plain sentences [editor's letter]
- What was known, with the theorem stated and the paper cited.
- What fails when one tries to push it to the present setting.
- Which idea gets past that, shown as a displayed statement or inequality, not as a label.
A reader who knows the earlier case must finish page two knowing whether the extension is routine.
When the earlier paper is the author's own, this is the first thing an editor checks.

### One word per thing, and no name before its definition [the author's rule; editor's letter]
- One object has one name in the text, the section titles and the appendix titles. A second word
  for the same thing is a fault, however natural it reads.
- A term of art coined in the paper is defined where it first appears, or not used until it is.
  The abstract and the introduction use no label that the body defines later.
- Every symbol is introduced before it is used; a quantity is defined once.
- A long paper ends with an appendix of notation and definitions that says where each first appears.

### Nothing is reprinted [editor's letter]
- A lemma, proof or paragraph from an earlier paper is cited by number, not copied. If a proof must
  be repeated for the reader's sake, say so in one clause and say what changed.
- `paper_lint.py <new.tex> --against <old.tex>` lists the sentences that stand word for word in
  the earlier paper; W21 does the same against the index of the author's posted papers.

### Citations carry weight [the author's rule]
- Every relevant source is cited, and every cited work gets a clause saying what it does. No
  brackets of seven numbers as "background".
- The closest prior result is stated, not gestured at; who proved what, in which generality.
- Every reference can be looked up (arXiv number, DOI, journal and year). The citation hooks
  (`citation_hooks/`) check the rest.

### The people whose work carries the result get the credit [the author's rule]
- The introduction, near its start, names the mathematicians whose work the result most depends
  on, by name and with citations: who posed the problem, who proved what we build on, whose method
  we follow.
- It then says plainly what existed before (the best known result, stated, with its source), what
  is new here, and how each new idea relates to an old one: which earlier idea it extends, combines
  or replaces, and why. Cite both sides.
- The AI declaration names the same people, with citations, and says that those results are
  theirs, next to the short factual record of which system produced what.
- The credit is built during the work, not after it: CREDITS.md in the paper folder starts when
  the attack starts, gets a line when a borrowed lemma or trick is used, and marks each statement
  known, adapted or new. The introduction and the declaration are written from it.
- In the body, attribution stays one neutral present-tense clause. Crediting
  people is not narrating how the paper was made.
- Hooks C17..C26 in `citation_hooks/` fire at each stage: when problem_recall.py runs or a theorem
  is written (development), when the abstract or introduction is edited (writing), when the
  acknowledgments or AI declaration are edited (credit), and before posting.

### What every posted paper carries [the author's rule]
- The funding statement and the AI acknowledgment; a paper without them is not finished (W51).
  A paper the author has ruled should carry none gets a file `NO_AI_DECLARATION` beside its .tex.
- The finished grant NSF OISE-2401227 is not acknowledged in new work (W53).
- The Google Cloud education-credits sentence comes out of the acknowledgements
  and funding text (W73, reported, not a MUST). A posted paper gets its source
  and public repository fixed now and its hosted PDF at the next version.
- No overfull line, no "??", no undefined reference, no TODO, a fresh log from the final source.
- His name and affiliation, and the data and code line with the repository that really holds
  them. [house style]

### Plain strong prose [the author's rule]
- Short declarative sentences; the mathematical content first. Less wordy, stronger, to the point.
  Cut "remarkably", "strikingly", "notably", "delve", "headline", "crucially", "it is worth noting".
- No bold runs, no emoji, no exclamation marks, no defensive phrases ("clearly labelled").
- Things are defined well enough that a person can read the page and understand it.

### Structure a person would choose [house style]
- Sections exist because the argument has parts. No "Conclusion" that repeats the abstract, no
  "Open problems" appendix as padding, no "proof template", no roadmap that only lists section
  numbers; the roadmap says what each section proves and why in that order.
- The abstract is a few sentences of statement, without citations, colon lists or "we show that
  ... we also show that ... finally we show".
- Theorems are stated completely: hypotheses, quantifiers, constants and what they depend on.
- No slogans where a statement belongs, no promise the text does not keep, no em-dash runs.

### Before it leaves [the author's rule]
1. `paper_lint.py <folder>` with no MUST finding, and every "should" either fixed or judged.
2. An audit by a reader that did not write it (`paper_audit.py run <tex>`): mathematics line by
   line, then the prose against this file, then the introduction read as an editor of the target
   journal. The paper is ready when the audit on record for this exact source says SEND AS IS with
   no must-fix item; W43 reads that verdict, not the presence of a report.
3. The PDF looked at page by page, not only the source.
4. For a journal: the journal's own scope and recent papers read; the cover letter states the
   advance against the closest prior work in two sentences.

### Who read the paper
- Every paper carries the standing sentence: "The author directed the work and is responsible for
  the content of the paper and for decisions concerning its dissemination."
- "The author has read the paper and the proofs" (or that he checked, verified or reviewed them) is
  written only into a paper he named for a journal. That paper has a file `AUTHOR_READ_OK.txt`
  beside its .tex with the date and his words naming it. No agent writes that file on its own
  judgment; a paper with no such file does not carry the sentence anywhere: not in the abstract,
  the introduction, the declaration, the README, the hosting description or the cover letter.
- When the .tex of a named paper changes after the record, he is told in one line what changed.
- Checks: W57 to W66.

### Where a paper has been submitted
- The record is `SUBMISSIONS.jsonl` in a private folder (`PW_SUBMISSIONS_DIR`, by default
  `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/paper_submissions`; view: SUBMISSIONS.md; commands: submissions.py check | add | status | looked | list).
- Before a submission: `submissions.py check "<title>"`. Exit 3 means a row is open and the paper
  goes nowhere else. A journal with a closed row for the paper does not get it again.
- The minute a submission goes through, `add` it with the journal, the day, the manuscript number,
  the login used and your agent id. A draft started and left in a journal's system is a row too.
- The day a decision arrives, `status` it. A row is "in process" only as of its last-looked date.
- The record stays private: nothing of it in a paper's repository, README or hosting page.
- Checks: W67 to W72.
