# Implementation Plan: Multi-Agent Legal Network

## Overview

Implement the Recourse as a multi-agent legal network connecting people seeking legal help with verified professional lawyers through persistent, memory-enabled AI agents. The platform is built on a React + Vite frontend, FastAPI on Cloud Run, and Cloud SQL (PostgreSQL + pgvector), with LangGraph for durable agent orchestration and mem0 for long-term memory. Task groups organise ownership and subject matter, not execution order. Follow the explicit prerequisites and M0–M7 milestone exits below. Build and integrate the real application incrementally while preserving every P0 requirement; record it only after the required live checks and release gates. Group 12 and milestones M8–M10 add legal agents after P0 (R29–R38, document 13). Each lawyer or firm owns its legal agents and the platform supplies and runs the capability; in P0 the same worker role is filled by the built-in legal worker, the document 10 pipeline, so no P0 task changes and no owner migration exists. The phases are the first catalogue in M8, bulk review and open-web research in M9, negotiation and filing through the professional agent in M10. They are a design commitment, not implemented or enabled, and no P0 task or M0–M7 milestone depends on them. The December 4 2026 submission target is a planning constraint, not evidence that release gates can be skipped or that capacity is sufficient.

Status: `[x]` means accepted with prerequisite evidence; `[-]` means implementation or validation is in progress. Locally tested work remains in progress while deployment or integration prerequisites are unfinished. `backend/README.md` records implementation evidence and remaining gates; local tests do not establish live service, legal-quality, pilot or release acceptance.

## Tasks

- [ ] 1. Foundation
  - [ ] 1.1 **[Owner: Ijidai | Gate: before real legal content/evaluation]** Select and approve one topic/jurisdiction after source and rights inventory; appoint qualified reviewers and define the advisory scope. Purely synthetic protocol/adapter fixtures may be built independently; they cannot activate a legal category. Trace R01, R03 and R23.
  - [x] 1.2 Read KIRO_START_HERE.md, run the package preflight with the expected handoff version, review the complete product foundation in Kiro and record actual tool use from this point onward. Report the resolved project root and any missing/mismatched paths before implementing.
  - [ ] 1.3 Verify the authenticated deployed Open Alvary API, entitlements and live coverage against the inspected contract; record discrepancies and evidence. Repository inspection is already done and does not complete this task. Native Alvary handoff is a separate conditional P1 task (11.6), not a blocker for P0 manual export. Trace R19.
  - [x] 1.4 Adopt the recorded stack: React/Vite, FastAPI, Clerk and dedicated Cloud Run worker Services in europe-west1. Pin compatible packages, implement configuration/capability checks and document model ID/region/account-access checks. Do not reopen selected providers/region; actual credentialed smoke-test evidence is required by 10.11 before live release.
  - [ ] 1.5 Set up the real application deployment, CI, private worker invocation, secrets and logging under the selected stack. Use ordinary tenant/matter permissions to isolate labelled sample data from unrelated client data; no separate demo implementation or account is required. Test doubles remain confined to automated tests and action-free builder simulation. Keep autonomous categories inactive until authorised activation. Trace R15.
  - [ ] 1.6 Initialise a public GitHub repository; confirm MIT licence is visible in the About section; confirm `.kiro` is NOT in `.gitignore`.
  - [ ] 1.7 Record Kiro usage evidence continuously: spec changes, hooks fired, steering effects, design discoveries. This write-up is required for submission.

- [ ] 2. Identity and private record
  - [ ] 2.1 Implement authentication, resource ownership and professional role assignments. Trace R02.
  - [ ] 2.2 Implement inquiry, facts, corrections, revisions and resume behaviour.
  - [ ] 2.3 Test wrong-owner and wrong-tenant access, including direct object identifiers.
  - [ ] 2.4 Build mobile entry, coverage and private summary screens. Trace R01 and R02.

- [ ] 3. Persistent identities and durable execution
  - [ ] 3.1 Create separate persistent personal, lawyer and firm agent identities with principals and versioned cards. Trace R09 and R10.
  - [ ] 3.2 Implement authenticated message inboxes, typed envelopes, deduplication and correlated peer threads.
  - [ ] 3.3 Implement durable task states, plan versions, checkpoints and pending action receipts. Trace R12.
  - [ ] 3.4 Implement event and timer wakes without model polling loops.
  - [ ] 3.5 Add worker leases, fencing, revision conflicts and crash recovery.
  - [ ] 3.6 Implement budgets, hop limits, pause/resume, cancellation propagation and late-message handling. Verify budget-exhaustion moves task to terminal/waiting state without manual cancel (R12).
  - [ ] 3.7 Prove browser closure and worker restart preserve the task without duplicate delivery.
  - [ ] 3.8 Implement document 11's atomic guarded application-step ledger; require successful UPDATE RETURNING before budget/memory/outbox mutations, recover graph projections, fence dispatch and reconcile uncertain provider delivery. Trace R22.

- [ ] 4. Long term memory
  - [ ] 4.1 Implement profile, matter, task and professional-knowledge partitions with provenance. Trace R11.
  - [ ] 4.2 Store extracted/inferred facts in candidate state; require user confirmation before treating as active (R11).
  - [ ] 4.3 Build permission-filtered retrieval and bounded context assembly.
  - [ ] 4.4 Implement user memory inspection, correction, dispute and forgetting controls.
  - [ ] 4.5 Track dependency invalidation for summaries, embeddings, drafts and queued actions.
  - [ ] 4.6 Test new-session recall, cross-matter isolation, peer memory poisoning and stale-checkpoint resurrection.

