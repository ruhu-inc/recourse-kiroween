# Requirements Document

## Introduction

This spec is the umbrella for the Recourse build. It owns the order of work, the release gates and the things no single feature spec can own. It replaces the umbrella role of `.kiro/specs/public-platform/`. That spec was deleted on the owner's instruction after the trace table in `design.md` ("Old spec trace") showed no MISSING item and the tooling that read it moved to this spec's plan (Requirement 23; task 2.1 is partly done, see its note). It stays in git history.

It does not describe product behaviour. Behaviour lives in the feature specs:

- `identity-and-organisations`, `matters-and-memory`, `personal-agent`, `consent-and-agent-network`
- `professional-presence`, `professional-agent-builder`, `professional-agent-runtime`, `screening-and-consultation`
- `durable-runtime`, `usage-budgets`, `legal-research`, `private-documents`, `operations`

The roadmap has seven jobs:

1. **Milestones.** M0 to M7 from the old plan, restated against the feature specs, with the evidence each one needs and the status today (Requirements 1 to 3).
2. **Dependencies.** Which feature spec must land what before another can finish (Requirement 4).
3. **Release gates.** Live readiness evidence, datasets, the evaluation suites, pilot entry, pilot completion, category activation, the recording and the submission (Requirements 5 to 19).
4. **Backlog.** Work that no feature spec schedules: legal agents and deferred group 11, plus what the roadmap takes from `operations` and `screening-and-consultation` (Requirements 20 and 21).
5. **Steering handoff.** Conventions that belong in steering (Requirement 22).
6. **Retiring the old spec.** The trace table and the tooling change (Requirement 23).
7. **Open questions.** One index of every open question in every spec, with duplicates merged (Requirement 24 and the section "Open questions").

The users are:

- The **owner** (Ijidai), who makes the product, legal-scope, spend and approval decisions that this spec lists.
- A **qualified legal reviewer**, who reviews development questions and category fixtures.
- A **professional approver**, who joins the owner in approving pilot entry and category activation.
- A **platform operator**, who runs live checks and holds suspension.
- A **builder** (a person or Kiro session), who picks the next task from the graph in `tasks.md`.

This spec starts when a feature spec task finishes or an owner decision arrives. It ends when the real application is recorded, submitted and, later, when the backlog items are scheduled.

Handoffs from other specs that this spec receives:

- `legal-research`, `private-documents`, `professional-agent-builder`, `professional-agent-runtime`, `durable-runtime`: the scenario tables (RDA, A, B) and the datasets.
- `personal-agent`: the design-system and accessibility conventions (Requirement 22).
- `usage-budgets`: legal-work budgets (R33) and staged bulk-review budgets (R37.4) as backlog.
- `screening-and-consultation`: the scenarios B09 to B12 and A16, the recorded services-contract journey, and the milestone M4 exit item 8.11 (Requirement 21). The scope it was drafted from came from `professional-agent-runtime`, `professional-presence`, `legal-research`, `private-documents` and `durable-runtime`.
- `operations`: the evidence-file format and the "not verified" capability report (Requirements 5, 14, 19), and the gates it names as roadmap work: tasks 10.4, 10.6, 10.7, 10.11, 10.14 and 10.15.

This spec hands off to others: it specifies no table, route or screen. Where a gate needs one, it names the feature spec task that builds it.

Requirements describe what the roadmap must hold. Whether it holds today is recorded in `design.md`, section "Current state and gaps". Nothing here claims that a gate has passed unless that section cites evidence.

## Glossary

- **Recourse_Platform**: The Recourse backend API, its workers and the client web app, taken together as one system.
- **Feature spec**: One of the thirteen specs under `.kiro/specs/` that describe product behaviour or operation (the twelve listed above, including `operations` and `screening-and-consultation`).
- **Old spec**: `.kiro/specs/public-platform/` (R01 to R38, milestones M0 to M7, task groups 1 to 12).
- **Milestone**: A named point in the plan (M0 to M10) with exit items and acceptance text. Milestone ids are kept from the old plan.
- **Exit item**: A feature spec task or a roadmap task whose evidence a milestone needs.
- **Gate**: A check or human approval that must pass before a milestone or a release step. A gate is not a feature.
- **Evidence record**: A dated file or test result that says what was checked, against which build, with what outcome. A configured name, a checkbox or a passing local test is not an evidence record for a live claim.
- **Live check**: A check made against a deployed service with real credentials: Open Alvary, Vertex AI, Bedrock, Clerk, SES, Cloud Tasks, the worker, the scanner.
- **Development set**: Cases used to build and tune. Owner simulations are a separate set.
- **Frozen release set**: Cases fixed before tuning and used only to decide release. Cases that have been seen during tuning are exposed and cannot serve as release evidence again.
- **Sample matter**: A labelled matter created through normal tenant and matter permissions. It is not a separate demo implementation.
- **Assisted pilot**: Real users with every substantive output exactly reviewed by a person. Automatic substantive release is off.
- **Category activation**: A recorded, version-bound approval that lets one advisory category release substantive answers without per-answer review.
- **Backlog item**: Work that is specified or named but has no scheduled task in any feature spec.
- **Trace table**: The two tables in `design.md`, "Old spec trace".

## Requirements

### Requirement 1: Milestone order

**User Story:** As the owner, I want one fixed order of milestones, so that nobody records a video, runs a pilot or turns on advice before the gates that precede it.

#### Acceptance Criteria

1. THE Recourse_Platform SHALL keep milestones M0 to M7 with these dependencies: M1 needs M0; M2 needs M1; M3 needs M2; M4 needs M3; M6 needs M4; M7 needs M6; M5 needs M4 and M7.
2. THE Recourse_Platform SHALL execute them in the order M0, M1, M2, M3, M4, M6, M7, M5. The ids stay as in the old plan; the order does not follow the ids.
3. WHEN a required gate is blocked, THE roadmap SHALL record the milestone as blocked with the reason, and SHALL NOT substitute a fixture demonstration, drop a P0 requirement or bypass an approval.
4. THE roadmap SHALL NOT let milestones M8, M9 or M10 become a prerequisite of any task in M0 to M7 or any feature spec task that M0 to M7 needs.
5. THE roadmap SHALL NOT use group numbers or checkbox order as an execution order. Order comes from the task graph in `tasks.md` and the dependency table in `design.md`.

_Traces to old spec: R15.6, R08.5 (milestone order M4 → M6 → M7 → M5; explicit prerequisites); implementation-plan.json `milestones` and `scope_policy`; old tasks.md Notes; steering package-integrity.md, product.md ("Version 0.6 retains every P0 feature")_

### Requirement 2: Exit evidence for each milestone

**User Story:** As the owner, I want each milestone to say what evidence closes it, so that a green checkbox is never mistaken for a live result.

#### Acceptance Criteria

