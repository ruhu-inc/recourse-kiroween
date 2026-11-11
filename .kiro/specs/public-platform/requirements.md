# Requirements Document

## Introduction

This document specifies the requirements for the Recourse — a multi-agent legal network that connects people seeking legal help with verified professional lawyers through persistent, memory-enabled AI agents. The platform supports authenticated peer-to-peer agent coordination, long-term memory with user-controlled fact provenance, and durable task execution that survives session and worker restarts. Professional agents are independently owned, scoped to approved services, and governed by explicit mandates so that no automated action exceeds the authority a user has granted. These requirements cover public entry and coverage, private inquiry management, evidence-backed legal explanation, professional discovery, sharing and consent, operations, and the agent network runtime contracts needed for a production-ready public pilot. Requirements 29–38 add a third agent type after P0: legal agents that belong to each lawyer or firm, are supplied and run by the platform, and do legal work for that firm's professional agent, which represents the firm, coordinates and communicates. They are design requirements for milestones M8–M10; no legal agent is built or enabled, and R01–R28 remain the P0 requirements unchanged.

## Glossary

- **Agent**: An AI-powered software entity that acts on behalf of a principal, maintains stable identity across sessions, and operates within an approved mandate.
- **Personal Agent**: An agent owned and directed by an individual user, responsible for managing that user's matters, memory, and peer communications.
- **Professional Agent**: An agent owned and configured by a verified professional (e.g. a lawyer), scoped to that professional's approved services and intake rules. It represents the lawyer or firm: it is the only agent that engages users, the firm's own people and other agents on the firm's behalf. It gets legal work done by a worker — in P0 the built-in legal worker, from M8 the firm's legal agents — and serves the result through the existing gates.
- **Legal Agent**: An AI work agent of type `legal` that belongs to one lawyer or firm and runs a capability version supplied and run by the platform. It carries out a catalogue task for its firm's professional agent under a work order. It has no client-facing channel, remembers only its own firm's matter work and approved practice knowledge, and has no authority beyond what the professional agent already holds for that matter.
- **Built-in Legal Worker**: The document 10 research, assessment and document pipeline when it does a P0 professional agent's substantive work. It is the same worker role a legal agent fills from M8; describing it this way changes no P0 criterion.
- **Capability Version**: The platform-supplied model, prompts, validators, retrieval, extraction and orchestration that a legal agent runs. Evaluation evidence is bound to it, once for all firms.
- **Matter**: A discrete legal problem or case belonging to a user, comprising facts, documents, inquiries, and related correspondence.
- **Mandate**: An explicit, user-approved authorisation that defines the recipients, purpose, permitted facts, allowed actions, and budget (time, cost, hops) for an agent or task.
- **Principal**: The authenticated human or organisation on whose behalf an agent acts and whose identity is bound to every durable record and peer exchange.
- **Durable Task**: A long-running unit of work whose goal, plan, checkpoint, pending messages, and wake rules are persisted so that execution can resume correctly after interruption without duplicating outward actions.
- **Delegation Policy**: An immutable owner-approved version defining professional goals, action modes, evidence, tools, disclosure scope, reviewers and operational limits; it does not replace client consent.
- **Agent Builder**: A private dialogue that converts a professional's confirmed requirements into a structured agent configuration, policy and workflow for simulation and explicit publication.
- **Legal Work Order**: A typed, versioned request from a professional agent to a legal agent stating task type, instruction, input scope, authority references, output contract, deadline and budget. It creates one child durable task owned by the firm's principal.
- **Work Product**: The versioned, AI-attributed output of a legal agent. It is private to the firm and reaches a client only as a derived response that passes every existing release gate.

## Requirements

### Requirement 1: Public entry and coverage

**User Story:** As a person seeking help, I want to know what the service supports before sharing sensitive details.

#### Acceptance Criteria

1. WHEN a visitor opens the app, THE SYSTEM SHALL provide guidance, lawyer discovery and professional onboarding entry paths.
2. WHEN a jurisdiction or topic is unsupported, THE SYSTEM SHALL state the coverage gap and offer preparation or discovery without inventing a legal answer.
3. THE SYSTEM SHALL store conversation language independently from jurisdiction and source language.

### Requirement 2: Private inquiry and facts

**User Story:** As a user, I want a correctable, private record of my problem.

#### Acceptance Criteria

1. WHEN a signed-in user creates an inquiry, THE SYSTEM SHALL bind it to that authenticated owner.
2. WHEN a fact is corrected, THE SYSTEM SHALL preserve provenance and increment the record revision.
3. WHEN jurisdiction changes, THE SYSTEM SHALL invalidate derived applicability and retrieve again before generating legal guidance.
4. THE SYSTEM SHALL reject unauthorised object access regardless of submitted object identifiers.

### Requirement 3: Evidence-backed explanation

**User Story:** As a user, I want to inspect the source supporting each important legal claim.

#### Acceptance Criteria

1. WHEN generating a legal claim, THE SYSTEM SHALL attach a valid permitted passage and source version or omit that claim.
2. WHEN a citation is selected, THE SYSTEM SHALL show the original passage and canonical metadata.
3. WHEN status or historical applicability is unknown, THE SYSTEM SHALL disclose the uncertainty.
4. THE SYSTEM SHALL not use a sign-in test corpus or model memory as verified legal authority.

### Requirement 4: Professional profiles and discovery

**User Story:** As a user, I want suitable professional options and understandable matching reasons.

#### Acceptance Criteria

1. THE SYSTEM SHALL filter published profiles by supported jurisdiction, practice area and language.
2. THE SYSTEM SHALL display verification state and distinguish unknown availability or fees.
3. WHEN no profile matches, THE SYSTEM SHALL show no match rather than manufacture a recommendation.
4. WHEN verification expires or is revoked, THE SYSTEM SHALL remove the verified state and pause new public agent intake pending review.

### Requirement 5: Lawyer-owned assistant

**User Story:** As a lawyer, I want an assistant governed by my approved services and intake questions.

#### Acceptance Criteria

1. THE SYSTEM SHALL version scope, FAQs, fields, tools, delegation policy and escalation rules, and support their creation and revision through dialogue.
2. WHEN a professional previews a configuration, THE SYSTEM SHALL prevent real external actions.
3. WHEN an agent starts, THE SYSTEM SHALL identify the AI and its professional owner.
4. WHEN asked to exceed approved scope, THE SYSTEM SHALL decline or escalate.
5. THE SYSTEM SHALL not infer professional engagement from an AI conversation.

### Requirement 6: Sharing and requests

**User Story:** As a user, I want control over who receives my information.

#### Acceptance Criteria

