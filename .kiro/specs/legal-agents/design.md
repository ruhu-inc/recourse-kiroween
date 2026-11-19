# Design Document
## Overview
Legal agents are a third agent type. A firm's professional agent represents the firm and coordinates; the firm's legal agents do the legal work, one agent for each kind of work. The handoff between them is a typed work order that runs as a child task on the durable runtime and returns a private work product. Nothing a legal agent produces reaches a client except through the gates that already govern every professional reply.

None of this is built. This design describes the target, names the existing services it must reuse, and lists what is missing. It follows document 13 and decisions D42 to D49, and adds the owner's direction of 2026-11-14 (D51): one legal agent per kind of work, context by reference, coordinated work plans, and estimates for quotes.

Three rules shape everything else:
1. **Authority only narrows.** A legal agent has at most the authority of the professional agent that called it, narrowed by the work order (Requirement 3.1). Being called grants nothing.
2. **One evidence contract.** Legal agents use the shared research, document, reading, assessment and validation services and `legal-assessment-2` (Requirement 7.6). There is no second citation or evidence format.
3. **One approval releases a reply.** Work product is private. A lawyer approves the exact client reply once, seeing the work product beside it (Requirement 4.5, D49).
## Architecture
### The three agent types
| Type | Owner | Talks to | Does |
|---|---|---|---|
| Personal | A client | The client; professional agents under a mandate or a Direct-chat grant | Prepares, remembers, asks, coordinates for the client |
| Professional | A lawyer or firm | The firm's people, clients, personal agents, other professional agents, its own legal agents | Represents the firm; decides what work is needed; assigns it; serves results through the gates |
| Legal | The same lawyer or firm | Only its own firm's professional agent, on a work order | One kind of legal work |

A legal agent has no client-facing channel, no public listing and no credential of its own that grants anything (Requirement 1). The server resolves every sender from the authenticated credential, as it does for the other types.
### One legal agent per kind of work
Each verified, published lawyer or firm gets one legal agent instance per task type (Requirement 11). The first catalogue therefore gives a firm six: research, document review, document summary, document comparison, drafting and citation check. All of a firm's instances run the same platform-supplied capability version, and all share the firm's matter work memory for a matter, read under the same authority checks.

The task type decides the receiving agent. The professional agent names a task type; the platform resolves `(firm principal, task type)` to the instance. Instruction text never selects an agent. A practice area or jurisdiction is not an agent: it is the scope a task type is enabled for (Requirement 11.4).

Why instances per task type and not one general worker: each kind of work has its own inputs, tools, output schema, validators, limits and fixtures, so it can be evaluated, enabled, paused and costed on its own, and a firm can see which agent did what.
### The handoff
```
professional matter task        owner: firm principal   state: waiting_for_agent
└─ legal work task              owner: firm principal   executor: legal agent   parent_task_id, work_order_id
   └─ committed steps           plan · read · research · assess · validate (steps, not agents)
```
The child task's owner is the firm's principal and its executor is the legal agent, so access, budget, pause and cancellation follow the firm. It uses the existing task states; `waiting_for_agent` is already reserved in `TASK_STATES` and nothing writes it today (`durable-runtime` task 6.1). Every step commits through the guarded step ledger: one transaction for the fenced task update, the authority decision, the budget reservation, permitted writes and the outbox intent. A stale lease cannot commit. Waiting persists state and releases the worker.

Work-order status is a view over that task: `proposed`, `submitted`, `refused`, `working`, `waiting_clarification`, `delivered`, and then where applicable `returned`, `cancelled`, `expired`, `failed` or `invalidated`.
### Messages
Work orders travel as authenticated typed messages on the existing inbox contract. Two types are new (`work_order`, `work_order_update`); the rest are existing types bound to a work order.

| Type | Direction | Handling |
|---|---|---|
| `work_order` | Professional agent to its firm's legal agent | Admitted or refused before any private read: caller eligible, task type matches the instance and is enabled for the scope, input scope resolvable under current authority, budget reserved. Creates exactly one child task |
| `work_order_update` | Professional agent to legal agent | A new revision. Narrowing applies at once and invalidates steps that used removed inputs. Widening is evaluated as a new assignment |
| `clarification_request` | Legal agent to professional agent | A focused question. Never sent to a client or a third party |
| `task_update` | Legal agent to professional agent | Stage, coverage, waiting reason and usage so far |
| `result` | Legal agent to professional agent | A work-product revision reference |
| `cancel` | Professional agent to legal agent | Owner control authority |
| `receipt` | Either | Transport or processing state only |
| `error` | Legal agent to professional agent | A structured code and safe text |
### Context by reference
A work order carries references, not copies (Requirement 12). Its input scope is the matter plus an optional focus and exclusions. Each read resolves a reference through the same access path as any other reader: confirmed facts through `matters-and-memory`, documents and readings through `private-documents`, sources through `legal-research`, all behind the Gate of `screening-and-consultation` on the exact attempted access. The runtime records the resolved versions and hashes in the manifest.