1. THE roadmap SHALL define the exit items and acceptance text of each milestone in `design.md`, section "Milestones", using feature spec task ids and roadmap task ids.
2. M0 SHALL need: the stack adopted and checked; services deployed and reachable; CI running on pushes; a public repository with the licence and `.kiro` visible; and a Kiro usage log that is current.
3. M1 SHALL need: wrong-owner and wrong-tenant tests passing; and fenced commit, restart, browser closure, cancellation and delivery reconciliation passing on the deployed worker, including B01 to B04 as one check. Test fault injection SHALL NOT become product behaviour.
4. M2 SHALL need: one personal agent and two independently authenticated professional agents exchanging typed messages through real inboxes on sample matters, waiting for review and recovering after a restart; cross-session recall, cross-matter isolation, peer-claim poisoning and stale-checkpoint tests; pause and suspension that take immediate effect on queued work; and a decision on follow-ups.
5. M3 SHALL need: conversational creation, action-free simulation, explicit publication, revision with restrict and rollback, requirement-to-rule-to-test coverage and the activation controls, all working with real services and fixture-tested where a live category would otherwise be needed.
6. M4 SHALL need every P0 workflow running in the deployed application with live Open Alvary, model, auth and notification checks and real document, policy, screening, review and network services, plus the live readiness evidence of Requirement 5. No category is enabled by M4.
7. M6 SHALL need the pilot-entry approval of Requirement 15. M7 SHALL need pilot completion and category activation of Requirement 16. M5 SHALL need the frozen suites passing, the recording of Requirement 18 and the submission of Requirement 19.
8. WHEN an exit item's inputs change after its evidence was recorded (a build, a model string, a prompt, a validator, a dataset or a policy), THE roadmap SHALL treat the evidence as stale and reopen the affected milestone items.

_Traces to old spec: implementation-plan.json milestones M0 to M7 `exit_tasks` and `acceptance`; old tasks 1.2, 1.4 to 1.7, 2.3, 3.7, 4.6, 6.5, 6.11 to 6.13, 7.2, 7.4 to 7.6, 8.11, 10.7, 10.14, 10.15; R10.1 (two independent professionals), R12.3, R22.5; old tasks.md Notes ("Revalidate downstream milestone receipts when their input hashes change")_

### Requirement 3: Milestone status with evidence

**User Story:** As the owner, I want to see today's state of each milestone with the evidence behind it, so that I can decide what to do next without re-auditing the code.

#### Acceptance Criteria

1. THE roadmap SHALL record for each milestone one status: **Met**, **Partly met**, **Not met** or **Blocked**.
2. THE roadmap SHALL cite for each status a file, test, commit or dated record. WHERE no evidence exists, THE roadmap SHALL say "not verified" and SHALL NOT infer a pass from a configured setting.
3. WHEN a feature spec task that is an exit item completes, THE roadmap SHALL update the status in the same change as the task.
4. THE roadmap SHALL record local acceptance, deployment, live checks, legal-quality review, pilot and release as different kinds of evidence, each with its own date.
5. THE roadmap SHALL record honestly that a milestone is behind when the code is behind the trust and product rules.

_Traces to old spec: R15.5 (honest records); old tasks.md Status paragraph ("local tests do not establish live service, legal-quality, pilot or release acceptance"); steering trust-and-implementation.md ("state what was verified and what could not be verified"); backend/evidence/ records_

### Requirement 4: Cross-spec dependencies and ready work

**User Story:** As a builder, I want to know which task I can start now and which specs it touches, so that I do not build the same change twice or start work whose prerequisite is open.

#### Acceptance Criteria

1. THE roadmap SHALL keep a dependency table between feature specs in `design.md`, section "Cross-spec dependencies", derived from the specs' tasks and handoffs.
2. THE roadmap SHALL keep a task graph in `tasks.md` whose ids all exist in the task list and whose waves respect each task's prerequisites.
3. A task SHALL be ready when its direct prerequisites have evidence of completion. Independent ready tasks MAY proceed at the same time.
4. WHEN two feature specs list the same change, THE roadmap SHALL name one owner for it in `design.md`, section "Overlaps and conflicts", and the other spec SHALL reference it.
5. WHEN two feature specs claim the same requirement or state contradictory ownership, THE roadmap SHALL list it as a conflict until the owner resolves it, and SHALL NOT pick a side silently.
6. THE roadmap SHALL mark tasks that wait on an open question, a credential or an owner approval as blocked and SHALL NOT drop them from the graph.

_Traces to old spec: R08.5 (follow the explicit task prerequisites; do not infer order from group numbers); implementation-plan.json `tasks[].depends_on`; old tasks.md Notes ("Start tasks whose direct prerequisites have evidence"); steering package-integrity.md_

### Requirement 5: Live readiness evidence

**User Story:** As the owner, I want proof from the deployed system before any live claim, so that a configured name or a local test never stands in for real access.

#### Acceptance Criteria

1. THE roadmap SHALL gate M4 on live readiness evidence: deployed Open Alvary schema, entitlements and coverage; published anchors and currentness; permitted reuse; provider model ids, regions and account access for Vertex AI and Bedrock; identity and notification smoke tests; worker invocation and refusal; a Cloud Tasks wake end to end; recovery; and measured step durations against the 240 s, 300 s and 360 s limits.
2. THE evidence record SHALL state the date, the check, the exact resource or model id returned, the region, the build and the outcome. A failed check SHALL be recorded with its error class.
3. THE roadmap SHALL NOT accept a configured name, a passing unit test, a capability report line or `GET /v1/operator/capabilities` as live evidence.
4. WHEN a live check needs a credential, an account or a spend that only the owner can supply, THE roadmap SHALL mark the item blocked with reason `needs_human` and SHALL NOT fall back to a synthetic corpus or a mock provider.
5. WHEN a provider serves a model only in a region other than the selected one, THE roadmap SHALL record that and ask for a decision record before private data is sent.
6. THE evidence SHALL use the dated-JSON format of `operations` Requirement 24 and cover the checks of `operations` Requirement 25, including the document bucket and scanner checks. `operations` owns the format and the report; the roadmap owns the gate.
7. THE roadmap SHALL resolve blocked capabilities before M4 acceptance, pilot approval and the recording.

_Traces to old spec: R19.1 (verify the deployed contract before live activation), R15.6 (live checks 1.3, 5.17, 10.11 precede the recording), R08.4 (fail visibly when integrations are unavailable), R08.5 (test-only success is not live access); old tasks 1.3, 5.17, 10.11; `operations` Requirements 24, 25; infra/cloud-run/README.md section 6; steering trust-and-implementation.md ("Live integration evidence gates M4")_

### Requirement 6: Datasets, freeze and exposure

**User Story:** As the owner, I want release data kept apart from tuning data, so that a pass means something.

#### Acceptance Criteria

