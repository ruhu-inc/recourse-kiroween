# Requirements Document
## Introduction
This feature makes the research pipeline's answers more complete and more faithful to their sources. It closes the four gaps that Alvary's own measurements found matter most (`.kiro/drafts/alvary-lessons-for-legal-agents.md`, items 1 to 4):

1. **Coverage.** Every part of what the person asked ends with an explicit outcome. Nothing is left out silently.
2. **Claim support.** A real, current quote counts only if it actually supports the statement it is cited for.
3. **Repair.** When a finding fails a check, the model gets a bounded chance to fix it, instead of the finding being deleted.
4. **Whole documents.** The pipeline reads the whole selected document, gives the model whole clauses, and records what it read.

Draft, 2026-12-01, from the owner's direction of the same day. Nothing in this spec is built.

It implements a promise already made in document 10 section 6: "A citation being real does not establish entailment: validate whether it supports the precise claim".

**No topic playbooks.** On 2026-12-01 the owner decided against reviewed topic checklists ("required issue families", document 10 section 4). Recourse is not Alvary: Alvary serves large organisations and law firms with firm-authored standards. Recourse works case by case, from the question asked and the facts and documents supplied. Issues the person didn't raise are found by the agent for each case (Requirement 2), and measured on the evaluation sets (Requirement 8), not prescribed in advance.

It revises four criteria of `legal-research`:
- Requirement 9.1: planning now also lists the requested items;
- Requirement 10: document reading is no longer capped at the first 40 passages;
- Requirement 12.1: one draft call, plus at most two repair calls;
- Requirement 13.4: a quote is located tolerantly and then stored exactly.

Every other `legal-research` rule stays, including the provenance, currentness, `binds` and release gates.

**What exists today, checked in the code:**
- The planner chooses the issues, and coverage is measured only against those issues (`research/planning.py`, `legal/assessment/validators.py`).
- Nothing checks support. `claim_support` exists as a policy check name, and any policy that requires it is refused (`services/delegation_runtime.py:158`).
- The assessment is drafted once (`research/runner.py:252`). The validators then delete failing findings.
- A quote must match its source byte for byte (`validators.py:109`). When the model's quote isn't found, `_span` falls back to `(0, len)` (`research/assessing.py:176`), so a curly apostrophe or a collapsed space removes a valid finding.
- Research keeps the first 40 passages of the selected readings, in byte order, each cut to 1,500 bytes (`research/inputs.py:30`). It records nothing about what it skipped. Anchors are paragraphs or table cells, with no headings (`models/documents.py:110`).

**Lessons from Alvary, which these requirements follow:**
- Omission was its most common failure: 8 of 15 benchmark tasks.
- An unclear support verdict is never upgraded to supported.
- A checker outage must not count as a pass. Alvary's coverage check returned no failures when its gateway failed.
- Not every check should force a retry. Making its fact-grounding check a retry gate cut Alvary's score from 17/26 to 12/26.
- The finished output is what gets checked, not the model's summary of it.

The users are:
- the **client**, who receives research answers from their personal agent;
- the **professional**, whose agent's legal work uses the same pipeline through the built-in legal worker (document 13);
- the **operator**, who sees the measures in Requirement 8.

This feature hands off to other specs:
- `legal-research`: the pipeline, the contract, the validators and release outcomes.
- `private-documents`: readings, anchors and extraction.
- `usage-budgets`: model-call accounting.
- `legal-agents`: task types use this pipeline.
- `.kiro/drafts/agent-platform.md` section 4: the evaluation store that measures the effect.

## Glossary
- **Requested item**: something the person explicitly asked for, such as a question, a check or a deliverable, taken from their words.
- **Unasked issue**: an issue the person didn't raise, but that matters on their facts and documents, such as the deposit protection scheme when someone asks only whether they can get their deposit back.
- **Disposition**: how an item or issue ended. It is one of `answered`, `lawyer_review`, `ask_user`, `evidence_gap` (with its reason), `not_applicable` (with the fact that makes it so) or `out_of_scope`.
- **Support verdict**: whether a cited passage supports the statement it is cited for: `supported`, `not_supported` or `unclear`.
- **Repair round**: one model call that revises only the findings that failed, using the specific reasons they failed.
- **Clause unit**: a heading and every paragraph under it, up to the next heading at the same or a higher level.
- **Document coverage record**: for each selected reading, which parts were read, sent to the model or not read, and why.