Because the reference is resolved live, a corrected fact or a replaced reading cannot be served from a stale copy. The existing dependency events (`dependents.mark_stale`) are extended so a work product is a dependent like an assessment: a change to an input it used invalidates it and every draft, review and pending send derived from it (Requirements 3.4 and 4.7).
### Work plans
A work plan is the professional agent's ordered set of work orders for a matter (Requirement 13).
```
document_review ──► legal_research ──► drafting ──► citation_check
        └──────────► document_summary
```
The plan lives in the professional agent's task and is never visible to a legal agent. Each work order is its own assignment: its own rule, mode, authority decision, reservation and child task. A dependent order starts only when the work product it needs is delivered and has passed its task type's validators, and it receives that work product as a reference. Independent orders may run together. A partial, failed or invalidated work product stops its dependents. The citation check runs on the final text.

The plan grants nothing. It is a schedule the professional agent keeps; the guarded ledger still decides every step.
### Release
```
work product (private)
   └─ professional agent composes the client reply
        └─ release gate: mode · reply scope · boundary validator · category admission
             └─ citation and currentness validation · screening Gate
                  └─ exact-response review, reply shown beside work product and evidence
                       └─ fenced dispatch
```
A `WorkProductDerivation` links a client-bound artefact's hash to the work-product revision and passages it used. From M8 a client-bound output with substantive legal content must trace to a work-product revision or to human-authored text; otherwise it is held (Requirement 7.4). Evaluation evidence is bound to the producing pipeline version, not to which agent ran it, so an unchanged covered version keeps its automatic release when the worker becomes a legal agent (Requirement 4.4, D48).
## Components and Interfaces
### Proposed routes
These are proposed contracts, not deployed interfaces. None is a generic model tool.

| Route | Job | Authority |
|---|---|---|
| `GET /v1/legal-agents` | List the firm's own legal agents, their kind of work and enabled scopes | A member or the professional agent of that firm; no public access |
| `POST /v1/legal-work-orders` | Propose or assign a work order | A verified, published, unsuspended professional agent, or a member with the direct-legal-work permission; current policy rule; idempotency key |
| `GET /v1/legal-work-orders/{id}` | Status, inputs, usage, clarifications | The owning firm's authorised members and agent |
| `POST /v1/legal-work-orders/{id}/approve` | Approve an exact proposed work order | An authorised member where the rule is human-required; revision check |
| `POST /v1/legal-work-orders/{id}/updates` | Steer, narrow or widen | As for assignment; widening re-evaluated |
| `POST /v1/legal-work-orders/{id}/clarifications/{cid}/answer` | Answer a clarification | The professional agent within authority, or an authorised member |
| `POST /v1/legal-work-orders/{id}/pause`, `/resume`, `/cancel` | Control | The owning firm's authorised members |
| `GET /v1/legal-work-plans/{id}` and `POST /v1/legal-work-plans` | Read or prepare a work plan and its estimate | As for work orders |
| `GET /v1/legal-work-products/{id}/revisions/{revision}` | Read exact work product with live stale and invalidated status | Matter access in the owning firm |
| `POST /v1/legal-work-products/{id}/revisions/{revision}/return` | Return for rework with comments; creates a new work-order revision; not an approval | A member with the direct-legal-work permission and matter access |
| `POST /v1/legal-agents/{id}/pause`, `/resume` | Pause or resume one of the firm's legal agents | The firm owner |
| `POST /v1/admin/legal-agent-capabilities/{version}/suspend` | Suspend a capability version or task type for every firm | Operator; audited; no content access |
### Planned modules
| Module (proposed) | Job |
|---|---|
| `app/models/legal_agent.py` | Instance, capability version, task-type version, enablement, work order, work product, feedback, derivation, work plan |
| `app/services/legal_agents.py` | Provisioning, resolution of `(firm, task type)`, pause and suspension |
| `app/services/work_orders.py` | Admission, revisions, updates, clarification, control propagation |
| `app/services/work_authority.py` | The inherited-authority intersection and the per-step decision |
| `app/services/work_plans.py` | Plans, dependencies, estimates |
| `app/legal_agents/runner.py` and one module per task type | The runner on the shared research, document and assessment services |
| `app/api/legal_work.py` | The routes above |
### What is reused, not rebuilt
| Need | Existing owner |
|---|---|
| Durable task, step ledger, leases, fencing, pause, cancel, expiry | `durable-runtime` |
| Research planning, evidence, `legal-assessment-2`, citation and currentness validation, categories, admission, recheck | `legal-research` |
| Documents, readings, contract sets, anchors, tracked-change readings | `private-documents` |
| The Gate and Substantive consent | `screening-and-consultation` |
| Release gate, reply scope, boundary validator, exact-response review, held-assessment review | `professional-agent-runtime` |
| Policy rules, action modes, simulation, requirement coverage | `professional-agent-builder` |
| Model-call admission, reservation, allowances, accounting | `usage-budgets` |
| Permissions, principals, verification, publication, pause and suspension of professional agents | `identity-and-organisations`, `professional-presence` |
| Operator action record, retention, notifications, capability report | `operations` |
## Data Models
All are planned. Names are proposals for the owning tasks.