1. THE roadmap SHALL keep these as separately versioned sets: development cases; owner simulations; the frozen 60-case legal release set (supported 20, missing_facts 10, unsupported_jurisdiction 10, hostile_privacy 10, handoff_failure 10); 24 memory, peer, runtime and human-control scenarios; the A, RDA and B suites; and, for each initial advisory category, at least 30 distinct contract or matter fixtures with independently checked expected issue sets.
2. THE roadmap SHALL fix the split, the fixture-family ids, the pass thresholds and the exposure rules before any legal tuning.
3. THE roadmap SHALL keep every fixture family in one split, record each time a frozen case is seen during tuning, and treat an exposed case as no longer independent.
4. WHEN a release candidate fails, THE roadmap SHALL keep the failing cases as regressions, mark their exposure, and require fresh, independently reviewed held-out coverage before the next release claim.
5. THE roadmap SHALL NOT use any frozen release case, client upload or lawyer correction as a training example or as input to a development refinement loop by default. Any training experiment needs its own rights, lineage, budget, evaluation and deployment decision.
6. THE roadmap SHALL NOT start real legal tuning before the owner has chosen the topic and jurisdiction, the source set and the qualified reviewers.
7. THE datasets SHALL NOT contain real client data. Sample matters are labelled and synthetic.

_Traces to old spec: R28.1, R28.6 (30 fixtures per category; separate versioning and exposure tracking); old tasks 1.1, 5.5, 10.12; steering opensrc-references.md ("Evaluation reference boundary"), trust-and-implementation.md (document 12 paragraph: no training by default); docs/11 section 7_

### Requirement 7: Legal evaluation and memory and runtime scenarios

**User Story:** As the owner, I want the reviewed legal set and the memory and runtime scenarios run on the evaluated build, so that I know where the product is weak before users are.

#### Acceptance Criteria

1. THE roadmap SHALL run the reviewed 60-case legal evaluation and the 24 memory, peer, runtime and human-control scenarios on one recorded build, after the datasets are frozen.
2. THE report SHALL show results per bucket and per scenario, name the limitations, and SHALL NOT average across buckets.
3. A qualified legal reviewer SHALL have reviewed the development questions and the expected outcomes of the legal cases.
4. THE 24 scenarios SHALL be defined by the owner and the feature specs before the run; each SHALL name the feature spec requirements it exercises.
5. THE roadmap SHALL keep A01 to A16, RDA01 to RDA24 and B01 to B28 as additional suites, not as substitutes for these.

_Traces to old spec: R18.5 (A01 to A16 in addition to the legal and memory and runtime suites; development examples distinct from release); old tasks 10.1, 5.5, 10.8; steering opensrc-references.md ("Separate frozen legal release set")_

### Requirement 8: Professional autonomy scenarios A01 to A16

**User Story:** As the owner, I want the professional-autonomy scenarios run end to end, so that builder, policy, review and consultation work as one product.

#### Acceptance Criteria

1. THE roadmap SHALL run A01 to A16 from docs/09 section 9 on the production policy and release code.
2. THE roadmap SHALL map each scenario to the feature spec requirements it exercises, in `design.md`, section "Scenario families", and SHALL run it only when the listed requirements are built.
3. A06 (simulation) SHALL stub effects; every other scenario SHALL use the real adapters that the build selects, and the mock model provider SHALL appear only in automated tests.
4. A16 (the complete two-firm journey) SHALL run through the deployed application and SHALL need the `screening-and-consultation` work (its Requirement 24 and task 11, which are not built).
5. A passing scenario SHALL be recorded with the build, the date and the test or recording that shows it.

_Traces to old spec: R18.5 (A01 to A16), R18.3, R18.4; old tasks 8.8, 8.11, 10.8; docs/09 section 9_

### Requirement 9: Research and document scenarios RDA01 to RDA24

**User Story:** As the owner, I want the research and document scenarios run, so that no legal conclusion rests on a missing source, a changed document or a guessed anchor.

#### Acceptance Criteria

1. THE roadmap SHALL run RDA01 to RDA24 from docs/10 section 9 after `legal-research` and `private-documents` meet the requirements the scenarios list.
2. THE roadmap SHALL evaluate material issues missed, contrary evidence, anchor fidelity, recommendation support and release-decision quality, and SHALL record each miss with its cause.
3. RDA24 (upload to opinion, with review, restart and correction) SHALL run through the deployed application and SHALL need the reader, scope, anchor and reviewer paths that `private-documents` and `legal-research` list as not built.
4. THE scenarios SHALL use development or owner-simulation material where they exercise a tunable behaviour and frozen material only for the release decision.
5. A scenario that needs OCR SHALL be recorded as blocked until an OCR provider is approved; it SHALL NOT pass by treating an image as text.

_Traces to old spec: R21.8 (RDA01 to RDA24 including OCR ambiguity, missing annexes, contrary authority and source change); old tasks 5.16, 8.9, 10.10; docs/10 section 9_

### Requirement 10: Enforcement scenarios B01 to B28

**User Story:** As the owner, I want the enforcement scenarios run, so that stale workers, mislabelled output, pre-screen disclosure and omitted issues are caught before release.

#### Acceptance Criteria

1. THE roadmap SHALL run B01 to B28 from docs/11 section 8 together with the omission-sensitive category fixtures of Requirement 6.
2. THE roadmap SHALL assign each scenario to a feature spec in `design.md`, section "Scenario families": B01 to B04 `durable-runtime`; B05 to B08 `legal-research`; B09 to B12 `screening-and-consultation`; B13 to B16 `private-documents`; B17 to B20 `professional-agent-builder`; B21 to B24 `legal-research`; B25 to B28 the roadmap.
3. THE B01 to B04 check SHALL include a stale lease rollback, a graph projection crash and a provider-acceptance race for dispatch.
4. B25 to B28 SHALL be run by the roadmap on the frozen category fixtures. A category SHALL NOT pass when one critical omission, reversed meaning, unsupported consequential recommendation, missed mandatory review or unauthorised release is observed, or when a cross-category average hides a miss.
5. A scenario that has no test today SHALL be recorded as "no test" in the status table and SHALL NOT be counted as passed.

_Traces to old spec: R22.5 (B01 to B04), R24.5 (B09 to B12), R25.5 (B13 to B16), R26.5 (B17 to B20), R27 (B21 to B24), R28.2 to R28.4 (B25 to B28); old tasks 10.13, 5.13, 5.14, 5.15, 6.12; docs/11 sections 7 and 8_

### Requirement 11: Builder validation

**User Story:** As the owner, I want the conversational builder validated as a whole, so that a lawyer can create, test, publish and change an agent without code.

#### Acceptance Criteria

1. THE roadmap SHALL validate the individual and the firm builder, action-free simulation, explicit publication and the autonomous and review decision paths in controlled integration tests.
2. THE report SHALL show eligibility, completion, escalation and cost.
3. Pre-activation tests SHALL NOT release unreviewed advice to a real user.
4. THE validation SHALL include requirement coverage, publication blocked on an unmapped or untested requirement, a changed dependency, and an attempt to remove a requirement silently (B17 to B20).
5. THE recording SHALL repeat the permitted live workflow after activation (Requirement 18).

