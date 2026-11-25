# Implementation Plan
## Overview
This list holds only work that remains. Everything the code already does (see "Current state and gaps" in `design.md`) has no task here. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions". Tasks marked "(blocked: credential)" wait on an Open Alvary credential that only the owner can supply. Tasks marked "(roadmap)" produce data or approvals that the `roadmap` spec schedules; they are listed here so the requirement they serve has an owner.
No task here enables live research, activates a category or approves a pilot as a side effect. Those are separate human steps (Requirement 26.7).
## Tasks
- [ ] 1. Let the client start, follow and read research
  - [ ] 1.1 Add the research calls and types to the app
    - In `frontend/src/lib/api.ts`, add `startResearch`, `getResearch`, `recheckResearch`, `listAssessments`, `getAssessment` and `recheckAssessment` for the six routes in `api/research.py`. Add types for the plan view, the `research-reply-1` payload, the assessment summary and the full assessment. Send a fixed `client_request_id` per attempt.
    - _Requirements: 24.1_
    - _Old task: 5.3_
  - [ ] 1.2 Add the control that starts a sourced check (blocked: open question 1)
    - Depends on 1.1. Per the answer: a button on the matter or an accept step on the agent's offer. Collect the question and the date, or a recorded omission. Do not show the control when the adapter is `blocked` per the coverage block.
    - Until this exists, `personal-agent` task 3.1 changes `GUARDED_TEXT` so it does not promise the check (Requirement 24.8).
    - _Requirements: 24.1, 24.8_
    - _Old task: 5.3_
  - [ ] 1.3 Show plan state, outcomes and the `ask_user` input
    - Depends on 1.1. Render each state and outcome with the reply's message, searched jurisdiction and date, limits and unanswered issues. For `ask_user`, show what is missing, let the client supply it, then call the plan's recheck. For `waiting`, show the wait time.
    - _Requirements: 24.2, 24.3, 24.4, 24.6_
    - _Old task: 5.11_
  - [ ] 1.4 Add the citation viewer (blocked: open question 14)
    - Depends on 1.3. Show the quote, source and version, locator, currentness and applicability, check time, rights and attribution for a legal citation. Open the exact document version and anchor for a document citation, through the `private-documents` viewer route.
    - _Requirements: 24.5, 18.4_
    - _Old task: 5.3, 5.11_
  - [ ] 1.5 Render research events and the recheck control
    - Depends on 1.1. Add `research_question`, `research_run`, `legal_assessment` and `assessment_stale` to the timeline rendering. For a stale assessment say why and offer the assessment recheck.
    - _Requirements: 24.7_
    - _Old task: 5.11_
  - [ ] 1.6 Test the app side
    - Depends on 1.2 to 1.5. Cover starting, the `ask_user` loop, each outcome, a stale assessment and the viewer. Add the tests to `frontend/tests`.
    - _Requirements: 24.1 to 24.8_
    - _Old task: 5.3_
- [ ] 2. Make scope and policy changes reach answers
  - [ ] 2.1 Mark plans stale on a scope change (blocked: open question 2)
    - Depends on `matters-and-memory` task 2.2, which adds the `scope_changed` kind to `DependencyEvent` and calls `dependents.mark_stale` from `update_inquiry`. Here: add the plan-side function that task calls, so the matter's completed plans become stale in the same transaction. Add no second event kind.
    - _Requirements: 8.8, 16.11_
    - _Old task: 5.4_
  - [ ] 2.2 Compare the plan's jurisdiction with the matter's (blocked: open question 2)
    - In `service.require_authority`, and again before the release check in `runner._execute`, refuse when `plan.jurisdiction` differs from the matter's current jurisdiction. The failed run marks the plan stale.
    - _Requirements: 8.7, 8.8_
    - _Old task: 5.4_
  - [ ] 2.3 Mark answers stale when a category is suspended or retired
    - In `advisory_category.advance`, for `suspended` and `retired`, find current revisions whose `advisory_policy_version` or `admission_receipt_ref` names that category and call `propagate_staleness` with a `policy_revoked` event, in the same transaction. Write the `assessment_stale` event once per revision.
    - _Requirements: 16.11, 15.5_
    - _Old task: 5.12, 6.13_
  - [ ] 2.4 Test scope and policy invalidation
    - Depends on 2.1 to 2.3. Cover a jurisdiction change, a topic change, a suspended category, and a retired category, each with a stored assessment and a plan.
    - _Requirements: 8.8, 16.11_
    - _Old task: 5.4_
