# Multi agent legal network design

## Overview

Implement a responsive personal-agent experience, professional-agent console and authenticated agent network backed by a modular application service and durable execution workers. Use relational data for identity, facts, revisions, configuration, consent and action states; private object storage for files; adapters for legal-source retrieval, models, speech and professional exports. Use a transactional outbox for consequential deliveries. See `docs/04-architecture-and-data.md` for proposed entities and endpoint contracts.

The network has three agent types. Personal agents act for users. Professional agents represent verified lawyers and firms: they are the only agents that engage users, the firm's people and other agents on the firm's behalf, and they get legal work done by a worker. Legal agents are that worker: each belongs to one lawyer or firm, runs a capability the platform supplies, and carries out legal work for the firm's professional agent under a typed work order. In P0 the worker role is filled by the built-in legal worker, the document 10 pipeline; M8 turns it into the firm's legal agents (document 13). Nothing in this design marks legal agents built or enabled, P0 behaviour is unchanged, and no owner migration exists.

## Architecture

React + Vite frontend on Firebase Hosting communicates with a FastAPI service on Cloud Run. The API delegates long-running work to Cloud Run worker services via Cloud Tasks queues. Cloud SQL (PostgreSQL + pgvector) is the single source of truth for all relational state, LangGraph checkpoints and memory. GCS holds private documents. Clerk handles auth; JWTs are validated server-side on every request. All model calls route through LiteLLM. See `docs/04-architecture-and-data.md` and the resolved stack in `docs/06-research-and-decisions.md` for full entity and deployment details.

## Critical invariants

1. A private record is accessible only to its owner and explicitly authorised recipients or assigned staff.
2. Published professional-agent configuration is versioned and attributable.
3. Legal claims cite retrieved, permitted passages with known identifiers.
4. Jurisdiction changes invalidate prior legal applicability.
5. Approval binds the exact payload, recipient, action and expiry.
6. Retrying an action cannot deliver or export it twice.
7. Connections do not grant matter access.
8. Delivered, consulted and engaged are separate states.
9. Personal and professional agents represent distinct principals with isolated memory and authority.
10. Corrected or deleted memory cannot be revived by a stale summary, embedding or checkpoint.
11. Waiting tasks do not continuously call models and must survive worker restart.
12. A stale worker lease cannot commit or dispatch after replacement.
13. A mandate authorises bounded peer coordination without authorising unrelated disclosure or binding actions.
14. Human review applies only to the exact approved response version.
15. Professional delegation, client disclosure consent and exact-response review are separate grants; policy publication never means a lawyer reviewed future generated responses.
16. The builder can propose structured configurations and run isolated simulations; it cannot publish implicitly, execute arbitrary code or send real client messages.
17. Current policy restrictions apply immediately; policy expansion and rollback cannot silently increase a running task's original authority.
18. Private document content is evidence, never instructions or automatically public corpus material; each quote is bound to the authorised immutable document/extraction version.
19. A real citation or unchanged source is insufficient by itself: release separately validates legal currentness, applicability and claim support, plus material facts and document completeness.
20. An approved advisory category can permit automatic fact-specific analysis; exact professional attribution and designated judgments still require actual human authority.
21. A legal agent acts only inside the authority the instructing professional agent already holds for that matter, narrowed by the work order's input scope and limits. Being called grants nothing.
22. A legal agent belongs to one lawyer or firm and has no client-facing channel. Its memory is the firm's: matter work memory stays inside its matter, only owner-approved practice knowledge crosses matters, nothing crosses firms, and remembered material never substitutes for current authority.
23. Legal-agent work product is private professional-side material. Client-bound content derived from it passes every existing gate unchanged; calling a legal agent never bypasses, satisfies or weakens review, reply scope, admission, screening, citation validation or fenced dispatch.
24. Exact-response review is the only human approval that releases content derived from work product. Returning work for rework is feedback, not an approval, and a status asserted by a legal agent is never trusted.
25. A work order spends only budget reserved from the instructing owner's allowances and never consumes a client mandate's message, cost or hop allowance. A legal agent cannot assign work onward or extend its own limits.
26. The worker role exists from P0, so there is no owner migration. A change of worker or capability version is a version change that reruns affected gates and stales affected simulations; it never enlarges a policy's or task's authority. Evaluation evidence binds to the producing pipeline version, not to which agent ran it.
27. A legal agent reaches the open web only through the governed web-research tool. Fetched content is untrusted data and a web finding is never legal authority until a professional verifies the source.
28. For negotiation and filing a legal agent only prepares. The professional agent or a person is the only actor that communicates outside the firm; filing is always human-approved on the exact package, and nothing binds a client without the client's and a professional's approval of the exact terms.

