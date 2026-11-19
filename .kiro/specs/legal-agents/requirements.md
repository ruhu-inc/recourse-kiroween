# Requirements Document
## Introduction
This feature covers legal agents: AI workers that belong to a lawyer or a firm and carry out one kind of legal work each. A firm's professional agent decides what work a matter needs, hands each piece to the legal agent for that kind of work, passes it the context by reference, and receives a private work product back. The professional agent, not the legal agent, speaks to the client.

Nothing in this spec is built or enabled. It is drafted from document 13 (`docs/13-legal-agents-and-professional-coordination.md`), the old requirements R29 to R38, and decisions D42 to D49 and D51. Requirements 1 to 10 carry old R29 to R38 one for one, with the same criterion numbers, so the roadmap trace maps directly. Requirements 11 to 14 add the owner's direction of 2026-11-14 (D51): one legal agent per kind of work, context passed by reference, coordinated chains of work orders, and estimates that a quote can be built from.

The feature has six parts:
1. **Identity.** A legal agent is a third agent type, `legal`, owned by one lawyer or firm, running a capability version the platform supplies. A firm has one legal agent for each kind of work.
2. **Handoff.** A professional agent assigns work with a typed, versioned work order. The work runs as one child task on the durable runtime and returns a versioned work product.
3. **Authority.** A legal agent works only inside the authority its professional agent already holds for that matter, narrowed by the work order. Being called grants nothing.
4. **Release.** Work product is private to the firm. Anything a client receives passes every existing gate, and a lawyer approves the exact reply once.
5. **Control.** Firm members direct, inspect, steer and stop legal work. Budgets are reserved before work starts.
6. **Catalogue and enablement.** Each kind of work is a versioned task type that is evaluated and explicitly enabled per scope before anyone may rely on it.

The users are:
- The **professional**: a lawyer, or a member of a firm, who owns the agents and supervises their work.
- The **professional agent**: the firm's representative, which assigns work and serves results.
- The **operator**: a platform operator who records enablement and can suspend a capability.
- The **client**, who never meets a legal agent and is told once that the firm uses them.

This feature hands off to other specs. It references them and does not specify them:
- `durable-runtime`: tasks, the guarded step ledger, leases, fencing, pause, cancel, expiry and the outbox dispatcher.
- `professional-agent-runtime`: the release gate, reply scope, exact-response review, conversation control and the held-assessment review.
- `professional-agent-builder`: delegation policies, action modes, simulation and requirement coverage.
- `legal-research`: the research and assessment pipeline, `legal-assessment-2`, citation and currentness validation, advisory categories, admission and lawyer-added sources.
- `private-documents`: documents, readings, contract sets and anchors.
- `screening-and-consultation`: conflict screening, Substantive consent and the Gate on the exact attempted access.
- `consent-and-agent-network`: mandates, typed messages, the sharing preview and the client's authority.
- `matters-and-memory`: confirmed facts, candidates and the client's memory.
- `usage-budgets`: model-call admission, reservation, allowances and accounting.
- `identity-and-organisations` and `professional-presence`: principals, permissions, verification, publication, pause and suspension.
- `operations`: the operator action record, retention classes, in-app notifications and the capability report.
- `billing`: quotes and invoices. This feature supplies estimates only.
- `roadmap`: milestones M8 to M10, the LA scenario runs and the enablement gates.

