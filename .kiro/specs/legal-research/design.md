# Design Document
## Overview
This design covers how the platform produces a sourced legal answer for a matter. It states the target contract from `requirements.md`, then distinguishes that contract from current application behavior using symbols and typed contracts. Source-line references below are historical implementation aids only and do not establish current implementation state.
The design has five parts:
1. **Adapter.** `app/legal/open_alvary/` is an async REST v1 client. `build_adapter` returns a handle that is either ready or an explicit blocked state. `egress.ResearchQuery` is the only shape of an outbound search. Errors are typed and never carry query or evidence text. `interpret.py` turns results into required actions.
2. **Research flow.** `app/research/` turns a question into a plan, issues, bounded retrieval, an evidence ledger, a draft, a validated `legal-assessment-2` and a deterministic reply. The model proposes issues, wordings, statements and quotes. Application code decides what leaves, fills every id, hash, range and right, and computes the outcome.
3. **Assessment contract.** `app/legal/assessment/` holds the strict models, the pure validators, the freshness rules and the explicit migration from version 1. It does no I/O.
4. **Admission and activation.** `research/admission.py` evaluates exact request and output boundaries. Every legal-research finding is substantive, including a cited-law explanation or a client-document observation without a recommendation. Automatic release therefore always requires an ACTIVE matching category and an exact request/output-bound `AdviceAdmissionDecision`. For a Professional_Agent, it also requires the current Delegation policy approved by that Professional owner, whether an individual lawyer or firm, with effective scope no broader than the category; missing, invalid or broader policy blocks admission and release. The category-free and policy-free exception belongs only to `professional-agent-runtime` and only for a Service-information-only configuration whose request and exact output are independently validated as non-substantive. `services/advisory_category.py` is the sole operational owner of category lifecycle: qualified, scoped category approvers bind typed evaluation evidence to the current content hash, and one explicit transition emits the receipt consumed by the roadmap. Operator status alone is administration, not professional competence or activation authority.
5. **Maintenance.** The reconcile sweep resumes waits, rechecks evidence-gap plans, reads the change feed and marks answers stale. Fact corrections and document changes mark answers stale in their own transaction.
Three rules shape everything. Authority comes from retrieved, current, permitted sources and from nothing else. The application, never the model, decides outcome, coverage and release. A check can only keep or reduce support; no step adds it.
The lawyer-added source path (Requirement 23) is retained P0 work and must land before M4. The app's research screens (Requirement 24), contrary-authority research (Requirement 10.10), category narrowing for professional agents (Requirement 21), the operational activation receipt (Requirement 19), the held-assessment reviewer handoff (Requirement 26.8) and the live checks (Requirement 26) are not built. They are recorded in "Current state and gaps". Model calls remain task-bound and go through LiteLLM: the selected primary route is Vertex AI `global`; the bulk and fallback routes are EU Bedrock profiles through `eu-north-1`. Every other GCP resource remains in `europe-west1`.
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
| `POST /v1/operator/advisory-categories/{id}/approvals` | `kind`, `statement`, typed `evaluation_record_id`; caller identity comes from auth | 201 approval bound to content and evaluation hashes, with verified qualification and scope snapshot; state unchanged | 404; 409 `category_approval`; 422 |
| `POST /v1/operator/advisory-categories/{id}/transitions` | `target`, `reason`, roadmap approval record id and hash | category plus one `transition_receipt_id` | 404; 409 `category_state` or `category_approval`; 422 `category_invalid` |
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
| `services/advisory_category.py` | Sole owner of qualified approval checks and category lifecycle; target implementation validates typed evaluation and roadmap records and emits the operational transition receipt. Current code implements only the simpler state change. |
| `professional-agent-runtime` Requirement 37 | Consumes a held-assessment review request and owns reviewer assignment, exact-response approval and dispatch; it never supplies evidence or category authority. |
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
### Admission and the operational activation transition
`assessing.validate_with_admission` validates an assessment and, for an `answer` or `answer_partial`, classifies every surviving legal-research finding as substantive and calls `admission.evaluate`. That classification includes cited-law explanations and client-document observations even when they contain no recommendation or application. If an evaluation lacks an ACTIVE matching category, lacks an exact request/output-bound `AdviceAdmissionDecision`, or holds issues for any other false or unknown predicate, the assessor marks the affected issues and findings `review_required` and validates again, so their outcome becomes `lawyer_review`. For a Professional_Agent request, `admission.evaluate` also takes the Professional owner's immutable policy binding and intersects its jurisdictions, topics, claim kinds and recommendation types with the platform category. Missing, invalid, expired or broader policy makes every substantive finding ineligible; individual and firm owners follow the same rule. The decision stored under `validation.release_decision` records the matched category, exact request and output hashes, tri-state predicates, held issues, Professional-owner policy id/revision/hash and effective-scope hash when applicable, and the `AdviceAdmissionDecision` id. Legal research has no category-free or policy-free automatic release path. The separate exception for conclusively validated non-substantive service information is owned by `professional-agent-runtime` Requirements 5.6 and 5.12 and cannot classify any legal-research finding as service information.