- [ ] 3. Close the currentness gaps
  - [ ] 3.1 Handle a record-basis `in_force` unit (blocked: open question 3)
    - Keep `basis` in `ledger.currentness_of` and the validator evidence. Per the answer: hold the unit as non-supporting, or allow it with a finding limit and route consequential findings to review.
    - _Requirements: 11.6_
    - _Old task: 5.12_
  - [ ] 3.2 Require proof that an expanded anchor is the same span
    - In `retrieval.expand_context`, accept the fetched anchor only when its `span_hash` equals the snapshot's. Leave the unit incomplete when the anchor carries no hash.
    - _Requirements: 4.6_
    - _Old task: 5.8_
  - [ ] 3.3 Refuse to recheck a non-current assessment
    - In `api/research.recheck_assessment`, answer 409 `research_conflict` when the revision is `stale` or `superseded`, and point the client to the plan recheck.
    - _Requirements: 15.8_
    - _Old task: 5.12_
  - [ ] 3.4 Test the currentness changes
    - Depends on 3.1 to 3.3. Cover a record-basis unit, an anchor without a hash, and a recheck of a superseded revision.
    - _Requirements: 4.6, 11.6, 15.8_
    - _Old task: 5.12_
- [ ] 4. Research context and contrary authority (blocked: open question 4)
  - [ ] 4.1 Record what was not searched
    - Add a limit line to every answer and reply that names the checks not made (relationships, contrary authority, amendment history) until 4.2 exists. Show it in the reply's `limits`.
    - _Requirements: 10.10, 14.7_
    - _Old task: 5.8_
  - [ ] 4.2 Search relationships and citations for cited units
    - Depends on 4.1. For each issue with usable evidence, call `relationships` and `resolve_citation` for the cited sources inside the plan budgets. Preserve what is found as evidence of the same kind. Add a stop reason and tests for contrary authority and amendment (RDA18).
    - _Requirements: 10.10_
    - _Old task: 5.8_
- [ ] 5. Complete the assessment output (blocked: open question 5)
  - [ ] 5.1 Extend the draft contract
    - Add options, alternatives, impact, priority, proposed wording and an output type to `DraftAssessment`, and build them in `build_assessment`. Keep the model without outcome, hash or offset fields.
    - _Requirements: 12.8_
    - _Old task: 5.9_
  - [ ] 5.2 Validate the new parts
    - Depends on 5.1. Check each option and each piece of proposed wording against its supporting findings and related clauses. Drop an option or wording that loses support.
    - _Requirements: 12.8, 13.8_
    - _Old task: 5.9_
  - [ ] 5.3 Label an explanation written in another language
    - In `reply.build_reply` and the assessment view, state when the explanation language differs from the source language and that the explanation is not the source text.
    - _Requirements: 12.7_
    - _Old task: 5.9_
