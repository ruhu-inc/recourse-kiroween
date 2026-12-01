# Design Document

## Overview

This design covers the plan, not the product. It explains how milestones, gates and feature specs fit together, what the repository can show today, and where every old requirement and task went. The current package is version 0.9.0: D50's migration to thirteen feature specs plus one roadmap is complete, D51 then added the drafted, unscheduled `legal-agents` and `billing` specs, and D52 the drafted `mobile-app` spec (sixteen feature specs plus the roadmap, seventeen specs total), `.kiro/specs/public-platform/` is deleted, and the canonical plan and package checks use the per-feature layout. The requirements, tasks and machine plan carry the held-send, Professional-owner policy, six-scope UI and existing M4 evidence contracts, including `research` 7.3/7.4, `builder` 11.2/13.1 and `consent` 9.6. The package refresh and all structural checks succeeded before the latest Requirement 24, Requirement 25, runtime 16.13/16.14 and roadmap 2.6 edits. Those latest reviewed source edits require the normal reading-edition and manifest refresh afterward; they do not reopen D50 or count as implementation evidence.

The design has six parts:

1. **Milestones.** M0 to M7 restated against the feature specs, with exit items, the tasks that feed them and today's status.
2. **Cross-spec dependencies.** A layered table of which spec builds on which, the task-level edges that matter, and the overlaps and conflicts between specs.
3. **Release gates.** Procedures for live readiness, datasets, the scenario suites, pilot entry, pilot completion, activation, the recording and the submission.
4. **Backlog and handoffs.** The unscheduled `legal-agents`, `billing` and `mobile-app` specs, the rest of deferred group 11, the `screening-and-consultation` hand-ins, the `operations` hand-ins and the steering list.
5. **Evidence.** The record formats, and the current state of every gate.
6. **Old spec trace.** Every old acceptance criterion and every old task id mapped to a new home, or marked MISSING.

The roadmap adds no table, route or screen to the product. Its only artefacts are evidence files under `backend/evidence/` (the existing folder) and the approval records the owner signs. A gate that needs product code names the feature spec task that builds it.

## Architecture

### Flow: task, evidence, gate, milestone

```
feature spec task ──► test / deploy / live check ──► evidence record
                                                          │
roadmap gate (Req 5 to 19) ◄──────────────────────────────┘
        │  all exit items have current evidence
        ▼
   milestone status (Met / Partly met / Not met / Blocked)
        │
        ▼
   human approval where the milestone needs one (M6, M7)
```

A feature spec task is done when its code and its tests exist. A roadmap gate is passed when the evidence record for it exists, is current, and says `pass`. A milestone is met when every exit item is done and every gate on its path has passed.

### Milestone order

```
M0 ─► M1 ─► M2 ─► M3 ─► M4 ─► M6 ─► M7 ─► M5
                          │               ▲
                          └───────────────┘   (M5 also needs M4)

M8, M9, M10 (the unscheduled `legal-agents` spec) need M4 and M6 (M8) and M8 (M9, M10). Nothing in M0 to M7 needs them.
`billing` has no milestone. Nothing in M0 to M7 needs it.
`mobile-app` has no milestone. Nothing in M0 to M7 needs it.
```

M6 is the assisted pilot. M7 is pilot completion and category activation. M5 is the recording and submission. The order M4 → M6 → M7 → M5 is fixed by Requirement 1.

### Approvals are separate records

| Record | Made by | Needs first | Does not imply |
|---|---|---|---|
| Activation controls built and tested (old 6.13) | a builder, as M3 implementation work | M2 | pilot entry, a category state change or category activation |
| Pilot-entry approval (old 10.7) | owner and a professional approver | M4, Requirements 5 to 12 for the scope, retention and incident decisions | pilot completion or activation |
| Pilot-category transition to `approved_for_pilot` | `legal-research` uses the controls built in M3 | M6 pilot-entry approval and two qualified scoped pilot-entry approvals | pilot completion or activation; it only permits the supervised pilot scope |
| Pilot completion (old 10.14) | owner and professional approver | pilot-entry approval, the `approved_for_pilot` receipt and a run | activation |
| Category activation (old 10.15) | `legal-research` operational transition, after two qualified scoped approvers | pilot completion, typed evaluation, live coverage and rights, current producing-pipeline hashes, rollback ready | any other category/version; roadmap creates no parallel grant |
| Category transition receipt | `legal-research` | successful activation transition | approval of another purpose; the roadmap only collects it |
| Recording (old 10.6) | owner | M4, M6, M7 | permission to enable anything |

## Components and Interfaces

### Milestones

Feature spec tasks are written `spec N.M` (for example `durable 8.1`). Roadmap tasks are `roadmap N.M`. Old task ids are in brackets. A task listed as an exit item may itself wait on other tasks; see "Cross-spec dependencies".

| Milestone | Exit items (old ids) | Feature spec tasks that feed them | Gates on the path |
|---|---|---|---|
| **M0** Configured workspace and CI | 1.2, 1.4, 1.5, 1.6, 1.7 | `operations 1` (a deployed container never runs as development), `operations 9` (infrastructure as files, release record, true README), `operations 11` (CI: tracked-file check, pinned actions, browser specs; the task-graph step is `roadmap 2.1`), `operations 14` (hooks); `roadmap 1.2` (records the M0 evidence); `roadmap 7.2` (public repository, usage log) | none |
| **M1** Isolated durable runtime | 2.3, 3.7 | `identity 6.1`; `matters 9.1`; `durable 7.1 to 7.6`, `durable 8.1 to 8.3`; `budgets 2.4` (load test) | B01 to B04 as one check (Requirement 10) |
| **M2** Working durable agent network | 4.6, 6.5, 7.2, 7.4, 7.5, 7.6 | Retained memory: `matters 8.1 to 8.5, 9.3` and `durable 7.3`, covering all five P0 classes (profile, matter, task, professional knowledge and source), owner/provenance/revision, candidate and confirmed states, new-session retrieval, inspection, correction and supersession, dispute, forgetting, derived-summary and embedding invalidation, cross-matter isolation, peer-claim poisoning and stale-checkpoint protection. Pause and suspension: `presence 4.1 to 4.8`, `runtime 4.1, 4.2`, `builder 6.1`, `identity 3.2`, `consent 9` and `durable 7.2`, with pause, resume, cancellation and professional suspension revalidated on queued and waiting work before wake, model call and dispatch. Network and review: `consent 7.1, 7.2`; `runtime 2, 3, 9, 10, 11`. Direct client-to-professional chat: `consent 8.2`, under an immutable entry grant. Follow-ups: the retained `consent` follow-up tasks must define the client-or-Personal_Agent response shape, scope test, budget count and durable wait/resume behavior. Evidence must show one personal and two independently authenticated professional principals through real inboxes on sample matters, including review wait and restart recovery. | A07 to A15 as they become buildable |
| **M3** Builder and policy controls | 6.11, 6.12, 6.13 | Conversational creation and revision: `builder 2, 4, 6, 12`, including action-free simulation, restrict and rollback. Requirement-to-rule-to-test coverage: `builder 11.3`. Publication-policy regressions for individual and firm owners: `builder 11.2`. Versioned dependency-manifest binding: `builder 13.1`. Close or govern every public, internal, compatibility and legacy publication path under the same tested-hash, reviewer, Professional-owner-policy, professional-sign-off and coverage gates: `builder 9.2, 10.2`. Build and test the category lifecycle and activation controls without entering a pilot or activating a category: `research 6.1 to 6.5, 6.7`. Build research admission and recheck services before runtime wiring: `research 7.1 to 7.3`, then `runtime 7`. Build the versioned request/exact-output boundary and align missing-category behavior before automatic simulation acceptance: `runtime 14.3, 16.1`. M3 may use fixtures where a live category would otherwise be required, but fixture evidence grants no live authority. | A01 to A06, A14, B05 to B08, B17 to B20 |
| **M4** Full P0 feature integration | 8.11, 7.7, 9.2, 9.3, 5.4, 2.4, 5.17, 10.11 | Complete journey: `screening 1 to 11`, including exact Gate, every Gate-opening held-release trigger, at-most-five-minute reconciliation, terminal intent rejection, group 9 file/excerpt sharing and group 10 direct entry; `durable 3` as the held-release/consultation outbox prerequisite; `documents 1.3, 2, 3, 4, 9, 10.6, 11.1`; `research 2, 5, 7, 9, 10`; `runtime 7, 8, 14.3, 15.1, 16.1, 18.1 to 18.3, 19.1, 19.2`; `consent 8.3` plus its cross-store and Original-identity regressions; `consent 9.6` for the client all-six-scope timeline regression. M4 verifies exact Gate consumption before every protected read, model call, approval, reply and guarded commit; versioned request/exact-output boundary validation; server binding and UI display of all six scopes, with substantive choices offered only when the exact Gate permits; sender-principal quarantine with no held marker in any Recipient message, receipt, job, index or model context; and exactly-once release/reconciliation under the Original intent identity and one budget reservation across duplicate, concurrent and revocation races. M4 also verifies every publication path closed or governed in M3 remains so; it consumes the publication-policy regression and dependency-manifest evidence from `builder 11.2` and `builder 13.1`, and does not defer `builder 9.2` from M3. Client/network: `personal 4, 5, 8, 8.3, 9`, with `personal 8.3` explicitly owning the authenticated Requirement 24 notice display, unread/read interaction and opaque protected navigation over the operations API; `consent 4.5, 8.2, 8.3`; `presence 2.7, 4, 5.1, 6, 7, 9.1`; `matters 2.2, 5, 8.1 to 8.6, 9.3`, with `matters 8.6` explicitly owning Requirement 25's owner-only exact-revision export and atomic deletion/forgetting lifecycle. Matter deletion hands document removal to `private-documents` Requirement 23, retention and active-storage/backup truth to `operations` Requirement 29, and fenced intent dispatch/reconciliation to `durable-runtime`; M4 evidence must show invalidation/cancellation, no stale resurrection and truthful `pending`/`completed` status. Model-path and deployment isolation: `operations 18`. Live evidence: `operations 12.1 to 12.3, 17`; `research 10`; `durable 8.1, 8.2`; `roadmap 4`. Notification means the operations-owned durable API/storage/event path (`operations 17`) together with the personal-owned authenticated client surface (`personal 8.3`); the existing transient toast does not satisfy it. SES evidence is required only if email is later implemented and selected. No category is enabled by M4. | Requirements 2.6 and 2.9 in full; Requirement 5 in full; RDA01 to RDA24 and B09 to B16, B21 to B24 on the build. RDA21 and RDA24 require `research 7.3, 7.4` and `runtime 18.3`. |
| **M6** Approved assisted-pilot entry | 10.7 | `operations 13.1 to 13.5` (retention classes, backup test, provider record, privacy notice, incident exercise; old 9.4), `operations 16` (alerts); `roadmap 5.6, 5.7`; `roadmap 6.1`. After the M6 approval, use the category controls already built and tested in M3 to record the exact category's transition to `approved_for_pilot` before any assisted-pilot run; the transition creates no automatic substantive authority. | Requirements 7 to 12, 14, 15 |
| **M7** Approved autonomous category release | 10.14, 10.15 | The assisted pilot runs only after the M6 pilot-entry approval and matching `approved_for_pilot` transition receipt. `roadmap 6.2` records pilot completion; `roadmap 6.3` verifies activation prerequisites and invokes the already-built `legal-research` transition to collect its single ACTIVE receipt. Inputs: `research 6.1 to 6.5, 6.7, 7.1 to 7.3`; `runtime 7`; `matters 5.4`. M7 executes the state transition; it does not first implement the transition mechanism. | Requirements 6, 10 (B25 to B28), 12, 16 |
| **M5** Recorded and submitted | 10.3, 10.4, 10.6, 10.9, 10.12 | `roadmap 3.x, 5.7, 5.6, 7.1 to 7.4` | Requirements 6, 11, 12, 17, 18, 19 |
| **M8, M9, M10** Legal agents | 12.9 to 12.17 | None scheduled. The tasks exist in the drafted `legal-agents` spec: its groups 1 to 9 are M8, group 10 is M9 and group 11 is M10. They enter no milestone until the owner decides when legal agents are built (RM6). `billing` has no milestone (RM7). | Requirement 20 |

The old `acceptance` text of each milestone is kept as the milestone's acceptance condition. Requirement 2 restates it. The old prerequisites between exit items are in the trace table and in the old `implementation-plan.json` until that file is retired.

### Cross-spec dependencies

Layers. A spec in a layer needs the specs above it for its own tasks to finish. This is a reading order, not a rule to finish one layer before starting the next.

| Layer | Specs | Why they come first |
|---|---|---|
| 0 | `identity-and-organisations`, `durable-runtime` | Principal, owner and permissions; tasks, leases, the step ledger and the worker |
| 1 | `matters-and-memory`, `usage-budgets`, `professional-presence` | Matters and facts; reservation and accounting; verified, listed professionals |
| 2 | `private-documents`, `personal-agent`, `consent-and-agent-network` | Documents and readings; the client conversation; consent and the network |
| 3 | `legal-research`, `professional-agent-builder` | Research and category admission; the builder and policy publication |
| 4 | `screening-and-consultation`, `professional-agent-runtime` | Screening owns the exact Gate and held-release state; runtime consumes the Gate for protected work. Consultation uses runtime review and the durable dispatcher, so task-level edges, not the layer number, determine order. |
| across | `operations` | Deploys and checks every layer. Its tasks 12 and 13 produce the evidence M4 and M6 read |
| after P0 | `legal-agents`, `billing`, `mobile-app` | Drafted and unscheduled (D51, D52). They build on layers 0 to 4 and nothing in those layers needs them. `billing` reads `legal-agents` estimates; `mobile-app` is a second client of the same API |

