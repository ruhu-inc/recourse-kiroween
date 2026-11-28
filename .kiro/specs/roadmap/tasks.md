# Implementation Plan

## Overview

This list holds only the roadmap's own work: gate records, datasets, scenario runs, approvals, the recording and submission, the review of drafted backlog specs, and retiring the old spec. Product work is in the sixteen feature specs and is not repeated here. Three of them are drafted and unscheduled: `legal-agents` and `billing` (D51), and `mobile-app` (D52). A task here says which feature spec tasks it waits on under "Needs".

Tasks 2.2 and 2.3 are done; they record the owner-approved D50 ownership decisions and the completed old-spec deletion (Requirements 23.1 to 23.5). The evidence for every other task's state is in `design.md`, "Current state and gaps". Tasks marked "(blocked: owner)" wait on a decision or an access only the owner can give. Tasks marked "(blocked: RM2)" and similar wait on the numbered roadmap question in `requirements.md`, section "Open questions".

The order of milestones is M0, M1, M2, M3, M4, M6, M7, M5 (Requirement 1). The graph at the end orders the tasks in this file. The order between feature spec tasks is in `design.md`, "Cross-spec dependencies".

## Tasks

- [ ] 1. Record the plan and the milestone state
  - [ ] 1.1 Extend the operations-owned gate record
    - After `operations` task 12.1 defines the base dated-JSON evidence format, extend that exact format as `recourse-gate-evidence-v1`. Name files `gate-<requirement>-<item>-<date>.json` in `backend/evidence/`. Add the fields `gate`, `kind`, `outcome`, `stale_if` without defining a second base format.
    - Write the approval record format (design: "ApprovalRecord") as another extension of the same operations-owned base.
    - Needs: `operations` 12.1. This task must wait for and extend that format; roadmap never defines the base first and operations never adopts a roadmap-owned substitute.
    - _Requirements: 3.2, 3.4, 5.2_
    - _Old task: 10.11 (format)_
  - [ ] 1.2 Record the M0 evidence
    - Check and record: services deployed and reachable, CI running on a push, repository visibility, `.kiro` tracked, licence present, Kiro usage log current. Record what is missing as `not_run` or `fail`, not as `pass`.
    - Needs: 1.1; `operations` 1, 9, 11, 14 for the gaps they close. The public repository itself is task 7.2.
    - _Requirements: 2.2, 3.1, 3.2_
    - _Old tasks: 1.5, 1.6, 1.7_
  - [ ] 1.3 Keep the milestone status current
    - After each feature spec exit item completes, update "Current state and gaps" in `design.md` in the same change. Record M1 once `durable` 8.1 to 8.3 and `identity` 6.1 have evidence; record M2, M3 likewise.
    - Needs: 1.1.
    - _Requirements: 3.1, 3.3, 3.5_
    - _Old tasks: 2.3, 3.7_

- [ ] 2. Retire the old spec
  - [ ] 2.1 Keep the canonical plan and finish its evidence checks
    - The 0.9.0 migration is complete and is not scheduled again (Requirement 23.5): `.kiro/specs/roadmap/implementation-plan.json` is the plan of record, and `scripts/sync_implementation_plan.py --check`, `scripts/check_spec_package.py`, `scripts/refresh_spec_manifest.py`, `backend/tests/test_spec_plan.py`, the CI `spec` job, `KIRO_START_HERE.md`, `README.md` and the steering pointers read the per-feature layout (S8 adopted). The HTML reading edition was removed with no generator and is not restored.
    - `scripts/check_roadmap.py` checks Properties 7 (edges, no cycle), 8 and 9, Property 2 over the recorded milestone status, and the shape of evidence files. Still open: Properties 1, 5 and 6 over `backend/evidence/` once task 1.1 defines the gate record (today only the shape is checked, because no gate record exists).
    - Keep the plan in step with `design.md` in the same change: a changed "Milestones" row or "Cross-spec dependencies" row changes `feeds` or `cross_spec_edges` in the plan (Requirement 23.3, 23.4).
    - The index keeps no hand-written question total; a count is derived from rows not marked decided (Requirement 24.4). `test_spec_plan.py` holds the index to that.
    - Own the task-graph step of the CI `spec` job (conflict C21): `operations` Requirement 23.4 defers to this task.
    - Do not edit steering. Handoffs S4 and S5 stay with the owner.
    - Needs: 1.1.
    - _Requirements: 4.2, 23.3, 23.4, 23.6, 24.1, 24.4_
  - [x] 2.2 Record the owner-approved D50 ownership decisions
    - Completed. D50/C10 ownership is explicitly owner-approved: `professional-agent-builder` owns publication sign-off, `legal-research` owns qualified category approval and the sole operational transition receipt, and the roadmap verifies prerequisites and consumes that receipt without creating another grant.
    - The completion evidence is D50 together with the owner-approved C1 to C22 resolutions in `design.md`, "Overlaps and conflicts", including C10. Product implementation questions that those ownership decisions did not answer remain open in the feature requirements and roadmap index; none is relabelled as a D50 blocker.
    - Needs: nothing.
    - _Requirements: 4.4, 4.5, 23.1, 23.2, 24.3_
  - [x] 2.3 Delete the old spec
    - Done under D50 (`git rm -r .kiro/specs/public-platform`); completed history, not future work (Requirement 23.5). The package checks and `backend/tests/test_spec_plan.py` run against the per-feature layout.
    - _Requirements: 23.5_