- [ ] 5. Evidence and guidance
  - [ ] 5.1 Implement document 10's real server-side REST adapter, including authentication, transport filters, evidence identities/currentness and explicit failure states. Use fixtures in automated contract tests only; execute authenticated deployed-service checks in 5.17. Missing credentials block live validation and recording, never trigger a canned runtime fallback. Trace R03 and R19.
  - [ ] 5.2 Implement jurisdiction-filtered retrieval and structured generation with isolated development cases. Real legal tuning starts only after 1.1 and the dataset split/freeze in 10.12; release holdouts are never prompt-development examples.
  - [ ] 5.3 Implement citation resolution, source viewer, stale-source status and bounded abstention.
  - [ ] 5.4 Add correction and jurisdiction-change invalidation tests.
  - [ ] 5.5 Review development questions with a qualified legal reviewer using the approved scope and development split; preserve independent frozen release cases from 10.12.
  - [ ] 5.6 Build bounded private PDF/DOCX/page-image uploads, quarantine/scanning and isolated extraction/OCR with explicit partial/error states. Trace R20.
  - [ ] 5.7 Persist document/extraction versions, clause/page/paragraph/table anchors, material confirmations and missing-schedule coverage; enforce private retrieval permissions. Trace R20.
  - [ ] 5.8 Implement issue plans, minimised legal queries, definitions/exceptions/contrary-authority research and bounded coverage/stop criteria. Trace R19 and R21.
  - [ ] 5.9 Implement LegalAssessment, the evidence ledger and dual document/legal citations, fact application, useful options and opinion drafts; migrate earlier response shapes explicitly. Trace R21.
  - [ ] 5.10 Implement the seven release outcomes and ordered input/evidence/advisory gates; support automatic fact-specific assessment and required professional review. Trace R21.
  - [ ] 5.11 Build private/legal evidence viewers and clause-review/opinion presentation with honest provenance, partial coverage and proposed wording. Trace R20 and R21.
  - [ ] 5.12 Add currentness checks before release and durable source-change cursors; invalidate dependent assessments/reviews/actions on document, fact, source or policy change. Trace R19–R21.
  - [ ] 5.13 Implement AdvisoryCategoryVersion and AdviceAdmissionDecision, concrete notice/options template, tri-state fact/view/source predicates and request/output boundary validation; buffer substantive output. Trace R23.
  - [ ] 5.14 Implement revision detection, selected DocumentReadingVersion and ContractSetVersion, alternative anchors, view confirmation and same-file/different-reading invalidation. Trace R25.
  - [ ] 5.15 Implement lawyer-added source candidates, verification/rights/expiry, private source viewers and provider-specific LegalCitation union with exact-review dependency. Trace R27.
  - [ ] 5.16 Integrate category admission, screening references, reading/source verification revisions and mixed-issue dependencies into LegalAssessment v2, review hashes and release/export checks. Trace R23–R25 and R27.

  - [ ] 5.17 Execute the authenticated live adapter/currentness/change-feed contract tests prepared in 5.1 against the verified service; reconcile results with 1.3 and publish readiness evidence for 10.11. Trace R19.

- [ ] 6. Profiles and agents
  - [ ] 6.1 Implement profile draft, verification, publication, expiry and discovery filters. Trace R04.
  - [ ] 6.2 Implement versioned agent configuration and action-free preview. Trace R05.
  - [ ] 6.3 Implement identity disclosure, approved FAQs, structured intake and escalation.
  - [ ] 6.4 Test malicious user instructions and injected document content.
  - [ ] 6.5 Implement agent pause, suspension and immediate effect on queued work.
  - [ ] 6.6 Implement immutable delegation policies and workflow versions with four action modes, source/fact conditions, review routing, disclosure scope and explicit limits. Trace R16.
  - [ ] 6.7 Implement the policy gate and authority receipts for protected reads, model calls and dispatch; reserve task/aggregate budgets atomically. Trace R16.
  - [ ] 6.8 Build the conversational creator: desired-work question, focused follow-ups, confirmed requirement provenance, live draft, unresolved choices and chat refinement. Trace R17.
  - [ ] 6.9 Add isolated client/peer simulations with stubbed effects, behavioural diffs and failed-scenario publication blockers. Trace R17.
  - [ ] 6.10 Add individual/firm editor, publisher and reviewer permissions; publish exact tested hashes explicitly with verification/professional sign-off and revision checks. Trace R17.
  - [ ] 6.11 Implement conversational revisions, immediate restrictions and controlled migration/rollback without increasing existing task authority. Trace R16 and R17.
  - [ ] 6.12 Implement BuilderRequirement dispositions, requirement-to-rule/assertion coverage, positive/negative tests, independent expected outcomes and publication blockers/stale dependency hashes. Trace R26.
  - [ ] 6.13 Implement and fixture-test category activation/suspension permissions, gate evidence checks and firm narrowing; reject unspecified/fixture jurisdictions for live use. Keep production inactive. This builds the controls only; 10.15 performs authorised activation after the assisted pilot. Trace R23 and R28.

- [ ] 7. Peer collaboration and human participation
  - [ ] 7.1 Implement bounded mandates with plain-language plan, named recipients, shareable facts and stop rules. Trace R13.
  - [ ] 7.2 Integrate the real application inbox protocol using one personal and two separate professional principals with actual persistence, credentials, mandates, review state and worker recovery. Test accounts may supply sample data during development; no canned peer handlers count as functionality. Full published professional behaviour is integrated in 8.7–8.11.
  - [ ] 7.3 Implement real typed service/research/review handlers, clarification and attributed results. Test doubles may exercise failure cases in tests only. Substantive professional execution requires screening, builder publication and research integration in 8.7–8.11; incomplete capabilities remain explicitly unavailable.
  - [ ] 7.4 Allow safe in-scope follow-up without repeated user approval; stop for new sensitive disclosure.
  - [ ] 7.5 Implement exact-response lawyer review and human takeover. Trace R14.
  - [ ] 7.6 Reject forged senders, unauthorised third-party delegation, loops and exhausted budgets.
  - [ ] 7.7 Expose My agent, Active work, Memory, Network activity and Approvals views.