`select_category` may select only an ACTIVE category whose concrete scope covers the plan jurisdiction and topic. When no category is active or matching, `interim_no_active_category_v1` holds every substantive finding, not only consequential applications or recommendations. A recheck does not select a more permissive category: it retains the first bound authority, intersects permissions with current authority and accumulates restrictions. A planner label, operator role, confidence score or deployment flag never adds permission. The global release flag is a kill switch after a valid receipt, not a grant.

The admission split is fixed:

| Exact output class | Category state and decision | Legal-research result |
|---|---|---|
| Any substantive legal-research finding for a personal agent | ACTIVE matching category and exact request/output-bound `AdviceAdmissionDecision`; every required predicate passes | Eligible for `answer` or `answer_partial`, subject to all evidence and release checks |
| Any substantive legal-research finding for a Professional_Agent | Same active-category and exact-decision proof, plus the individual or firm Professional owner's current approved Delegation policy; effective authority is the intersection and is no broader than category | Eligible only inside the intersected authority; decision stores owner-policy and effective-scope bindings |
| Any substantive legal-research finding | Category absent, inactive or nonmatching; decision absent or hash-mismatched; owner policy required but absent, invalid, expired or broader; any required predicate false or unknown | Hold the finding and dependent findings/issues as `lawyer_review`; expose no conclusion |
| Conclusively non-substantive service information from a Service-information-only configuration | Not a legal-research finding | Not handled here; only `professional-agent-runtime` Requirements 5.6 and 5.12 may release it after independent request/output-boundary validation |
| Unknown or mixed boundary | No proof that every released part satisfies its path | Hold the unknown/substantive parts; release only independently supported and admitted findings |

The target category lifecycle is one operational state machine owned here:

```mermaid
stateDiagram-v2
    [*] --> draft
    draft --> approved_for_pilot: transition(pilot-entry record + two qualified approvals)
    draft --> retired
    approved_for_pilot --> active: transition(pilot-completion record + typed evaluation + two qualified approvals)
    approved_for_pilot --> retired
    active --> suspended: operator safety action
    active --> retired
    suspended --> active: transition(fresh qualified approvals + current evidence)
    suspended --> retired
```

Approval recording and transition are separate. For every approval, `CategoryApproverAuthority` resolves a stable internal person id to a current verified professional qualification and a recorded review scope that covers the category's jurisdiction, topic and review function. Category authors are excluded. Operator status may authorize administration or immediate suspension, but it does not satisfy competence. `CategoryEvaluationEvidence` is typed and hash-bound; free-text references cannot satisfy activation. `transition_category` consumes the current roadmap pilot-entry or pilot-completion record ids and hashes, validates every bound input in one transaction, changes state and inserts exactly one `CategoryTransitionReceipt`. The roadmap collects that receipt and creates no second activation grant.

The current implementation is narrower and unsafe to activate: `AdvisoryCategoryVersion.evaluation_evidence` is `list[str]`; `record_approval` checks only that the approver differs from the author; `_distinct_approvers` accepts any two user ids; `advance` takes no roadmap record and creates no transition receipt. These are implementation gaps, not accepted alternatives.

Predicates evaluated for every substantive finding under a matched category are `category_active`, `jurisdiction_in_scope`, `topic_in_scope`, `party_role_in_scope`, `issue_families_in_scope`, `required_facts_confirmed`, `required_source_classes_covered`, `request_boundary` and `autonomous_release_enabled`. The output boundary checks claim kind, recommendation type, prohibited phrases, review triggers, currentness and applicability. `unknown` always holds. A cited-law explanation or document observation must pass these checks under the category just as an application or recommendation must. Held status propagates to dependent findings and issues.

### Held-assessment reviewer handoff
A `lawyer_review` outcome persists the full held assessment privately and exposes only its reduced client view. Research emits a `HeldAssessmentReviewRequest` containing the assessment revision id and hash, matter and recipient context, evidence and reading hashes, admission decision id, required reviewer scope, and a recheck token. `professional-agent-runtime` Requirement 37 owns reviewer assignment, exact-response approval and dispatch. Before creating that request, when the wait ends, and immediately before dispatch, this feature owns `recheck_assessment`; any changed source, reading, assessment, authority or output hash invalidates the review and pending action. RDA21, RDA24, M4 and later release gates remain blocked until runtime task 18.3 demonstrates this path. A review never manufactures source support.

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
### AdvisoryCategoryVersion, CategoryEvaluationEvidence, CategoryApproverAuthority, AdvisoryCategoryApproval and CategoryTransitionReceipt
`AdvisoryCategoryVersion`: `category_key`, `version`, `title`, concrete scope (`jurisdictions`, `topic_families`, `issue_families`, `party_roles`, contract family and language), required facts and source classes, source checks, permitted claim kinds and recommendation types, prohibited outputs, review triggers, generator/validator/prompt and producing-pipeline versions, `evaluation_record_id`, effective and expiry dates, `state`, `content_hash`, author and transition timestamps. Unique on `(category_key, version)`.