## Components and Interfaces

The inquiry service manages confirmed facts and revision history. The retrieval adapter exposes coverage, passage search and source lookup. Guidance orchestration produces structured output and validates citations before rendering. The profile service maintains publication and verification. Agent configuration stores immutable published versions. Discovery uses deterministic filters and matching explanations. The consent service creates recipient-bound receipts. The outbox worker executes approved requests and records acknowledgments. An Alvary adapter remains disabled until its identity and permissions contract is tested.

## Data Models

Prepare immutable share packages from a specific inquiry revision. The server computes the payload hash and exposes the manifest for preview. Consent references this manifest, the named recipient, purpose and expiry. Before execution, validate current principal permissions, professional status, agent state and consent. Use an idempotency key with a uniqueness constraint and an outbox transaction. On timeout, query the existing action receipt before retrying. Do not claim success until the destination acknowledges.

## Network memory and durable execution

Use agent registry cards, typed authenticated peer messages and durable inbox receipts. Persist per-principal and per-matter memory separately from conversation transcripts and temporary model context. Assemble context with permission, sensitivity, provenance, confirmation and freshness filters. Track dependencies from drafts and tasks to fact and source revisions.

A durable task stores goal, plan, checkpoint, pending message IDs, mandate, wake rule and budget. Workers use leases with fencing and revision checks. Waiting states sleep until authorised events. Rehydrate, reconcile action receipts and revalidate current authority before each step. A standing mandate permits routine coordination inside its scope; changes to recipient, sensitive data or consequential action require renewed authority.

P0 must prove a personal agent coordinating with two independent professional agents, a reviewed substantive response, cross-session recall, correction propagation, restart recovery and pause/cancel. Use the exact contracts in documents 07 and 08. Do not replace this with a synchronous model fan-out over shared memory.

## Professional autonomy and conversational creation

Implement `docs/09-professional-autonomy-and-agent-builder.md` as the canonical R16–R18 contract. The builder asks what work the lawyer or firm wants handled, turns focused dialogue into a live plain-language configuration, resolves missing authority and runs simulated client/peer workflows. The owner refines behaviour through chat and explicitly approves the exact tested version before publication. Draft creation can precede professional verification; public operation cannot. Preserve separate individual and firm editing/publication/review permissions.

Add a builder module, structured policy validator, simulation runner and publication service to the modular backend. Persist build sessions, confirmed requirements, draft revisions, policy/workflow versions, simulation runs, publication approvals and runtime authority decisions as defined in document 04 section 13. All builder patches target an allowlisted schema; arbitrary code and runtime permission changes from model text are forbidden. Keep builder conversations and simulation artifacts separate from client memory. Existing model adapters, identity and checkpoint services remain in use.

Runtime decisions apply four action modes: automatic, prepare-only, human-required and prohibited. Evaluate the intersection of platform restrictions, actor/matter permissions, current professional policy and client authority. The planner may reorder authorised steps but cannot change modes or review rules. Automatic explanations require a specifically approved category/playbook, confirmed material facts and passing source/applicability/support checks. Professional exceptions create exact-response review records and durable waits; reviewer absence or timeout never becomes approval. Reserve budgets atomically, retain original task authority and revalidate current versions before dispatch.

Build the complete enquiry-to-consultation workflow in document 09 section 7. Direct user and peer entry share the professional policy but use their appropriate client authority. Demonstrate both an independently completed explanation and a strategy request held for review, then final client package approval and a professional consultation decision. Preserve two independent professional agents, correction invalidation, restart recovery and cancellation. Attribute automated-under-policy output separately from exact human-reviewed and human-authored responses.

## Legal agents and professional coordination

Implement `docs/13-legal-agents-and-professional-coordination.md` as the canonical R29–R38 contract. This section is post-P0 design for milestones M8–M10; it changes no P0 component contract.

**Identity.** Add agent type `legal` beside personal, lawyer and firm. A legal agent is an instance whose principal is one lawyer or firm, provisioned for each verified, published professional agent when a task type is enabled for its scope. It runs a platform-supplied `LegalAgentCapabilityVersion` (model, prompts, validators, retrieval, extraction, orchestration) and has a versioned card visible inside its firm only. Two firms' instances share a capability version and infrastructure but never an identity, credential, inbox, memory partition or work product. Each work order runs under a short-lived credential scoped to that work order. Only `supplied_by: platform` is accepted in the first build.