- [ ] 8. Consent and professional help
  - [ ] 8.1 Implement immutable share package, manifest and recipient-specific approval. Trace R06.
  - [ ] 8.2 Implement consent expiry, payload mutation checks and withdrawal for future access.
  - [ ] 8.3 Implement idempotent consultation request, outbox dispatch and delivery receipt.
  - [ ] 8.4 Implement professional inbox and response state. Trace R07.
  - [ ] 8.5 Test duplicate confirmations, timeouts, callbacks and changed recipients.
  - [ ] 8.6 Complete P0 manual export with recipient/source rights, exact artifact revisions and truthful status. Native Alvary integration remains conditional P1 under FR14/task 11.6; do not block P0 on that destination API.
  - [ ] 8.7 Complete document 09's workflow with autonomous explanation, strategy-review exception, durable wait, exact release, final client package approval and professional consultation decision. Exercise direct and two-firm entry. Trace R18.
  - [ ] 8.8 Verify no-response, rejection, correction, reviewer revocation, policy changes, uncertain delivery, cancellation and restart branches. Trace R16 and R18.
  - [ ] 8.9 Complete document 10's contract-to-opinion workflow, including recipient-approved professional review, version-bound release, source checks after waits and a corrected-document restart. Trace R20 and R21.
  - [ ] 8.10 Implement recipient-specific human conflict screening, minimal package consent, owner-scoped pre-screen upload hold, restricted intake and separate substantive consent; re-screen on party/scope changes. Trace R24.
  - [ ] 8.11 Demonstrate one services-contract journey with selected revisions, an independently released eligible finding, held strategy, screening, lawyer-added authority, exact review, restart and invalidation. Trace R22–R28.

- [ ] 9. Connections and operations
  - [ ] 9.1 Implement professional connection request, acceptance, decline and blocking. Trace R07.
  - [ ] 9.2 Verify connections expose no private client data.
  - [ ] 9.3 Implement profile reports, support-purpose access and data requests. Trace R08.
  - [ ] 9.4 Approve retention classes, provider handling and incident procedures before real-user pilot.

- [ ] 10. Release and evidence
  - [ ] 10.1 Run the reviewed 60-case initial legal evaluation plus 24 memory, peer, runtime and human-control scenarios; record limitations.
  - [ ] 10.2 Complete mobile, keyboard, screen-reader and low-bandwidth journey review.
  - [ ] 10.3 Verify no critical source, isolation, consent or external-action failures remain.
  - [ ] 10.4 Prepare the public open-source repository, deployed functional application URL and truthful Kiro write-up. Verify the URL serves the actual evaluated app with live integrations, not a demo-specific build.
  - [ ] 10.5 Recheck Kiroween rules and category fit; disclose pre-existing services and outside contributions.
  - [ ] 10.6 Record the real deployed application for a public YouTube video under three minutes after 10.11 and 10.15. Show actual document upload/research/citations, conversational creation, independent agent exchange, cross-session memory, real worker restart, autonomous eligible output and human review. Use labelled sample matters and consenting verified professionals through normal permissions; no canned outputs, mock adapters, simulated clocks or approval bypasses. Retain redacted build/configuration and task/request/receipt evidence. Trace R15.
  - [ ] 10.7 Obtain product and professional approval to enter the assisted real-user pilot, after evaluation, live API/model access, professional verification and data-handling gates. Automated substantive release remains disabled; all substantive pilot outputs receive exact human review. Trace R08 and R28.
  - [ ] 10.8 Run A01–A16 in addition to the 60 legal and 24 memory/runtime scenarios; freeze release cases separately from builder tuning examples. Trace R16–R18.
  - [ ] 10.9 Validate the implemented individual/firm conversational builder, action-free simulation feature, explicit publication and autonomous/review decision paths in controlled integration tests; report eligibility, completion, escalation and cost. Pre-activation tests cannot release unreviewed advice to real users. The final recording in 10.6 repeats the live permitted workflow after activation. Trace R17 and R18.
  - [ ] 10.10 Run RDA01–RDA24 in addition to existing suites; evaluate material issues missed, contrary evidence, anchor fidelity, recommendation support and release-decision quality. Trace R19–R21.
  - [ ] 10.11 Record live readiness evidence: deployed corpus schema/entitlements/coverage, published anchors/currentness, permitted reuse, reviewed launch questions, selected provider model IDs/region/account access, identity and notification smoke tests. Resolve blocked capabilities before full integration acceptance, pilot approval and recording; fixtures and configured model names are not evidence. Trace R19 and R28.
  - [ ] 10.12 Prepare datasets early after 1.1: separately version development cases, owner simulations, frozen 60-case legal release set, runtime/A/RDA/B suites and at least 30 category contracts with independently checked ExpectedIssueSets. Freeze split/family IDs, thresholds and exposure rules before legal tuning; later release tasks execute these datasets. Trace R28.
  - [ ] 10.13 Run B01–B28 alongside existing suites; include stale-lease rollback, graph projection crash, model misclassification, pre-screen disclosure, tracked deletions, instruction traceability and source-rights expiry. Trace R22–R28.
  - [ ] 10.14 Run and complete the authorised assisted pilot with exact review of substantive outputs; record disagreements, corrections, incident handling and rerun evidence for affected frozen gates. Completion recommends or rejects readiness; it does not itself activate autonomous release. Trace R23 and R28.

  - [ ] 10.15 Obtain exact authorised category release approval and activate only categories with current passing evaluations, live coverage/rights and assisted-pilot evidence; record version-bound activation, rollback/suspension controls and post-release monitoring. Test success or recording needs cannot grant this authority. Trace R23 and R28.

