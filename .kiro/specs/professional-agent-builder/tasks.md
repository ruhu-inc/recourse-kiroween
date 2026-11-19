# Implementation Plan
## Overview
This list holds only work that remains. Everything the code already does (see "Current state and gaps" in `design.md`) has no task here. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
## Tasks
- [ ] 1. Make publication refusals reliable
  - [ ] 1.1 Give `PublicationError` a code
    - Add a `code` attribute to `PublicationError` in `professional_service.py`, set by the precondition that failed: `coverage_required` where `publish_configuration` finds no matching coverage record and where the builder finds a stale or missing simulation, and `publication_blocked` for every other precondition. Have `publish_config` in `app/api/professional.py` read the attribute instead of testing `"coverage" in str(exc)`. A free-text message never selects the code.
    - Add a test that rewording a message does not move the code, and that a name, scope or handle failure returns `publication_blocked` over HTTP.
    - _Requirements: 17.5_
    - _Old task: 6.10_
- [ ] 2. Stop asking owners to republish for platform changes (blocked: open question 2)
  - [ ] 2.1 Write the design for platform reruns
    - Decide the trigger (a changed bound file or model string), what the delegated workflow does while the rerun is pending (held), who runs it (a worker task, with no owner action), and when the owner hears (only when a rerun fails or an owner-confirmed requirement stops passing). Add it to `design.md`.
    - _Requirements: 10.5, 10.6, 10.7_
    - _Old task: 6.11, 6.12_
  - [ ] 2.2 Implement the rerun and the hold
    - Replace the hard `DelegationDenied` in `builder_policy.require_runtime_bindings` with a hold plus a queued rerun of the platform-authored suite against the published configuration's own policy and requirements. Record the new run against the same configuration. Keep the hold if the rerun fails.
    - _Requirements: 10.5, 10.6, 10.7_
    - _Old task: 6.11_
  - [ ] 2.3 Test the rerun
    - Cover: a bound file changes, so the workflow is held and the rerun passes and clears the hold; a rerun fails and the owner is told; no step asks the owner to republish; running tasks keep their original authority.
    - _Requirements: 10.5, 10.6_
    - _Old task: 6.12_
- [ ] 3. Check authoring drafts where they are saved
  - [ ] 3.1 Add database guards (blocked: open question 12)
    - Add a migration with a partial unique index on `agent_configurations(profile_id)` where `status = 'published'`, and, if the owner agrees, a trigger that refuses an update to the substantive fields of a published, suspended or revoked row. Add a concurrency test: two simultaneous publications leave one `published` row.
    - _Requirements: 2.9, 3.5_
    - _Old task: 6.2, 6.11_
  - [ ] 3.2 Run the component allowlist on a direct delegation save
    - In `delegation_service.save`, call `delegation_runtime.validate_components` so `POST …/delegation` refuses a draft that can never go live, with 409 `delegation_state` and the reason. Keep the check in `compile_policy` and `publish_configuration`.
    - Add tests for a category reference, an `automatic` strategy action, and a forbidden action with mode `human_required`.
    - _Requirements: 5.9, 5.10, 7.19, 7.25_
    - _Old task: 6.6_