- [ ] 3. Datasets
  - [ ] 3.1 Define the dataset manifest and the exposure log
    - Write the manifest format, the five buckets of the 60-case set, the rule that a fixture family stays in one purpose, the rule for fixing thresholds before tuning, and the exposure log (design: "DatasetManifest and ExposureEntry"). Store datasets under a path outside any tuning loop's read access.
    - Needs: 1.1.
    - _Requirements: 6.1, 6.2, 6.3_
    - _Old task: 10.12_
  - [ ] 3.2 Choose the topic, jurisdiction, source set and reviewers (blocked: owner, RM2)
    - The owner chooses one topic and jurisdiction after a source and rights inventory, names qualified reviewers and defines the advisory scope. This is also `research` Open question 8. The review of the development questions with a qualified reviewer (the old `research` task 12.3) is task 3.3 below.
    - Needs: nothing.
    - _Requirements: 6.6, 7.3_
    - _Old task: 1.1_
  - [ ] 3.3 Build the development sets and review the development questions
    - Write development cases and owner simulations. A qualified legal reviewer reviews the development questions with the approved scope. No frozen case is used here.
    - Needs: 3.1, 3.2.
    - _Requirements: 6.1, 6.5, 7.3_
    - _Old task: 5.5_
  - [ ] 3.4 Write and freeze the 60 legal cases and the 24 scenarios
    - Write the 60 cases (supported 20, missing_facts 10, unsupported_jurisdiction 10, hostile_privacy 10, handoff_failure 10) and the 24 scenarios (six memory, six protocol and mandate, six restart and concurrency, six human-review and cancellation, per docs/03 section 9). Have each case independently checked. Freeze them and record the hashes.
    - Needs: 3.1, 3.2.
    - _Requirements: 6.1, 6.2, 7.4_
    - _Old tasks: 10.1, 10.12_
  - [ ] 3.5 Write the category fixtures
    - For each initial category, write at least 30 distinct contract or matter fixtures with the section 7 distributions and independently checked expected issue sets, kept in their own families.
    - Needs: 3.1, 3.2; `research` 6.4 (the template as a draft).
    - _Requirements: 6.1, 10.4_
    - _Old task: 10.12_
  - [ ] 3.6 Keep the exposure log and the regressions
    - Whenever a frozen case is seen during tuning, add an exposure entry. Keep failing cases as regressions. After exposure, obtain fresh independently reviewed holdouts before the next release claim. This task repeats until the last release decision.
    - Needs: 3.4.
    - _Requirements: 6.3, 6.4_
    - _Old task: 10.12_