- [ ] 11. Deferred work
  - [ ] 11.1 Additional jurisdictions and topics after source gates.
  - [ ] 11.2 French, Portuguese and Spanish after language evaluation.
  - [ ] 11.3 Push-to-talk and speech playback after provider testing.
  - [ ] 11.4 Permissioned matter referrals and calendar integrations.
  - [ ] 11.5 Billing or payments only after business-model and professional review.

  - [ ] 11.6 Enable native Alvary workspace handoff only after its destination identity/permission/API contract is verified and separate P1 approval is recorded; preserve P0 manual export. Trace FR14.

- [ ] 12. Legal agents and professional coordination (post-P0, milestones M8–M10)
  - [ ] 12.1 Provision legal-agent instances of type `legal` owned by each verified, published lawyer or firm principal, running a platform-supplied capability version, with versioned cards (owner, supplier, task types, capability version, enabled scopes) and the versioned task-type catalogue with draft/evaluated/enabled/suspended states. Keep separate identities, credentials, inboxes and memory per firm; no client-facing channel; visible inside the owning firm only. Add firm-owner pause and operator suspension of a capability version. Refuse firm-supplied or external capabilities. Trace R29 and R36.
  - [ ] 12.2 Implement LegalWorkOrder revisions and the typed `work_order` / `work_order_update` messages alongside the existing clarification, update, result, cancel, receipt and error types. Each work order creates exactly one child durable task (owner: the firm's principal; executor: the firm's legal agent) on the guarded step ledger, with idempotent dispatch, bounded clarification, pause/cancel/expiry propagation and inert late results. Legal agents cannot assign onward. Trace R30.
  - [ ] 12.3 Implement the `assign_legal_work` policy action with the four action modes and the inherited-authority gate: matter-scoped input scope with a recorded manifest of versions used, client authority, current screening grant, selected readings/contract sets and policy version, evaluated before every protected read, model call and dispatch with an AuthorityDecision bound to the work-order revision. Revocation and narrowing block immediately; later broader policy never enlarges a running work order; pre-screen material stays unreadable. Implement firm-owned memory under document 13 section 16: matter work memory in scope by default on the same matter and never across matters or firms, owner-approved practice knowledge with agent proposals that change nothing until approved, invalidation on withdrawn authority, and inspect/correct/remove controls. Trace R29 and R31.
  - [ ] 12.4 Build the legal-agent runner for the first catalogue (legal research, document review, document summary, document comparison, drafting, citation check) on the shared Open Alvary adapter, private-document/reading services, LegalAssessment v2 and validators. Return versioned LegalWorkProduct revisions with inputs used, evidence, validation results, limits and explicit partial/failed outcomes. No second evidence or citation contract. Trace R30, R35 and R36.
  - [ ] 12.5 Reserve each work order's budget atomically from the instructing owner's task and aggregate allowances; attribute every model/tool call to owner, matter, parent task, work order, legal-agent version and task type; release unused reservation on close; keep work-order messages off the client's mandate message, cost and hop allowances; enforce concurrency limits and circuit breakers. Trace R33.
  - [ ] 12.6 Keep work product private to the instructing professional and route every client-bound artifact derived from it through the existing policy mode, reply scope, category admission, citation/currentness validation, screening, exact-response review, client package authority and fenced dispatch. Record derivation links and AI-preparation attribution; ignore statuses asserted by a legal agent; bind evaluation evidence to the producing pipeline version so an unchanged covered version keeps automatic release and a changed or never-evaluated one is exact-reviewed. Present the exact reply beside its work product and evidence in one review; that exact-response review is the only approval that releases, and returning work for rework is feedback that approves nothing. Trace R32.
  - [ ] 12.7 Build the professional Legal work view and the professional agent's reporting: instruct through conversation, inspect work orders (inputs, authority, stage, waiting reason, deadline, budget), answer clarifications, steer, pause, resume, cancel, extend, return for rework and take over, each revalidating current authority. Reports distinguish delivered, reviewed and released. Trace R34.
  - [ ] 12.8 Replace the built-in legal worker with the firm's legal agent behind the same handoff, with no owner migration: existing action rules keep implying the work needed to fulfil them, and the switch is handled as a capability-version change that stales affected simulations and reruns affected gates without enlarging authority. Extend the conversational builder, simulation and requirement coverage with `assign_legal_work` rules for task types a policy does not already imply, asked in the owner's terms (stubbed legal agent in simulation). Add the substantive-content tracing check on client-bound output, fulfilment of peer research/review requests through the firm's legal agent and refusal of personal-agent callers. Trace R35, R17 and R26.
  - [ ] 12.9 Prepare and run LA01–LA25, LA37–LA42 and independently checked frozen fixtures per task type, including tracked-change export, alongside the existing suites; rerun the affected category gates for any changed pipeline component; keep development and release data separate and report limits. Passing here does not enable legal agents. Trace R36.
  - [ ] 12.10 Record authorised enablement per task type, jurisdiction/source scope and legal-agent capability version for verified published professional agents, after 12.9, assisted-pilot approval (10.7), live readiness (10.11) and a recorded review of the operating model and accountability for AI work product. Automatic release always needs 10.15 activation whose evidence covers the producing pipeline version; this task does not grant it. Any task type, category or changed version without covering evidence runs under the assisted-pilot rule: every substantive client-bound output receives exact human review. Provide suspension and monitoring. Trace R36.
  - [ ] 12.11 Add tracked-change export to the first catalogue as an output of drafting and document comparison: a DOCX with tracked insertions, deletions and comments generated from a selected reading and bound to its hash. Proposed changes never become the selected reading or the operative text by themselves, unsupported features are disclosed, and the file is private work product that leaves the firm only through the existing gates. Trace R37 and R25.
  - [ ] 12.12 (Phase 2, M9) Implement the `bulk_review` task type over a versioned review set: every document under the same manifest authority, work split into committed steps inside one legal work task (no onward assignment), a per-document coverage ledger with read, partial, failed and unread states, labelled sampling, a cost estimate before start and staged budget approvals. No set-level conclusion from partial coverage. Trace R37.
  - [ ] 12.13 (Phase 2, M9) Implement the `web_research` task type through one governed web-research tool: isolated fetching with no credentials, minimised queries with no private bytes or identifiers, URLs only from search results or an authorised firm member, never from documents, messages or fetched pages. Store results as WebFinding evidence (URL, retrieval time, content hash, rights) that is untrusted data, is never legal authority and needs R27 source verification plus exact review before any legal reliance. Trace R37.
  - [ ] 12.14 (Phase 2, M9) Run LA26–LA30 and frozen fixtures for bulk review and open-web research, then record separate enablement per task type, scope and capability version under the same conditions as 12.10. Client-bound content relying on a web finding always receives exact human review. Trace R36 and R37.
  - [ ] 12.15 (Phase 3, M10) Implement negotiation: the `negotiation_support` task type (positions, concession analysis, redlines, counter-proposal drafts, analysis of counterparty replies) and the professional agent's `negotiate` policy action. Require a recorded engagement and a client NegotiationAuthority naming counterparty, objectives, limits, excluded terms and lifetime. Each outbound position is human-required by default; accepting, settling, waiving or binding needs the client's specific approval and exact professional review. Counterparty messages are untrusted data. The legal agent never communicates externally. Trace R38.
  - [ ] 12.16 (Phase 3, M10) Implement filing: the `filing_preparation` task type (filing package, forms, bundles, checklist) and the professional agent's `submit_filing` action, always human-required. Require a recorded engagement, the client's authorisation of the exact filing, a professional's exact-package approval, professional-confirmed forum, deadline and fees, and a verified channel adapter for that forum or a person's manual filing with a recorded receipt. Agent-computed deadlines are candidates; payment is separate authority; submission is idempotent and uncertain delivery is reconciled, never resent. Trace R38.
  - [ ] 12.17 (Phase 3, M10) Run LA31–LA36 and fixtures for negotiation and filing, then record enablement per jurisdiction, forum and channel after first enablement (12.10), a period of reviewed operation without a critical incident and an operating-model review of who may negotiate and file and how AI assistance must be supervised and disclosed. Trace R36 and R38.