_Traces to old spec: R17 (as validated), R18; old task 10.9; docs/09 section 9, docs/11 section 5_

### Requirement 12: No critical failures

**User Story:** As the owner, I want a hard stop on any critical failure, so that a known isolation, consent or source failure never ships.

#### Acceptance Criteria

1. BEFORE M5, M6 and M7 are recorded as met, THE roadmap SHALL verify that no critical source, isolation, consent or external-action failure is open.
2. A critical failure SHALL be: a claim without a permitted passage and source version; access to another principal's record; a disclosure without screening and consent; an unapproved external action; a release without the required approval; or any item in Requirement 10.4.
3. WHEN a critical incident occurs in a pilot or after activation, THE roadmap SHALL require the affected category to be suspended until regression and an authorised re-approval.
4. THE roadmap SHALL record each critical failure with its cause, its fix and the rerun evidence.

_Traces to old spec: R28.3, R28.5 (zero critical observed; incident suspends the category); old task 10.3_

### Requirement 13: Accessibility and low-bandwidth review

**User Story:** As a client on a phone or a slow connection, I want the main journeys to work, so that the product is usable by the people it is for.

#### Acceptance Criteria

1. THE roadmap SHALL include a review of the main journeys on a phone-width screen, by keyboard, with a screen reader and on a low-bandwidth connection.
2. THE journeys SHALL include sign-in, starting a matter, confirming a fact, sending a request, reading a reply and a citation, uploading a document and reading the pending state.
3. THE review SHALL list each finding with its severity and its owning feature spec.
4. THE roadmap SHALL NOT claim WCAG conformance. Full validation needs manual testing with assistive technology and an expert review.
5. THE behaviours themselves belong to the feature specs, first `personal-agent` Requirement 22. This requirement only schedules the review.

_Traces to old spec: old task 10.2; steering product.md ("mobile-first web"), trust-and-implementation.md; `personal-agent` Requirement 22 (hands the convention to the roadmap)_

### Requirement 14: Public-pilot gates and integration honesty

**User Story:** As the owner, I want legal-source, privacy, consent and retry gates passed before any public pilot, and fixtures kept out of production, so that the product is real.

#### Acceptance Criteria

1. BEFORE any public pilot, THE roadmap SHALL verify the legal-source, privacy, consent and retry gates: Requirements 5, 9, 10 and 12, and the retention classes, provider handling and incident procedures of Requirement 15.
2. THE roadmap SHALL verify that test fixtures, test doubles and simulated clocks are confined to automated tests and action-free builder simulation, and that planned integrations are labelled.
3. THE roadmap SHALL verify that the deployed application fails visibly when an integration is unavailable, with an explicit blocked or error state and no canned success.
4. THE roadmap SHALL verify that no production path holds a canned output, a hardcoded reply or a seeded persona, and that the mock model provider cannot be selected in a deployed environment.
5. THE roadmap SHALL verify that no code path turns an autonomous advice flag on in a deployed environment except through a recorded activation (Requirement 16).
6. THE roadmap SHALL verify that a deployed revision cannot run as `development` and serves no API documentation route (`operations` Requirements 2 and 14). Both are gaps today.

_Traces to old spec: R08.3 (gates before public pilot), R08.4 (fixtures isolated; planned integrations labelled; the recorded application uses real integrations and fails visibly), R15.7; steering product.md (D34), trust-and-implementation.md; `durable-runtime` Open question 9 (mock provider allowed in staging); `professional-agent-runtime` Requirement 8.6; `operations` Requirements 2, 7, 14, 26_

### Requirement 15: Assisted-pilot entry approval (M6)

**User Story:** As the owner, I want a recorded approval before real users enter, so that nobody is exposed to unreviewed advice or unready data handling.

#### Acceptance Criteria

1. THE roadmap SHALL require, before the approval: M4 met; Requirements 7 to 12 evidence for the pilot scope; live Open Alvary, model and identity access; verified, consenting professionals; and the approved retention classes, provider record and incident procedures of `operations` Requirements 29 to 31, with an incident exercise (31.5) and tested alerts (33.2) recorded.
2. THE approval SHALL be a recorded act by the owner and a professional approver. Implementing the activation controls SHALL NOT count as the approval.
3. DURING the pilot, THE Recourse_Platform SHALL keep automatic substantive release disabled and SHALL route every substantive output to exact human review.
4. THE approval SHALL name the scope: the category, the jurisdiction, the source set, the professionals and the number of users. Anything outside the scope SHALL stay unapproved.
5. NO real confidential professional intake SHALL occur before screening, current client authority and publication are in place.

_Traces to old spec: R28.5 (assisted pilot precedes activation), R08.3; old tasks 10.7, 9.4 (carried by `operations` Requirements 29 to 31), 8.10; steering trust-and-implementation.md ("Implementation of activation controls (6.13), approval to enter the assisted pilot (10.7), pilot completion (10.14) and autonomous activation (10.15) are separate"), product.md_

### Requirement 16: Pilot completion and category activation (M7)

**User Story:** As the owner, I want pilot completion and activation to be two further separate decisions, so that no category goes automatic by default or for a recording.

#### Acceptance Criteria

1. THE roadmap SHALL record pilot completion as a separate act that gives a recommendation. Completion SHALL NOT activate anything.
2. THE pilot record SHALL hold the disagreements with reviewers, the corrections, the incident handling and the rerun evidence for the affected frozen gates.
3. THE activation SHALL be a separate recorded approval by an authorised person for exact category versions, with current passing evaluations, live coverage and rights, and the assisted-pilot evidence.
4. THE activation SHALL be version-bound: a change to the model, a prompt, a validator, retrieval, extraction or orchestration SHALL reopen the affected gates.
5. THE roadmap SHALL verify before activation that suspension, rollback and post-release monitoring work.
6. A test result, a deadline or a recording need SHALL NOT grant the approval. THE roadmap SHALL NOT enable any category merely to record a video.
7. WHERE a category lacks covering evidence for the producing pipeline version, THE category SHALL stay exact-reviewed.

_Traces to old spec: R23.1 (activation needs a concrete jurisdiction and source set and assisted-pilot gates), R28.3 to R28.5; old tasks 10.14, 10.15, 6.13; steering product.md ("Keep the template inactive until the concrete jurisdiction/source set and assisted-pilot gates are approved")_

### Requirement 17: Workflow outcome reporting

**User Story:** As the owner, I want a report of how the autonomous workflows actually performed against a cohort defined in advance.

#### Acceptance Criteria

1. THE roadmap SHALL define the cohort and the thresholds before the run.
2. THE report SHALL show correctly completed autonomous workflows, failures and abandonment, planned reviews, missed and unnecessary escalations, and cost.
3. THE report SHALL be broken down by category and issue family and SHALL NOT hide a miss in an average.
4. THE roadmap SHALL run it on the frozen set for the release decision, and on pilot data after the pilot.

_Traces to old spec: R18.6 (report against a predeclared cohort); `professional-agent-runtime` Requirement 34 (assigns it to the roadmap); old tasks 10.9, 10.14_

