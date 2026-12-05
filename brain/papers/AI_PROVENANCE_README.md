# Research provenance, human contribution, and AI assistance

This is the required provenance standard for papers produced with the Math Brain or Brain workflow. Citations and contribution records are part of the research, not administrative decoration. A mathematical claim should be traceable to its prior literature, its proof artifact, the people and systems that produced or checked it, and the version in which it was verified.

The public paper remains readable as a paper. Detailed machine records belong in a companion provenance file, normally `PROVENANCE.md` or `AUDIT.md`, cited from the manuscript and shipped with its source.

## Non-negotiable rules

1. **Cite intellectual sources at the point of use.** Cite the original theorem, conjecture, method, data set, software, or computation on which a claim depends. Do not replace a literature citation with a citation to an AI system, a Brain card, or an internal summary.
2. **Credit human work explicitly.** State who chose the problem, supplied ideas or unpublished arguments, supervised the work, wrote or revised the paper, ran experiments, and accepted responsibility for the result. Use the CRediT roles when they fit.
3. **Disclose substantive AI assistance.** Name the system or stable agent identifier, provider and model/version when actually exposed, the date or interval of work, its task, its output, whether that output entered the paper, and who or what checked it. Never guess hidden model metadata.
4. **Do not list an AI system as an author.** Human authors retain responsibility for originality, citations, correctness, confidentiality, and the submitted text. AI assistance is described in a declaration, methods section, acknowledgments, and the provenance record as appropriate.
5. **Do not equate assignment with contribution.** Report separately how many agents were assigned, started, returned work, produced an incorporated contribution, and performed an independent check. A scheduled task, prompt, token count, or saved transcript is not by itself a research contribution.
6. **Preserve negative and corrective work.** A counterexample, failed approach, detected gap, or rejection of an incorrect lemma is a contribution when it changes the research path. Record it without converting failure into a success claim.
7. **Separate internal audit from external peer review.** Multiple agents can provide valuable redundancy, but an internal multi-agent audit is not journal peer review and must not be described as such.
8. **Make every number auditable.** If a paper says that 30 agents participated, the companion record must contain 30 distinct rows and evidence for the participation category claimed.

## Required files for a paper package

Every new paper package should contain the following.

| File or section | Required content |
|---|---|
| Manuscript references | Complete scholarly citations, placed where the source is used. |
| `PROVENANCE.md` | Human and AI contribution ledger, timeline, dependency/handoff map, incorporated outputs, verification state, and immutable artifact links or hashes. |
| `AUDIT.md` | Proof obligations, reviewers, findings, repairs, reruns, unresolved limits, and whether review was internal or external. It may be combined with `PROVENANCE.md` if both schemas remain clear. |
| Source package | Manuscript source, bibliography, code, data or exact data locators, environment information, and reproducible build instructions. |
| Manuscript declaration | A readable summary of the human roles, substantive AI roles, verification process, and human accountability, with a citation or link to the full ledger when the venue permits it. |

The public record must not expose private prompts, chain-of-thought, credentials, personal data, confidential manuscripts, or protected evaluation material. Record task descriptions, outputs, decisions, and evidence—not hidden reasoning.

## Contribution ledger schema

Use one row per human or agent identity. A stable pseudonym is acceptable when a service does not expose a persistent identity. Do not merge several agents into one row merely because they used the same model.

| Field | Meaning |
|---|---|
| `contributor_id` | Human name, ORCID, or stable agent/run identifier. |
| `kind` | `human`, `interactive-agent`, `subagent`, `scheduled-agent`, `tool`, or `memory-system`. |
| `provider_model` | Exact exposed provider/model/version; otherwise `runtime-selected / unreported`. |
| `started_utc`, `completed_utc` | Actual timestamps when exposed; otherwise a dated interval and `not exposed`. |
| `assignment` | The concrete proof, computation, writing, retrieval, or review task. |
| `inputs` | Commit, manuscript version, cited sources, Brain cards, or other artifacts actually used. |
| `output` | File, theorem repair, report, code, counterexample, or review produced. |
| `disposition` | `incorporated`, `partly incorporated`, `review only`, `superseded`, `rejected`, `failed`, or `no returned work`. |
| `verification` | Checker identity, test, independent review, proof dependency, and outcome. |
| `evidence` | Immutable commit/path, content hash, run receipt, or archived report. |

For a large fleet, keep the row-level ledger in CSV or JSON as well as a human-readable summary. The summary must be generated from, or checked against, the row-level record.

## Workflow and handoff record

The provenance file must explain how work combined. At minimum, record:

- the human research decision that opened the project;
- the starting mathematical sources and inherited proof steps;
- assignments and dependencies among agents;
- parallel or independent reviews of the same claim;
- findings that caused a branch to be abandoned or a lemma to be replaced;
- the exact outputs incorporated into the manuscript;
- the final integrator and the final proof/version audited;
- the person accepting responsibility for submission.