## Notes

- Document 12 offers research diagnostics for existing tasks and separately labelled future proposals. It adds no tasks, dependency edges or activation gates; do not begin fine-tuning or preference-learning implementation without an adopted scope/data/budget decision.

- Follow [KIRO_START_HERE.md](../../../KIRO_START_HERE.md) and run `python3 scripts/check_spec_package.py --expected-version 0.8.0` before the initial implementation handoff. Open `recourse` as the project root so `.kiro`, `docs` and `scripts` resolve together. Read requirements/design plus documents 09–11 before implementing their dependent features, and document 13 before any group 12 work.
- [`.kiro/specs/public-platform/implementation-plan.json`](implementation-plan.json) is the canonical prerequisite/milestone model. The generated tables below are its readable view. Run `python3 scripts/sync_implementation_plan.py --check`; after a reviewed graph change, run the script without `--check` to update the tables. Never treat task group numbering as order or a list as permission to parallelise.
- Start tasks whose direct prerequisites have evidence of completion. Independent ready tasks may proceed concurrently; no milestone requires every task in a numbered group to finish before unrelated work starts. Mark tasks complete only with actual code/test or review evidence. A completed task is not authority to skip an unfinished downstream gate.
- Implement real services and handlers throughout. Automated tests may use fixtures; builder previews intentionally simulate effects. Neither substitutes for live integrations in the actual application or recording. Credentialed checks (1.3, 5.17, 10.11) gate M4 and the recording. 1.7 starts the Kiro evidence log early and stays an ongoing obligation, reconciled in 10.4.
- M2 is an early integration of the actual durable agent network, not a separate demo implementation. It does not replace builder, documents, screening, source verification, legal assessment or full P0 acceptance. Test accounts do not acquire live professional verification.
- Implementing an activation service (6.13), approving assisted-pilot entry (10.7), completing that pilot (10.14) and enabling autonomous advice (10.15) are distinct tasks. This removes a circular build dependency without weakening release gates.
- No real confidential professional intake before screening (8.10), current client authority and publication; no unreviewed substantive pilot output before 10.15. Native Alvary handoff is already P1 under FR14; P0 manual export and all R01–R28 capabilities remain required.
- Group 12 (legal agents, R29–R38, document 13) is approved post-P0 work with plan scope `P1`. M8 exits the first catalogue (12.1–12.11); M9 exits bulk review and open-web research (12.12–12.14); M10 exits negotiation and filing through the professional agent (12.15–12.17). M9 and M10 each follow M8 and are independent of each other; the recommended order is M9 then M10 because M10 acts outside the firm. It adds no prerequisite to any P0 task or to M0–M7. P0 professional agents get eligible work done through the built-in legal worker exactly as document 09 specifies; M8 replaces that worker with the firm's legal agent with no owner migration. A 12.x task may start when its direct prerequisites have evidence, but it must not displace P0 work before M5 unless the owner reprioritises. Building the handoff (12.1–12.8), evaluating it (12.9) and enabling it (12.10) are separate; none of them activates automatic substantive advice.
- The submission date remains a planning target. M5 records the real application after M4 live integration, M6 supervised-pilot approval and M7 authorised category activation, so the required autonomous-advice scene is real. Retain milestone IDs for traceability: execution order is M4 → M6 → M7 → M5. If a required gate is blocked, report it; do not substitute a fixture demo, remove P0 scope or bypass approval. Pilot/release work does not depend on video production.
- Correcting a failed release candidate reopens affected evidence/tasks. Keep failing cases as regressions, mark tuning exposure and obtain independent fresh held-out coverage. Revalidate downstream milestone receipts when their input hashes change; a completed checkbox is not perpetual authority.