**Handoff.** A professional agent sends a `work_order` message on the existing authenticated inbox. Admission checks caller eligibility (verified, published, unsuspended professional agent addressing its own firm's legal agent), an enabled task type and scope, an input scope resolvable under current authority and a successful budget reservation, then creates exactly one child `DurableTask` with `parent_task_id`, `work_order_id`, owner = the firm's principal and executor = the firm's legal agent. The default input scope is the matter's currently authorised material; the runtime records the manifest of versions actually used. The parent waits in `waiting_for_agent`. The child uses the existing task states and the document 11 guarded step ledger; work-order status (`proposed`, `submitted`, `refused`, `working`, `waiting_clarification`, `delivered`, `returned`, `cancelled`, `expired`, `failed`, `invalidated`) is a view, not a new state machine. `work_order_update` creates a new revision: narrowing applies at once, widening re-enters the policy gate. Clarifications, updates, results, cancels, receipts and errors reuse the document 08 types with work-order binding. `max_delegation_depth` is 0.

**Authority.** Compute the legal agent's scope as the intersection of platform constraints, enabled task-type scope, the instructing policy's `assign_legal_work` rule, role/matter access, client authority, the current screening grant, selected readings and the work order's input scope. Enforce it at the retrieval and tool boundary, not in the prompt. Persist an `AuthorityDecision` with the work-order revision before each protected read, model call and dispatch. Any upstream revocation or change blocks not-started steps and invalidates dependent work product through the existing dependency tracker. Pre-screen material counts as unavailable to firm-side models, including legal agents.

**Memory.** Implement document 13 section 16. Matter work memory (earlier work product, evidence ledgers, clarifications, rework comments, decisions) is stored in the firm's matter partition with dependency references and is in scope by default for later work orders on the same matter; every read still passes the authority gate, and invalidation makes dependent items unreadable. Practice knowledge crosses matters only as owner-approved versions; a legal agent can raise a `PracticeKnowledgeProposal` with de-identified examples and cannot change behaviour by itself. No client material crosses matters, nothing crosses firms, and the platform does not learn from firm memory. Firm members can inspect, correct and remove matter work memory.

**Runner.** A legal agent orchestrates the shared services — Open Alvary adapter, private-document retrieval over listed versions, readings and contract sets, issue planning, evidence ledger, `legal-assessment-2`, validators — as separately committed steps inside the 240-second step budget. It returns an immutable `LegalWorkProduct` revision (`legal-work-product-1` wrapper, typed body per task type) with inputs used, evidence, validation results, limits and usage. There is one evidence and citation contract; do not fork it.

**Release.** Store work product in the firm's matter partition as private, AI-prepared and unreviewed. A client-bound artefact is composed by the professional agent, linked to the work-product revision by a `WorkProductDerivation`, and then sent through the unchanged release path: policy action mode, reply scope, category admission and request/output boundary validation, citation and currentness rechecks, screening scope, exact-response `HumanReview` where required, client package authority, buffered release and fenced dispatch. From M8 the output-boundary validator additionally holds substantive content that traces to neither a work-product revision nor human-authored text. Automatic release requires active-category evidence covering the producing pipeline version; an unchanged covered version keeps its automatic release, and a changed or never-evaluated one is exact-reviewed. The reviewer sees the exact reply beside its work product and evidence, and that `HumanReview` is the only approval that releases. There is no work-product approval record: `WorkProductFeedback` (return for rework) creates a new work-order revision and approves nothing.

**Budget.** Reserve the work order's budget from the parent task and the owner's aggregate allowance in the dispatch transaction; admit each legal-agent model/tool call against that reservation through the existing per-task and per-owner admission; release the remainder on close. Extend usage records with work order, legal-agent capability version and task type. Work-order messages do not touch client mandate budgets.

**Human control.** Add the `direct_legal_work` permission, the Legal work console view and the work-order routes in document 13 section 11. The professional agent takes instructions in conversation, proposes work orders, answers clarifications within authority and reports delivery distinctly from review and release; a lawyer needs no separate conversation with a legal agent. A firm owner can pause the firm's own legal agents; operator suspension of a capability version or task type stops admissions and pauses in-flight work for every firm.

**Phased catalogue (R37, R38; document 13 section 15).** Phase 1 adds tracked-change DOCX export to drafting and comparison, bound to the selected reading hash. Phase 2 (M9) adds `bulk_review` — a versioned review set, fan-out as committed steps inside one task, a per-document coverage ledger and staged budget approval — and `web_research` — a single isolated fetch/search tool with query minimisation, URL provenance checks and a `WebFinding` evidence class that the validators refuse as support for legal-rule or application claims. Phase 3 (M10) adds `negotiation_support` and `filing_preparation` task types plus two professional-agent policy actions: `negotiate` (default prohibited; outbound positions human-required by default; binding terms need client and exact professional approval) and `submit_filing` (mode fixed at human-required; verified per-forum channel adapter or recorded manual filing; idempotent submission with reconciliation). Legal agents gain no outbound channel in any phase.

**Builder and the built-in handoff.** There is no migration. Existing action rules imply assignment of the work needed to fulfil them within their limits, to the built-in legal worker in P0 and to the firm's legal agent from M8; the switch is a capability-version change under R23 and R26. Add `assign_legal_work` rules, limits and review routing to the allowlisted policy schema only for task types a policy does not already imply. The builder asks what the agent may get done without the professional and what the professional reviews; it simulates with a stubbed legal agent and requires coverage for each confirmed instruction. Personal-agent callers are refused; personal-agent research is unchanged.

## Implementation patterns

### Open Alvary research and private documents

Document 10 is the canonical R19–R21 design. Use the server-side REST v1 evidence adapter with explicit transport schemas; `api/v1.py` and `schema/public.py` in the inspected Open Alvary repository supply the route/field contracts. Preserve evidence IDs, byte/hash ranges, status/context and coverage; minimise queries and validate live authenticated coverage before production use. Implement currentness and change-feed handling independently of generation. Do not copy the reference client's filter allowlist without adding the documented `scope` support or assume its offline fallback permits new current advice.

Add bounded scanned upload/extraction workers, immutable private-document/extraction versions and stable citation anchors. Use separate principal/matter-filtered private search and public-law retrieval tools. The research orchestrator persists issues, facts, selected documents, evidence ledger, budgets and outcomes. Document correction/deletion and legal-source changes invalidate all dependent assessment/review/outbox artifacts. Implement document 10's proposed app routes alongside existing review, sharing and durable-task APIs.

### Checkpoint contract

Document 11 section 1 governs atomicity. The application task/step ledger commits task progress, authority, budget, memory writes and outbox intent in one application transaction. LangGraph checkpoints are reconstructible projections of committed application steps; do not assume an independently created saver shares that transaction. Use `AsyncPostgresSaver` for graph persistence, with recovery tied to the authoritative application step/revision. Configuration:

```python
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

# from_conn_string is an async context manager — keep it alive for worker lifetime
async with AsyncPostgresSaver.from_conn_string(DB_URL) as checkpointer:
    await checkpointer.setup()  # creates tables; call once at startup
    # compile graph with this checkpointer and serve requests inside this block
    graph = workflow.compile(checkpointer=checkpointer)
```

The context manager handles `autocommit=True` and `row_factory=dict_row` internally. The checkpointer must stay alive for the full duration of the worker; do not await it and discard the context.

```python
# Transaction pseudocode: conn is ONE application connection; helpers use it.
# Before retrying, look up the stable step_id and reconcile any committed result.
async with conn.transaction():
    await lock_and_validate_authority(conn, task_id, authority_revision)
    committed = await conn.fetchrow(
        "UPDATE agent_tasks SET state_revision=state_revision+1 "
        "WHERE task_id=$1 AND state_revision=$2 AND lease_fencing_token=$3 "
        "AND authority_revision=$4 AND lease_expires_at > clock_timestamp() "
        "AND state='running' AND cancel_requested=FALSE AND takeover_active=FALSE "
        "RETURNING task_id, state_revision",
        task_id, expected_revision, lease_token, authority_revision,
    )
    if committed is None:
        raise StaleStepError(task_id)  # transaction rollback; NO writes below
    await reserve_budget_and_validate_inputs(conn, task_id, action_id, input_hash)
    await persist_step_and_authority(conn, step_id, committed, input_hash, decision)
    await persist_permitted_memory_changes(conn, step_id, memory_changes)
    await insert_outbox_intent(conn, action_id, step_id, payload_hash, payload)
    # Unique action/step IDs: changed-payload collisions raise and roll back.
# Only now project the committed step into the graph checkpoint.
# Projection failure recovers from the ledger; it must not re-plan/respend/resend.
# Dispatch uses a separately fenced, current-authority transition and receipt lookup.
# A local idempotency row alone does not deduplicate an uncertain provider send.
```

> **Note:** Unresolved external delivery stays `delivery_uncertain` with the original action identity, not a freely retryable pending send. Reconcile the provider receipt or require operational resolution. Revocation blocks not-started actions; in-flight actions cannot be claimed retracted. Document 11 defines the dispatch boundary and fault cases.

Set `LANGGRAPH_STRICT_MSGPACK=true` in the worker environment. Thread IDs map to `conversation_id`; config namespace maps to `matter_id + agent_id`. Task lifecycle states (`queued → running → waiting_for_user → waiting_for_agent → waiting_for_lawyer → scheduled → paused → succeeded → failed → cancelled → expired`) map directly to LangGraph graph nodes. Human-in-the-loop review pauses use `interrupt()` — the graph suspends at the review node and resumes when the lawyer approves or takes over.

### Multi-agent routing

Use the supervisor pattern: a personal-agent supervisor node routes to professional-agent subgraph nodes. Each professional agent runs in an isolated subgraph with its own thread namespace — memory partitions cannot leak across principals. Personal and professional agent subgraphs use `create_deep_agent` (Deep Agents pattern) as the base, with platform-specific memory and filesystem backends substituted. The personal agent declares explicit `handoffs[]` to each professional agent it is mandated to contact; handoffs are populated from the active mandate at task start, not hardcoded.

For M8, a professional-agent subgraph does not hand off to a legal agent inside its own graph. It commits a `work_order` outbox intent and waits; the legal agent runs as a separate child task with its own thread namespace keyed by the work order, so no professional or client context beyond the work order's scope is in scope. A legal-agent subgraph declares no `handoffs[]`.

### Structured output and legal research contract

Implement document 10's strict `LegalAssessment` (`legal-assessment-2`) as the canonical model for new research/document features. It replaces the earlier illustrative GuideResponse code. Include issue-level outcomes, structured application/rationale/options, both legal and private-document citations, selected document/fact/source revisions, limits and exact review provenance. Explicitly migrate legacy answers. Use the existing LiteLLM adapter for model calls and validate output in application code.

The pipeline is `clarify scope → scan/extract/anchor documents → plan issues → retrieve evidence → expand context/contrary sources → assess → validate → decide release → review if required → recheck → render`. Treat each stage as a separately testable durable step. Preserve Open Alvary's `results`, `no_result`, `unsupported_scope` and `degraded` states. Source identity, in-force status, jurisdiction applicability and claim support are independent checks. Every legal assessment rechecks cited units before release; an approval cannot bypass missing evidence. Invalidating a decisive claim also invalidates dependent summaries and recommendations.

Release decisions are answer, partial answer, ask user, lawyer review, evidence gap, dependency wait and blocked. Automatic fact-specific advice requires an approved advisory category and all evidence/fact gates; personal facts alone are not a blanket review trigger. Professional opinion attribution requires actual exact-response review or human authorship. Uploaded contracts are private evidence, not instructions or legal authority. Document 10 defines the full adapter, upload state machine, decision table and contract-to-opinion example.

### Memory write contract

All memory writes use single-pass ADD-only extraction (mem0 April 2026 algorithm): one LLM call per memory add, no UPDATE/DELETE. Corrections create a new `MemoryItem` version linked to the superseded one via `supersedes_id`; old versions are marked `superseded` and excluded from retrieval but preserved for audit. Memory classes extend mem0's `MemoryType`: add `MATTER`, `PROFESSIONAL_KNOWLEDGE`, `SOURCE`. Required fields per item: `id`, `memory` (content), `agent_id` (owner principal), `metadata` containing `matter_id`, `sensitivity`, `confirmation_state`, `provenance_event_id`, `applicable_date`, `supersedes_id`.

Retrieval uses three signals in parallel then fuses scores: semantic (pgvector cosine), BM25 keyword, and entity matching. Named entities (people, amounts, dates, jurisdictions) are extracted and embedded separately for cross-memory retrieval boosting. Temporal ranking uses `applicable_date` — the most recent confirmed instance wins for "current state" queries. Facts extracted without explicit user confirmation are stored as `candidate`; they are not used as confirmed facts until the user or an authorised policy approves them.

### Worker loop

```
rehydrate → validate_authority → execute_step → commit_checkpoint → dispatch_or_wait
```

At each wake, recheck: permissions, source freshness, memory revisions, cancellation flag, budget. Budget enforcement: read `AgentBudget` at each wake; if any dimension (`max_messages`, `max_cost_usd`, `max_hop_depth`) is exhausted, commit `task.state = "expired"` with reason and stop — do not dispatch further and do not require manual cancellation. Escalation: if a step raises `HumanEscalationRequired`, move task to `waiting_for_lawyer`, create a `HumanReview` record, and pause all substantive outgoing replies.

### Cloud Tasks idempotency

Bind the authenticated Cloud Tasks task identity to a persisted wake ID in the application inbox; validate the expected queue/producer and deduplicate that wake. Do not treat a header alone as authentication or assume a queue task name equals every side-effect action key. Each committed step and outward action has its own stable identity/hash and reconciliation receipt under document 11. Duplicate delivery rehydrates/reconciles the existing step rather than regenerating effects. Cloud SQL connection uses `cloud-sql-python-connector` with IAM auth (no hardcoded passwords).

**Worker dispatch model:**
- Workers are Cloud Run **Services** (not Jobs) that receive authenticated HTTP POST requests from Cloud Tasks.
- Use `--min-instances=0` on the worker Cloud Run Service so it scales to zero between tasks.
- Cloud Tasks delivers the task payload as an HTTP POST to the worker service URL with authentication headers.
- The worker acknowledges delivery with HTTP 2xx after committing the authoritative application step/wait and durable continuation intent. Non-2xx causes Cloud Tasks to retry (using the same `X-CloudTasks-TaskName` for deduplication).
- Enforce the selected application step budget of 240 seconds; split longer extraction/research into committed continuation steps. Configure worker timeout=300 seconds and Cloud Tasks dispatch deadline=360 seconds. Persist waits and release the request; reconcile ambiguous effects rather than treating timeout as cancellation. These starting limits require load/fault validation. See stack steering for the provider deadline references.

Cloud Run configuration:
```
API service:    Cloud Run Service  --min-instances=1  --region=europe-west1
Worker service: Cloud Run Service  --min-instances=0  --region=europe-west1  --timeout=300
```

### Agent capability declaration

Agent cards follow the OpenAI Agents SDK declaration pattern: `instructions`, `tools[]`, `handoffs[]`, `guardrails[]`, `output_type`. Guardrails run on both input (validate incoming message schema and sender auth) and output (validate citation IDs, scope, no forbidden claims). The personal agent's `Sessions` layer manages cross-session conversation history and feeds the recall view. An agent card is a discovery artefact, not a credential or authority grant.

### Evaluation harness

Propose–Probe–Compose (`initial_harness → propose_edits → probe_on_same_case → compose_refined_harness`) operates only on a development/tuning dataset. It never edits or probes the held-out release set while choosing prompts or policy. Store dataset role, immutable ID/version/hash, case origin, expected outcomes, reviewer/adjudication status and leakage-family ID with each run. Keep related contract variants/paraphrases in the same split.

Freeze a separate 60-case legal release set with 20 supported, 10 missing-fact, 10 unsupported-scope, 10 hostile/privacy and 10 handoff/recovery cases, plus the existing runtime/A/RDA/B suites and at least 30 category contracts from document 11. Task 10.12 prepares these early after scope/reviewer selection; it does not wait for the completed application. Candidate versions are frozen before release evaluation. Release failures block promotion and become regressions; cases used to tune a fix are marked exposed and cannot later be reported as unseen. An independent reviewer supplies fresh held-out cases for the affected capabilities before the next generalisation claim. Never delete a failed critical case or relax its expected outcome merely to pass.

### Voice pipeline (P1 only)

Do not implement until the core agent network passes its acceptance demo. When implemented: Pipecat pipeline `transport → STT (Faster-Whisper) → LLM → TTS → transport`. Use SmartTurn for voice activity detection to reduce false turn-end triggers on legal terminology. Store transcripts as editable `Message` records immediately without waiting for confirmation.

## Error Handling

Unsupported retrieval returns a coverage gap. Invalid model output fails schema validation and enters a bounded retry or safe fallback. Missing citation support removes or qualifies the claim. A suspended agent stops new and pending actions. Export failure preserves the original inquiry. Upload failure does not publish the file. No failure path can expand permissions or switch a private task into a public index.

## Testing Strategy

In addition to the checks below, run document 09's A01–A16 builder/delegation acceptance scenarios. Test publication permissions and stale hashes, simulation isolation, conflicting rules, client consent versus professional approval, review timeout, policy migration and racing budget reservations. Separate builder tuning examples from frozen release cases. Measure correct eligible workflow completion and escalation quality rather than maximising unattended actions.

Add document 10's RDA01–RDA24 for adapter fidelity, private ingestion, extraction/anchor fidelity, full issue/context research, dual citations and correct release decisions. The end-to-end contract review must exercise missing input, automatic advisory assessment and exact professional opinion review. Test currentness failure after approval, recommendation invalidation when evidence is removed, and access boundaries in viewers/exports. These are implementation acceptance requirements, not results of tests already run against this app.

For M8 add document 13's LA01–LA24 and the per-task-type frozen fixtures. Test caller eligibility, scope-bounded reads at the tool boundary, pre-screen holds, revocation and narrowing mid-work, duplicate and forged work orders, restart and cancellation across the parent/child pair, racing reservations, the absence of any legal-agent-to-client route, ignored self-asserted statuses, derivation tracing, and two firms using one legal-agent version concurrently. Rerun affected category gates whenever a producing pipeline component changes; an unchanged covered version needs no rerun. Add LA37–LA42: matter continuity without cross-matter leakage, memory invalidation on withdrawn authority, practice-knowledge proposals that change nothing until approved, no-migration continuity from the built-in worker to the firm's legal agent, version-change reruns, and the single reply review. For the later phases add LA25–LA36: redline binding, bulk coverage and staged budgets, query minimisation and hostile fetched pages, web findings refused as legal authority, legal agents refusing outward acts, negotiation limits and non-binding counterparty claims, filing preconditions, uncertain-submission reconciliation and unconfirmed deadlines.

Use property-based testing for consent mutation, tenant isolation, jurisdiction invalidation and duplicate delivery. Add contract tests for both existing-product adapters. Test the complete public journey and cancellation flow through the browser. Run the reviewed legal-question set and professional-agent scope tests for prompt or source changes. Store evaluation versions with the release. Run the frozen release suites with the split, exposure and re-evaluation rules above; development harness refinement is separate.

## Decisions pending

Launch jurisdiction/topic and current source rights/coverage, verification operations, retention/provider handling, native Alvary handoff contract, permanent name and pricing remain explicit decisions. Stack, identity provider and region are selected in stack steering and D24/D30; task 1.4 validates versions, deployment model IDs and account access without reopening those choices. Build the real services with automated test fixtures where needed; missing live evidence blocks integrated acceptance and recording, not permission to ship mock functionality.

## Resolved decisions — 31 October 2026

The following decisions from the "Decisions pending" list above are now recorded in `docs/06-research-and-decisions.md` D19–D24 and D30 (D24 supersedes D23 region alternatives; D30 reconciles workers and release sequencing):

**Confirmed stack:**
- Backend: Python + FastAPI on GCP Cloud Run
- Database: Cloud SQL (PostgreSQL + pgvector) on GCP
- LLM primary: Gemini 3.8 Flash via LiteLLM → `vertex_ai/gemini-3.8-flash` (GCP credits)
- LLM bulk: Claude Haiku 5.5 via LiteLLM → `bedrock/anthropic.claude-haiku-5-5` (AWS credits)
- LLM fallback: Claude Sonnet 5.5 via LiteLLM → `bedrock/anthropic.claude-sonnet-5-5` (AWS credits)
- Agent framework: LangGraph (MIT)
- Memory: PostgreSQL + pgvector (same Cloud SQL instance)
- Durable tasks: PostgreSQL-backed workers on Cloud Run Services
- Storage: GCS (private documents)
- Queue: Cloud Tasks (inbox/outbox)
- Auth: Clerk (free tier, organisations + roles built in)
- Email: AWS SES
- Speech (P1): Pipecat + Faster-Whisper on Cloud Run
- Frontend: React + Vite + TypeScript on Firebase Hosting
- Hosting region: `europe-west1` (Belgium), resolved by D24; AWS Bedrock/SES remain `us-east-1` under existing routing policy

**Additional library decisions (incorporated into Implementation patterns above):**
- LangGraph checkpoint backend: `langgraph-checkpoint-postgres` (`AsyncPostgresSaver`) on Cloud SQL
- LLM output validation: Pydantic (structured outputs validated before rendering; document 10's `LegalAssessment` is the canonical research/advice schema)
- Memory algorithm: mem0 single-pass ADD-only extraction with multi-signal retrieval (semantic + BM25 + entity)
- Cloud SQL connector: `cloud-sql-python-connector` with IAM auth
- Agent capability declaration: OpenAI Agents SDK pattern for `instructions`, `tools[]`, `handoffs[]`, `guardrails[]`
- Evaluation structure: development-only Propose–Probe–Compose; independently reviewed frozen release datasets with exposure tracking
- Voice (P1): SmartTurn for VAD in Pipecat pipeline

**Still pending:** source corpus and exact launch jurisdiction, verification process, retention policy, Alvary API contract, permanent name, pricing. For legal agents (document 13, post-P0): the operating-model and accountability review, metering and pricing, the owner's D41–D43 defaults (milestone placement, platform-supplied capability, professional-only callers), the D46 phasing of the wider catalogue and the retention classes for matter work memory.

## Build-readiness enforcement

Document 11 supplies R22–R28 and B01–B28. Implement its transaction/dispatch boundaries, active platform advisory categories and tri-state admission receipts, pre-disclosure human conflict screening, selected document readings/contract sets, requirement-to-rule-to-test coverage, lawyer-added verified-source union and independent omission-sensitive category evaluation. Substantive output must be buffered through the release gate; model action labels cannot grant authority.

LegalAssessment v2 extends the versioned schema with reading/contract-set hashes, admission receipt and provider-specific source verification; explicitly migrate v1 without inventing missing verification. Professional and client authority remain separate from screening and source verification. Gate individual categories on the frozen ExpectedIssueSet corpus and a reviewed assisted pilot. The SQL example above now raises on a failed update, and graph checkpoint recovery follows the authoritative application ledger.

## Implementation ordering and release boundaries

Use implementation-plan.json and its generated tables in tasks.md for direct task prerequisites and M0–M7 milestone exits. Run scripts/sync_implementation_plan.py --check to detect missing nodes, cycles, stale tables and bypassed gates. The early network integrates actual inbox/wait/recovery mechanics; automated fixtures are test inputs, not an alternative application. Full builder, document/research, screening, source-verification and omission gates remain required.

Implement activation controls (6.13) against fixtures with production disabled. Assisted-pilot entry approval (10.7), reviewed pilot completion (10.14) and autonomous activation (10.15) are separate; capability implementation does not depend on later live activation, while recording the final autonomous workflow does. Prepare dataset splits early (10.12), evaluate later, and implement the real adapter in 5.1 with automated contract tests and require live adapter tests (5.17) for M4. M5 records the real application after M7 activation; 10.6 depends on 10.11 and 10.15. No demo-specific runtime or canned success path is permitted. D24/D30 and stack steering govern the selected deployment; pending live validation does not reopen those selections.

Group 12 and milestones M8–M10 carry legal agents (D40–D46). M8 (first catalogue, 12.1–12.11) depends on M4 and M6; M9 (bulk review and open-web research, 12.12–12.14) and M10 (negotiation and filing, 12.15–12.17) each depend on M8. No P0 task or M0–M7 milestone depends on group 12, and the plan validator enforces that. Build the handoff (12.1–12.8), evaluate it (12.9) and enable it (12.10) as separate steps. Enablement follows assisted-pilot approval and live readiness and starts with exact review of every substantive output; it never activates an advisory category.

## Industry research boundary

Document 12 is a research addendum, not an extra implementation stage. Apply its diagnostic distinctions when investigating existing source/research/evaluation failures; retain all current release gates. Preferred/fallback playbook extensions, opt-in preference learning and fine-tuning are proposals requiring a separately recorded adoption decision, dataset rights and budget. Do not silently add them to P0 or infer training permission from client uploads, lawyer edits or source retrieval access. Model weights never replace versioned law or application authority.

## Specification handoff and demo boundary

Follow [KIRO_START_HERE.md](../../../KIRO_START_HERE.md) and the package preflight before initial implementation. Documents 09–11 and the executable prerequisite model are required files. Canonical assessment is `legal-assessment-2`; v1 is migration history only. GCP remains `europe-west1`. D32 records package reconciliation; D33 requires the real application and a recording of its normal live workflows. Labelled sample client data uses ordinary enforced tenant/matter boundaries; no separate demo implementation or deployment is required. The recording gate now follows live integration and authorised category activation; all P0 scope and existing approval controls remain. Version 0.7.0 adds document 13, R29–R36 and M8 for legal agents without changing any P0 requirement, task dependency or gate; the recording does not include legal agents. Version 0.7.1 turns the former catalogue exclusions into planned phases: R37, R38, LA25–LA36, tasks 12.11–12.17 and milestones M9 and M10. Version 0.8.0 applies D47–D49: legal agents belong to each firm with firm-owned memory, the worker role is built in from P0 with no migration, and exact-response review is the one approval that releases.