Requirements describe the behaviour the platform must have. `design.md`, section "Current state and gaps", records that none of it exists yet.
## Glossary
- **Recourse_Platform**: The Recourse backend API, its workers and the client web app, taken together as one system.
- **Legal agent**: An agent identity of type `legal`, owned by one lawyer or firm principal, that carries out one kind of legal work for that firm's professional agent.
- **Kind of work**: A task type in the catalogue, for example legal research or document review.
- **Task type version**: A versioned entry in the catalogue that declares inputs, tools, output schema, validators, limits and an evaluation suite.
- **Capability version**: The platform-supplied set of model, prompts, validators, retrieval, extraction and orchestration that a legal agent runs. One version serves every firm's instances.
- **Work order**: A `LegalWorkOrder`: the typed, versioned request from a professional agent to one of its firm's legal agents.
- **Input scope**: The part of a matter's authorised material a work order may use, given as references and never as copied text.
- **Manifest**: The recorded list of the exact versions and hashes a work order used.
- **Work product**: A `LegalWorkProduct`: the versioned, private result of a work order.
- **Work plan**: An ordered set of work orders for one matter, with the dependencies between them.
- **Matter work memory**: What a firm's legal agents hold about one matter of that firm.
- **Practice knowledge**: Owner-approved playbooks and house style that apply across a firm's matters.
- **Enablement**: The recorded approval that lets one task type run for one jurisdiction and source scope on one capability version.
- **Coverage gap**: The refusal returned when a request maps to no enabled task type and scope.
- **Web finding**: Content fetched by the governed web-research tool, stored as untrusted evidence that is never legal authority.
## Requirements
### Requirement 1: Legal agents as a distinct agent type
**User Story:** As a professional, I want legal agents of my own that carry out legal work for me, supplied by the platform, and clearly distinct from my representative agent and from a client's agent.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL register each legal agent as an identity of type `legal` owned by one lawyer or firm principal and running a platform-supplied capability version, with a versioned card stating owner, supplier, task types, capability version and enabled scopes. The card SHALL NOT be a credential, an authority grant or a public discovery listing.
2. THE Recourse_Platform SHALL identify a legal agent as AI and as its owning firm's legal agent in every message, work product and console view, with its capability version and platform supply visible to the firm. Client-facing attribution SHALL name the firm. THE Recourse_Platform SHALL NOT present a legal agent as a lawyer, a human member of the firm or the platform giving legal advice.
3. THE Recourse_Platform SHALL give a legal agent no client-facing channel. A legal agent SHALL exchange messages only with its own firm's professional agent on a work order and SHALL NOT message clients, personal agents, other firms or external recipients.
4. THE Recourse_Platform SHALL treat a legal agent's memory as belonging to its owning principal: matter work memory readable only on the same matter of the same firm while the authority behind it holds, and practice knowledge only in owner-approved versions. No memory, work product or cached private content SHALL cross firms or carry one matter's client material into another, and platform operators SHALL have no default access.
5. THE Recourse_Platform SHALL make a firm's legal agents available to that firm's verified, published professional agent for enabled task types without a separate onboarding step. In the first build THE Recourse_Platform SHALL accept only platform-supplied capabilities and SHALL refuse a firm-supplied or external one.
6. THE Recourse_Platform SHALL keep personal, professional and legal agents as distinct types. Adding legal agents SHALL NOT merge the principals, memory partitions, inboxes or credentials of independently owned professional agents. Two firms' legal agents SHALL have separate identities, credentials, inboxes and memory even when they run the same capability version.

_Traces to old spec: R29.1 to R29.6; old task 12.1; D42, D47_
### Requirement 2: Legal work handoff
**User Story:** As a professional, I want my agent to hand a legal task to a legal agent and get progress, questions, results and failures back reliably.
#### Acceptance Criteria
1. WHEN a verified, published and unsuspended professional agent assigns work, THE Recourse_Platform SHALL create a versioned work order with task type, instruction, matter, input scope, authority references, output contract, deadline, expiry and budget, and exactly one child durable task whose owner is the firm's principal and whose executor is the firm's legal agent. THE Recourse_Platform SHALL record a manifest of the exact versions and hashes used.
2. THE Recourse_Platform SHALL carry work-order exchanges as authenticated typed messages (`work_order`, `work_order_update`, clarification, update, result, cancel, receipt, error) bound to sender, recipient, work order and revision, task, parent task and idempotency key. A duplicate SHALL create one task and one budget reservation, and a forged or mismatched sender SHALL be rejected.
3. THE Recourse_Platform SHALL commit every legal-agent step through the guarded step ledger with lease fencing (`durable-runtime`). Waiting SHALL persist state without model generation, and a restart SHALL resume without duplicate spend or duplicate results.
4. WHEN a legal agent needs information, THE Recourse_Platform SHALL let it ask its firm's professional agent only. The professional agent SHALL answer from already authorised material, route the question to an authorised firm human, or ask the client under existing client authority. Clarification rounds SHALL be bounded by the work order.
5. WHEN a work order ends, THE Recourse_Platform SHALL return a versioned work product with inputs used, evidence, validation results, limits, unresolved issues and usage. Partial and failed outcomes SHALL be explicit with structured reasons, and budget or deadline exhaustion SHALL NOT trigger further spend.
6. WHEN the parent task or the work order is paused, cancelled or expires, THE Recourse_Platform SHALL propagate that to the child task and SHALL archive a late result inert. A legal agent SHALL NOT assign work to another agent.
7. THE Recourse_Platform SHALL NOT let instruction text, document content or message content change the task type, inputs, tools, budget or authority. A narrowing `work_order_update` SHALL apply immediately, and a widening one SHALL be evaluated as a new assignment.