1. BEFORE delivery, THE SYSTEM SHALL show the recipient and exact package for approval.
2. WHEN recipient or package changes, THE SYSTEM SHALL require renewed approval.
3. WHEN delivery is retried, THE SYSTEM SHALL reuse the action identity and prevent duplicate requests.
4. WHEN delivery is pending, THE SYSTEM SHALL not label it accepted, booked or engaged.

### Requirement 7: Professional response and networking

**User Story:** As a professional, I want to manage consultation requests and peer connections on behalf of my clients.

#### Acceptance Criteria

1. THE SYSTEM SHALL allow the assigned professional to accept, decline or request information about a consultation request.
2. THE SYSTEM SHALL allow professional connection requests, acceptance, decline and blocking.
3. WHEN a connection is accepted, THE SYSTEM SHALL grant no access to private client records.
4. BEFORE a matter referral, THE SYSTEM SHALL obtain recipient-specific sharing authority.

### Requirement 8: Operations and release

**User Story:** As an operator, I want safety gates and operational controls so the platform can launch responsibly.

#### Acceptance Criteria

1. THE SYSTEM SHALL support profile reporting, agent suspension and accountable support access.
2. THE SYSTEM SHALL keep public legal sources separate from private inquiry indexes.
3. THE SYSTEM SHALL pass legal-source, privacy, consent and retry gates before public pilot.
4. THE SYSTEM SHALL isolate test fixtures and label planned integrations; the recorded application SHALL use real integrations and fail visibly when they are unavailable.

5. Implementation SHALL follow the explicit task prerequisites and milestone exits in implementation-plan.json / tasks.md, preserving all P0 requirements. Test-only success SHALL NOT imply live source access, professional verification or autonomous activation; the final recording SHALL use the real application after its required gates.
6. Selected deployment SHALL use dedicated authenticated Cloud Run worker Services in europe-west1 under D24/D30; task 1.4 verifies compatibility/access, and changes require a decision record.

### Requirement 9: Persistent personal legal agent

**User Story:** As a user, I want a personal agent that remembers my matters and continues working across sessions.

#### Acceptance Criteria

1. THE SYSTEM SHALL maintain stable agent identity independently from chat sessions, tasks and model providers.
2. THE SYSTEM SHALL support source-grounded research, explanation and advice within approved advisory scope.
3. WHEN a user returns in a new session, THE SYSTEM SHALL retrieve relevant authorised matter memory without importing unrelated private facts.
4. THE SYSTEM SHALL support direct conversation between users and professional agents as well as personal-agent-mediated conversation.

### Requirement 10: Authenticated agent network

**User Story:** As a developer, I want provable multi-agent coordination so that peer exchanges are authenticated and authority-bounded.

#### Acceptance Criteria

1. THE SYSTEM SHALL demonstrate one personal agent exchanging messages with two independently owned professional agents, where independently owned means each professional agent has a distinct principal ID, separate memory partition, separate inbox and separate credential — not two role prompts over a shared context.
2. EVERY peer exchange SHALL bind authenticated sender, recipient, purpose, thread, task, message ID and current mandate.
3. WHEN a professional response is returned, THE SYSTEM SHALL identify its owner, sources, advisory scope and human-review status.
4. WHEN an inbound message is duplicated or forged, THE SYSTEM SHALL deduplicate or reject it without expanding authority.
5. WHEN delegation would exceed allowed recipient scope, hop depth or message budget, THE SYSTEM SHALL stop and explain the limit.

### Requirement 11: Long term memory

**User Story:** As a user, I want my agent to remember facts accurately across time while giving me full visibility and control.

#### Acceptance Criteria

1. EACH durable memory item SHALL have principal, matter where applicable, provenance, sensitivity, origin, confirmation state, revision and retention state.
2. WHEN a fact is extracted or inferred without explicit user confirmation, THE SYSTEM SHALL store it in a candidate state and SHALL NOT treat it as confirmed until the user or an authorised policy approves it.
3. WHEN a user corrects a fact, THE SYSTEM SHALL supersede the old revision and invalidate affected drafts, summaries and pending approvals.
4. WHEN a memory is forgotten, THE SYSTEM SHALL exclude it and its derived retrieval artifacts and prevent an old checkpoint restoring it, subject to disclosed retention obligations.
5. THE SYSTEM SHALL distinguish user assertions, peer claims, legal sources and professional-reviewed decisions.
6. THE SYSTEM SHALL allow users to inspect and control remembered facts and preferences.

### Requirement 12: Long running tasks

**User Story:** As a user, I want tasks to survive interruptions and resume correctly without duplicating actions.

#### Acceptance Criteria

1. THE SYSTEM SHALL persist task goal, plan, checkpoint, pending messages, action receipts, wake rules, mandate and budgets.
2. WHEN waiting for a user, peer, lawyer or timer, THE SYSTEM SHALL persist state without continuous model generation.
3. WHEN the browser closes or a worker restarts, THE SYSTEM SHALL resume from durable state without duplicate outward action.
4. BEFORE every wake and dispatch, THE SYSTEM SHALL recheck permissions, source freshness, relevant memory revisions, cancellation and budget.
5. WHEN a budget is exhausted (message count, cost or hop depth), THE SYSTEM SHALL move the task to a terminal or waiting-for-user state, record the reason and stop further dispatch without requiring manual cancellation.
6. WHEN a task is paused, cancelled or expired, THE SYSTEM SHALL suppress unauthorised future dispatch, including from late events and stale workers.

### Requirement 13: Mandates and bounded autonomy

**User Story:** As a user, I want to approve what my agent does before it acts, and prevent it from acquiring new authority on its own.

#### Acceptance Criteria

1. THE SYSTEM SHALL present a plain-language plan with named recipients, purpose, permitted facts, excluded fields, allowed actions, lifetime and cost limits.
2. WHEN a peer clarification falls inside an active mandate, THE SYSTEM MAY answer without another per-message approval.
3. WHEN a request requires new sensitive information or authority, THE SYSTEM SHALL wait for specific user approval.
4. THE SYSTEM SHALL prevent self-renewal of expired authority and delegation that enlarges permissions.

### Requirement 14: Human review and takeover

**User Story:** As a lawyer, I want to review and take over agent-drafted responses so that my professional judgement governs client communication.

#### Acceptance Criteria

1. WHEN a lawyer reviews a response, THE SYSTEM SHALL bind the review to exact content, sources, recipient and version.
2. WHEN a lawyer takes over, THE SYSTEM SHALL pause competing substantive agent replies.
3. WHEN reviewed text is edited, THE SYSTEM SHALL invalidate its prior review.
4. WHEN control returns to the agent, THE SYSTEM SHALL preserve the attributed human exchange and revalidate pending work.

### Requirement 15: Real application recording and hackathon integrity