`CategoryEvaluationEvidence`: `dataset_id`, `dataset_hash`, `run_id`, `run_hash`, per-category and per-issue-family gate results, `producing_pipeline_hash`, stable reviewer id, reviewer qualification and review scope snapshot, `reviewed_at`, `content_hash`. This is immutable typed data; strings in `evaluation_evidence` are a legacy implementation gap and never satisfy activation.

`CategoryApproverAuthority`: stable approver id, current professional-verification record id and revision, qualification, jurisdiction/topic/review-function scope, checked time and hash. It records why an approval was accepted; it does not grant access or publication.

`AdvisoryCategoryApproval`: category version id, approver id, kind, category content hash, evaluation record id and hash, approver-authority snapshot and hash, statement and timestamp. Unique on the category, approver, kind, category hash and evaluation hash. Recording it never changes category state.

`CategoryTransitionReceipt`: immutable idempotent receipt for one successful transition, containing category version, prior and resulting states, category/evaluation/producing-pipeline hashes, roadmap pilot record ids and hashes, qualified approval ids and authority hashes, actor, reason and transition time. It is the sole operational activation receipt consumed by the roadmap and deployment check.

`AdviceAdmissionDecision`: `owner_user_id`, `matter_id`, `plan_id`, `run_number`, kind (`evaluate`, `release_recheck`), bound decision id, category identity and hash, Professional-Agent owner principal when applicable, owner-policy id/revision/hash and validity result, bound category authority, owner-policy authority, effective intersected authority and effective-scope hash, predicates, boundary, per-issue results, finding labels, decision, kill-switch state, exact input and output hashes, producing-pipeline hash, category transition receipt id and note. Personal-agent decisions leave professional-policy fields null; a Professional-Agent substantive decision may not.