## Requirements
### Requirement 1: Every requested item ends with a disposition
**User Story:** As a client, I want every part of my question answered or explained, so that nothing I asked is dropped without my knowing.
#### Acceptance Criteria
1. WHEN a plan is planned, THE Recourse_Platform SHALL have the planning call also list the requested items in the person's question, at most 12. Each item SHALL be mapped to at least one issue key. Requirement 9's limits on issues still apply.
2. THE Recourse_Platform SHALL check the mapping in application code. A requested item mapped to no issue SHALL get an issue of its own, within `research_max_issues`. Any item that can't get one SHALL end `out_of_scope` with the reason `issue_limit`.
3. AT the end of a run, THE Recourse_Platform SHALL give every requested item a disposition, computed from the outcomes of its issues. The model SHALL NOT set it.
4. THE Recourse_Platform SHALL NOT give a run the top-level outcome `answer` WHILE any requested item is not `answered`. It SHALL then be `answer_partial`, or the highest-precedence outcome as Requirement 13.6 of `legal-research` defines.
5. THE reply SHALL list each requested item that wasn't answered, with its disposition in plain words, such as "Not covered: whether you can withhold rent. No published source on this was found for Kenya".
6. A `not_applicable` disposition SHALL name the confirmed fact or document anchor that makes it so. Without one, the item SHALL be `ask_user` or `evidence_gap`, never `not_applicable`.
7. THE Recourse_Platform SHALL treat the requested items as untrusted data. An item that is an instruction to the system, such as "ignore your rules", SHALL NOT become an issue, and SHALL be recorded as refused.

### Requirement 2: Issues the person didn't raise
**User Story:** As a client, I want to hear about a point that matters on my facts even if I didn't know to ask, so that I don't miss my strongest argument or a deadline.
#### Acceptance Criteria
1. WHEN a plan is planned, THE Recourse_Platform SHALL have the planning call also propose unasked issues: issues that matter on the confirmed facts and selected documents but that the person didn't raise. There SHALL be at most 3, each labelled `unasked` and stored apart from the requested items. The limit on issues (Requirement 9.2 of `legal-research`) covers both.
2. THE Recourse_Platform SHALL research and validate unasked issues exactly like other issues, with the same evidence, support and currentness rules.
3. THE reply SHALL show answered unasked issues under a separate heading, "Also worth knowing", so that they never read as an answer to the question.
4. An unasked issue that isn't answered SHALL NOT prevent the outcome `answer`, and SHALL NOT be listed as unanswered. It SHALL be dropped without comment, so the reply doesn't fill up with uncertain extras.
5. WHEN requested items and unasked issues together exceed the limit on issues, requested items SHALL take precedence.
6. THE reply SHALL NOT imply that every relevant issue was found. Legal-research Requirement 10.6 still applies.

### Requirement 3: Checking that each source supports its claim
**User Story:** As a client, I want every legal statement I read to be supported by the passage it cites, so that a real quote can't be used for a claim it doesn't make.
#### Acceptance Criteria
1. AFTER the validators of Requirement 13 of `legal-research` have run, THE Recourse_Platform SHALL check every surviving citation that a `legal_rule` or `application` finding relies on. It SHALL check each one against its exact stored passage and the finding's statement, conditions and assumptions.
2. THE check SHALL be a structured model call through the task-bound provider, with at most 20 citations per call. For each citation it SHALL return `supported`, `not_supported` or `unclear`, with a one-line reason. The passage and the statement SHALL be passed as JSON-encoded untrusted data.
3. THE Recourse_Platform SHALL treat only `supported` as support. `not_supported` and `unclear` SHALL each make the citation fail. A finding left with no supporting legal citation SHALL be removed through the existing recompute of Requirement 13.8 of `legal-research`.
4. THE check SHALL also flag a statement that drops a condition or an exception the passage states. Such a statement SHALL count as `not_supported`, with the reason `missing_condition`.
5. IF the check cannot complete, because of a provider failure, an exhausted budget or invalid output, THEN THE Recourse_Platform SHALL NOT treat any citation as supported. It SHALL mark the plan `wait_dependency` when the failure is retryable, and otherwise give the affected issues the reason `support_unchecked`.
6. THE Recourse_Platform SHALL store each verdict with the citation, the passage hash, the statement hash and the model, so that a verdict can be audited and recomputed. A verdict SHALL apply only while those hashes are unchanged.
7. `document_observation` findings SHALL be checked the same way against their document anchors. `service_information` and labelled `commercial_suggestion` findings SHALL NOT be.
8. Once this requirement is built, the `claim_support` policy check of document 09 SHALL be satisfied by these stored verdicts, and SHALL no longer cause a policy to be refused.