_Traces to old spec: R30.1 to R30.7; old tasks 12.2 and 12.4; D45, D48_
### Requirement 3: Inherited authority and data access
**User Story:** As a client or professional, I want a legal agent to work only inside the authority my professional's agent already holds for my matter.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL let a legal agent act only within the intersection of platform constraints, its enabled task-type scope, the instructing professional's current delegation policy, the instructing side's role and matter access, the client's authority, the current conflict-screening grant and exact Substantive consent, the selected readings and the work order's input scope and limits. That authority SHALL be equal to or narrower than the professional agent's own.
2. THE Recourse_Platform SHALL let a legal agent read only the matter's material that current authority allows within the work order's scope, including earlier valid work product on that matter and owner-approved practice knowledge. The work order SHALL NOT need to list every document. THE Recourse_Platform SHALL deny client material from other matters, other firms' material, personal-agent memory, unapproved practice knowledge and uploads still held owner-scoped before screening.
3. BEFORE every protected read, model call and dispatch by a legal agent, THE Recourse_Platform SHALL evaluate current authority, including the Gate of `screening-and-consultation` on the exact attempted access, and SHALL persist the decision with the work-order revision.
4. WHEN client authority, screening, policy, verification, publication, a selected reading or a confirmed fact is revoked, narrowed, expired or changed, THE Recourse_Platform SHALL block not-started steps, reconcile in-flight steps and invalidate dependent work product. A broader policy published later SHALL NOT enlarge a running work order.
5. THE Recourse_Platform SHALL NOT let a legal agent obtain consent, add recipients, fetch arbitrary URLs, send outside the platform, write confirmed facts or client memory, or publish firm knowledge. Facts it extracts SHALL be candidates. It MAY propose a practice-knowledge change, which SHALL take effect only as an owner-approved version. The only web access available to a legal agent SHALL be the governed web-research tool of Requirement 9 on an enabled work order.
6. THE Recourse_Platform SHALL minimise legal-source queries made for a work order as `legal-research` requires, and SHALL NOT send private document bytes or confidential identifiers to corpus search.
7. THE Recourse_Platform SHALL tell the client once, on the professional's profile and in the sharing preview, that the named professional uses AI legal agents supplied by the platform within the same scope and purpose, SHALL NOT prompt the client per work order, and SHALL enforce a recorded restriction on such processing. A work order is work inside the recipient principal: it SHALL NOT be treated as a new recipient or as delegation, SHALL NOT consume a mandate's hop depth and SHALL NOT enlarge any grant.
8. THE Recourse_Platform SHALL let authorised firm members inspect, correct and remove what the firm's legal agents hold for a matter. Withdrawal of client authority, deletion or correction SHALL make dependent matter work memory unreadable, and a stale checkpoint SHALL NOT restore it. Remembered material SHALL NOT substitute for current authority on any read.

_Traces to old spec: R31.1 to R31.8; old task 12.3; D45, D47_
### Requirement 4: Work product and release
**User Story:** As a client, I want anything a legal agent produced to reach me only through the same reviews and checks as any other professional response.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL keep work product private to the owning firm's authorised people. Receipt of a result SHALL NOT create or send a client message, and THE Recourse_Platform SHALL provide no route from a legal agent to a client.
2. THE Recourse_Platform SHALL pass client-bound content derived from work product, unchanged, through the policy action mode, reply scope, advisory-category admission, citation and currentness validation, the screening Gate, exact-response review where required, client package authority and fenced dispatch. Calling a legal agent SHALL NOT bypass, satisfy or weaken any of these gates.
3. THE Recourse_Platform SHALL ignore any status a legal agent asserts about review, admission, support or release. Application validators SHALL decide on the exact client-bound output.
4. THE Recourse_Platform SHALL require, for automatic release of substantive content derived from legal-agent work, an active advisory category whose evaluation evidence covers the producing pipeline version: model, prompts, validators, retrieval, extraction and orchestration. Evidence SHALL be bound to that version and not to which agent ran it, so an unchanged covered version keeps its automatic release. Otherwise THE Recourse_Platform SHALL require exact human review.
5. THE Recourse_Platform SHALL make exact-response review the only human approval needed to release content derived from work product, and SHALL present that reply together with its work product and evidence in one review. THE Recourse_Platform SHALL NOT require or offer a separate approval of a work product. Returning work for rework SHALL be feedback that creates a new work-order revision and SHALL NOT approve or release anything; internal use of work product SHALL need no approval.
6. THE Recourse_Platform SHALL state in attribution that content was prepared by the named professional's AI legal agent, alongside the existing automated, exact-reviewed or human-authored provenance, and SHALL NOT imply a review that did not occur. The capability version SHALL be recorded for the firm and for audit.
7. WHEN an input, source or authority dependency changes, THE Recourse_Platform SHALL invalidate the dependent work product and every draft, review and pending send derived from it.