### HeldAssessmentReviewRequest
A private handoff record or typed command with `assessment_revision_id`, `assessment_content_hash`, `matter_id`, `recipient_agent_id`, evidence snapshot ids and hashes, document reading ids and hashes, admission decision id, required reviewer scope, `recheck_token`, state and timestamps. Research produces and rechecks it; `professional-agent-runtime` Requirement 37 owns assignment, exact response review and dispatch. No client-facing text is released from this record by research itself.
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
| 17 | Every substantive finding, including a cited-law explanation or client-document observation, needs an ACTIVE matching category and an exact request/output-bound `AdviceAdmissionDecision`; unknown is never permission and labels never grant. The only category-free automatic path is the runtime-owned, independently validated non-substantive service-information exception, which no legal-research finding may use. | Target `admission.select_category`, `evaluate`, `check_boundary`; current `consequential_finding_ids` and interim behavior cover only consequential findings, so the full invariant is not built. |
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
| 28 | A category is data; nothing is seeded; an approval binds current category, evaluation and approver-authority hashes and never changes state. | Target `advisory_category.record_approval`; current code binds only content and excludes the author. |
| 29 | Pilot entry and activation require current typed evidence, concrete scope, qualified scoped approvers and current roadmap records. Operator status alone never satisfies competence. | Target `advisory_category.activation_blockers`, approver authority resolver and transition service; not built. |
| 30 | One explicit transition changes state and emits one immutable receipt. The roadmap consumes it and grants nothing independently. | Target `CategoryTransitionReceipt`; not built. |
| 31 | Every `lawyer_review` assessment enters the runtime Requirement 37 exact reviewer path, and research rechecks it before dispatch. | Target held-assessment handoff and `release.recheck_assessment`; handoff not built. |
| 32 | All research model calls use the task-bound provider and LiteLLM. Vertex uses `global`; EU Bedrock profiles use `eu-north-1`; all other GCP resources use `europe-west1`. | `TaskModelProvider`; `LiteLLMProvider`; model strings are correct, but `Settings.vertex_location` still defaults to `europe-west1`. |
| 33 | A Professional-Agent substantive admission uses the current policy approved by its individual or firm owner and an effective scope no broader than the category. Missing policy holds every substantive finding. No legal-research finding can use the policy-free Service-information-only exception. | target `admission.narrower` and exact `AdviceAdmissionDecision` policy binding; not built |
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
### Property 8: Every substantive finding needs exact active-category admission
For any legal-research run and any surviving finding, including a cited-law explanation, client-document observation, application, commercial suggestion, recommendation or recommended option, automatic release occurs only when an ACTIVE category matches the matter jurisdiction and topic and an `AdviceAdmissionDecision` binds the exact request and output hashes. If the category is absent, inactive or nonmatching, or any required predicate is false or unknown, that finding and every dependent finding or issue are held. No legal-research finding enters the category-free non-substantive service-information path. For any later category edit, suspension, narrowing or expansion, the set of automatically released findings is a subset of the set first admitted.
**Validates: Requirements 20.1, 20.2, 20.3, 20.4, 20.6, 20.7, 20.8, 20.9**
### Property 9: Qualified, hash-bound activation
For any sequence of category edits, evidence records, approvals, suspensions and transition attempts, a move to `approved_for_pilot` or `active` succeeds only when two distinct non-author approvers have current verified qualification and recorded scope covering the category, every approval binds the current category and typed evaluation hashes, the required roadmap record is current, and exactly one transition receipt records the successful move.
**Validates: Requirements 19.4, 19.5, 19.6, 19.7, 19.8, 19.9, 19.12, 19.13**
### Property 10: Idempotent start and finish
For any repeat of `POST .../research` with the same `client_request_id` and input, and any duplicate delivery of a finished job, exactly one plan, one run and one reply turn exist for that run number.
**Validates: Requirements 7.4, 17.5**
### Property 11: Stale marking is complete
For any fact correction, document replacement or feed event naming a source an assessment cites, that assessment is `stale` and has exactly one `assessment_stale` event after the transaction commits. An assessment that does not cite it is unchanged.
**Validates: Requirements 16.4, 16.6, 16.7**
### Property 12: Bounded retrieval
For any plan and any sequence of Open Alvary responses, queries, retrieved bytes, expansions and reformulations never exceed the plan budget, and every issue ends with a completion reason from the closed set.
**Validates: Requirements 10.4, 10.5**
### Property 13: Held assessments cannot bypass review
For any assessment whose outcome is `lawyer_review`, no client-facing release occurs unless the exact assessment and response hashes reach the reviewer path, current evidence is rechecked after the wait and before dispatch, and the exact authorized review still matches every bound input.
**Validates: Requirements 14.9, 15.7, 23.5, 26.8**
### Property 14: Professional-owner narrowing and policy-free boundary
For any substantive legal-research finding produced for an individual-lawyer or firm Professional_Agent, automatic admission and release occur only when the Professional owner's current approved Delegation policy exists, is valid and intersects with the ACTIVE category to an effective scope no broader than that category. Missing, invalid, expired or broader policy holds the finding and its dependants. For any legal-research finding, no policy-free or category-free Service-information-only exception applies; that exception is available only to non-research service information validated by `professional-agent-runtime`.
**Validates: Requirements 20.1, 20.2, 20.3, 21.2, 21.3, 21.6, 21.7**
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
| Approval lacks current qualification/scope, is by the author, or does not bind current typed evidence | 409 `category_approval`; no state change | target `advisory_category.record_approval` |
| Transition lacks the required current roadmap record, qualified approvals or matching hashes | 409 `category_approval` or 422 `category_invalid`; no receipt or state change | target `advisory_category.transition_category` |
| Category state or revision conflicts with the requested edit or transition | 409 `category_state`; no write | `advisory_category.CategoryStateError` |
| Professional-Agent substantive admission lacks a current owner-approved policy, or policy is invalid, expired or broader than category | hold every affected substantive finding as `lawyer_review`; no automatic release | target `admission.narrower` and runtime adapter |
| A policy-free request is presented as legal research or contains a legal-research finding | refuse service-information classification; hold through category admission/review path | admission boundary plus `professional-agent-runtime` service validator |
| Held assessment cannot enter the runtime reviewer path | persist `lawyer_review`, expose no conclusion, mark RDA21/RDA24 blocked; no dispatch | research handoff to `professional-agent-runtime` Requirement 37 |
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
| 14 Outcomes and replies | `test_research_flow.py::test_interim_rule_holds_consequential_findings_for_lawyer_review`; `test_research_api.py::test_held_outcomes_do_not_expose_conclusions_through_the_api`. The interim test covers consequential findings only; it does not prove that category-free cited-law explanations and document observations are held. |
| 15 Recheck | `test_research_flow.py::test_recheck_of_a_released_assessment_catches_a_later_withdrawal`, `test_recheck_wait_leaves_the_stored_assessment_unreleased_as_is`; `test_research_api.py::test_answer_recheck_endpoint_catches_withdrawal`; `test_advisory_admission.py::test_a_suspended_category_invalidates_a_pending_release_at_recheck`, `test_an_unchanged_active_category_stays_admitted_at_recheck` |
| 16 Staleness and feed | `test_legal_assessment_freshness.py` (12); `test_research_flow.py::test_change_feed_marks_snapshots_and_propagates_staleness`, `test_correcting_an_applied_fact_marks_the_assessment_stale`, `test_correcting_a_fact_no_finding_used_leaves_the_assessment_current`, `test_a_changed_document_marks_assessments_citing_it_stale`, `test_an_assessment_that_cannot_be_read_is_not_assumed_unaffected`, `test_unchanged_recheck_run_ends_quietly`; `test_research_units.py::test_change_event_classification_is_conservative`; `test_research_api.py::test_reconcile_sweep_resumes_waits_and_picks_up_published_text`, `test_reconcile_failure_is_isolated` |
| 17 Durable execution | `test_research_flow.py::test_duplicate_delivery_of_a_finished_job_does_nothing`, `test_changed_confirmed_facts_stop_the_run_and_mark_the_plan_stale` |
| 18 Views | `test_research_api.py` (ownership, held outcomes) |
| 19 Category lifecycle | `test_advisory_admission.py`: `test_nothing_is_seeded_active`, `test_lifecycle_needs_distinct_authorised_approvers`, `test_unspecified_or_incomplete_categories_cannot_activate` (9 cases), `test_editing_a_draft_voids_its_approvals`, `test_suspension_is_immediate_and_reactivation_needs_fresh_approvals`, `test_operator_api_walks_the_gates_and_hides_from_everyone_else` |
| 20 Admission | `test_advisory_admission.py`: the interim-rule tests, `test_active_category_with_every_predicate_true_releases_as_answer`, `test_the_activation_flag_still_gates_an_active_category`, `test_an_unknown_predicate_never_becomes_permission`, `test_output_boundary_rejects_what_the_category_does_not_permit` (5 cases), `test_a_planner_label_cannot_grant_what_the_category_does_not_permit`, `test_expanding_a_category_cannot_widen_a_running_task`, `test_narrower_intersects_permissions_and_accumulates_restrictions`, `test_admission_receipt_is_operator_readable`. These tests cover consequential admission and category mechanics, but do not prove Requirements 20.1 to 20.3 for cited-law explanations or document observations without a recommendation. |
| 21 Scope over agents | none |
| 22 Category gates | none (the datasets are roadmap work) |
| 23 Lawyer-added sources | `test_legal_assessment_validators.py` and `legal_assessment_helpers.py` exercise the `lawyer_added` citation in the pure validators only |
| 24 App | none; `frontend/tests` has no research test |
| 25 Verified authority | `test_research_units.py::test_chat_reply_that_states_law_is_replaced_and_marked`, `test_guard_replaces_unsourced_legal_statements` (5), `test_guard_leaves_preparation_help_alone` (3) belong to `personal-agent`; `test_research_flow.py::test_prompt_injection_inside_evidence_is_quoted_data` |
| 26 Live verification | `test_alvary_contract_check.py` (17) tests the checker script against injected fetchers. It makes no live call. |
### Required correction tests
- Generate individual-lawyer and firm Professional_Agent cases with owner policy narrower than category, equal to category, missing, invalid, expired and broader. Assert exact admission only for current subset policies, exact policy/effective-scope bindings in the decision, and `lawyer_review` for every other substantive finding. Generate a Service-information-only policy-free runtime case as the only exception and prove that no legal-research finding enters it. This is Property 14. Research tasks 7.1 and 7.2 now assign these cases; their tests and implementation remain outstanding.
- Generate every substantive finding kind, including cited-law explanations and client-document observations with no application or recommendation. With no ACTIVE matching category, assert that each finding and every dependent issue is held, the client view exposes no conclusion, and an exact `AdviceAdmissionDecision` records the reason. With an ACTIVE matching category, assert release still requires exact request/output/category/validator/pipeline bindings. This is Property 8 and must run at least 100 Hypothesis examples.
- Add a regression showing that no legal-research finding can be relabelled into the runtime-only non-substantive service-information path.
- Generate category edits, suspensions, expired qualifications, out-of-scope approvers and changed evaluation hashes. Verify Property 9 with at least 100 Hypothesis examples and one two-session transition race.
- Test that operator-only status cannot satisfy category competence and that the author cannot approve.
- Test typed evidence decoding, exact category/evaluation/producing-pipeline hash binding, and idempotent creation of one transition receipt.
- Test the held-assessment handoff through `professional-agent-runtime` Requirement 37, including source change during the wait, exact response edit, reviewer authority loss and pre-dispatch recheck. Label the end-to-end cases RDA21 and RDA24.
- Keep lawyer-added-source tests B21 to B24 in P0 and verify candidate isolation, professional verification, rights/currentness expiry and cross-matter denial.