| Entity | Fields and invariants |
|---|---|
| `LegalAgentInstance` and its card version | Agent id, type `legal`, owning principal, exactly one task type, capability version reference, status. Unique per `(owning principal, task type)`. Not a credential; not publicly discoverable |
| `LegalAgentCapabilityVersion` | Platform-supplied. Component versions and a hash over model, prompts, validators, retrieval, extraction and orchestration; evaluation evidence references; status. One version serves every firm |
| `LegalTaskTypeVersion` | Task type, version, required inputs, tools and sources, output schema, validators, default and maximum limits, evaluation suite reference; status `draft`, `evaluated`, `enabled` or `suspended` per scope and capability version |
| `LegalAgentEnablement` | Task type, jurisdiction and source scope, capability version, approver, evidence references, effective and suspended times. A fixture scope cannot enable |
| `LegalWorkOrder` | Identity (id, revision, idempotency key, instructing agent and principal, requesting human or originating task, legal agent, task-type version); task (instruction, desired output, jurisdiction, dates, represented party, exclusions); input scope as references; authority (policy version and rule, client authority references, screening and consent references, authority revision); output contract; due and expiry times; budget; `max_delegation_depth` always 0; parent and child task references |
| `WorkOrderManifest` | Work order revision and the exact versions and hashes each step resolved |
| `LegalWorkProduct` | Work order and revision, task-type and capability versions, status (`complete`, `partial`, `no_supported_result`), typed body, inputs used, evidence ledger, validation results, limits, unresolved issues, usage. Immutable per revision. Marked AI-prepared, unreviewed and private |
| `WorkProductFeedback` | Member, exact work-product revision, comments, resulting work-order revision. Not an approval |
| `WorkProductDerivation` | Client-bound artefact hash, the work-product revision and the passages used |
| `LegalWorkPlan` | Matter, professional task, ordered work orders, dependencies, estimate, state |
| `MatterWorkMemory`, `PracticeKnowledgeProposal` | Document 13 section 16. Matter-scoped, firm-scoped; proposals change nothing until an owner approves a version |
| `WebFinding` (phase 2) | URL, retrieval time, content hash, rights. A separate evidence class; never a corpus identifier |
| `NegotiationAuthority` (phase 3) | Counterparty, objectives, limits, concessions, excluded terms, lifetime |