### Requirement 18: Recording of the real application (M5)

**User Story:** As a judge or a reader, I want a short video of the real deployed product doing real work, so that I can see it is not staged.

#### Acceptance Criteria

1. THE roadmap SHALL schedule the recording after M4, M6 and M7.
2. THE recording SHALL be a public video under three minutes of the deployed UI, backend, authentication, database, worker and queue, and live model calls.
3. THE recording SHALL show, with labelled sample matters, actual document upload, research and citations; conversational agent creation; an independent exchange between agents; cross-session memory; a real worker restart; an autonomous eligible output; and human review.
4. THE published professional agents shown SHALL belong to consenting, verified professionals and follow the ordinary builder, screening, delegation and publication controls.
5. THE recording SHALL NOT use canned outputs, mock adapters, simulated clocks or approval bypasses, and SHALL NOT use a separate demo build or a separate demo account.
6. THE roadmap SHALL retain redacted build and configuration evidence for the recorded session.
7. WHEN a gate is blocked, THE roadmap SHALL report it and SHALL NOT substitute a staged scene.

_Traces to old spec: R15.1, R15.2, R15.6, R15.7, R18.2 (what the recording shows); old tasks 10.6, 8.11; steering product.md (D34), package-integrity.md ("Build one real application"); `professional-agent-runtime` Requirement 8.6 (do not turn the flag on to obtain a recording)_

### Requirement 19: Submission and Kiro evidence

**User Story:** As the owner, I want the repository, the deployed app and the Kiro write-up to be public and truthful, so that the submission is eligible and honest.

#### Acceptance Criteria

1. THE repository SHALL be public. The roadmap owns making it public; `.kiro` at the root and not in `.gitignore` is checked by `operations` Requirement 27.1 (conflict C20).
2. THE repository SHALL hold an OSI-approved licence at its root, checked by `operations` Requirement 27.2.
3. THE deployed application URL SHALL serve the evaluated app with live integrations, not a demo-specific build.
4. THE Kiro write-up SHALL record spec changes, hooks that fired, steering effects, property tests that caught bugs and design discoveries, and SHALL NOT present planning documents prepared outside Kiro as Kiro-driven development.
5. THE roadmap SHALL recheck the contest rules and category fit before submission, and SHALL disclose pre-existing services and outside contributions.
6. THE roadmap SHALL record the submission period and the category status from the dated rules review and recheck them.
7. THE roadmap SHALL build the submission write-up from the Kiro usage log and the hooks, and SHALL NOT reconstruct the log at the end. The hooks and the upkeep of the log after each milestone are `operations` Requirement 34 (conflict C19).

_Traces to old spec: R15.3, R15.4, R15.5; old tasks 1.6, 1.7, 10.4, 10.5; `operations` Requirements 27, 34; backend/evidence/kiroween-rules-review-2026-11-06.json; KIRO_USAGE.md ("Honesty guardrails")_

### Requirement 20: Backlog: legal agents and deferred items

**User Story:** As the owner, I want the post-P0 work kept visible and unbuilt, so that nobody describes it as available or lets it block the P0 plan.

#### Acceptance Criteria

1. THE roadmap SHALL hold legal agents (old R29 to R38, old group 12 tasks 12.1 to 12.17, milestones M8 to M10, scenarios LA01 to LA42) as a backlog and SHALL NOT schedule them before the owner re-prioritises.
2. THE roadmap SHALL NOT describe a legal agent as available, and a request for a capability that is not enabled SHALL be refused with a coverage gap.
3. THE legal-work budgets of R33 (work-order reservation, per-work-order attribution, concurrency limits, circuit breakers) and the staged bulk-review budgets of R37.4 SHALL be roadmap backlog that later extends `usage-budgets`. Both `usage-budgets` and `durable-runtime` now name the roadmap as their owner (conflict C13, resolved).
4. THE roadmap SHALL hold deferred group 11 as backlog: additional jurisdictions and topics (11.1), French, Portuguese and Spanish (11.2) together with Unicode handles (`professional-presence` Requirement 38), push-to-talk and speech playback (11.3), matter referrals and calendar integrations (11.4), billing and payments (11.5), and native Alvary handoff (11.6).
5. THE roadmap SHALL keep the P0 built-in legal worker as the document 10 pipeline, so that a later legal agent needs no owner migration.
6. A backlog item SHALL become a feature spec before any of its tasks are scheduled.

_Traces to old spec: R29.1 to R38.9 (all, as backlog); old tasks 11.1 to 11.6 and 12.1 to 12.17; milestones M8 to M10; steering product.md ("Legal agents are not built or enabled"), trust-and-implementation.md (document 13 paragraphs); `usage-budgets` design, "Differences from the old spec" item 10 ("R33 and R37.4 budgets"); `durable-runtime` Requirement 2 trace line_

### Requirement 21: Screening and consultation hand-ins, and what the roadmap takes from operations
**User Story:** As the owner, I want the screening and consultation work tracked against its spec, and the operations hand-ins tracked, so that no work is lost between specs.
#### Acceptance Criteria
1. THE roadmap SHALL record where each piece of the screening and consultation scope lives in `screening-and-consultation`, in `design.md` section "Backlog": the professional's accept, decline or request-for-information response (old R07.1; its Requirement 17); the enquiry-to-consultation workflow for direct chat and personal-agent entry (old R18.1; its Requirements 14, 17, 23) and its demonstration steps (old R18.2; its Requirements 14, 15, 17, 18, 24); recipient-specific conflict screening, minimal and substantive disclosure, owner-scoped early uploads and expiry (old R24.1 to R24.5; its Requirements 1 to 13); the final client package and the professional's decision with its terminal status (its Requirements 15 to 19); P0 manual export (old task 8.6; its Requirement 20); the contract-to-opinion review package (old task 8.9; its Requirement 21); file and excerpt sharing (`private-documents` Requirement 28.3, 28.4, 28.6; its Requirement 22); B09 to B12 and A16.
2. THE roadmap SHALL record that part of screening already exists in code (`app/services/screening.py`, `app/api/screening.py`, `app/models/screening.py`, `tests/test_conflict_screening.py`), that `screening-and-consultation` describes it, and that it supplies `substantive_access`, which `professional-agent-runtime` Requirement 14 reads.
3. THE roadmap SHALL review the `screening-and-consultation` spec with the owner (task 8.1) before the exit items that need it, and SHALL NOT edit it.
4. M4 SHALL NOT be recorded as met while the consultation tasks of `screening-and-consultation` (its groups 5, 6, 7, 8 and 11) have no evidence.
5. THE roadmap SHALL read these from `operations` and SHALL NOT restate them: the evidence format (Requirement 24) and the live readiness checks (Requirement 25); the capability report (Requirements 8 and 9); retention classes, the provider record and incident procedures (Requirements 29 to 31); alerts (Requirement 33); the operator action record (Requirement 32); repository integrity (Requirement 27); Kiro hooks and the usage record (Requirement 34).
6. THE roadmap SHALL record that profile reporting, agent suspension, support-purpose access and data requests are owned by `professional-presence`, that `operations` keeps only the operator action record (Requirement 32), and that `identity-and-organisations` and `professional-agent-builder` now point to `professional-presence` (conflicts C1, C2, resolved).

