# Implementation Plan

Draft, 2026-12-01. Groups 1 and 2 are built. Group 2's `research_whole_document_enabled` is on by default. Each task names the requirements it serves, and every task ships with the tests listed in the design.

## 1. Quotes (smallest change, immediate benefit)
- [x] 1.1 Add `research/quotes.py`, which locates a quote through a normalised copy of the passage, maps it back to the original bytes and handles an ellipsis. _R4.1–4.3_
- [x] 1.2 Replace `assessing._span` and remove the `(0, len)` fallback. Store the passage's exact bytes as the quote, and add the `quote_not_found` reason. _R4.2–4.3_

## 2. Whole documents
- [x] 2.1 Add `research/document_index.py`: index every valid anchor, detect clause units and the definitions unit. _R5.1–5.2_
- [x] 2.2 Select units per issue (planner anchors, BM25 overlap and defined terms), sending whole units within the evidence budget, and split long units into parts without cutting them. _R5.3, R5.7_
- [x] 2.3 Add the read pass, with stored windows. Built for any plan whose documents exceed the drafting budget, not only contract review. Leaving a contract review `answer_partial` when a document can't be read fully waits for a review task type. _R5.4_
- [x] 2.4 Add `research_document_coverage`, unread pages in the reply, and the absence rule. _R5.5–5.6_

## 3. Coverage
- [x] 3.1 Requested items in `ProposedPlan`, the `research_requested_items` table, the instruction filter, and an issue added for each item that has none. _R1.1–1.2, R1.7_
- [x] 3.2 Add unasked issues: up to 3 per plan, `origin` on issues, requested items first at the limit, and the "Also worth knowing" section of the reply. _R2_
- [x] 3.3 Add `research/coverage.py`: dispositions, the requirement that `not_applicable` names a fact, lowering `answer` to `answer_partial`, and reply lines for each unanswered item. _R1.3–1.6_

## 4. Support
- [x] 4.1 Add `research/support.py`: batched structured calls, the missing-condition flag, and stored verdicts bound by hashes. _R3.1–3.2, R3.4, R3.6–3.7_
- [x] 4.2 Add a `support` field to `EvidenceSet`, the new reason codes in the citation checks, and validation pass 2. _R3.3_
- [x] 4.3 Failure handling: wait on a provider failure, and mark `support_unchecked` on budget or invalid output. _R3.5_
- [x] 4.4 Satisfy the `claim_support` policy check from stored verdicts behind the flag. _R3.8_

## 5. Repair
- [x] 5.1 Add `research/repair.py`: collect failures and uncovered items with evidence, make the repair call, merge replacements, and loop back to locating quotes. _R4.4–4.7_
- [x] 5.2 Commit `repair_rounds_used` before the call, so resumed runs don't repeat a round. _R4.6, R6.4_

## 6. Runner, budgets and signals
- [x] 6.1 Add the new stages to `runner.py` in the order of Requirement 6.1, each persisted and fenced. _R6.1, R6.4_
- [x] 6.2 Add the settings and flags, with budget exhaustion handled as unchecked. _R6.2–6.3_
- [x] 6.3 Add `research/specifics.py` for unverified specifics, shown to reviewers, never a gate. _R7_
- [x] 6.4 Add per-run metrics, as counts only. _R8.1_
- [x] 6.5 Fix the gaps found in review (2026-12-02): support calls and repair rounds per attempt; verdicts matched by content; draft and repair outputs stored for resumed runs; lease loss not treated as a provider wait; Check Again applies the coverage rules and keeps reviewer flags; held issues not repaired; a not-applicable producer; release on stored verdicts only. Also two re-plan bugs: old requested items are cleared, a re-planned recheck researches again, and a superseded issue's passage moves to the new issue. _R1.6, R3.6, R3.8, R4.6, R6.4_
- [x] 6.6 The rest of the review (2026-12-02): a support failure drops only that citation, and removes the finding only when no supporting citation is left (R3.3); a passage can belong to two live issues (`evidence_snapshots.shared_issue_ids`); metrics per run in `research_run_metrics`, with calls, tokens and cost per stage, kept for runs that wait or are blocked (R8.1); specifics match whole numbers, percentages before punctuation are found, and reviewers see them under "Details to Check" (R7); `pipeline_identity` hashes the new check modules, their prompts and the research switches and limits (R8.2); requested items over 12 are trimmed, an item without an issue is searched with the planner's generic phrasing, and an issue made only from an instruction is dropped (R1.1, R1.2, R1.7); a repair round gets only the target issues' facts and passages (R4.5); read windows are stored for resumed runs (R6.4). Not changed: unmeasured checks stay live for clients (owner's decision), and a structured call's retries count as one support call. _R1, R3.3, R4.5, R6.4, R7, R8.1, R8.2_

## 7. Measure, then enable
- [ ] 7.1 Measure on the frozen set for one topic and country, with the flags on and off, against the gates of document 11 section 7. This depends on the evaluation store in `agent-platform.md` section 4. _R8.2_
- [ ] 7.2 Enable for that topic only, recording the decision with its evaluation run. Rerun the gates on any change to a check's prompt, model or threshold. _R8.3_

## Spec Changes When This Is Promoted
- `legal-research` Requirement 9.1: planning also lists requested items.
- Requirement 10: add whole-document reading, and remove the 40-passage cap.
- Requirement 12.1: one draft call plus at most two repair calls.
- Requirement 13.4: quotes are located tolerantly and stored exactly.
- A new reason-code list for support failures.
- Document 06: a decision recording that support verdicts satisfy `claim_support`.
- Document 10 section 4: remove "each reviewed topic playbook specifies required issue families" (owner decision, 2026-12-01: no topic playbooks).
