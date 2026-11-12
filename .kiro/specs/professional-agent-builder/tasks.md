# Implementation Plan
## Overview
This list holds only work that remains. Everything the code already does (see "Current state and gaps" in `design.md`) has no task here. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
## Tasks
- [ ] 1. Make publication refusals reliable
  - [ ] 1.1 Give `PublicationError` a code
    - Add a `code` attribute to `PublicationError` in `professional_service.py` (`coverage_required` or `publication_blocked`). Set `coverage_required` where `publish_configuration` finds no matching coverage record and where the builder finds a stale or missing simulation. Have `publish_config` in `app/api/professional.py:228` read the attribute instead of testing `"coverage" in str(exc)`.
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
    - Per the answer: add a guided field and a `ConfigPatch` field for FAQs with ids (the release gate resolves `[[src:ID]]` against them), compile them into `approved_faqs`, and bind them to a requirement target. Cap the count and size.
    - _Requirements: 4.8_
    - _Old task: 6.2, 6.8_
- [ ] 9. Settle the legacy path and validate its input
  - [ ] 9.1 Check the shape of legacy draft fields
    - In `draft_configuration`, parse `approved_faqs`, `intake_questions`, `action_modes` and `escalation_triggers`. Refuse a malformed value or an unknown mode with 422. Keep the runtime's fail-closed handling. When this lands, update Requirement 4.9 to state the new rule.
    - _Requirements: 4.9, 5.1, 6.1_
    - _Old task: 6.2_
  - [ ] 9.2 Apply the legacy-path decision (blocked: open question 1)
    - Per the answer: document and keep the routes, add the firm reviewer check and refuse policy-bearing configurations (already refused), or remove the routes and move their callers to the service functions. Move the test helpers in `conftest.py` accordingly.
    - _Requirements: 19.3, 19.5, 19.6, 16.10_
    - _Old task: 6.2, 6.12_
- [ ] 10. Settle roles for requirements and sign-off
  - [ ] 10.1 Set who may withdraw a confirmed requirement (blocked: open question 4)
    - Per the answer, require `publish` or a second person in the `withdraw_requirement` branch of `agent_builder.apply`, and show the withdrawing person's name in the requirement list.
    - _Requirements: 13.10_
    - _Old task: 6.10, 6.12_
  - [ ] 10.2 Add a professional sign-off for substantive categories (blocked: open question 5)
    - Define the sign-off role and the step in publication, bind it to the tested hashes, and refuse any substantive category without it. Depends on the typed category evidence of `legal-research` tasks 6.1 to 6.5. The approver of a category's activation is `legal-research` task 6.2, a separate grant.
    - _Requirements: 16.13_
    - _Old task: 6.10_
- [ ] 11. Close the test gaps
  - [ ] 11.1 Add the property-based tests
    - Backend, with Hypothesis: hash sensitivity (property 1), stale evidence never publishes (2), published versions are fixed (3), one live version (4), proposals apply nothing (5), idempotent commands (6), prohibitions stay (7), mode text is closed (8), blockers block (9), stale dependency bindings (10), isolation (11), permissions stay separate (12). The names and statements are in `design.md`, "Correctness Properties".
    - _Requirements: 2.1, 2.3, 2.4, 2.8, 3.2, 3.5, 5.1, 5.6, 9.4, 9.5, 10.4, 11.4, 11.10, 12.10, 12.11, 13.6, 14.8, 15.2, 16.1, 16.12, 17.2_
    - _Old task: 6.12_
  - [ ] 11.2 Test the authoring gaps
    - Triggers compile and hash (Requirement 6); a simulation writes no client row and sends nothing (A06); "do everything" and "looks good" on the free-form path (A03); pasted text that asks for permissions (A04); the coverage record keeps its requirement cases after a legacy `simulate`; concurrent publications; the authoring side of A14 (a broader publication does not alter a running task's snapshot).
    - _Requirements: 6.1, 6.3, 6.5, 8.2, 12.19, 15.2, 15.3, 15.4, 3.5, 18.5_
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
## Notes
- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
- Old task IDs (the `_Old task:` lines) refer to the retired `public-platform` spec.
- Old tasks 6.3, 6.4, 6.5, 6.7 and 6.13 are assigned elsewhere: `professional-agent-runtime` takes 6.3, 6.4 and 6.7; 6.5 (agent pause and suspension) goes to `professional-presence` (state and operator action) and `professional-agent-runtime` (effect on work); `legal-research` takes 6.13.
- Docs/09 sections 2 to 6 and docs/11 section 5 are absorbed in `design.md`. Docs/09 section 7 (the consultation workflow) goes to `screening-and-consultation`, and section 8 (decision and review receipts) to `professional-agent-runtime`.
- No task here changes `release_gate.py`, `delegation_runtime.py` evaluation, or review code. Those belong to `professional-agent-runtime`.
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
        "11.2",
        "12.1"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "2.2",
        "5.2",
        "5.3",
        "6.2",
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
