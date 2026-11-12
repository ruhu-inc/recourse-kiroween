# Design Document
## Overview
This design covers the private record of a client's problem: the matter, its facts and what depends on them. It describes the code as it is at HEAD `d4ea196`, then lists where the code is behind the requirements.
The design has four parts:
1. **Matter.** `POST/GET /v1/inquiries`, the summary, the timeline and `PATCH /v1/inquiries/{id}` read and write one `inquiries` row. `inquiry_service._load_owned` is the only ownership check. A change of jurisdiction or topic runs `_invalidate_dependents` for all keys.
2. **Facts.** One `facts` table, append-only with supersession. A candidate becomes confirmed by the client's `POST /v1/facts/{id}/confirm`. A rejected candidate becomes `superseded`. A correction inserts a new version and supersedes the old one.
3. **Extraction and context.** The personal agent's worker proposes candidate facts with `services/extraction.py`, filters them in `conversation_checkpoint.candidates` and stores them in the reply's commit. `conversation_context` gives the model at most 20 turns and 12,000 characters, with superseded values redacted.
4. **Long-term memory.** Only the facts in part 2 exist. Classes, retrieval, inspection beyond the facts panel, dispute and forgetting are not built. The requirements stay so the gap is visible.
The core rule: every write that changes a value other people or jobs relied on also invalidates those records, in the same transaction. A failure rolls back the lot.
The worker flow that runs extraction, the task commit and the reply belong to `personal-agent` and `durable-runtime`. What a flagged mandate blocks belongs to `consent-and-agent-network`.
## Architecture
### Fact lifecycle
```mermaid
stateDiagram-v2
    [*] --> candidate: extraction (origin extracted)<br/>POST /facts with other origin
    [*] --> confirmed: POST /facts (user_assertion)
    candidate --> confirmed: POST /facts/{id}/confirm
    candidate --> superseded: POST /facts/{id}/reject
    confirmed --> superseded: PATCH /facts/{id} (new version inserted as confirmed)
    superseded --> [*]: kept for audit, never deleted
```
### Sequence: correct a fact
```mermaid
sequenceDiagram
    autonumber
    actor C as Client (web app)
    participant API as Backend API
    participant DB as Cloud SQL
    C->>API: PATCH /v1/facts/{id} {new_value} If-Match: version
    API->>DB: load fact (owner via matter), lock matter, lock fact
    API->>API: check If-Match (428 missing, 412 mismatch or superseded)
    API->>DB: insert new fact (version+1, supersedes_id), old = superseded, matter.revision + 1
    API->>DB: flush (unique supersedes_id guards a concurrent winner)
    API->>DB: _invalidate_dependents: previews stale, mandates re-consent,<br/>reviews invalidated, summary stale, assessments stale + event
    alt any step fails
        API->>DB: rollback everything
        API-->>C: 500 correction_rolled_back
    else all steps pass
        API->>DB: commit once
        API-->>C: 200 new fact
    end
```
### Where memory is read
```mermaid
flowchart LR
    T[Timeline turns] -->|20 turns, 12,000 chars, redact superseded| H[history]
    F[Facts, confirmed only] --> K[confirmed facts dict]
    M[Matter jurisdiction] --> K
    H --> P[Personal agent prepare]
    K --> P
    P -->|candidates filter| N[Candidate facts, same commit as reply]
```
### Lock order
`consent-and-agent-network` defines the global order. This feature always takes lock 1, the matter row (`inquiry_service._load_owned(..., lock=True)`), before any fact, preview, mandate or review row. `correct_fact` then locks the fact row, and `_invalidate_dependents` updates previews, mandates, reviews, the summary and assessments under the matter lock.
## Components and Interfaces
### Endpoints
All endpoints need a signed-in user. Errors use the problem shape `{code, message, retryable, correlation_id}` from `app/core/problem.py`. The HTTP status is the response status and is not in the body. A request body that fails validation returns FastAPI's default 422 `{"detail": [...]}`. Handlers are in `app/api/inquiries.py`.
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `POST /v1/inquiries` | `jurisdiction?`, `topic?`, `conversation_language` (default `en`), `desired_outcome?` | 201 `InquiryResponse`: `id, jurisdiction, topic, conversation_language, desired_outcome, status, revision` | unauthenticated |
| `GET /v1/inquiries` | none | `{matters: [{id, topic, jurisdiction, status, created_at}]}` newest first | unauthenticated |
| `GET /v1/inquiries/{id}/summary` | none | `{inquiry, confirmed_facts[], open_questions[]}` (candidates) | 404 |
| `GET /v1/inquiries/{id}/timeline` | none | `{turns: [{id, role, text, kind, data, seq, created_at}]}` | 404 |
| `PATCH /v1/inquiries/{id}` | body `jurisdiction?`, `topic?`, `desired_outcome?`; header `If-Match?` (revision) | 200 `InquiryResponse` | 400 `invalid_if_match`, 404, 409 `stale_inquiry`, 500 `update_rolled_back` |
| `POST /v1/inquiries/{id}/facts` | `key`, `value`, `origin` (default `user_assertion`) | 201 `FactView` | 404 |
| `POST /v1/facts/{id}/confirm` | none | 200 `FactView` | 404, 409 `stale_fact` |
| `POST /v1/facts/{id}/reject` | none | 200 `FactView` | 404, 409 `stale_fact` |
| `PATCH /v1/facts/{id}` | body `new_value`; header `If-Match` (fact version, required) | 200 `FactView` (the new version) | 404, 412 `precondition_failed`, 428 `if_match_required`, 500 `correction_rolled_back` |
`FactView`: `id, key, value, origin, confirmation_state, version, source_turn_id, source_quote, controlled_key`.
`POST /v1/inquiries/{id}/messages` and the conversation request views belong to `personal-agent`. `GET /v1/inquiries/{id}/timeline` event enrichment (`_enrich_event`) is described in `consent-and-agent-network`. Document-fact routes (`/v1/matters/{id}/document-facts/...`) belong to `private-documents`.
### Services
| Service | Responsibility |
|---|---|
| `app/api/inquiries.py` | HTTP mapping for the endpoints above. Turns `OwnershipError` into 404, `StaleRevisionError` into 409 (matter, confirm, reject) or 412 (correct), `MissingIfMatchError` into 428 and `InvalidationError` into 500. |
| `app/services/inquiry_service.py` | `create_inquiry`, `list_inquiries`, `_load_owned`, `add_turn`, `timeline`, `conversation_context`, `add_fact`, `confirm_fact`, `reject_fact`, `_invalidate_dependents`, `correct_fact`, `current_facts`, `update_inquiry`. The one place that writes matters and facts. |
| `app/services/extraction.py` | `CONTROLLED_KEYS`, `ExtractedFact(s)`, `extract_facts` (BULK role, structured output), `is_controlled`. |
| `app/services/conversation_checkpoint.py` (`candidates`) | Filters proposals: non-empty key, value and quote, quote is a substring of the narrative, no repeat within one extraction. |
| `app/services/conversation_work.py` (`context`, `process`) | Builds `confirmed` facts and history for the model. In one guarded commit it writes the candidate facts with `add_fact(commit=False)` and the agent turn. The step and fencing rules are `personal-agent` and `durable-runtime`. |
| `app/research/dependents.py` (`mark_stale`) | Marks current legal assessments stale, writes the `assessment_stale` event. Called from `_invalidate_dependents` when a `fact_id` is given. Owned by `legal-research`. |
| `app/models/inquiry.py` | `Inquiry`, `Fact` and the `uq_facts_supersedes_id` partial unique index. |
| `app/models/conversation.py` | `ConversationTurn`, `MatterSummary`. |
| `frontend/src/App.tsx` | `reloadMatters`, `openMatter`, `newChat`, `createMatter`, `confirmFact`, `rejectFact`, `correctFact`, `needsJurisdiction`. |
| `frontend/src/components/FactsPanel.tsx`, `JurisdictionConfirmation.tsx`, `AppSidebar.tsx` | The facts panel and sheet, the jurisdiction prompt, the matter list. |
| `frontend/src/lib/matters.ts`, `factLabels.ts`, `api.ts` | `matterTitle`, `openedOn`, readable fact names, the API client with `ApiError`. |
## Data Models
### Inquiry (`inquiries`)
`id`, `owner_user_id` (FK `users`), `jurisdiction` (string 64, null), `topic` (string 128, null), `conversation_language` (string 16, default `en`), `desired_outcome` (text, null), `status` (default `draft`; nothing writes another value), `revision` (integer, default 1), `created_at`, `updated_at`.
### Fact (`facts`)
`id`, `inquiry_id` (FK, indexed), `key` (string 128), `value` (text), `origin` (string 32), `confirmation_state` (string 32, default `candidate`), `supersedes_id` (FK `facts`, null), `source_turn_id` (FK `conversation_turns`, null), `source_quote` (text, null), `controlled_key` (boolean, default true), `source_pointer` (string 255, null; no code sets it), `version` (integer, default 1).
Partial unique index `uq_facts_supersedes_id` on `supersedes_id` where not null: a fact is superseded at most once. No database check limits `origin` or `confirmation_state` to their allowed values. No unique rule limits a key to one current confirmed row.
### ConversationTurn (`conversation_turns`)
`inquiry_id`, `owner_user_id`, `role` (`user | agent | system | event`), `text`, `kind`, `data` (JSON text), `seq` (next integer per matter, taken under the matter lock).
### MatterSummary (`matter_summaries`)
`inquiry_id` (unique), `text`, `stale` (boolean), `revision`. No code writes a row.
### Fact origins and states
| Value | Written by |
|---|---|
| origin `user_assertion` | `add_fact` default (API), `correct_fact` |
| origin `extracted` | `conversation_work.process` through `add_fact` |
| origin `inferred` | nothing in code; the API accepts it |
| origin `peer_claim` | nothing in code; the API accepts it |
| state `candidate` | `add_fact` for any origin but `user_assertion` unless `confirmed=True` |
| state `confirmed` | `add_fact` for `user_assertion`, `confirm_fact`, `correct_fact` (new row) |
| state `superseded` | `reject_fact`, `correct_fact` (old row) |
## Key invariants
| # | Rule | Where the code enforces it |
|---|---|---|
| 1 | Every matter and fact read or write checks the owner. A missing and a foreign row give the same 404. | `inquiry_service._load_owned`; `inquiries.py` (`not_found()` on `OwnershipError`) |
| 2 | The owner comes from the sign-in, never from the body. | `inquiries.create_inquiry` (`principal.user_id`) |
| 3 | A fact's matter is read from the fact row, not from the request. | `confirm_fact`, `reject_fact`, `correct_fact` (`fact.inquiry_id`) |
| 4 | A candidate is never in the confirmed-only view, so it is never shared or matched. | `inquiry_service.current_facts(confirmed_only=True)`; `mandate_service._confirmed_facts` |
| 5 | A superseded fact is in no current view. | `current_facts` (`!= SUPERSEDED`); `conversation_work.context` (confirmed only) |
| 6 | A correction never edits the old row's key, value or provenance. | `correct_fact` (inserts `new`, sets `old.confirmation_state`) |
| 7 | A fact can be superseded once. A concurrent correction fails with 412. | `uq_facts_supersedes_id`; `correct_fact` (`IntegrityError` to `StaleRevisionError`) |
| 8 | `If-Match` is required for a fact correction and checked after the lock. | `correct_fact` (`MissingIfMatchError`, version compare) |
| 9 | Matter lock comes first on every write. | `_load_owned(lock=True)` in `add_turn`, `add_fact`, `confirm_fact`, `reject_fact`, `correct_fact`, `update_inquiry` |
| 10 | Dependent invalidation shares the correction's transaction, and any failure rolls everything back. | `correct_fact` (calls `_invalidate_dependents` before `commit`; `rollback` on `InvalidationError`) |
| 11 | A scope change invalidates all Dependents regardless of key. | `update_inquiry` (`_invalidate_dependents(key=None)`) |
| 12 | Confirming a jurisdiction candidate sets the matter field in the same transaction, and a different existing value is refused. | `confirm_fact` |
| 13 | A candidate must quote the user's own words. | `conversation_checkpoint.candidates` (`quote not in narrative`) |
| 14 | Candidates are written in the same commit as the agent turn. | `conversation_work.process` (`apply`) |
| 15 | History never restores a superseded value. | `inquiry_service.conversation_context` (`[superseded fact]`) |
| 16 | The context is bounded to this matter, this owner, 20 turns and 12,000 characters. | `conversation_context` |
## Correctness Properties
The repo already uses Hypothesis (`backend/.hypothesis`). Each property below is checkable with generated inputs.
### Property 1: Candidate never shared
For any sequence of adds, extractions, confirms, rejects and corrections, a fact that is not in state `confirmed` appears in no confirmed-only view and no disclosure package.
**Validates: Requirements 7.5, 7.6, 9.4, 14.5**
### Property 2: One current version
For any sequence of corrections on one fact chain, concurrent or not, exactly one fact in the chain is non-superseded, and the versions along `supersedes_id` rise by one.
**Validates: Requirements 11.3, 11.4, 12.2, 12.3**
### Property 3: Supersession is append-only
For any correction or rejection, the old row's key, value, origin and provenance are unchanged, and no row is deleted.
**Validates: Requirements 10.2, 11.5, 7.7**
### Property 4: Invalidation completeness
For any correction of key `k` on a matter with previews, mandates, reviews, a summary and assessments, afterwards every dependent that used `k` is stale, flagged or invalidated, and no dependent of another matter changes.
**Validates: Requirements 13.1, 13.2, 13.3, 13.4, 13.5, 13.7**
### Property 5: All or nothing
For any failure injected into any invalidation step, the matter revision, the old fact, the new fact and every dependent are as they were before the request.
**Validates: Requirements 6.4, 13.6**
### Property 6: Scope change reaches all keys
For any change of jurisdiction or topic to a different value, every open preview of the matter is stale and every active mandate with budget left is flagged. For an unchanged value none is.
**Validates: Requirements 6.1, 6.2, 13.8**
### Property 7: Ownership
For any user and any matter or fact id that the user does not own, every endpoint in this feature responds 404 with the same body as for an unknown id and changes nothing.
**Validates: Requirements 2.1, 2.2, 2.3, 2.4**
### Property 8: Quote provenance
For any extraction output, every stored candidate has a non-empty quote that is a substring of the user's message, and no candidate is confirmed by extraction.
**Validates: Requirements 14.3, 14.5**
### Property 9: No resurrection through context
For any superseded value and any history that contains it as a whole word, the assembled context contains `[superseded fact]` and not the value, and has at most 20 turns and 12,000 characters.
**Validates: Requirements 15.2, 15.3**
### Property 10: Forgotten stays forgotten
For any forgotten item, no retrieval, context, summary, checkpoint replay or queued job returns its content. (Not built; the property is the acceptance test for Requirement 23.)
**Validates: Requirements 23.1, 23.2, 23.3**
## Error Handling
| Condition | Response | Raised in |
|---|---|---|
| Matter or fact missing or not the caller's | 404 | `inquiry_service.OwnershipError` |
| Matter PATCH: `If-Match` is not an integer | 400 `invalid_if_match` | `inquiries.update_inquiry` |
| Matter PATCH: `If-Match` differs from the revision | 409 `stale_inquiry` | `inquiry_service.update_inquiry` (`StaleRevisionError`) |
| Matter PATCH: an invalidation step fails | 500 `update_rolled_back` | `InvalidationError` |
| Confirm: fact is superseded | 409 `stale_fact` | `confirm_fact` (`StaleRevisionError`) |
| Confirm: jurisdiction empty, or differs from the saved one | 409 `stale_fact` | `confirm_fact` |
| Reject: fact is not a candidate | 409 `stale_fact` | `reject_fact` |
| Correct: no `If-Match` | 428 `if_match_required` | `MissingIfMatchError` |
| Correct: `If-Match` not an integer, wrong version, fact superseded, concurrent winner, empty jurisdiction | 412 `precondition_failed` | `correct_fact` (`StaleRevisionError`) |
| Correct: an invalidation step fails | 500 `correction_rolled_back` | `InvalidationError` |
| Add fact: any key, value or origin | accepted | `add_fact` (no validation; see gaps) |
The UI shows most errors as text from the failed call. Only a 412 on a correction has special handling in `App.correctFact`: it reloads the matter and shows a notice. A 409 on confirm shows the raw message through `setError`.
## Testing Strategy
### Existing tests mapped to requirements
`pytest --collect-only` with `backend/.venv` collects 41 tests in the five backend files below. The mapping comes from reading them.
| Requirement | Tests |
|---|---|
| 1 Create | `test_api_inquiries.py::test_create_and_summarise_inquiry`, `test_requires_auth` |
| 2 Ownership | `test_api_inquiries.py::test_other_user_cannot_read_summary`, `test_patch_inquiry_rejects_other_user`; `test_inquiry_service.py::test_other_user_cannot_access_inquiry`; `test_matter_memory.py::test_other_user_gets_404_and_sees_no_matters`, `test_thread_cannot_attach_another_users_matter` |
| 3 List, summary, timeline | `test_matter_memory.py::test_timeline_persists_and_matters_are_listed`, `test_network_events_are_persisted_on_the_timeline`; `test_api_inquiries.py::test_create_and_summarise_inquiry` |
| 4 Update | `test_api_inquiries.py::test_patch_inquiry_sets_jurisdiction`; `test_matter_memory.py::test_non_numeric_if_match_on_matter_update_is_a_client_error` |
| 5 Jurisdiction | `test_jurisdiction_dialogue.py` (5 tests: owner confirmation projects, rejection and wrong owner, conflicting candidate, correction updates the matter and rolls back, empty jurisdiction); frontend `jurisdiction-confirmation.test.mjs` (2) |
| 6 Scope change | `test_matter_memory.py::test_changing_matter_topic_or_jurisdiction_invalidates_consent_and_reviews`, `test_unchanged_matter_fields_do_not_invalidate` |
| 7 Fact model | `test_inquiry_service.py::test_user_assertion_is_confirmed_extracted_is_candidate`, `test_confirmed_only_view_excludes_candidates`; `test_matter_memory.py::test_candidate_fact_cannot_be_disclosed_until_confirmed` |
| 8 Add by hand | `test_inquiry_service.py::test_user_assertion_is_confirmed_extracted_is_candidate` (service only; no API test) |
| 9 Confirm | `test_matter_memory.py::test_candidate_fact_cannot_be_disclosed_until_confirmed`; `test_jurisdiction_dialogue.py::test_only_owner_confirmation_projects_candidate_into_matter` |
| 10 Reject | `test_matter_memory.py::test_rejected_candidate_is_gone_and_never_shareable`; `test_jurisdiction_dialogue.py::test_rejection_or_wrong_owner_does_not_set_jurisdiction` |
| 11 Correct | `test_inquiry_service.py::test_correction_supersedes_old_and_excludes_it`, `test_cannot_correct_already_superseded`; `test_api_inquiries.py::test_fact_correction_via_patch`; `test_matter_memory.py::test_patch_requires_if_match_and_supersedes` |
| 12 Concurrency | `test_matter_memory.py::test_concurrent_corrections_with_same_if_match_one_wins`; `test_consent_transactions.py::test_correction_blocks_an_overlapping_send_until_reconsent` |
| 13 Invalidation | `test_matter_memory.py::test_correction_invalidates_every_dependent`, `test_fully_used_mandate_is_not_flagged`, `test_correction_does_not_touch_other_matters_reviews`, `test_failed_invalidation_rolls_back_the_whole_correction`; `test_research_flow.py::test_correcting_an_applied_fact_marks_the_assessment_stale` |
| 14 Extraction | `test_matter_memory.py::test_extraction_yields_discrete_candidates_with_provenance`; `test_conversation_checkpoint.py` (13 tests: extraction commit, rollback, corrupt continuation, proposals not derived from the source) |
| 15 Context | `test_agent_context.py::test_follow_up_loads_only_this_matters_dialogue_after_reopening`, `test_corrected_fact_does_not_return_through_history`, `test_conversation_context_is_bounded_and_owner_scoped`, `test_nested_question_cannot_replace_the_consented_facts` |
| 16 Summary | none (nothing writes a summary) |
| 17 Matters in the app | `frontend/tests/matters.test.mjs` (title and date helpers only) |
| 18 Facts panel | `frontend/tests/facts-panel.test.mjs` (4 tests: sheet opens and confirms, closed panel, narrow screens, order and names) |
| 19 Jurisdiction prompt | `frontend/tests/jurisdiction-confirmation.test.mjs` (2) |
| 20 to 24 Memory | none (not built) |
### Coverage gaps to close
- No API test for `POST /v1/inquiries/{id}/facts` (origin and key handling, 404 for a foreign matter).
- No test that a fact with key `jurisdiction` corrected on a matter whose mandates share other keys flags those mandates (Requirement 5.9).
- No test that a scope change marks assessments stale (Requirement 6.5).
- No HTTP test for 409 `stale_fact` on confirm or reject of the wrong state.
- No test that a second candidate with the same key and value is not proposed, or that two confirmed facts for one key are refused (Requirement 7.9, 14.10).
- No test for 409 `stale_inquiry` (no test mentions the code; the API test covers only the 400 for a non-numeric value).
- No test of `conversation_context` with `before_seq` (Requirement 15.5).
- No frontend test of `openMatter`, `newChat`, `createMatter` or the stale-result guard (Requirements 17.2 to 17.6), or of the 412 notice path in `correctFact` (18.4).
- No test for peer memory poisoning, new-session recall across matters or stale-checkpoint resurrection after forgetting (old task 4.6). The checkpoint tests cover only extraction recovery.
### Correctness properties
The properties are in the top-level "Correctness Properties" section above. Task 9.2 covers them (properties 1 to 9).
## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered). Line numbers are at HEAD `d4ea196`.
| Req | Status | Evidence | Gap |
|---|---|---|---|
| 1.1 to 1.4, 1.6, 1.7 | Built | `inquiries.py:131` `create_inquiry`; `inquiry_service.py:81`; `test_create_and_summarise_inquiry` | none |
| 1.5 | Built | two columns on `Inquiry`; `UpdateInquiryRequest` has no language | none |
| 2.1 to 2.5 | Built | `inquiry_service.py:107` `_load_owned`; each handler maps `OwnershipError` to `not_found()`; `test_other_user_cannot_read_summary` | none |
| 3.1 to 3.3, 3.7 | Built | `inquiries.py:146`, `:164`; `inquiry_service.py:95`, `:458` | none |
| 3.4, 3.5 | Built | `inquiry_service.py:121` `_next_seq`, `:132` `add_turn` (locks the matter) | none |
| 3.6 | Built | `inquiries.py:73` `_enrich_event` | rules in `consent-and-agent-network` |
| 4.1 to 4.4, 4.6, 4.7 | Built | `inquiry_service.py:473` `update_inquiry`; `inquiries.py:213` | none |
| 4.5 | Built | `update_inquiry` skips the check when `expected_revision` is None | The app does not send `If-Match`; open question 6 |
| 4.8 | Built | `correct_fact` (`inquiry.revision += 1`) | none |
| 5.1, 5.2, 5.4, 5.5, 5.6 | Built | `confirm_fact` (`inquiry_service.py:246`), `correct_fact` (`:384`); `test_jurisdiction_dialogue.py` | none |
| 5.3 | Built | `confirm_fact`: `if inquiry.jurisdiction != value` guards the revision bump | none |
| 5.7 | Built | `network.send_peer_message`, `mandate_service.build_package` read the matter | none |
| 5.8 | Partial | The extraction prompt says residence or language alone does not identify governing law; nothing enforces it | Prompt only |
| 5.9 | Partial | `correct_fact` for key `jurisdiction` runs `_invalidate_dependents(key="jurisdiction")`. A preview or mandate that does not list that key is not flagged. The rebuilt hash still refuses a stale grant | Treat a jurisdiction correction as a scope change (task 2.1) |
| 5.10 | Not built | `update_inquiry` writes the matter field only | Open question 8 |
| 6.1, 6.2, 6.3, 6.4 | Built | `update_inquiry` (`scope_changed`, `_invalidate_dependents(key=None)`, `update_rolled_back`); tests at `test_matter_memory.py:476`, `:492` | none |
| 6.5, 6.6 | Not built | `update_inquiry` calls `_invalidate_dependents` with no `fact_id`, so `dependents.mark_stale` is skipped | Open question 9; task 2.2 |
| 7.1 to 7.4, 7.6 | Built | `models/inquiry.py:Fact`; `inquiry_service.py:75` `_initial_state`, `:458` `current_facts` | none |
| 7.2 | Partial | Constants in `inquiry_service.py:36`; no schema, no database check | Validate origin at the API; open question 10 |
| 7.5, 7.7 | Built | `current_facts`; `reject_fact`; `correct_fact` keep rows | none |
| 7.8 | Built | document facts use `DocumentFact` (`documents/service.py`) | none |
| 7.9 | Blocked | no check anywhere; `_confirmed_facts` has no ordering | open question 4 |
| 7.10 | Partial | `origin` is stored and returned; the app shows no origin label | Show origin in the panel (task 5.2) |
| 8.1 to 8.3 | Built | `inquiries.py:242`; `inquiry_service.py:222` | none |
| 8.4, 8.5 | Not built | `AddFactRequest.origin` is a free string; `FactInput.controlled_key` defaults true | Task 3.1; open question 10 |
| 8.6 | Blocked | open question 4 | none |
| 8.7 | Not built | `api.addFact` exists and is unused | Open question 10 |
| 9.1 to 9.3, 9.6 | Built | `inquiry_service.py:246` | none |
| 9.4 | Built | route needs the owner; the worker writes only `add_fact` candidates | none |
| 9.5 | Built | see 5.2 to 5.5 | none |
| 9.7 | Built | no precondition | open question 6 |
| 10.1 to 10.3 | Built | `inquiry_service.py:271`; `test_rejected_candidate_is_gone_and_never_shareable` | none |
| 10.4 | Partial | extraction does not compare with earlier facts, so a rejected value is proposed again on each message that restates it | Task 4.2 |
| 10.5 | Built | no precondition | open question 6 |
| 11.1 to 11.5, 11.7 to 11.9 | Built | `inquiry_service.py:384`; `test_patch_requires_if_match_and_supersedes` | none |
| 11.6 | Partial | lineage is by `supersedes_id`; the new row has no turn, quote or pointer | Copy or point to the original provenance (task 3.3) |
| 12.1 to 12.5 | Built | `uq_facts_supersedes_id`; `correct_fact` re-reads the fact under lock; `test_concurrent_corrections_with_same_if_match_one_wins` | none |
| 13.1 to 13.4, 13.6, 13.7, 13.8 | Built | `inquiry_service.py:288` `_invalidate_dependents`; `test_correction_invalidates_every_dependent`, `test_failed_invalidation_rolls_back_the_whole_correction` | none |
| 13.5 | Built | `dependents.mark_stale`; `test_correcting_an_applied_fact_marks_the_assessment_stale` | covers only assessments that applied the Fact |
| 13.9 | Built | effect checked in `consent-and-agent-network` | none |
| 13.10 | Partial | A queued job under a flagged mandate fails at its next wake. Nothing else is stopped at correction time | Name the owner of queued-step cancel (task 2.3) |
| 13.11 | Built | `confirm_fact`, `reject_fact` do not call `_invalidate_dependents` | none |
| 14.1 | Built | `extraction.py:74` `extract_facts` (`ModelRole.BULK`) | none |
| 14.2 | Partial | The prompt prefers the controlled keys; the code does not reject a catch-all key | Prompt only |
| 14.3, 14.4 | Built | `conversation_checkpoint.py:34` `candidates` | none |
| 14.5, 14.6 | Built | `conversation_work.py:250`, `:283` (`add_fact(commit=False)` inside the guarded commit) | none |
| 14.7 | Built | empty result stores no candidate; `test_extraction_yields_discrete_candidates_with_provenance` | none |
| 14.8 | Partial | prompt rule only; the candidate path is enforced | Prompt only |
| 14.9 | Built | `llm/factory.py` refuses the mock in production | none |
| 14.10 | Not built | `candidates` compares only inside one extraction | Task 4.2 |
| 14.11 | Built | handed to `personal-agent` | none |
| 15.1, 15.2, 15.4, 15.8 | Built | `inquiry_service.py:173` `conversation_context` | none |
| 15.3 | Built | `test_corrected_fact_does_not_return_through_history` | none |
| 15.5 | Built | `before_seq` parameter | no test |
| 15.6 | Built | `conversation_work.py:54` `context` | none |
| 15.7 | Not built | the context has user text, agent text and confirmed facts only | Needs peer claims and sources first (open question 1) |
| 15.9 | Built | context is text; authority is re-checked at the worker | none |
| 16.1, 16.2 | Built | `models/conversation.py:55`; `_invalidate_dependents` step 4 | none |
| 16.3, 16.4, 16.5 | Not built | nothing creates, reads or shows a summary | Open question 7 |
| 17.1, 17.2 | Built | `AppSidebar.tsx`; `App.tsx:233`, `:277` | none |
| 17.3, 17.4, 17.5 | Built | `App.tsx:301` `newChat`, `:315` `createMatter` | no test |
| 17.6 | Built | `selectedMatter.current` guards in `refreshMatter`, `confirmFact`, `send` | no test |
| 17.7, 17.8 | Not built | no screen for language, topic or outcome; `api.setInquiryJurisdiction` is unused | Open questions 5, 11 |
| 18.1, 18.2, 18.8, 18.9 | Built | `FactsPanel.tsx`; `facts-panel.test.mjs` | none |
| 18.3, 18.4, 18.5, 18.6, 18.7 | Built | `App.tsx:375` to `:430` | no test of the 412 path |
| 18.10 | Built | `error` prop in `FactsPanel` | none |
| 18.11 | Partial | `confirmFact` and `rejectFact` call `setError(String(e))`, so the Client sees the raw message | Task 5.1 |
| 19.1 to 19.6 | Built | `JurisdictionConfirmation.tsx`; `App.tsx:636`, `:804`; `jurisdiction-confirmation.test.mjs` | none |
| 19.7 | Not built | with no candidate, the Client cannot state a jurisdiction in the app | Open question 8 |
| 20.1 to 20.3 | Not built | `facts` has no class, sensitivity, retention, applicable date or disputed state | Open question 1 |
| 20.4 | Partial | the only writers are `add_fact` callers; the API accepts any origin | Task 3.1 |
| 20.5, 20.6 | Built | facts are plain rows; no reasoning is stored | none |
| 20.7 | Built | no derived store exists except `MatterSummary` | none |
| 21.1 to 21.4, 21.6, 21.7 | Not built | `app/memory/__init__.py` is empty; no embeddings; pgvector unused | Open questions 1, 2 |
| 21.3 | Partial | reopening a matter loads its turns and facts. No recall from other matters or profile | Open question 1 |
| 21.5 | Built | context is matter-scoped; `test_follow_up_loads_only_this_matters_dialogue_after_reopening` | none |
| 21.8 | Partial | tests cover owner scope, bounded context and correction through history; none for poisoning or resurrection after forgetting | Task 9.3 |
| 22.1 to 22.6 | Not built | no `my-agent/memories` routes; only the facts panel | Open questions 1, 13 |
| 22.7 | Built | `FactsPanel` | none |
| 23.1 to 23.7 | Not built | no delete route, service or UI | Open question 3 |
| 24.1, 24.2 | Partial | `peer_claim` exists as an origin; nothing writes it | Open questions 1, 10 |
| 24.3, 24.4 | Partial | only extraction and the owner's API write facts; the API accepts any origin | Task 3.1 |
| 24.5 | Built | the panel shows the quote of a candidate | none |
| 24.6 | Not built | no hostile peer or document test | Task 9.3 |
### Observed behaviours not stated as requirements
These are true of the code and not worth a criterion today. Each could cause a problem later.
1. `update_inquiry` raises the revision on every call, also when no value changed (`test_unchanged_matter_fields_do_not_invalidate` checks only that nothing is invalidated).
2. `correct_fact` also works on a candidate. The candidate is superseded and a confirmed `user_assertion` takes its place. This is a way to confirm with an edited value, and it is not shown in the UI (the panel offers Correct only on confirmed facts).
3. A correction does not copy `source_turn_id` or `source_quote` to the new row.
4. `Fact.source_pointer` is never set by app code.
5. `create_inquiry` commits one row and writes no timeline entry. `conversation_language` is a free string up to 16 characters and `jurisdiction` up to 64, with no schema length check.
6. `GET /v1/inquiries/{id}/summary` reads the inquiry again after `current_facts`. It is the same ownership check twice.
7. The Matter's `status` stays `draft`.
## Differences from the old spec
1. **One table, not classes.** The old R11.1 and task 4.1 describe profile, matter, task and professional-knowledge partitions with sensitivity, retention and applicable date. The code has one `facts` table per matter. This spec keeps the old rule (Requirements 20 and 21) and marks it Not built.
2. **Supersede, not delete.** The old R11.4 and task 4.4 require forgetting. The code never deletes. A reject keeps the row as `superseded`. This spec states reject as it is (Requirement 10) and keeps forgetting as a separate requirement (23).
3. **No dispute.** Task 4.4 names a dispute control. The code has none. Requirement 22 keeps it and asks the owner (open question 13).
4. **Retrieval.** The old design describes pgvector, BM25 and entity matching. The code passes the matter's last turns and all confirmed facts to the model. Requirement 21 keeps the design. Open question 2 asks whether P0 needs it.
5. **Where invalidation lives.** The old task 4.5 tracks dependency invalidation for "summaries, embeddings, drafts and queued actions". The code does it with direct updates in `_invalidate_dependents`, not a dependency table. There are no embeddings. Queued actions are stopped at their next wake by `consent-and-agent-network` and `durable-runtime`.
6. **Scope change.** The old R02.3 says a jurisdiction change invalidates derived applicability and requires a new retrieval. The code invalidates consent records and reviews, and does not mark assessments stale. This spec requires the old rule (Requirement 6.5, 6.6) and lists the code as the gap.
7. **Revision checks.** The old R02.2 says only "increment the record revision". This spec states the actual checks: optional `If-Match` on the matter, required on a fact correction, none on confirm and reject.
8. **Reject and confirm are criteria.** The old spec has no criterion for either. Requirements 9 and 10 state them, from the code.
9. **Matter list and resume.** The old spec has no criterion for them, only task 2.2's "resume behaviour". Requirements 3 and 17 state them.
10. **Task status.** The old `tasks.md` leaves 2.2, 4.2 and 4.5 unchecked, though the code does most of each. This spec's `tasks.md` lists only work that remains.
11. **Out of scope here.** The old R09.1 and R09.2 (persistent agent, scoped advice), R09.4 (direct chat with a professional), the extraction checkpoint (task 3.8), R22 (fenced commits) and the memory-heavy "My agent" views of task 7.7 belong to `personal-agent`, `consent-and-agent-network`, `durable-runtime` and `professional-agent-runtime`. This spec only keeps the memory and matter parts.