**User Story:** As a hackathon evaluator, I want a recording of the actual working application so that the demonstrated workflows and integrations are real, while sample matters remain private and clearly identified.

#### Acceptance Criteria

1. THE SYSTEM SHALL implement one real application; the submission recording SHALL use its deployed UI, backend, authentication, database, worker/queue, model calls, document pipeline and authenticated Open Alvary integration. A separate demo implementation, canned responses, mock integrations, hardcoded workflow outcomes or recording-only bypasses SHALL NOT satisfy acceptance. Sample client matters MAY be fictional, but their outputs and state transitions SHALL be produced by the real application. A separate demo deployment/account SHALL NOT be required. Sample matters SHALL be labelled and isolated from unrelated real-user data through enforced tenant/matter permissions across database, storage, search, model context, exports and logs; labels alone are insufficient.
2. Published professional agents shown in the recording SHALL belong to consenting, verified professionals and follow ordinary builder publication, screening, delegation and approval rules. Fictional client personas SHALL NOT imply fictional professional verification. External actions SHALL use actual authorised recipients and receipts; an unavailable integration SHALL be reported as blocked, not silently simulated.
3. THE SYSTEM SHALL expose the `.kiro` directory at the repository root and SHALL NOT add it to `.gitignore`.
4. An OSI-approved open-source licence file SHALL be present at the repository root.
5. Kiro usage SHALL be recorded honestly; planning documents prepared outside Kiro are not evidence of Kiro-driven development.
6. The final recording SHALL follow live integration checks (1.3, 5.17, 10.11), full evaluation and category activation (10.15) for its required autonomous substantive-advice scenario. It SHALL NOT bypass approval/activation to obtain a demonstration. Record the deployed build/configuration, real request/task IDs and receipts with confidential details redacted.
7. Deterministic fixtures, test doubles and simulated clocks MAY be used in automated tests and explicitly action-free builder simulations; they SHALL NOT replace runtime functionality or appear as real execution in the final recording. The builder simulation itself SHALL be a working product feature.

### Requirement 16: Professional delegation and autonomous execution

**User Story:** As a lawyer or firm, I want my agent to complete eligible work independently and involve the right person only when authority or professional judgment requires it.

#### Acceptance Criteria

1. THE SYSTEM SHALL bind each professional task to an approved workflow and immutable delegation policy defining goals, completion criteria, action modes, tools, sources, disclosure limits, review routing, budgets and stop conditions.
2. THE SYSTEM SHALL enforce automatic, prepare-only, human-required and prohibited modes in application code, with unknown or contradictory authority failing closed.
3. BEFORE protected reads, model calls and dispatch, THE SYSTEM SHALL evaluate applicable platform rules, role/matter access, current professional delegation and client authority, and record the decision with its policy/rule and relevant revisions.
4. WHEN an explanation satisfies its approved response category and all source/fact checks, THE SYSTEM SHALL permit independent completion and label it automated under policy rather than personally reviewed.
5. WHEN a mandatory review condition applies, THE SYSTEM SHALL wait for an active assigned professional with the required permission and matter access; silence or timeout SHALL NOT approve an action.
6. THE SYSTEM SHALL reserve task and aggregate message/cost capacity atomically and prevent a concurrent task from spending the same allowance.
7. WHEN policy is restricted or revoked, THE SYSTEM SHALL block affected pending actions; publication of a broader policy or rollback SHALL NOT silently enlarge an existing task's original authority.
8. THE SYSTEM SHALL keep client consent, policy publication and exact-response review as distinct grants and reject substitution between their approval types.

Note (0.8.0): the work a professional agent completes under this requirement is carried out by a worker on the professional agent's behalf — in P0 the built-in legal worker of document 10, from M8 the firm's legal agents (R29–R36). This note describes the same behaviour and adds or changes no criterion.

### Requirement 17: Conversational professional-agent builder

**User Story:** As a lawyer or firm owner, I want to describe what I need, answer questions and refine examples so my agent is built through dialogue without code or prompt engineering.

#### Acceptance Criteria

1. THE SYSTEM SHALL begin with an open question about desired work, reuse confirmed profile data and ask focused follow-ups for missing scope, knowledge, independent actions, review triggers, reviewers and limits.
2. THE SYSTEM SHALL maintain a live plain-language draft with requirement provenance, unresolved choices and a structured configuration/policy/workflow; extracted wishes alone SHALL NOT grant authority.
3. WHEN an owner refines the agent through chat, THE SYSTEM SHALL show a behavioural diff and invalidate affected simulation/publication approvals.
4. THE SYSTEM SHALL simulate normal, exceptional and hostile client/peer conversations using isolated fixtures and stubbed side effects, without production client-memory writes or real delivery.
5. Publication SHALL require explicit authenticated approval of the tested hashes, completed verification, correct publication permissions and required professional sign-off. “Looks good” or “do everything” SHALL NOT implicitly publish or grant unrestricted tools.
6. THE SYSTEM SHALL support individual and firm ownership, separating draft editing, policy publication, response review and intake operations; firm membership alone SHALL NOT grant every permission or matter access.
7. THE SYSTEM SHALL use supported configuration components and tools only; builder text SHALL NOT execute arbitrary code, provision infrastructure or disable platform constraints.
8. Changes to a live agent SHALL create a new draft, preserve history and use revision checks so concurrent editors cannot approve a different version than the one reviewed.

### Requirement 18: Complete professional workflow and evidence

**User Story:** As a user and professional, I want one complete workflow that shows which work the agent handles and which decisions belong to a person.

#### Acceptance Criteria

1. THE SYSTEM SHALL implement document 09's enquiry-to-consultation workflow for both direct chat and personal-agent entry with appropriate client authority.
2. The demonstration SHALL include autonomous eligible explanations, a professional strategy-review gate, durable waiting, exact approved release, final client package approval, professional consultation decision and an accurate terminal status.
3. THE SYSTEM SHALL preserve independent principals, credentials, inboxes and memory for the two professional agents; one firm's response SHALL NOT be exposed to another without authority.
4. Correction, review rejection, absent reviewers, expiry, uncertain delivery, restart and cancellation SHALL produce the specified outcomes without implicit approval or duplicated delivery.
5. THE SYSTEM SHALL pass document 09's A01–A16 scenarios in addition to the existing legal and memory/runtime suites and keep development examples distinct from release evaluation cases.
6. THE SYSTEM SHALL report correctly completed autonomous workflows, failures/abandonment, planned reviews, missed/unnecessary escalations and costs against a predeclared eligible cohort and policy version.

### Requirement 19: Open Alvary evidence adapter

**User Story:** As a user, I want legal answers grounded in the actual permitted Open Alvary corpus with inspectable sources and current status.

#### Acceptance Criteria