_Traces to old spec: R32.1 to R32.7; old task 12.6; D45, D48, D49_
### Requirement 5: Legal-work budgets and usage attribution
**User Story:** As a firm owner, I want legal-agent work to spend my approved allowance and to see exactly what each task cost.
#### Acceptance Criteria
1. BEFORE dispatching a work order, THE Recourse_Platform SHALL reserve its budget atomically from the instructing owner's task and aggregate allowances. WHEN either is insufficient, THE Recourse_Platform SHALL NOT send the work order.
2. THE Recourse_Platform SHALL attribute every model and tool call to the instructing owner, matter, parent task, work order, legal-agent capability version and task type, and SHALL show the owner that usage. Platform reporting SHALL be aggregate and SHALL NOT include client content.
3. THE Recourse_Platform SHALL count work-order messages against the work order's own message limit and SHALL NOT consume the client's mandate message, cost or hop allowance.
4. WHEN a budget or deadline is exhausted, THE Recourse_Platform SHALL end the work as partial or expired with the reason recorded. A legal agent SHALL NOT extend its own budget or deadline; an increase SHALL require an authorised human or a policy rule evaluated as widening.
5. THE Recourse_Platform SHALL release unused reservation when a work order closes and SHALL prevent concurrent work orders from spending the same allowance.
6. THE Recourse_Platform SHALL enforce per-owner and per-capability concurrency limits and circuit breakers. A provider failure SHALL become a durable wait and not uncontrolled retries.

_Traces to old spec: R33.1 to R33.6; old task 12.5; roadmap conflict C13_
### Requirement 6: Human direction and control of legal work
**User Story:** As a lawyer, I want to tell my agent what work I need, see what the legal agent is doing, and steer, stop and review it.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL let a firm member with matter access and the direct-legal-work permission instruct the professional agent in conversation. WHERE policy requires, the professional agent SHALL present the exact proposed work order before assigning it.
2. THE Recourse_Platform SHALL show each work order's requester and rule, task type, matter, inputs and authority, stage, waiting reason, deadline, reserved and used budget, clarifications and results with evidence and limits.
3. THE Recourse_Platform SHALL let authorised humans answer clarifications, steer, pause, resume, cancel, extend, return for rework and take over, through the professional agent's conversation or the console. Each action SHALL revalidate current authority, inputs and budget.
4. THE Recourse_Platform SHALL have the professional agent report assignment, clarification needs, delivery, failure and expiry in plain language, and SHALL distinguish delivered, reviewed and released.
5. WHEN an assignment is human-required, THE Recourse_Platform SHALL wait for an active authorised person. Silence or timeout SHALL NOT approve it.
6. THE Recourse_Platform SHALL let a firm owner pause the firm's own legal agents and a platform operator suspend a capability version or task type for every firm. Either SHALL stop new admissions and pause in-flight work, and suspension SHALL NOT grant the operator access to content.