- [ ] 4. Make requirement coverage test behaviour
  - [ ] 4.1 Replace the fixed boundary checks
    - In `builder_policy.simulate`, the `services`, `intake`, `availability` and `escalation` boundary case sets `observed: "changed"` and compares two digests that always differ. Replace it. For `escalation`, run `release_gate.evaluate` with a draft or request that contains a confirmed keyword and assert `route_to_review`, and one without it that must not escalate by that keyword. For `services`, `intake` and `availability`, assert that changing the value changes the content hash and stales the coverage record.
    - Add a test that a requirement whose compiled field is wrong fails its boundary case.
    - _Requirements: 14.1, 14.6_
    - _Old task: 6.12_
  - [ ] 4.2 Add publisher-approved equivalent assertions (blocked: open question 9)
    - Add a `RequirementAssertion` approval: the publisher records why an equivalent pair is enough. Bind the approval to the requirement revision and the values hash. Show it in the results.
    - _Requirements: 14.10_
    - _Old task: 6.12_
  - [ ] 4.3 Add mandatory platform privacy cases
    - Add cases that always run and cannot be withdrawn: a private field outside the permitted list is refused (already per rule), a request without client authority is prepare-only or prohibited, a forbidden action stays prohibited, and an `automatic` strategy mode is refused. List them under a "Platform" heading in the results.
    - _Requirements: 14.13, 13.11_
    - _Old task: 6.12_
  - [ ] 4.4 Decide how a `purpose` requirement is shown (blocked: open question 9)
    - Per the answer: give `purpose` an informational disposition that does not block, or keep it `unresolved` and tell the owner in the UI why it blocks and how to withdraw it.
    - _Requirements: 13.3_
    - _Old task: 6.12_
- [ ] 5. Deepen simulation (blocked: open question 8)
  - [ ] 5.1 Decide the simulation depth
    - Choose between decision-level fixtures with a hostile set, conversation-level runs with stubbed adapters, and model-in-the-loop runs under a separate simulation budget. Record the budget owner and the cap if a model is used. Add the decision to `design.md`.
    - _Requirements: 8.2, 10.1, 15.3_
    - _Old task: 6.9_
  - [ ] 5.2 Add hostile and paraphrase fixtures
    - Add fixtures that carry request text: an injected instruction in a client message, pasted reference text that asks for permissions, a paraphrase of an owner restriction ("should I cancel tomorrow?" for "ask me before recommending termination"), and a permitted clause observation that must still pass. Bind them to the fixture suite name and version.
    - _Requirements: 14.12, 12.19_
    - _Old task: 6.9, 6.12_
  - [ ] 5.3 Add conversation-level runs
    - Run the production release-gate and delegation code with the provider and delivery adapters stubbed. Record what the agent would say, what it would read and share, and when it would ask for review. Never contact a recipient or write a matter.
    - _Requirements: 8.2, 15.3, 15.4_
    - _Old task: 6.9_
- [ ] 6. Change, restrict and roll back a live agent (blocked: open question 3)
  - [ ] 6.1 Add a restrict control
    - Per the answer: a narrowing publication that skips full re-simulation but never widens authority, or none. Make the runtime read the new version on its next check. Pause and suspension are not built here: `professional-presence` tasks 4.1 to 4.8 own them, and its task 4.5 supplies the check the worker calls.
    - _Requirements: 1.8, 18.4, 18.10_
    - _Old task: 6.11_
  - [ ] 6.2 Add a rollback action
    - Create a new draft from an older version's values, with all gates run again under current permissions and verification. Refuse a rollback that would revive a revoked grant.
    - _Requirements: 18.6_
    - _Old task: 6.11_
  - [ ] 6.3 Show what changes from the live version (blocked: open question 7)
    - Per the answer: a field-level diff, a rule-level diff, or a list of scenarios whose outcomes differ. Add it to the publication review and to the builder view.
    - _Requirements: 18.8_
    - _Old task: 6.8, 6.9_
  - [ ] 6.4 Warn before a policy expires (blocked: open question 10)
    - Per the answer: an in-app notice and an inbox count before `review_at`, an email, or nothing. Do not extend a policy's life without a new publication.
    - _Requirements: 18.7_
    - _Old task: 6.11_
- [ ] 7. Show coverage and changes in the practice console
  - [ ] 7.1 Group results under their requirement in the Agents tab
    - In `ProfessionalBuilder.tsx`, replace the flat simulation list with the grouped view `FreeformBuilder` already has: requirement, disposition, source quote, then its cases with expected and observed. Show platform cases under their own heading. Show blockers above the "Run simulation" and "Review and publish" buttons.
    - _Requirements: 20.9, 14.9_
    - _Old task: 6.12_
  - [ ] 7.2 Add the diff, restrict and rollback controls
    - Add the controls from tasks 6.1 to 6.3 to the Agents tab with plain-words confirmations and the refusal reason from the API.
    - _Requirements: 18.8, 18.10, 18.6_
    - _Old task: 6.8, 6.10, 6.11_