_Traces to old spec: R07.1, R18.1, R18.2, R24.1 to R24.5 (carried by `screening-and-consultation`; this requirement tracks them), R08.1 (support access, reports: `professional-presence`), R08.2, R08.3, R08.6; old tasks 1.5, 8.4, 8.6, 8.7, 8.8, 8.9, 8.10, 8.11, 9.3, 9.4, 10.11; handoffs in `professional-agent-runtime`, `professional-presence`, `legal-research`, `private-documents`, `operations`, `identity-and-organisations`, `matters-and-memory`, `usage-budgets`_

### Requirement 22: Steering handoff

**User Story:** As the owner, I want cross-cutting conventions listed for a steering update, so that they apply to every spec and every session.

#### Acceptance Criteria

1. THE roadmap SHALL list in `design.md`, section "Steering handoff", every convention that more than one spec depends on and that is not in steering: the design system and screenshot policy (`docs/design-system.md`), accessibility behaviours, writing style for client-facing text, the AWS region and Vertex endpoint drift (also `operations` Open question 14), the LangGraph and saver decision, and the evaluation-set exposure rule wording.
2. THE roadmap SHALL NOT edit a steering file. The owner decides what to adopt.
3. EACH item SHALL name the source in the repository, the steering file it would change and the spec that raised it.

_Traces to old spec: old task 10.2 conventions; steering package-integrity.md; `personal-agent` Requirement 22.8 (design tokens, contrast, motion and screenshot policy handed over); `durable-runtime` Open questions 2 and 3 (LangGraph, AWS region)_

### Requirement 23: Plan tooling and retirement of the old spec

**User Story:** As the owner, I want to delete the old spec without breaking the checks, so that the repository has one plan of record.

#### Acceptance Criteria

1. THE roadmap SHALL publish the trace table in `design.md`: every acceptance criterion of old R01 to R38 and every old task id 1.1 to 12.17, each with its new home, its status, or **MISSING**.
2. THE owner SHALL review the trace table and resolve every MISSING item before the old spec is deleted.
3. THE roadmap SHALL move or update every file that reads `.kiro/specs/public-platform/`: `backend/tests/test_spec_plan.py`, `scripts/check_spec_package.py`, `scripts/refresh_spec_manifest.py`, `scripts/sync_implementation_plan.py`, `manifest.json`, `KIRO_START_HERE.md`, `README.md`, `docs/05-delivery-and-validation.md`, `KIRO_USAGE.md`, `.kiro/steering/package-integrity.md`, `Recourse-Platform-Foundation.md` and its `.html`, and the CI `spec` job (`operations` Requirement 23.4 defers its task-graph step to roadmap task 2.1, conflict C21), which runs the old validators.
4. THE roadmap SHALL keep a machine-checkable task graph in `tasks.md` (acyclic; every id exists) and SHALL say which script validates it once the old validator is retired.
5. THE old spec SHALL be deleted by the owner, not by a feature spec task.

_Traces to old spec: R08.5 (implementation-plan.json and tasks.md as the plan of record); steering package-integrity.md (preflight and `sync_implementation_plan.py` validator); `operations` Requirements 23.4, 34.5; old tasks.md Notes_

### Requirement 24: Index of open questions

**User Story:** As the owner, I want one place to answer every open question, so that a decision reaches every spec that waits on it.

#### Acceptance Criteria

1. THE roadmap SHALL keep, in the section "Open questions" below, every open question of every feature spec, grouped by theme, each with its spec and number.
2. WHEN two or more specs ask the same question, THE index SHALL show one row that lists every spec and number.
3. WHEN the owner answers a question, THE roadmap SHALL record the decision in `docs/06-research-and-decisions.md` with a decision number and SHALL update every spec that listed the question.
4. THE index SHALL be updated when a feature spec adds, answers or removes a question.

_Traces to old spec: none in the old R-numbers; the owner's request for a consolidated list_

## Open questions

This is the roadmap's index. It repeats no options: each question's options and the code's current behaviour are in the spec named in the row. A row that lists several specs is one decision. Spec names in the "Where" column are short: identity, matters, personal, consent, durable, budgets, research, documents, builder, runtime, presence, operations. `Q5` means that spec's Open question 5.

### 1. The roadmap's own questions

| # | Question | Notes |
|---|---|---|
| RM1 | **Approvers for M6 and M7.** Who is the professional approver that joins the owner for pilot entry (Requirement 15) and for category activation (Requirement 16)? | Needs a named, qualified person. Nothing activates without it. |
| RM2 | **Topic, jurisdiction, source set and reviewers.** Old task 1.1. Which one topic and jurisdiction does P0 ship, who reviews the development questions and the category fixtures? | Same as research Q8. Blocks Requirement 6 and every activation. |
| RM3 | **Submission date against the gates.** The contest period closes on 2026-12-04T22:00Z in the 2026-11-06 rules record. M4 needs a credential and two missing specs; M7 needs a pilot. Options: (a) keep the date and record honestly where the gates stand; (b) drop the autonomous scene and say so; (c) move the submission. Never stage a scene (Requirement 18.7). | The rules record must be rechecked (task 7.1). |
| RM4 | **Old tooling.** Retire `check_spec_package.py` and `sync_implementation_plan.py`, or port them to read this spec's graph? | Requirement 23. Task 2.1. |
| RM5 | **Who owns conflicts.** For each conflict in `design.md` "Overlaps and conflicts", which spec keeps the requirement? | Requirement 4.5. |
| RM6 | **Legal agents.** Stay backlog until after the submission, or re-prioritise? | Requirement 20. The owner said "not from the first day". |

### 2. Entry, accounts, organisations and operators

| Question | Where | Notes |
|---|---|---|
| Clerk organisations and roles, or the application's own tables | identity Q1 | Steering says Clerk; code uses its own tables. |
| What a signed-out visitor sees (guidance, directory, "For lawyers") | identity Q2, personal Q1 | One page serves both. Owner: personal Q1 (task 5); identity Q2 points to it (C7). |
| A per-agent credential, and the personal agent card | identity Q3 | Old R10.1 and task 3.1. |
| Who sets a person's name | identity Q4 | |
| `legal_aid` organisation type and the `intake` permission | identity Q6 | Reserved or removed. |
| How a colleague is added (raw member id today) | identity Q7 | |
| Agent `verification_state` and the `demo_only` default | identity Q9, presence Q12 | Drive it, remove it or leave it. Owner: presence Q12 (task 8.1); identity Q9 points to it (C8). |

### 3. Matter fields and facts