- [ ] 4. Live readiness evidence
  - [ ] 4.1 Supply the access (blocked: owner)
    - The owner supplies the Open Alvary credential and entitlement, confirms Bedrock and SES access, decides the Vertex location question (D39 records `global`), and decides the OCR provider (`documents` Q1). Until then the dependent items stay `blocked`.
    - Needs: nothing.
    - _Requirements: 5.4, 5.5_
    - _Old task: 1.3_
  - [ ] 4.2 Run the live checks and record each one
    - Collect the evidence files that the checks write: `operations` 12.2 and 12.3 (the shared checks, the document bucket and scanner), `research` 10.1 to 10.3 (the contract checker and read-only live adapter checks) and `durable` 8.1, 8.2 (restart, step durations, forwarded token). Each spec runs its own checks in the format of `operations` Requirement 24 (conflict C18, resolved); this task does not run them again. Record each as a gate record that names the evidence file, the exact resource id, region, build and outcome. A failed check is recorded as `fail`.
    - The notification smoke check is the in-app notification of `operations` Requirement 35 (`operations` 17.4). Email evidence is required only after an email sender is implemented and selected for a release (Requirement 5.1).
    - Needs: 4.1, 1.1; `operations` 12.2, 12.3, 17.4; `research` 10.1, 10.2; `durable` 8.1 to 8.3.
    - _Requirements: 5.1, 5.2, 5.3, 5.6_
    - _Old tasks: 1.3, 5.17, 10.11, 3.7_
  - [ ] 4.3 Record the M4 readiness evidence
    - Reconcile 4.2 with the Open Alvary contract record, list any capability still blocked, and record the M4 status. Do not mark M4 Met until the exit items and every feed in `design.md`, "Milestones", have current evidence.
    - The record must include evidence for: the complete personal-agent client path in tasks 1.1 to 1.3, 2.1, 2.2, 3.1, 4.1 to 4.3, 5.1, 5.2, 6.1, 6.2, 7, 8.1 to 8.4, 9.1, 9.2 and 10.1 to 10.8; all five memory classes and the full correction, dispute and forgetting lifecycle; the owner-only exact-revision Matter export and atomic deletion lifecycle in `matters` 8.6; direct client-professional chat; file and excerpt sharing; exact Gate consumption before every protected read, model call, approval, human reply and guarded commit; versioned request/exact-output boundary validation; all six server-bound reply scopes with substantive choices available only under the exact Gate; held-assessment exact review and source recheck; every publication path remaining closed or governed with the Professional-owner policy rule; the reviewer-id migration; Document-before-Version locking and two-session concurrency; model-path isolation and the owner-authorised LiteLLM-only steering correction; and the durable in-app notification path, including the `operations` 17.1 to 17.4 record, event writer, authorised API, deduplication and smoke check plus the `personal` 8.3 authenticated client list, display, mark-read and opaque navigation surface. Email remains unavailable unless its separate SES path is implemented and evidenced.
    - Record the quarantine regressions explicitly: a closed-Gate send leaves generated marker facts, file names and narratives absent from every Recipient message, receipt, job, index, model context and dispatch call. Record the Original-identity release regressions explicitly: every Gate-opening source and the at-most-five-minute reconciliation backstop converge under duplicate intents and competing workers on one message, receipt, job, event and logical wake under the original `(thread_id, client_message_id)`, with one budget charge; revocation, cancellation or expiry between claim and commit releases nothing.
    - Needs: 4.2.
    - Cross-spec needs: `durable` 3; `personal` 1.1, 1.2, 1.3, 2.1, 2.2, 3.1, 4.1, 4.2, 4.3, 5.1, 5.2, 6.1, 6.2, 7, 8.1, 8.2, 8.3, 8.4, 9.1, 9.2, 10.1, 10.2, 10.3, 10.4, 10.5, 10.6, 10.7 and 10.8; `matters` 8.1 to 8.6 and 9.3; `consent` 8.2, 8.3 and 9.6; `screening` 1, 2, 4.5, 9 and 10; `documents` 1.3, 7.1, 10.5, 10.6 and 11.1; `research` 7.3 and 7.4; `runtime` 8.1, 14.3, 15.1, 16.1, 18.3, 19.1 and 19.2; `builder` 9.2, 11.2 and 13.1; `presence` 2.7; `operations` 12.1, 13.1, 13.2, 17.1 to 17.4 and 18.1 to 18.3.
    - _Requirements: 2.6, 2.9, 5.7, 3.1_
    - _Old tasks: 5.17, 10.11_