For important theorems, maintain a claim-to-evidence table:

| Claim or proof obligation | Origin | Drafted by | Checked by | Evidence | Status in submitted version |
|---|---|---|---|---|---|

The table should distinguish independent verification from a reviewer reading another review. When several agents share the same context or derive from the same draft, say so; correlated reviews provide less redundancy than independent reconstructions.

## Counting large workflows

Report at least these five counts:

```text
assigned =
started =
returned_substantive_work =
incorporated_contributors =
independent_verifiers =
```

Also report duplicate assignments, timed-out or interrupted agents, outputs excluded after review, and agents used only for presentation or build checks. Never add nested subagents to a total unless each has a distinct ledger row. Never say “reviewed by N agents” when N includes drafting, formatting, or inactive assignments.

## Manuscript declaration template

Adapt this to the venue; do not copy claims that the ledger does not support.

> **Human contributions and AI assistance.** [Human names] formulated and directed the project, made the stated human intellectual contributions, reviewed the cited literature and final proof, and take responsibility for the manuscript. AI-assisted research was conducted during [dates] using [systems/models, or “runtime-selected / unreported” where the interface did not expose them]. [Counts by category] agents completed distinct assignments in proof development, adversarial review, computation, literature checking, and manuscript preparation. Their incorporated contributions were [concise list]. [Number] agents independently checked [claims]; [number] identified gaps or rejected routes, including [material corrections]. The final integrator reconciled the reports against manuscript version [commit/hash], and [human name] reviewed and approved the submitted version. These were internal AI-assisted checks, not external peer review. A row-level contribution ledger, task chronology, dispositions, verification links, and artifact hashes appear in [PROVENANCE/AUDIT citation]. AI systems are not authors and do not bear responsibility for the work.

If AI only corrected spelling or formatting, a short declaration may suffice under the venue's rules. If AI proposed proof steps, found counterexamples, generated code or data, chose citations, or performed substantive review, the longer declaration and ledger are required.

## Citation hierarchy

Use all applicable levels; one does not replace another.

1. **Scholarly source:** the original external paper, book, data set, or software release.
2. **Project artifact:** the exact theorem draft, code, computation, or counterexample used.
3. **Contribution record:** who or what produced and checked that artifact.
4. **Brain provenance:** which Brain card, edge, retrieval, or handoff conveyed it, including the card's own source citation.
5. **Version evidence:** immutable commit, release, DOI, archive identifier, or content hash.

A Brain card is a route to a source, not a substitute for reading and citing the source. An AI-generated citation must be verified against the cited work before it enters a manuscript.

## Brain-specific attribution

Describe the Brain as infrastructure only to the extent evidenced in the project. Possible roles include retrieval of prior work, presentation of source-linked cards, dependency traversal, coordination of assignments, storage of handoffs, contradiction tracking, and preservation of failed approaches. Record the card or packet identifiers and the exact retrieved version when they materially affected the work.

Do not say “the Brain proved” a theorem. Attribute the proof to the human/agent workflow and identify the proof artifacts. Do not call the Brain conscious or imply human judgment where the evidence shows retrieval, ranking, memory, or coordination.

## Pre-submission gate

A paper is not ready for release until a responsible human can answer yes to all of the following:

- Every mathematical dependency and priority statement has an appropriate scholarly citation.
- Every citation was checked against the source; no citation is present only because an AI suggested it.
- Human authorship and contributions are stated accurately.
- Substantive AI use is disclosed at the level required by the target venue.
- Agent counts reconcile with the row-level ledger.
- Incorporated AI outputs have a verification record.
- The final audited commit is the commit used to build the submitted PDF.
- Internal review is not mislabeled as external peer review.
- Confidential data, private prompts, hidden reasoning, and credentials are absent from the public package.
- Known limitations, unresolved proof obligations, and negative results are stated.

## External standards

This policy follows established distinctions between authorship, contributorship, disclosure, and provenance:

- Committee on Publication Ethics, “Authorship and AI tools,” position statement, DOI: [10.24318/cCVRZBms](https://doi.org/10.24318/cCVRZBms).
- International Committee of Medical Journal Editors, [“Use of AI by Authors”](https://www.icmje.org/recommendations/browse/artificial-intelligence/ai-use-by-authors.html).
- NISO, [CRediT Contributor Role Taxonomy](https://credit.niso.org/), ANSI/NISO Z39.104-2022.
- W3C, [PROV Overview](https://www.w3.org/TR/prov-overview/) and the PROV family of provenance specifications.
- Nature Portfolio, [“Artificial Intelligence (AI)” editorial policy](https://www.nature.com/nature-portfolio/editorial-policies/ai).

Target-journal instructions control when they are stricter. Record the policy and access date used for each submission because publisher rules change.

## Ready-to-copy package

Start each project with the [paper provenance package template](provenance-template/README.md). Fill it during the research rather than reconstructing the workflow at submission time.
