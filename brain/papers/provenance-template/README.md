# Paper provenance package template

Copy this directory or these headings into every new paper project. Complete the record while the work is happening; do not reconstruct the agent history from memory at submission time.

## 1. Release identity

- Paper title:
- Human author(s):
- Responsible human for submission:
- Repository and branch:
- Audited source commit:
- PDF SHA-256:
- Source archive SHA-256:
- Target venue and AI policy checked on:
- Public provenance record:

## 2. Contribution counts

| Category | Count | Evidence query or file |
|---|---:|---|
| Assigned |  |  |
| Started |  |  |
| Returned substantive work |  |  |
| Incorporated contributors |  |  |
| Independent verifiers |  |  |
| Presentation/build-only agents |  |  |
| Timed out/interrupted/no return |  |  |

Do not reuse one count for a different category.

## 3. Human contributions

Use CRediT roles where applicable: conceptualization, data curation, formal analysis, funding acquisition, investigation, methodology, project administration, resources, software, supervision, validation, visualization, writing—original draft, and writing—review and editing.

| Human | Identifier | Role(s) | Concrete contribution | Approval/accountability evidence |
|---|---|---|---|---|

## 4. Agent contribution ledger

| Contributor ID | Kind | Provider/model | Work interval | Assignment | Input version | Output/evidence | Disposition | Verified by/outcome |
|---|---|---|---|---|---|---|---|---|

Use `runtime-selected / unreported` when the interface did not expose a model. Use `not exposed` for unavailable timestamps. Do not infer either field.

## 5. Chronology and handoffs

| Time or interval | Actor | Action | Input/dependency | Output | Next recipient | Evidence |
|---|---|---|---|---|---|---|

Include the opening human decision, major proof branches, corrections, integration, final audit, build, and human approval.

## 6. Claim-to-evidence matrix

| Claim/proof obligation | Literature source | Origin/drafter | Independent checker(s) | Incorporated artifact | Final status/limitation |
|---|---|---|---|---|---|

## 7. Brain involvement

| Brain function | Card/edge/packet/work-order ID | Source carried by the record | Effect on the project | Evidence |
|---|---|---|---|---|

Record only functions actually used: retrieval, dependency traversal, handoff storage, contradiction tracking, assignment coordination, or another evidenced function. A Brain record does not replace the underlying scholarly citation.

## 8. Corrections, rejected routes, and unresolved limits

| Item | Detected by | Decision | Effect on manuscript | Evidence |
|---|---|---|---|---|

State whether each unresolved item affects the main theorem, a corollary, exposition, reproducibility, priority, or nothing in the stated scope.

## 9. Verification and independence

For each important review, say whether it was:

- an independent derivation from the theorem statement and sources;
- a review of the manuscript without reading prior agent reports;
- a review with access to prior reports;
- a computational check of a finite identity;
- a build, citation, or presentation check.

Record shared context and common dependencies. Do not describe correlated reviews as fully independent.

## 10. Manuscript declaration

Insert the exact declaration used in the submitted paper and cover letter here. It must name the human responsibility, dates, systems/models when exposed, category counts, substantive incorporated work, material corrections, verification method, internal-review status, and the location of this full ledger.

## 11. Final reconciliation

- [ ] Every contributor count matches the row-level ledger.
- [ ] Every incorporated output points to an immutable artifact.
- [ ] Every literature citation was checked against the source.
- [ ] Agent-suggested citations were independently verified.
- [ ] Human authors reviewed the complete final source and PDF.
- [ ] The audited commit built the released PDF.
- [ ] Internal AI audit is not called external peer review.
- [ ] Private prompts, chain-of-thought, credentials, personal data, confidential inputs, and protected evaluations are absent.
- [ ] Known limitations and rejected routes are preserved.
- [ ] The target venue's current disclosure requirements are satisfied.

See the adjacent `AI_PROVENANCE_README.md` or `PAPER_PROVENANCE_README.md` for the governing standard and external references.