1. THE SYSTEM SHALL implement document 10's authenticated server-side REST adapter for coverage, catalogue/text search, retrieval, anchors/versions, citations, relationships, currentness and changes, and SHALL verify the deployed contract before live activation.
2. THE SYSTEM SHALL preserve `oa-evidence-1` identities, ranges/hashes, rights, context, source status, applicability, coverage and degradation; metadata alone SHALL NOT become legal evidence.
3. THE SYSTEM SHALL explicitly map REST/MCP parameter names and limits and reject unsupported filters rather than silently dropping them.
4. BEFORE releasing a new legal assessment, including after review waits, THE SYSTEM SHALL check cited parts with date/jurisdiction/hash references and evaluate content identity, legal currentness, applicability and claim support separately.
5. WHEN evidence is changed, mismatched, unavailable or withdrawn, THE SYSTEM SHALL refetch/reassess or withhold dependent conclusions and invalidate affected reviews/actions.
6. THE SYSTEM SHALL send minimised legal queries without private document bytes or confidential identifiers, keep credentials server-side, and prevent query/narrative leakage through logs or shared caches.
7. THE SYSTEM SHALL distinguish no result, unsupported scope, degradation, access refusal and temporary failure, with bounded retries and no newly asserted current advice from unchecked offline caches.
8. THE SYSTEM SHALL follow source changes with durable cursors, rights-aware cache invalidation and protected historical status; synthetic/test corpora SHALL NOT supply real legal answers.

### Requirement 20: Private document and contract ingestion

**User Story:** As a user, I want to upload a document or contract and inspect advice against the exact clauses and legal sources supporting it.

#### Acceptance Criteria

1. THE SYSTEM SHALL support bounded private PDF, DOCX and PNG/JPEG uploads in P0, with owner/matter permissions, content validation, quarantine/scanning, isolated asynchronous extraction/OCR and explicit failure/partial states.
2. THE SYSTEM SHALL preserve immutable originals, extraction versions, source hashes and stable clause/page/paragraph/table anchors; invented page numbers or unmarked OCR uncertainty SHALL NOT be displayed as verified citations.
3. WHEN material text, dates, amounts, execution status, schedules or pages are missing/uncertain, THE SYSTEM SHALL request clarification or limit the affected findings rather than infer whole-document completeness.
4. THE SYSTEM SHALL distinguish extracted contract assertions from confirmed events and independently verify legal propositions stated inside user material.
5. Uploaded content SHALL NOT grant tools/permissions, trigger external fetching, execute code or enter the public legal index. Private retrieval SHALL enforce principal/matter/document-version scope before model access.
6. WHEN a document or extraction is replaced, corrected or deleted, THE SYSTEM SHALL invalidate affected facts, findings, summaries, reviews and pending actions and prevent stale-job resurrection under the retention policy.
7. Sharing files/excerpts with a professional or another agent SHALL require recipient-specific client authority; a citation or artifact ID SHALL NOT grant access to the original document.

### Requirement 21: Legal research, advisory assessments and release rules

**User Story:** As a user, I want a useful sourced legal assessment of my question or contract, with clear options and appropriate clarification or professional review.

#### Acceptance Criteria

1. THE SYSTEM SHALL follow document 10's workflow from scope/fact confirmation and private-document reading through issue planning, legal research, context/contrary-source checks, assessment, validation, release and dependency maintenance.
2. Research SHALL use explicit issue/source requirements, dates/jurisdiction, budgets and stop conditions; one high-ranking passage or a no-result query SHALL NOT establish complete coverage or absence of relevant law.
3. THE SYSTEM SHALL use the strict `legal-assessment-2` contract and link document observations to private anchors, legal rules to legal evidence, and applications to the supporting law and confirmed facts/document clauses.
4. THE SYSTEM SHALL support useful fact-specific assessments, practical options, proposed wording and structured opinion drafts within approved advisory categories; personal facts alone SHALL NOT force every response into professional review.
5. THE SYSTEM SHALL compute per-issue and overall answer, partial, ask-user, lawyer-review, evidence-gap, dependency-wait or blocked outcomes using document 10's ordered gates. Missing evidence cannot be approved away; partial findings cannot imply complete clearance.
6. WHEN a policy-required judgment, user-requested professional, material unresolved professional issue or exact lawyer-opinion attribution applies, THE SYSTEM SHALL wait for the authorised professional's response/review under existing consent and version controls.
7. WHEN decisive support fails validation, THE SYSTEM SHALL recompute dependent summaries, options and release state; review attribution SHALL remain distinct from automated policy-based analysis.
8. THE SYSTEM SHALL complete the contract-to-opinion demonstration and RDA01–RDA24, including material OCR ambiguity, missing annexes, contrary authority, source change after review, restart and private access attacks.

### Requirement 22: Fenced commits and dispatch

**User Story:** As a user or professional, I want cancellation, recovery and competing workers to preserve my authority and avoid duplicate actions.

#### Acceptance Criteria

1. Every application step SHALL use a single transaction for the guarded task update, authority decision, budget reservation, permitted memory writes and action/outbox intent. A failed lease/revision/authority/state guard SHALL roll back every mutation.
2. THE SYSTEM SHALL use stable step/action IDs and reject a reused identity with changed inputs or payload; retries SHALL reconcile committed results before replanning or spending.
3. Graph checkpoints SHALL be reconstructible projections of the committed application ledger; a separate saver connection SHALL NOT be assumed atomic with application writes.
4. Dispatch SHALL use its own conditional fenced claim and current authority/input/review/screening checks; uncertain provider delivery SHALL be reconciled under the original identity rather than blindly resent.
5. Revocation SHALL block not-started actions and accurately report/reconcile in-flight delivery. THE SYSTEM SHALL pass B01–B04, including stale update, projection crash and provider acceptance races.

### Requirement 23: Executable automatic advice admission

**User Story:** As a user or professional, I want useful independent advice only when the request and actual recommendation fit a tested approved scope.

#### Acceptance Criteria

1. THE SYSTEM SHALL implement document 11 section 2's AdvisoryCategoryVersion and services_contract_notice_options_v1 template; activation SHALL require a concrete jurisdiction/source set, authorised platform professional approval and passing category gates. Fixture placeholders SHALL NOT activate.
2. Platform category scope SHALL constrain personal and professional agents. Firm policies may narrow it; publication SHALL NOT widen platform categories or approve unsupported jurisdictions.
3. Required facts/views/issues/sources and exclusions SHALL use evidence-referenced pass/fail/unknown predicates. Automatic release requires all required predicates to pass; missing facts, absent evidence and ambiguous judgment SHALL produce the specified distinct outcomes.
4. THE SYSTEM SHALL validate both request and exact output boundaries independently of planner action labels. Mixed requests SHALL release only dependency-independent findings; unvalidated substantive content SHALL NOT stream.
5. THE SYSTEM SHALL persist AdviceAdmissionDecision and exact output/category/validator hashes; model/prompt/playbook changes SHALL trigger affected regression gates. B05–B08 SHALL pass.