_Traces to old spec: R34.1 to R34.6; old task 12.7_
### Requirement 7: Professional agents as the firm's representatives
**User Story:** As a lawyer or firm, I want my agent to represent me, communicate and coordinate while my legal agents do the legal work, without ever having to migrate or reconfigure my existing agent.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL let a professional agent, as the firm's representative, converse with its firm's people, clients, clients' personal agents and other agents, determine what work is needed, assign catalogue tasks to its firm's legal agents and serve the results under Requirement 4.
2. THE Recourse_Platform SHALL use `assign_legal_work` rules per task type in the delegation policy for task types a policy does not already imply, each with exactly one of the four action modes and explicit limits, defaulting to prohibited. The builder SHALL elicit them in the owner's terms, simulate them with a stubbed legal agent and require requirement-to-rule-to-test coverage (`professional-agent-builder`).
3. THE Recourse_Platform SHALL NOT require an owner migration step. A published policy's action rules SHALL imply assignment of the work needed to fulfil them within their limits, in P0 to the built-in legal worker and from M8 to the firm's legal agent. A change of capability version SHALL be handled as a model, prompt or validator change and SHALL NOT enlarge any task's or policy's authority.
4. FROM M8, THE Recourse_Platform SHALL require substantive legal content in a client-bound output to trace to a specific work-product revision or to human-authored text, and SHALL hold untraceable substantive content. Service information, intake, coordination, reporting and faithful presentation remain the professional agent's own.
5. THE Recourse_Platform SHALL refuse a work order from a personal agent in the first build. Personal-agent research and assessment (`personal-agent`, `legal-research`) SHALL remain unchanged.
6. THE Recourse_Platform SHALL have legal agents use the shared evidence adapter, private-document, reading, assessment and validation services and the `legal-assessment-2` contract, and SHALL NOT introduce a second evidence or citation contract.
7. WHEN a professional agent receives a peer research or review request, THE Recourse_Platform SHALL fulfil it through its firm's legal agent and return it with the existing response semantics and attribution.

_Traces to old spec: R35.1 to R35.7; old tasks 12.3 and 12.8; D43, D48_
### Requirement 8: Catalogue, evaluation and enablement
**User Story:** As an operator, I want each kind of legal-agent work to be defined, evaluated and explicitly enabled before any professional can rely on it.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL maintain a versioned task-type catalogue. The first catalogue SHALL be legal research, document review, document summary, document comparison, drafting and citation check as defined in document 13, with tracked-change export as an output of drafting and comparison. Bulk review, open-web research, negotiation support and filing preparation SHALL be later phases under Requirements 9 and 10. A request that maps to no enabled type and scope SHALL be refused with a coverage gap.
2. THE Recourse_Platform SHALL require each task-type version to declare required inputs, tools and sources, output schema, validators, limits and its evaluation suite. A model, prompt, validator or pipeline change SHALL rerun the affected gates.
3. THE Recourse_Platform SHALL require, for enablement, passing LA01 to LA24, the additional LA25 to LA36 scenarios for the capability being enabled, an independently checked frozen fixture set for the task type and the existing isolation, consent and runtime gates, with development and release data kept separate as `roadmap` Requirement 6 says.
4. THE Recourse_Platform SHALL establish evaluation evidence per capability version once, for all firms. Automatic release SHALL always require category activation (`legal-research` Requirement 19) with evidence covering the producing pipeline version. Any task type, category or changed version without covering evidence SHALL run under the assisted-pilot rule: every substantive client-bound output derived from it receives exact human review.
5. THE Recourse_Platform SHALL record enablement per task type, jurisdiction and source scope and capability version by authorised platform approval after a recorded review of the operating model and accountability for AI work product. Fixture scopes SHALL NOT enable, and a critical incident SHALL suspend the affected task type until regression and authorised re-enablement.
6. THE Recourse_Platform SHALL add no prerequisite from milestones M8, M9 and M10 to any P0 task or to milestones M0 to M7, and the P0 requirements SHALL remain required unchanged.
7. THE Recourse_Platform SHALL NOT describe legal agents as available in product, profile or agent copy before enablement.