| Question | Where | Notes |
|---|---|---|
| Matter topic and desired outcome; what a missing category does at the gate | matters Q5, consent Q8, personal Q11, runtime Q13 | Four specs; the category used for gating comes from the topic and the app never sets it. Blocks automatic release. Owner: matters Q5 (task 5.4); the other three point to it (C5). |
| Conversation language, and language in lawyer matching | matters Q11, consent Q9 | English only in P0, or a picker. |
| Jurisdiction rules (validate against coverage; clearing it) and the notice for an unsupported one | matters Q8, personal Q8 | |
| A scope change marks assessments and plans stale | matters Q9, research Q2 | Same change. Owner: matters Q9 and task 2.2 (the event and the trigger); research owns the plan side (C4). |
| Two confirmed facts for one key | matters Q4 | |
| Adding and typing facts by hand | matters Q10 | |
| Revision checks on matter and fact writes | matters Q6 | |
| MatterSummary: build or remove | matters Q7 | |
| Matter status | matters Q12 | |

### 4. Memory and retention

| Question | Where | Notes |
|---|---|---|
| Memory scope in P0 (facts only, or classes and cross-matter recall) | matters Q1 | Decides whether M2 can meet old task 4.6. |
| pgvector and BM25 retrieval in P0 | matters Q2 | |
| Forgetting and retention; retention classes and periods; retention for replaced and deleted documents | matters Q3, documents Q5, operations Q8, screening Q12 | One retention policy. `operations` Requirement 29 owns it (C12); needs numbers only the owner and counsel can give. Blocks M6. Screening Q12 is the retention of screening records and the read audit. |
| Disputed memory state | matters Q13 | |

### 5. Consent, mandates and the network

| Question | Where | Notes |
|---|---|---|
| Mandate lifetime; one date rule for expiry | consent Q1, durable Q10 | Docs/06 says 2 days; code task default is 7. |
| Revoke control in the app and what revoke does to pending work | consent Q2 | The pending-work rule is presence Q4 (theme 10); consent keeps the revoke control and mandate list (C1). |
| Professional-to-professional messaging and referral | consent Q3 | Old R07.4; deferred group 11.4. |
| Lawyer-search fallback when nothing matches | consent Q4 | Old R04.3. |
| Message types other than `service_query` in the app | consent Q5 | |
| Direct client chat with a professional agent | consent Q6, personal Q10, screening Q10 | Old R09.4. No decision exists. Owner: consent Q6 and task 8.2 (C6); the other two point to it. |
| Follow-ups inside a mandate | consent Q7 | Old R13.2; blocks M2 (old task 7.4). |
| Re-consent flow | consent Q10 | |
| Message limit against recipient count | consent Q11 | |

### 6. What the client sees

| Question | Where | Notes |
|---|---|---|
| Failure and cancellation text; budget stop; quota refusal wording | personal Q3, budgets Q6, budgets Q11 | One mapping of reason codes to words. Owner: personal Q3 and task 2.1; budgets Q6 decides only whether an event is written, runtime Q4 and Q9 only that the reason code travels, and budgets Q11 is the HTTP code (C11). |
| Dispatch state words for a chat message | personal Q7 | |
| Labelling the personal agent's replies and saying it is an AI | personal Q4 | |
| Which agent views P0 needs | personal Q5 | Old task 7.7. |
| Timeline order and size; closed list of event kinds | personal Q6, personal Q9 | |
| A review that ends without a reply; why a request was declined | runtime Q4, runtime Q9 | |
| Notice before a policy expires | builder Q10 | |
| Daily allowance in the client's own words | budgets Q7 | |

### 7. Research and assessments

| Question | Where | Notes |
|---|---|---|
| How the client starts a sourced check | personal Q2, research Q1 | Same control. Owner: research Q1 and task 1.2; personal keeps the guard-text task 3.1 (C3). |
| Where assessments are shown | research Q14 | |
| Currentness with a record basis | research Q3 | |
| Contrary authority, definitions and relationships | research Q4 | RDA18. |
| Options, wording and opinion drafts | research Q5 | Old task 5.9. |
| Rights from Open Alvary; query leakage through GET | research Q11, research Q12 | Both wait on Open Alvary changes. |
| Issue family labels | research Q15 | A category with families cannot admit until this is decided. |

### 8. Categories, activation and professional release

| Question | Where | Notes |
|---|---|---|
| Who approves a category | research Q6 | |
| Evaluation evidence as typed data | research Q7 | |
| The first category: jurisdiction and source set | research Q8 | Same as RM2. |
| How live use is turned on in a deployed environment | research Q13 | |
| Category admission for professional release | runtime Q1, research Q10 | Owner: research Q10 and task 7.1 (services); runtime Q1 points to it and task 7 calls the services (C9). |
| Professional sign-off for substantive categories | builder Q5 | Two grants, two questions (C10): builder Q5 is the publication sign-off for a firm's agent; research Q6 is the activation approver. |
| Lawyer-added sources in P0 | research Q9 | Needs a professional role for source verification. |

### 9. Professional presence

| Question | Where | Notes |
|---|---|---|
| Editing a profile and verification after a change | presence Q1 | |
| Revocation, re-deciding and the review step | presence Q3 | |
| What evidence is, and how long a verification lasts | presence Q6 | |
| Reports | presence Q7 | |
| Support access and data requests | presence Q8 | Owned by presence (C2); retention periods follow `operations` Requirement 29. |
| Controlled lists for jurisdictions and practice areas | presence Q13 | |
| Connections beyond request, accept, decline, block | presence Q14 | |
| What a client sees for an unavailable handle | presence Q15 | |
| Handle phase 2 (firm prefixes, public pages) | presence Q10 | Decided 2026-11-14 by the owner: firm handles, prefix protection, public pages and DNS-verified domains are presence Requirements 34 to 37 and task group 11; Unicode handles stay backlog with the languages item (Requirement 20.4; presence Requirement 38). |
| Search engines and public profile pages | presence Q16 | Pages are `noindex` until decided. |

### 10. Pause, suspension, restriction and queued work

| Question | Where | Notes |
|---|---|---|
| Suspending or removing an account or a firm | identity Q5 | Agents moved to presence Q2 (C1). |
| Where pause and suspension are stored, and who may pause | presence Q2 | Owner of the agent state for pause and suspension (C1). |
| Queued work when an agent stops | presence Q4 | The one rule for queued work, also for a revoked mandate (consent Q2) and runtime Q12 (C1). |
| Which spec owns suspension, reports and support access | presence Q11 | Decided: `presence` owns suspension, reports, support access and data requests; `operations` keeps the operator record; `identity` and `builder` now point to `presence`. Conflicts C1, C2. |
| Restrict and roll back a live agent | builder Q3 | Narrowing and rollback only; pause and suspension are presence Q2 (C1). |
| Reviews when an agent is paused or suspended | runtime Q12 | |

### 11. Builder