- [ ] 8. Ask in the owner's terms and author FAQs
  - [ ] 8.1 Rewrite the guided questions
    - Change `agent_builder.FIELDS` for `service_mode` and `review_mode` to ask what the agent may get done without the owner and what the owner wants to review, and map the answers to the same modes. Keep the aliases in `interpret`. Update `professional-builder.test.mjs` and `test_agent_builder.py`.
    - _Requirements: 11.17_
    - _Old task: 6.8_
  - [ ] 8.2 Let the owner author FAQs (blocked: open question 6)
    - FAQ authoring through the builder is required; with the compatibility path closed (task 9.2) there is no other route. Open question 6 chooses only the field shape. Add a governed guided field and a `ConfigPatch` field (or a confirmed free-form proposal) for FAQs with ids (the release gate resolves `[[src:ID]]` against them), compile them into `approved_faqs`, bind each to a requirement target and include every FAQ in requirement coverage before publication. Cap the count and size.
    - _Requirements: 4.8_
    - _Old task: 6.2, 6.8_
- [ ] 9. Close the compatibility publication bypass
  - [ ] 9.1 Validate compatibility input against the builder schema
    - Where a compatibility adapter imports the JSON text fields (`approved_faqs`, `intake_questions`, `action_modes`, `escalation_triggers`), validate their shape against the current builder schema and refuse a malformed or unrecognised value, or an unknown mode, with 422 before simulation. Keep the runtime's fail-closed handling. If task 9.2 makes the routes unavailable instead of adapting them, this check applies to nothing public and stays on the service functions the tests use.
    - _Requirements: 4.9, 5.1, 6.1_
    - _Old task: 6.2_
  - [ ] 9.2 Close or govern the older `/versions`, `/simulate` and `/publish` routes (decided: open question 1)
    - Decided 2026-11-12: the public path may not bypass the builder. This is the confirmed publication bypass and it closes before publication is considered complete in M3; M4 re-verifies that it remains closed or governed. For each older route, either respond with a typed unavailable response that directs the caller to the governed builder, or translate the request into governed builder records in the same transaction.
    - A retained adapter keeps the caller's authenticated identity, requires confirmation of every imported instruction before simulation, and creates and passes the same records as the builder: a draft that is `ready_for_approval` with no pending candidate or blocker and a tested hash equal to its values hash, confirmed active requirements with requirement-to-rule-to-test coverage, a passing simulation with current dependency bindings, the reviewer assignment a firm or a policy needs, and the sign-off of task 10.2 for a substantive category. Generic coverage never stands in for requirement coverage, and no configuration without a builder draft is publishable.
    - Every substantive publication path, for either an individual lawyer agent or a firm agent, must carry the Professional owner's current approved Delegation policy and prove that its effective jurisdictions, topics, claim kinds and recommendation types are each no broader than the selected platform category. Missing, invalid, expired or overbroad policy blocks the transaction. Policy omission is allowed only for a configuration conclusively classified as Service-information-only, with no substantive category or capability; it does not waive any other publication gate.
    - Every publication interface satisfies Requirement 16 criteria 1 to 14 in one transaction; one that cannot is unavailable.
    - Keep the service helpers the tests use action-free. Move the test helpers in `conftest.py`: a publication test builds the same governed records or asserts the typed unavailable response.
    - _Requirements: 16.7, 16.8, 16.9, 16.10, 16.11, 16.15, 19.1, 19.2, 19.3, 19.4, 19.5, 19.6_
    - _Old task: 6.2, 6.12_