- [ ] 5. Scenario gates
  - [ ] 5.1 Add the scenario markers and the generated gate table
    - Extend `research` task 11.1: every test that exercises an A, RDA or B scenario carries its id (a pytest marker). Generate the table in `design.md`, "Scenario families", from the markers.
    - Needs: 1.1.
    - _Requirements: 8.2, 10.1, 10.5_
  - [ ] 5.2 Run A01 to A16
    - Run on the production policy and release code, record each result with the build. Run A16 through the deployed application once `screening-and-consultation` task 11 is built.
    - Needs: 5.1; `builder` 11.3; `runtime` 12.4; `screening-and-consultation` 11 (for A16).
    - _Requirements: 8.1, 8.3, 8.4, 8.5_
    - _Old task: 10.8_
  - [ ] 5.3 Run RDA01 to RDA24
    - Record each miss with its cause. Record RDA12 as `blocked` until OCR is approved. Record RDA21 as `blocked` until `legal-research` 7.3 rechecks after waits and before dispatch, 7.4 emits the bound held-assessment request, and `professional-agent-runtime` 18.3 demonstrates the exact reviewer path. Record RDA24 as `blocked` until those paths and the reader, scope and anchor paths all exist in the deployed application.
    - Needs: 5.1, 4.3; `research` 7.3, 7.4 and 11; `documents` 10.1, 10.7; `runtime` 18.3.
    - _Requirements: 9.1, 9.2, 9.3, 9.5_
    - _Old task: 10.10_
  - [ ] 5.4 Run B01 to B28 and the category fixtures
    - Run B01 to B04 as one end-to-end check on the deployed worker; run B09 to B16 and B21 to B24 on their specs' behaviour; run B25 to B28 on the frozen fixtures. Report per category and issue family.
    - Needs: 5.1, 3.5, 4.3; `durable` 8.3; `screening-and-consultation` 1.5 (B09 to B12 labelled); `research` 9 (B21 to B24).
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5_
    - _Old task: 10.13_
  - [ ] 5.5 Run the 60 legal cases and the 24 scenarios
    - Run on one recorded build; report per bucket and per scenario, with limitations.
    - Needs: 3.4, 4.3.
    - _Requirements: 7.1, 7.2_
    - _Old task: 10.1_
  - [ ] 5.6 Validate the builder
    - Run the individual and firm builder through creation, action-free simulation, explicit publication and the autonomous and review paths. Report eligibility, completion, escalation and cost. Include B17 to B20.
    - Needs: 5.2; `builder` 2, 4, 6, 10, 11.
    - _Requirements: 11.1, 11.2, 11.3, 11.4_
    - _Old task: 10.9_
  - [ ] 5.7 Review for critical failures
    - List open critical failures with cause and fix. Block M5, M6 and M7 while any remains. Record rerun evidence.
    - Needs: 5.2, 5.3, 5.4, 5.5.
    - _Requirements: 12.1, 12.2, 12.4_
    - _Old task: 10.3_
  - [ ] 5.8 Review accessibility and low-bandwidth use
    - Phone width, keyboard, screen reader (VoiceOver and NVDA) and a low-bandwidth connection, across the journeys of Requirement 13.2, on the deployed application. Record findings by severity and owning spec. Make no WCAG conformance claim.
    - Needs: 4.3; `personal` 8, 10.7; `operations` 11.4.
    - _Requirements: 13.1, 13.2, 13.3, 13.4_
    - _Old task: 10.2_
  - [ ] 5.9 Report workflow outcomes against a cohort
    - Define the cohort and thresholds before running. Report correctly completed autonomous workflows, failures and abandonment, planned reviews, missed and unnecessary escalations and cost, per category and issue family.
    - Needs: 3.4, 5.5, 5.6.
    - _Requirements: 17.1, 17.2, 17.3, 17.4_
    - _Old tasks: 10.9, 10.14 (report part)_
  - [ ] 5.10 Verify integration honesty
    - Verify Requirement 14: fixtures confined, planned integrations labelled, visible failure on an unavailable integration, no canned production output, no mock provider in a deployment, no way to turn the advice flag on outside an activation, and no container that starts as `development`.
    - Needs: 4.3; `operations` 1, 5, 14.
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.5, 14.6_
    - _Old task: none (old criteria R08.4, R15.7)_