### Requirement 24: Conflict screening before firm disclosure

**User Story:** As a user or professional, I want a firm to receive substantive confidential material only after appropriate screening and my specific consent.

#### Acceptance Criteria

1. THE SYSTEM SHALL implement document 11 section 3's recipient-specific screening states, party-package revisions, human decisions, field/role scope and expiry. No match, missing capability or silence SHALL NOT grant intake authority.
2. Minimal screening disclosure SHALL require named-recipient consent and restricted screener access. Substantive disclosure SHALL additionally require current authorised-to-proceed scope, separate package consent and matter permissions.
3. Early substantive text/uploads through direct professional or peer entry SHALL remain owner-scoped and excluded from firm models/indexes/routine staff until the gate passes. Personal private analysis and public service FAQs may continue independently.
4. Party/recipient/scope/reviewer-authority changes, expiry and revocation SHALL invalidate affected screening grants and pending access/delivery; neutral status SHALL NOT reveal other clients or conflict reasons.
5. Automatic screening matches SHALL only flag concerns; authorised humans decide intake scope. THE SYSTEM SHALL pass B09–B12 and SHALL NOT imply engagement from screening.

### Requirement 25: Selected contract readings and amendments

**User Story:** As a user or professional, I want advice about the contract reading I selected, with proposed and deleted text clearly distinguished.

#### Acceptance Criteria

1. THE SYSTEM SHALL detect supported tracked insertions/deletions/moves/comments and annotations, preserve alternatives and disclose unsupported features. Revision-bearing input SHALL NOT silently flatten into an operative contract.
2. THE SYSTEM SHALL persist DocumentReadingVersion with selected view, source/extraction/revision-map hashes, confirmation and alternatives; unresolved material revisions SHALL require a view choice, clean copy or bounded review.
3. Document facts/citations/assessments/reviews SHALL bind the reading hash; changing the view SHALL invalidate dependants even when the file hash is unchanged. Comments and deleted proposals SHALL be labelled accurately.
4. ContractSetVersion SHALL record selected agreements/amendments/schedules, execution assertions and precedence uncertainty. Newest upload SHALL NOT automatically control; disputed material acceptance/precedence requires clarification or professional judgment.
5. THE SYSTEM SHALL pass B13–B16. Deferral of tracked-change export SHALL NOT defer safe revision-input handling.

### Requirement 26: Builder requirement and simulation coverage

**User Story:** As a user or professional, I want confidence that the agent implements every instruction I confirmed during its creation.

#### Acceptance Criteria

1. Each confirmed BuilderRequirement SHALL map to explicit supported rules/category/workflow targets and RequirementAssertions with positive and negative/boundary scenarios, or publisher-approved equivalent assertions.
2. THE SYSTEM SHALL display requirement-to-rule-to-test coverage and block publication for unresolved, unmapped, unsupported or untested active requirements. Only explicit owner confirmation may narrow or withdraw a confirmed requirement; platform invariants cannot be withdrawn.
3. Simulation SHALL exercise production policy/release code with stubbed adapters and independent expected outcomes; presence of a requirement in a prompt SHALL NOT constitute implementation or test success.
4. Simulation results SHALL bind requirement/assertion/category/configuration/workflow/policy and model/prompt/validator/extraction versions. Changes SHALL stale affected results; absent dependency mapping requires the full mandatory suite.
5. THE SYSTEM SHALL pass B17–B20, including paraphrased owner restrictions, changed dependencies and attempted silent requirement removal.

### Requirement 27: Lawyer-added legal evidence

**User Story:** As a user or professional, I want a professional to support an assessment with verified authorities absent from Open Alvary without losing provenance or access controls.

#### Acceptance Criteria

1. LegalCitation SHALL be a discriminated Open Alvary/lawyer-added union under legal-assessment-2. Unverified user material/URLs SHALL remain candidates and SHALL NOT acquire corpus IDs or verified-law status.
2. Qualified authorised professionals SHALL explicitly verify source provenance, immutable text/anchors, authority, jurisdiction/relevant-date status, completeness, rights and expiry under document 11 section 6. Verification SHALL be a separate receipt from assessment approval.
3. Material reliance on lawyer-added evidence SHALL require exact professional review in P0; added evidence SHALL create a new assessment revision and invalidate previous approvals without widening autonomous categories.
4. Provider-specific release checks SHALL validate verification validity/access/revisions for added sources; expired/restricted/withdrawn evidence SHALL invalidate dependent serving/export. Open Alvary change-feed/currentness coverage SHALL NOT be fabricated.
5. Viewer/export SHALL distinguish source verification from exact-answer review and enforce recipient rights, matter isolation and permitted excerpts. THE SYSTEM SHALL pass B21–B24.

### Requirement 28: Omission-sensitive category release

**User Story:** As a user or professional, I want an assessment that identifies material problems, not merely correct citations for an incomplete answer.

#### Acceptance Criteria

1. Each initial category SHALL have at least 30 distinct, independently checked contract/matter fixtures with the section 7 distributions and reviewer-defined ExpectedIssueSets, severities, anchors, acceptable alternatives and required outcomes frozen before tuning.
2. The agent SHALL NOT choose the issue denominator. Generic disclaimers, clause headings or blanket escalation SHALL NOT count as correctly handling an issue.
3. Release SHALL require zero observed critical omissions, reversed meanings, unsupported consequential recommendations, missed mandatory reviews or unauthorised releases; at least 95% material issue recall and 95% remaining release-decision accuracy; at least 90% expected useful completion of fully supported automatic-eligible cases; and existing evidence/privacy/runtime gates.
4. Results SHALL be reported per category and issue family with all misses investigated; cross-category averages SHALL NOT hide failures. Changed behaviours SHALL rerun affected frozen gates.
5. A reviewed assisted pilot SHALL precede automatic substantive activation. A critical incident SHALL suspend the affected category until regression and authorised reactivation. THE SYSTEM SHALL pass B25–B28 without presenting small-set success as general reliability.
6. Development/tuning data, owner simulations and frozen release data SHALL be separately versioned with fixture-family isolation and exposure tracking. Release failures used for tuning SHALL remain regressions and SHALL NOT be presented as unseen validation; independent fresh holdouts are required for affected capabilities.

### Requirement 29: Legal agents as a distinct agent type

**User Story:** As a professional, I want legal agents of my own that carry out legal work for me, supplied by the platform, and clearly distinct from my representative agent and from a client's agent.

#### Acceptance Criteria

