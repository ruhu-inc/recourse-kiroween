# Design Document
## Overview
The four gaps are closed inside the existing research run (`backend/app/research/runner.py`), as new stages between the stages that already exist. Every stage persists before the next and runs under the job lease, as today.

The `legal-assessment-2` contract and its validators keep their meaning:
- a quote is still checked byte for byte;
- a source must still be in force and `binds`;
- outcomes are still computed by the application.

What changes is what reaches the validators, and what happens when they fail:
- quotes are located tolerantly, and then stored exactly;
- support verdicts become one more input that a citation must pass;
- a failure gets up to two repair rounds before the finding is removed.

```
plan ─► retrieve ─► currentness ─► read documents ─► draft
   │                                                   │
   └─ requested items, unasked issues                  ▼
                                     locate quotes ─► validate (pass 1)
                                          ▲                │
                                          │                ▼
                                    repair (≤2) ◄─ support check ─► coverage check
                                                           │
                                                           ▼
                             validate (pass 2, with verdicts) ─► recheck before release ─► release
```

## Data
New tables (one migration):

| Table | Holds |
|---|---|
| `research_requested_items` | `plan_id`, `key` (`r1`…), `text` (≤300 characters, the person's words as planned), `issue_keys`, `disposition`, `reason`, `refused` |
| `research_support_verdicts` | `plan_id`, `run_number`, `finding_key`, `citation_ref` (anchor id), `passage_hash`, `statement_hash`, `verdict`, `reason` (≤200), `model`, `checked_at` |
| `research_document_coverage` | `plan_id`, `run_number`, `reading_version_id`, `unit_ref`, `position`, `first_page`, `last_page`, `state` (`sent`, `read`, `partly_sent`, `not_read_budget`, `unreadable`) |
| `research_read_windows` | `plan_id`, `run_number`, `window_index`, `unit_refs` (JSONB), `relevant` (JSONB, issue key to unit refs), `result_hash` |
| `research_model_outputs` | `plan_id`, `run_number`, `kind` (`draft` or `repair`), `input_hash` (of the model, role and exact messages), `output` (JSONB). Added after review, 2026-12-02 |

`research_plans` gains:
- `repair_rounds_used` (int);
- `support_calls_used` (int). Both count one attempt: a start or a recheck sets them to 0, and a run resumed after a wait keeps them;
- `metrics` (JSONB of counts only: Requirement 8.1).

The assessment contract does not change:
- **Requested items and unasked issues map onto issues,** which the contract already carries with their outcomes and the unanswered list. `research_issues` gains `origin` (`requested`, `unasked` or `planner`).
- **Item dispositions** are kept in `research_requested_items` and in the reply payload.
- **Support verdicts** live in their own table, bound by hashes.

## Planning (`research/planning.py`)
- `ProposedPlan` gains `requested_items: list[{text, issue_keys}]`, at most 12, and `unasked_issue_keys`, at most 3: the issues that matter on the facts but weren't asked.
- The system prompt asks for the parts of the request "in the person's own terms, one per thing they asked for". The text stays untrusted data.
- `persist()` then completes the plan in application code:
  - It drops any item that is an instruction to the system: a deterministic filter, plus the model's own `is_instruction` flag. Dropped items are stored `refused=True`.
  - It adds an issue for any item that has none (Requirement 1.2).
  - It keeps at most 3 unasked issues, labelled `origin=unasked`. Requested items take precedence when `research_max_issues` is reached (Requirement 2.5).

## Reading documents (`research/document_index.py`, replacing the 40-passage cap in `inputs.document_context`)
- **`index_reading(reading)`.** Loads every valid anchor in byte order, with page and kind.
- **`clause_units(anchors)`.** Detects headings deterministically. The patterns are:
  - `^\s*(\d+(\.\d+)*)[.)]?\s+\S`
  - `^(clause|section|article|schedule|annex|appendix)\s+[\w.]+`, ignoring case
  - a short line (under 80 characters) in title or capital letters, with no full stop at the end

  A clause unit runs from a heading to the next heading at the same or a higher numbering level. Where no headings are found, units are fixed windows of 8 anchors. A definitions unit is recognised by a heading such as "Definitions" or "Interpretation", or by a run of lines that each start with a quoted term.
- **`select_units(issue, units)`.** Combines the planner's anchor ids, lexical overlap on the issue question and requested item (BM25 over the unit texts, no network), and the definitions unit whenever a selected unit uses a defined term (a capitalised term that the definitions unit defines). The units go into the draft prompt whole, within the evidence budget.
- **A unit over budget** is sent as continuous parts in order, never cut silently. Parts that don't fit are recorded as `not_read_budget`.
- **A read pass whenever the documents don't fit the drafting budget** (built 2026-12-01; the draft limited it to contract review, but research plans carry no task type, and a long lease needs it as much as a contract). Windows of consecutive units up to `research_document_window_chars`, one structured call each (`TASK:document_read_window_v1`, bulk model role), returning the relevant `unit_refs` per issue. Results are stored in `research_read_windows`, so a resumed run reuses them. The run commits before the first window call, because a model call reserves budget in its own session and must not wait on rows the run still holds. Drafting gets planner units first, then window picks, then BM25 matches, then the definitions unit.
- **`research_document_coverage`** is written for every unit. Units no model saw are named in the assessment's limits: by page when the extraction has pages, otherwise by clause heading.
- **Without the flag,** research still sees the first 40 passages, but the context now records when that cut left part of a document unseen. The reply says only the start was read, and the absence rule applies.
- **The "lacks a clause" rule** (Requirement 5.6). If a finding's statement matches the absence patterns ("no … clause", "does not contain", "there is no …") and the coverage isn't complete, the finding is removed, with the reason `absence_without_full_read`.

## Quotes (`research/quotes.py`, replacing `assessing._span`)
- **`locate(passage, quote) -> Span | None`.**
  1. Build a normalised copy of the passage, with a map from each normalised index back to its original byte offset. The copy uses NFC; curly quotes, apostrophes and dashes become ASCII; whitespace runs become one space.
  2. Search for the normalised quote.
  3. For an ellipsis, split the quote on `…` or `...` and require each part to be found in order. The stored span covers the first to the last part.
  4. Return the original bytes. Each ellipsis part must be at least 20 characters long, unless it is the whole passage. A quote without an ellipsis has no minimum (built 2026-12-01: a minimum there rejected short exact quotes that pass today).
- **The citation stores the passage's exact bytes** at that span as `quote`. `validators._quote_matches` is unchanged and still checks the exact bytes.
- **No match** returns `None`. The citation is built with an empty range `(0, 0)` and the model's wording, and the validators remove it with `quote_not_found` (an empty range is checked before the byte comparison). The `(0, len)` fallback is deleted.

## Support check (`research/support.py`)
- **Input:** each surviving `legal_rule`, `application` and `document_observation` finding, with each of its citations, the exact stored passage (or document unit) and the statement, conditions and assumptions.
- **The call:** batches of up to 20 citations, through `TaskModelProvider` with `ModelRole.PRIMARY`; open question 1 is whether to use a different model family. The task is `TASK:claim_support_v1`, with JSON-encoded inputs. The output is `[{citation_id, verdict: supported|not_supported|unclear, missing_condition: bool, reason}]`.
- **The prompt rule:** the passage alone must establish the statement, including its scope and conditions. A statement broader than the passage is `not_supported`. A statement that leaves out an exception the passage states sets `missing_condition`.
- **Verdicts are stored** with `(finding_key, citation_ref, passage_hash, statement_hash)` and reused, across the plan's runs, for any finding whose `(citation_ref, passage_hash, statement_hash)` match. The finding key is recorded but not matched, because a repair round renumbers findings. An `unchecked` row records a limit and is never reused.
- **Validation pass 2** passes the verdicts into `EvidenceSet` (a new field: `support: dict[(finding_key, anchor_id), verdict]`). `check_legal_citation` and `check_document_citation` then fail any citation whose verdict isn't `supported`, with the new reason codes `support_not_supported`, `support_unclear`, `support_missing_condition` and `support_unchecked`. Requirement 13.8's existing recompute removes findings and their dependants.
- **Failure:** a provider error goes through the existing `retrieval.WaitRequired` path to `wait_dependency`. Exhausted budget or invalid output gives `support_unchecked`. Nothing is ever counted as supported by default.
- **Delegation:** `delegation_runtime.py:158` stops refusing `claim_support` once this is enabled behind `research_claim_support_enabled`. The check is satisfied when every released legal citation has a stored `supported` verdict.
- **Release (R3.8):** with the flag on, the final validation and Check Again take their verdicts from storage only (`support.stored_support_map`): a citation without a stored `supported` verdict for its current passage and statement is `unchecked` and fails. The result is recorded as `validation.claim_support`. Delegation policies don't evaluate required checks at run time, so this release rule is where the check is enforced.

## Coverage check (`research/coverage.py`)
- **`dispositions(plan, issues, items)`.** Maps each requested item to the worst outcome of its issues, in the order of Requirement 13.6 of `legal-research`. An issue whose `completion_reason` is `not_applicable` must name a confirmed fact or a document anchor, or it is treated as `ask_user`.
- **`uncovered_with_evidence(...)`.** Lists the requested items that have no surviving finding although their issues retrieved active evidence. These are what a repair round can still fix.
- **Not applicable (R1.6).** The planner may give `not_applicable_fact_keys` or `not_applicable_anchor_ids` for an issue that doesn't arise on the facts. Code keeps only confirmed facts and anchors that exist; such an issue isn't researched and ends `evidence_gap` with the reason `not_applicable`. The reply says "Not applicable: … On the facts you confirmed, this doesn't arise." and never shows ids.
- **`uncovered_with_evidence`** counts an issue as covered when it has a surviving finding or any outcome other than `evidence_gap`, so an issue held for a lawyer's review is never sent to repair.
- **`settle(...)`** applies dispositions and the outcome rule. Both the run and Check Again call it, so a recheck can't undo them.
- **The top-level outcome rule** (Requirement 1.4). Applied after `validate_and_recompute`: if any requested item isn't `answered`, an `answer` becomes `answer_partial`. Unasked issues are left out of this rule: an unanswered one is dropped from the reply (Requirement 2.4), and an answered one goes under "Also worth knowing". It lowers `answer` for requested items. For unasked issues it can raise `answer_partial` to `answer`, when the only unanswered issues are unasked ones (Requirement 2.4).

## Repair (`research/repair.py`)
- **Triggers:** findings removed with `quote_not_found`, a support failure, or a citation outside the evidence, plus `uncovered_with_evidence`. Only when `plan.repair_rounds_used < research_max_repair_rounds`.
- **The call:** `TASK:legal_assessment_repair_v1`, with:
  - for each failed finding: its key, statement, reason and the evidence it may cite;
  - for each uncovered item: the issue and its evidence;
  - the same untrusted-data rules as drafting.

  The output is `DraftAssessment`, restricted to replacements and new findings for the listed issues.
- **Merging:** passed findings are kept exactly as they were. Replacements take the failed finding's place. Then the run goes back to locating quotes, validation pass 1, the support check and the coverage check.
- **Persistence:** each round's output is stored in `research_model_outputs` by its prompt hash, and so is the draft. A resumed or retried run that sends the same prompt reuses the stored output without spending a round. Otherwise `repair_rounds_used` is committed before the call, so a run that dies mid-call never gets an extra round.
- **Failed citations are sent back:** each failed finding goes with the citations it made, so a round sees the quote that was wrong. A round that changes nothing ends the repair loop.

## Signals (`research/specifics.py`)
- Uses regular expressions for dates, times, amounts with currency, percentages, and "N days/months/years". Each match is compared against the text of the finding's cited passages, the confirmed facts and the selected anchors, after normalising digits.
- Results are stored in finding metadata as `unverified_specifics`, shown to reviewers, and never used as a gate.

## Budgets
- **New settings:**
  - `research_max_repair_rounds` (default 2, at most 3);
  - `research_max_support_calls` (default 4, so 80 citations);
  - `research_max_document_windows` (default 12);
  - `research_document_prompt_chars` (default 40,000) and `research_document_window_chars` (default 24,000);
  - `research_claim_support_enabled`, default false until Requirement 8.2 passes.
  - `research_whole_document_enabled`, default true since 2026-12-01: reading only the start of a document missed late clauses such as a liability cap. Turning it off restores the 40-passage limit, which the reply then names.
- **Every call** goes through `TaskModelProvider`, so the existing admission, reservation and allowances apply. A typical run gains:
  - 1–2 support calls;
  - 0–2 repair calls;
  - 0–12 window calls (contract review only).

  The task default of 100 model calls covers this.

## Tests
- **Quotes:** curly apostrophes, line breaks, NBSP, en and em dashes, an ellipsis across two exact parts, an ellipsis part under 20 characters (refused), a quote spanning two passages (refused), no match (no `(0, len)`).
- **Support:** a supported verdict releases; `not_supported` and `unclear` remove the finding and its dependants; a missing condition removes; a provider failure waits; an exhausted budget gives `support_unchecked`; a stored verdict with changed hashes is not reused.
- **Coverage:** an item with no issue gets one; an item over the limit becomes `out_of_scope`; an instruction-like item is refused; `not_applicable` without a fact becomes `ask_user`; any unanswered item lowers `answer` to `answer_partial`. Unasked issues: at most 3; an answered one appears under "Also worth knowing"; an unanswered one never lowers the outcome; requested items win at the issue limit.
- **Repair:** one round fixes a quote; a second round is refused at the cap; passed findings are untouched; a resumed run doesn't repeat a round; a repaired finding passes every check again.
- **Documents:** a 120-anchor contract is fully indexed; a cap in clause 23 is selected for a liability issue; a clause unit includes its carve-out paragraph; the definitions unit is attached when a term is used; budget exhaustion names unread pages; "no limitation clause" is refused on a partial read.
- **Signals:** an invented "16:00" or "30 days" is flagged, and the outcome is unchanged.
- **Durability:** each new stage resumes after a lease loss without duplicate calls (existing fencing tests extended).

## Rollout
1. Build behind the two flags.
2. Measure on the frozen set for one topic and country (Requirement 8.2), comparing with the flags off.
3. Enable for that topic only. Record the decision with its stored evaluation run.
4. Extend topic by topic.