- [ ] 6. Approvals
  - [ ] 6.1 Assemble the pilot-entry package and obtain approval (blocked: owner, RM1)
    - Gather the evidence of Requirement 15.1 for the named scope. The owner and a professional approver sign an `ApprovalRecord` of type `pilot_entry`. Automatic substantive release stays off.
    - Needs: 5.6, 5.7, 5.8, 5.10, 4.3; `operations` 13.1 to 13.5, 16.1; `professional-presence` verified, consenting professionals.
    - _Requirements: 15.1, 15.2, 15.3, 15.4, 15.5_
    - _Old task: 10.7_
  - [ ] 6.2 Run the assisted pilot and record completion
    - Do not start the assisted-pilot run until the exact category has moved from `draft` to `approved_for_pilot` through the already-built `legal-research` task 6.7 controls and the resulting transition receipt is recorded against the current pilot-entry approval, category, evaluation and producing-pipeline hashes. This transition grants no automatic substantive release.
    - Every substantive output is exactly reviewed. Record disagreements, corrections, incident handling and rerun evidence. Completion recommends or rejects readiness; it activates nothing.
    - Needs: 6.1.
    - Cross-spec and state-transition needs: `legal-research` 6.7 and its matching `approved_for_pilot` transition receipt.
    - _Requirements: 16.1, 16.2_
    - _Old task: 10.14_
  - [ ] 6.3 Obtain category activation (blocked: owner, RM1, RM2)
    - Verify the prerequisites for each category version: pilot completion, typed evaluation evidence, live coverage and rights, current producing-pipeline hashes, and working suspension, rollback and monitoring. The activation itself is the `legal-research` operational transition (its Requirement 19) after two qualified approvers whose verified scope covers the category; the roadmap collects the one transition receipt and creates no parallel grant. Operator status alone does not qualify an approver.
    - Keep the four grants separate: publication sign-off, category approval, client consent and reviewer approval. None stands in for another, and the global release flag is a kill switch, not an authority. A category without covering evidence stays exact-reviewed. C10's ownership split is owner-approved under D50; this task still requires the separate live approvals and evidence stated above.
    - Needs: 6.2, 5.4, 5.7; `research` 6.1 to 6.5, 6.7, 7.1 to 7.3; `runtime` 7; `matters` 5.4.
    - _Requirements: 16.3, 16.4, 16.5, 16.6, 16.7, 16.8, 16.9, 16.10_
    - _Old task: 10.15_

- [ ] 7. Recording and submission
  - [ ] 7.1 Recheck the contest rules and category fit
    - Update `backend/evidence/kiroween-rules-review-*.json` with a new dated file: submission period, category, funding eligibility, disclosure of pre-existing services and outside contributions. The 2026-11-06 record is `in_progress`.
    - Needs: nothing.
    - _Requirements: 19.5, 19.6_
    - _Old task: 10.5_
  - [ ] 7.2 Prepare the repository, the URL and the Kiro write-up
    - Make the repository public (the owner confirms visibility), check `.kiro` is tracked and not ignored, check the licence, confirm the deployed URL serves the evaluated build, and write the Kiro write-up from `KIRO_USAGE.md` and the hooks. Do not present planning prepared outside Kiro as Kiro work.
    - Needs: 7.1, 4.3, 5.7; `operations` 11.2, 14, 27.
    - _Requirements: 19.1, 19.2, 19.3, 19.4, 19.7_
    - _Old tasks: 1.6, 1.7, 10.4_
  - [ ] 7.3 Record the real application
    - After M4, M6 and M7: a public video under three minutes of the deployed app with labelled sample matters, consenting verified professionals and no canned output, mock adapter, simulated clock or approval bypass. Retain redacted build and configuration evidence. If a gate is blocked, report it instead.
    - Needs: 6.3, 7.2, 5.6.
    - _Requirements: 18.1, 18.2, 18.3, 18.4, 18.5, 18.6, 18.7_
    - _Old task: 10.6_
  - [ ] 7.4 Submit
    - Submit with the repository, the URL, the write-up and the video. Record the submission as a dated file.
    - Needs: 7.3.
    - _Requirements: 19.1, 19.3_
    - _Old tasks: 10.4, 10.6_