1. THE SYSTEM SHALL register each legal agent as an identity of type `legal` owned by one lawyer or firm principal and running a platform-supplied capability version, with a versioned card stating owner, supplier, task types, capability version and enabled scopes. The card SHALL NOT be a credential, an authority grant or a public discovery listing.
2. A legal agent SHALL identify itself as AI and as its owning firm's legal agent in every message, work product and console view, with its capability version and platform supply visible to the firm. Client-facing attribution SHALL name the firm. A legal agent SHALL NOT be presented as a lawyer, a human member of the firm or the platform giving legal advice.
3. A legal agent SHALL have no client-facing channel. It SHALL exchange messages only with its own firm's professional agent on a work order and SHALL NOT message clients, personal agents, other firms or external recipients.
4. A legal agent's memory SHALL belong to its owning principal: matter work memory readable only on the same matter of the same firm while the authority behind it holds, and practice knowledge only in owner-approved versions. No memory, work product or cached private content SHALL cross firms or carry one matter's client material into another, and platform operators SHALL have no default access.
5. THE SYSTEM SHALL make its firm's legal agents available to every verified, published professional agent for enabled task types without a separate onboarding step. In the first build THE SYSTEM SHALL accept only platform-supplied capabilities and SHALL refuse a firm-supplied or external one.
6. Personal, professional and legal agents SHALL remain distinct types. Adding legal agents SHALL NOT merge the principals, memory partitions, inboxes or credentials of independently owned professional agents (R10). Two firms' legal agents SHALL have separate identities, credentials, inboxes and memory even when they run the same capability version.

### Requirement 30: Legal work handoff

**User Story:** As a professional, I want my agent to hand a legal task to a legal agent and get progress, questions, results and failures back reliably.

#### Acceptance Criteria

1. WHEN a verified, published and unsuspended professional agent assigns work, THE SYSTEM SHALL create a versioned LegalWorkOrder with task type, instruction, matter, input scope, authority references, output contract, deadline, expiry and budget, and exactly one child durable task whose owner is the firm's principal and whose executor is the firm's legal agent. THE SYSTEM SHALL record a manifest of the exact versions and hashes used.
2. Work-order exchanges SHALL use authenticated typed messages (`work_order`, `work_order_update`, clarification, update, result, cancel, receipt, error) bound to sender, recipient, work order and revision, task, parent task and idempotency key. Duplicates SHALL create one task and one budget reservation; forged or mismatched senders SHALL be rejected.
3. Every legal-agent step SHALL commit through the guarded step ledger with lease fencing (R22). Waiting SHALL persist state without model generation, and restart SHALL resume without duplicate spend or duplicate results.
4. WHEN a legal agent needs information, it SHALL ask its firm's professional agent only. The professional agent SHALL answer from already authorised material, route the question to an authorised firm human, or ask the client under existing client authority. Clarification rounds SHALL be bounded.
5. A result SHALL return a versioned LegalWorkProduct with inputs used, evidence, validation results, limits, unresolved issues and usage. Partial and failed outcomes SHALL be explicit with structured reasons; budget or deadline exhaustion SHALL NOT trigger further spend.
6. Pause, cancellation and expiry of the parent task or work order SHALL propagate to the child task; late results SHALL be archived inert. A legal agent SHALL NOT assign work to another agent.
7. Instruction text, document content and message content SHALL NOT change the task type, inputs, tools, budget or authority. A narrowing `work_order_update` SHALL apply immediately; a widening one SHALL be evaluated as a new assignment.

### Requirement 31: Inherited authority and data access for legal agents

**User Story:** As a client or professional, I want a legal agent to work only inside the authority my professional's agent already holds for my matter.

#### Acceptance Criteria

1. A legal agent SHALL act only within the intersection of platform constraints, its enabled task-type scope, the instructing professional's current delegation policy, the instructing side's role/matter access, the client's authority, the current conflict-screening grant, the selected readings and the work order's input scope and limits. That authority SHALL be equal to or narrower than the professional agent's own.
2. A legal agent SHALL read only the matter's material that current authority allows within the work order's scope, including earlier valid work product on that matter and owner-approved practice knowledge. The work order SHALL NOT need to list every document. THE SYSTEM SHALL deny client material from other matters, other firms' material, personal-agent memory, unapproved practice knowledge and uploads still held owner-scoped before screening (R24).
3. BEFORE every protected read, model call and dispatch by a legal agent, THE SYSTEM SHALL evaluate current authority and persist the decision with the work-order revision.
4. WHEN client authority, screening, policy, verification, publication, a selected reading or a confirmed fact is revoked, narrowed, expired or changed, THE SYSTEM SHALL block not-started steps, reconcile in-flight steps and invalidate dependent work product. A broader policy published later SHALL NOT enlarge a running work order.
5. A legal agent SHALL NOT obtain consent, add recipients, fetch arbitrary URLs, send outside the platform, write confirmed facts or client memory, or publish firm knowledge. Facts it extracts SHALL be candidates. It MAY propose a practice-knowledge change, which SHALL take effect only as an owner-approved version. The only web access available to a legal agent SHALL be the governed web-research tool of R37 on an enabled work order.
6. Legal-source queries made for a work order SHALL be minimised under R19; private document bytes and confidential identifiers SHALL NOT be sent to corpus search.
7. THE SYSTEM SHALL tell the client once, on the professional's profile and in the sharing preview, that the named professional uses AI legal agents supplied by the platform within the same scope and purpose, SHALL NOT prompt the client per work order, and SHALL enforce a recorded restriction on such processing. A work order is work inside the recipient principal: it SHALL NOT be treated as a new recipient or as delegation, SHALL NOT consume a mandate's hop depth and SHALL NOT enlarge any grant.
8. Authorised firm members SHALL be able to inspect, correct and remove what the firm's legal agents hold for a matter. Withdrawal of client authority, deletion or correction SHALL make dependent matter work memory unreadable, and a stale checkpoint SHALL NOT restore it (R11). Remembered material SHALL NOT substitute for current authority on any read.

### Requirement 32: Work product and release

**User Story:** As a client, I want anything a legal agent produced to reach me only through the same reviews and checks as any other professional response.

#### Acceptance Criteria