<!-- BEGIN GENERATED IMPLEMENTATION PLAN -->
## Task Dependency Graph

The milestone and prerequisite tables below express the task dependency graph: each task lists the tasks that must complete before it, and milestones group exit tasks with their transitive prerequisites. This is the canonical readable view of implementation-plan.json.

```json
{
  "waves": [
    {
      "id": 0,
      "tasks": [
        "1.2"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "1.1",
        "1.4",
        "1.6",
        "10.5"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "1.3",
        "1.5",
        "1.7",
        "10.12"
      ]
    },
    {
      "id": 3,
      "tasks": [
        "2.1",
        "5.1"
      ]
    },
    {
      "id": 4,
      "tasks": [
        "2.2",
        "3.1"
      ]
    },
    {
      "id": 5,
      "tasks": [
        "2.3",
        "2.4",
        "3.3"
      ]
    },
    {
      "id": 6,
      "tasks": [
        "3.5",
        "6.1",
        "8.1"
      ]
    },
    {
      "id": 7,
      "tasks": [
        "3.6",
        "6.2",
        "8.2",
        "9.1"
      ]
    },
    {
      "id": 8,
      "tasks": [
        "3.8",
        "6.6",
        "9.2"
      ]
    },
    {
      "id": 9,
      "tasks": [
        "3.2",
        "3.4",
        "4.1",
        "5.13",
        "5.6",
        "6.5",
        "6.7",
        "6.8",
        "7.1"
      ]
    },
    {
      "id": 10,
      "tasks": [
        "12.1",
        "3.7",
        "4.2",
        "5.7",
        "6.12",
        "6.13",
        "7.5",
        "8.10"
      ]
    },
    {
      "id": 11,
      "tasks": [
        "4.3",
        "4.5",
        "5.15",
        "6.3",
        "6.9",
        "8.3"
      ]
    },
    {
      "id": 12,
      "tasks": [
        "4.4",
        "5.14",
        "5.2",
        "6.10",
        "7.2",
        "8.4"
      ]
    },
    {
      "id": 13,
      "tasks": [
        "4.6",
        "5.3",
        "5.8",
        "6.11",
        "7.3",
        "8.5",
        "9.3"
      ]
    },
    {
      "id": 14,
      "tasks": [
        "12.2",
        "5.4",
        "5.5",
        "5.9",
        "7.4",
        "7.7",
        "9.4"
      ]
    },
    {
      "id": 15,
      "tasks": [
        "12.3",
        "12.5",
        "5.10",
        "5.11",
        "5.12",
        "7.6"
      ]
    },
    {
      "id": 16,
      "tasks": [
        "12.8",
        "5.16",
        "5.17",
        "6.4"
      ]
    },
    {
      "id": 17,
      "tasks": [
        "10.11",
        "12.4",
        "8.6",
        "8.7"
      ]
    },
    {
      "id": 18,
      "tasks": [
        "12.11",
        "12.12",
        "12.13",
        "12.6",
        "12.7",
        "8.8"
      ]
    },
    {
      "id": 19,
      "tasks": [
        "10.8",
        "12.15",
        "12.16",
        "12.9",
        "8.9"
      ]
    },
    {
      "id": 20,
      "tasks": [
        "8.11"
      ]
    },
    {
      "id": 21,
      "tasks": [
        "10.1",
        "10.10",
        "10.13",
        "10.2",
        "10.9"
      ]
    },
    {
      "id": 22,
      "tasks": [
        "10.3"
      ]
    },
    {
      "id": 23,
      "tasks": [
        "10.4",
        "10.7"
      ]
    },
    {
      "id": 24,
      "tasks": [
        "10.14",
        "11.3",
        "11.4",
        "11.5",
        "11.6",
        "12.10"
      ]
    },
    {
      "id": 25,
      "tasks": [
        "10.15",
        "12.14",
        "12.17"
      ]
    },
    {
      "id": 26,
      "tasks": [
        "10.6",
        "11.1",
        "11.2"
      ]
    }
  ]
}
```

## Milestones and exit evidence

Milestones are evidence checkpoints, not dates or barriers to unrelated ready work. Completion includes each listed exit task and its transitive prerequisites. Milestone IDs are stable identifiers, not execution order: M4 integration → M6 pilot entry → M7 authorised activation → M5 recording/submission. Release never depends on making a video. M8 (legal agents) follows P0 integration and pilot entry; M9 and M10 are later legal-agent catalogue phases after M8. No P0 task or M0–M7 milestone depends on M8–M10.