### Coverage gaps to close
- No test proves Professional-owner policy narrowing for both individual and firm agents, missing-policy blocking, exact policy/effective-scope receipt binding, or the Service-information-only policy-free exception boundary (Requirements 21.2, 21.3, 21.6, 21.7). Research tasks 7.1 and 7.2 now use the Professional-owner contract and enumerate the exact cases, but no implementation evidence satisfies them.
- No test proves that cited-law explanations and client-document observations without recommendations are substantive and remain held when no ACTIVE matching category and exact request/output-bound `AdviceAdmissionDecision` exist (Requirements 20.1, 20.2, 20.3).
- No test proves that legal-research findings cannot use the category-free non-substantive service-information exception owned by `professional-agent-runtime` Requirement 5.6.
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
| RDA19 | Supported automatic category | 12.8, 20.1, 20.2, 20.4, 20.8 | `test_active_category_with_every_predicate_true_releases_as_answer` covers the consequential path; no test proves exact category admission for a cited-law explanation or document observation without a recommendation |
| RDA20 | Missing facts, review and gap together | 13.6, 14.7 | validator precedence tests |
| RDA21 | Any substantive strategy, cited-law explanation, document observation or formal opinion without exact active-category admission needs review | 14.9, 20.1, 20.2, 20.3, 20.5, 26.8 | `test_interim_rule_holds_consequential_findings_for_lawyer_review` covers only consequential findings; no cited-law/document-observation regression and no reviewer path |
| RDA22 | Citation validation removes decisive support | 13.8 | `test_fabricated_citations_are_removed_by_the_validators` |
| RDA23 | Feed reset or offline reuse; deleted document resurrected | 16.5, 25.5 | `test_change_feed_marks_snapshots_and_propagates_staleness` (reset not named) |
| RDA24 | Upload-to-opinion journey with review, restart, correction | 7 to 18, 23 | not run |
| B05 | Template lacks jurisdiction or coverage approval | 19.7, 19.10 | `test_unspecified_or_incomplete_categories_cannot_activate` |
| B06 | Substantive cited-law explanation, document observation or strategy mislabelled to evade admission | 20.1, 20.2, 20.5 | `test_a_planner_label_cannot_grant_what_the_category_does_not_permit` covers planner labels; no category-free explanation/observation regression |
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
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered or a credential exists). Evidence uses current symbols and typed contracts. Line numbers below are historical navigation aids only and do not prove that a target contract is implemented.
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
| 14.9 | Partial | `reply.py` writes the `lawyer_review` text and stores the release decision | The held assessment is private and honestly labelled, but no typed request reaches `professional-agent-runtime` Requirement 37. Runtime task 18.3 is not built, so RDA21, RDA24, M4 and later release gates remain blocked. |
| 15.1 to 15.6, 15.9 | Built | `release.py:24`; `api/research.py:184`; `test_research_flow.py`, `test_research_api.py` | none |
| 15.7 | Not built | only caller of `recheck_assessment` is `api/research.py:198` | Nothing rechecks after a review wait or immediately before an approved dispatch (tasks 7.3 and 7.4). Research owns the recheck; runtime Requirement 37 owns the reviewer wait and dispatch. |
| 15.8 | Not built | `api/research.recheck_assessment` loads the row without a state check | A superseded or stale revision can be rechecked and rewritten. |
| 16.1 to 16.10, 16.12 | Built | `changes.py:116`; `service.py:333`, `:359`; `dependents.py:53`; `workers/service.py:160`; `test_research_flow.py`, `test_research_api.py` | none |
| 16.11 | Not built | `freshness.py` defines `policy_revoked`; no code emits it; `advisory_category.advance` marks nothing | Suspending a category leaves answers current until a recheck. A scope change marks nothing (Open question 2). |
| 17.1 to 17.6, 17.8 | Built | `runner.py:53`, `:359`; `test_duplicate_delivery_of_a_finished_job_does_nothing` | none |
| 17.7 | Partial | `workers/service.py:123` releases a timed-out job | The retry resumes from persisted stages by design, and no research test shows it. |
| 17.9 | Built | `durable-runtime` | none |
| 18.1 to 18.7 | Built | `service.py:411` `plan_view`, `:437` `assessment_view`; `api/research.py:112` to `:182`; `test_research_api.py` | The list has no pagination beyond 50. |
| 19.1 to 19.3, 19.7, 19.9, 19.10 | Built | `services/advisory_category.py`; `api/advisory.py`; `models/advisory.py`; `test_advisory_admission.py` | The basic data lifecycle, draft edits, immediate suspension and operator-only visibility exist. |
| 19.4 to 19.6, 19.8, 19.12, 19.13 | Not built | `record_approval` excludes only the author; `_distinct_approvers` accepts any two user ids; `evaluation_evidence` is `list[str]`; `advance` has no roadmap input and writes no transition receipt | No qualified-scope resolver, typed evaluation record, producing-pipeline binding, roadmap-record validation, expiry fields or sole operational receipt (tasks 6.1, 6.2, 6.3, 6.7 and 10.5). The existing service must remain unusable for deployed activation. |
| 19.11 | Not built | `test_nothing_is_seeded_active` | No `services_contract_notice_options_v1` draft template or loader. This is retained P0 scope, but it must remain inactive until the concrete scope and gates pass. |
| 20.1 to 20.3 | Partial | `admission.py:155` `consequential_finding_ids`, `:303` `evaluate`; `test_advisory_admission.py` interim tests | Current `interim_no_active_category_v1` holds consequential applications, commercial suggestions and recommendations, but can leave cited-law explanations and client-document observations category-free. Change classification and admission so every legal-research finding is substantive, every automatic finding needs an ACTIVE matching category and exact request/output-bound decision, and no legal-research finding can use the runtime service-information exception. |
| 20.4 to 20.9 | Partial | `admission.py:253`, `:303`; `assessing.py:384`; `test_advisory_admission.py` | Tri-state predicates, boundary checks, dependency holding, bound authority and receipts exist for the findings current code submits to admission. `issue_families_in_scope` is always `unknown` for a category that lists issue families, and the incomplete substantive classification means the requirements are not met for all findings. |
| 20.10 | Not built | none | Nothing ties a model, prompt, validator or playbook change to a category gate rerun. |
| 21.1 | Partial | `admission` is called only from `research/assessing.py` | Personal-agent research only. |
| 21.2, 21.3, 21.6 | Not built | `release_gate.py` does not call admission; `delegation_service` does not reference categories; `AdviceAdmissionDecision` stores no Professional-owner policy binding | No individual-or-firm owner narrowing, missing-policy block or effective-scope receipt exists. Research tasks 7.1/7.2 and runtime task 7.2 now specify the owner-neutral work and negative cases; implementation remains outstanding. |
| 21.4, 21.5 | Built | category API is operator-only; builder publication is separate | none |
| 21.7 | Partial by separation, not implemented as a positive path | Legal research has no service-information output path, but runtime has no versioned conclusive boundary validator or Service-information-only policy-free classification | Runtime task 14.3 and builder publication tasks must implement the only allowed exception; no legal-research finding may use it. |
| 22.1 to 22.6 | Not built | no dataset manifest or gate runner | The roadmap owns dataset freeze and gate execution; this spec consumes those outputs. |
| 22.7 | Not built | `AdvisoryCategoryVersion.evaluation_evidence` is a list of strings | Typed category, issue-family, reviewer and producing-pipeline evidence does not exist; free text must not activate a category. Task 6.1. |
| 23.1 | Partial | `validators.check_legal_citation` fails an unresolved `lawyer_added` anchor | Nothing creates a candidate; the rule holds only because no source exists. |
| 23.2 to 23.8 | Not built | `models.LawyerAddedCitation` and `evidence.LegalEvidenceFact.verified` exist; `ledger.evidence_set` builds Open Alvary facts only | No source table, verification receipt, routes, viewer or exact-review dependency. This is retained P0 work required before M4; B21 to B24 cannot pass. |
| 24.1 to 24.8 | Not built | `frontend/src/lib/api.ts` has no research call; no component renders `legal_assessment`, `assessment_stale`, `research_run` or `research_question` | The client cannot start research, answer an `ask_user`, see progress or open a citation (Open questions 1 and 14). `GUARDED_TEXT` promises a check the app cannot start. |
| 25.1 to 25.6 | Built | validators; `core/deployment.py`; `llm/factory.py` refuses the mock in production; `test_prompt_injection_inside_evidence_is_quoted_data` | none |
| 26.1 | Blocked | `scripts/check_open_alvary_contract.py`; `test_alvary_contract_check.py` | No credential. `backend/evidence/open-alvary-public-metadata-2026-11-05.json` records the public contract check (`public_contract_verified: true`) and a 401 for an unauthenticated `/key` probe. No authenticated check is on record. |
| 26.2, 26.3 | Blocked | none | No live retrieve, anchor, currentness or feed checks. The script checks `/openapi.json`, `/quota-policy`, `/key` and `/coverage` only. |
| 26.4 | Built | the script sets `live_research_verified`, `legal_quality_validated` and `release_authorized` false | none |
| 26.5 | Built | `factory.py` | none |
| 26.6 | Not built | no gate run | The roadmap owns the datasets and runs the gates; research must supply the typed category evidence and feature tests. |
| 26.7 | Built in part | approval recording and state transition are separate in current code | The four stages are conceptually separate, but no operational transition receipt binds them yet. |
| 26.8 | Not built | no held-assessment handoff to runtime Requirement 37 | RDA21, RDA24, M4 and every later release gate remain blocked until runtime task 18.3 and the research recheck path (tasks 7.3 and 7.4) have evidence. |