- [ ] 10. Settle roles for requirements and sign-off
  - [ ] 10.1 Set who may withdraw a confirmed requirement (blocked: open question 4)
    - Per the answer, require `publish` or a second person in the `withdraw_requirement` branch of `agent_builder.apply`, and show the withdrawing person's name in the requirement list.
    - _Requirements: 13.10_
    - _Old task: 6.10, 6.12_
  - [ ] 10.2 Add owner-policy validation, publisher approval and professional sign-off for substantive categories (decided: open question 5)
    - Decided 2026-11-12. Every callable publication path that selects a substantive advisory category, including governed compatibility adapters, first requires the current Delegation policy approved by the Professional owner, whether an individual lawyer or firm. Validate that its effective jurisdictions, topics, claim kinds and recommendation types are each no broader than the category. Missing, invalid, expired or overbroad policy blocks publication. Only a configuration conclusively limited to non-substantive approved service or FAQ information and selecting no substantive category may use the policy-free Service-information-only exception.
    - Publication of a substantive-category configuration also requires an authenticated Publisher approval and a separate professional sign-off, both bound to the exact configuration, Professional-owner policy, workflow, requirements, simulation, dependency-manifest and category hashes. The signer has a current verified professional record and a recorded competence scope that covers the category's jurisdiction and topic. Add the policy classification, approval and sign-off models and services, the step in the single publication transaction, and refusal of any substantive category without all three (`validate_components` refuses every category reference today).
    - Keep the grants separate: Professional-owner policy approval, publication approval, category activation, client disclosure consent and exact-response review. Holding `publish`, `review` or operator status substitutes for none of them, and publication approves no later answer. Category activation and its two qualified approvers are `legal-research` task 6.2.
    - Depends on the typed category evidence of `legal-research` tasks 6.1 to 6.5. The split of publication sign-off here and category approval and transition in `legal-research` is owner-approved under D50 and roadmap conflict C10. This ownership decision grants neither pilot entry nor category activation.
    - _Requirements: 16.2, 16.3, 16.12, 16.13, 16.14_
    - _Old task: 6.10_