1. Work product SHALL be private to the owning firm's authorised people. Receipt of a result SHALL NOT create or send a client message, and THE SYSTEM SHALL provide no route from a legal agent to a client.
2. Client-bound content derived from work product SHALL pass, unchanged, the policy action mode, reply scope, advisory-category admission (R23), citation and currentness validation (R19, R21), conflict screening (R24), exact-response review where required (R14), client package authority and fenced dispatch (R22). Calling a legal agent SHALL NOT bypass, satisfy or weaken any of these gates.
3. THE SYSTEM SHALL ignore any status a legal agent asserts about review, admission, support or release. Application validators SHALL decide on the exact client-bound output.
4. Automatic release of substantive content derived from legal-agent work SHALL require an active advisory category whose evaluation evidence covers the producing pipeline version: model, prompts, validators, retrieval, extraction and orchestration. Evidence SHALL be bound to that version and not to which agent ran it, so an unchanged covered version keeps its automatic release. Otherwise THE SYSTEM SHALL require exact human review.
5. Exact-response review (R14) SHALL be the only human approval needed to release content derived from work product, and THE SYSTEM SHALL present that reply together with its work product and evidence in one review. THE SYSTEM SHALL NOT require or offer a separate approval of a work product. Returning work for rework SHALL be feedback that creates a new work-order revision and SHALL NOT approve or release anything; internal use of work product SHALL need no approval.
6. Attribution SHALL state that content was prepared by the named professional's AI legal agent, alongside the existing automated, exact-reviewed or human-authored provenance, and SHALL NOT imply a review that did not occur. The capability version SHALL be recorded for the firm and for audit.
7. WHEN an input, source or authority dependency changes, THE SYSTEM SHALL invalidate the dependent work product and every draft, review and pending send derived from it.

### Requirement 33: Legal-work budgets and usage attribution

**User Story:** As a firm owner, I want legal-agent work to spend my approved allowance and to see exactly what each task cost.

#### Acceptance Criteria

1. BEFORE dispatching a work order, THE SYSTEM SHALL reserve its budget atomically from the instructing owner's task and aggregate allowances. WHEN either is insufficient, THE SYSTEM SHALL NOT send the work order.
2. THE SYSTEM SHALL attribute every model and tool call to the instructing owner, matter, parent task, work order, legal-agent capability version and task type, and show the owner that usage. Platform reporting SHALL be aggregate and SHALL NOT include client content.
3. Work-order messages SHALL count against the work order's own message limit and SHALL NOT consume the client's mandate message, cost or hop allowance.
4. WHEN a budget or deadline is exhausted, THE SYSTEM SHALL end the work as partial or expired with the reason recorded. A legal agent SHALL NOT extend its own budget or deadline; an increase SHALL require an authorised human or a policy rule evaluated as widening.
5. THE SYSTEM SHALL release unused reservation when a work order closes and SHALL prevent concurrent work orders from spending the same allowance.
6. THE SYSTEM SHALL enforce per-owner and per-capability concurrency limits and circuit breakers; a provider failure SHALL become a durable wait rather than uncontrolled retries.

### Requirement 34: Human direction and control of legal work

**User Story:** As a lawyer, I want to tell my agent what work I need, see what the legal agent is doing, and steer, stop and review it.

#### Acceptance Criteria

1. A firm member with matter access and the direct-legal-work permission SHALL be able to instruct the professional agent in conversation. WHERE policy requires, the professional agent SHALL present the exact proposed work order before assigning it.
2. THE SYSTEM SHALL show each work order's requester and rule, task type, matter, inputs and authority, stage, waiting reason, deadline, reserved and used budget, clarifications and results with evidence and limits.
3. Authorised humans SHALL be able to answer clarifications, steer, pause, resume, cancel, extend, return for rework and take over, all through the professional agent's conversation or the console. Each action SHALL revalidate current authority, inputs and budget.
4. The professional agent SHALL report assignment, clarification needs, delivery, failure and expiry in plain language, and SHALL distinguish delivered, reviewed and released.
5. WHEN an assignment is human-required, THE SYSTEM SHALL wait for an active authorised person; silence or timeout SHALL NOT approve it.
6. A firm owner SHALL be able to pause the firm's own legal agents, and a platform operator SHALL be able to suspend a capability version or task type for every firm. Either SHALL stop new admissions and pause in-flight work, and suspension SHALL NOT grant the operator access to content.

### Requirement 35: Professional agents as the firm's representatives

**User Story:** As a lawyer or firm, I want my agent to represent me, communicate and coordinate while my legal agents do the legal work, without ever having to migrate or reconfigure my existing agent.

#### Acceptance Criteria

1. THE SYSTEM SHALL let a professional agent, as the firm's representative, converse with its firm's people, clients, clients' personal agents and other agents, determine what work is needed, assign catalogue tasks to its firm's legal agents and serve the results under R32.
2. For task types a policy does not already imply, the delegation policy SHALL use `assign_legal_work` rules per task type, each with exactly one of the four action modes and explicit limits, defaulting to prohibited. The builder SHALL elicit them in the owner's terms — what the agent may get done without the professional and what the professional reviews — simulate them with a stubbed legal agent and require requirement-to-rule-to-test coverage (R26).
3. THE SYSTEM SHALL NOT require an owner migration step. A published policy's action rules SHALL imply assignment of the work needed to fulfil them within their limits, in P0 to the built-in legal worker and from M8 to the firm's legal agent. A change of capability version SHALL be handled as a model, prompt or validator change under R23 and R26 and SHALL NOT enlarge any task's or policy's authority.
4. FROM M8, substantive legal content in a client-bound output SHALL trace to a specific work-product revision or to human-authored text. THE SYSTEM SHALL hold untraceable substantive content; service information, intake, coordination, reporting and faithful presentation remain the professional agent's own.
5. In the first build THE SYSTEM SHALL refuse a work order from a personal agent. Personal-agent research and assessment under R09 and R21 SHALL remain unchanged.
6. Legal agents SHALL use the shared evidence adapter, private-document, reading, assessment and validation services and the `legal-assessment-2` contract. THE SYSTEM SHALL NOT introduce a second evidence or citation contract.
7. A peer research or review request received by a professional agent SHALL be fulfilled through its firm's legal agent and returned with the existing response semantics and attribution.

### Requirement 36: Legal-agent catalogue, evaluation and enablement

**User Story:** As an operator, I want each kind of legal-agent work to be defined, evaluated and explicitly enabled before any professional can rely on it.

#### Acceptance Criteria