### Specification and plan alignment
- Research tasks 7.1 and 7.2 now use "Professional-owner policy", cover individual and firm owners, enumerate missing/invalid/expired/overbroad-policy cases, and require exact policy and effective-scope receipt bindings.
- Runtime task 7.2 consumes the same owner-neutral contract. Builder publication tasks cover the substantive-category publication matrix.
- The policy-free exception remains outside legal research and requires a Service-information-only configuration plus runtime task 14.3's conclusive request/exact-output boundary. The M3 and M4 feeds include the corresponding runtime enforcement and evidence tasks.

These are completed specification and task corrections. The owner-policy narrowing service, receipt bindings, boundary validator and associated tests remain **Not built** or **Partial** as recorded above.

Model-location gap: D39 and locked stack steering select Vertex `global` for `vertex_ai/gemini-3.8-flash` and AWS `eu-north-1` with `bedrock/eu.anthropic.*` profiles. The model strings and AWS default match. `Settings.vertex_location` and comments in `LiteLLMProvider._routing_kwargs` still default to `europe-west1`, so deployment must fail until code and deployment configuration are corrected and live access is recorded. There is no permitted direct provider path around LiteLLM.
## Differences from the old spec
1. **REST only.** The old R19.1 and docs/10 list REST and MCP. The adapter uses REST only, as docs/10 requires. MCP is not used.
2. **Routes.** docs/10 proposes `/v1/inquiries/{id}/research-tasks`, `/v1/research-tasks/{id}` and `/v1/assessments/{id}/revisions/{revision}`. The code uses `/v1/matters/{id}/research`, `/research/{plan_id}` and `/assessments/{assessment_id}`. This spec uses the code's routes. Terms: "matter" for "inquiry" and "plan" for "research task".
3. **Category states.** docs/11 names `draft | evaluation_required | active | suspended | retired`. The code has `draft | approved_for_pilot | active | suspended | retired`, with two human gates (pilot entry, activation). This spec uses the code's states because they match old tasks 10.7 and 10.15.
4. **Category fields.** docs/11 lists many more fields (contract family, language, approver, tool versions, dataset hashes, dates). The code has the predicate fields only. Requirement 19.11 states the rule and the gap is recorded.
5. **Template.** The old R23.1 requires `services_contract_notice_options_v1`. The code has no template and, by D36, no seeded scope. This spec keeps the rule (Requirement 19.10) and lists the gap.
6. **Qualified activation approval.** The target contract requires two distinct non-author qualified category approvers whose verified professional scope covers the category and review function. Operator status alone is insufficient. Current code accepts any two non-author user ids; that is an implementation gap, not an alternative design.
7. **Interim rule.** The old spec has no rule for "no active category". Current code holds consequential applications, commercial suggestions and recommendations through `interim_no_active_category_v1`, but it does not hold every cited-law explanation or client-document observation. Requirement 20 corrects that gap: every legal-research finding is substantive and needs ACTIVE matching-category admission bound to the exact request and output. Category-free automatic release exists only for independently validated non-substantive service information in `professional-agent-runtime`; legal research does not own or use that path.
8. **Release switch and receipt.** `autonomous_release_enabled` is only a kill switch. The target design requires the sole operational `CategoryTransitionReceipt` owned here and matching deployed hashes. Current code has a bare predicate and a deployment check that forbids activation; it has no valid deployed transition path.
9. **Issue-family predicate.** The code makes `issue_families_in_scope` `unknown` for any category that lists issue families. The old spec requires pass, fail or unknown with evidence. The code is stricter than useful until issue family labels exist.
10. **Challenge stage.** docs/10 stage 7 (challenge: contrary readings, omitted conditions, rerun focused research) has no separate step in the code. The validators and the single draft stand in. Requirement 10.10 states the rule and the gap.
11. **Quote verification.** The old R19.2 and docs/10 describe verifying quotes against returned text and the canonical anchor. The adapter has `verify_quote`, and the validators do the check on stored text. Requirement 4.4 and 4.5 record both.
12. **Reply text.** The old spec does not say that replies are deterministic. The code writes them without a model. This spec makes it a requirement (14.2) because the steering rule "do not invent" depends on it.
13. **Held conclusions.** The old R21.6 waits for a professional. Research owns creation and source recheck of the held assessment; `professional-agent-runtime` Requirement 37 owns assignment, exact-response approval and dispatch. Current code hides and stores the held conclusion but does not create that handoff, so RDA21 and RDA24 cannot pass.
14. **Typed evaluation and one activation authority.** Roadmap dataset and pilot records are inputs. This feature owns typed category evidence validation and the single operational transition receipt. The roadmap consumes the receipt and does not create another grant.
15. **Steering rules the code does not meet.** "Changes to jurisdiction require reassessment" (Requirements 8.8 and 16.11), source recheck after review waits (Requirement 15.7), inspectable citations (Requirement 24.5), immediate category restrictions (Requirement 16.11), and qualified hash-bound activation (Requirement 19) all remain gaps.
16. **Lawyer-added sources remain P0.** Requirement 23 and B21 to B24 must land before M4. Legal-agent work is separate post-P0 backlog and does not defer this P0 source path.
17. **Provider locations.** D39 selects Vertex `global` for model calls and EU Bedrock profiles through `eu-north-1`; every other GCP resource stays `europe-west1`. Current Vertex defaults still disagree and must fail closed. All model calls stay task-bound through LiteLLM.
18. **Legal agents.** Old R29 to R38 remain post-P0 backlog. They later reuse this pipeline and `legal-assessment-2`; no P0 task depends on them.
19. **Old task status and ownership.** The feature task list carries remaining implementation only. The roadmap runs package gates; `operations` owns the common evidence-file format and shared live checks; research runs its provider-specific checks and writes them in that format.