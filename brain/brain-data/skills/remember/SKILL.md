---
name: remember
description: Save what research produced into the brain - a result, derivation, theorem, method, observation, failed attempt, mistake or open question becomes a card in the math store (a draft bundle, landed at once through the landing tool, Claude's entries marked unaudited); a correction, preference, process lesson or project state becomes a memory (brain.py remember). Use when the user says "remember", "save this", "file this" or runs /remember, or after a piece of work produced something durable and the user agreed to save it.
---

# /remember: from research to cards

Cards (the math store) hold **what is known**; memories (`brain.py remember`) hold **how the work goes**. This skill
writes cards the way /digest does, through the same writer and launcher, with no book behind them. Its rules for the
draft, the links, the landing and a correction are /digest's (`~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/skills/digest/SKILL.md`): read its
sections "The draft", "Names, namespaces, and links" and "Landing" before the first card of a session.

## 1. Sort what came out

| what | where |
|---|---|
| a result or observation with its numbers, a derivation, a theorem or lemma we proved, a method, a model, a definition the work fixed, a failed attempt and why, a physics or maths mistake and how to catch it, an open question, a web finding worth keeping | a card (this skill) |
| the maker's correction or preference, a process lesson, project state that changes week to week, a pointer to a resource | a memory: `python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/brain.py remember <slug> --type <feedback|project|reference|user> --desc "..."` |
| code, data, TeX, figures | the project's repository, committed and pushed; the card points to them by path and commit |

A memory cites a card by its logical id (`math:masters.<project>:<id>`) and never restates it. One remember can
write both: the card for the finding, the memory for the lesson about how it was found.

## 2. Search first

`python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/math_recall.py "<name>" --or "<another name>" --or "<the symbol>" --list` with the
names a card would use. If the store holds the claim already:
- the same claim, nothing new: write nothing, and say which card holds it;
- new evidence or a sharper statement of our own entry: a correction (/digest, "Corrections"): the same id,
  `supersedes: true`;
- a card of the creator's or a book's that our work contradicts: a new entry of ours that links to it (`contradicts`,
  `refutes` or `related`).

## 3. Write the drafts

Folder: `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/inbox/remember-drafts/<project>-<date>-<topic>/` (`mkdir -p`), one `<id>.md` per card,
in /digest's draft form. For research:

- `project:` the project or course id, the namespace the card lands in (`math:masters.<project>:<id>`). The ids are
  the `id` fields of `~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/hooks/project_wake/projects.json` (the session's start line names the one
  for this folder); a card that belongs to no project takes `masters-thesis`.
- `origin:` `claude` for what Claude found (a derivation, computation, proof, synthesis), status `provisional` (or
  `open`, `refuted`): it lands at once, marked unaudited, as the creator's cards land unverified (step 6 says how a check
  afterwards is recorded). `mine` only when the maker said in this session that the entry is theirs; it lands without
  the mark, at the status the evidence warrants. `web` for a page read during work:
  `source:` holds the URL and the date read, status `literature` at most.
- `kind:` result, observation, derivation, theorem, lemma, definition, method, model, concept, equation, attempt,
  mistake or question (an attempt, a mistake and a refuted entry also need `label:`, as /digest says). A theorem or
  lemma lands as one only with a `## Proof` of 20 characters or more.
- The statement self-contained and in your own words, every formula between `$...$` (/digest, "Rules every entry
  keeps"); a `claim:` or `name:` holding LaTeX is written without quotes (a quoted one loses its backslashes). When nothing in the store is about the subject, write a `concept` card for it as a hub and link to it.
- `## Evidence` with exact pointers: the repository, commit, script, data path, run id, and the numbers with their
  errors and parameters. Never invent one; write "unverified" when unsure. A derivation writes its steps out.
- `## Links`: at least one, to a card in the store or a draft of this batch, with the note saying what connects them.
  Add `contradicts`, `fails_under` and `distinct_from` wherever they apply: they are what stops the next session from
  repeating a mistake.
  `contradicts` lands as `refutes`, from this card to the one it contradicts. `fails_under` and `distinct_from` have no
  bundle kind: the build stages them in `inbox/link-round-staged.jsonl` (fails_under turned round, so the claim fails
  under the condition your mistake card states) for a link round to write, rather than landing them as a plain
  association, which would drop the sign.

## 4. Build

```
python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/tools/remember_bundle.py --drafts <folder> --project <project> --unit <topic> --date <today>
```

`--unit` is a short kebab topic (`dp-crossover`); a file name, once used, is spent, so a rebuild takes a new unit
(`dp-crossover-b`). It refuses a source, book or paper entry (those go through /digest) and a draft whose `project:`
differs from `--project`. It writes `bundle_<date>-research-<project>-<unit>.json`.
Claude's entries go in the same file, marked unaudited. It is /digest's writer (`digest_bundle.py`) with no book;
`check`, `landed` and `lookup` below are `digest_bundle.py`'s own commands
(`python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/tools/digest_bundle.py <command>`).

## 5. Land

`python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/local/runtime/dreaming/math_transport_land.py ingest <the bundle file> --agent <your mesh id> --push`, with the inbox, `bundles/`, the drafter's ledger,
the store and `git:<brain-data>` claimed on the mesh first. It checks the file, holds the memory transport for the run, ingests it
alone, appends `landed.jsonl`, commits by path, scans for secrets and pushes; read what it prints (/digest's "Landing"
says what each line means). A stop prints `STOPPED: <stage>: <why>`: fix the cause and run it again. Then check that
the cards are findable: `math_recall.py --id <node id>` (the tool prints the ids). Delete the drafts folder once its
bundle has landed (only that folder).

## 6. Checking Claude's entries afterwards

Claude's entries land marked unaudited, the way the creator's land unverified (the owner's ruling of 10 Dec 2026). A check
afterwards is optional, done by an agent that did not write the entry, on the landed card: it reruns the script,
rechecks the steps and compares the numbers with the data (scripts in `~/research/masters_projects/checks/audits/<id>/`,
committed there, local only). Then, as /digest step 11 says: a sound read is recorded with `record_review.py
--verdict sound` and a line in `reads.log`; an error becomes a correction (the same id, `supersedes: true`); a false
entry becomes a refuted revision. Never ask the maker to review a card.

## 7. Report

In a few lines: the cards that landed (name and logical id), any that a check found wrong and how they were corrected,
and any memory written.
