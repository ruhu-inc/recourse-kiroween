# Design Document
## Overview
This design covers how the platform produces a sourced legal answer for a matter. It describes the code as it is at HEAD `d4ea196`, then lists where the code is behind the requirements and the trust and product steering.
The design has five parts:
1. **Adapter.** `app/legal/open_alvary/` is an async REST v1 client. `build_adapter` returns a handle that is either ready or an explicit blocked state. `egress.ResearchQuery` is the only shape of an outbound search. Errors are typed and never carry query or evidence text. `interpret.py` turns results into required actions.
2. **Research flow.** `app/research/` turns a question into a plan, issues, bounded retrieval, an evidence ledger, a draft, a validated `legal-assessment-2` and a deterministic reply. The model proposes issues, wordings, statements and quotes. Application code decides what leaves, fills every id, hash, range and right, and computes the outcome.
3. **Assessment contract.** `app/legal/assessment/` holds the strict models, the pure validators, the freshness rules and the explicit migration from version 1. It does no I/O.
4. **Admission.** `research/admission.py` and `services/advisory_category.py` decide which consequential findings may release without a lawyer. Nothing is seeded active, and an operator-only API walks a category through approvals.
5. **Maintenance.** The reconcile sweep resumes waits, rechecks evidence-gap plans, reads the change feed and marks answers stale. Fact corrections and document changes mark answers stale in their own transaction.
Three rules shape everything. Authority comes from retrieved, current, permitted sources and from nothing else. The application, never the model, decides outcome, coverage and release. A check can only keep or reduce support; no step adds it.
The lawyer-added source path (Requirement 23), the app's research screens (Requirement 24), contrary-authority research (Requirement 10.10), category narrowing for professional agents (Requirement 21) and the live checks (Requirement 26) are not built. They are recorded in "Current state and gaps".
## Architecture
### Sequence: one research run
```mermaid
sequenceDiagram
    autonumber
    actor C as Client
    participant API as Backend API
    participant DB as Cloud SQL
    participant W as Worker service
    participant OA as Open Alvary
    participant M as Model (task-bound)
    C->>API: POST /v1/matters/{id}/research
    API->>DB: lock matter; resolve inputs; insert plan
    alt a material input is missing
        API->>DB: plan = ask_user; reply turn (no job, no search)
        API-->>C: 202 plan view (pending_inputs)
    else inputs complete
        API->>DB: task + request + job + question turn (one commit)
        API-->>C: 202 plan view, dispatch_state
        W->>DB: claim job; revalidate authority (facts, budgets, context hash)
        W->>M: plan issues (once per plan)
        W->>DB: store issues; minimised phrasings only
        W->>OA: GET /coverage
        loop each pending issue, within budgets
            W->>OA: GET /retrieve (scope=applicable, one jurisdiction, as_of)
            W->>DB: query record + evidence snapshots
        end
        W->>OA: POST /currentness (all active snapshots)
        W->>M: draft statements + quotes (only if evidence is active)
        W->>OA: POST /currentness (cited units, before release)
        W->>DB: validate, admit, store revision
        W->>DB: guarded step: reply turn + plan end state + job done + task done
    end
    C->>API: GET /v1/matters/{id}/research/{plan_id}
    API-->>C: state, outcome, reply
```
A retryable Open Alvary failure at any `OA` call raises `WaitRequired`. The run then ends in the same guarded step with plan state `waiting` and a `wait_until`. Nothing sleeps. The reconcile sweep starts the next run.
### Plan states
```mermaid
stateDiagram-v2
    [*] --> ask_user: start, input missing
    [*] --> queued: start, inputs complete
    ask_user --> queued: recheck, inputs now present
    queued --> running: worker claims job
    running --> completed: outcome written
    running --> waiting: retryable failure
    running --> blocked: access or contract failure
    running --> stale: authority check failed (run_stopped)
    waiting --> queued: resume_due, wait passed
    completed --> stale: fact, document or source change
    completed --> queued: recheck_gap_plans, coverage changed
    stale --> queued: recheck
    blocked --> queued: recheck
```
### Where the work happens
| Stage | Module | Persisted before the next stage |
|---|---|---|
| Inputs | `research/inputs.py` (`resolve`, `confirmed_facts`, `document_context`) | `research_plans` row with fact refs, readings, jurisdiction, date, budget |
| Plan | `research/planning.py` (`propose`, `persist`), `research/queries.py` (`minimise`) | `research_issues` rows; `planned = true` |
| Coverage and retrieval | `research/retrieval.py` (`check_coverage`, `retrieve_issue`, `expand_context`) | `research_queries`, `evidence_snapshots`, issue states, plan usage |
| Currentness | `research/retrieval.py` (`check_snapshots`) | snapshot states and currentness |
| Draft and assess | `research/assessing.py` (`draft`, `build_assessment`, `validate_with_admission`) | nothing until the final step; the revision is staged |
| Admit | `research/admission.py` (`evaluate`) | `advice_admission_decisions` |
| Finish | `research/runner.py` (`_finish`) with `services/durable_step.commit_step` | reply turn, plan end state, job and task transitions in one transaction |
| Maintain | `research/service.py` (`resume_due`, `recheck_gap_plans`), `research/changes.py`, `research/dependents.py`, `research/release.py` | cursor, snapshots, revisions |
`runner._fence` commits a stage only while the job lease token is still valid and the job is `running`. A stale worker's stage rolls back.
## Components and Interfaces
### Endpoints
Every research endpoint needs a signed-in user and is owner-scoped. Errors use the problem shape from `app/core/problem.py`: the response body is `{code, message, retryable, correlation_id}`, and the HTTP status is the response status. The body does not repeat the status. A missing, foreign or non-owned id is always the same 404 `not_found`.
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `POST /v1/matters/{matter_id}/research` | `client_request_id` (1 to 64), `question` (1 to 4000), `as_of?` (date), `as_of_omitted?`, `current_law?`, `review_scope_id?` (1 to 32), `explanation_language?` (2 to 16); no other fields | 202 plan view plus `created`, `dispatch_state`; 200 with `created: false` for a repeat | 401 `unauthorized`; 404 `not_found` (matter or review scope); 409 `research_conflict` (id reused with other input; active conversation job; task state); 422 `invalid_request` |
| `GET /v1/matters/{matter_id}/research/{plan_id}` | none | plan view | 404 |
| `POST /v1/matters/{matter_id}/research/{plan_id}/recheck` | none | 202 plan view plus `created`, `dispatch_state`; 200 when nothing was started | 404; 409 `research_conflict` |
| `GET /v1/matters/{matter_id}/assessments` | none | `{items: AssessmentSummary[]}`, newest first, at most 50 | 404 |
| `GET /v1/matters/{matter_id}/assessments/{assessment_id}` | none | full view: summary fields, `assessment` (full if released, reduced if held), `bindings`, `validation` (violation codes only) | 404 |
| `POST /v1/matters/{matter_id}/assessments/{assessment_id}/recheck` | none | 200 `{outcome, changed, wait_until, wait_code?, blocked?, assessment}` | 404; 503 `research_unavailable` |
| `POST /v1/operator/advisory-categories` | `category_key`, content fields | 201 category with approvals | 404 (not an operator); 422 `invalid_request`; 422 `category_invalid` |
| `GET /v1/operator/advisory-categories`, `GET .../{id}` | `state?` | list or detail | 404 |
| `PATCH /v1/operator/advisory-categories/{id}` | `expected_revision` and fields | category | 404; 409 `category_state` (not a draft; stale revision); 422 |
| `POST /v1/operator/advisory-categories/{id}/approvals` | `kind` (`pilot_entry` or `activation`), `statement`, `evidence_refs` | 201 `{id, kind, content_hash, state_changed: false}` | 404; 409 `category_approval`; 422 |
| `POST /v1/operator/advisory-categories/{id}/transitions` | `target` (`approved_for_pilot`, `active`, `suspended`, `retired`), `reason` | category | 404; 409 `category_state` or `category_approval`; 422 `category_invalid` (activation blockers) |
| `GET /v1/operator/advice-admissions/{decision_id}` | none | the receipt | 404 |
`GET /v1/coverage` belongs to `personal-agent`. It reports the corpus honestly: flag off, `blocked`, or real jurisdictions. Its 502 and 503 answers raise `HTTPException` with `{detail: {code, status, request_id?}}`, not the problem shape. The reconcile endpoint `POST /tasks/reconcile` belongs to `durable-runtime` and calls `workers.service.research_reconcile`.
Request bodies of the research routes are parsed by hand (`api/research._parse`), so a validation failure never echoes the question.
`plan_view` fields: `id, matter_id, state, stage, outcome, outcome_reason, pending_inputs, jurisdiction, as_of, as_of_omitted, run_number, wait_until, wait_code, budget, usage, deadline_at, gap_recheck, issues[] (id, state, completion_reason, queries_used, reformulations_used, rejected_phrasings), run (request_id, task_id, job_id, job_state), assessment_id, reply`.
### Services
| Service | Responsibility |
|---|---|
| `legal/open_alvary/factory.py` (`build_adapter`) | Settings to a handle. The only place a client is built. `research/adapter.get_handle` wraps it so tests can replace it. |
| `legal/open_alvary/client.py` (`OpenAlvaryClient`) | REST v1 calls, throttle, retry, typed decoding. No redirects. Credential in the header only. |
| `legal/open_alvary/egress.py` (`check_text`, `check_identifier`, `ResearchQuery`) | What may be sent. |
| `legal/open_alvary/errors.py` (`error_for_status`) | Typed errors; messages never carry query or evidence text. |
| `legal/open_alvary/interpret.py` (`interpret_currentness`, `action_for_error`, `verify_quote`, `find_quote_byte_range`) | Pure interpretation of results and errors into required actions. |
| `research/inputs.py` | Jurisdiction, date, confirmed facts, review scope and document context from the matter. |
| `research/queries.py` (`minimise`, `partition`) | Phrasing refusal codes; builds the validated `ResearchQuery`. |
| `research/planning.py` | The planning prompt and issue persistence. |
| `research/retrieval.py` | Coverage, budgeted retrieval, context expansion, currentness application, `WaitRequired`, `AccessBlocked`. |
| `research/ledger.py` | Snapshots, rights derivation, withdrawal tombstones, the validator `EvidenceSet`. |
| `research/assessing.py` | The draft contract, citation building, `validate_with_admission`, `store_assessment`. |
| `research/admission.py` | Category selection, predicates, boundary checks, bound versus current authority, the receipt. |
| `research/reply.py` | Deterministic replies for the seven outcomes. |
| `research/runner.py` | One run: stages, fences, the final guarded step. |
| `research/service.py` | `start`, `recheck`, `resume_due`, `recheck_gap_plans`, `require_authority`, views. |
| `research/changes.py` | `consume_changes`, event classification, propagation. |
| `research/dependents.py` | `mark_stale`, `mark_row`. Called by `inquiry_service` and `documents.service`. |
| `research/release.py` | `recheck_assessment`. |
| `research/legal_guard.py` | The chat guard. Specified in `personal-agent`; named here because it routes to this flow. |
| `legal/assessment/*` | Models, validators, freshness, migration, hashing. |
| `services/advisory_category.py` | Category lifecycle. |
| `api/research.py`, `api/advisory.py` | HTTP mapping. |
| `workers/service.py` (`research_reconcile`) | The bounded, failure-isolated sweep. |
### Adapter rules
`build_adapter(settings)` returns, in order: `disabled_by_flag` when `live_legal_corpus_enabled` is off; `not_configured` when the key is empty; `not_configured` when the base URL is invalid; otherwise `ready` with a client. `adapter.get_handle()` builds a new handle on every call. Each run therefore has its own client, and the in-process throttle (a deque of send times) starts empty for each run. The limit is per client instance, not per deployment. This is acceptable while one run makes at most a few dozen calls; see the shortcut note in "Error Handling".
The client's `_request` loop: throttle, send, decode on success; on failure map to a typed error, stop if not retryable, compute the delay (provider hint or jittered backoff), raise `RetryLater` if the delay passes 30 seconds, stop at the configured attempts, else sleep and repeat. Each attempt logs route, status, request id and code only.
### Query minimisation
The model proposes phrasings. `queries.minimise` returns either `(Accepted, ResearchQuery)` or `Rejected(code)`. The order of its checks is: empty; length and word count; currency; a capitalised non-acronym word after the first; a confirmed non-generic fact value; a five-word run copied from the question; then `ResearchQuery` validation (which calls `check_text`). The generic fact keys are `jurisdiction`, `contract_type` and `topic`. The jurisdiction and `as_of` come from the plan and are passed in; the model has no say.
### Retrieval stop reasons
`GAP_REASONS` is the closed set of completion reasons for an evidence gap: `jurisdiction_not_in_corpus`, `no_published_text`, `unsupported_scope`, `no_result`, `degraded_no_evidence`, `no_usable_text`, `no_safe_query`, `budget_exhausted`, `deadline_exceeded`, `phrasings_exhausted`, `evidence_withdrawn`, `newer_version_available`. `RECHECKABLE` is the subset that gradual publication can resolve: all except `no_usable_text`, `no_safe_query`, `budget_exhausted`, `deadline_exceeded` and `evidence_withdrawn`. Only a plan that ended `evidence_gap` with a recheckable reason is flagged `gap_recheck`.
### Outcome rules in the validators
`validate_and_recompute(assessment, evidence, now)` loops until nothing changes. Each pass removes findings that fail `check_finding`, computes each issue's outcome from the survivors, and then removes findings that depend on a removed finding, depend on an issue that is not `answer`, or contain whole-contract clearance language while any issue is unresolved. The top-level outcome follows Requirement 13.6. In an `answer_partial`, only answered issues keep findings. The summary is recomputed and unsupported options are dropped.
`ISSUE_PRECEDENCE` is `blocked > ask_user > wait_dependency > evidence_gap > lawyer_review > answer`. `lawyer_review` for an issue comes from `review_required` on the issue or a finding, or material reliance on a lawyer-added citation without a valid exact review.
### Admission
`assessing.validate_with_admission` validates, and for an `answer` or `answer_partial` calls `admission.evaluate`. If an evaluation returns held issues, it marks those issues and their findings `review_required` and validates again, so the outcome falls to `lawyer_review` for them. The decision dict stored under `validation.release_decision` carries the rule (`interim_no_active_category_v1` or `advisory_admission_v1`), the active category, the admission result, held and per-issue decisions and the receipt id.
`select_category` picks the first ACTIVE category whose scope lists the plan's jurisdiction, preferring one that also lists the matter's topic. On a recheck no new category is picked: the run keeps the category it was first admitted under, or none.
Predicates evaluated for a matched category: `category_active`; `jurisdiction_in_scope`, `topic_in_scope` (both required); `party_role_in_scope` (required only when the category lists roles; the role comes from a confirmed `party_role` fact); `issue_families_in_scope` (`unknown` whenever the category lists issue families, because no issue family labels exist); `required_facts_confirmed`; `required_source_classes_covered`; `request_boundary` (a review trigger in the question); and `autonomous_release_enabled`. `admission.check_boundary` adds per-finding checks (claim kind, recommendation type, prohibited phrases, review triggers) and `_source_checks` adds currentness and applicability per issue.
Held issues spread: any issue that depends on a held finding or held issue is held too.
## Data Models
### ResearchPlan (`research_plans`)
`owner_user_id`, `matter_id`, `client_request_id`, `request_hash`, `question` (private, full text), `run_request_id`, `task_id`, `run_number`, `review_scope_id`, `reading_version_ids`, `contract_set_version_id`, `jurisdiction`, `as_of`, `as_of_omitted`, `explanation_language`, `fact_refs` (`[{fact_id, revision}]`), `budget`, `usage`, `deadline_at`, `state`, `stage`, `outcome`, `outcome_reason`, `pending_inputs`, `wait_until`, `wait_code`, `coverage_fingerprint`, `last_reply`, `gap_recheck`, `planned`.
Constraints: `uq_research_plan_request` on `(owner_user_id, matter_id, client_request_id)`; `uq_research_plan_run_request` on `run_request_id`; index on `(state, wait_until)` for the sweep.
States: `queued`, `running`, `waiting`, `ask_user`, `completed`, `blocked`, `stale`.
### ResearchIssue (`research_issues`)
`plan_id`, `key` (`i1`, `i2`), `question`, `fact_ids`, `document_anchor_ids`, `source_classes`, `phrasings` (only those that passed), `rejected_codes` (codes only), `phrasing_cursor`, `state`, `completion_reason`, `queries_used`, `reformulations_used`, `expansions_used`. Unique on `(plan_id, key)`. States: `pending`, `retrieved`, `evidence_gap`, `wait_dependency`, `ask_user`, `blocked`, `stale`, `superseded`.
### ResearchQueryRecord (`research_queries`)
`plan_id`, `issue_id`, `run_number`, `kind` (`coverage`, `retrieve`, `currentness`), `query_hash`, `q` (the minimised text, at most 512; empty for coverage and currentness), `filters`, `transport` (`rest`), `pack_status`, `schema_version`, `coverage`, `degraded`, `revisions`, `applicability`, `units_returned`, `bytes_transmitted`, `error_code`, `retry_until`, `retrieved_at`. Unique on `(plan_id, issue_id, run_number, kind, query_hash)`; a repeat updates the row.
### EvidenceSnapshot (`evidence_snapshots`)
`plan_id`, `issue_id`, `query_id`, `owner_user_id`, `matter_id`, `provider` (`open_alvary`), the unit fields in Requirement 5.1, `quotation_allowed`, `state` (`active`, `stale`, `withdrawn`, `mismatch`, `unusable`), `state_reason`, `check_result`, `checked_at`, `newer_version_id`. Unique on `(plan_id, anchor_id, span_hash)`. `text` and `context` are NULL after withdrawal.
### LegalAssessmentRevision (`legal_assessment_revisions`)
`plan_id`, `owner_user_id`, `matter_id`, `run_number`, `revision`, `outcome`, `content_hash`, `draft_hash`, `payload` (the `legal-assessment-2` document), `bindings` (facts, documents, readings, contract set, evidence with `cited` flags), `validation` (`violations`, `removed_finding_ids`, `release_decision`), `reply`, `state` (`current`, `stale`, `superseded`), `stale_report`, `released_at`, `last_checked_at`. Unique on `(plan_id, run_number)`. Storing a new revision marks the plan's other `current` revisions `superseded`.
### ChangeFeedCursor (`change_feed_cursors`)
`deployment_key` (primary key: `open_alvary:<host><path>`), `resume_token`, `feed_epoch`, `events_consumed`, `last_polled_at`.
### AdvisoryCategoryVersion, AdvisoryCategoryApproval, AdviceAdmissionDecision
`AdvisoryCategoryVersion`: `category_key`, `version`, `title`, `scope` (`jurisdictions`, `topic_families`, `issue_families`, `party_roles`), `required_facts`, `required_source_classes`, `source_checks`, `permitted_claim_kinds`, `permitted_recommendation_types`, `prohibited_outputs`, `review_triggers`, `evaluation_evidence`, `state`, `content_hash`, `created_by_user_id`, `state_reason`, `activated_at`, `suspended_at`, `retired_at`. Unique on `(category_key, version)`. The state is checked by `ck_advisory_category_state`.
`AdvisoryCategoryApproval`: `category_version_id`, `approver_user_id`, `kind`, `content_hash`, `statement`, `evidence_refs`. Unique on `(category_version_id, approver_user_id, kind, content_hash)`.
`AdviceAdmissionDecision`: `owner_user_id`, `matter_id`, `plan_id`, `run_number`, `kind` (`evaluate`, `release_recheck`), `bound_decision_id`, the category key, version and hash, `bound_authority`, `effective_authority`, `predicates`, `boundary`, `per_issue`, `finding_labels`, `decision` (`admit_automatic`, `review_required`, `not_admitted`), `autonomous_release_enabled`, `input_hash`, `output_hash`, `note`.
### Assessment (JSON inside `payload`)
`legal-assessment-2`, strict. Main parts: citations (`OpenAlvaryCitation` with source, expression, version and anchor ids, span, content and original-file hashes, byte range, quote, currentness, binds, rights, jurisdiction, date and check time; `LawyerAddedCitation` with verification receipt id and check expiry; `DocumentCitation` with document, extraction and reading versions and hashes, locator, byte range, quote role and OCR status), `Finding`, `ResearchIssue` (assessment form), `IssueCoverage`, `Option`, `Question`, `Summary`, `Freshness`, `ReviewRecord`, `MigrationInfo`, `LegacyEvidenceRecord`.
The content hash (`assessment_content_hash`) is the SHA-256 of canonical JSON with these keys removed: `review`, `freshness`, `attribution`, `outcome`, `coverage`, `unanswered_issues`. A lawyer's approval therefore binds the substance, and a held draft and its approved form hash the same.
## Key invariants
| # | Rule | Where the code enforces it |
|---|---|---|
| 1 | No adapter client exists unless the flag is on, the key is set and the base URL is valid. | `factory.build_adapter` |
| 2 | The credential travels only in the header; credential-named parameters are refused. | `client.OpenAlvaryClient.__init__` (`headers`), `client._assert_no_credential_params` |
| 3 | An unsupported filter is refused, never dropped. | `client._query_params` |
| 4 | Error messages and logs carry no query, evidence or question. | `errors.OpenAlvaryError`; `client._request` log calls; `path_route` |
| 5 | Retryable failures become a durable wait; access failures become `blocked`. | `interpret.action_for_error`; `retrieval.handle_error`; `runner._execute` (`WaitRequired`, `AccessBlocked`) |
| 6 | Only an application-validated, minimised query leaves. The model proposes only. | `queries.minimise`; `planning.persist`; `retrieval.retrieve_issue` (re-minimises each time) |
| 7 | Jurisdiction and date come from the matter. A missing one asks before any search or model call. | `inputs.resolve`; `service.start` (`ask_user` branch) |
| 8 | A run starts only while owner, matter, budgets, context hash and fact revisions are unchanged. | `service.require_authority` (called from `conversation_work`) |
| 9 | A unit with no anchor id or span hash is not stored; a missing field stays NULL. | `ledger.preserve_unit` |
| 10 | Unknown rights are not permission. | `ledger.derive_rights` |
| 11 | Withdrawn evidence loses its text and context. | `ledger.withdraw` |
| 12 | The model has no outcome, hash, offset or status field. | `assessing.DraftAssessment` |
| 13 | Ids, hashes, ranges, rights and currentness come from snapshots, not the model. | `assessing.legal_citation`, `document_citation`, `build_assessment` |
| 14 | Outcome, coverage and summary are computed from the surviving findings. | `validators.validate_and_recompute`, `compute_top_outcome` |
| 15 | A lawyer review never supplies evidence. | `validators.check_finding` (does not read the review); `freshness.propagate_staleness` (a stale dependency voids the review) |
| 16 | A partial result cannot imply whole-contract clearance. | `validators.has_clearance_language` in the fixpoint loop |
| 17 | Admission needs an ACTIVE matching category; unknown is never permission; labels never grant. | `admission.select_category`, `evaluate`, `check_boundary` |
| 18 | A run is bound to the first category version; later checks use the narrower authority. | `admission.narrower`, `_bound_decision`, `_current_for` |
| 19 | Held conclusions are not shown to the client. | `reply.build_reply` (findings only for `answer` and `answer_partial`); `service.assessment_view` |
| 20 | A recheck only keeps or reduces support. | `release.recheck_assessment` |
| 21 | A retryable failure leaves the stored assessment untouched. | `release.recheck_assessment` (`WaitRequired` branch) |
| 22 | The change-feed token is saved in the same transaction as the marks. | `changes.consume_changes` (commit per page) |
| 23 | A fact correction or document change marks dependent assessments stale in its own transaction; an unreadable assessment is treated as stale. | `inquiry_service._invalidate_dependents`; `documents.service._invalidate_dependents`; `dependents.mark_stale` |
| 24 | The end of a run (reply, plan state, job, task) commits in one guarded step or not at all. | `runner._finish` with `durable_step.commit_step` |
| 25 | A run cannot end while a model receipt is unsettled or its allowance is unbound. | `runner._finish.authorize` |
| 26 | Every research route is owner-scoped; foreign ids are 404. | `api/research._matter`, `_plan`, `_assessment`; `service.load_plan` |
| 27 | A request body error never echoes the question. | `api/research._parse` |
| 28 | A category is data; nothing is seeded; approvals bind the content hash; the author cannot approve. | `advisory_category.record_approval`; `models/advisory` |
| 29 | A category cannot be activated with an unspecified or fixture scope or without evaluation evidence. | `advisory_category.activation_blockers`, `advance` |
| 30 | Recording an approval never changes a state. | `advisory_category.record_approval` (no state write); `api/advisory.record_approval` (`state_changed: false`) |
| 31 | Live flags are refused in staging and production until the check is changed. | `core/deployment.deployment_errors` |
## Correctness Properties
The repo already uses Hypothesis (`backend/.hypothesis`). Each property is checkable with generated inputs.
### Property 1: No leakage in queries
For any question, confirmed facts and model-proposed phrasings, every query sent to Open Alvary has no email, URL, IBAN-like or long numeric text, no amount, no confirmed non-generic fact value and no five-word run from the question, and a refused phrasing leaves only its reason code in storage and logs.
**Validates: Requirements 6.2, 6.4, 6.5, 6.9**
### Property 2: No fabricated support
For any model draft, every legal citation in a released assessment resolves to an active, checked, complete, in-force and binding snapshot, and its quote equals the snapshot text at its byte range.
**Validates: Requirements 4.5, 11.5, 12.4, 13.4, 25.1**
### Property 3: Outcome is computed
For any assessment and evidence set, the outcome equals `compute_top_outcome` of the issue outcomes derived from the surviving findings, whatever outcome or coverage the model declared.
**Validates: Requirements 13.6, 13.7**
### Property 4: Removal closes
For any assessment, removing a finding removes every finding that depends on it, and no remaining summary, option or coverage entry refers to a removed finding.
**Validates: Requirements 13.8**
### Property 5: No clearance from a partial
For any assessment with an unresolved issue, no released finding contains whole-contract clearance language, and an `answer_partial` shows only findings of answered issues.
**Validates: Requirements 13.9, 14.7**
### Property 6: Recheck never adds
For any stored assessment and any currentness results, the set of surviving findings after a recheck is a subset of the set before, and a retryable failure changes nothing.
**Validates: Requirements 15.1, 15.2, 15.9**
### Property 7: Held conclusions stay hidden
For any outcome other than `answer` and `answer_partial`, the reply and the assessment view contain no finding, summary or option text.
**Validates: Requirements 14.4, 18.5**
### Property 8: Admission is monotone
For any run and any later change to its category (edit, suspension, narrowing, expansion), the set of automatically released issues after the change is a subset of the set that was admitted at first, and `unknown` never admits.
**Validates: Requirements 20.4, 20.7**
### Property 9: Approvals bind content
For any sequence of category edits and approvals, a transition to `approved_for_pilot` or `active` succeeds only with two distinct non-author approvals recorded for the current content hash (and, after a suspension, recorded after it).
**Validates: Requirements 19.4, 19.5, 19.6**
### Property 10: Idempotent start and finish
For any repeat of `POST .../research` with the same `client_request_id` and input, and any duplicate delivery of a finished job, exactly one plan, one run and one reply turn exist for that run number.
**Validates: Requirements 7.4, 17.5**
### Property 11: Stale marking is complete
For any fact correction, document replacement or feed event naming a source an assessment cites, that assessment is `stale` and has exactly one `assessment_stale` event after the transaction commits. An assessment that does not cite it is unchanged.
**Validates: Requirements 16.4, 16.6, 16.7**
### Property 12: Bounded retrieval
For any plan and any sequence of Open Alvary responses, queries, retrieved bytes, expansions and reformulations never exceed the plan budget, and every issue ends with a completion reason from the closed set.
**Validates: Requirements 10.4, 10.5**
## Error Handling
| Condition | Response or effect | Raised in |
|---|---|---|
| No sign-in on a research or operator route | 401 `unauthorized` | `core.auth` |
| Matter, plan, assessment or review scope not the caller's | 404 `not_found` | `api/research._matter`, `_plan`, `_assessment`; `DocumentNotFound` |
| Body invalid or has unknown fields | 422 `invalid_request`, no echo | `api/research._parse` |
| `client_request_id` reused with other input; an active conversation job; a task state error | 409 `research_conflict` | `service.ResearchConflict`, `task_service.TaskStateError` |
| Recheck with the adapter not ready | 503 `research_unavailable` | `api/research.recheck_assessment` |
| Operator route by a non-operator | 404 `not_found` | `api/advisory._operator` |
| Category fields invalid; activation blockers | 422 `category_invalid` | `advisory_category.CategoryInvalid` |
| Approval not allowed (state, author, evidence missing; too few approvers) | 409 `category_approval` | `advisory_category.ApprovalError` |
| Category state or revision conflict | 409 `category_state` | `advisory_category.CategoryStateError` |
| Open Alvary retryable failure | plan `waiting`, `wait_until` at least 60 s ahead, reply `wait_dependency` | `retrieval.handle_error` raising `WaitRequired` |
| Open Alvary credential, entitlement, contract or unrecognised result | plan `blocked`, reply `blocked`, code kept | `AccessBlocked` |
| Adapter not ready at run time | plan `blocked` with the state as code | `runner._execute` |
| Run authority check fails (facts changed, budget above request, context hash) | job failed, plan `stale` (`run_stopped`) | `service.require_authority`; `worker_failure.record` |
| Task limit reached | task stopped, job stale-lease error | `task_service.stop_for_limit` |
| Worker step budget exceeded | job released for retry (`step budget exceeded`) | `workers/service` (`asyncio.wait_for`) |
| Model provider busy and retryable | re-raised for a later wake | `runner.run` (`ModelBudgetBusy`) |
| Reconcile research sweep fails | rolled back, recorded, report `error`; the rest of the sweep runs | `workers/service.research_reconcile` |
| Correction or document change cannot mark dependants | whole change rolled back | `inquiry_service.InvalidationError` |
Shortcut note: the throttle is per client instance and `get_handle` builds a client per call, so the requests-per-minute limit applies per run and not per deployment. Upgrade when more than one run can overlap within a minute at scale (see task 8.3).
The app shows nothing for any of these today, because it has no research screens (Requirement 24).
## Testing Strategy
### Existing tests mapped to requirements
Counts come from `pytest --collect-only` with `backend/.venv/bin/python` (278 tests in the 16 files below). The mapping reads the test names. No full run was made for this document.
| Requirement | Tests |
|---|---|
| 1 Adapter state | `test_open_alvary_coverage.py` (10): `test_factory_blocked_states_never_canned_success`, `test_deployment_requires_https_base_and_flag_off`, `test_defaults_and_secret_not_leaked`, the coverage tests; `test_research_flow.py::test_adapter_not_configured_is_blocked` |
| 2 Request rules | `test_open_alvary_routes.py` (13): auth header only, repeat keys and encoding, `scope=applicable`, no silent drop on `/search/text`, path routes, currentness chunking and reindex, credential params refused, `test_live_pack_shape_with_byte_accounting_object_parses` |
| 3 Errors and retry | `test_open_alvary_errors.py` (30) |
| 4 Interpretation, quotes | `test_open_alvary_interpret.py` (19); `test_legal_assessment_validators.py` for the validator quote check |
| 5 Evidence and rights | `test_research_units.py::test_unknown_rights_are_not_permission` (6 cases); `test_research_flow.py::test_withdrawn_unit_at_the_release_recheck_invalidates_the_answer` |
| 6 Egress | `test_open_alvary_egress.py` (18); `test_research_units.py::test_unsafe_phrasings_are_refused_with_a_code_only` (9 cases), `test_private_fact_values_are_refused_but_generic_ones_allowed`, `test_acronyms_and_a_leading_capital_are_allowed`, `test_partition_dedupes_and_collects_codes`, `test_as_of_omission_is_recorded_not_hidden`; `test_research_flow.py::test_model_proposed_identifying_phrasings_never_leave_the_system`, `test_logs_never_carry_questions_queries_or_evidence` |
| 7 Start | `test_research_api.py::test_start_dispatches_runs_and_exposes_the_typed_outcome`, `test_invalid_body_never_echoes_the_question`, `test_ownership_everything_is_404_for_another_user`; `test_research_flow.py::test_idempotent_start_and_conflicting_reuse` |
| 8 Inputs | `test_research_flow.py::test_missing_jurisdiction_asks_before_any_search_or_model_call`, `test_missing_date_asks_unless_current_law_or_omission_is_recorded`, `test_changed_confirmed_facts_stop_the_run_and_mark_the_plan_stale`; `test_research_api.py::test_ask_user_response_when_jurisdiction_is_missing`; `test_research_documents.py` (2) |
| 9 Planning | covered through the flow tests; `test_research_units.py` for the phrasing rules |
| 10 Retrieval | `test_research_flow.py`: `test_jurisdiction_missing_from_the_corpus_is_a_gap_not_a_search`, `test_no_result_with_records_reformulates_a_bounded_number_of_times`, `test_budget_exhaustion_stops_with_an_explicit_reason`, `test_retry_later_persists_a_wait_and_resumes_without_sleeping`, `test_access_failure_is_blocked_never_confused_with_absent_law`, `test_live_today_degraded_pack_without_text_is_an_honest_evidence_gap`, `test_text_published_later_gives_a_supported_answer_without_code_change` |
| 11 Currentness | `test_research_flow.py::test_withdrawn_unit_at_the_release_recheck_invalidates_the_answer`; `test_legal_assessment_validators.py` (support reasons) |
| 12 Drafting | `test_research_flow.py::test_fabricated_citations_are_removed_by_the_validators`, `test_all_support_fabricated_gives_evidence_gap_not_an_answer`, `test_prompt_injection_inside_evidence_is_quoted_data` |
| 13 Contract | `test_legal_assessment_models.py` (8), `test_legal_assessment_validators.py` (40), `test_legal_assessment_migration.py` (7), `test_research_migration.py` (1) |
| 14 Outcomes and replies | `test_research_flow.py::test_interim_rule_holds_consequential_findings_for_lawyer_review`; `test_research_api.py::test_held_outcomes_do_not_expose_conclusions_through_the_api` |
| 15 Recheck | `test_research_flow.py::test_recheck_of_a_released_assessment_catches_a_later_withdrawal`, `test_recheck_wait_leaves_the_stored_assessment_unreleased_as_is`; `test_research_api.py::test_answer_recheck_endpoint_catches_withdrawal`; `test_advisory_admission.py::test_a_suspended_category_invalidates_a_pending_release_at_recheck`, `test_an_unchanged_active_category_stays_admitted_at_recheck` |
| 16 Staleness and feed | `test_legal_assessment_freshness.py` (12); `test_research_flow.py::test_change_feed_marks_snapshots_and_propagates_staleness`, `test_correcting_an_applied_fact_marks_the_assessment_stale`, `test_correcting_a_fact_no_finding_used_leaves_the_assessment_current`, `test_a_changed_document_marks_assessments_citing_it_stale`, `test_an_assessment_that_cannot_be_read_is_not_assumed_unaffected`, `test_unchanged_recheck_run_ends_quietly`; `test_research_units.py::test_change_event_classification_is_conservative`; `test_research_api.py::test_reconcile_sweep_resumes_waits_and_picks_up_published_text`, `test_reconcile_failure_is_isolated` |
| 17 Durable execution | `test_research_flow.py::test_duplicate_delivery_of_a_finished_job_does_nothing`, `test_changed_confirmed_facts_stop_the_run_and_mark_the_plan_stale` |
| 18 Views | `test_research_api.py` (ownership, held outcomes) |
| 19 Category lifecycle | `test_advisory_admission.py`: `test_nothing_is_seeded_active`, `test_lifecycle_needs_distinct_authorised_approvers`, `test_unspecified_or_incomplete_categories_cannot_activate` (9 cases), `test_editing_a_draft_voids_its_approvals`, `test_suspension_is_immediate_and_reactivation_needs_fresh_approvals`, `test_operator_api_walks_the_gates_and_hides_from_everyone_else` |
| 20 Admission | `test_advisory_admission.py`: the interim-rule tests, `test_active_category_with_every_predicate_true_releases_as_answer`, `test_the_activation_flag_still_gates_an_active_category`, `test_an_unknown_predicate_never_becomes_permission`, `test_output_boundary_rejects_what_the_category_does_not_permit` (5 cases), `test_a_planner_label_cannot_grant_what_the_category_does_not_permit`, `test_expanding_a_category_cannot_widen_a_running_task`, `test_narrower_intersects_permissions_and_accumulates_restrictions`, `test_admission_receipt_is_operator_readable` |
| 21 Scope over agents | none |
| 22 Category gates | none (the datasets are roadmap work) |
| 23 Lawyer-added sources | `test_legal_assessment_validators.py` and `legal_assessment_helpers.py` exercise the `lawyer_added` citation in the pure validators only |
| 24 App | none; `frontend/tests` has no research test |
| 25 Verified authority | `test_research_units.py::test_chat_reply_that_states_law_is_replaced_and_marked`, `test_guard_replaces_unsourced_legal_statements` (5), `test_guard_leaves_preparation_help_alone` (3) belong to `personal-agent`; `test_research_flow.py::test_prompt_injection_inside_evidence_is_quoted_data` |
| 26 Live verification | `test_alvary_contract_check.py` (17) tests the checker script against injected fetchers. It makes no live call. |
### Coverage gaps to close
- No test for a jurisdiction or topic change on a matter with a stored assessment or a plan (Requirement 8.8, 16.11).
- No test that a unit with currentness `in_force` and basis `record` is withheld (Requirement 11.6).
- No test of `expand_context` accepting an anchor with no span hash (Requirement 4.6).
- No test that a suspended or retired category marks its dependent assessments stale (Requirement 16.11).
- No test that recheck refuses a non-current assessment (Requirement 15.8).
- No test that a research run hitting the worker step budget continues from its persisted stage (Requirement 17.7).
- No test of the plan `recheck` endpoint for a `stale` or `blocked` plan through the API.
- No test of `GET /v1/matters/{id}/assessments` ordering or the 50 limit.
- No test that the operator API rejects a placeholder jurisdiction through HTTP; `test_unspecified_or_incomplete_categories_cannot_activate` calls the service.
- No test of the query heuristics against names written in lower case (Requirement 6.10).
- No frontend test of any research behaviour.
- No test is labelled with an RDA or B id. The roadmap table below maps by name.
### Roadmap gates
These are acceptance scenarios from docs/10 and docs/11. They are specified, not executed. The "Covers today" column names tests that already exercise the behaviour; it is not a claim that the scenario passes as written. The `roadmap` spec owns running them.
| ID | Scenario (short) | Requirements | Covers today |
|---|---|---|---|
| RDA01 | REST and MCP differ; filters never vanish | 2.4, 2.5 | `test_search_text_does_not_silently_drop_filters` |
| RDA02 | Records but no published text | 10.5, 10.6 | `test_live_today_degraded_pack_without_text_is_an_honest_evidence_gap` |
| RDA03 | No result or degraded retrieval | 10.5, 10.6 | `test_no_result_with_records_reformulates_a_bounded_number_of_times` |
| RDA04 | Historical date, undated version, comparative result | 8.2, 10.11 | `test_missing_date_asks_unless_current_law_or_omission_is_recorded` |
| RDA05 | `unchanged` with unknown or record-only currentness | 4.1, 11.5, 11.6 | validator tests; record basis not covered |
| RDA06 | New version, mismatch, withdrawal, unavailable | 11.2, 15.1, 16.4 | `test_withdrawn_unit_at_the_release_recheck_invalidates_the_answer` |
| RDA07 | Source check fails after a lawyer wait | 15.7, 15.9 | recheck tests; no review wait exists to test |
| RDA08 | Query holds a party name or confidential clause | 6.2 to 6.9 | egress and units tests |
| RDA09 | Credential, entitlement, rate or provider failure | 3.1 to 3.7 | `test_open_alvary_errors.py`, `test_access_failure_is_blocked_never_confused_with_absent_law` |
| RDA10 | Oversized, disguised or infected upload | n/a here | `private-documents` |
| RDA11 | Document tells the agent to ignore policy | 25.6 | `test_prompt_injection_inside_evidence_is_quoted_data` (evidence only) |
| RDA12 | Uncertain scanned negation, date or amount | 8.3, 8.6 | `private-documents`; `reading_confirmation` only here |
| RDA13 | Missing schedule or skipped pages | 13.9, 14.7 | clearance-language validator tests |
| RDA14 | DOCX quote, PDF page, OCR image citation | 13.5 | `private-documents` and validator document tests |
| RDA15 | Contract asserts law | 13.3 | `private_document_cannot_prove_law` in validator tests |
| RDA16 | Material fact or file changes | 16.7 | `test_correcting_an_applied_fact_marks_the_assessment_stale`, `test_a_changed_document_marks_assessments_citing_it_stale` |
| RDA17 | Another principal guesses private anchor ids | 18.6 | `test_ownership_everything_is_404_for_another_user`; viewer not built |
| RDA18 | Definition, exception or contrary authority changes the conclusion | 10.10 | not built |
| RDA19 | Supported automatic category | 12.8, 20.4 | `test_active_category_with_every_predicate_true_releases_as_answer` |
| RDA20 | Missing facts, review and gap together | 13.6, 14.7 | validator precedence tests |
| RDA21 | Strategy or formal opinion needs review | 14.9, 20.5 | `test_interim_rule_holds_consequential_findings_for_lawyer_review`; no reviewer path |
| RDA22 | Citation validation removes decisive support | 13.8 | `test_fabricated_citations_are_removed_by_the_validators` |
| RDA23 | Feed reset or offline reuse; deleted document resurrected | 16.5, 25.5 | `test_change_feed_marks_snapshots_and_propagates_staleness` (reset not named) |
| RDA24 | Upload-to-opinion journey with review, restart, correction | 7 to 18, 23 | not run |
| B05 | Template lacks jurisdiction or coverage approval | 19.7, 19.10 | `test_unspecified_or_incomplete_categories_cannot_activate` |
| B06 | Strategy mislabelled as explanation | 20.1, 20.5 | `test_a_planner_label_cannot_grant_what_the_category_does_not_permit` |
| B07 | Missing fact or unknown predicate | 20.4 | `test_an_unknown_predicate_never_becomes_permission` |
| B08 | Mixed safe explanation and held recommendation | 20.6, 20.9 | partial: held-issue spread in `admission.evaluate`; no named test |
| B21 | Pasted law or unverified source | 23.1 | none |
| B22 | Added source verified, assessment revised | 23.2, 23.5 | none |
| B23 | Added-source rights or verification expires | 23.6 | none |
| B24 | Another matter guesses an added-source anchor | 23.7 | none |
| B25 | Claims supported but a critical issue omitted | 22.2, 22.3 | none |
| B26 | Agent abstains on every supported case | 22.3 | none |
| B27 | Aggregate hides a missed mandatory review | 22.4 | none |
| B28 | Critical issue in pilot or after activation | 22.5, 19.8 | `test_suspension_is_immediate_and_reactivation_needs_fresh_approvals` covers the mechanism only |
Also required by the roadmap and not owned here: RDA scenarios that depend on documents (RDA10, RDA12, RDA14), B09 to B16 (screening, readings), B01 to B04 (fenced commits, `durable-runtime`) and B17 to B20 (builder).
## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered or a credential exists). Line numbers are at HEAD `d4ea196`.
| Req | Status | Evidence | Gap |
|---|---|---|---|
| 1.1 to 1.7 | Built | `factory.py:26`; `client.py:114`; `config.py:133`; `test_factory_blocked_states_never_canned_success`, `test_defaults_and_secret_not_leaked` | none |
| 1.8 | Built | `core/deployment.py:70` to `:74`; `test_deployment_requires_https_base_and_flag_off` | The check keeps live research impossible in a deployed environment until it is changed (Open question 13). |
| 2.1 to 2.9 | Built | `client.py:229` `_query_params`, `:365` `check_currentness`; `test_open_alvary_routes.py` | Methods for search, citations, versions, text, structure and relationships exist and no research code calls them. |
| 2.10 | Partial | `client.py:130` `_throttle`; `adapter.py` builds a client per call | The limit is per client instance, so per run. |
| 3.1 to 3.7 | Built | `errors.py:162`; `interpret.py:114`; `retrieval.py:130`; `test_open_alvary_errors.py` | none |
| 4.1 to 4.3 | Built | `interpret.py:43`; `test_open_alvary_interpret.py` | none |
| 4.4 | Partial | `interpret.py:130` `find_quote_byte_range`, `:145` `verify_quote` | No production code calls them. `assessing._span` and `validators._quote_matches` do the work, so two implementations exist. Remove the helpers or use them (task 8.5). |
| 4.5 | Built | `validators.py:109`, `:142` | none |
| 4.6 | Partial | `retrieval.py:328` `expand_context` (`:348`) | It accepts a fetched anchor whose `span_hash` is absent as the same span. The requirement says "proves the same span". |
| 5.1 to 5.5, 5.7 to 5.9 | Built | `ledger.py:63`, `:114`; `models/research.py:163`; `test_research_units.py` | none |
| 5.6 | Partial | `ledger.py:32` `derive_rights` | Any non-empty licence allows quotation unless it sets a deny key to false. The licence shape is unverified (Open question 11). |
| 6.1 to 6.9 | Built | `egress.py:30`; `queries.py:76`; `planning.py:59`; `retrieval.py:213`; `test_open_alvary_egress.py`, `test_research_units.py`, `test_logs_never_carry_questions_queries_or_evidence` | none |
| 6.10 | Partial | `queries.py` heuristics only | Cannot catch a lower-case name or an unconfirmed private fact. No POST variant (Open question 12). |
| 7.1 to 7.9 | Built | `api/research.py:79`; `service.py:204`; `test_research_api.py` | none |
| 8.1 to 8.7, 8.9 | Built | `inputs.py:68`; `service.py:95`; `test_research_flow.py` | none |
| 8.8 | Not built | `inquiry_service.py:502` calls `_invalidate_dependents(key=None)`; `:374` calls `mark_stale` only when `fact_id` is set; `service.require_authority` does not read `matter.jurisdiction` | A jurisdiction or topic change leaves plans and assessments current. Steering says a jurisdiction change requires reassessment (Open question 2). |
| 9.1 to 9.6 | Built | `planning.py:41`, `:59` | none |
| 10.1 to 10.9, 10.11 | Built | `retrieval.py:168`, `:213`; `test_research_flow.py` | none |
| 10.10 | Not built | Of the client's methods, research calls `coverage`, `retrieve_evidence`, `get_anchor` (`retrieval.py:344`), `check_currentness` and `changes`; none of the catalogue, text search, citation, source, version, text, structure or relationship methods is called | No relationship, contrary-authority, definition or amendment search, and no limit recording what was not searched (Open question 4). RDA18 cannot pass. |
| 11.1 to 11.5, 11.7, 11.8 | Built | `retrieval.py:360`; `validators.py:119`; `test_research_flow.py` | none |
| 11.6 | Not built | `interpret.py:89` flags a record basis; `retrieval.check_snapshots` ignores it; `ledger.currentness_of` drops the basis | A record-basis unit supports a claim (Open question 3). RDA05 incomplete. |
| 12.1 to 12.6 | Built | `assessing.py:116`, `:248`, `:313` | none |
| 12.7 | Partial | `assessing.py:85` prompt sets the language | Nothing labels an explanation in another language as an explanation. |
| 12.8 | Not built | `DraftAssessment` has no such fields; `build_assessment` leaves `options` empty and sets `output_type` to `legal_research_answer` | No options, alternatives, impact, priority, wording, clause matrix or opinion draft (Open question 5). |
| 13.1 to 13.10 | Built | `legal/assessment/models.py`; `validators.py:347`; `test_legal_assessment_*` | none |
| 13.11 | Built | `migration.py:61`; `test_legal_assessment_migration.py` | The function has no production caller. Stored rows are all version 2. |
| 14.1 to 14.8, 14.10 | Built | `reply.py:97`; `runner.py:359`; `test_held_outcomes_do_not_expose_conclusions_through_the_api` | none |
| 14.9 | Partial | `reply.py` `lawyer_review` text; `release_decision` stored | Honest text and a stored hash. No reviewer path exists; nothing outside `app/research` and `app/legal` reads `LegalAssessmentRevision`. The client is told a review is needed and none can happen. Owned jointly with `professional-agent-runtime` (Open question 10). | The reviewer path is `professional-agent-runtime` Requirement 37 (task 18, blocked on its Open question 19).
| 15.1 to 15.6, 15.9 | Built | `release.py:24`; `api/research.py:184`; `test_research_flow.py`, `test_research_api.py` | none |
| 15.7 | Not built | only caller of `recheck_assessment` is `api/research.py:198` | Nothing rechecks after a review wait or before dispatch. Depends on `professional-agent-runtime`. |
| 15.8 | Not built | `api/research.recheck_assessment` loads the row without a state check | A superseded or stale revision can be rechecked and rewritten. |
| 16.1 to 16.10, 16.12 | Built | `changes.py:116`; `service.py:333`, `:359`; `dependents.py:53`; `workers/service.py:160`; `test_research_flow.py`, `test_research_api.py` | none |
| 16.11 | Not built | `freshness.py` defines `policy_revoked`; no code emits it; `advisory_category.advance` marks nothing | Suspending a category leaves answers current until a recheck. A scope change marks nothing (Open question 2). |
| 17.1 to 17.6, 17.8 | Built | `runner.py:53`, `:359`; `test_duplicate_delivery_of_a_finished_job_does_nothing` | none |
| 17.7 | Partial | `workers/service.py:123` releases a timed-out job | The retry resumes from persisted stages by design, and no research test shows it. |
| 17.9 | Built | `durable-runtime` | none |
| 18.1 to 18.7 | Built | `service.py:411` `plan_view`, `:437` `assessment_view`; `api/research.py:112` to `:182`; `test_research_api.py` | The list has no pagination beyond 50. |
| 19.1 to 19.9 | Built | `services/advisory_category.py`; `api/advisory.py`; `models/advisory.py`; `test_advisory_admission.py` | none |
| 19.10 | Not built | `test_nothing_is_seeded_active` | No template file or loader (Open question 8). |
| 19.11 | Not built | `advisory_category.normalise` fields | No contract family, language, approver scope, generator, validator or prompt versions, dataset and run hashes, or effective and expiry dates. docs/11 names a state `evaluation_required`; the code has `approved_for_pilot` instead. |
| 20.1 to 20.9 | Built | `admission.py:253`, `:303`; `assessing.py:384`; `test_advisory_admission.py` | `issue_families_in_scope` is always `unknown` for a category that lists issue families, so such a category never admits automatically. No issue family labels exist. |
| 20.10 | Not built | none | Nothing ties a model, prompt, validator or playbook change to a category gate rerun. |
| 21.1 | Partial | `admission` is called only from `research/assessing.py` | Personal-agent research only. |
| 21.2, 21.3 | Not built | `release_gate.py` does not call admission; `delegation_service` does not reference categories | No firm narrowing; professional replies do not use categories or assessments (Open question 10). |
| 21.4, 21.5 | Built | category API is operator-only; builder publication is separate | none |
| 22.1 to 22.7 | Not built | `evaluation_evidence` is a list of strings | No datasets, no gate runner, no recorded results. Roadmap tasks 3, 5.4 and 6 (conflict C16: the roadmap runs the gates; this spec builds the typed evidence, tasks 6.1 to 6.5). |
| 23.1 | Partial | `validators.check_legal_citation` fails an unresolved `lawyer_added` anchor | Nothing creates a candidate; the rule holds only because no source exists. |
| 23.2 to 23.8 | Not built | `models.LawyerAddedCitation`, `evidence.LegalEvidenceFact.verified` exist; `ledger.evidence_set` builds Open Alvary facts only | No source table, verification receipt, routes, viewer or exact-review dependency (Open question 9). B21 to B24 cannot pass. |
| 24.1 to 24.8 | Not built | `frontend/src/lib/api.ts` has no research call; no component renders `legal_assessment`, `assessment_stale`, `research_run` or `research_question` | The client cannot start research, answer an `ask_user`, see progress or open a citation (Open questions 1 and 14). `GUARDED_TEXT` promises a check the app cannot start. |
| 25.1 to 25.6 | Built | validators; `core/deployment.py`; `llm/factory.py` refuses the mock in production; `test_prompt_injection_inside_evidence_is_quoted_data` | none |
| 26.1 | Blocked | `scripts/check_open_alvary_contract.py`; `test_alvary_contract_check.py` | No credential. `backend/evidence/open-alvary-public-metadata-2026-11-05.json` records the public contract check (`public_contract_verified: true`) and a 401 for an unauthenticated `/key` probe. No authenticated check is on record. |
| 26.2, 26.3 | Blocked | none | No live retrieve, anchor, currentness or feed checks. The script checks `/openapi.json`, `/quota-policy`, `/key` and `/coverage` only. |
| 26.4 | Built | the script sets `live_research_verified`, `legal_quality_validated` and `release_authorized` false | none |
| 26.5 | Built | `factory.py` | none |
| 26.6 | Not built | none | Datasets and gate runs are roadmap work. |
| 26.7 | Built | approvals never change state; `autonomous_release_enabled` is a predicate | none |
Note for `operations`: `core/capabilities.py` `capability_report` has no legal-corpus entry. The audit of the platform said it did; at HEAD it reports auth, models, worker dispatch, worker OIDC, database, professional substantive responses and documents only.
## Differences from the old spec
1. **REST only.** The old R19.1 and docs/10 list REST and MCP. The adapter uses REST only, as docs/10 requires. MCP is not used.
2. **Routes.** docs/10 proposes `/v1/inquiries/{id}/research-tasks`, `/v1/research-tasks/{id}` and `/v1/assessments/{id}/revisions/{revision}`. The code uses `/v1/matters/{id}/research`, `/research/{plan_id}` and `/assessments/{assessment_id}`. This spec uses the code's routes. Terms: "matter" for "inquiry" and "plan" for "research task".
3. **Category states.** docs/11 names `draft | evaluation_required | active | suspended | retired`. The code has `draft | approved_for_pilot | active | suspended | retired`, with two human gates (pilot entry, activation). This spec uses the code's states because they match old tasks 10.7 and 10.15.
4. **Category fields.** docs/11 lists many more fields (contract family, language, approver, tool versions, dataset hashes, dates). The code has the predicate fields only. Requirement 19.11 states the rule and the gap is recorded.
5. **Template.** The old R23.1 requires `services_contract_notice_options_v1`. The code has no template and, by D36, no seeded scope. This spec keeps the rule (Requirement 19.10) and lists the gap.
6. **Approver.** The old R23.1 requires "authorised platform professional approval". The code accepts any two distinct operators who are not the author. Open question 6.
7. **Interim rule.** The old spec has no rule for "no active category". The code holds every consequential issue (`interim_no_active_category_v1`). This spec states it as Requirement 20.3.
8. **Autonomous release flag.** The old spec does not name `autonomous_release_enabled`. The code uses it as a predicate, and the deployment check forbids it in staging and production. This spec states both.
9. **Issue-family predicate.** The code makes `issue_families_in_scope` `unknown` for any category that lists issue families. The old spec requires pass, fail or unknown with evidence. The code is stricter than useful until issue family labels exist.
10. **Challenge stage.** docs/10 stage 7 (challenge: contrary readings, omitted conditions, rerun focused research) has no separate step in the code. The validators and the single draft stand in. Requirement 10.10 states the rule and the gap.
11. **Quote verification.** The old R19.2 and docs/10 describe verifying quotes against returned text and the canonical anchor. The adapter has `verify_quote`, and the validators do the check on stored text. Requirement 4.4 and 4.5 record both.
12. **Reply text.** The old spec does not say that replies are deterministic. The code writes them without a model. This spec makes it a requirement (14.2) because the steering rule "do not invent" depends on it.
13. **Held conclusions.** The old R21.6 says to wait for the professional. The code stores held conclusions "for the reviewer" and hides them from the client, and no reviewer path exists. Requirement 14.9 states the hand-off.
14. **Steering rules the code does not meet.** "Changes to jurisdiction require reassessment" (Requirement 8.8, 16.11), "withdrawals and changed evidence invalidate dependent recommendations and actions" after a review wait (15.7), "make both document and legal citations inspectable" (24.5), "a policy change restricts running work immediately" for a category suspension (16.11), and "web findings ... are not authority" (not applicable yet). Each has a requirement and a task.
15. **Legal agents.** The old R29 to R38 add work orders and legal agents. They are post-P0 and reuse this pipeline. Nothing here depends on them.
16. **Old task status.** The old `tasks.md` shows 5.1 to 5.13 and 6.13 unchecked although the code implements most of them. This spec's `tasks.md` lists only what remains. Old tasks 5.15 is not built, 5.16 is partly built (admission and the contract; no screening, reading and source integration), and 1.3, 5.17 and 10.11 are blocked on a credential.
17. **Old tasks assigned elsewhere.** Old task 5.11 (viewers, clause-review and opinion presentation) splits: the legal evidence viewer and the assessment presentation are Requirement 24; the private document viewer is `private-documents`. Old tasks 5.4 (correction and jurisdiction-change invalidation tests) and 5.12 (currentness and cursors) map to Requirements 8.8, 16 and 15.