1. THE SYSTEM SHALL maintain a versioned task-type catalogue. The first catalogue SHALL be legal research, document review, document summary, document comparison, drafting and citation check as defined in document 13, with tracked-change export as an output of drafting and comparison. Bulk review, open-web research, negotiation support and filing preparation SHALL be planned later phases under R37 and R38. A request that maps to no enabled type and scope SHALL be refused with a coverage gap.
2. Each task-type version SHALL declare required inputs, tools and sources, output schema, validators, limits and its evaluation suite. Model, prompt, validator or pipeline changes SHALL rerun the affected gates.
3. Enablement SHALL require passing LA01–LA24, the additional LA25–LA36 scenarios for the capability being enabled, an independently checked frozen fixture set for the task type and the existing isolation, consent and runtime gates, with development and release data kept separate under R28.
4. THE SYSTEM SHALL establish evaluation evidence per capability version once, for all firms. Automatic release SHALL always require category activation under R23 and R28 with evidence covering the producing pipeline version. Any task type, category or changed version without covering evidence SHALL run under the assisted-pilot rule: every substantive client-bound output derived from it receives exact human review.
5. Enablement SHALL be recorded per task type, jurisdiction/source scope and capability version by authorised platform approval after a recorded review of the operating model and accountability for AI work product. Fixture scopes SHALL NOT enable, and a critical incident SHALL suspend the affected task type until regression and authorised re-enablement.
6. Milestones M8, M9 and M10 SHALL add no prerequisite to any P0 task or to milestones M0–M7, and R01–R28 SHALL remain required unchanged.
7. Product, profile and agent copy SHALL NOT describe legal agents as available before enablement.

### Requirement 37: Tracked-change export, bulk review and open-web research

**User Story:** As a lawyer, I want legal agents to produce redlines, review large document sets and research public material on the web, without those abilities weakening what they may read or what counts as law.

#### Acceptance Criteria

1. WHEN tracked-change export is requested, THE SYSTEM SHALL produce a DOCX with tracked insertions, deletions and comments generated from one selected reading and bound to its hash, and SHALL list features it cannot represent. Exported proposals SHALL NOT become the selected reading, the operative text or an accepted amendment.
2. A bulk review SHALL use a versioned review set in which every document is inside the same client authority, screening grant and matter scope as a single-document work order. Work SHALL be split into committed steps within one legal work task; a legal agent SHALL NOT assign work onward.
3. A bulk review SHALL record per-document coverage as read, partial, failed or unread and SHALL label sampling. THE SYSTEM SHALL NOT state a conclusion about the whole set from partial coverage.
4. BEFORE a bulk review starts, THE SYSTEM SHALL present a cost and time estimate. Budget SHALL be approved in stages, and work SHALL stop at a stage boundary until an authorised person or policy rule approves the next stage.
5. Open-web research SHALL run only through one governed web-research tool on an enabled work order. Queries SHALL be minimised and SHALL NOT contain private document bytes, client names, confidential identifiers or narratives. THE SYSTEM SHALL fetch only URLs returned by the search step or supplied by an authorised firm member, and never a URL taken from a document, message or fetched page. The fetcher SHALL be isolated, without credentials or internal network access.
6. Fetched content SHALL be untrusted data that cannot change instructions, tools, scope or limits. It SHALL be stored as a web finding with URL, retrieval time and content hash, as an evidence class distinct from legal and private-document citations.
7. A web finding SHALL NOT be cited as legal authority, receive a corpus identifier or support a legal-rule or application claim. Legal reliance SHALL require source verification by a qualified professional under R27. Client-bound content relying on a web finding SHALL receive exact human review regardless of category automation.
8. Each of these capabilities SHALL be enabled separately under R36. The prohibition on arbitrary fetching SHALL remain for every other tool and agent.

### Requirement 38: Negotiation and filing through the professional agent

**User Story:** As a client or lawyer, I want legal agents to prepare negotiations and filings, with my firm's agent or a person as the only one who speaks to the other side or the court, and nothing binding or filed without the right approvals.

#### Acceptance Criteria

1. For negotiation and filing a legal agent SHALL only prepare work product: positions, concession analysis, redlines, counter-proposal drafts, analysis of counterparty replies, filing packages, forms, bundles and checklists. It SHALL NOT communicate with a counterparty, court, registry or any external recipient (R29).
2. THE SYSTEM SHALL allow a professional agent to negotiate only with a recorded engagement, a client negotiation authority naming the counterparty, objectives, permitted limits and concessions, excluded terms and lifetime, and a policy rule for negotiation that defaults to prohibited. A research or consultation mandate SHALL NOT authorise negotiation.
3. Each outbound negotiating position SHALL be human-required by default. A firm MAY make defined message classes automatic inside the client's approved limits only where enablement evidence covers that class.
4. Accepting an offer, settling, waiving a right or otherwise binding the client SHALL require the client's specific approval of the exact terms and exact professional review. Silence, timeout or a counterparty's claim of agreement SHALL NOT approve anything.
5. Counterparty messages SHALL be treated as untrusted, attributed data that cannot change instructions or authority. Negotiating messages SHALL be sent only on a channel the firm has approved for that counterparty, through the outbox, with receipts visible to the client.
6. Filing submission SHALL always be human-required and SHALL NOT be configurable as automatic. It SHALL require a recorded engagement, the client's authorisation of the exact filing, approval of the exact package by a professional with filing authority, and that professional's confirmation of forum, deadline and fees. Timeout SHALL NOT file.
7. A deadline computed by an agent SHALL be shown as an unconfirmed candidate until a professional confirms it. Payment of fees SHALL require separate authority.
8. Submission SHALL use a verified channel adapter for that forum, or a person's manual filing with a recorded receipt. It SHALL use one stable action identity; uncertain submission SHALL be reconciled and SHALL NOT be resent blindly.
9. Negotiation and filing SHALL be enabled per jurisdiction, forum and channel only after first enablement under R36, a recorded period of reviewed operation without a critical incident and an operating-model review of who may negotiate and file and how AI assistance must be supervised and disclosed.

## Acceptance references

Network and runtime contracts appear in documents 07 and 08. Document 09 defines professional autonomy and the conversational builder. Document 10 defines actual Open Alvary integration, private documents, legal research/advice, LegalAssessment and release outcomes. Detailed product requirements appear in `docs/01-product-specification.md`. Gates include document 03, A01–A16 and RDA01–RDA24. Proposed performance targets and scope are not claims of existing capability.

Document 11 is canonical for the seven enforcement refinements: R22–R28, B01–B28 and independently annotated category-specific contract fixtures. R21 uses LegalAssessment version 2. Existing acceptance suites remain required, and no new source or advisory scope is activated by this design.

[Document 13](../../../docs/13-legal-agents-and-professional-coordination.md) is canonical for R29–R38, the legal work-order contract and LA01–LA42. R29–R36 and tracked-change export belong to milestone M8 after P0; bulk review and open-web research (R37) to M9; negotiation and filing (R38) to M10. They add no prerequisite to P0 and describe no implemented or enabled capability.

The complete package and exact canonical paths are listed in [KIRO_START_HERE.md](../../../KIRO_START_HERE.md). Professional autonomy uses [document 09](../../../docs/09-professional-autonomy-and-agent-builder.md); research/advice uses [document 10](../../../docs/10-legal-research-advice-and-documents.md); enforcement uses [document 11](../../../docs/11-build-readiness-and-enforcement.md). A missing file in a partial copy is a handoff defect, not authority to remove R16–R28.