- [ ] 6. Complete the category controls
  - [ ] 6.1 Record evaluation evidence as typed data (decided: open question 7)
    - Decided 2026-11-12. Replace `evaluation_evidence: list[str]` with a typed record holding the dataset hash, run hash, gate results per category and issue family, producing-pipeline hash, reviewer identity and review scope. `activation_blockers` validates the typed record and accepts no free-text evidence string. Needs a migration.
    - The roadmap freezes the datasets and runs the gates (its tasks 3 and 5); this record is what activation reads from them.
    - _Requirements: 19.8, 22.7_
    - _Old task: 6.13_
  - [ ] 6.2 Require qualified category approvers (decided: open question 6)
    - Decided 2026-11-12. In `advisory_category.record_approval`, accept an approval only from a person whose current verified professional qualification and recorded scope cover the category's jurisdiction, topic and review function. Refuse the category author. Operator status alone does not satisfy the check. Add the qualified-scope resolver and record the approver's verified scope on the approval.
    - Bind each approval to the category's current content hash and the exact typed evaluation record hash of task 6.1. An approval changes no state. Two distinct qualified approvers are needed for pilot entry and two for activation (task 6.7 counts them). `_distinct_approvers` accepts any two user ids today.
    - This is the category approval only; the publication sign-off is `professional-agent-builder` task 10.2, a separate grant. The split is owner-approved under D50 and roadmap conflict C10. The approvers' names remain roadmap RM1.
    - Depends on 6.1.
    - _Requirements: 19.4, 21.5_
    - _Old task: 6.13_
  - [ ] 6.3 Add the missing category fields (decided: open question 7)
    - Depends on 6.1. Add contract family, supported language, the qualified approvers and their scope, generator, validator and prompt versions, the evaluation dataset and run hashes, the producing-pipeline hash, and effective and expiry dates. Include them in the content hash and in `activation_blockers`. Needs a migration.
    - _Requirements: 19.12_
    - _Old task: 5.13_
  - [ ] 6.4 Provide the notice and options template as a draft (blocked: open question 8)
    - Depends on 6.3. Add a loader that creates `services_contract_notice_options_v1` as a draft with no jurisdiction, for an operator to edit. Seed nothing active.
    - _Requirements: 19.11_
    - _Old task: 5.13_
  - [ ] 6.5 Rerun category gates when a version changes
    - Depends on 6.3. Record the generator, validator and prompt versions on each admission decision. Refuse automatic admission when they differ from the category's approved versions.
    - _Requirements: 20.10_
    - _Old task: 5.13, 5.16_
  - [ ] 6.6 Decide how issues get family labels (blocked: open question 15)
    - Per the answer, either document that the first category lists no issue families, or let the planner propose a label that admission can only use to restrict.
    - _Requirements: 20.4_
    - _Old task: 5.13_
  - [ ] 6.7 Move a category only by an operational transition with a receipt (decided: open question 13)
    - Depends on 6.1, 6.2 and 6.3. In `advisory_category.advance`, `approved_for_pilot` needs the current roadmap pilot-entry approval record and two distinct qualified pilot-entry approvals for the exact hashes; `active` needs the current roadmap pilot-completion record and two distinct qualified activation approvals for the exact category and evaluation hashes. After a suspension, only approvals recorded after it count, and reactivation needs fresh approvals.
    - M3 implements and fixture-tests this mechanism only. M3 must not create a live `approved_for_pilot` or `active` transition; the first requires the later M6 pilot-entry approval, and ACTIVE remains the M7 human-gated operation.
    - On success, write one transition receipt that names the roadmap approval record ids, the qualified approvers and their verified scopes, the category hash, evaluation hash, producing-pipeline hash, prior state and resulting state. This receipt is the only activation grant: the roadmap collects it (its task 6.3) and creates none of its own.
    - Show categories and admission receipts only to an operator or an authorised qualified approver; answer 404 to anyone else.
    - Until this exists the current service must stay unusable for a deployed activation.
    - _Requirements: 19.5, 19.6, 19.9, 19.10, 26.7_
    - _Old task: 6.13_