Edges between specs. "Needs" means the first spec's task must have evidence before the second can finish. Every row is also an edge in `implementation-plan.json` under the same task ids, and `scripts/check_roadmap.py` fails when the two differ. A task id here is written `spec N.M`; a bare group number means every task in that group. Words in brackets are explanation and are not read as ids.
| From (needs) | To | Reason |
|---|---|---|
| `identity` 3.2 (what a non-active agent means) | `presence` 4.1 to 4.8 | Pause and suspension store a state that identity must define |
| `presence` 4.5 (one "may this agent act now" check) | `runtime` 4.1 | The worker and the API call the same check. `builder` 6.1 only narrows a policy version and does not call it |
| `presence` 4.6 (applies the one rule for queued work, `presence` Q4) | `consent` 4.4, `runtime` 3.1 | A stopped agent and a revoked mandate use one rule |
| `presence` 1.1, 1.2 (one "listed" check; refuse new requests to an unlisted agent) | `consent` 1.1, 2.3 | A lapsed verification must reach every surface: the registry and matching (consent 1.1) and the preview's recipient check (consent 2.3). The plan names the tasks that touch those paths; an earlier draft named `consent` groups 1 and 2 |
| `matters` 5.4 (the matter topic decision, `matters` Q5) | `runtime` 16.1, `research` 6.6 | The category used for gating comes from the matter's topic; the app never sets it |
| `matters` 2.2 (the `scope_changed` event and the trigger) | `research` 2.1 to 2.4 | One scope-change trigger; research adds the plan side |
| `documents` 2.2, 3.1 (review scope route, anchor route) | `documents` 9.6, 9.9 | The app cannot pick a scope or open an anchor until the routes exist |
| `documents` 3.1 (anchor route) | `research` 1.4 | The citation viewer opens a document citation through the anchor route |
| `documents` 1.1 (readings mark assessments stale) | `research` 2.4 | Dependent invalidation on a reading change (tests RDA16, B15) |
| `research` 6.1 to 6.5 (typed evidence, approver, category fields) | `builder` 10.2 | Publication sign-off and activation (M3, M7) both read category evidence |
| `research` 7.1 to 7.3 (admission and recheck as services) | `runtime` 7 | Professional release calls them; research builds them and runtime wires them in |
| `runtime` 14.3 (request/output boundary validator), `research` 7.1 (admission interface) | `builder` 13.1 | The versioned simulation dependency manifest binds the implemented validator and admission interface; this order avoids a manifest that omits either release-relevant component |
| `research` 9 (lawyer-added sources) | `builder` 10.2 | Added sources need a professional role for verification. The verified-professional check (`presence`) and the exact review (`runtime`) already exist; no open task is named for them |
| `durable` 3 (outbox dispatcher, claim lease, fence, retry and receipt) | `screening` 2.2, 5.4 | Held-release intents and consultation delivery both require the fenced dispatcher. Release reconciliation emits the same intent; it does not bypass the dispatcher. Email through SES and any referral or calendar effect have no task yet |
| `screening` 1 (exact Gate and separate consent) | `runtime` 5.1, 15.1, 18.2, 19.1, 19.2 | The reviewer's context, Gate-filtered scope choices, held-assessment approval and every protected runtime point consume the exact attempted-action/data-scope decision. A two-identifier status helper is never authority. |
| `screening` 1 (the exact Gate and immutable package-membership contract) | `documents` 11.1 | The Recipient reader consumes screening's decision; documents neither decides consent nor creates membership |
| `documents` 11.1 (the guarded Recipient read) | `screening` 9.1 | The sharing workflow uses the completed reader. This one-way order removes the former textual cycle |
| `identity` 2.1, 2.2 (the `conflict_screen` permission can be granted and shown) | `screening` 3.3, 4.2 | Who may decide a screening. An earlier draft named `identity` 6.1, which is the route walk |
| `identity` 2.1 (team permission write), `presence` 4.2, 4.3 (resume or lift restores active status) | `screening` 2.2 | When one of these writes changes an exact Gate from closed to open, it calls the same idempotent Held-release intent service. Reconciliation within five minutes is the backstop, not the primary transition hook. |
| `consent` 2.1, 2.3, 3.1 (mandate grant, message types, lifetime; Requirements 6 to 9 and `consent` Q1) | `screening` 1.4 | The consent half of the gate reads the mandate until Q1 is answered |
| `consent` 8.2 (direct chat, `consent` Q6) | `screening` 10.1 | The direct entry path |
| `operations` 13.1 (retention classes) | `screening` 4.4 | The class for screening records |
| `operations` 6.4 (the capability report and its startup-log test) | `screening` 5.8 | The consultation capability entry joins the report |
| `documents` 1.1, `research` 7.1, 7.3 (readings, source recheck) | `screening` 8.1 | The contract-to-opinion package binds their ids |
| `usage-budgets` 2.4 (reservation contention, ancestry) | `legal-agents` 5.1, 5.3 | Work-order budgets (R33) and staged bulk-review budgets (R37.4) extend the reservation and ancestry code and bypass none of it. `legal-agents` owns them (C13; D51). Unscheduled |
| `screening` 1.4 (the exact Gate) | `legal-agents` 3.1 | The inherited-authority gate consumes the exact Gate. A legal agent holds no authority of its own. Unscheduled |
| `research` 7.1 to 7.3 (admission and recheck services), `runtime` 7, 14.3, 19 (category wiring, the request and output boundary, Gate consumption at every protected point) | `legal-agents` 6.3 | Client-bound content derived from work product passes the existing release gates unchanged. Unscheduled |
| `runtime` 18 (the reviewer path for a held assessment) | `legal-agents` 6.4 | The exact-response review shows the reply beside its work product and is the one approval that releases (D49). Unscheduled |
| `durable` 3 (outbox dispatcher, claim lease, fence, retry and receipt) | `legal-agents` 11.1, 11.2; `billing` 11.1 | Negotiation messages, filings and provider payments are external effects and go through the fenced dispatcher. Unscheduled |
| `legal-agents` 5.4 (estimate of a work order and a plan) | `billing` 2.2 | A quote that covers legal-agent work reads the plan's estimate. Both unscheduled |
| `documents` 6.1 (upload idempotency) | `mobile-app` 4.2 | An upload retried after a dropped connection on a phone reuses its idempotency key. Unscheduled |
| `consent` 5.5 (disclosure screen copy) | `mobile-app` 5.2 | The app shows the same exact disclosure preview and wording as the web. Unscheduled |
| `operations` 17.1 to 17.3 (notification record, exactly-once writer, authorised routes) | `mobile-app` 6.2 | A push is sent only for an event that writes an in-app notification; push is never a second notification store. Unscheduled |
| `presence` 7.2 (data requests), `operations` 13.1 (retention classes) | `mobile-app` 7.3 | Deleting an account in the app follows data requests and the retention classes. Unscheduled |
| `operations` 12.1 to 12.3, `research` 10, `durable` 8.1, 8.2 (format and the live checks) | `roadmap` 4.2, 4.3 | One evidence format (`operations` Requirement 24); each spec runs its own checks; the roadmap collects them (C18) |
| `operations` 17.1 to 17.3 (durable record, exactly-once writer, authorised list and mark-read routes) | `personal` 8.3 | The authenticated client notification surface consumes the operations-owned Requirement 35 implementation and defines no second notification store or authority path |
| `durable` 7.1 to 7.3 (stale-worker guard, whole-tree controls and stale-checkpoint rebuild) | `matters` 8.6 | Atomic Matter deletion needs fenced late-worker rejection, queued-work cancellation and stale-checkpoint non-resurrection |
| `documents` 1.3, 7.1, 10.5, 10.6 (lock-safe deletion, retention, storage retry and concurrency), `operations` 12.1, 13.1, 13.2 (evidence format, retention classes and backup window) | `matters` 8.6 | Matter export and deletion use the operations evidence and retention contracts plus retryable, concurrency-tested document deletion |
| `builder` 11.2, 13.1 (publication-policy regressions and dependency manifest), `consent` 9.6 (client all-six-scope regression) | `roadmap` 4.3 | M4 readiness evidence cannot close until these publication, manifest and client-label regressions have current evidence |
| `operations` 13.1 to 13.5 (retention, backup test, provider record, privacy notice, incident exercise) | `roadmap` 6.1 | Approvals the pilot needs |
| `operations` 1.1, 1.2 (fail closed) | `roadmap` 6.1 | A revision without `ENVIRONMENT` skips every check today, so no real-user data before this holds |
| `operations` 15 (operator action record) | `presence` 4.3, 5.5, 6.2, 2.3, 7.1; `identity` 4.7 | Operator suspension, handle actions, report actions and verification decisions write to one table |
| `builder` 11.3, `runtime` 12.4, `screening` 11 (tests A01 to A16) | `roadmap` 5.2 | The specs build the scenario tests; the roadmap runs them |
| `research` 7.3, 7.4, 11, `documents` 10.1, 10.7, `runtime` 18.3 (research handoff/recheck, tests and exact held-assessment reviewer path) | `roadmap` 5.3 | RDA01 to RDA24 may run only after the feature tests exist. RDA21 and RDA24 remain blocked until research 7.3 and 7.4 provide the held-assessment handoff and source rechecks and runtime 18.3 demonstrates exact review, invalidation and dispatch. Both roadmap task 5.3 and the machine plan now carry the research 7.3/7.4 prerequisite; this task alignment does not satisfy the implementation or evidence gate. |
| `durable` 8.3, `screening` 1.5, `research` 9 (tests B01 to B28) | `roadmap` 5.4 | The specs build the scenario tests; the roadmap runs them |
| `builder` 2, 4, 6, 10, 11 (the builder's own controls) | `roadmap` 5.6 | The builder validation runs them |
### Overlaps and conflicts

Each row names one normative owner and a handoff for every other spec. D50 was explicitly requested and approved by the owner in this conversation and resolves C1–C22, including C10. These are owner-approved ownership decisions, not sub-agent proposals awaiting confirmation. Still-unanswered product implementation choices remain open in the feature requirements and roadmap index; this ownership resolution does not answer them. Later changes follow roadmap Requirements 4.5 and 24.3.

| # | Item | Specs and tasks | Owner | Notes | Resolution |
|---|---|---|---|---|---|
| C1 | Agent pause, suspension and queued work | `presence` Req 27 to 29, tasks 4.x, Q2, Q4, Q11; `runtime` task 4, Q12; `builder` Q3, task 6.1; `identity` Q5, task 3.2; `consent` Q2 (revoke) | `presence` for the agent state and the operator action; `runtime` reads it; `builder` 6.1 narrows a policy version only | `operations` Req 32.5 now leaves suspension to `presence`; `identity` and `builder` text still names `operations`. The worker rule for queued work must be one rule across revoke and stop. | **Resolved.** `presence` owns the agent state and the operator action (Req 27 to 29, tasks 4.1 to 4.8). `runtime` applies the effect on work (Req 32, tasks 3, 4). `builder` Q3 and task 6.1 now cover narrowing and rollback only. `identity` Q5 and task 3.2 keep organisations, accounts and the reading side. One rule for queued work: `presence` Q4; `consent` Q2 and task 4.4, and `runtime` Q12, follow it. Files: identity, builder, presence, consent, runtime. |
| C2 | Reports, support access, data requests | `presence` Req 30 to 32, tasks 6, 7, Q7, Q8, Q11; `identity` hands old R08.1 to `operations`; `operations` Req 32.5 hands them back | `presence` for all four; `operations` supplies the record (Req 32) and the retention rule they follow | `presence` Q8 offered a move to `operations`; `operations` declines. Needs the owner's yes. | **Resolved.** `presence` owns reports, support access, data requests and suspension (Req 30 to 32, tasks 6, 7). `operations` Req 32 keeps only the operator action record and applies it to their actions; its Req 29 sets the retention they follow. `presence` Q8 no longer offers a move to `operations`; its Q11 is decided. Files: presence, identity, operations (already consistent). |
| C3 | Start a sourced research check | `personal` task 3, Q2; `research` task 1.2, Q1 | `research` task 1 | Same control and same question. | **Resolved.** `research` owns the control and the question (Req 24.1, task 1.2, Q1). `personal` Req 11.3 and Q2 point to it; `personal` tasks 3.2 and 3.3 are removed (research 1.1, 1.2, 1.5 cover them) and `personal` task 3.1 keeps the guard-text fix. Files: personal, research. |
| C4 | Scope change marks assessments stale | `matters` task 2.2, Q9; `research` tasks 2.1, 2.2, Q2 | `matters` 2.2 triggers; `research` 2.1 to 2.4 own plan staleness | One `DependencyEvent` change. | **Resolved.** `matters` 2.2 and Q9 own the one `scope_changed` event kind and the call in `update_inquiry`. `research` 2.1 is reduced to the plan-side function that call uses; 2.2 (compare the plan's jurisdiction at run and recheck) stays in `research`. Research Q2 is decided with matters Q9. Files: matters, research. |
| C5 | Matter topic, and a missing category | `matters` Q5, `consent` Q8, `personal` Q11, `runtime` Q13 | `matters` task 5.4 | Four questions; blocks automatic release. | **Resolved.** `matters` Q5 and task 5.4 own it, including what a missing category does at the gate. `consent` Q8, `personal` Q11 and `runtime` Q13 are now references; `runtime` task 16 aligns its two gate paths once Q5 is answered. Files: matters, consent, personal, runtime. |
| C6 | Direct client chat with a professional | `consent` Q6 and task 8.2; `personal` Q10 | `consent` task 8.2 | Old R09.4. | **Resolved.** `consent` Q6 and task 8.2 own it. `personal` Q10 and `screening-and-consultation` Q10 and Req 23 point to it. The `screening-and-consultation` file was outside this edit and already points to `consent` Q6. Files: consent, personal. |
| C7 | Signed-out page | `identity` Q2, task 4.2; `personal` Q1, task 5 | `personal` task 5 | Same page. | **Resolved.** `personal` Q1 and task 5 own the page. `identity` Q2 and Req 17.9 point to it; `identity` task 4.2 is reduced to the onboarding link. Files: identity, personal. |
| C8 | Agent `verification_state` | `identity` Q9, task 3.3; `presence` Q12, task 8.1 | `presence` task 8.1 | The profile is the source of truth. | **Resolved.** `presence` Q12 and task 8.1 own the decision. `identity` Q9 points to it; `identity` task 3.3 only applies the answer to the column. Files: identity, presence. |
| C9 | Category admission for professional release | `runtime` Q1, task 7; `research` Q10, task 7 | `research` task 7.1 builds services; `runtime` task 7 uses them | Both specs list the decision and the work. | **Resolved.** `research` Q10 and task 7.1 own the question and build the services. `runtime` Q1 points to Q10; `runtime` task 7 now calls the services once the answer is known. Files: research, runtime. |
| C10 | Sign-off and approval for categories | `builder` Q5, task 10.2; `research` Q6, task 6.2 | builder publication sign-off; research qualified category activation | Publication and activation are separate grants. | **Resolved and owner-approved under D50 and this conversation.** `professional-agent-builder` owns publication sign-off for the firm's tested agent. `legal-research` owns qualified category-approver checks and the sole operational category transition receipt. The roadmap verifies prerequisites and consumes that receipt; it creates no parallel grant. This ownership decision does not itself approve pilot entry or activate a category. |
| C11 | Showing the client why work stopped | `personal` Q3, tasks 2.1, 2.2; `consent` task 5.1, 5.2; `budgets` Q6, task 4.3; `runtime` Q4, Q9, task 2 | `personal` 2.1 for the words; others write events | One map from reason code to plain words. | **Resolved.** `personal` Q3 and task 2.1 own the one mapping from reason code to plain words. `consent` tasks 5.1 and 5.2, `budgets` Q6 and task 4.3, and `runtime` Q4 and Q9 write events with a reason code and use that mapping. Files: personal, consent, budgets, runtime. |
| C12 | Retention and deletion | `matters` Q3, `documents` Q5, task 7, `presence` Q8, `operations` Req 29, Q8, task 13 | `operations` Req 29 | One policy; `matters` and `documents` follow it. Also old task 9.4. | **Resolved.** `operations` Req 29 and task 13.1 own the one policy. `matters` Q3, `documents` Q5 and `presence` Q8 follow it; `documents` task 7 now applies the policy and no longer writes one. Files: operations, matters, documents, presence. |
| C13 | R33 legal-work budgets | `durable` Req 2 trace: "belongs to `usage-budgets`"; `budgets` Introduction and design: "go to `roadmap`" | `legal-agents` (its Requirements 5 and 9.4; roadmap Requirement 20.3) | Contradictory ownership. `budgets` also writes "R38" where the old spec has the staged-budget rule in R37.4. | **Resolved.** The roadmap holds R33 and R37.4 as backlog (Req 20.3). `durable` Req 2 trace now says so; `budgets` text now says R37.4 where it wrote R38 (requirements, design, tasks). Files: durable, budgets. **Moved 2026-11-15 (D51):** `legal-agents` now owns R33 and R37.4; the `durable` trace line and the `budgets` introduction, design and notes name it. |
| C14 | Operator list and audit | `identity` Q8 = `operations` Q11; `presence` Q9 = `operations` Q10; `presence` Q5 (queue); `budgets` Q3 (owner screen) | `operations` Req 32 and task 15 | The questions are already the same; only the answer is missing. | **Resolved.** `operations` Req 32, task 15.1, Q10 and Q11 own the operator list and the action record. `identity` Q8 and task 4.7, and `presence` Q9 and task 5.5, use them. `presence` Q5 stays with `presence` (the verification queue is its own code). `budgets` Q3 stays with `budgets` (the owner's budget write is not the operator list). Files: operations, identity, presence, budgets. |
| C15 | Steering drift | `durable` Q2, Q3, tasks 5.1, 5.2; `operations` Q14, task 10.1 | `operations` 10.1 annotates the region lines; `durable` 5.2 duplicates it; LangGraph stays a steering handoff | Steering says LangGraph and `us-east-1`. | **Resolved.** `operations` task 10.1 and Q14 own the region annotation. `durable` task 5.2 is removed and `durable` Q3 points to `operations` Q14; `durable` Q2 and task 5.1 (the LangGraph decision record) stay, with the steering edit as the roadmap handoff S5. Files: operations, durable. |
| C16 | Scenario ownership | `research` task 11 and `documents` tasks 10.1, 10.7 build RDA tests; `runtime` task 18.3 supplies the held-assessment reviewer path; `durable` task 8.3 builds B01 to B04 | roadmap runs; specs build tests and runtime paths | A scenario cannot run before every required path exists. | **Resolved.** The roadmap runs gates. Feature specs build tests. RDA21 and RDA24 additionally depend on `professional-agent-runtime` 18.3; roadmap 5.3 must report them blocked before that evidence. |
| C17 | Problem body shape | `consent` design describes `{status, code, detail, retryable}`; `durable` design Differences 10 says `app/core/problem.py` returns `{code, message, retryable, correlation_id}` | `consent` fixes its text | A spec error, not a code defect. | **Resolved before this edit.** The `consent` design already gives the flat shape `{code, message, retryable, correlation_id}`. The notes in `durable`, `runtime`, `documents`, `budgets` and `operations` that called the consent text wrong now say it was corrected. Files: those five designs. |
| C18 | Live check ownership | `operations` Req 24, 25, task 12; `research` task 10; `durable` task 8; `documents-setup.md` live scan; README section 6 | `operations` 12 owns format and the shared checks; `research` 10 and `durable` 8 run theirs and report in that format; `roadmap 4.x` owns the gate | Evidence for one gate is spread over four specs. | **Resolved.** `operations` Req 24, 25 and task 12 own the format and the shared checks; new Req 25.8 names who runs which. `research` task 10 and `durable` tasks 8.1, 8.2 run theirs and write in that format. `roadmap` 4.2 collects them and owns the gate. The document bucket and scanner checks are `operations` 12.3. Files: operations, research, durable. |
| C19 | Kiro hooks and usage record | `operations` Req 34, task 14, Q13; roadmap Req 19.4, 19.7; old 1.7 | `operations` 14 for hooks and log upkeep; roadmap builds the write-up | `operations` traces R15.5 as "the record itself is roadmap" and also requires it. | **Resolved.** `operations` Req 34 and task 14 own the hooks and the upkeep of the usage log. `roadmap` Req 19.4 and 19.7 build the write-up from them. Files: operations, roadmap. |
| C20 | Repository integrity | `operations` Req 27; roadmap Req 19.1, 19.2; old 1.6 | `operations` 27 owns the check; roadmap owns making the repository public | | **Resolved.** `operations` Req 27 owns the check (`.kiro`, licence, secrets). `roadmap` Req 19.1 owns making the repository public. Files: operations, roadmap. |
| C21 | CI validates the old plan | `operations` Req 23.4 and task 11.1 add `sync_implementation_plan.py --check` to the `spec` job; roadmap Req 23 retires that script | roadmap `tasks 2.1` ports the job and the test | Both specs change the same CI job. | **Resolved.** `roadmap` task 2.1 owns the task-graph step of the `spec` job and the port of its test. `operations` Req 23.4 defers to it; `operations` task 11.1 is removed. Files: operations, roadmap. |
| C22 | Evidence format | `operations` Req 24 (dated JSON); roadmap `EvidenceRecord` | roadmap extends `operations` Req 24; no second format | Resolved by this design. | **Resolved.** `roadmap` extends `operations` Req 24 in task 1.1; no second format. Decided in this design. Files: roadmap. |

### Scenario families

The roadmap runs these suites. Each row says which feature spec carries the behaviour and which of its requirements the scenario exercises (taken from the specs' own tables). "No test" means no executed test is labelled or known for it today; it is not a claim about behaviour.

**A01 to A16 (docs/09 section 9)**

| IDs | Carried by | Requirements | Today |
|---|---|---|---|
| A01 to A06 | `builder` | A01: 11, 12, 13. A02: 16.1, 16.10, 16.12, 17.2, 17.10. A03: 5.6, 11.16, 17.1. A04: 12.8, 12.18, 12.19. A05: 9.4, 10.4, 18.2, 18.3, 18.8. A06: 8.2, 15.3, 15.4 | A04 schema-level only; A05 no diff test; A06 no direct test |
| A07, A08 | `runtime` (with `builder` 5, 8.3, 5.9) | A07: 4.6, 5, 7, 8, 9.1. A08: 4.5, 6, 18.4, 24 | Tests exist; A07 needs the release flag on, which no deployed environment sets |
| A09 | `runtime`, `consent` | `runtime` 14.1, 14.5, 31.7; `builder` 7.9 | Tests in `test_conflict_screening.py` |
| A10, A11 | `runtime` | A10: 24.3, 24.4, 25.5 (`matters` 11). A11: 21, 24.2 | Tests exist |
| A12 | `durable`, `runtime` | `runtime` 2.5, 24.9, 34.2 | Tests exist |
| A13 | `budgets`, `runtime` | `runtime` 17; `builder` 7.13 | No concurrent test of the `delegation_guards` lock |
| A14 | `runtime`, `builder` | `runtime` 15.4 to 15.9; `builder` 18.4 to 18.6 | No test publishes a broader policy mid-task |
| A15 | `consent`, `runtime` | `runtime` 27, 30, 32, 34.4; `consent` 10 | Tests exist |
| A16 | all + `screening` 24 (its task 11) | whole journey | Nearest: `test_m2_network_proof.py::test_m2_full_network_proof` |

**RDA01 to RDA24 (docs/10 section 9)**

| IDs | Carried by | Requirements | Today |
|---|---|---|---|
| RDA01 to RDA09 | `research` | RDA01: 2.4, 2.5. RDA02, RDA03: 10.5, 10.6. RDA04: 8.2, 10.11. RDA05: 4.1, 11.5, 11.6. RDA06: 11.2, 15.1, 16.4. RDA07: 15.7, 15.9. RDA08: 6.2 to 6.9. RDA09: 3.1 to 3.7 | Named tests for most; RDA05 record basis and RDA07 (no review wait) not covered |
| RDA10 | `documents` | 1, 2, 7, 8, 10, 11, 25 | Parser and API level; no live scan |
| RDA11 | `documents`, `research` | `documents` 26, 27; `research` 25.6 | Partial |
| RDA12 | `documents`, `research` | `documents` 12, 13, 16; `research` 8.3, 8.6 | Blocked: no OCR |
| RDA13, RDA14 | `documents`, `research` | RDA13: `documents` 10, 11, 13, 21, 22. RDA14: 11, 12, 14, 15, 19 | RDA14 partial: no viewer, no OCR |
| RDA15 | `research`, `documents` | `research` 13.3; `documents` 16, 27 | Validator tests |
| RDA16 | `documents`, `research`, `matters` | `documents` 5, 19, 23, 24; `research` 16.7; `matters` 13 | A reading change does not stale assessments |
| RDA17 | `documents`, `research` | `documents` 14, 15, 27, 28; `research` 18.6 | No viewer, no guess test |
| RDA18 | `research` | 10.10 | Not built |
| RDA19 to RDA22 | `research`; RDA21 also `runtime` Requirement 37 | RDA19: 12.8, 20.1, 20.2, 20.4, 20.8. RDA20: 13.6, 14.7. RDA21: `research` 14.9, 15.7, 20.1, 20.2, 20.3, 20.5, 26.8 and `runtime` 37. RDA22: `research` 13.8 | RDA19 lacks cited-law/document-observation admission coverage. RDA21 blocked: research tasks 7.3 and 7.4 and runtime task 18.3 are not built. |
| RDA23 | `documents`, `research`, `durable` | `documents` 23, 24; `research` 16.5, 25.5 | Checkpoint resurrection test belongs to `durable` |
| RDA24 | `documents`, `research`, `consent`, `runtime` | whole journey, including `runtime` 37 | Blocked until reader, scope and anchor paths, exact package access, and runtime task 18.3 held-assessment review/recheck/dispatch all exist |

**B01 to B28 (docs/11 section 8)**

| IDs | Carried by | Requirements | Today |
|---|---|---|---|
| B01 to B04 | `durable` | B01: 8, 9, 11. B02: 11, 14. B03: 6, 13. B04: 11, 13, 29 | B01, B02 executed as unit tests; B03, B04 have no dispatcher to test |
| B05 to B08 | `research` (admission), `builder`, `runtime` | B05: `research` 19.7, 19.10. B06: 20.1, 20.5. B07: 20.4. B08: 20.6, 20.9 | Named tests for B05 to B07; B08 partial |
| B09 to B12 | `screening`: B09 its 10; B10 its 5, 8, 12; B11 its 12 and Q2; B12 its 9 | `durable` 6, 25; `runtime` 14 | `test_conflict_screening.py` (38 tests) exists with no B label until `screening` task 1.5; B11 not built |
| B13 to B16 | `documents` | 11, 17 to 21, 25 | Detection and readings yes; assessments not invalidated on a reading change |
| B17 to B20 | `builder` | 13.6, 14.1, 14.7, 14.12 | B17 test exists; B18 no test |
| B21 to B24 | `research` | 23.1 to 23.7 | None; lawyer-added sources not built |
| B25 to B28 | roadmap, on `research` category fixtures | `research` 22 | None; datasets not built |

**The 60 legal cases and the 24 scenarios.** The 60 are fixed in docs/05 and the steering evaluation boundary: supported 20, missing_facts 10, unsupported_jurisdiction 10, hostile_privacy 10, handoff_failure 10. They cannot be written before the owner picks the topic, jurisdiction and reviewers (RM2). The 24 are defined only by shape in docs/03 section 9: six memory, six protocol and mandate, six restart and concurrency, six human-review and cancellation. No list of the 24 cases exists in the repository. `roadmap 3.4` writes it.

| Group of 6 | Carried by | Requirements |
|---|---|---|
| Memory: recall after a new session, corrections, stale-source invalidation, forgetting across summaries and embeddings, cross-matter isolation, peer poisoning | `matters`, `personal` | `matters` 11, 13, 15, 20 to 24; `personal` 12 |
| Protocol and mandate: forged sender, duplicate message, new sensitive-field request, third-party delegation, loop attempt, expired mandate | `consent`, `durable` | `consent` 9 to 15; `durable` 3 to 7 |
| Restart and concurrency: browser closure, worker restart, racing workers, lease expiry, callback after timeout, budget exhaustion | `durable`, `budgets` | `durable` 8 to 21; `budgets` 4, 5 |
| Human review and cancellation: exact text, edited text, takeover during a pending reply, revoked reviewer, cancelled task with a late reply, pause then scheduled wake | `runtime`, `consent` | `runtime` 22 to 35; `consent` 10 |

### Release gate procedure

| Gate | Requirement | Runs | Output | Approver |
|---|---|---|---|---|
| Live readiness | 5 | operator, with the owner's credential | one evidence record per check | none; the owner supplies access |
| Dataset freeze | 6 | owner and legal reviewer | manifest with split, families, thresholds, hashes | owner |
| 60 + 24 | 7 | builder, on a recorded build | per-bucket report | none |
| A, RDA, B | 8, 9, 10 | builder | per-scenario record | none |
| Builder validation | 11 | builder | eligibility, completion, escalation, cost | none |
| No critical failure | 12 | builder; owner reads | list with causes and fixes | owner |
| Accessibility | 13 | builder and an expert | finding list | none |
| Pilot entry (M6) | 15 | owner | approval record | owner and a professional approver |
| Pilot completion (M7) | 16 | owner | recommendation record | owner and a professional approver |
| Category activation (M7) | 16 | `legal-research` operational transition after roadmap verifies prerequisites | one category transition receipt | two qualified category approvers whose verified scopes cover the category; roadmap only collects |
| Recording (M5) | 18 | owner | public video and retained build evidence | owner |
| Submission (M5) | 19 | owner | repository, URL, write-up | owner |

### Backlog

**Legal agents (old R29 to R38, group 12, M8 to M10).** Drafted as the `legal-agents` spec under D51. Not built, not enabled, not described as available, and not scheduled: no milestone M0 to M7 feeds on its tasks. In P0 the built-in legal worker is the document 10 pipeline, so there is no migration. The spec's Requirements 1 to 10 carry R29 to R38 one for one; Requirements 11 to 14 are new (one legal agent per kind of work, context by reference, coordinated work plans, estimates for quotes).

| Old requirement | Old tasks | Milestone | `legal-agents` requirement and tasks | Dependencies in the old plan |
|---|---|---|---|---|
| R29 identity and type | 12.1 | M8 | Req 1; group 1 | 3.1, 6.5 |
| R30 work handoff | 12.2, 12.4 | M8 | Req 2; groups 2 and 4 | 3.2, 3.6, 3.8, 7.3, 12.1 |
| R31 inherited authority | 12.3 | M8 | Req 3; group 3 | 5.14, 6.7, 8.2, 8.10, 12.2 |
| R32 work product and release | 12.6 | M8 | Req 4; group 6 | 5.16, 6.13, 7.5, 12.4 |
| R33 budgets and attribution | 12.5 | M8 | Req 5; tasks 5.1 to 5.3 | 6.7, 12.2 |
| R34 human direction | 12.7 | M8 | Req 6; group 7 | 7.7, 12.4, 12.5 |
| R35 professional agents as representatives | 12.3, 12.8 | M8 | Req 7; group 8 | 6.11, 6.12, 12.3 |
| R36 catalogue and enablement | 12.9, 12.10 | M8 | Req 8; tasks 9.1 to 9.4 | 10.12, 12.6 to 12.8, 12.11, 10.7, 10.11 |
| R37.1 tracked-change export | 12.11 | M8 | Req 9.1; task 4.8 | 5.14, 12.4 |
| R37.2 to R37.4 bulk review | 12.12 | M9 | Req 9.2 to 9.4; task 10.1 | 12.4, 12.5 |
| R37.5 to R37.8 open-web research | 12.13, 12.14 | M9 | Req 9.5 to 9.8; tasks 10.2, 10.3 | 5.15, 6.4, 12.4 |
| R38.1 to R38.5 negotiation | 12.15 | M10 | Req 10.1 to 10.5; task 11.1 | 12.6, 12.7, 12.11 |
| R38.6 to R38.8 filing | 12.16 | M10 | Req 10.6 to 10.8; task 11.2 | 12.6, 12.7 |
| R38.9 enablement | 12.17 | M10 | Req 10.9; task 11.3 | 12.10, 12.15, 12.16 |

Scenarios: LA01 to LA42. Note the old tasks.md says LA25 to LA36 cover M9 and M10. The spec builds the tests (its tasks 9.1, 10.3 and 11.3); the roadmap runs them once the spec is scheduled. R33's work-order budget extends `usage-budgets` (reservation, ancestry and per-owner allowance code). R37.4's staged approval is a new rule for bulk review. The spec's P0 prerequisites are rows in "Cross-spec dependencies"; they run one way, from P0 specs into it.

**Billing (old task 11.5).** Drafted as the `billing` spec under D51: a fixed quote that a lawyer approves and the client accepts for the exact amount, an invoice, payment before the work starts, and refunds. Not built and not scheduled; it has no milestone. Billing stays off in every environment until a recorded decision names the launch country and counsel has reviewed fee, tax and conduct rules (its Requirements 16 and 17). The old plan made 11.5 wait on 10.7 (pilot-entry approval).

**Mobile apps (D52).** Drafted as the `mobile-app` spec: native iOS and Android apps from one React Native and Expo codebase in `mobile/`, a second client of the same API, accounts and rules. It has no milestone and no P0 task depends on it. Work on its shared groundwork and chat started on 2026-11-28 by owner direction, on unmerged branches; nothing is released. A store release waits on the owner's decision (RM8) and the spec's open questions on builds and app identity.

**Deferred group 11 (still backlog, no spec).** 11.1 more jurisdictions and topics (after source gates, needs 10.15); 11.2 French, Portuguese, Spanish (after language evaluation, needs 10.15); 11.3 push-to-talk and speech (needs 10.7); 11.4 matter referrals and calendar (needs 10.7; `consent` Q3); 11.6 native Alvary handoff (needs 8.6 and 10.7; P0 manual export stays).

**`screening-and-consultation`.** The spec exists and parts of screening are implemented. The table tracks current ownership and gaps; it is not backlog and all retained P0 rows must feed M4.
| Piece | Old source | Where it lives | State |
|---|---|---|---|
| Professional accepts, declines or asks for information on a consultation request | R07.1 | Req 17; task 5.5, 6.2 | Not built |
| Enquiry-to-consultation workflow for direct chat and personal-agent entry | R18.1, old tasks 8.7, 8.8 | Req 14, 17, 23; tasks 5, 10; direct entry is retained P0 and depends on `consent` Q6 | Not built |
| Demonstration steps: automatic explanation, strategy review, durable wait, exact release, final client package, professional decision, accurate terminal status | R18.2, old task 8.11 | Req 14, 15, 17, 18, 24; task 11 (the journey), run by roadmap 5.2 and 5.3 | Not built |
| Conflict screening: recipient-specific states, party-package revisions, human decisions, field and role scope, expiry, the screener's inbox, exact Gate and Held-release lifecycle | R24.1 to R24.5, old task 8.10 | Req 1 to 13; tasks 1 to 4 | Built in part for screening only. Exact consent/Gate, sender quarantine, all opening-transition triggers, bounded reconciliation and fenced release are Not built; tasks 1 and 2 now specify the required implementation and regressions. |
| Minimal and substantive disclosure with named-recipient consent; sender-side early-content quarantine | R24.2, R24.3 | Req 2, 3, 10, 11, 12, 13 | Built in part for minimal screening package; separate exact consent, payload-free Held intent and release are Not built. |
| Final client package and exact recipient-approved share | R06.1, R06.2, old task 8.1 | Req 15; task 5.3 | Not built |
| P0 manual export with recipient and source rights | old task 8.6 | Req 20; task 7 (blocked on its Q11) | Not built |
| Sharing files and excerpts with a recipient | R20.7, `documents` 28.3, 28.4, 28.6 | Req 22; task 9 (blocked on its Q13) | Not built |
| Contract-to-opinion workflow with recipient-approved professional review and version-bound release | old task 8.9 | Req 21; task 8 | Not built |
| Scenarios | B09 to B12, A16 | task 1.5 labels the existing tests; task 11 supplies the journey; the roadmap runs them (5.2, 5.4) | Not run |
**`operations` (drafted).** The roadmap reads these parts and does not restate them:

| Piece | Where | Roadmap use |
|---|---|---|
| Evidence file format; live readiness checks; capability report | `operations` Req 8, 9, 24, 25; tasks 6, 12 | Gate for Requirement 5 |
| Deployed application is the real application; image digest, configuration and revision per evaluation | Req 26; task 9.2 | Requirements 14, 18 |
| Repository integrity (`.kiro`, licence, no tracked secrets) | Req 27; task 11.2 | Requirement 19 |
| Retention classes, backup test, provider record, privacy notice, incident procedures and one exercise | Req 29 to 31; task 13 | Requirement 15 (pilot entry) |
| Alerts, tested before the pilot | Req 33; task 16 | Requirement 15 |
| Operator action record | Req 32; task 15 | Requirement 12 (accountability) |
| Kiro hooks and usage record | Req 34; task 14 | Requirement 19 |
| Rate expiry | Req 28; task 8 | Requirement 5 (model access) |
| CI jobs | Req 23; task 11 | Requirement 23 |

Old items it now carries: 1.5 (tasks 1, 9, 11), 9.4 (task 13), 10.11 format (task 12), R08.1 record (task 15). It leaves to `presence`: profile reports, agent suspension, support-purpose access, data requests.

### Steering handoff

The roadmap does not edit steering. These are for the owner to adopt or refuse.

| # | Convention | Source in the repository | Steering file it would change | Raised by |
|---|---|---|---|---|
| S1 | Design system: tokens, contrast, motion, themes, the rule that components use semantic tokens only | `docs/design-system.md`, `frontend/src/design/tokens.css` | a new `design-system.md` steering file, or a section of `product.md` | `personal` Req 22.8 |
| S2 | Accessibility behaviours and the screenshot policy (axe scan, keyboard specs, per-OS screenshots, approve after look) | `docs/design-system.md` "Working with the system" | the same | `personal` Req 22.7, 22.8 |
| S3 | Writing style for client-facing and spec text: plain words, name who said what, no promises of representation, no filler | `docs/design-system.md` principle 1; the response-style rules used in these specs | `product.md` | roadmap |
| S4 | AWS region: steering says `us-east-1`; D37 and D39 say `eu-north-1`, EU inference profiles and Vertex `global` | `docs/06` D37, D39; `infra/cloud-run/README.md` | `stack.md`, `opensrc-references.md`, `trust-and-implementation.md` | `durable` Q3, task 5.2; `operations` Q14, task 10.1 |
| S5 | LangGraph, `AsyncPostgresSaver` and `create_deep_agent`: the code uses a hand-written ledger and agents | `durable` design Differences 5 | `stack.md`, `opensrc-references.md` | `durable` Q2, task 5.1 |
| S6 | Mock model provider allowed in staging by the factory | `durable` Q9 | `trust-and-implementation.md` | roadmap Req 14 |
| S7 | Evaluation-set exposure rule wording (what counts as exposure; fresh holdouts after exposure) | steering `opensrc-references.md` | `opensrc-references.md` | roadmap Req 6 |
| S8 | The package-integrity rule names `.kiro/specs/public-platform/implementation-plan.json`, `scripts/sync_implementation_plan.py` and the 0.8.0 preflight as the plan of record | `.kiro/steering/package-integrity.md`, `product.md`, `trust-and-implementation.md` ("Version 0.6 execution rules") | the same three | roadmap Req 23 |
| S9 | Spec count and legal-agent status: steering says thirteen feature specs and describes legal agents and billing only as post-P0 design. D51 added the drafted, unscheduled `legal-agents` and `billing` specs, and D52 the drafted `mobile-app` spec (sixteen feature specs) | `.kiro/steering/package-integrity.md` ("the thirteen feature specs"), `product.md`, `trust-and-implementation.md`; `docs/06` D51, D52 | `package-integrity.md`; optionally one sentence in `product.md` | roadmap Req 20, 23.6 |
| S10 | Native apps: steering's stack names only React, Vite and TypeScript on Firebase Hosting for the frontend. D52 adds React Native with Expo for the iOS and Android apps, as a second client | `docs/06` D52; `.kiro/specs/mobile-app` | `stack.md` (the Services table) | `mobile-app` Requirement 1 |

## Data Models

The roadmap adds no database table. Records are JSON files in `backend/evidence/`, as the existing evidence files are. Each carries a `schema` string (the existing files use `recourse-local-verification-v1` style names). The format extends `operations` Requirement 24 (dated JSON; date, scope, boundaries, commit or hashes; a new check is a new file). Gate records are named `gate-<requirement>-<item>-<date>.json` in `backend/evidence/`. There is no second folder and no second format.

### EvidenceRecord

| Field | Meaning |
|---|---|
| `schema` | `recourse-gate-evidence-v1` (adds `gate`, `kind`, `outcome`, `stale_if` to the fields `operations` Requirement 24 already requires) |
| `gate` | Roadmap requirement number and item, for example `5.1 vertex_primary` |
| `kind` | `local`, `deployed`, `live`, `review`, `approval`, `pilot` |
| `build` | git sha and image digest of the checked build |
| `datasets` | dataset ids and hashes used, if any |
| `checked_at`, `checked_by` | date and person or tool |
| `outcome` | `pass`, `fail`, `blocked`, `not_run` |
| `error_class` | for `fail` and `blocked`: for example `credential_missing`, `region_unavailable` |
| `artifacts` | pointers to logs, test output hashes, screenshots |
| `stale_if` | list of bound inputs; a change to any makes the record stale |

A `local` record can never satisfy an exit item that needs `deployed` or `live`.

### DatasetManifest and ExposureEntry

| Field | Meaning |
|---|---|
| `dataset_id`, `version`, `hash` | identity |
| `purpose` | `development`, `owner_simulation`, `frozen_release`, `category_fixture`, `regression` |
| `split` | for the 60-case set: the five buckets with counts |
| `families` | fixture-family ids; each family in one purpose only |
| `thresholds` | pass thresholds fixed before tuning |
| `reviewers` | qualified reviewers and what each checked |
| `exposure` | list of `{case_id, seen_at, by, reason}` |

### ApprovalRecord

| Field | Meaning |
|---|---|
| `type` | `pilot_entry`, `pilot_completion`, `category_activation`, `recording_release` |
| `scope` | category and version, jurisdiction, source set, professionals, user count |
| `inputs` | evidence record ids and their hashes at approval time |
| `approvers` | named people and capacities |
| `valid_until` | expiry or review date |
| `supersedes` | previous record, if any |

An approval is stale when any input hash changes (Requirement 2.8).

## Key invariants

1. A milestone is Met only if all its dependencies are Met and every exit item has a current evidence record of the right kind.
2. The execution order is M4, M6, M7, M5, whatever the ids.
3. Pilot entry, pilot completion and category activation are three records made by three acts. None is implied by another or by implementing the activation controls.
4. A fixture, a test double, a mock provider, a simulated clock or a configured name is never live evidence.
5. A frozen case that has been seen in tuning is exposed and cannot be release evidence again.
6. No P0 task or milestone M0 to M7 depends on legal agents or on deferred group 11.
7. Every old R01 to R38 criterion and every old task id has exactly one row in the trace table.
8. A blocked gate is reported. The roadmap never substitutes a staged scene.
9. The roadmap writes no steering file and no other spec.

## Correctness Properties

The roadmap is a plan, so these are properties of its records and its graph. They can be checked by a script over the evidence folder and the spec files, and by Hypothesis for the graph.

### Property 1: Evidence before status
For any milestone recorded Met, every exit item has an evidence record whose `outcome` is `pass`, whose `kind` is at least what the item needs, and which is not stale.

**Validates: Requirements 2.1, 2.8, 3.1, 3.2, 3.4**

### Property 2: Order
For any milestone recorded Met, its dependencies are Met; M5 Met implies M4 and M7 Met; M7 Met implies M6 Met; M6 Met implies M4 Met.

**Validates: Requirements 1.1, 1.2**

### Property 3: Separate grants
For any activation record, a pilot-completion record and a pilot-entry record exist that were made earlier, by separate acts, and none of the three records has the same id or the same signature as another.

**Validates: Requirements 15.2, 16.1, 16.3, 16.6**

### Property 4: Frozen set integrity
For any frozen release case, no exposure entry exists, or the case is excluded from every release pass count. No fixture family appears under two purposes.

**Validates: Requirements 6.1, 6.3, 6.4**

### Property 5: Staleness
For any evidence or approval record and any change to a bound input listed in `stale_if`, the record is treated as stale and the milestone items that cite it reopen.

**Validates: Requirements 2.8, 16.4**

### Property 6: Live claims need live records
For any exit item that requires `deployed` or `live` evidence, a `local` record or a record with outcome `blocked` or `not_run` never satisfies it.

**Validates: Requirements 5.3, 5.4, 3.4**

### Property 7: Graph validity
The task graph in `tasks.md` is acyclic; every id in a wave exists in the task list; every task is in a later wave than each of its listed prerequisites; no task in the P0 path depends on a backlog item.

**Validates: Requirements 4.2, 1.4**

### Property 8: Trace completeness
For any id in old R01.1 to R38.9 and old tasks 1.1 to 12.17, the trace table has exactly one row, and the row names a home, a status or MISSING.

**Validates: Requirements 23.1, 23.2**

### Property 9: Index completeness
For any open question in any of the sixteen feature specs, the index in `requirements.md` lists it in exactly one row, with its spec and number.

**Validates: Requirements 24.1, 24.2**

### Property 10: M4 evidence is omission-sensitive
For any roadmap state that records M4 as Met, current deployed and regression evidence exists for the complete operations-owned notification API/storage/event path and personal-owned authenticated display/read/navigation surface; the owner-only immutable Matter export bound to an exact revision; atomic Matter deletion with document/storage handoffs, dependent invalidation, queued-work cancellation, no stale resurrection and truthful retention status; exact Gate consumption at every protected point; versioned request/exact-output boundary validation; server binding and display of all six reply scopes; exact-Gate-filtered substantive scope choices; release after every Gate-opening transition with reconciliation no later than five minutes; cross-store quarantine isolation; and exactly-once release under the Original intent identity and one budget reservation across duplicate, concurrent and revocation races. Removing or staling any one of those records prevents M4 from being Met.

**Validates: Requirements 2.6, 2.9, 3.1, 3.6**

## Error Handling

| Condition | Effect | Where |
|---|---|---|
| A live check needs a credential the owner has not supplied | Record `blocked`, `error_class` `credential_missing`; M4 stays Blocked | Requirement 5.4 |
| A provider serves a model only in another region | Record the finding; ask for a decision record before private data is sent | Requirement 5.5 |
| An exit item's input changes after evidence | Mark the record stale; reopen the item and every milestone that cites it | Requirement 2.8 |
| A frozen case is seen during tuning | Add an exposure entry; require fresh holdouts | Requirement 6.3, 6.4 |
| A critical failure is found | Block M5, M6, M7; suspend the affected category if it is live | Requirement 12 |
| An M4 notification, Matter lifecycle, Gate/scope or held-release evidence item is missing or stale | Keep M4 Blocked or Not met; do not infer coverage from a broad end-to-end pass | Requirements 2.6, 2.9; Property 10 |
| A gate is blocked near the deadline | Report it; do not stage a scene or drop scope | Requirement 1.3, 18.7 |
| Two specs claim one requirement | List it in "Overlaps and conflicts"; the owner decides | Requirement 4.5 |
| A trace row is MISSING | The old spec cannot be deleted | Requirement 23.2 |
| A script still reads `public-platform` | Port it first; deleting the folder would fail CI (`test_spec_plan.py`) | Requirement 23.3 |

## Testing Strategy

The roadmap has little code. Its checks are scripts and reviews.

**Checks to write (tasks in `tasks.md`):**

- A script that reads `tasks.md` and verifies Property 7: acyclic, ids exist, order of waves. It replaces `scripts/sync_implementation_plan.py --check` for this spec; the CI `spec` job and `test_spec_plan.py` must move with it (conflict C21).
- A script that reads the trace table and the old spec and verifies Property 8.
- A script that reads the index and the sixteen feature specs and verifies Property 9.
- A script that reads `backend/evidence/gates/` and the status table and verifies Properties 1, 2, 5, 6 and 10. Property 10 uses explicit evidence keys for operations notification storage/API/events, personal display/read/navigation, exact-revision Matter export, atomic Matter deletion and its private-document/operations/durable handoffs, invalidation/cancellation/no-resurrection/truthful status, Gate consumption, request/output boundary, six-scope binding/display, Gate-filtered substantive choices, every opening transition, bounded reconciliation, quarantine isolation and Original-identity exactly-once release; a broad journey record cannot substitute for a missing key.
- A scenario-marker convention: every test that exercises an A, RDA or B scenario carries its id, so the table in "Scenario families" can be generated and the gate runs by id. `research` task 11.1 starts this; the roadmap extends it to all specs.

**Reviews:**

- The owner reads the trace table and the conflict table before the old spec is deleted.
- A legal reviewer checks the 60 cases and the category fixtures.
- An accessibility reviewer runs the journeys of Requirement 13 with a screen reader and at low bandwidth.

**Property tests.** Properties 2, 3, 4, 7 and 10 are checkable with Hypothesis over generated milestone, graph and evidence-record sets. Property 10 generates subsets of the fixed M4 evidence keys and must fail whenever any key is absent or stale. The repository already uses Hypothesis (`backend/.hypothesis`).

### Specification and plan alignment

The targeted specification corrections are complete:

- M3 includes `runtime:14.3`, `runtime:16.1`, `builder:11.2` and `builder:13.1`, so boundary validation, publication-policy regressions and the versioned dependency manifest are explicit feeds.
- M4 includes the required runtime scope/Gate tasks, `durable:3`, `builder:11.2`, `builder:13.1` and `consent:9.6`. It now explicitly names `operations 17` plus `personal 8.3` for the complete notification path and `matters 8.6` for Requirement 25 export/deletion. Roadmap task 4.3 must consume the same evidence.
- Screening task 2.2 covers every Gate-opening transition, including restored Screener permission and restored active Recipient status, bounded reconciliation, terminal-intent rejection and retry of valid non-terminal releases. Screening task 2.3 and consent task 8.3 own the quarantine and Original-identity regressions.
- Runtime task 7.2 and research tasks 7.1/7.2 use Professional-owner policy for individual and firm agents. Runtime task 15.1 is unblocked, and Requirement 35.10 now uses the six-scope conditional UI contract.
- Roadmap task 5.3 and the machine plan include `research` 7.3 and 7.4.

These are specification and dependency corrections only. The corresponding application code, tests, live checks and gate evidence retain the **Not built**, **Partial**, **Not met** or **Blocked** statuses recorded below. The package refresh succeeded before the latest requirement edits. The normal post-edit manifest and reading-edition refresh will follow this design-only change and does not count as implementation evidence.

Task-plan follow-up remains required because this request forbids task and machine-plan edits: remove the stale blockers and requirement references from personal task 8.3 and matters task 8.6; add the operations/private-documents/durable prerequisites; add `matters:8.6` and explicit notification leaf evidence to the canonical M4 feed and roadmap task 4.3; then run the plan validator before refreshing the package.

## Current state and gaps

Status values: **Met**, **Partly met**, **Not met**, **Blocked**. Evidence comes from current application symbols, tests and recorded evidence files; corrected specification files define target work but do not count as implementation evidence. Dated staging and read-only live checks were recorded on 2026-11-20 and 2026-11-25 (`backend/evidence/gate-4.1-open-alvary-2026-11-20.json`, `backend/evidence/gate-4.2-open-alvary-adapter-2026-11-25.json`, `backend/evidence/gate-5.1-cloud-run-deploy-2026-11-20.json`, `backend/evidence/gate-5.1-vertex-primary-2026-11-20.json`, `backend/evidence/gate-5.1-worker-reconcile-and-storage-2026-11-20.json`, and `backend/evidence/gate-5.1-bedrock-eu-north-1-2026-11-20.json`), alongside the earlier local acceptance run `backend/evidence/local-acceptance-checks-2026-11-08.json`. No milestone is Met yet.

### Milestones

No milestone is Met today.

| Milestone | Status | Evidence | What is missing |
|---|---|---|---|
| M0 | Partly met | 1.2: package version 0.9.0 passes `check_spec_package.py`, `sync_implementation_plan.py --check`, and `check_roadmap.py`. 1.4: stack adopted; `infra/cloud-run/documents-setup.md` and `backend/evidence/gate-5.1-cloud-run-deploy-2026-11-20.json` / `backend/evidence/gate-5.1-worker-reconcile-and-storage-2026-11-20.json` record the deployed staging API (`recourse-api`), private worker with ClamAV 1.4 sidecar (`recourse-worker`), Cloud SQL migration job (`recourse-migrate`), queue `recourse-jobs` (`RUNNING`), scheduler `recourse-reconcile` (`200`), private GCS bucket posture, and Firebase Hosting, with live probes `/readyz` `200` (since moved to `/health` and `/ready` in `8a43823`), `/v1/coverage` `200`, `/v1/my-agent` `401`, `/docs` `404`, and private worker refusal `404`. `.github/workflows/ci.yml` exists | 1.5 (`operations` tasks 1, 9, 11): service-file/image checks of `operations` 1.2 and startup capability log verification remain open; custom domain `getrecourse.tech` (moved from `recourse.alvary.ai` on 2026-11-24) still needs its Firebase Hosting, Clerk and Google sign-in DNS/config records; real signed-in Clerk browser check is open; AWS Bedrock in `eu-north-1` is blocked (`backend/evidence/gate-5.1-bedrock-eu-north-1-2026-11-20.json`); Cloud Logging retention, exclusions and alerts are unverified; no CI run result is recorded. 1.6: remote `origin` is `https://github.com/ruhu-inc/recourse.git` (public visibility to be confirmed before submission); `LICENSE` (MIT) is present; `.kiro` is not in `.gitignore`; seventeen specs (sixteen feature specs plus the roadmap) are tracked. 1.7: `KIRO_USAGE.md` is updated to 2026-12-01; `.kiro/hooks/` still holds only a README, so no hook has fired (`operations` task 14) |
| M1 | Not met | Local tests: `test_lease_guards.py`, `test_durable_step.py`, `test_private_step_ledger.py`, `test_professional_step_ledger.py`, `test_restart_recovery.py`, `test_task_controls.py`, `test_worker_service.py`; deployed scheduler OIDC reconcile `200` and queue `RUNNING` in `backend/evidence/gate-5.1-worker-reconcile-and-storage-2026-11-20.json` | 2.3: `identity 6.1` route walk and `matters 9.1` not done. 3.7: `durable 8.1 to 8.3` (live Cloud Tasks client-task wake, browser closure, and worker restart recovery on the deployed worker; B01 to B04 as one check) not run; `infra/cloud-run/README.md` section 6 steps 4, 6, 7 and 8 remain NOT RUN |
| M2 | Partly met | `backend/tests/test_m2_network_proof.py::test_m2_full_network_proof` (one personal and two professional principals, locally); review, takeover and forged-sender rejection are built (`runtime`, `consent` designs) | Full five-class memory lifecycle is Not built in `matters` (Requirements 20 to 24), including cross-session retrieval, inspection, dispute, forgetting and derived-artifact invalidation. Pause/resume/cancellation and professional suspension are not fully evidenced on queued and waiting work (`presence` Requirements 27 to 29). The direct client-to-professional path under its immutable entry grant is not evidenced. Follow-ups remain blocked on `consent` Q7 and have no complete response-shape, scope, budget and durable wait/resume evidence. Live real-inbox and restart proof is not done. The machine plan states these exit conditions; no evidence satisfies them yet. |
| M3 | Partly met | Builder with requirement coverage, action-free simulation and explicit publication are built (`builder` design; `backend/evidence/local-professional-builder-checks-2026-11-07.json`, with its stated limits); commit `cb7301d` added content-derived pipeline hashes, CLI-only evaluation run recording with two-reviewer checks, verification state machine/history, and category-approver roster enforcement | No restrict, pause or rollback control (`builder` task 6). Compatibility/legacy publication closure (`builder` 9.2) is not built. Category admission/recheck wiring and owner-policy publication rules across every path remain incomplete, and the request/exact-output validator plus missing-category split (`runtime` 14.3, 16.1) lack full gate evidence. B17 to B20 have no recorded run. M3 performs no pilot or category activation. |
| M4 | Blocked | Core P0 workflows are built and staging-deployed; Open Alvary authenticated contract (`backend/evidence/gate-4.1-open-alvary-2026-11-20.json`) and read-only live adapter (`backend/evidence/gate-4.2-open-alvary-adapter-2026-11-25.json`: 269 catalogued sources, 187 open full-text sources, 473 published versions across `ng` and `rw`) passed; Vertex AI primary model ping passed (`backend/evidence/gate-5.1-vertex-primary-2026-11-20.json`); held-assessment review handoff, outbox/reconcile sweeps, notifications UI/API, and research quality improvements (tolerant quote location, whole-document indexing/read windows) are built in code | AWS Bedrock in `eu-north-1` is blocked (`backend/evidence/gate-5.1-bedrock-eu-north-1-2026-11-20.json`, `0.0` quota; staging routes bulk/fallback to Vertex AI Gemini). Live signed-in Clerk session, end-to-end Cloud Tasks client wake, live worker restart recovery, and live ClamAV upload/EICAR scan checks remain open. Open Alvary dated queries currently return no text (current-law queries retry undated with limits disclosed). Complete M4 omission-sensitive evidence (exact Gate consumption at every protected point, versioned request/output boundary, server-bound all-six scopes, sender quarantine, every Gate-opening trigger, bounded reconciliation, owner-only exact-revision Matter export and atomic deletion lifecycle, OCR/viewer/anchor paths, and full A/RDA/B scenario gate runs) is not yet recorded. M4 enables no category. |
| M6 | Not met | none | Depends on M4; retention, provider handling and incident procedures not approved; no professional approver named (RM1) |
| M7 | Not met | Category gate, suspension mechanism, content-derived pipeline hash, CLI-recorded evaluation runs and category-approver roster enforcement exist in code (`cb7301d`; `research` Requirements 19 and 22 partly) | Depends on M6; matter topic/category implementation (`matters` 5.4); no frozen category template or reviewed fixtures |
| M5 | Not met | `docs/SUBMISSION-DISCLOSURE.md` reconciled 2026-12-01; `KIRO_USAGE.md` updated 2026-12-01; no cloud credits / no AWS in use recorded (`f1e48b1`) | Depends on M4 and M7. Rules review `backend/evidence/kiroween-rules-review-2026-11-06.json` is `in_progress`; category `Frankenstein` is "conditional"; submission period closes 2026-12-04T22:00Z in that record |
| M8 to M10 | Not met | Unscheduled backlog (Requirement 20); M8–M10 legal-agent records, APIs, work plans and UI scaffolding exist in code, and billing core plus a provider adapter seam exist in code | Autonomous legal-agent worker runner, live payment processor, evaluation, and enablement are not built or scheduled; no P0 milestone depends on them |

### Gates

| Req | Gate | Status | Evidence and gaps |
|---|---|---|---|
| 5 | Live readiness | Partly met | Dated 2026-11-20 and 2026-11-25 gate records pass for staging Cloud Run/Hosting deploy (`backend/evidence/gate-5.1-cloud-run-deploy-2026-11-20.json`), Vertex AI `gemini-3.8-flash` on `global` (`backend/evidence/gate-5.1-vertex-primary-2026-11-20.json`), private worker reconcile/ClamAV sidecar start/Cloud Tasks queue/GCS bucket posture (`backend/evidence/gate-5.1-worker-reconcile-and-storage-2026-11-20.json`), Open Alvary authenticated contract (`backend/evidence/gate-4.1-open-alvary-2026-11-20.json`), and read-only live Open Alvary adapter (`backend/evidence/gate-4.2-open-alvary-adapter-2026-11-25.json`). **Blocked:** AWS Bedrock `eu-north-1` (`backend/evidence/gate-5.1-bedrock-eu-north-1-2026-11-20.json`, `PermissionDeniedError` / `0.0` quota). **Still not run:** capability snapshot, signed-in Clerk browser session, end-to-end Cloud Tasks client wake and worker restart recovery, live ClamAV upload/EICAR scan, and step-duration limits (`infra/cloud-run/README.md` §6) |
| 6 | Datasets | Not started | No manifest, split, thresholds or exposure log exist; topic and jurisdiction not chosen (RM2) |
| 7 | 60 + 24 | Not started | The 60 cases cannot be written before RM2; the 24 have no case list |
| 8 | A01 to A16 | Not run | Most scenarios have mapped tests (see tables above); none is labelled or run as a gate; A16 needs `screening-and-consultation` task 11 |
| 9 | RDA01 to RDA24 | Not run | Partial coverage; RDA12 Blocked (no OCR); RDA18 and RDA24 Not built |
| 10 | B01 to B28 | Not run | B01 and B02 have executed unit tests; B03, B04 have no dispatcher gate run; B09 to B12 have tests (`test_conflict_screening.py`) with no B label (`screening` task 1.5); B21 to B28 have none |
| 11 | Builder validation | Not run | Only the local builder checks of 2026-11-07, with limits recorded |
| 12 | No critical failures | Not verified | No formal review. Ownership conflicts C1 to C22 are resolved, including owner-approved C10. Agent release blockers from the platform review were closed in code (`cb7301d`); still-unanswered product implementation choices and live-gate gaps remain open. |
| 13 | Accessibility and low-bandwidth | Partly done | Automated: axe scans of 8 screens, keyboard specs, 22 screenshots against the preview (`docs/design-system.md`, `frontend/e2e/`). Manual: screen-reader passes, 200% zoom, real clients and low-bandwidth are listed there as "Not yet covered" |
| 14 | Public-pilot and integration honesty | Partly done | Deployment check refuses the mock provider (`durable` Q9 notes the factory allows it in staging); `/docs` `404` on deployed staging is confirmed in `backend/evidence/gate-5.1-cloud-run-deploy-2026-11-20.json`; `cb7301d` refuses deployed web grounding until metered and blocks dirty-tree releases; `runtime` design 8.6: no code path turns the release flag on in a deployed environment; `frontend` preview fixtures are outside the production build per the design-system doc. Not independently verified |
| 15 | Pilot entry | Not met | See M6 |
| 16 | Completion and activation | Not met | See M7 |
| 17 | Outcome reporting | Not started | No cohort defined |
| 18 | Recording | Not started | After M7 |
| 19 | Submission | Partly met | See M0 for 1.6, 1.7; `docs/SUBMISSION-DISCLOSURE.md` reconciled 2026-12-01 (no cloud credits / no AWS in use per `f1e48b1`); `KIRO_USAGE.md` updated 2026-12-01; rules review `in_progress` |
| 23 | Retire the old spec | Partly built | Done in the 0.9.0 migration: the plan moved to `roadmap/implementation-plan.json`, the three scripts, `manifest.json`, `test_spec_plan.py`, the CI `spec` job, `KIRO_START_HERE.md`, `README.md`, `docs/05`, the steering pointers and the reading edition now read the per-feature specs; the old spec is deleted and the HTML edition removed (no generator). `scripts/check_roadmap.py` exists and checks Properties 2, 7, 8 and 9 and the shape of evidence files. Open: Properties 1, 5 and 6 over gate records (task 2.1, after task 1.1). Roadmap task 2.2's D50/C10 ownership work is complete and needs no further owner confirmation; only genuinely unanswered product implementation choices and any permitted decision-log maintenance remain outside that completed migration. Files that read `public-platform` before the migration (kept for the record): `backend/tests/test_spec_plan.py`, `scripts/check_spec_package.py`, `scripts/refresh_spec_manifest.py`, `scripts/sync_implementation_plan.py`, `manifest.json`, `KIRO_START_HERE.md`, `README.md`, `docs/05-delivery-and-validation.md`, `KIRO_USAGE.md`, `.kiro/steering/package-integrity.md`, `Recourse-Platform-Foundation.md` and `.html`. Evidence files that name it are dated records and stay as they are |

### Observed behaviours not stated as requirements

1. `scripts/check_spec_package.py`, `scripts/sync_implementation_plan.py --check` and `scripts/check_roadmap.py` validate the per-feature layout: sixteen feature specs plus the roadmap, seventeen specs total (thirteen P0 specs, the unscheduled `legal-agents` and `billing` added by D51, and the unscheduled `mobile-app` added by D52). They check planning records only; none shows that a task is built or a milestone met.
2. The old `tasks.md` shows only 1.2 and 1.4 as `[x]`. Many tasks are built in code and unchecked. The feature specs list only the remaining work.
3. `KIRO_USAGE.md` header and entries are reconciled as of 2026-12-01; final submission Summary remains to be written before submission.
4. `infra/cloud-run/README.md` is aligned with `documents-setup.md` and the 2026-11-20/25 `backend/evidence/gate-*.json` records (staging deployed; Bedrock blocked; remaining live checks open).
5. The `usage-budgets` and `durable-runtime` text gave opposite owners for R33; both now say `legal-agents` (conflict C13, resolved; moved from the roadmap by D51).
6. `backend/evidence/` holds six dated 2026-11-20 and 2026-11-25 gate records (`gate-4.1-open-alvary-2026-11-20.json`, `gate-4.2-open-alvary-adapter-2026-11-25.json`, `gate-5.1-cloud-run-deploy-2026-11-20.json`, `gate-5.1-vertex-primary-2026-11-20.json`, `gate-5.1-worker-reconcile-and-storage-2026-11-20.json`, and `gate-5.1-bedrock-eu-north-1-2026-11-20.json`) alongside earlier local and rules-review records; live Clerk sign-in, end-to-end Cloud Tasks wake/restart recovery, and evaluation/pilot records remain open.

## Differences from the old spec

1. **Role.** The old spec held requirements, design and tasks for the whole product. This spec holds only the plan, the gates and the backlog. Product behaviour is in the feature specs: thirteen for P0, plus the unscheduled `legal-agents`, `billing` and `mobile-app`.
2. **Milestones kept.** M0 to M7 keep their ids, dependencies and order (M4 → M6 → M7 → M5). Their exit tasks are now restated against feature spec tasks. The old `implementation-plan.json` is not copied; the graph is in `tasks.md`.
3. **Gates become requirements.** The old tasks 1.3, 5.17, 10.1 to 10.15 were tasks. Here they are Requirements 5 to 19 and roadmap tasks 3 to 7, because they are not built features.
4. **Status is recorded.** The old plan had `[x]` only for 1.2 and 1.4. This design states each milestone's status with evidence and says "not verified" where nothing exists.
5. **Conflicts are listed and resolved.** The old plan had one task list and could not show two specs claiming one change. This design lists 22, all resolved in the feature specs.
6. **The missing spec now exists.** Old group 8 (consultation, screening, export) is carried by `screening-and-consultation` (Requirement 21 here tracks it). Old tasks 1.5 and 9.4 sit in `operations`.
7. **Legal agents and billing are specs, not scheduled.** The old group 12 had 17 tasks with dependencies, and old task 11.5 named billing. Under D51 both are drafted feature specs (`legal-agents`, `billing`) with their own task graphs. Legal agents keep milestones M8 to M10. Neither is scheduled until the owner decides when it is built (RM6, RM7), and no P0 task depends on either.
8. **Steering handoff.** The design system and drift items were not in the old plan.
9. **One question index.** The old plan had no list of open questions; each new spec has its own. Requirement 24 merges them.
10. **No more `Trace Rxx` pointers in tasks.** Tasks in the feature specs carry `_Requirements:_` lines; the old `Trace R..` notes are replaced by the trace table below.

## Old spec trace

This section answers one question: where did each thing in `.kiro/specs/public-platform/` go? The owner reviews it before the old spec is deleted (Requirement 23).

How it was made. The criterion table lists all 222 acceptance criteria of old R01 to R38 (counted from `public-platform/requirements.md`). The "Carried by" column is built from the `_Traces to old spec_` lines in the thirteen feature specs. A reference that only says a criterion "belongs to" another spec is not counted as carrying it. The task table lists all 115 task ids in the old `implementation-plan.json` (1.1 to 12.17, including deferred group 11 and the legal-agent tasks). Its "New home" column comes from the `old tasks` lines in the feature specs and from the roadmap's own tasks. I did not run a script that checks the claims against the code; where a status says "Built", the evidence is the feature spec's own "Current state and gaps" table.

Spec names are short: `identity`, `matters`, `personal`, `consent`, `presence`, `builder`, `runtime`, `durable`, `budgets`, `research`, `documents`, `operations`, `screening`, `legalagents`, `billing`, `mobile`. A number is a requirement of that spec. `roadmap N` is a requirement of this spec. Task ids in the task table are `spec task N.M`.

Status words. **Carried**: a feature spec requirement states it. **Roadmap**: this spec states it. **Backlog**: no spec and scheduled nowhere; roadmap Requirement 20. A row carried by `legalagents` or `billing` is **Carried** with the note "Unscheduled": the spec states it, and no milestone schedules its tasks (roadmap Requirement 20). **Handoff only**: a spec names another spec as owner and nothing carries it yet (no row uses it after the screening spec was drafted). **MISSING**: no spec, backlog entry or gate carries it.

Result for criteria (re-checked after the conflicts were resolved and `screening-and-consultation` was added). No criterion is MISSING. R07.1, R18.1, R18.2 and R24.1 to R24.5 now have a home in `screening-and-consultation` (Requirements 17, 14 and 23, 14 to 18 and 24, and 1 to 13); R24 is built in part (screening code and 38 tests exist and the spec describes them), the rest is not built. R18.5, R18.6 and R15.2 are carried by the roadmap alone. R33.1 to R33.6 and R37.4 had the roadmap backlog as their one owner (conflict C13) until D51 moved them to `legal-agents`; see the update below. Two criteria are carried differently from how they were written: R12.1 (`durable` Differences 2) and R01.3 (the `matters` trace line omits it). Screening also carries distinct parts of R05.5, R06.1 to R06.4, R09.4, R13.3, R13.4, R14.1, R14.3, R16.8, R18.3, R18.4, R20.7, R22.4 and R22.5; each is listed in that row.

Result for tasks (re-checked the same way). MISSING: none. Old task 8.6 (P0 manual export) now has a home in `screening` Requirement 20 and task 7 (blocked on its Q11). Old task 8.9 (contract-to-opinion review and version-bound release) now has a home in `screening` Requirement 21 and task 8, with the RDA24 test in `documents` task 10.7. One thing for the owner to judge: `research` Requirements 14.9 and 15.7 say a `lawyer_review` outcome has no reviewer path (RDA21), and only `screening` Requirement 21.3 describes a professional's review of an assessment; `professional-agent-runtime` Requirement 37 and task 18 now state that reviewer path (RDA21; not built, blocked on its Open question 19). Old tasks 8.1, 8.3, 8.4, 8.5, 8.7, 8.8, 8.10 and 8.11 are split between `consent`, `runtime`, `durable` and `screening` as their rows say. Old tasks 1.1, 1.4, 5.5 and 6.5 were repointed because a task they named was merged or removed (`research` 12.x, `durable` 5.2).

Update 2026-11-15 (D51). R29.1 to R38.9 moved from roadmap backlog to `legal-agents` Requirements 1 to 10, criterion for criterion (R29 is Requirement 1, R38 is Requirement 10). R33.1 to R33.6 and R37.4 therefore have `legal-agents` as their one owner (C13). Old tasks 12.1 to 12.17 moved to `legal-agents` tasks, and old task 11.5 to `billing`. Old tasks 11.1 to 11.4 and 11.6 stay backlog. MISSING: none.

### Acceptance criteria R01 to R38

| Old criterion | Gist | Carried by (new spec, requirement) | Status | Note |
|---|---|---|---|---|
| R01.1 | When a visitor opens the app, provide guidance, lawyer discovery and prof | identity 7, 17, 18; personal 16 | Carried; entry open | `personal` Q1 owns the signed-out page (C7); `identity` Q2 points to it. |
| R01.2 | When a jurisdiction or topic is unsupported, state the coverage gap and o | personal 15, 16 | Carried |  |
| R01.3 | Store conversation language independently from jurisdiction and source la | matters 1; consent 16; personal 15, 16 | Carried | The `matters` trace line omits R01.3; its Req 1.5 keeps language and jurisdiction apart. |
| R02.1 | When a signed-in user creates an inquiry, bind it to that authenticated o | consent 6; documents 1; identity 1, 2, 3, 17, 20; matters 1, 2, 17 | Carried |  |
| R02.2 | When a fact is corrected, preserve provenance and increment the record re | documents 16; matters 4, 11 | Carried |  |
| R02.3 | When jurisdiction changes, invalidate derived applicability and retrieve | consent 7, 11, 16; matters 5, 6, 13, 19; research 8, 16 | Carried |  |
| R02.4 | Reject unauthorised object access regardless of submitted object identifi | documents 1, 4, 16, 25, 30; identity 3, 6, 14, 20, 21; matters 2; operations 12 | Carried |  |
| R03.1 | When generating a legal claim, attach a valid permitted passage and sourc | personal 10; research 5, 12, 13, 24, 25 | Carried |  |
| R03.2 | When a citation is selected, show the original passage and canonical meta | research 18, 24 | Carried |  |
| R03.3 | When status or historical applicability is unknown, disclose the uncertai | research 11, 24 | Carried |  |
| R03.4 | Not use a sign-in test corpus or model memory as verified legal authority | personal 10, 15; research 1, 25 | Carried |  |
| R04.1 | Filter published profiles by supported jurisdiction, practice area and la | consent 2; presence 1 | Carried; language part open | `consent` Q9 (language in matching). |
| R04.2 | Display verification state and distinguish unknown availability or fees. | consent 1, 2, 5; presence 7, 9, 11, 33 | Carried |  |
| R04.3 | When no profile matches, show no match rather than manufacture a recommen | consent 3 | Carried |  |
| R04.4 | When verification expires or is revoked, remove the verified state and pa | consent 1; presence 4, 7, 8, 9, 11, 27, 28, 29, 33 | Carried |  |
| R05.1 | Version scope, FAQs, fields, tools, delegation policy and escalation rule | builder 1, 2, 3, 4, 6, 19; identity 12; presence 3; runtime 6 | Carried | FAQ authoring is `builder` Q6. |
| R05.2 | When a professional previews a configuration, prevent real external actio | builder 8, 9, 15, 19 | Carried |  |
| R05.3 | When an agent starts, identify the AI and its professional owner. | identity 16; presence 21; runtime 10 | Carried |  |
| R05.4 | When asked to exceed approved scope, decline or escalate. | runtime 5, 7, 11, 13, 14 | Carried |  |
| R05.5 | Not infer professional engagement from an AI conversation. | runtime 12; screening 18 | Carried | Terminal status of a consultation request (screening 18). |
| R06.1 | Before delivery, show the recipient and exact package for approval. | consent 5, 6, 7, 8, 20, 21; screening 3, 14, 15, 20, 21, 22 | Carried | Applied to screening, consultation, export, review and sharing packages. |
| R06.2 | When recipient or package changes, require renewed approval. | consent 7, 8, 11, 20; screening 3, 15 | Carried | Applied to screening and consultation packages. |
| R06.3 | When delivery is retried, reuse the action identity and prevent duplicate | consent 20; screening 3, 16 | Carried | Retry of a screening request and of consultation delivery. |
| R06.4 | When delivery is pending, not label it accepted, booked or engaged. | consent 23, 24, 25; personal 14; screening 13, 16, 18 | Carried | Pending consultation delivery is not accepted, booked or engaged. |
| R07.1 | Allow the assigned professional to accept, decline or request information | screening 17 | Carried | Professional accepts, declines or asks for information. Not built. |
| R07.2 | Allow professional connection requests, acceptance, decline and blocking. | presence 22, 23, 24, 26 | Carried |  |
| R07.3 | When a connection is accepted, grant no access to private client records. | consent 17; presence 25 | Carried |  |
| R07.4 | Before a matter referral, obtain recipient-specific sharing authority. | consent 17 | Carried as open question | `consent` Q3. |
| R08.1 | Support profile reporting, agent suspension and accountable support acces | identity 5, 6; operations 32; presence 5, 6, 8, 10, 20, 28, 29, 30, 31, 32 | Carried | Resolved (C1, C2): `presence` owns suspension, reports, support access and data requests; the operator record is `operations` 32. |
| R08.2 | Keep public legal sources separate from private inquiry indexes. | documents 23, 27; operations 29, 30 | Carried |  |
| R08.3 | Pass legal-source, privacy, consent and retry gates before public pilot. | operations 15, 16, 33 | Carried + roadmap gate | Alerts and tested failures: `operations` 33; the gate before pilot is roadmap 14, 15. |
| R08.4 | Isolate test fixtures and label planned integrations; the recorded applic | documents 29; identity 2; operations 1, 4, 7, 26 | Carried + roadmap gate | Fixture isolation is checked by roadmap 14 before any recording. |
| R08.5 | Implementation SHALL follow the explicit task prerequisites and milestone… | identity 4; operations 2, 3, 5, 6, 8, 9, 10, 11, 14, 23, 24, 25 | Carried + roadmap | Two parts: plan order moves from implementation-plan.json to the roadmap graph (roadmap 4, 23); "test-only success is not live access" is `identity` 4, `operations` 5, 24, 25. |
| R08.6 | Selected deployment SHALL use dedicated authenticated Cloud Run worker… | durable 18, 19, 21, 22, 26; operations 3, 5, 6, 17, 18, 19, 20, 21, 22 | Carried | Worker Services in europe-west1: `durable` 18 to 22, 26; deployment: `operations` 19 to 22. Decision-record rule for changes: `durable` Q3. |
| R09.1 | Maintain stable agent identity independently from chat sessions, tasks an | identity 8, 9; personal 3, 21 | Carried |  |
| R09.2 | Support source-grounded research, explanation and advice within approved | personal 1, 10, 18, 20 | Carried |  |
| R09.3 | When a user returns in a new session, retrieve relevant authorised matter | matters 3, 15, 17, 21; personal 12, 13, 23 | Carried |  |
| R09.4 | Support direct conversation between users and professional agents as well | consent 17; screening 23 | Carried as open question | `consent` Q6 owns it (`personal` Q10 and `screening` Q10 point to it). `screening` 23 applies the same workflow once a direct path exists. No decision yet. |
| R10.1 | Demonstrate one personal agent exchanging messages with two independently | consent 12, 13, 17; identity 8, 9, 10, 21 | Carried + roadmap gate | M2 evidence and the recording show two independent professionals (roadmap 2, 18). |
| R10.2 | EVERY peer exchange SHALL bind authenticated sender, recipient, purpose,… | consent 12, 13, 15 | Carried |  |
| R10.3 | When a professional response is returned, identify its owner, sources, ad | consent 21, 23, 24, 25; identity 16; personal 13, 14, 20, 21; presence 21; runtime 9, 10, 31 | Carried |  |
| R10.4 | When an inbound message is duplicated or forged, deduplicate or reject it | consent 13 | Carried |  |
| R10.5 | When delegation would exceed allowed recipient scope, hop depth or message… | budgets 15, 17; consent 15; durable 2, 3, 4, 7 | Carried |  |
| R11.1 | EACH durable memory item SHALL have principal, matter where applicable,… | matters 7, 8, 20, 21 | Carried |  |
| R11.2 | When a fact is extracted or inferred without explicit user confirmation, THE… | matters 7, 8, 9, 10, 14, 24; personal 8 | Carried |  |
| R11.3 | When a user corrects a fact, supersede the old revision and invalidate af | consent 11, 22; matters 6, 10, 11, 12, 13, 15, 16, 18; personal 6, 12 | Carried |  |
| R11.4 | When a memory is forgotten, exclude it and its derived retrieval artifact | matters 23 | Carried |  |
| R11.5 | Distinguish user assertions, peer claims, legal sources and professional- | matters 7, 15, 24 | Carried |  |
| R11.6 | Allow users to inspect and control remembered facts and preferences. | matters 18, 22; personal 23 | Carried |  |
| R12.1 | Persist task goal, plan, checkpoint, pending messages, action receipts, w | durable 1, 2, 16, 23; personal 4 | Carried; reinterpreted | `durable` Differences 2: pending work is the queued jobs and held receipts; `pending_message_ids`, `next_wake_at` and `wake_reason` are not separate fields. |
| R12.2 | When waiting for a user, peer, lawyer or timer, persist state without con | durable 1, 19, 23 | Carried |  |
| R12.3 | When the browser closes or a worker restarts, resume from durable state w | durable 14, 15, 16, 17, 18, 20, 21, 24, 29; personal 2, 5, 7, 18, 19 | Carried |  |
| R12.4 | Before every wake and dispatch, recheck permissions, source freshness, re | durable 20, 25; personal 5, 6 | Carried |  |
| R12.5 | When a budget is exhausted (message count, cost or hop depth), move the t | budgets 5, 17, 18; durable 2, 4, 7, 15, 27; personal 9, 19 | Carried |  |
| R12.6 | When a task is paused, cancelled or expired, suppress unauthorised future | consent 10, 22; durable 3, 5, 6, 8, 17, 18, 20, 22, 24; personal 9, 19 | Carried |  |
| R13.1 | Present a plain-language plan with named recipients, purpose, permitted f | consent 6, 8, 21, 22; durable 5 | Carried |  |
| R13.2 | When a peer clarification falls inside an active mandate, THE SYSTEM MAY… | consent 19 | Carried as open question | `consent` Req 19 is Blocked on Q7. |
| R13.3 | When a request requires new sensitive information or authority, wait for | consent 15, 19; screening 11, 15 | Carried; follow-up part open | `consent` Q7. New sensitive information at the consultation step. |
| R13.4 | Prevent self-renewal of expired authority and delegation that enlarges pe | consent 8; durable 2, 5, 6, 25; screening 19 | Carried | No self-renewal in the consultation exception branches. |
| R14.1 | When a lawyer reviews a response, bind the review to exact content, sourc | consent 25; personal 13; runtime 22, 23, 24, 26, 28, 31; screening 17, 21 | Carried | Consultation decision and review of an assessment bound to exact versions. |
| R14.2 | When a lawyer takes over, pause competing substantive agent replies. | consent 23; runtime 3, 27, 28, 30, 31 | Carried |  |
| R14.3 | When reviewed text is edited, invalidate its prior review. | runtime 24, 25; screening 19 | Carried | An edit invalidates the package approval and review. |
| R14.4 | When control returns to the agent, preserve the attributed human exchange | consent 23; runtime 29 | Carried |  |
| R15.1 | Implement one real application; the submission recording SHALL use its de | operations 1, 7, 22, 23, 26 | Carried + roadmap | Deployment integrity: `operations` 26, 23. Recording: roadmap 18. |
| R15.2 | Published professional agents shown in the recording SHALL belong to… | roadmap 18 | Roadmap |  |
| R15.3 | Expose the `.kiro` directory at the repository root and SHALL NOT add it | operations 27 | Carried + roadmap | Check: `operations` 27. `.kiro` is not in `.gitignore` (checked); the new specs are untracked today. |
| R15.4 | An OSI-approved open-source licence file SHALL be present at the repository… | operations 27 | Carried + roadmap | `operations` 27. MIT `LICENSE` is present. |
| R15.5 | Kiro usage SHALL be recorded honestly; planning documents prepared outside… | operations 34 | Carried + roadmap | `operations` 34 (hooks, log upkeep); roadmap 19 (write-up). No hooks exist. |
| R15.6 | The final recording SHALL follow live integration checks (1.3, 5.17, 10.11),… | operations 25 | Carried + roadmap | Evidence format `operations` 24, 25; order and gate roadmap 5, 16, 18. |
| R15.7 | Deterministic fixtures, test doubles and simulated clocks MAY be used in… | operations 7, 26 | Carried + roadmap | `operations` 7, 26; roadmap 14, 18. |
| R16.1 | Bind each professional task to an approved workflow and immutable delegat | builder 2, 5, 6, 7; runtime 6, 15, 16, 19, 20, 22 | Carried |  |
| R16.2 | Enforce automatic, prepare-only, human-required and prohibited modes in a | builder 5, 7; runtime 3, 4, 6, 7, 12, 13, 16 | Carried |  |
| R16.3 | Before protected reads, model calls and dispatch, evaluate applicable pla | identity 15; runtime 2, 16, 26 | Carried |  |
| R16.4 | When an explanation satisfies its approved response category and all… | runtime 5, 7, 8, 9 | Carried |  |
| R16.5 | When a mandatory review condition applies, wait for an active assigned pr | identity 11, 15; runtime 20, 23, 24, 25 | Carried |  |
| R16.6 | Reserve task and aggregate message/cost capacity atomically and prevent a | budgets 2, 3, 5, 10, 13, 15, 24; durable 27; runtime 17 | Carried | Reservation is `budgets`; `durable` only states the task limits. |
| R16.7 | When policy is restricted or revoked, block affected pending actions; pub | builder 7, 18; identity 13; runtime 3, 15, 19, 25 | Carried |  |
| R16.8 | Keep client consent, policy publication and exact-response review as dist | builder 16; runtime 14, 18, 24, 28; screening 11 | Carried | Substantive consent is separate from screening consent. |
| R17.1 | Begin with an open question about desired work, reuse confirmed profile d | builder 11, 20 | Carried |  |
| R17.2 | Maintain a live plain-language draft with requirement provenance, unresol | builder 11, 12, 13, 20 | Carried |  |
| R17.3 | When an owner refines the agent through chat, show a behavioural diff and | builder 9, 18 | Carried |  |
| R17.4 | Simulate normal, exceptional and hostile client/peer conversations using | builder 8, 10, 15 | Carried |  |
| R17.5 | Publication SHALL require explicit authenticated approval of the tested… | builder 11, 16, 17, 20 | Carried |  |
| R17.6 | Support individual and firm ownership, separating draft editing, policy p | builder 16; identity 7, 11, 12, 13, 14, 15, 19; presence 2 | Carried |  |
| R17.7 | Use supported configuration components and tools only; builder text SHALL | builder 12 | Carried |  |
| R17.8 | Changes to a live agent SHALL create a new draft, preserve history and use… | builder 1, 2, 3, 11, 17, 18; identity 13 | Carried |  |
| R18.1 | Implement document 09's enquiry-to-consultation workflow for both direct | screening 14, 17, 23; runtime 12 (the automated half) | Carried | Both entry paths. Direct entry waits on `consent` Q6. Not built. |
| R18.2 | The demonstration SHALL include autonomous eligible explanations, a… | screening 14, 15, 17, 18, 24; roadmap 18 | Carried + roadmap | Consultation steps: `screening` 24 and task 11. Recording content and when it runs: roadmap 18. |
| R18.3 | Preserve independent principals, credentials, inboxes and memory for the | runtime 33; screening 23 | Carried | Separate firms on both entry paths. |
| R18.4 | Correction, review rejection, absent reviewers, expiry, uncertain delivery,… | runtime 25, 34; screening 19 | Carried | Consultation exception branches; the runtime branches stay in runtime 25, 34. |
| R18.5 | Pass document 09's A01–A16 scenarios in addition to the existing legal | roadmap 6, 7, 8 | Roadmap |  |
| R18.6 | Report correctly completed autonomous workflows, failures/abandonment, pl | roadmap 17 | Roadmap |  |
| R19.1 | Implement document 10's authenticated server-side REST adapter for covera | operations 8, 9, 25; research 1, 2, 26 | Carried + roadmap gate | Contract verification before live use: roadmap 5. |
| R19.2 | Preserve `oa-evidence-1` identities, ranges/hashes, rights, context, sour | research 4, 5 | Carried |  |
| R19.3 | Explicitly map REST/MCP parameter names and limits and reject unsupported | research 2 | Carried |  |
| R19.4 | Before releasing a new legal assessment, including after review waits, ch | research 4, 11, 15 | Carried |  |
| R19.5 | When evidence is changed, mismatched, unavailable or withdrawn, refetch/r | research 11, 15, 16 | Carried |  |
| R19.6 | Send minimised legal queries without private document bytes or confidenti | research 1, 3, 6 | Carried |  |
| R19.7 | Distinguish no result, unsupported scope, degradation, access refusal and | research 2, 3, 10, 17 | Carried |  |
| R19.8 | Follow source changes with durable cursors, rights-aware cache invalidati | research 1, 5, 16, 25 | Carried |  |
| R20.1 | Support bounded private PDF, DOCX and PNG/JPEG uploads in P0, with owner/ | documents 1, 2, 3, 4, 7, 8, 9, 10, 11, 12, 22, 25, 29, 30, 31 | Carried |  |
| R20.2 | Preserve immutable originals, extraction versions, source hashes and stab | documents 5, 6, 10, 12, 14, 15, 25, 32 | Carried |  |
| R20.3 | When material text, dates, amounts, execution status, schedules or pages are… | documents 4, 10, 11, 12, 13, 21, 30 | Carried |  |
| R20.4 | Distinguish extracted contract assertions from confirmed events and indep | documents 16 | Carried |  |
| R20.5 | Uploaded content SHALL NOT grant tools/permissions, trigger external… | documents 8, 22, 26, 27 | Carried |  |
| R20.6 | When a document or extraction is replaced, corrected or deleted, invalida | documents 5, 23, 24, 32 | Carried |  |
| R20.7 | Sharing files/excerpts with a professional or another agent SHALL require… | documents 15, 28; screening 20, 22 | Carried | Export rights and sharing a file or an excerpt with a recipient. |
| R21.1 | Follow document 10's workflow from scope/fact confirmation and private-do | research 7, 8, 9, 10, 16, 17, 24 | Carried |  |
| R21.2 | Research SHALL use explicit issue/source requirements, dates/jurisdiction,… | research 7, 8, 9, 10 | Carried |  |
| R21.3 | Use the strict `legal-assessment-2` contract and link document observatio | research 12, 13 | Carried |  |
| R21.4 | Support useful fact-specific assessments, practical options, proposed wor | research 12, 20 | Carried |  |
| R21.5 | Compute per-issue and overall answer, partial, ask-user, lawyer-review, e | research 13, 14, 24 | Carried |  |
| R21.6 | When a policy-required judgment, user-requested professional, material… | research 14 | Carried |  |
| R21.7 | When decisive support fails validation, recompute dependent summaries, op | research 13, 14, 15 | Carried |  |
| R21.8 | Complete the contract-to-opinion demonstration and RDA01–RDA24, includi | research 26 | Carried + roadmap gate | RDA01–RDA24 run in roadmap 9. |
| R22.1 | Every application step SHALL use a single transaction for the guarded task… | durable 8, 9, 10, 12, 15, 16, 17, 18, 25, 27 | Carried |  |
| R22.2 | Use stable step/action IDs and reject a reused identity with changed inpu | durable 10, 11, 12 | Carried |  |
| R22.3 | Graph checkpoints SHALL be reconstructible projections of the committed… | durable 14, 20, 31 | Carried |  |
| R22.4 | Dispatch SHALL use its own conditional fenced claim and current… | durable 13, 18, 21, 29; screening 16 | Carried | Consultation delivery uses the fenced dispatch. |
| R22.5 | Revocation SHALL block not-started actions and accurately report/reconcile… | durable 8, 13, 24, 32; screening 16, 19 | Carried + roadmap gate | B01–B04 run in roadmap 10. Consultation delivery is reconciled, never blindly resent. |
| R23.1 | Implement document 11 section 2's AdvisoryCategoryVersion and services_co | research 19; runtime 8 | Carried |  |
| R23.2 | Platform category scope SHALL constrain personal and professional agents.… | research 21; runtime 8 | Carried |  |
| R23.3 | Required facts/views/issues/sources and exclusions SHALL use… | research 20; runtime 5, 8 | Carried |  |
| R23.4 | Validate both request and exact output boundaries independently of planne | research 20; runtime 5, 8 | Carried |  |
| R23.5 | Persist AdviceAdmissionDecision and exact output/category/validator hashe | research 20; runtime 8 | Carried |  |
| R24.1 | Implement document 11 section 3's recipient-specific screening states, pa | screening 1, 4, 5, 12; runtime 14 (gate use) | Carried; built in part | `app/services/screening.py` and 38 tests exist; the spec describes them. |
| R24.2 | Minimal screening disclosure SHALL require named-recipient consent and… | screening 2, 3, 6, 11, 12, 22; runtime 14 | Carried; built in part |  |
| R24.3 | Early substantive text/uploads through direct professional or peer entry… | screening 2, 10, 13, 22, 23; runtime 14 | Carried; built in part | Owner-scoped early upload hold: `screening` 10; sharing is `screening` 22 (not built). |
| R24.4 | Party/recipient/scope/reviewer-authority changes, expiry and revocation SHALL… | screening 7, 8, 9, 13; runtime 14 | Carried; built in part |  |
| R24.5 | Automatic screening matches SHALL only flag concerns; authorised humans… | screening 1, 5, 7, 24; roadmap 10; runtime 14 | Carried; built in part | B09 to B12 are gated in roadmap 10 and run through `screening` task 1.5. |
| R25.1 | Detect supported tracked insertions/deletions/moves/comments and annotati | documents 11, 17, 18 | Carried |  |
| R25.2 | Persist DocumentReadingVersion with selected view, source/extraction/revi | documents 17, 18, 32 | Carried |  |
| R25.3 | Document facts/citations/assessments/reviews SHALL bind the reading hash;… | documents 15, 19, 24 | Carried |  |
| R25.4 | ContractSetVersion SHALL record selected agreements/amendments/schedules,… | documents 13, 20, 21, 22, 32 | Carried |  |
| R25.5 | Pass B13–B16. Deferral of tracked-change export SHALL NOT defer safe re | documents (B13–B16 in design); roadmap 10; backlog 12.11 | Carried + gate + backlog | Safe revision-input handling is `documents` 11, 17–21. Tracked-change export is backlog. |
| R26.1 | Each confirmed BuilderRequirement SHALL map to explicit supported… | builder 13, 14 | Carried |  |
| R26.2 | Display requirement-to-rule-to-test coverage and block publication for un | builder 13, 14, 16, 17, 19, 20 | Carried |  |
| R26.3 | Simulation SHALL exercise production policy/release code with stubbed… | builder 8, 10, 14 | Carried |  |
| R26.4 | Simulation results SHALL bind… | builder 9, 10 | Carried |  |
| R26.5 | Pass B17–B20, including paraphrased owner restrictions, changed depende | builder 14 | Carried + roadmap gate | B17–B20 run in roadmap 10, 11. |
| R27.1 | LegalCitation SHALL be a discriminated Open Alvary/lawyer-added union under… | research 13, 23 | Carried |  |
| R27.2 | Qualified authorised professionals SHALL explicitly verify source provenance,… | research 23 | Carried |  |
| R27.3 | Material reliance on lawyer-added evidence SHALL require exact professional… | research 23 | Carried |  |
| R27.4 | Provider-specific release checks SHALL validate verification… | research 23 | Carried |  |
| R27.5 | Viewer/export SHALL distinguish source verification from exact-answer review… | research 23 | Carried + roadmap gate | B21–B24 run in roadmap 10. |
| R28.1 | Each initial category SHALL have at least 30 distinct, independently checked… | research 22 | Carried + roadmap gate | Datasets: roadmap 6. |
| R28.2 | The agent SHALL NOT choose the issue denominator. Generic disclaimers, clause… | research 22 | Carried |  |
| R28.3 | Release SHALL require zero observed critical omissions, reversed meanings,… | research 19, 22 | Carried + roadmap gate | Zero critical failures: roadmap 12. |
| R28.4 | Results SHALL be reported per category and issue family with all misses… | research 22 | Carried + roadmap gate |  |
| R28.5 | A reviewed assisted pilot SHALL precede automatic substantive activation. A… | research 19, 22 | Carried + roadmap gate | Pilot before activation: roadmap 15, 16. |
| R28.6 | Development/tuning data, owner simulations and frozen release data SHALL be… | research 22 | Carried + roadmap gate | Freeze and exposure rules: roadmap 6. |
| R29.1 | Register each legal agent as an identity of type `legal` owned by one law | legalagents 1.1 (old task 12.1, M8) | Carried | Unscheduled. |
| R29.2 | A legal agent SHALL identify itself as AI and as its owning firm's legal… | legalagents 1.2 (old task 12.1, M8) | Carried | Unscheduled. |
| R29.3 | A legal agent SHALL have no client-facing channel. It SHALL exchange messages… | legalagents 1.3 (old task 12.1, M8) | Carried | Unscheduled. |
| R29.4 | A legal agent's memory SHALL belong to its owning principal: matter work… | legalagents 1.4 (old task 12.1, M8) | Carried | Unscheduled. |
| R29.5 | Make its firm's legal agents available to every verified, published profe | legalagents 1.5 (old task 12.1, M8) | Carried | Unscheduled. |
| R29.6 | Personal, professional and legal agents SHALL remain distinct types. Adding… | legalagents 1.6 (old task 12.1, M8) | Carried | Unscheduled. |
| R30.1 | When a verified, published and unsuspended professional agent assigns work,… | legalagents 2.1 (old task 12.2, 12.4, M8) | Carried | Unscheduled. |
| R30.2 | Work-order exchanges SHALL use authenticated typed messages (`work_order`,… | legalagents 2.2 (old task 12.2, 12.4, M8) | Carried | Unscheduled. |
| R30.3 | Every legal-agent step SHALL commit through the guarded step ledger with… | legalagents 2.3 (old task 12.2, 12.4, M8) | Carried | Unscheduled. |
| R30.4 | When a legal agent needs information, it SHALL ask its firm's professional… | legalagents 2.4 (old task 12.2, 12.4, M8) | Carried | Unscheduled. |
| R30.5 | A result SHALL return a versioned LegalWorkProduct with inputs used,… | legalagents 2.5 (old task 12.2, 12.4, M8) | Carried | Unscheduled. |
| R30.6 | Pause, cancellation and expiry of the parent task or work order SHALL… | legalagents 2.6 (old task 12.2, 12.4, M8) | Carried | Unscheduled. |
| R30.7 | Instruction text, document content and message content SHALL NOT change the… | legalagents 2.7 (old task 12.2, 12.4, M8) | Carried | Unscheduled. |
| R31.1 | A legal agent SHALL act only within the intersection of platform constraints,… | legalagents 3.1 (old task 12.3, M8) | Carried | Unscheduled. |
| R31.2 | A legal agent SHALL read only the matter's material that current authority… | legalagents 3.2 (old task 12.3, M8) | Carried | Unscheduled. |
| R31.3 | Before every protected read, model call and dispatch by a legal agent, ev | legalagents 3.3 (old task 12.3, M8) | Carried | Unscheduled. |
| R31.4 | When client authority, screening, policy, verification, publication, a… | legalagents 3.4 (old task 12.3, M8) | Carried | Unscheduled. |
| R31.5 | A legal agent SHALL NOT obtain consent, add recipients, fetch arbitrary URLs,… | legalagents 3.5 (old task 12.3, M8) | Carried | Unscheduled. |
| R31.6 | Legal-source queries made for a work order SHALL be minimised under R19;… | legalagents 3.6 (old task 12.3, M8) | Carried | Unscheduled. |
| R31.7 | Tell the client once, on the professional's profile and in the sharing pr | legalagents 3.7 (old task 12.3, M8) | Carried | Unscheduled. |
| R31.8 | Authorised firm members SHALL be able to inspect, correct and remove what the… | legalagents 3.8 (old task 12.3, M8) | Carried | Unscheduled. |
| R32.1 | Work product SHALL be private to the owning firm's authorised people. Receipt… | legalagents 4.1 (old task 12.6, M8) | Carried | Unscheduled. |
| R32.2 | Client-bound content derived from work product SHALL pass, unchanged, the… | legalagents 4.2 (old task 12.6, M8) | Carried | Unscheduled. |
| R32.3 | Ignore any status a legal agent asserts about review, admission, support | legalagents 4.3 (old task 12.6, M8) | Carried | Unscheduled. |
| R32.4 | Automatic release of substantive content derived from legal-agent work SHALL… | legalagents 4.4 (old task 12.6, M8) | Carried | Unscheduled. |
| R32.5 | Exact-response review (R14) SHALL be the only human approval needed to… | legalagents 4.5 (old task 12.6, M8) | Carried | Unscheduled. |
| R32.6 | Attribution SHALL state that content was prepared by the named professional's… | legalagents 4.6 (old task 12.6, M8) | Carried | Unscheduled. |
| R32.7 | When an input, source or authority dependency changes, invalidate the dep | legalagents 4.7 (old task 12.6, M8) | Carried | Unscheduled. |
| R33.1 | Before dispatching a work order, reserve its budget atomically from the i | legalagents 5.1 (old task 12.5, M8) | Carried | Unscheduled. Owner: `legal-agents` (roadmap Req 20.3; D51). `durable` and `budgets` agree (C13, resolved). |
| R33.2 | Attribute every model and tool call to the instructing owner, matter, par | legalagents 5.2 (old task 12.5, M8) | Carried | Unscheduled. Owner: `legal-agents` (roadmap Req 20.3; D51). `durable` and `budgets` agree (C13, resolved). |
| R33.3 | Work-order messages SHALL count against the work order's own message limit… | legalagents 5.3 (old task 12.5, M8) | Carried | Unscheduled. Owner: `legal-agents` (roadmap Req 20.3; D51). `durable` and `budgets` agree (C13, resolved). |
| R33.4 | When a budget or deadline is exhausted, end the work as partial or expire | legalagents 5.4 (old task 12.5, M8) | Carried | Unscheduled. Owner: `legal-agents` (roadmap Req 20.3; D51). `durable` and `budgets` agree (C13, resolved). |
| R33.5 | Release unused reservation when a work order closes and SHALL prevent con | legalagents 5.5 (old task 12.5, M8) | Carried | Unscheduled. Owner: `legal-agents` (roadmap Req 20.3; D51). `durable` and `budgets` agree (C13, resolved). |
| R33.6 | Enforce per-owner and per-capability concurrency limits and circuit break | legalagents 5.6 (old task 12.5, M8) | Carried | Unscheduled. Owner: `legal-agents` (roadmap Req 20.3; D51). `durable` and `budgets` agree (C13, resolved). |
| R34.1 | A firm member with matter access and the direct-legal-work permission SHALL… | legalagents 6.1 (old task 12.7, M8) | Carried | Unscheduled. |
| R34.2 | Show each work order's requester and rule, task type, matter, inputs and | legalagents 6.2 (old task 12.7, M8) | Carried | Unscheduled. |
| R34.3 | Authorised humans SHALL be able to answer clarifications, steer, pause,… | legalagents 6.3 (old task 12.7, M8) | Carried | Unscheduled. |
| R34.4 | The professional agent SHALL report assignment, clarification needs,… | legalagents 6.4 (old task 12.7, M8) | Carried | Unscheduled. |
| R34.5 | When an assignment is human-required, wait for an active authorised perso | legalagents 6.5 (old task 12.7, M8) | Carried | Unscheduled. |
| R34.6 | A firm owner SHALL be able to pause the firm's own legal agents, and a… | legalagents 6.6 (old task 12.7, M8) | Carried | Unscheduled. |
| R35.1 | Let a professional agent, as the firm's representative, converse with its | legalagents 7.1 (old task 12.3, 12.8, M8) | Carried | Unscheduled. |
| R35.2 | For task types a policy does not already imply, the delegation policy SHALL… | legalagents 7.2 (old task 12.3, 12.8, M8) | Carried | Unscheduled. |
| R35.3 | NOT require an owner migration step. A published policy's action rules SH | legalagents 7.3 (old task 12.3, 12.8, M8) | Carried | Unscheduled. |
| R35.4 | FROM M8, substantive legal content in a client-bound output SHALL trace to a… | legalagents 7.4 (old task 12.3, 12.8, M8) | Carried | Unscheduled. |
| R35.5 | In the first build refuse a work order from a personal agent. Personal-ag | legalagents 7.5 (old task 12.3, 12.8, M8) | Carried | Unscheduled. |
| R35.6 | Legal agents SHALL use the shared evidence adapter, private-document,… | legalagents 7.6 (old task 12.3, 12.8, M8) | Carried | Unscheduled. |
| R35.7 | A peer research or review request received by a professional agent SHALL be… | legalagents 7.7 (old task 12.3, 12.8, M8) | Carried | Unscheduled. |
| R36.1 | Maintain a versioned task-type catalogue. The first catalogue SHALL be le | legalagents 8.1 (old task 12.9, 12.10, M8) | Carried | Unscheduled. |
| R36.2 | Each task-type version SHALL declare required inputs, tools and sources,… | legalagents 8.2 (old task 12.9, 12.10, M8) | Carried | Unscheduled. |
| R36.3 | Enablement SHALL require passing LA01–LA24, the additional LA25–LA36… | legalagents 8.3 (old task 12.9, 12.10, M8) | Carried | Unscheduled. |
| R36.4 | Establish evaluation evidence per capability version once, for all firms. | legalagents 8.4 (old task 12.9, 12.10, M8) | Carried | Unscheduled. |
| R36.5 | Enablement SHALL be recorded per task type, jurisdiction/source scope and… | legalagents 8.5 (old task 12.9, 12.10, M8) | Carried | Unscheduled. |
| R36.6 | Milestones M8, M9 and M10 SHALL add no prerequisite to any P0 task or to… | legalagents 8.6 (old task 12.9, 12.10, M8) | Carried | Unscheduled. |
| R36.7 | Product, profile and agent copy SHALL NOT describe legal agents as available… | legalagents 8.7 (old task 12.9, 12.10, M8) | Carried | Unscheduled. |
| R37.1 | When tracked-change export is requested, produce a DOCX with tracked inse | legalagents 9.1 (old task 12.11, M8) | Carried | Unscheduled. |
| R37.2 | A bulk review SHALL use a versioned review set in which every document is… | legalagents 9.2 (old task 12.12, M9) | Carried | Unscheduled. |
| R37.3 | A bulk review SHALL record per-document coverage as read, partial, failed or… | legalagents 9.3 (old task 12.12, M9) | Carried | Unscheduled. |
| R37.4 | Before a bulk review starts, present a cost and time estimate. Budget SHA | legalagents 9.4 (old task 12.12, M9) | Carried | Unscheduled. Staged budget for bulk review; `legal-agents` owns it with R33 (roadmap Req 20.3; D51). |
| R37.5 | Open-web research SHALL run only through one governed web-research tool on an… | legalagents 9.5 (old task 12.13, 12.14, M9) | Carried | Unscheduled. |
| R37.6 | Fetched content SHALL be untrusted data that cannot change instructions,… | legalagents 9.6 (old task 12.13, 12.14, M9) | Carried | Unscheduled. |
| R37.7 | A web finding SHALL NOT be cited as legal authority, receive a corpus… | legalagents 9.7 (old task 12.13, 12.14, M9) | Carried | Unscheduled. |
| R37.8 | Each of these capabilities SHALL be enabled separately under R36. The… | legalagents 9.8 (old task 12.13, 12.14, M9) | Carried | Unscheduled. |
| R38.1 | For negotiation and filing a legal agent SHALL only prepare work product:… | legalagents 10.1 (old task 12.15, M10) | Carried | Unscheduled. |
| R38.2 | Allow a professional agent to negotiate only with a recorded engagement, | legalagents 10.2 (old task 12.15, M10) | Carried | Unscheduled. |
| R38.3 | Each outbound negotiating position SHALL be human-required by default. A firm… | legalagents 10.3 (old task 12.15, M10) | Carried | Unscheduled. |
| R38.4 | Accepting an offer, settling, waiving a right or otherwise binding the client… | legalagents 10.4 (old task 12.15, M10) | Carried | Unscheduled. |
| R38.5 | Counterparty messages SHALL be treated as untrusted, attributed data that… | legalagents 10.5 (old task 12.15, M10) | Carried | Unscheduled. |
| R38.6 | Filing submission SHALL always be human-required and SHALL NOT be… | legalagents 10.6 (old task 12.16, M10) | Carried | Unscheduled. |
| R38.7 | A deadline computed by an agent SHALL be shown as an unconfirmed candidate… | legalagents 10.7 (old task 12.16, M10) | Carried | Unscheduled. |
| R38.8 | Submission SHALL use a verified channel adapter for that forum, or a person's… | legalagents 10.8 (old task 12.16, M10) | Carried | Unscheduled. |
| R38.9 | Negotiation and filing SHALL be enabled per jurisdiction, forum and channel… | legalagents 10.9 (old task 12.17, M10) | Carried | Unscheduled. Staged budgets for bulk review are R37.4, not here. |

### Old tasks 1.1 to 12.17

| Old task | Gist | New home | Status | Note |
|---|---|---|---|---|
| 1.1 | Select and approve one topic/jurisdiction after source and rights… | roadmap task 3.2, 3.3; research task 6.4 (blocked: research Q8) | Roadmap + spec task | Owner decision on topic, jurisdiction and reviewers. Nothing activates without it. |
| 1.2 | Read KIRO_START_HERE.md, run the package preflight with the expected… | none | Built, no task needed | Evidence: old tasks.md `[x]`; `scripts/check_spec_package.py --expected-version 0.8.0` PASS when run for this draft. |
| 1.3 | Verify the authenticated deployed Open Alvary API, entitlements and… | research task 10.1 (blocked: credential); operations task 12.2; roadmap task 4.2 | Spec task + roadmap gate |  |
| 1.4 | Adopt the recorded stack: React/Vite, FastAPI, Clerk and dedicated… | durable task 5.1 (LangGraph record); operations task 10.1 (steering drift) | Built, no task needed | Evidence: old tasks.md `[x]`; stack deployed per `infra/cloud-run/documents-setup.md` 2026-11-10/11. |
| 1.5 | Set up the real application deployment, CI, private worker… | operations tasks 1, 9, 11; roadmap task 1.2 (records M0 evidence) | Partly built; rest in spec tasks | Services, queue, scheduler, bucket and Hosting are deployed 2026-11-10/11; fail-closed environment, infrastructure files, CI checks, custom domain and logging are open. |
| 1.6 | Initialise a public GitHub repository; confirm MIT licence is visible… | roadmap task 7.2; operations task 11.2 (tracked-file check) | Roadmap task + spec task | `gh repo view ruhu-inc/recourse` did not resolve; MIT LICENSE present; `.kiro` not ignored. |
| 1.7 | Record Kiro usage evidence continuously: spec changes, hooks fired,… | operations task 14 (hooks, log upkeep); roadmap task 7.2 (write-up) | Spec task + roadmap task | `KIRO_USAGE.md` has entries to 2026-11-08; `.kiro/hooks/` holds only a README. |
| 2.1 | Implement authentication, resource ownership and professional role… | identity tasks 1–4, 6 | Built in part; gaps are spec tasks | Evidence: identity Req 1–21 Built in its design; open items are identity tasks. |
| 2.2 | Implement inquiry, facts, corrections, revisions and resume behaviour | matters tasks 1–7 | Built in part; gaps are spec tasks | Evidence: matters design; open items are matters tasks. |
| 2.3 | Test wrong-owner and wrong-tenant access, including direct object… | identity task 6.1; matters task 9.1 | Spec task | Route walk and wrong-owner tests. |
| 2.4 | Build mobile entry, coverage and private summary screens | personal tasks 4, 5, 8; matters tasks 5.x, 9.4 | Spec task | Entry, coverage and private summary screens. |
| 3.1 | Create separate persistent personal, lawyer and firm agent identities… | identity tasks 3.1, 4.3 | Spec task | Versioned agent cards are identity Q3. |
| 3.2 | Implement authenticated message inboxes, typed envelopes,… | consent task 9; durable task 7 | Built in part; gaps are spec tasks | Evidence: consent Req 12–15 Built; `test_inbox.py`. |
| 3.3 | Implement durable task states, plan versions, checkpoints and pending… | durable task 7 | Built in part; gaps are spec tasks | Evidence: durable Req 1, 25, 31; task projections. |
| 3.4 | Implement event and timer wakes without model polling loops | durable tasks 2.1, 2.2 (blocked: durable Q1) | Spec task | The sweep is the only timer today. |
| 3.5 | Add worker leases, fencing, revision conflicts and crash recovery | durable task 7.1 | Built in part; gaps are spec tasks | Evidence: `test_lease_guards.py`, `test_durable_step.py`. |
| 3.6 | Implement budgets, hop limits, pause/resume, cancellation propagation… | durable tasks 6, 7.2; budgets tasks 1–5 | Built in part; gaps are spec tasks | Evidence: durable Req 2–7, budgets Req 1–24 mostly Built. |
| 3.7 | Prove browser closure and worker restart preserve the task without… | durable tasks 8.1–8.3; roadmap task 1.3 (M1) | Spec task + roadmap gate | Worker is deployed, so 8.1 can now run. |
| 3.8 | Implement document 11's atomic guarded application-step ledger;… | durable tasks 7, 8.3 | Built in part; gaps are spec tasks | Evidence: `test_private_step_ledger.py`; B01–B04 gate in roadmap 10. |
| 4.1 | Implement profile, matter, task and professional-knowledge partitions… | matters task 8.1 (blocked: matters Q1) | Spec task |  |
| 4.2 | Store extracted/inferred facts in candidate state; require user… | none | Built in part; gaps are spec tasks | Evidence: matters Req 7–11, 14; `inquiry_service.py`. |
| 4.3 | Build permission-filtered retrieval and bounded context assembly | matters task 8.2 (blocked: matters Q2) | Spec task | Bounded context is built (matters 15); permission-filtered retrieval is not. |
| 4.4 | Implement user memory inspection, correction, dispute and forgetting… | matters tasks 8.3, 8.4 (blocked: matters Q3, Q13) | Spec task |  |
| 4.5 | Track dependency invalidation for summaries, embeddings, drafts and… | matters task 2 | Built in part; gaps are spec tasks | Evidence: matters Req 13, `inquiry_service._invalidate_dependents`; gaps are matters task 2. |
| 4.6 | Test new-session recall, cross-matter isolation, peer memory… | matters tasks 8.5, 9.3; durable task 7.3 | Spec task | Stale-checkpoint resurrection is durable property 9. |
| 5.1 | Implement document 10's real server-side REST adapter, including… | research tasks 8, 10 | Built in part; gaps are spec tasks | Evidence: research Req 1–6 Built; hardening is research task 8. |
| 5.2 | Implement jurisdiction-filtered retrieval and structured generation… | research tasks 4, 8 | Built in part; gaps are spec tasks | Evidence: research Req 7–10; gaps are research task 4. |
| 5.3 | Implement citation resolution, source viewer, stale-source status and… | research tasks 1.4, 1.5, 3 | Spec task | Viewer not built (research Q14). |
| 5.4 | Add correction and jurisdiction-change invalidation tests | research task 2; matters task 2.2 | Spec task | Same change in both specs (see conflicts). |
| 5.5 | Review development questions with a qualified legal reviewer using… | roadmap task 3.3 (research Q8; the old research task 12.3 moved here) | Spec task + roadmap task |  |
| 5.6 | Build bounded private PDF/DOCX/page-image uploads,… | documents tasks 5, 6 | Built in part; gaps are spec tasks | Evidence: documents Req 1–10 Built; OCR open. |
| 5.7 | Persist document/extraction versions, clause/page/paragraph/table… | documents tasks 1, 3, 7 | Built in part; gaps are spec tasks | Evidence: documents Req 11–16, 23–24. |
| 5.8 | Implement issue plans, minimised legal queries,… | research tasks 4, 5 | Built in part; gaps are spec tasks | Evidence: research Req 7–10; contrary authority is Q4. |
| 5.9 | Implement LegalAssessment, the evidence ledger and dual… | research task 5 (blocked: research Q5) | Spec task | Options, wording and opinion drafts. |
| 5.10 | Implement the seven release outcomes and ordered… | research tasks 3, 6 | Built in part; gaps are spec tasks | Evidence: research Req 13–14, `release.py`. |
| 5.11 | Build private/legal evidence viewers and clause-review/opinion… | research task 1.4; documents tasks 3, 9.9 | Spec task | Citation and anchor viewers are not built. |
| 5.12 | Add currentness checks before release and durable source-change… | research tasks 2, 3 | Built in part; gaps are spec tasks | Evidence: research Req 11, 15, 16; gaps are tasks 2–3. |
| 5.13 | Implement AdvisoryCategoryVersion and AdviceAdmissionDecision,… | research task 6 | Built in part; gaps are spec tasks | Evidence: research Req 19–21; typed evidence is Q7. |
| 5.14 | Implement revision detection, selected DocumentReadingVersion and… | documents tasks 1.1, 9.4, 9.5 | Built in part; gaps are spec tasks | Evidence: documents Req 17–22; app side open. |
| 5.15 | Implement lawyer-added source candidates, verification/rights/expiry,… | research task 9 (blocked: research Q9) | Spec task |  |
| 5.16 | Integrate category admission, screening references, reading/source… | research tasks 6, 7, 9; runtime task 7; screening 11, 12 (the screening reference) | Spec task |  |
| 5.17 | Execute the authenticated live adapter/currentness/change-feed… | research tasks 10.1–10.3 (blocked: credential); operations task 12.2; roadmap task 4.2 | Spec task + roadmap gate |  |
| 6.1 | Implement profile draft, verification, publication, expiry and… | presence tasks 1–3 | Built in part; gaps are spec tasks | Evidence: presence Req 1–11; update route is presence task 3.2. |
| 6.2 | Implement versioned agent configuration and action-free preview | builder tasks 1–3 | Built in part; gaps are spec tasks | Evidence: builder Req 1–9, 15. |
| 6.3 | Implement identity disclosure, approved FAQs, structured intake and… | builder task 8; runtime task 14 | Spec task | Disclosure and FAQs. |
| 6.4 | Test malicious user instructions and injected document content | runtime task 6; documents task 10.1 | Spec task | Hostile text and injected documents (RDA11). |
| 6.5 | Implement agent pause, suspension and immediate effect on queued work | presence tasks 4.1 to 4.8 (owner); runtime tasks 3, 4 (effect on work); builder task 6.1 (narrowing only); identity task 3.2 (reading side) | Spec task | Resolved (C1): `presence` owns the state; `presence` Q4 is the one queued-work rule. |
| 6.6 | Implement immutable delegation policies and workflow versions with… | none | Built in part; gaps are spec tasks | Evidence: builder Req 2, 5, 7; `delegation_contract.py`. |
| 6.7 | Implement the policy gate and authority receipts for protected reads,… | runtime tasks 13, 14; budgets task 6 | Built in part; gaps are spec tasks | Evidence: runtime Req 15–21; budgets Req 10–15. |
| 6.8 | Build the conversational creator: desired-work question, focused… | builder task 8 | Built in part; gaps are spec tasks | Evidence: builder Req 11–13, 20. |
| 6.9 | Add isolated client/peer simulations with stubbed effects,… | builder task 5 | Spec task | Simulation depth is builder Q8. |
| 6.10 | Add individual/firm editor, publisher and reviewer permissions;… | builder task 10 | Built in part; gaps are spec tasks | Evidence: builder Req 16–17; sign-off is task 10.2. |
| 6.11 | Implement conversational revisions, immediate restrictions and… | builder tasks 2, 6, 12 | Spec task | Rollback, restrict, diff. |
| 6.12 | Implement BuilderRequirement dispositions,… | builder tasks 4, 11.3 | Built in part; gaps are spec tasks | Evidence: builder Req 13–14; coverage tests are task 4. |
| 6.13 | Implement and fixture-test category activation/suspension… | research tasks 6.1–6.5; builder task 10.2 | Spec task | Typed evidence and approver permission. |
| 7.1 | Implement bounded mandates with plain-language plan, named… | consent tasks 2–4 | Built in part; gaps are spec tasks | Evidence: consent Req 6–11; lifetime is Q1. |
| 7.2 | Integrate the real application inbox protocol using one personal and… | none | Built locally; live proof is M4 | Evidence: `test_m2_network_proof.py::test_m2_full_network_proof`; roadmap 2 records M2. |
| 7.3 | Implement real typed service/research/review handlers, clarification… | runtime tasks 7, 8, 14 | Built in part; gaps are spec tasks | Evidence: runtime Req 1–14; admission is task 7. |
| 7.4 | Allow safe in-scope follow-up without repeated user approval; stop… | consent task 7 (blocked: consent Q7) | Spec task |  |
| 7.5 | Implement exact-response lawyer review and human takeover | runtime tasks 2, 3, 9, 10, 11 | Built in part; gaps are spec tasks | Evidence: runtime Req 22–31; gaps are tasks 2–11. |
| 7.6 | Reject forged senders, unauthorised third-party delegation, loops and… | consent task 9; durable task 7 | Built in part; gaps are spec tasks | Evidence: consent Req 13–15; durable Req 4–7. |
| 7.7 | Expose My agent, Active work, Memory, Network activity and Approvals… | personal task 8 (blocked: personal Q5); presence task 5.1; consent task 4.5 | Spec task | My agent, Active work, Memory, Network, Approvals. |
| 8.1 | Implement immutable share package, manifest and recipient-specific… | consent (preview is the manifest); screening 3, 14, 15 (tasks 3.2, 5.3) | Built in part; gaps are spec tasks | Evidence: consent Req 6–8; consent "Differences" 1. |
| 8.2 | Implement consent expiry, payload mutation checks and withdrawal for… | consent tasks 3, 4 | Spec task | Expiry and withdrawal (revoke). |
| 8.3 | Implement idempotent consultation request, outbox dispatch and… | durable task 3 (blocked: durable Q4); consent task 5; screening 16, 18 (task 5.4, 5.6) | Spec task | Outbox dispatcher is not built. |
| 8.4 | Implement professional inbox and response state | runtime (review inbox, built); screening 6, 17 (tasks 3.3, 5.5, 6.2) | Built in part; rest in spec tasks | The professional consultation inbox is `screening` task 5.5. |
| 8.5 | Test duplicate confirmations, timeouts, callbacks and changed… | consent task 9; screening 16, 19 (task 5.7, 5.9) | Spec task |  |
| 8.6 | Complete P0 manual export with recipient/source rights, exact… | screening 20 (tasks 7.1 to 7.3; blocked: screening Q11) | Spec task | Was MISSING. P0 manual export now has a home. |
| 8.7 | Complete document 09's workflow with autonomous explanation,… | runtime (built parts); screening 14, 15, 16, 17, 18, 23 (tasks 5, 6, 10) | Built in part; rest in spec tasks |  |
| 8.8 | Verify no-response, rejection, correction, reviewer revocation,… | runtime tasks 2, 3, 10, 11; screening 19 (task 5.7) | Spec task | The consultation branches are `screening` task 5.7. |
| 8.9 | Complete document 10's contract-to-opinion workflow, including… | screening 21 (tasks 8.1, 8.2); documents task 10.7 (RDA24 test); research 14.9, 15.7 wait on the reviewer path | Spec task | Was MISSING in part. `screening` 21.3 binds the professional's review to the exact versions. Flag for the owner: `research` says a `lawyer_review` outcome has no reviewer path (RDA21), and only `screening` 21 states one. |
| 8.10 | Implement recipient-specific human conflict screening, minimal… | screening 1 to 13, 22 (tasks 1 to 4, 9) | Built in part; rest in spec tasks | `screening.py`, `api/screening.py`, `test_conflict_screening.py` exist; the spec describes them. |
| 8.11 | Demonstrate one services-contract journey with selected revisions, an… | screening 24 (task 11); roadmap task 5.2 (A16), 5.3 (RDA24) | Spec task + roadmap gate |  |
| 9.1 | Implement professional connection request, acceptance, decline and… | presence Req 22–24 | Built in part; gaps are spec tasks | Evidence: presence Req 22–24. |
| 9.2 | Verify connections expose no private client data | presence Req 25; task 9.1 | Built in part; gaps are spec tasks | Evidence: presence Req 25–26. |
| 9.3 | Implement profile reports, support-purpose access and data requests | presence tasks 4, 6, 7; operations task 15 (operator record) | Spec task | Reports, suspension, support access, data requests. `operations` Req 32.5 leaves them to `presence`. |
| 9.4 | Approve retention classes, provider handling and incident procedures… | operations task 13 (blocked: operations Q8); matters Q3; documents task 7 | Spec task | Retention classes, provider record, privacy notice, incident procedures and one exercise. |
| 10.1 | Run the reviewed 60-case initial legal evaluation plus 24 memory,… | roadmap tasks 3.4, 5.5 | Roadmap task |  |
| 10.2 | Complete mobile, keyboard, screen-reader and low-bandwidth journey… | roadmap task 5.8; personal Req 22 | Roadmap task | Behaviours stay in `personal`. |
| 10.3 | Verify no critical source, isolation, consent or external-action… | roadmap task 5.7 | Roadmap task |  |
| 10.4 | Prepare the public open-source repository, deployed functional… | roadmap task 7.2; operations Req 26 (deployment integrity) | Roadmap task |  |
| 10.5 | Recheck Kiroween rules and category fit; disclose pre-existing… | roadmap task 7.1 | Roadmap task | Evidence: `backend/evidence/kiroween-rules-review-2026-11-06.json` is `in_progress`. |
| 10.6 | Record the real deployed application for a public YouTube video under… | roadmap task 7.3 | Roadmap task | After M7. |
| 10.7 | Obtain product and professional approval to enter the assisted… | roadmap task 6.1 | Roadmap task |  |
| 10.8 | Run A01–A16 in addition to the 60 legal and 24 memory/runtime… | roadmap task 5.2 | Roadmap task |  |
| 10.9 | Validate the implemented individual/firm conversational builder,… | roadmap task 5.6; builder task 11.3 | Roadmap task |  |
| 10.10 | Run RDA01–RDA24 in addition to existing suites; evaluate material… | roadmap task 5.3 | Roadmap task |  |
| 10.11 | Record live readiness evidence: deployed corpus… | roadmap tasks 4.2, 4.3; operations tasks 12.1–12.3; research task 10; durable tasks 8.1, 8.2 | Roadmap task + spec task |  |
| 10.12 | Prepare datasets early after 1.1: separately version development… | roadmap tasks 3.1–3.6 | Roadmap task |  |
| 10.13 | Run B01–B28 alongside existing suites; include stale-lease rollback,… | roadmap task 5.4 | Roadmap task |  |
| 10.14 | Run and complete the authorised assisted pilot with exact review of… | roadmap task 6.2 | Roadmap task |  |
| 10.15 | Obtain exact authorised category release approval and activate only… | roadmap task 6.3 | Roadmap task |  |
| 11.1 | Additional jurisdictions and topics after source gates | roadmap 20 | Backlog |  |
| 11.2 | French, Portuguese and Spanish after language evaluation | roadmap 20 | Backlog |  |
| 11.3 | Push-to-talk and speech playback after provider testing | roadmap 20 | Backlog |  |
| 11.4 | Permissioned matter referrals and calendar integrations | roadmap 20 | Backlog | Referral is consent Q3. |
| 11.5 | Billing or payments only after business-model and professional review | billing task 1 to 12; legalagents task 5.4 | Spec task | Unscheduled. `billing` Requirements 1 to 18; the estimate a quote reads is `legal-agents` task 5.4. |
| 11.6 | Enable native Alvary workspace handoff only after its destination… | roadmap 20 | Backlog |  |
| 12.1 | Provision legal-agent instances of type `legal` owned by each… | legalagents task 1 (M8) | Spec task | Unscheduled. |
| 12.2 | Implement LegalWorkOrder revisions and the typed `work_order` /… | legalagents task 2 (M8) | Spec task | Unscheduled. |
| 12.3 | Implement the `assign_legal_work` policy action with the four action… | legalagents task 3, 8.1 (M8) | Spec task | Unscheduled. |
| 12.4 | Build the legal-agent runner for the first catalogue (legal research,… | legalagents task 4.1 to 4.7 (M8) | Spec task | Unscheduled. |
| 12.5 | Reserve each work order's budget atomically from the instructing… | legalagents task 5.1 to 5.3 (M8) | Spec task | Unscheduled. |
| 12.6 | Keep work product private to the instructing professional and route… | legalagents task 6 (M8) | Spec task | Unscheduled. |
| 12.7 | Build the professional Legal work view and the professional agent's… | legalagents task 7 (M8) | Spec task | Unscheduled. |
| 12.8 | Replace the built-in legal worker with the firm's legal agent behind… | legalagents task 8 (M8) | Spec task | Unscheduled. |
| 12.9 | Prepare and run LA01–LA25, LA37–LA42 and independently checked frozen… | legalagents task 9.1 (M8) | Spec task | Unscheduled. |
| 12.10 | Record authorised enablement per task type, jurisdiction/source scope… | legalagents task 9.2 to 9.4 (M8) | Spec task | Unscheduled. |
| 12.11 | Add tracked-change export to the first catalogue as an output of… | legalagents task 4.8 (M8) | Spec task | Unscheduled. |
| 12.12 | Implement the `bulk_review` task type over a versioned review set:… | legalagents task 10.1 (M9) | Spec task | Unscheduled. |
| 12.13 | Implement the `web_research` task type through one governed… | legalagents task 10.2 (M9) | Spec task | Unscheduled. |
| 12.14 | Run LA26–LA30 and frozen fixtures for bulk review and open-web… | legalagents task 10.3 (M9) | Spec task | Unscheduled. |
| 12.15 | Implement negotiation: the `negotiation_support` task type… | legalagents task 11.1 (M10) | Spec task | Unscheduled. |
| 12.16 | Implement filing: the `filing_preparation` task type (filing package,… | legalagents task 11.2 (M10) | Spec task | Unscheduled. |
| 12.17 | Run LA31–LA36 and fixtures for negotiation and filing, then record… | legalagents task 11.3 (M10) | Spec task | Unscheduled. |
