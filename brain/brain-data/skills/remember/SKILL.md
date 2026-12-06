---
name: remember
description: Save what research produced into the brain - a result, derivation, theorem, method, observation, failed attempt, mistake or open question becomes a card in the math store (a draft bundle, audited when Claude wrote it, landed through the launcher); a correction, preference, process lesson or project state becomes a memory (brain.py remember). Use when the user says "remember", "save this", "file this" or runs /remember, or after a piece of work produced something durable and the user agreed to save it.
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
  `open`, `refuted`): it waits for an independent audit (step 5). `mine` only when the maker said in this session that
  the entry is theirs; it lands unaudited at the status the evidence warrants. `web` for a page read during work:
  `source:` holds the URL and the date read, status `literature` at most.
- `kind:` result, observation, derivation, theorem, method, model, concept, equation, attempt, mistake or question
  (an attempt, a mistake and a refuted entry also need `label:`, as /digest says).
- `## Evidence` with exact pointers: the repository, commit, script, data path, run id, and the numbers with their
  errors and parameters. Never invent one; write "unverified" when unsure. A derivation writes its steps out.
- `## Links`: at least one, to a card in the store or a draft of this batch, with the note saying what connects them.
  Add `contradicts`, `fails_under` and `distinct_from` wherever they apply: they are what stops the next session from
  repeating a mistake.

## 4. Build

```
python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/tools/remember_bundle.py --drafts <folder> --project <project> --unit <topic> --date <today>
```

`--unit` is a short kebab topic (`dp-crossover`); a file name, once used, is spent, so a rebuild takes a new unit
(`dp-crossover-b`). It refuses a source, book or paper entry (those go through /digest) and a draft whose `project:`
differs from `--project`. It writes `bundle_<date>-research-<project>-<unit>.json` for `mine` and `web` entries and
`...-claude.json.pending` for Claude's. It is /digest's writer (`digest_bundle.py`) with no book; `pass`, `release`,
`check`, `landed` and `lookup` below are `digest_bundle.py`'s own commands
(`python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data/tools/digest_bundle.py <command>`).

## 5. Claude's entries: the independent audit

A `.json.pending` file lands only after an agent that did not write it has audited every entry. Spawn one auditor per
batch (the Agent tool, a fresh agent, not a fork). Give it the drafts folder, the evidence paths and the task: redo
the claim from the evidence (rerun the script, recheck the derivation's steps, check the numbers against the data),
and return per entry PASS, FIX (what is wrong, and the corrected sentence) or FAIL (why). Do not give it your own
verdict. Its check scripts go in `~/research/masters_projects/checks/audits/<id>/`, committed there (local only,
never pushed).

- **PASS:** `digest_bundle.py pass <file> --key <id> --label "STATUS: <checked|literature> (Audited <date> by an independent agent: <what it redid>; <script> (checks commit <sha>))."`
- **FIX:** correct the draft, build it again under a new unit, delete the old `.json.pending` (in the inbox and its copy in `bundles/masters-brain/`), and `pass` the new file with `; corrected: <what>` before the label's last bracket.
- **FAIL:** leave that entry out (rebuild without it); if the failure is itself worth keeping, write it as an attempt or a mistake.

When every entry is labelled: `digest_bundle.py release <file>`.

## 6. Land, record, commit

- Land each `.json` file by /digest's "Landing" (one writer at a time, one new bundle per run, the result line read,
  then `digest_bundle.py landed <file>`).
- For each audited entry, record the read, as /digest step 11 says (`bin/his tools/record_review.py ...`, the
  command appended to `bundles/masters-brain/reads.log`).
- Check it is findable: `math_recall.py --id <node id>` (from `digest_bundle.py lookup <id>`).
- Commit brain-data by path (the bundle copies in `bundles/masters-brain/`, `landed.jsonl`, `reads.log`), scanning what
  is staged for secrets before the commit, and push it (the push waits while a commit carries a `.json.pending` copy
  with no audit verdict, as /digest's "Committing" says):
  `git -C ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data add <paths> && (cd ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data && python3 ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/framework/dreaming/scan_secrets.py --staged) && git -C ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data commit -m "remember: <topic>" -- <paths> && git -C ~/{{BRAIN_PARENT}}/{{BRAIN_NAME}}/brain-data push origin main`.
  A failed scan stops the chain before the commit: take the file out of the index and look at it.
- Delete the drafts folder once every bundle built from it has landed (only that folder).

## 7. Report

In a few lines: the cards that landed (name and logical id), the ones that wait or failed their audit and why, and
any memory written.