- [ ] 7. Connect research to professional agents (decided: open question 10)
  - [ ] 7.1 Offer admission and recheck as services
    - Decided 2026-11-12: a professional substantive automatic release consumes `legal-assessment-2` and the active-category admission of Requirements 20 and 21, with exact request and output boundary validation. Define and build the call a professional release gate makes: evaluate admission for a prepared reply under the current Delegation policy approved by the Professional owner, whether an individual lawyer or firm, bound to the exact request, output, owner-policy, effective-scope, validator, category and producing-pipeline hashes, and recheck the cited units.
    - Missing, invalid, expired or overbroad Professional-owner policy makes every substantive finding ineligible and returns a typed hold/review decision; it never falls through to category authority alone. The policy-free exception is outside legal-research: only `professional-agent-runtime` may use it, only for a configuration conclusively limited to non-substantive service information, and never for a legal-research finding or substantive scope.
    - These services land before `professional-agent-runtime` wires category admission (roadmap Requirement 3.7).
    - _Requirements: 21.1, 21.2, 21.3, 21.6, 21.7_
    - _Old task: 5.16_
  - [ ] 7.2 Intersect the Professional owner's narrower authority
    - Depends on 7.1. Let `admission.narrower` take the current immutable Delegation-policy binding approved by the Professional owner for an individual lawyer or firm agent. Compute effective authority as the intersection of the platform category, the request/admission boundary and that owner policy across jurisdictions, topics, claim kinds and recommendation types. The owner policy can only narrow and can never add permission.
    - Refuse substantive admission when the policy is missing, invalid, expired or broader than the category, with typed reasons and no eligible substantive finding. Store the owner-policy id, revision and hash and the effective-scope hash in the admission decision so a later recheck can detect change.
    - Add individual and firm cases for a narrower policy, equal policy, missing policy, invalid policy, expired policy and overbroad policy. Add a policy-free non-substantive Service-information-only case that is explicitly not handled by this service and must use `professional-agent-runtime`'s independent request/exact-output boundary path; prove the same request cannot carry any legal-research finding through that exception.
    - _Requirements: 20.7, 21.2, 21.3, 21.6, 21.7_
    - _Old task: 5.16, 6.13_
  - [ ] 7.3 Recheck after a review wait and before dispatch
    - Depends on 7.1. Call `release.recheck_assessment` when a review wait ends and immediately before an approved dispatch. Any changed source, reading, assessment, authority or output hash, or a reduced outcome, invalidates the review and the pending action.
    - _Requirements: 15.7, 14.9_
    - _Old task: 5.12, 5.16_
  - [ ] 7.4 Hand a held assessment to the exact reviewer path
    - Depends on 7.3. When an outcome is `lawyer_review`, keep the full held assessment private, expose only its reduced client view, and emit a `HeldAssessmentReviewRequest` that carries the assessment revision id and hash, the matter and recipient context, the evidence and reading hashes, the admission decision id, the required reviewer scope and a recheck token. `professional-agent-runtime` Requirement 37 (its task 18) owns reviewer assignment, exact-response approval and dispatch.
    - Recheck before creating the request, when the wait ends, and immediately before dispatch (task 7.3). A review never manufactures source support.
    - RDA21, RDA24, M4 and every later release gate stay blocked until this handoff and `professional-agent-runtime` task 18.3 have evidence.
    - _Requirements: 14.9, 15.7, 26.8_
    - _Old task: 5.16, 8.9_
- [ ] 8. Harden the adapter and the egress
  - [ ] 8.1 Use POST variants when Open Alvary provides them (blocked: open question 12)
    - Add body-based `retrieve` and `search_text` calls and use them for research queries, so the query is not in a URL. Keep GET for tests of the old shape.
    - _Requirements: 6.10_
    - _Old task: 5.1_
  - [ ] 8.2 Read per-unit rights from Open Alvary (blocked: open question 11)
    - Read the `rights` object for cache, quote, translate and export. Treat `unknown` as not allowed. Replace the licence guesses in `ledger.derive_rights`.
    - _Requirements: 5.6_
    - _Old task: 5.1_
  - [ ] 8.3 Share the throttle across runs
    - Hold the send-time window in one place per process (or per deployment through the database) so overlapping runs share the requests-per-minute limit. Build the client once per run as today.
    - _Requirements: 2.10_
    - _Old task: 5.1_
  - [ ] 8.4 Test the query heuristics against their limits
    - Add cases for a lower-case name, an unconfirmed private fact and a mixed-case company name, and decide in each whether to refuse or to record the limit. Add a Hypothesis test for property 1.
    - _Requirements: 6.4, 6.10_
    - _Old task: 5.8_
  - [ ] 8.5 Remove or use `verify_quote` and `find_quote_byte_range`
    - Either delete the two helpers and their tests, or have `assessing._span` use `find_quote_byte_range`, so there is one implementation of the byte-range rule.
    - _Requirements: 4.4, 4.5_
    - _Old task: 5.1_