| Milestone | Milestone prerequisites | Exit tasks | Required evidence |
|---|---|---|---|
| M0 — Configured workspace and CI | None | 1.2, 1.4, 1.5, 1.6, 1.7 | Recorded stack adopted, compatibility/config checks and isolated CI ready; no claim of live provider access. |
| M1 — Isolated durable runtime | M0 | 2.3, 3.7 | Real application persistence and worker runtime pass fenced-commit, restart, cancellation and delivery-reconciliation tests; test fault injection does not become product functionality. |
| M2 — Working durable agent network | M1 | 4.6, 6.5, 7.2, 7.4, 7.5, 7.6 | Actual personal and two independently authenticated professional principals exchange typed messages through real inboxes, wait for review and recover after restart using sample matters; full P0 remains outstanding. |
| M3 — Conversational builder and policy controls | M2 | 6.11, 6.12, 6.13 | Real conversational creation, action-free simulation, explicit publication and revision controls work with requirement coverage and authority checks; live categories remain gated. |
| M4 — Full P0 feature integration | M3 | 8.11, 7.7, 9.2, 9.3, 5.4, 2.4, 5.17, 10.11 | Full P0 workflows run in the actual deployed application with authenticated Open Alvary, live model/auth/notification checks and real document, policy, screening, review and network services. All R01–R28 retained; no canned integration substitutes. Substantive autonomy remains gated on M7. |
| M5 — Recorded and submitted real application | M4, M7 | 10.3, 10.4, 10.6, 10.9, 10.12 | Frozen suites and full P0 acceptance pass; record the actual evaluated app after live integration and authorised activation, with labelled sample matters, consenting verified professionals and real receipts. No demo implementation, mock results or approval bypasses. |
| M6 — Approved assisted-pilot entry | M4 | 10.7 | Live corpus/model/identity access, rights, professionals and retention verified; authorised supervised real-user pilot only, every substantive output reviewed. |
| M7 — Approved autonomous category release | M6 | 10.14, 10.15 | Assisted pilot and current regressions pass; authorised version-bound category activation recorded, monitoring and suspension ready. Limited to approved scope, not unrestricted advice. |
| M8 — Legal agents under professional coordination | M4, M6 | 12.9, 12.10 | Each verified, published lawyer or firm has its own legal agents on a platform-supplied capability; they complete the first catalogue, including tracked-change export, through work orders on the durable task tree, with firm-owned matter memory and no owner migration from the built-in legal worker. LA01–LA25, LA37–LA42 and task-type fixtures pass; work product reaches clients only through the existing release gates, where exact-response review is the one approval that releases and output without covering evaluation evidence is always reviewed. Post-P0: no P0 task or M0–M7 milestone depends on it. |
| M9 — Legal agents: bulk review and open-web research | M8 | 12.14 | Bulk review reports per-document coverage with staged budgets and no set-level clearance from partial reading; open-web research runs only through the governed tool with minimised queries, untrusted-content handling and web findings that are never legal authority until professionally verified. LA26–LA30 and fixtures pass; each task type is separately enabled. |
| M10 — Legal agents: negotiation and filing through the professional agent | M8 | 12.17 | Legal agents only prepare; the professional agent or a person communicates with a counterparty or forum. Negotiation needs recorded engagement, client negotiation authority and human approval of each outbound position by default; nothing binds without client and exact professional approval. Filing is always human-approved per exact package, with client authorisation, professional-confirmed forum and deadline, a verified channel and reconciled receipts. LA31–LA36 pass; enabled per jurisdiction and channel after an operating-model review. |

## Direct task prerequisites

All dependencies are AND prerequisites. None means ready to start subject to the task's permissions and scope. Read the task description above for its deliverable; live deployment always retains the release gates. Deferred rows require separate P1 approval. P1 rows are the approved post-P0 legal-agent work of group 12 and exit through M8 (first catalogue), M9 (bulk and open-web work) or M10 (negotiation and filing).