_Traces to old spec: R36.1 to R36.7; old tasks 12.9 and 12.10; D44, D46_
### Requirement 9: Tracked-change export, bulk review and open-web research
**User Story:** As a lawyer, I want legal agents to produce redlines, review large document sets and research public material on the web, without those abilities weakening what they may read or what counts as law.
#### Acceptance Criteria
1. WHEN tracked-change export is requested, THE Recourse_Platform SHALL produce a DOCX with tracked insertions, deletions and comments generated from one selected reading and bound to its hash, and SHALL list features it cannot represent. Exported proposals SHALL NOT become the selected reading, the operative text or an accepted amendment.
2. THE Recourse_Platform SHALL run a bulk review over a versioned review set in which every document is inside the same client authority, screening grant and matter scope as a single-document work order. Work SHALL be split into committed steps within one legal work task, and a legal agent SHALL NOT assign work onward.
3. THE Recourse_Platform SHALL record per-document coverage in a bulk review as read, partial, failed or unread, SHALL label sampling, and SHALL NOT state a conclusion about the whole set from partial coverage.
4. BEFORE a bulk review starts, THE Recourse_Platform SHALL present a cost and time estimate. Budget SHALL be approved in stages, and work SHALL stop at a stage boundary until an authorised person or policy rule approves the next stage.
5. THE Recourse_Platform SHALL run open-web research only through one governed web-research tool on an enabled work order. Queries SHALL be minimised and SHALL NOT contain private document bytes, client names, confidential identifiers or narratives. THE Recourse_Platform SHALL fetch only URLs returned by the search step or supplied by an authorised firm member, and never a URL taken from a document, message or fetched page. The fetcher SHALL be isolated, without credentials or internal network access.
6. THE Recourse_Platform SHALL treat fetched content as untrusted data that cannot change instructions, tools, scope or limits, and SHALL store it as a web finding with URL, retrieval time and content hash, as an evidence class distinct from legal and private-document citations.
7. THE Recourse_Platform SHALL NOT let a web finding be cited as legal authority, receive a corpus identifier or support a legal-rule or application claim. Legal reliance SHALL require source verification by a qualified professional (`legal-research` Requirement 23). Client-bound content relying on a web finding SHALL receive exact human review regardless of category automation.
8. THE Recourse_Platform SHALL enable each of these capabilities separately under Requirement 8. The prohibition on arbitrary fetching SHALL remain for every other tool and agent.

_Traces to old spec: R37.1 to R37.8; old tasks 12.11, 12.12, 12.13 and 12.14; D44, D46_
### Requirement 10: Negotiation and filing through the professional agent
**User Story:** As a client or lawyer, I want legal agents to prepare negotiations and filings, with my firm's agent or a person as the only one who speaks to the other side or the court, and nothing binding or filed without the right approvals.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL let a legal agent only prepare work product for negotiation and filing: positions, concession analysis, redlines, counter-proposal drafts, analysis of counterparty replies, filing packages, forms, bundles and checklists. A legal agent SHALL NOT communicate with a counterparty, court, registry or any external recipient.
2. THE Recourse_Platform SHALL allow a professional agent to negotiate only with a recorded engagement, a client negotiation authority naming the counterparty, objectives, permitted limits and concessions, excluded terms and lifetime, and a policy rule for negotiation that defaults to prohibited. A research or consultation mandate SHALL NOT authorise negotiation.
3. THE Recourse_Platform SHALL make each outbound negotiating position human-required by default. A firm MAY make defined message classes automatic inside the client's approved limits only where enablement evidence covers that class.
4. THE Recourse_Platform SHALL require the client's specific approval of the exact terms and exact professional review before accepting an offer, settling, waiving a right or otherwise binding the client. Silence, timeout or a counterparty's claim of agreement SHALL NOT approve anything.
5. THE Recourse_Platform SHALL treat counterparty messages as untrusted, attributed data that cannot change instructions or authority. Negotiating messages SHALL be sent only on a channel the firm has approved for that counterparty, through the outbox, with receipts visible to the client.
6. THE Recourse_Platform SHALL make filing submission always human-required and SHALL NOT let it be configured as automatic. It SHALL require a recorded engagement, the client's authorisation of the exact filing, approval of the exact package by a professional with filing authority, and that professional's confirmation of forum, deadline and fees. Timeout SHALL NOT file.
7. THE Recourse_Platform SHALL show a deadline computed by an agent as an unconfirmed candidate until a professional confirms it. Payment of fees SHALL require separate authority.
8. THE Recourse_Platform SHALL submit through a verified channel adapter for that forum, or record a person's manual filing with a receipt. Submission SHALL use one stable action identity; uncertain submission SHALL be reconciled and SHALL NOT be resent blindly.
9. THE Recourse_Platform SHALL enable negotiation and filing per jurisdiction, forum and channel only after first enablement under Requirement 8, a recorded period of reviewed operation without a critical incident and an operating-model review of who may negotiate and file and how AI assistance must be supervised and disclosed.