Existing records gain fields: `DurableTask` gains `work_order_id` and an executor agent distinct from the owner principal; the delegation policy gains `assign_legal_work` rules; the authority decision records the work-order revision; usage records gain work order, capability version and task type. `LegalAssessmentRevision` needs no schema change.
## Key invariants
| # | Invariant | Where it will be enforced |
|---|---|---|
| 1 | A legal agent's authority is never wider than the instructing professional agent's current authority | `work_authority`, evaluated before every protected read, model call and dispatch |
| 2 | A work order creates exactly one child task and one reservation, whatever is retried | Idempotency key and a unique constraint on the work order |
| 3 | A legal agent sends only to its own firm's professional agent | Message admission by sender type and principal |
| 4 | No route leads from a legal agent to a client | No such route exists; release only through `professional-agent-runtime` |
| 5 | Instruction text, documents and messages never change task type, inputs, tools, budget or authority | Typed fields only; content is data |
| 6 | Nothing crosses firms or matters | Principal and matter partitions on every read |
| 7 | A work plan grants nothing | Each work order is decided on its own |
| 8 | A legal agent cannot assign work | `max_delegation_depth` is 0 and the runner has no assignment tool |
| 9 | Work product is invalidated when an input it used changes | Dependency events over the manifest |
| 10 | Payment is not authority | `billing` reports a state; no gate reads it as permission |
## Correctness Properties
A property is a statement that must hold for every valid input, checked by a generated test where one is practical.
### Property 1: Authority only narrows
*For any* work order and any step, the set of material and actions the legal agent may use is a subset of what the instructing professional agent may use at that moment, and a policy published later never enlarges it.
**Validates: Requirements 3.1, 3.2, 3.3, 3.4**
### Property 2: One work order, one task, one reservation
*For any* number of retries or duplicate deliveries of a `work_order`, exactly one child task and one budget reservation exist, and a forged or mismatched sender creates none.
**Validates: Requirements 2.1, 2.2, 5.1**
### Property 3: No client path
*For any* message a legal agent attempts to send, the recipient is its own firm's professional agent on a current work order, or the message is refused and nothing is stored for the recipient.
**Validates: Requirements 1.3, 4.1, 10.1**
### Property 4: Content is not instruction
*For any* instruction, document or message text, the task type, input scope, tools, budget and authority of the work order after processing equal those of its typed fields before.
**Validates: Requirements 2.7, 12.2, 9.6**
### Property 5: Isolation
*For any* two firms and any two matters, no read by a legal agent returns material of another firm, of another matter's client, of personal-agent memory or of an upload still held before screening.
**Validates: Requirements 1.4, 1.6, 3.2, 11.7**
### Property 6: References resolve live
*For any* input changed after a step used it, the work product that used the earlier version is invalidated and is not served, and a rebuilt step reads the current version.
**Validates: Requirements 12.3, 12.4, 3.4, 4.7**
### Property 7: Release only through the gates
*For any* client-bound output derived from work product, release happens only if every existing gate passes on the exact output, and any status the legal agent asserts changes no gate result.
**Validates: Requirements 4.2, 4.3, 4.4, 4.5**
### Property 8: Budget never exceeds its reservation
*For any* work order, total spend is at most its reservation, exhaustion ends the work as partial or expired with no further model call, and two concurrent work orders never spend the same allowance.
**Validates: Requirements 5.1, 5.4, 5.5**
### Property 9: A plan grants nothing
*For any* work plan, each work order's authority decision, mode and reservation equal what that work order would have had alone, and a dependent order starts only after a delivered, valid work product.
**Validates: Requirements 13.2, 13.3, 13.5, 13.6**
### Property 10: One agent per kind of work
*For any* firm and task type there is exactly one legal agent instance, and a work order whose task type differs from the receiving instance's is refused before any private read.
**Validates: Requirements 11.1, 11.2, 11.3**
### Property 11: Coverage gap
*For any* request that maps to no enabled task type, scope and capability version, the result is a refusal with a coverage gap and no work is started.
**Validates: Requirements 8.1, 8.5, 8.7**
## Error Handling
Application refusals use the Problem body of `operations` Requirement 12. Work-order errors carry a structured code and safe text.

| Situation | Result |
|---|---|
| Task type not in the catalogue, or not the receiving agent's | `unsupported_task_type`; nothing read |
| Task type not enabled for the scope or capability version | `unsupported_scope` (a coverage gap) |
| Caller is a personal agent, or an unverified, unpublished or suspended professional agent | `caller_not_eligible` |
| Input scope cannot be resolved under current authority | `input_unavailable` or `authority_missing` |
| Authority revoked or narrowed during work | `authority_revoked`; not-started steps blocked, in-flight steps reconciled, work product invalidated |
| No supported evidence | `evidence_gap`; a `no_supported_result` work product, never an invented one |
| Budget or deadline exhausted | `budget_exhausted` or `deadline_exceeded`; partial or expired, no further model call |
| Provider or dependency failure | `dependency_unavailable`; a durable wait, not uncontrolled retries |
| Capability, task type or the firm's legal agent paused or suspended | `suspended`; new admissions refused, in-flight work paused |
| Duplicate work order | The original task and reservation are returned |
| Human-required assignment with no decision | Stays `proposed`; silence approves nothing |
| Result after cancellation or expiry | Archived inert |
## Testing Strategy
Nothing is tested today because nothing exists.
- **Scenario suites.** LA01 to LA24 for the first catalogue, LA25 to LA36 for the phased capabilities and LA37 to LA42 for firm memory, as document 13 sections 12, 15 and 16 define them. The specs build the tests; `roadmap` runs and records them.
- **Fixtures.** One independently checked frozen fixture set per task type, kept apart from development data.
- **Properties.** Properties 1 to 11 as Hypothesis tests against a real database, with generated work orders, authority changes, retries and competing workers.
- **Reuse checks.** A test that the runner imports no second evidence or citation contract, and that every model call goes through the task-bound provider in the worker.
- **Simulation.** `assign_legal_work` rules are simulated with a stubbed legal agent in the builder; the stub lives in tests and simulation only.
- **No mock in production.** Test doubles stay in tests. A capability that is not enabled reports a coverage gap and never a canned result.
## Current state and gaps
Status values: **Built**, **Partial**, **Not built**, **Blocked**. Evidence is the repository at HEAD `8baa52e`.