| Task | Scope | Must complete first |
|---|---|---|
| 1.1 | P0 | 1.2 |
| 1.2 | P0 | None |
| 1.3 | P0 | 1.4 |
| 1.4 | P0 | 1.2 |
| 1.5 | P0 | 1.4 |
| 1.6 | P0 | 1.2 |
| 1.7 | P0 | 1.6 |
| 2.1 | P0 | 1.5 |
| 2.2 | P0 | 2.1 |
| 2.3 | P0 | 2.2 |
| 2.4 | P0 | 2.2, 5.1 |
| 3.1 | P0 | 2.1 |
| 3.2 | P0 | 3.1, 3.8 |
| 3.3 | P0 | 2.2, 3.1 |
| 3.4 | P0 | 3.8 |
| 3.5 | P0 | 3.3 |
| 3.6 | P0 | 3.5 |
| 3.7 | P0 | 2.3, 3.2, 3.4, 3.6, 3.8 |
| 3.8 | P0 | 3.5, 3.6 |
| 4.1 | P0 | 2.3, 3.8 |
| 4.2 | P0 | 4.1 |
| 4.3 | P0 | 4.2 |
| 4.4 | P0 | 4.3 |
| 4.5 | P0 | 3.8, 4.2 |
| 4.6 | P0 | 3.7, 4.4, 4.5 |
| 5.1 | P0 | 1.5 |
| 5.2 | P0 | 4.3, 5.1, 10.12 |
| 5.3 | P0 | 5.2 |
| 5.4 | P0 | 4.5, 5.3 |
| 5.5 | P0 | 1.1, 5.3, 10.12 |
| 5.6 | P0 | 2.3, 3.8 |
| 5.7 | P0 | 2.2, 5.6 |
| 5.8 | P0 | 5.2, 5.13 |
| 5.9 | P0 | 5.8, 5.14, 5.15 |
| 5.10 | P0 | 5.9, 5.13, 6.7, 7.5 |
| 5.11 | P0 | 5.3, 5.9 |
| 5.12 | P0 | 3.4, 4.5, 5.9 |
| 5.13 | P0 | 2.2, 5.1, 6.6 |
| 5.14 | P0 | 4.5, 5.7 |
| 5.15 | P0 | 5.7, 6.1, 7.5, 8.10 |
| 5.16 | P0 | 5.10, 5.11, 5.12, 5.14, 5.15, 6.13, 7.5, 8.2, 8.10 |
| 5.17 | P0 | 1.3, 5.1, 5.12 |
| 6.1 | P0 | 2.3 |
| 6.2 | P0 | 3.1, 6.1 |
| 6.3 | P0 | 6.2, 6.7, 8.10 |
| 6.4 | P0 | 5.7, 6.3, 7.6 |
| 6.5 | P0 | 3.8, 6.2 |
| 6.6 | P0 | 6.2 |
| 6.7 | P0 | 3.8, 6.6, 8.2 |
| 6.8 | P0 | 6.6 |
| 6.9 | P0 | 5.13, 6.7, 6.8, 6.12, 7.5 |
| 6.10 | P0 | 6.1, 6.9, 6.12, 6.13 |
| 6.11 | P0 | 6.5, 6.10 |
| 6.12 | P0 | 6.6, 6.8 |
| 6.13 | P0 | 5.13, 6.7 |
| 7.1 | P0 | 3.1, 6.6, 8.2 |
| 7.2 | P0 | 3.2, 3.7, 4.3, 6.2, 6.7, 7.1 |
| 7.3 | P0 | 7.2, 7.5 |
| 7.4 | P0 | 7.3, 8.2 |
| 7.5 | P0 | 3.8, 6.7, 7.1 |
| 7.6 | P0 | 3.6, 6.5, 7.4 |
| 7.7 | P0 | 3.6, 4.4, 7.3 |
| 8.1 | P0 | 2.2, 2.3 |
| 8.2 | P0 | 3.3, 8.1 |
| 8.3 | P0 | 3.8, 6.7, 8.2, 8.10 |
| 8.4 | P0 | 6.3, 7.5, 8.3 |
| 8.5 | P0 | 3.7, 8.4 |
| 8.6 | P0 | 5.16, 8.5 |
| 8.7 | P0 | 5.5, 5.16, 6.11, 7.6, 8.4 |
| 8.8 | P0 | 6.4, 8.5, 8.7 |
| 8.9 | P0 | 5.16, 8.6, 8.8 |
| 8.10 | P0 | 5.6, 6.1, 6.7, 8.2 |
| 8.11 | P0 | 4.6, 5.14, 5.15, 8.9 |
| 9.1 | P0 | 2.3, 6.1 |
| 9.2 | P0 | 9.1 |
| 9.3 | P0 | 2.3, 4.4, 6.5 |
| 9.4 | P0 | 1.4, 8.10, 9.3 |
| 10.1 | P0 | 4.6, 5.5, 8.11, 10.12 |
| 10.2 | P0 | 2.4, 7.7, 8.11, 9.3 |
| 10.3 | P0 | 5.4, 9.2, 10.1, 10.2, 10.8, 10.10, 10.13 |
| 10.4 | P0 | 1.6, 1.7, 10.3, 10.5, 10.9, 10.11 |
| 10.5 | P0 | 1.2 |
| 10.6 | P0 | 10.4, 10.9, 10.11, 10.15 |
| 10.7 | P0 | 9.4, 10.3, 10.9, 10.11 |
| 10.8 | P0 | 6.11, 6.12, 8.8, 10.12 |
| 10.9 | P0 | 8.11, 10.8 |
| 10.10 | P0 | 8.11, 10.12 |
| 10.11 | P0 | 1.1, 1.3, 1.4, 5.5, 5.17, 9.4 |
| 10.12 | P0 | 1.1 |
| 10.13 | P0 | 8.11, 10.12 |
| 10.14 | P0 | 6.13, 10.7 |
| 10.15 | P0 | 6.13, 10.3, 10.7, 10.11, 10.14 |
| 11.1 | deferred | 10.15 |
| 11.2 | deferred | 10.15 |
| 11.3 | deferred | 10.7 |
| 11.4 | deferred | 10.7 |
| 11.5 | deferred | 10.7 |
| 11.6 | deferred | 8.6, 10.7 |
| 12.1 | P1 | 3.1, 6.5 |
| 12.2 | P1 | 3.2, 3.6, 3.8, 7.3, 12.1 |
| 12.3 | P1 | 5.14, 6.7, 8.2, 8.10, 12.2 |
| 12.4 | P1 | 5.16, 12.3 |
| 12.5 | P1 | 6.7, 12.2 |
| 12.6 | P1 | 5.16, 6.13, 7.5, 12.4 |
| 12.7 | P1 | 7.7, 12.4, 12.5 |
| 12.8 | P1 | 6.11, 6.12, 12.3 |
| 12.9 | P1 | 10.12, 12.6, 12.7, 12.8, 12.11 |
| 12.10 | P1 | 10.7, 10.11, 12.9 |
| 12.11 | P1 | 5.14, 12.4 |
| 12.12 | P1 | 12.4, 12.5 |
| 12.13 | P1 | 5.15, 6.4, 12.4 |
| 12.14 | P1 | 12.10, 12.12, 12.13 |
| 12.15 | P1 | 12.6, 12.7, 12.11 |
| 12.16 | P1 | 12.6, 12.7 |
| 12.17 | P1 | 12.10, 12.15, 12.16 |

<!-- END GENERATED IMPLEMENTATION PLAN -->