- [ ] 9. Lawyer-added sources (retained P0 scope; open question 9 chooses the route and reviewer-role shape only)
  - [ ] 9.1 Add the source tables and models
    - Add `LawyerAddedSourceVersion` (states `candidate`, `needs_verification`, `verified`, `restricted`, `superseded`, `withdrawn`), the verification receipt, and snapshots with the immutable original hash and anchors. Add a migration.
    - _Requirements: 23.1, 23.2, 23.3_
    - _Old task: 5.15_
  - [ ] 9.2 Add the candidate, verify and restrict services
    - Depends on 9.1. Require a qualified professional role and matter access. Keep verification apart from assessment approval. Refuse a model-written attestation and any URL fetch. Use the document pipeline's scanning for uploads.
    - _Requirements: 23.1, 23.2, 23.4, 23.8_
    - _Old task: 5.15_
  - [ ] 9.3 Add the routes
    - Depends on 9.2. Add `POST /v1/inquiries/{id}/legal-source-candidates`, `POST /v1/legal-sources/{id}/versions/{version}/verify`, `.../restrict` and the anchor view, all idempotent and revision-checked, with 404 for foreign ids.
    - _Requirements: 23.2, 23.7_
    - _Old task: 5.15_
  - [ ] 9.4 Build lawyer-added evidence into the validator set
    - Depends on 9.2. Make `ledger.evidence_set` return verified, unexpired `lawyer_added` facts. Check the receipt, expiry and access before release. Hold any assessment that relies on one until an exact review exists. Claim no change-feed coverage for them.
    - _Requirements: 23.5, 23.6_
    - _Old task: 5.15, 5.16_
  - [ ] 9.5 Add the viewer, the export line and the tests for B21 to B24
    - Depends on 9.3 and 9.4. Show "Source added and verified by [professional], checked [date], for [scope]". Enforce recipient rights and matter isolation. Test the four scenarios.
    - _Requirements: 23.7, 23.8_
    - _Old task: 5.15_
- [ ] 10. Live verification and activation
  - [x] 10.1 Run the contract checker with the credential
    - Done 2026-11-20: `backend/evidence/gate-4.1-open-alvary-2026-11-20.json`.
    - Run `scripts/check_open_alvary_contract.py` without `--metadata-only`, with `OPEN_ALVARY_API_KEY` set in the environment. Keep the report with its date. Do not create a credential without the owner.
    - _Requirements: 26.1, 26.4_
    - _Old task: 1.3_
  - [x] 10.2 Add and run read-only live adapter checks
    - Done 2026-11-25: `scripts/check_open_alvary_adapter.py`; `backend/evidence/gate-4.2-open-alvary-adapter-2026-11-25.json` (33 checks, no discrepancies). Discrepancies found on the way were fixed in the client models; suggestions for Open Alvary are in `docs/handoff/open-alvary-api-suggestions-2026-11-25.md`.
    - Depends on 10.1. Using synthetic, non-confidential queries, check `/retrieve`, `/anchors/{id}`, `POST /currentness` and `/changes` against the shapes in `app/legal/open_alvary/models.py`, and record every discrepancy. Do not call the live API from automated tests.
    - _Requirements: 26.2_
    - _Old task: 5.17_
  - [ ] 10.3 Record live readiness evidence (blocked: credential)
    - Depends on 10.2. Record entitlements, coverage, sampled retrieved and anchored text, permitted reuse, the reviewer-approved launch questions and the provider model ids and region. Write the evidence as a dated file in the format of `operations` Requirement 24 (task 12.1); `roadmap` task 4.2 reads it for the M4 gate (conflict C18).
    - _Requirements: 26.3, 26.5_
    - _Old task: 10.11_
  - [ ] 10.4 Add the legal corpus to the capability report
    - In `core/capabilities.py`, report the adapter state (`disabled_by_flag`, `not_configured`, `ready`) and never claim live access. Agree the field with `operations`.
    - _Requirements: 1.4_
    - _Old task: 1.4_
  - [ ] 10.5 Accept a live capability only from a matching receipt (decided: open question 13)
    - Changed 2026-11-25 by the owner: this applies to `alvary_handoff_enabled` and `autonomous_release_enabled` only. Open Alvary publishes only reviewed texts, so `live_legal_corpus_enabled` needs only its key in a deployed environment (`core/deployment.py`, Requirement 1.8).
    - Decided 2026-11-12: no environment flag, operator status or recording need grants release. Keep `live_legal_corpus_enabled`, `alvary_handoff_enabled` and `autonomous_release_enabled` off in a deployed environment until their separate recorded gates pass. Change `deployment_errors` (with `operations` Requirement 5.3) so a gated capability is accepted only for the exact deployment and category hashes named by the operational receipt of task 6.7, and keep the release switch off for every category without a current matching receipt.
    - Needs: 6.7.
    - _Requirements: 1.8, 19.13, 26.7_
    - _Old task: 10.11_