- [ ] 8. Backlog specs and handoffs
  - [ ] 8.1 Review the drafted `screening-and-consultation` spec with the owner
    - The spec is drafted (requirements, design and tasks) and describes the existing screening code. Walk the owner through its 14 open questions (listed in the index, theme 16) and the scope of Requirement 21.1. This task edits nothing in that spec.
    - Needs: 2.2.
    - _Requirements: 21.1, 21.2, 21.3, 21.4_
    - _Old tasks: 8.4, 8.6, 8.7, 8.8, 8.9, 8.10, 8.11_
  - [ ] 8.2 Review the backlog after pilot entry
    - With the owner, review the unscheduled `legal-agents` and `billing` specs and the rest of deferred group 11 after M6, and record whether and when each is scheduled (RM6, RM7). Scheduling a spec is a recorded owner decision that adds its tasks to a milestone; until then none is ready work. The R33 ownership conflict (C13) is resolved: `legal-agents` holds R33 and R37.4 (D51). Do not describe a legal agent or billing as available.
    - Needs: 6.1.
    - _Requirements: 20.1, 20.2, 20.3, 20.4, 20.6_
    - _Old tasks: 11.1 to 11.6, 12.1 to 12.17_
  - [ ] 8.3 Prepare the steering update list
    - Hand the owner the list S1 to S10 in `design.md`, "Steering handoff", with the source of each. Do not edit steering.
    - Needs: nothing.
    - _Requirements: 22.1, 22.2, 22.3_
    - _Old task: 10.2 (conventions)_
  - [ ] 8.4 Review the drafted `legal-agents` and `billing` specs with the owner
    - Both specs are drafted (requirements, design and tasks) from the owner's direction of 2026-11-14 (D51) and describe nothing that is built. Walk the owner through their open questions (the index, themes 17 and 18, and the merged rows in themes 4 and 14) and through what D51 left undecided: when each is built, the operating-model review for legal agents, and the money flow, launch country and counsel's review for billing. This task edits nothing in those specs and schedules none of their tasks.
    - Needs: nothing.
    - _Requirements: 20.1, 20.3, 20.4, 20.6_
    - _Old tasks: 11.5, 12.1 to 12.17_
  - [ ] 8.5 Review the drafted `mobile-app` spec with the owner
    - The spec is drafted from the owner's direction of 2026-11-28 (D52). Its groundwork and chat exist on unmerged branches; nothing is released. Walk the owner through its open questions (the index, theme 19, and RM8): when the apps ship, how builds are made, push, app identity, account deletion and the privacy defaults. This task edits nothing in that spec and schedules none of its tasks.
    - Needs: nothing.
    - _Requirements: 20.6, 20.7_
    - _Old task: none_

- [ ] 9. Open questions
  - [ ] 9.1 Take the owner through the index
    - Work through the index in `requirements.md` by theme. For each answer, write a decision in `docs/06-research-and-decisions.md`, then update the specs that listed the question and unblock their tasks. Repeat when a spec adds a question.
    - Needs: nothing.
    - _Requirements: 24.1, 24.2, 24.3, 24.4_

## Notes

- Tasks here do not edit other specs, steering, code or the manifest unless the task text says so (2.1 does, because the old spec cannot be deleted otherwise). Edits to a feature spec go through that spec's owner.
- "Needs" lists feature spec tasks as `spec N.M`. Those tasks are in their own `tasks.md`. A task here starts when its direct prerequisites, here and there, have evidence.
- Old task ids in the `_Old task:_` lines refer to the retired `public-platform` spec. The full mapping is in `design.md`, "Old spec trace".
- Do not enable a category or turn on an advice flag to obtain a recording or a passing run (Requirements 16.6, 18.5).
- Frozen datasets are never inputs to prompt or phrasing tuning (steering: evaluation reference boundary). Task 3.6 is the guard.
- `legal-agents`, `billing` and `mobile-app` are drafted, unscheduled specs, and the rest of deferred group 11 is backlog. No task here builds them or schedules their tasks.

## Task Dependency Graph

Tasks in a wave can start once every task in earlier waves they depend on is complete. Owner-blocked tasks stay in the graph. Feature spec prerequisites are in each task's "Needs" line and are not graph nodes.

```json
{
  "waves": [
    {
      "id": 0,
      "tasks": [
        "1.1",
        "2.2",
        "3.2",
        "4.1",
        "7.1",
        "8.3",
        "8.4",
        "8.5",
        "9.1"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "1.2",
        "1.3",
        "2.1",
        "3.1",
        "4.2",
        "5.1",
        "8.1"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "2.3",
        "3.3",
        "3.4",
        "3.5",
        "4.3",
        "5.2"
      ]
    },
    {
      "id": 3,
      "tasks": [
        "3.6",
        "5.3",
        "5.4",
        "5.5",
        "5.6",
        "5.8",
        "5.10"
      ]
    },
    {
      "id": 4,
      "tasks": [
        "5.7",
        "5.9"
      ]
    },
    {
      "id": 5,
      "tasks": [
        "6.1",
        "7.2"
      ]
    },
    {
      "id": 6,
      "tasks": [
        "6.2",
        "8.2"
      ]
    },
    {
      "id": 7,
      "tasks": [
        "6.3"
      ]
    },
    {
      "id": 8,
      "tasks": [
        "7.3"
      ]
    },
    {
      "id": 9,
      "tasks": [
        "7.4"
      ]
    }
  ]
}
```