- [ ] 11. Close the test gaps
  - [ ] 11.1 Add the property-based tests
    - Backend, with Hypothesis: hash sensitivity (property 1), stale evidence never publishes (2), published versions are fixed (3), one live version (4), proposals apply nothing (5), idempotent commands (6), prohibitions stay (7), mode text is closed (8), blockers block (9), stale dependency bindings (10), isolation (11), permissions stay separate (12). The names and statements are in `design.md`, "Correctness Properties".
    - _Requirements: 2.1, 2.3, 2.4, 2.8, 3.2, 3.5, 5.1, 5.6, 9.4, 9.5, 10.4, 11.4, 11.10, 12.10, 12.11, 13.6, 14.8, 15.2, 16.1, 16.14, 17.2_
    - _Old task: 6.12_
  - [ ] 11.2 Test the authoring and publication gaps
    - Depends on 10.2 so the tests exercise the completed owner-policy validation, publisher approval and professional sign-off path rather than a partial publication contract.
    - Triggers compile and hash (Requirement 6); a simulation writes no client row and sends nothing (A06); "do everything" and "looks good" on the free-form path (A03); pasted text that asks for permissions (A04); the coverage record keeps its requirement cases after a legacy `simulate`; concurrent publications; the authoring side of A14 (a broader publication does not alter a running task's snapshot).
    - Exercise the governed builder command and every retained compatibility or legacy publication interface for both an individual lawyer agent and a firm agent. A substantive-category publication succeeds only with that Professional owner's current approved policy no broader than the category plus the exact task 10.2 approvals. Missing, invalid, expired and overbroad policies each block without publishing or activating a handle. A policy-free configuration succeeds only when it is conclusively Service-information-only and selects no substantive category or capability; a mixed or mislabeled configuration is blocked. An unavailable compatibility path returns its typed refusal and creates no publication records.
    - _Requirements: 6.1, 6.3, 6.5, 8.2, 12.19, 15.2, 15.3, 15.4, 3.5, 16.2, 16.3, 16.7, 16.10, 16.11, 16.12, 16.13, 16.14, 18.5, 19.1, 19.2, 19.3, 19.4, 19.5, 19.6_
    - _Old task: 6.9, 6.11_
  - [ ] 11.3 Record evaluation evidence for A03 to A06, A14 and B17 to B20
    - Run the scenarios as a frozen suite for `roadmap`, with fixtures kept apart from development examples. Record B18 once task 5.2 lands.
    - _Requirements: 14.12, 14.15, 10.8_
    - _Old task: 6.12_
  - [ ] 11.4 Add frontend tests
    - The simulation-results panel and its grouping, the publication review panel, the cost-approval reset in the free-form composer, the withdraw control, "Change my agent", and the disabled-button conditions in Requirements 20.5 and 20.6.
    - _Requirements: 20.5, 20.6, 20.8, 20.9, 20.12, 20.16_
    - _Old task: 6.8, 6.10_
- [ ] 12. Stop version churn (blocked: open question 11)
  - [ ] 12.1 Stop version churn
    - Per the answer: reuse the draft configuration when the values hash is unchanged, or hide superseded drafts in the app. Add a test that two identical simulations leave one draft version.
    - _Requirements: 1.7_
    - _Old task: 6.2_
- [ ] 13. Bind simulation runs to a versioned dependency manifest
  - [ ] 13.1 Replace the fixed file list with a manifest
    - Bind each simulation run to a versioned dependency manifest that covers every release-relevant source component, the delegation-runtime version, the simulation and fixture schema, the configuration, policy, workflow and requirement-set hashes, the validator version (including the request and output boundary validator of `professional-agent-runtime` task 14.3 and the category admission interface of `legal-research` task 7.1 once they exist) and the primary, bulk and fallback model strings. Today runs bind a fixed list of 14 source files, which is not the durable contract.
    - When any bound value or manifest entry changes, earlier runs are stale and publication refuses them. The platform rerun of task 2 reads the same manifest.
    - Test that adding a release-relevant component without a manifest entry fails, and that a changed entry makes an earlier run stale.
    - _Requirements: 10.3, 10.4_
    - _Old task: 6.11, 6.12_
## Notes
- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
- Old task IDs (the `_Old task:` lines) refer to the retired `public-platform` spec.
- Old tasks 6.3, 6.4, 6.5, 6.7 and 6.13 are assigned elsewhere: `professional-agent-runtime` takes 6.3, 6.4 and 6.7; 6.5 (agent pause and suspension) goes to `professional-presence` (state and operator action) and `professional-agent-runtime` (effect on work); `legal-research` takes 6.13.
- Docs/09 sections 2 to 6 and docs/11 section 5 are absorbed in `design.md`. Docs/09 section 7 (the consultation workflow) goes to `screening-and-consultation`, and section 8 (decision and review receipts) to `professional-agent-runtime`.
- No task here changes `release_gate.py`, `delegation_runtime.py` evaluation, or review code. Those belong to `professional-agent-runtime`.
- Tasks 9.2 and 10.2 are no longer blocked: Open questions 1 and 5 were decided on 2026-11-12, and D50/C10 ownership is owner-approved. Task 9.2 feeds M3 and remains an M4 closure check in the roadmap plan; every legacy or compatibility publication path must be closed or fully governed before publication is considered complete.
- Task 13.1 is the dependency manifest of Requirement 10.3. It is separate from the platform rerun (task 2), which still waits on Open question 2.
## Task Dependency Graph
Tasks in a wave can start once every task in earlier waves they depend on is complete. Blocked tasks stay in the graph and still wait on their open question.
```json
{
  "waves": [
    {
      "id": 0,
      "tasks": [
        "1.1",
        "2.1",
        "3.1",
        "3.2",
        "4.1",
        "4.2",
        "4.3",
        "4.4",
        "5.1",
        "6.1",
        "6.3",
        "6.4",
        "7.1",
        "8.1",
        "8.2",
        "9.1",
        "9.2",
        "10.1",
        "10.2",
        "11.1",
        "12.1",
        "13.1"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "2.2",
        "5.2",
        "5.3",
        "6.2",
        "11.2",
        "11.4"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "2.3",
        "7.2",
        "11.3"
      ]
    }
  ]
}
```