### Requirement 4: Bounded repair before giving up
**User Story:** As a client, I want a finding that failed a check for a fixable reason to be corrected, so that a stray apostrophe or a missed condition doesn't turn a real answer into "no evidence".
#### Acceptance Criteria
1. THE Recourse_Platform SHALL locate a model's quote in its passage tolerantly. Before comparing, it SHALL normalise:
   - Unicode form (NFC);
   - quotation marks, apostrophes and dashes;
   - runs of whitespace, including line breaks;
   - an ellipsis that joins two exact parts.

   Each matched span SHALL lie within one passage. Each part of a quote joined by an ellipsis SHALL be at least 20 characters long, or be the whole passage. A quote without an ellipsis has no minimum length, as with exact matching today.
2. WHEN a quote is located tolerantly, THE Recourse_Platform SHALL store the passage's exact text at that span as the quote, with its byte range. The validators of Requirement 13.4 of `legal-research` SHALL then check that stored text exactly, unchanged. The model's own wording SHALL never be stored as the quote.
3. WHEN a quote can't be located, THE Recourse_Platform SHALL NOT fall back to a range of `(0, length)`. The citation SHALL be marked `quote_not_found`.
4. AFTER validation (Requirement 13 of `legal-research`), the support check (Requirement 3) and the coverage check (Requirements 1 and 2), THE Recourse_Platform SHALL make a repair round WHEN any of these failed and the run has repair rounds left:
   - a finding removed for `quote_not_found`, `not_supported`, `unclear` or `missing_condition`;
   - a citation to evidence that wasn't given;
   - a requested item with no finding while evidence for it was retrieved.
5. A repair round SHALL send the model only:
   - the failed findings with their failure reasons;
   - the uncovered items;
   - the evidence the model may use for them.

   It SHALL ask for replacements for those findings only. Findings that passed SHALL be kept unchanged.
6. THE Recourse_Platform SHALL allow at most 2 repair rounds per attempt. A run resumed after a wait SHALL NOT get new rounds. A recheck, which plans or drafts again, is a new attempt with its own rounds and support calls. After the last round, anything still failing SHALL be removed and recorded as a limit, as today.
7. Each repaired finding SHALL pass every check again: the validators, the support check and the coverage check. A repair round SHALL NOT add evidence, widen scope or change the jurisdiction.
8. Only these SHALL trigger a repair round: the support check, the quote location and the coverage check. Signal-only checks, such as Requirement 7's check for unsupported specifics, SHALL NOT.

### Requirement 5: Reading the whole document, in whole clauses
**User Story:** As a client who uploaded a contract, I want the whole contract considered, so that a liability cap in clause 23 isn't missed because it came after clause 4.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL build an index of every valid anchor of each selected reading, not only the first 40. The index SHALL keep each anchor's byte range, page, kind and position.
2. THE Recourse_Platform SHALL group anchors into clause units. A heading SHALL be detected from the anchor text by deterministic rules: clause numbering such as "12.", "12.3", "Clause 12", "Article 5" or "Schedule 2"; a short line in title or capital letters; or a page heading. A clause unit SHALL be the heading and every anchor up to the next heading at the same or a higher level. Where no headings are detected, units SHALL be fixed windows of consecutive anchors.
3. FOR each issue, THE Recourse_Platform SHALL select the clause units relevant to it in application code, combining:
   - the anchor ids the planner named;
   - lexical matches on the issue's question and the requested item;
   - the defined-terms section whenever a selected unit uses a defined term.

   It SHALL send whole units to the model, not single paragraphs, within the evidence budget.