- [ ] 11. Close test gaps
  - [ ] 11.1 Label tests with their RDA and B ids
    - Add the scenario id to each test that covers one, using a pytest marker or the docstring, so the roadmap table in `design.md` can be generated.
    - _Requirements: 26.6_
    - _Old task: 10.10_
  - [ ] 11.2 Add the tests listed under "Coverage gaps to close" that need no new behaviour
    - Plan recheck for a `stale` and a `blocked` plan through the API; the assessments list order and limit; a placeholder jurisdiction through the operator API; a run that hits the worker step budget and resumes; B08 named for a mixed request.
    - _Requirements: 7, 16.8, 17.7, 18.3, 19.8, 20.6_
    - _Old task: 10.10_
  - [ ] 11.3 Add Hypothesis tests for the correctness properties
    - Start with properties 3, 4, 6, 9 and 12, which need no new behaviour.
    - _Requirements: 4.5, 10.4, 13.6, 13.8, 15.1, 19.5_
    - _Old task: 5.9_
## Notes
- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions". Tasks marked "(blocked: credential)" wait on an Open Alvary credential.
- Old task IDs (the `_Old task:` lines) refer to the retired `public-platform` spec. Old tasks 5.1, 5.2, 5.8 to 5.10, 5.12 and 5.13 are largely built; only their gaps appear here. Old task 5.16 (integration of admission, screening, readings and added sources into assessment v2) is split between groups 7 and 9 and the screening part belongs to `screening-and-consultation`.
- Old task 5.11 (viewers) splits: the legal evidence viewer and assessment presentation are group 1; the private document viewer belongs to `private-documents`.
- Datasets, scenario runs, the assisted pilot and activation are owned by `roadmap` (conflict C16): tasks 3.1 to 3.6 (datasets), 3.2 and 3.3 (topic choice and development-question review, which was this spec's old task 12.3), 4.2 (live checks), 5.2 to 5.5 (scenario runs) and 6.1 to 6.3 (approvals). Requirements 22 and 26.6 to 26.7 are met there; this spec builds the typed evidence and category fields (6.1 to 6.5), the live-check scripts (10.1 to 10.5) and the labelled tests (11.1 to 11.3). The datasets are never inputs to prompt or phrasing tuning (steering: evaluation reference boundary).
- Do not call the live Open Alvary API from automated tests or from this spec's drafting. Tasks 10.1 and 10.2 are run by the owner or with the owner's credential.
- This spec's tasks must not depend on group 12 of the old plan (legal agents R29 to R38).
- Open questions 6, 7, 10 and 13 were decided on 2026-11-12, so tasks 6.1 to 6.3, 6.7, group 7 and 10.5 are not blocked. Task 6.7 builds and tests the sole category transition mechanism in M3 without moving a live category; after the separate pilot-entry approval it produces the `approved_for_pilot` receipt required before roadmap task 6.2, and after pilot completion it can produce the ACTIVE receipt for M7. D50/C10's publication-sign-off and category-transition ownership split is owner-approved.
- Group 9 is retained P0 scope and must be built before M4. Task 7.4 with `professional-agent-runtime` task 18 is the held-assessment reviewer path that RDA21 and RDA24 need.
## Task Dependency Graph
Tasks in a wave can start once every task in earlier waves they depend on is complete. Blocked tasks stay in the graph and still wait on their open question or credential.
```json
{
  "waves": [
    {
      "id": 0,
      "tasks": [
        "1.1",
        "2.1",
        "2.2",
        "2.3",
        "3.1",
        "3.2",
        "3.3",
        "4.1",
        "5.1",
        "5.3",
        "6.1",
        "6.6",
        "7.1",
        "8.1",
        "8.2",
        "8.3",
        "8.4",
        "8.5",
        "9.1",
        "10.1",
        "10.4",
        "11.1",
        "11.2",
        "11.3"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "1.2",
        "1.3",
        "1.5",
        "2.4",
        "3.4",
        "4.2",
        "5.2",
        "6.3",
        "7.2",
        "7.3",
        "9.2",
        "10.2",
        "6.2"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "1.4",
        "6.4",
        "6.5",
        "9.3",
        "9.4",
        "10.3",
        "6.7",
        "7.4"
      ]
    },
    {
      "id": 3,
      "tasks": [
        "1.6",
        "9.5",
        "10.5"
      ]
    }
  ]
}
```
