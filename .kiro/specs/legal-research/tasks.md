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
    - Until this exists, `personal-agent` task for `GUARDED_TEXT` removes the promise (Requirement 24.8).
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
  - [ ] 2.1 Mark assessments and plans stale on a scope change (blocked: open question 2)
    - Add a `scope_changed` kind to `DependencyEvent` and its action. In `inquiry_service.update_inquiry`, when the jurisdiction or topic changed, call `dependents.mark_stale` for the matter and mark its completed plans stale, in the same transaction.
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
  - [ ] 6.1 Record evaluation evidence as typed data (blocked: open question 7)
    - Replace the list of strings with a record holding dataset hash, run hash, gate results per issue family and reviewer. Check it in `activation_blockers`. Needs a migration.
    - _Requirements: 19.11, 22.7_
    - _Old task: 6.13_
  - [ ] 6.2 Require an approver permission (blocked: open question 6)
    - In `advisory_category.record_approval`, require the permission chosen in the answer, and record the approver's scope on the approval.
    - _Requirements: 19.11, 21.5_
    - _Old task: 6.13_
  - [ ] 6.3 Add the missing category fields (blocked: open question 7)
    - Depends on 6.1. Add contract family, supported language, generator, validator and prompt versions, and effective and expiry dates. Include them in the content hash and in `activation_blockers`. Needs a migration.
    - _Requirements: 19.11_
    - _Old task: 5.13_
  - [ ] 6.4 Provide the notice and options template as a draft (blocked: open question 8)
    - Depends on 6.3. Add a loader that creates `services_contract_notice_options_v1` as a draft with no jurisdiction, for an operator to edit. Seed nothing active.
    - _Requirements: 19.10_
    - _Old task: 5.13_
  - [ ] 6.5 Rerun category gates when a version changes
    - Depends on 6.3. Record the generator, validator and prompt versions on each admission decision. Refuse automatic admission when they differ from the category's approved versions.
    - _Requirements: 20.10_
    - _Old task: 5.13, 5.16_
  - [ ] 6.6 Decide how issues get family labels (blocked: open question 15)
    - Per the answer, either document that the first category lists no issue families, or let the planner propose a label that admission can only use to restrict.
    - _Requirements: 20.4_
    - _Old task: 5.13_
- [ ] 7. Connect research to professional agents (blocked: open question 10)
  - [ ] 7.1 Offer admission and recheck as services
    - Define the call a professional release gate makes: evaluate admission for a prepared reply under the firm's narrower policy, and recheck the cited units. Agree it with `professional-agent-runtime`.
    - _Requirements: 21.1, 21.3_
    - _Old task: 5.16_
  - [ ] 7.2 Accept a firm's narrower authority
    - Depends on 7.1. Let `admission.narrower` take a third authority from the firm's delegation policy, so the effective authority is the narrowest of the three. A firm policy cannot add a permission.
    - _Requirements: 21.2, 20.7_
    - _Old task: 5.16, 6.13_
  - [ ] 7.3 Recheck after a review wait and before dispatch
    - Depends on 7.1. Call `release.recheck_assessment` when a review wait ends and immediately before an approved dispatch. A reduced outcome invalidates the review and the pending action.
    - _Requirements: 15.7, 14.9_
    - _Old task: 5.12, 5.16_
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
- [ ] 9. Lawyer-added sources (blocked: open question 9)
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
- [ ] 10. Live verification and activation (blocked: credential)
  - [ ] 10.1 Run the contract checker with the credential (blocked: credential)
    - Run `scripts/check_open_alvary_contract.py` without `--metadata-only`, with `OPEN_ALVARY_API_KEY` set in the environment. Keep the report with its date. Do not create a credential without the owner.
    - _Requirements: 26.1, 26.4_
    - _Old task: 1.3_
  - [ ] 10.2 Add and run read-only live adapter checks (blocked: credential)
    - Depends on 10.1. Using synthetic, non-confidential queries, check `/retrieve`, `/anchors/{id}`, `POST /currentness` and `/changes` against the shapes in `app/legal/open_alvary/models.py`, and record every discrepancy. Do not call the live API from automated tests.
    - _Requirements: 26.2_
    - _Old task: 5.17_
  - [ ] 10.3 Record live readiness evidence (blocked: credential)
    - Depends on 10.2. Record entitlements, coverage, sampled retrieved and anchored text, permitted reuse, the reviewer-approved launch questions and the provider model ids and region. Store the evidence with the existing evidence files.
    - _Requirements: 26.3, 26.5_
    - _Old task: 10.11_
  - [ ] 10.4 Add the legal corpus to the capability report
    - In `core/capabilities.py`, report the adapter state (`disabled_by_flag`, `not_configured`, `ready`) and never claim live access. Agree the field with `operations`.
    - _Requirements: 1.4_
    - _Old task: 1.4_
  - [ ] 10.5 Decide and build how live flags are turned on (blocked: open question 13)
    - Per the answer, change `deployment_errors` or add the switch. Record the approval it needs.
    - _Requirements: 1.8, 26.7_
    - _Old task: 10.11_