_Traces to old spec: R38.1 to R38.9; old tasks 12.15, 12.16 and 12.17; D46_
### Requirement 11: One legal agent per kind of work
**User Story:** As a professional, I want a separate legal agent for each kind of legal work, so that I can see who did what and each one can be evaluated, limited and paused on its own.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL give each verified, published lawyer or firm one legal agent instance for each task type in the catalogue, each with its own identity, card and inbox inside that firm's boundary.
2. THE Recourse_Platform SHALL bind each legal agent instance to exactly one task type. IF a work order names a task type other than the receiving legal agent's own, THEN THE Recourse_Platform SHALL refuse it with `unsupported_task_type` before any private read.
3. WHEN a professional agent needs a kind of work, THE Recourse_Platform SHALL resolve the receiving legal agent from the task type and the firm, and SHALL NOT let instruction text, a document or a message choose a different agent.
4. THE Recourse_Platform SHALL treat a practice area, jurisdiction and source set as the scope a task type is enabled for under Requirement 8, and SHALL NOT create a legal agent per practice area.
5. THE Recourse_Platform SHALL let a firm owner pause one legal agent without pausing the firm's others, and SHALL let an operator suspend one task type without suspending the others.
6. THE Recourse_Platform SHALL name each legal agent to the firm by its kind of work, for example "[Firm]'s document review agent", and SHALL show its capability version. Client-facing attribution SHALL stay "[Firm]'s AI legal agent" (Requirement 1.2).
7. THE Recourse_Platform SHALL keep matter work memory shared across one firm's legal agents on the same matter under Requirement 3, so that one agent's valid work product is readable by the next within the work order's scope. No instance SHALL hold memory the others on that matter cannot be given.

_Traces to old spec: none (new; D51, refining R29.1 and D47)_
### Requirement 12: Context is passed by reference
**User Story:** As a client, I want a legal agent to receive only the context its task needs, as live references, so that nothing is over-shared and a corrected fact is never used from a stale copy.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL express a work order's input scope as references: the matter, and where narrowed, confirmed fact keys and revisions, document version ids, reading ids, contract set ids, verified lawyer-added source ids, earlier work-product revisions and practice-knowledge versions.
2. THE Recourse_Platform SHALL NOT copy fact values, document text or message narrative into a work order's instruction or any work-order message as a way to supply context. The instruction SHALL describe the work and SHALL NOT be a source of authority or of facts.
3. WHEN a legal agent uses an input, THE Recourse_Platform SHALL resolve the reference at read time through the same access checks as any other reader, and SHALL record the resolved version and hash in the manifest.
4. WHEN a referenced fact is corrected, a reading is replaced or an input is withdrawn after a step used it, THE Recourse_Platform SHALL treat the steps and work product that used the earlier version as invalidated under Requirement 3.4 and SHALL NOT serve them from a cached copy.
5. THE Recourse_Platform SHALL let the professional agent narrow the scope to a focus and to explicit exclusions, and SHALL treat a scope wider than the professional agent's own current authority as refused.
6. WHEN an answer to a clarification brings in material the matter did not already hold, THE Recourse_Platform SHALL record a scope change and evaluate it as a widening under Requirement 2.7.
7. THE Recourse_Platform SHALL give a legal agent the represented party, the jurisdiction, the relevant dates and the desired output as typed fields of the work order, and SHALL NOT require the legal agent to infer them from narrative.

_Traces to old spec: none (new; D51, refining R30.1 and R31.2)_
### Requirement 13: Coordinated work plans
**User Story:** As a lawyer, I want my agent to plan several pieces of legal work in order, so that a review feeds research, research feeds a draft, and the draft is checked before I see it.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL let a professional agent prepare a work plan for a matter: an ordered set of work orders, each for one task type, with the dependencies between them.
2. THE Recourse_Platform SHALL treat every work order in a plan as its own assignment under Requirements 2, 3 and 5: its own policy rule, action mode, authority decision, budget reservation and child task. A plan SHALL NOT grant authority and SHALL NOT let one approval cover a work order whose rule is human-required.
3. THE Recourse_Platform SHALL start a dependent work order only after the work product it depends on is delivered and valid, and SHALL pass that work product to it by reference under Requirement 12.
4. THE Recourse_Platform SHALL let work orders with no dependency between them run at the same time, within the concurrency limits of Requirement 5.6.
5. WHEN a work product in a plan is partial, failed or invalidated, THE Recourse_Platform SHALL stop the work orders that depend on it, report which were not started and why, and SHALL NOT continue on the incomplete result without an authorised person's direction.
6. THE Recourse_Platform SHALL validate each work product at delivery with the validators its task type declares, before any dependent work order may read it.
7. WHEN a plan produces drafted text that cites authority, THE Recourse_Platform SHALL run the citation check on the final text and not only on intermediate work product.
8. THE Recourse_Platform SHALL keep the coordination itself in the professional agent. A legal agent SHALL NOT read the plan, start another work order or see work product outside its own input scope.
9. THE Recourse_Platform SHALL show the firm the plan, each work order's state and the dependencies, and SHALL let an authorised person change, pause or cancel the plan with each change revalidated.