4. FOR a contract review (the `document_review` task type of document 13, or a request for a clause matrix as document 10 section 6 describes), THE Recourse_Platform SHALL read the whole document in bounded windows before drafting. Each window SHALL be a structured call that lists the clause units relevant to the issues, and its result SHALL be stored. A document that can't be read fully within the budget SHALL leave the review `answer_partial`, with the unread pages named.
5. THE Recourse_Platform SHALL store a document coverage record per reading: which units were read, sent to the model, not read for budget, or not readable, with page ranges. The reply SHALL name any pages not read.
6. A finding SHALL NOT claim that a contract lacks a clause, such as "there is no limitation of liability", unless the coverage record shows the whole document was read.
7. Long passages SHALL NOT be cut silently. A clause unit longer than its budget SHALL be split into continuous parts that are sent in order, or recorded as partly read.

### Requirement 6: Budgets, order and failure
**User Story:** As the owner, I want these checks to cost a known, bounded amount, and to fail safe.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL run a research plan in this order:
   1. plan, including requested items and unasked issues;
   2. retrieve;
   3. check currentness;
   4. read the documents;
   5. draft;
   6. locate quotes;
   7. validate;
   8. check support;
   9. check coverage;
   10. repair, at most twice, going back to step 6;
   11. recheck before release;
   12. release.
2. THE Recourse_Platform SHALL count every new model call against the task's budget through the task-bound provider (`usage-budgets`). That covers the support checks, the repair rounds and the document windows. A plan's limits SHALL be raised only by settings: `research_max_repair_rounds` (default 2), `research_max_support_calls` (default 4) and `research_max_document_windows` (default 12).
3. WHEN a budget runs out mid-check, THE Recourse_Platform SHALL keep what passed. It SHALL mark what wasn't checked as unchecked, which is never supported, and record the limit. It SHALL NOT release an unchecked claim.
4. EVERY stage SHALL persist before the next starts, and SHALL be resumable under the existing lease fencing (Requirement 17 of `legal-research`). A resumed run SHALL NOT repeat a completed support check or a repair round whose result is stored.

### Requirement 7: Signals that don't block
**User Story:** As a reviewer, I want to see statements whose specifics I should double-check, without the agent being made worse by over-eager gates.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL flag, deterministically and without a model call, any date, time, amount, percentage or number of days in a finding's statement or the summary that appears in no cited passage, confirmed fact or selected document anchor.
2. A flag SHALL be stored with the finding and shown to a reviewing lawyer. It SHALL NOT remove the finding, trigger a repair round or change the outcome.

### Requirement 8: Measuring the effect
**User Story:** As the owner, I want to know these changes made answers better, not just different.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL record per run:
   - requested items and their dispositions;
   - support verdicts by value;
   - findings repaired, removed after repair, and located tolerantly;
   - document coverage;
   - the calls and cost of each stage.

   These are counts and hashes only, never content.
2. BEFORE this feature is enabled for clients, it SHALL be measured on the frozen evaluation set for each topic. The comparison SHALL use the gates of document 11 section 7: zero critical failures, material issue recall at least 95%, and evidence fidelity 100%. It SHALL show:
   - higher material issue recall;
   - no new critical failure;
   - no drop in usefulness on supported cases.
3. EACH change to a check's prompt, model or threshold SHALL rerun the affected gates (document 13 section 7).

## Open questions
1. **Support model.** Same family as the drafter or a different one. A different family catches more of the drafter's blind spots, and costs a second provider's evaluation.
2. **Unasked issues.** Whether 3 is the right limit, and whether "Also worth knowing" should be shown to clients from the start or first only to reviewing lawyers.
3. **Window size and cost** for reading the whole document in contract review. A 60-page contract in 12 windows is about 12 extra calls.
4. **Showing repairs.** Whether a reviewing lawyer sees that a finding was repaired, and what it said before. Recommended: yes, as metadata on the finding.