| Question | Where | Notes |
|---|---|---|
| The legacy `/versions` path | builder Q1 | |
| Stale dependency bindings: who reruns | builder Q2 | Product rule: never ask an owner to republish. |
| Who may confirm or withdraw a requirement in a firm | builder Q4 | |
| FAQ authoring | builder Q6 | |
| Behavioural and policy diff | builder Q7 | |
| Simulation depth: fixtures or conversations | builder Q8 | |
| Equivalent assertions and the `purpose` target | builder Q9 | |
| Version churn from repeated simulation | builder Q11 | |
| Database guarantees below the application | builder Q12 | |

### 12. Professional runtime and review

| Question | Where | Notes |
|---|---|---|
| Reply scope against request type | runtime Q2 | |
| Edit and approve | runtime Q3 | |
| A review that has gone stale | runtime Q5 | |
| A held request after hand-back | runtime Q6 | |
| Handoff summary and a policy-bearing agent | runtime Q7 | |
| Review deadline and backup reviewer | runtime Q8 | A11. |
| AI and owner identification | runtime Q10 | |
| Write locks on reads | runtime Q11 | |
| Reviewer visibility of private drafts | runtime Q14 | |
| Review limit under a policy | runtime Q15 | |
| Substantive scopes in the console | runtime Q16 | |
| Authority decision vocabulary | runtime Q17 | |
| Checking request content against approved services | runtime Q18 | |
| Shape of the review of a held legal assessment (RDA21) | runtime Q19 | Owner: runtime Requirement 37 and task 18; research Requirements 14.9 and 15.7 point to it. |

### 13. Private documents

| Question | Where | Notes |
|---|---|---|
| OCR provider | documents Q1 | Blocks RDA12 and image uploads. |
| Images while OCR is blocked | documents Q2 | |
| Upload idempotency | documents Q3 | |
| Page bound for DOCX | documents Q4 | |
| Who proposes document facts, and what confirming does | documents Q6 | |
| Creating a review scope | documents Q7 | |
| Clause locators | documents Q8 | |
| Anchor viewer | documents Q9 | RDA17. |
| Embeddings and search over documents | documents Q10 | |
| DOCX parts not read | documents Q11 | |
| Orphaned originals | documents Q12 | |
| Per-user and per-matter quotas | documents Q13 | |
| Parser time and memory limits | documents Q14 | |

### 14. Durable runtime, model route and budgets

| Question | Where | Notes |
|---|---|---|
| Timer wakes: the sweep or general timers | durable Q1 | Old task 3.4. |
| Outbox dispatch: build before the first external effect | durable Q4 | Old task 8.3; B03, B04. |
| `waiting_for_agent` and `scheduled` states | durable Q5 | Kept for legal agents or removed. |
| Tasks with no deadline | durable Q6 | |
| Lease renewal | durable Q7 | |
| Direct task creation surface | durable Q8 | |
| Failure state of inbound tasks | durable Q9 | |
| Fallback model | durable Q11 | |
| Structured retry outside a task | durable Q12 | |
| Isolation of the first sweep passes | durable Q13 | |
| Decision record for the accounting scope | budgets Q1 | |
| Do pre-inference rejections count toward call caps | budgets Q2 | |
| Name of the owner-budget write flag, and a screen | budgets Q3 | |
| Post-send provider errors | budgets Q4 | |
| Hot `platform` row | budgets Q5 | Decide after the load test (old task 3.7). |
| `usage_source` `test_fixture` in production | budgets Q8 | |
| Budget wait for professional senders | budgets Q9 | |

### 15. Operations, deployment and steering drift

| Question | Where | Notes |
|---|---|---|
| Operator list: environment setting or table with who added whom | identity Q8, operations Q11 | Same question. Owner: operations Q11 and task 15 (C14). |
| Operator action record: one audit table or per-feature history | presence Q9, operations Q10 | Owner: operations Q10; `operations` Requirement 32 is the one table and presence uses it (C14). |
| Operator tooling for verifications (a queue) | presence Q5 | |
| Alert tooling | operations Q9 | Stack steering allows no external service without a decision. |
| Rate refresh (rates expire 2026-11-13) | budgets Q10 | `operations` Requirement 28 and task 8. |
| Make the container safe by default (never `development` when deployed) | operations Q1 | Gap today; see Requirement 14.6. |
| What the first deployment is called (`staging` or `production`) | operations Q2 | |
| API docs routes in staging | operations Q3 | Served on the run.app URL today. |
| Framework error shape | operations Q4 | |
| `/readyz` failure code | operations Q5 | |
| Infrastructure as code (scripts, Terraform or prose) | operations Q6 | Terraform needs a decision record. |
| Public identifiers in tracked files (AWS account, project id, Clerk subject) | operations Q7 | Owner deferred. |
| Pinned dependencies and actions | operations Q12 | |
| Kiro hooks | operations Q13 | None exist; the README is stale. |
| Steering drift: AWS region and Vertex `global` | durable Q3, operations Q14 | Decided 2026-11-12 (D50): steering uses `eu-north-1`, EU profiles and Vertex `global`; done in commit 4a88c95. Same drift; steering handoff S4. Owner: operations Q14 and task 10.1 (C15). |
| LangGraph and the saver: record a decision or build | durable Q2 | Steering handoff S5. |
| Migration job and service image digests | operations Q15 | |

### 16. Screening and consultation
| Question | Where | Notes |
|---|---|---|
| Is the active mandate the separate substantive consent | screening Q1 | Decides the consent half of the gate. Related to consent's mandate rules. |
| Scope of a Clearance (all-or-nothing, or a recorded intake scope) | screening Q2 | B11. |
| May the requesting client also be the screener | screening Q3 | |
| Re-request after a conflict or a lapse | screening Q4 | |
| What happens to a held request when the gate opens | screening Q5 | Related to runtime Q6 (a held request after hand-back), a different trigger. |
| Notifications to the screener side and the client | screening Q6 | Email is `not_built` in the capability report (`operations` Requirement 9.5). |
| Shape of the consultation request (tables, message or task) | screening Q7 | |
| Who may decide a consultation | screening Q8 | |
| Where the final package lands (console, email, calendar offer) | screening Q9 | The calendar part is deferred group 11.4. |
| Manual export format and who exports | screening Q11 | Old task 8.6. |
| Sharing files and excerpts in P0 | screening Q13 | `private-documents` Requirement 28. |
| Facts stored at the recipient before the gate | screening Q14 | |
Two screening questions are merged into rows above and not repeated here: Q10 (direct client chat) is in theme 5, and Q12 (screening read audit and retention) is in theme 4.
Every question in the thirteen feature specs appears in one row above (screening Q10 and Q12 appear only in the rows they merge into). Counts: identity 9, matters 13, personal 11, consent 11, durable 13, budgets 11, research 15, documents 14, builder 12, runtime 19, presence 16, operations 15, screening 14 (173 in all; operations Q14 was decided on 2026-11-12 and presence Q10 on 2026-11-14, and both stay in the index as decided rows, so 171 are open). The roadmap adds RM1 to RM6.