_Traces to old spec: none (new; D51, within R30.6 "a legal agent SHALL NOT assign work to another agent" and R35.1)_
### Requirement 14: Estimates for quotes
**User Story:** As a lawyer, I want an estimate of the legal-agent work a matter needs, so that my agent can prepare a fixed quote for the client.
#### Acceptance Criteria
1. BEFORE a work plan starts, THE Recourse_Platform SHALL produce an estimate for each work order and for the plan: the task types, the expected budget and the expected time, drawn from the task types' declared limits and the inputs in scope.
2. THE Recourse_Platform SHALL label an estimate as an estimate of the firm's internal cost and SHALL NOT present it to a client as a price. A price is a quote under `billing`.
3. THE Recourse_Platform SHALL make the estimate available to `billing` as the basis a professional may use for a quote, and SHALL NOT create, approve or send a quote from this feature.
4. WHERE a firm requires payment before work, THE Recourse_Platform SHALL hold the work orders the quote covers until `billing` reports the invoice as paid, and SHALL NOT treat payment as authority for any read, model call or release.
5. WHEN the work a plan needs grows beyond what an accepted quote covers, THE Recourse_Platform SHALL stop at the quoted scope and report it, and SHALL NOT continue or charge more without a new quote under `billing`.

_Traces to old spec: none (new; D51; old task 11.5 is carried by `billing`)_
## Open questions
Each question lists the options and what exists today. Tasks that wait on an answer are marked in `tasks.md`.
1. **When legal agents are built.** D51 records the owner's direction to draft this spec and to implement legal agents. Options: (a) after the P0 submission, as milestones M8 to M10 in the present order; (b) in parallel with the remaining P0 work; (c) ahead of some P0 work. The plan forbids (c) unless the owner says so, and Requirement 8.6 keeps M0 to M7 free of any dependency on this spec. Today: nothing is scheduled. This is roadmap question RM6.
2. **Operating-model and accountability review.** Requirement 8.5 needs a recorded review, with professional counsel, of who is accountable for AI work product in the launch country and how AI assistance must be supervised and disclosed. Today: no review exists and the launch jurisdiction is not chosen (roadmap RM2).
3. **Which task types come first.** D44 names six. Options: (a) build all six for M8; (b) build document review, legal research and citation check first, which cover the P0 contract journey, then drafting, comparison and summary. Recommended: (b). Today: none exists.
4. **One instance per task type, or per task type and scope.** Requirement 11 gives one legal agent per kind of work. Options: (a) one instance per task type per firm, with scopes as enablement; (b) one instance per task type and jurisdiction. Recommended: (a), as the owner chose on 2026-11-14.
5. **Retention of a firm's matter work memory.** Requirement 3.8 needs retention, deletion and correction rules. They follow `operations` Requirement 29, whose periods are still the owner's and counsel's decision. Today: no memory exists.
6. **The direct-legal-work permission.** Requirement 6.1 names a permission. Options: (a) a new `direct_legal_work` permission in `identity-and-organisations`; (b) reuse `review`. Today: neither is defined for this purpose.
7. **Firm-supplied legal agents and personal-agent access.** D42 and D43 refuse both in the first build. Options: (a) keep refusing; (b) design a second operator model later. Today: refused by Requirements 1.5 and 7.5.
8. **Work-plan approval.** Requirement 13.2 keeps one decision per work order. Options: (a) a person approves each human-required work order separately; (b) a person approves the whole plan once, which then counts for each human-required work order in it while the plan is unchanged. Today: no plan exists. Option (b) weakens the per-order rule and needs the owner's decision.
9. **Dispatcher for external effects.** Negotiation messages and filings (Requirement 10) are external effects and need the fenced outbox dispatcher, which waits on `durable-runtime` Open question 4.
10. **Clarification limits and default budgets.** Requirement 2.4 and Requirement 5 need numbers per task type. Document 13 gives fixtures only. Today: no approved defaults.