- [ ] 11. Close test gaps
  - [ ] 11.1 Label tests with their RDA and B ids
    - Add the scenario id to each test that covers one, using a pytest marker or the docstring, so the roadmap table in `design.md` can be generated.
    - _Requirements: 26.6_
    - _Old task: 10.10_
  - [ ] 11.2 Add the tests listed under "Coverage gaps to close" that need no new behaviour
    - Plan recheck for a `stale` and a `blocked` plan through the API; the assessments list order and limit; a placeholder jurisdiction through the operator API; a run that hits the worker step budget and resumes; B08 named for a mixed request.
    - _Requirements: 7, 16.8, 17.7, 18.3, 19.7, 20.6_
    - _Old task: 10.10_
  - [ ] 11.3 Add Hypothesis tests for the correctness properties
    - Start with properties 3, 4, 6, 9 and 12, which need no new behaviour.
    - _Requirements: 4.5, 10.4, 13.6, 13.8, 15.1, 19.5_
    - _Old task: 5.9_
- [ ] 12. Roadmap: datasets, gates, pilot and activation (roadmap)
  - [ ] 12.1 Prepare the datasets (blocked: open question 8)
    - Version separately: development cases, owner simulations, the frozen 60-case legal release set, the runtime, autonomy and research suites, and at least 30 category contracts with independently checked `ExpectedIssueSets`. Freeze split and family ids, thresholds and exposure rules before any legal tuning.
    - _Requirements: 22.1, 22.2, 22.6_
    - _Old task: 10.12_
  - [ ] 12.2 Run RDA01 to RDA24 and the category gates
    - Depends on 12.1, 10.3, 3.1, 4.2 and 1.4. Run the research and document scenarios, evaluate missed material issues, contrary evidence, anchor fidelity, recommendation support and release decisions, and report per category and issue family.
    - _Requirements: 22.3, 22.4, 26.6_
    - _Old task: 10.10_
  - [ ] 12.3 Review development questions with a qualified reviewer (blocked: open question 8)
    - Depends on 12.1. Use the approved scope and the development split only. Keep the frozen release cases untouched.
    - _Requirements: 22.6_
    - _Old task: 5.5_
  - [ ] 12.4 Run the assisted pilot and approve activation (roadmap; separate human steps)
    - Depends on 12.2 and 6.4. Pilot entry and activation are two approvals by distinct people, each bound to the category's content hash. A critical incident suspends the category.
    - _Requirements: 22.5, 26.7_
    - _Old task: 10.7, 10.14, 10.15_
## Notes
- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions". Tasks marked "(blocked: credential)" wait on an Open Alvary credential.
- Old task IDs (the `_Old task:` lines) refer to the retired `public-platform` spec. Old tasks 5.1, 5.2, 5.8 to 5.10, 5.12 and 5.13 are largely built; only their gaps appear here. Old task 5.16 (integration of admission, screening, readings and added sources into assessment v2) is split between groups 7 and 9 and the screening part belongs to `screening-and-consultation`.
- Old task 5.11 (viewers) splits: the legal evidence viewer and assessment presentation are group 1; the private document viewer belongs to `private-documents`.
- Group 12 mirrors the `roadmap` gates and is listed so that Requirement 22 and 26 have an owner. The datasets are never inputs to prompt or phrasing tuning (steering: evaluation reference boundary).
- Do not call the live Open Alvary API from automated tests or from this spec's drafting. Tasks 10.1 and 10.2 are run by the owner or with the owner's credential.
- This spec's tasks must not depend on group 12 of the old plan (legal agents R29 to R38).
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
        "6.2",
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
        "10.5",
        "11.1",
        "11.2",
        "11.3",
        "12.1"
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
        "12.3"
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
        "10.3"
      ]
    },
    {
      "id": 3,
      "tasks": [
        "1.6",
        "9.5",
        "12.2"
      ]
    },
    {
      "id": 4,
      "tasks": [
        "12.4"
      ]
    }
  ]
}
```