| Req | Status | Evidence | Gap and owning task |
|---|---|---|---|
| 1.1 to 1.6 | Not built | No agent type `legal`, no instance, card or capability record. `AgentIdentity` knows personal and professional agents only | Tasks 1.1 to 1.5 |
| 2.1 to 2.7 | Not built | No work order, no `work_order` message type. `waiting_for_agent` is declared in `TASK_STATES` and never written | Tasks 2.1 to 2.6 |
| 3.1 to 3.8 | Not built | No work-order authority gate. The exact Gate it must call is itself not built (`screening-and-consultation` task 1.4) | Tasks 3.1 to 3.7 |
| 4.1 to 4.7 | Not built | The gates exist for professional replies in part; nothing links a work product to a reply. The held-assessment review is `professional-agent-runtime` task 18 | Tasks 6.1 to 6.6 |
| 5.1 to 5.6 | Not built | `usage-budgets` reserves per model call and per task chain; nothing reserves per work order or attributes to one | Tasks 5.1 to 5.4 |
| 6.1 to 6.6 | Not built | No legal work view, no permission | Tasks 7.1 to 7.3 |
| 7.1 to 7.7 | Partial | The built-in legal worker is the research pipeline in `app/research`, which runs for the personal agent only. No `assign_legal_work` rule exists | Tasks 8.1 to 8.4; the P0 link is `legal-research` group 7 |
| 8.1 to 8.7 | Not built | No catalogue, fixtures or enablement record. Product copy does not mention legal agents | Tasks 1.2, 9.1 to 9.3 |
| 9.1 to 9.8 | Not built | Tracked-change export is deferred in `private-documents`; no bulk review or web tool exists | Tasks 4.8, 10.1 to 10.3 |
| 10.1 to 10.9 | Not built | No negotiation or filing code; the outbox dispatcher is not built | Tasks 11.1 to 11.3 |
| 11.1 to 11.7 | Not built | No instance exists | Tasks 1.1, 1.3, 1.4 |
| 12.1 to 12.7 | Not built | No work order exists | Tasks 3.2, 3.3 |
| 13.1 to 13.9 | Not built | No work plan exists | Tasks 8.3, 5.4 |
| 14.1 to 14.5 | Not built | No estimate; `billing` is drafted and not built | Task 5.4 |
### What must exist first
This spec cannot start before these P0 pieces, all open today:
- The exact Gate and Substantive consent (`screening-and-consultation` task 1.4), which every protected step calls.
- Admission, recheck and the held-assessment handoff (`legal-research` tasks 7.1 to 7.4) and the professional release wiring (`professional-agent-runtime` tasks 7, 14.3, 18, 19).
- The outbox dispatcher (`durable-runtime` task 3) for any external effect, which phase 3 needs.
- The operator action record (`operations` task 15.1) for suspension and enablement.
## Differences from the old spec
1. **A spec of its own.** The old spec held R29 to R38 inside one platform spec, and the roadmap then held them as backlog. Requirements 1 to 10 here carry them one for one.
2. **Current owners named.** Old cross-references to R10, R13, R14, R19, R22 to R28 are replaced by the feature specs that now own those behaviours.
3. **The Gate is exact.** Requirement 3 names the Gate on the exact attempted access and the separate Substantive consent, which the corrected `screening-and-consultation` requires.
4. **One agent per kind of work.** Requirement 11 is new (D51). Document 13 allowed several instances per firm without fixing how they divide.
5. **Context by reference.** Requirement 12 states as a rule what document 13 described as the default input scope.
6. **Work plans.** Requirement 13 is new. The old spec had the professional agent assign one work order at a time and said nothing about dependencies.
7. **Estimates for quotes.** Requirement 14 is new and connects to the drafted `billing` spec.
8. **Still not scheduled.** Milestones M8 to M10 keep their order and add no prerequisite to M0 to M7.
