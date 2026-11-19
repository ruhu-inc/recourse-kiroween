# Implementation Plan
## Overview
Nothing in this spec is built, so every requirement has a task. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".

The work falls in four parts: the first catalogue for M8 (groups 1 to 9), bulk review and open-web research for M9 (group 10), and negotiation and filing for M10 (group 11). When any of it starts is the owner's decision (Open question 1); this list fixes the order inside the spec and adds no prerequisite to a P0 task.

Several tasks need P0 work from other specs that is still open. Those needs are stated in the task and are not graph nodes; each is also a row in the roadmap's "Cross-spec dependencies" table and an edge in the plan. The main ones are the exact Gate (`screening-and-consultation` task 1.4), admission, recheck and the held-assessment handoff (`legal-research` tasks 7.1 to 7.4), the professional release wiring (`professional-agent-runtime` tasks 7, 14.3, 18 and 19) and the operator action record (`operations` task 15.1).
## Tasks
- [ ] 1. Identity, catalogue and controls
  - [ ] 1.1 Add the `legal` agent type and one instance per kind of work
    - Add agent type `legal` beside personal and professional. Provision one `LegalAgentInstance` per `(owning principal, task type)` for each verified, published lawyer or firm, with a unique constraint and a migration. Each instance has its own identity, inbox and credential inside the firm's boundary and is bound to exactly one task type.
    - Add the resolver from `(firm principal, task type)` to the instance. No instruction text, document or message selects an agent. Create no instance per practice area or jurisdiction.
    - Refuse a firm-supplied or external capability.
    - _Requirements: 1.1, 1.5, 1.6, 11.1, 11.2, 11.3, 11.4_
    - _Old task: 12.1_
  - [ ] 1.2 Add the capability version and the task-type catalogue
    - Add `LegalAgentCapabilityVersion` (component versions and a hash over model, prompts, validators, retrieval, extraction and orchestration) and `LegalTaskTypeVersion` (required inputs, tools and sources, output schema, validators, default and maximum limits, evaluation suite reference) with states `draft`, `evaluated`, `enabled` and `suspended` per scope and capability version.
    - Seed the six first task types as `draft`. Seed nothing enabled.
    - _Requirements: 8.1, 8.2_
    - _Old task: 12.1_
  - [ ] 1.3 Add the card and the firm-only listing
    - Depends on 1.1 and 1.2.
    - Add the versioned card (owner, supplier, task type, capability version, enabled scopes) and `GET /v1/legal-agents` for members and the professional agent of that firm only. The card is not a credential, not an authority grant and not a public listing.
    - Name each agent to the firm by its kind of work and show its capability version. Keep client-facing attribution as "[Firm]'s AI legal agent". Never present a legal agent as a lawyer, a person or the platform giving advice.
    - _Requirements: 1.1, 1.2, 11.6_
    - _Old task: 12.1_
  - [ ] 1.4 Add firm pause and operator suspension
    - Depends on 1.1 and 1.2.
    - Let a firm owner pause one of the firm's legal agents without pausing the others, and an operator suspend one capability version or task type for every firm. Either stops new admissions and pauses in-flight work. Suspension gives the operator no access to content and writes to the operator action record (`operations` task 15.1).
    - _Requirements: 6.6, 11.5_
    - _Old task: 12.1_
  - [ ] 1.5 Test identity and isolation
    - Depends on 1.3 and 1.4.
    - Properties 5 and 10: one instance per firm and task type; two firms on one capability version share no identity, inbox, credential or memory; a legal agent has no client-facing channel and appears in no public listing.
    - _Requirements: 1.3, 1.4, 1.6, 11.1, 11.2_
    - _Old task: 12.1_
- [ ] 2. Work order and handoff
  - [ ] 2.1 Add the work order and its revisions
    - Depends on 1.1 and 1.2.
    - Add `LegalWorkOrder` with the field groups in `design.md` (identity, task, input scope, authority, output, time, budget, limits), a revision history and a migration. `max_delegation_depth` is always 0.
    - Give the represented party, jurisdiction, dates and desired output as typed fields.
    - _Requirements: 2.1, 12.7_
    - _Old task: 12.2_
  - [ ] 2.2 Add the typed work-order messages
    - Depends on 2.1.
    - Add the `work_order` and `work_order_update` message types, and bind the existing clarification, update, result, cancel, receipt and error types to a work order and revision, task, parent task and idempotency key. Resolve the sender from the credential. A legal agent may send only to its own firm's professional agent. Reject a forged or mismatched sender and store nothing.
    - Refuse before any private read: a task type that is not the receiving agent's (`unsupported_task_type`), a scope that is not enabled (`unsupported_scope`), an ineligible caller.
    - _Requirements: 1.3, 2.2, 11.2_
    - _Old task: 12.2_
  - [ ] 2.3 Run each work order as one child task on the guarded ledger
    - Depends on 2.1.
    - On admission create exactly one child durable task whose owner is the firm's principal and whose executor is the legal agent, with `work_order_id` and an executor field on `DurableTask` (migration). Set the parent to `waiting_for_agent`. Commit every step through the guarded step ledger with lease fencing. A duplicate returns the original task and reservation. Waiting persists state without a model call, and a restart resumes without duplicate spend or results.
    - _Requirements: 2.1, 2.3_
    - _Old task: 12.2_
  - [ ] 2.4 Handle clarifications
    - Depends on 2.2 and 2.3.
    - A legal agent asks its firm's professional agent only. The professional agent answers from material it already holds authority to use, routes the question to an authorised firm member and waits durably, or asks the client under existing client authority. Bound the rounds by the work order; a loop ends with a partial result and a reason.
    - Record an answer that brings in new material as a scope change and evaluate it as a widening.
    - _Requirements: 2.4, 12.6_
    - _Old task: 12.2_
  - [ ] 2.5 Propagate control and archive late results
    - Depends on 2.3.
    - Pause, cancel and expiry of the parent task or the work order reach the child. A result that arrives after cancellation or expiry is archived inert. Apply a narrowing update at once and invalidate steps that used removed inputs; evaluate a widening update as a new assignment. Give the runner no way to assign work onward.
    - _Requirements: 2.6, 2.7_
    - _Old task: 12.2_
  - [ ] 2.6 Test the handoff
    - Depends on 2.4 and 2.5.
    - Properties 2, 3 and 4: retries and duplicates give one task and one reservation; a forged sender creates nothing; instruction, document and message text change no typed field; a restart mid-step neither spends nor delivers twice.
    - _Requirements: 2.1, 2.2, 2.3, 2.6, 2.7_
    - _Old task: 12.2_
- [ ] 3. Inherited authority and context by reference
  - [ ] 3.1 Build the inherited-authority gate
    - Depends on 2.3.
    - Evaluate, before every protected read, model call and dispatch, the intersection of platform constraints, the enabled task-type scope, the professional's current delegation policy, role and matter access, client authority, the current screening grant and exact Substantive consent, the selected readings and the work order's scope and limits. Persist the decision with the work-order revision. The result is never wider than the professional agent's own authority, and a later broader policy never enlarges a running work order.
    - Needs the exact Gate of `screening-and-consultation` task 1.4.
    - _Requirements: 3.1, 3.3_
    - _Old task: 12.3_
  - [ ] 3.2 Resolve the input scope by reference and record the manifest
    - Depends on 2.1.
    - Express the input scope as references: the matter, and where narrowed, fact keys and revisions, document version ids, reading ids, contract set ids, verified lawyer-added source ids, earlier work-product revisions and practice-knowledge versions, with a focus and exclusions. Resolve each at read time through the owning service's access checks and record the resolved version and hash in the manifest. Copy no fact value, document text or narrative into the instruction or a message as context.
    - Deny material of other matters and other firms, personal-agent memory, unapproved practice knowledge and uploads held before screening. Refuse a scope wider than the professional agent's own.
    - _Requirements: 3.2, 12.1, 12.2, 12.3, 12.5_
    - _Old task: 12.3_
  - [ ] 3.3 Invalidate on change
    - Depends on 3.1 and 3.2.
    - Make a work product a dependent like an assessment: when client authority, screening, policy, verification, publication, a selected reading or a confirmed fact is revoked, narrowed, expired or changed, block not-started steps, reconcile in-flight steps and invalidate the work product that used the earlier version, with every draft, review and pending send derived from it. Serve nothing from a cached copy.
    - _Requirements: 3.4, 4.7, 12.4_
    - _Old task: 12.3_
  - [ ] 3.4 Enforce what a legal agent may never do
    - Depends on 3.1.
    - No consent, no new recipient, no arbitrary URL, no send outside the platform, no write of a confirmed fact or client memory, no publication of firm knowledge. Extracted facts are candidates. Minimise legal-source queries and send no private document bytes or confidential identifiers to corpus search.
    - _Requirements: 3.5, 3.6_
    - _Old task: 12.3_
  - [ ] 3.5 Tell the client once
    - Depends on 1.1.
    - On the professional's profile and in the sharing preview, say that the named professional uses AI legal agents supplied by the platform within the same scope and purpose. Do not prompt per work order. Record and enforce a client's restriction on such processing. A work order is not a new recipient, consumes no hop depth and enlarges no grant.
    - Show this only for a firm with an enabled task type, so no copy describes legal agents as available before enablement.
    - _Requirements: 3.7, 8.7_
    - _Old task: 12.3_
  - [ ] 3.6 Add the firm's memory and its controls (blocked: open question 5)
    - Depends on 3.1.
    - Add matter work memory, readable only on the same matter of the same firm while the authority behind it holds and shared by that firm's legal agents on that matter, and practice knowledge in owner-approved versions with proposals that change nothing until approved. Let authorised members inspect, correct and remove it. Withdrawn authority, deletion or correction makes dependent memory unreadable and a stale checkpoint cannot restore it. Memory never substitutes for current authority. Apply the retention class of `operations` Requirement 29.
    - _Requirements: 1.4, 3.8, 11.7_
    - _Old task: 12.3_
  - [ ] 3.7 Test authority and context
    - Depends on 3.3, 3.4 and 3.6.
    - Properties 1, 5 and 6: authority only narrows under generated revocations and policy changes; no read crosses a firm or a matter; a changed input invalidates the work product that used it and a rebuilt step reads the current version.
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 12.3, 12.4_
    - _Old task: 12.3_
- [ ] 4. The runner and the first catalogue
  - [ ] 4.1 Build the runner and the work product
    - Depends on 3.1 and 3.2.
    - Build the runner on the shared evidence adapter, private-document and reading services, `legal-assessment-2` and the existing validators. Add no second evidence or citation contract. Return a versioned `LegalWorkProduct` with inputs used, evidence, validation results, limits, unresolved issues and usage, marked AI-prepared, unreviewed and private. Partial and failed outcomes are explicit with structured reasons; exhaustion makes no further model call.
    - _Requirements: 2.5, 7.6_
    - _Old task: 12.4_
  - [ ] 4.2 Add document review
    - Depends on 4.1.
    - Review selected readings or a contract set against a stated objective and party position: a `legal-assessment-2` body with a clause matrix, dual document and legal citations, risks, options and open questions.
    - _Requirements: 8.1, 8.2_
    - _Old task: 12.4_
  - [ ] 4.3 Add legal research
    - Depends on 4.1.
    - Research a scoped question for a stated jurisdiction and date: rules, definitions, exceptions, amendments, contrary authority and gaps, as a `legal-assessment-2` body.
    - _Requirements: 8.1, 8.2_
    - _Old task: 12.4_
  - [ ] 4.4 Add citation check
    - Depends on 4.1.
    - Check the authorities and quotations in a supplied draft, including a human-authored one: per-citation identity, quote fidelity, currentness, applicability and claim support.
    - _Requirements: 8.1, 8.2_
    - _Old task: 12.4_
  - [ ] 4.5 Add drafting
    - Depends on 4.1.
    - Draft an opinion, advice note, internal memo or proposed clause wording from confirmed facts and a named evidence set or earlier work product, marked proposed and linked to the issues and evidence it rests on.
    - _Requirements: 8.1, 8.2_
    - _Old task: 12.4_
  - [ ] 4.6 Add document comparison
    - Depends on 4.1.
    - Compare two selected readings, or one reading against a firm-approved playbook or template version: anchored differences on both sides, with legal-effect commentary only where evidenced.
    - _Requirements: 8.1, 8.2_
    - _Old task: 12.4_
  - [ ] 4.7 Add document summary
    - Depends on 4.1.
    - Summarise selected readings, optionally with a chronology or fact list: document observations with private anchors, extracted facts as candidates, no legal conclusions.
    - _Requirements: 8.1, 8.2_
    - _Old task: 12.4_
  - [ ] 4.8 Add tracked-change export
    - Depends on 4.5 and 4.6.
    - As an output of drafting and comparison, produce a DOCX with tracked insertions, deletions and comments from one selected reading, bound to its hash, and list the features it cannot represent. A proposed change never becomes the selected reading, the operative text or an accepted amendment. The file is private work product.
    - _Requirements: 9.1_
    - _Old task: 12.11_
- [ ] 5. Budgets, usage and estimates
  - [ ] 5.1 Reserve each work order's budget
    - Depends on 2.3.
    - Needs the reservation contention decision of `usage-budgets` task 2.4.
    - Before dispatch, reserve the work order's budget atomically from the instructing owner's task and aggregate allowances, extending the reservation and ancestry code of `usage-budgets`. When either is short, do not send. Release the unused part on close. Two concurrent work orders never spend the same allowance. Count work-order messages against the work order's own limit, never the client's mandate.
    - _Requirements: 5.1, 5.3, 5.5_
    - _Old task: 12.5_
  - [ ] 5.2 Attribute usage and show it to the owner
    - Depends on 5.1.
    - Attribute every model and tool call to owner, matter, parent task, work order, capability version and task type, and show the owner that usage. Platform reporting is aggregate and holds no client content.
    - _Requirements: 5.2_
    - _Old task: 12.5_
  - [ ] 5.3 Enforce limits, concurrency and circuit breakers (blocked: open question 10)
    - Depends on 5.1.
    - End exhausted work as partial or expired with the reason. A legal agent cannot extend its own budget or deadline; an increase needs an authorised person or a rule evaluated as widening. Add per-owner and per-capability concurrency limits and circuit breakers. A provider failure becomes a durable wait.
    - The default numbers per task type wait on Open question 10.
    - _Requirements: 5.4, 5.6_
    - _Old task: 12.5_
  - [ ] 5.4 Estimate a work order and a plan
    - Depends on 5.1 and 8.3.
    - Before a plan starts, produce an estimate per work order and for the plan from the task types' declared limits and the inputs in scope: task types, expected budget and expected time. Label it as the firm's internal cost. Never present it to a client as a price and never create, approve or send a quote here; expose it to `billing` as the basis for one.
    - Where a firm requires payment first, hold the covered work orders until `billing` reports the invoice paid, and stop at the quoted scope when the work grows beyond it. Payment is never authority for a read, a model call or a release.
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.5_
    - _Old task: 11.5_
- [ ] 6. Work product and release
  - [ ] 6.1 Keep work product private
    - Depends on 4.1.
    - Work product is readable only by the owning firm's authorised people. Receiving a result creates and sends no client message, and no route leads from a legal agent to a client. Add the read route with live stale and invalidated status.
    - _Requirements: 4.1_
    - _Old task: 12.6_
  - [ ] 6.2 Record derivation and hold untraceable content
    - Depends on 6.1.
    - Add `WorkProductDerivation` from a client-bound artefact's hash to the work-product revision and passages used. Hold a client-bound output whose substantive legal content traces neither to a work-product revision nor to human-authored text. Service information, intake, coordination and faithful presentation stay the professional agent's own.
    - _Requirements: 7.4_
    - _Old task: 12.6_
  - [ ] 6.3 Release only through the existing gates
    - Depends on 6.1.
    - Pass client-bound content derived from work product, unchanged, through the action mode, reply scope, boundary validation, category admission, citation and currentness validation, the screening Gate, exact-response review where required, package authority and fenced dispatch. Ignore any status a legal agent asserts. Bind evaluation evidence to the producing pipeline version, so an unchanged covered version keeps its automatic release and a changed or never-evaluated one is exact-reviewed.
    - Needs `legal-research` tasks 7.1 to 7.3 and `professional-agent-runtime` tasks 7, 14.3 and 19.
    - _Requirements: 4.2, 4.3, 4.4_
    - _Old task: 12.6_
  - [ ] 6.4 Show the reply beside its work product in one review
    - Depends on 6.2 and 6.3.
    - In the exact-response review, present the exact reply with the work product and evidence it was composed from. That review is the only approval that releases. Offer no separate approval of a work product. Returning work for rework records feedback and creates a new work-order revision; it approves and releases nothing.
    - Needs the review of `professional-agent-runtime` task 18.
    - _Requirements: 4.5_
    - _Old task: 12.6_
  - [ ] 6.5 Attribute AI preparation
    - Depends on 6.1.
    - State that content was prepared by the named professional's AI legal agent, beside the existing automated, exact-reviewed or human-authored provenance, and imply no review that did not occur. Record the capability version for the firm and for audit.
    - _Requirements: 4.6, 1.2_
    - _Old task: 12.6_
  - [ ] 6.6 Test release
    - Depends on 6.4 and 6.5.
    - Property 7: no output derived from work product is released unless every gate passes on the exact output; an asserted status changes no gate; a changed input invalidates the draft, review and pending send.
    - _Requirements: 4.1, 4.2, 4.3, 4.5, 4.7_
    - _Old task: 12.6_
- [ ] 7. Human direction and control
  - [ ] 7.1 Add the direct-legal-work permission (blocked: open question 6)
    - Add the permission the answer chooses in `identity-and-organisations` and show it where permissions are granted.
    - _Requirements: 6.1_
    - _Old task: 12.7_
  - [ ] 7.2 Build the legal work view
    - Depends on 2.4, 2.5 and 7.1.
    - In the practice console, show each work order's requester and rule, task type and agent, matter, inputs and authority, stage, waiting reason, deadline, reserved and used budget, clarifications and results with evidence and limits. Let a member with matter access and the permission instruct the professional agent in conversation; where policy requires, show the exact proposed work order before it is assigned.
    - _Requirements: 6.1, 6.2_
    - _Old task: 12.7_
  - [ ] 7.3 Add the controls
    - Depends on 7.2.
    - Answer clarifications, steer, pause, resume, cancel, extend, return for rework and take over, from the conversation or the console. Each action revalidates current authority, inputs and budget. A human-required assignment waits for an active authorised person; silence and timeout approve nothing.
    - _Requirements: 6.3, 6.5_
    - _Old task: 12.7_
  - [ ] 7.4 Report in plain language
    - Depends on 7.2.
    - Have the professional agent report assignment, clarification needs, delivery, failure and expiry in plain words, and distinguish delivered, reviewed and released.
    - _Requirements: 6.4_
    - _Old task: 12.7_
- [ ] 8. The professional agent as coordinator
  - [ ] 8.1 Add `assign_legal_work` rules to the policy and the builder
    - Depends on 2.1.
    - For task types a policy does not already imply, add `assign_legal_work` rules per task type to the delegation policy, each with exactly one of the four action modes and explicit limits, defaulting to prohibited. In the builder, ask in the owner's terms (what the agent may get done without the professional and what the professional reviews), simulate with a stubbed legal agent and require requirement-to-rule-to-test coverage.
    - _Requirements: 7.1, 7.2_
    - _Old task: 12.3, 12.8_
  - [ ] 8.2 Replace the built-in worker behind the same handoff
    - Depends on 4.2, 4.3 and 8.1.
    - Route the work a published policy's rules already imply to the firm's legal agent in place of the built-in legal worker, with no owner migration. Handle the switch as a capability-version change: affected simulations go stale and affected gates rerun, and no task's or policy's authority grows.
    - _Requirements: 7.3_
    - _Old task: 12.8_
  - [ ] 8.3 Add work plans
    - Depends on 4.1 and 8.1.
    - Let the professional agent prepare a work plan for a matter: an ordered set of work orders, one task type each, with dependencies. Each work order is its own assignment with its own rule, mode, authority decision, reservation and child task. The plan grants nothing and stays in the professional agent's task; a legal agent never reads it.
    - Show the firm the plan, each state and the dependencies, and let an authorised person change, pause or cancel it with each change revalidated. One approval of a plan covering human-required work orders waits on Open question 8.
    - _Requirements: 13.1, 13.2, 13.8, 13.9_
    - _Old task: 12.8_
  - [ ] 8.4 Order, validate and check the plan's work
    - Depends on 8.3 and 4.4.
    - Start a dependent work order only after the work product it needs is delivered and has passed its task type's validators, and pass it by reference. Let independent orders run together within the concurrency limits. When a work product is partial, failed or invalidated, stop its dependents and report which were not started and why. Run the citation check on the final drafted text.
    - _Requirements: 13.3, 13.4, 13.5, 13.6, 13.7_
    - _Old task: 12.8_
  - [ ] 8.5 Refuse personal agents and serve peer requests
    - Depends on 4.1 and 8.1.
    - Refuse a work order from a personal agent; leave personal-agent research unchanged. Fulfil a peer research or review request a professional agent receives through its firm's legal agent and return it with the existing response semantics and attribution.
    - _Requirements: 7.5, 7.7_
    - _Old task: 12.8_
  - [ ] 8.6 Test coordination
    - Depends on 8.4.
    - Property 9: each work order in a plan has the decision, mode and reservation it would have alone; a dependent order never starts on a partial, failed or invalidated result; a legal agent cannot read the plan or start another order.
    - _Requirements: 13.2, 13.3, 13.5, 13.8_
    - _Old task: 12.8_
- [ ] 9. Evaluation and enablement
  - [ ] 9.1 Build the scenario tests and fixtures
    - Depends on 4.8 and 6.3.
    - Write LA01 to LA25 and LA37 to LA42 as labelled tests and prepare an independently checked frozen fixture set per task type, including tracked-change export, kept apart from development data. Rerun the affected category gates for any changed pipeline component. Passing here enables nothing; `roadmap` runs and records the suites.
    - _Requirements: 8.3, 8.4_
    - _Old task: 12.9_
  - [ ] 9.2 Record enablement (blocked: open question 2)
    - Depends on 9.1 and 1.4.
    - Record enablement per task type, jurisdiction and source scope and capability version by authorised platform approval, after 9.1, assisted-pilot approval, live readiness and a recorded review of the operating model and accountability for AI work product. A fixture scope never enables. Automatic release still needs category activation whose evidence covers the producing pipeline version; without it every substantive client-bound output is exact-reviewed.
    - _Requirements: 8.4, 8.5, 8.6_
    - _Old task: 12.10_
  - [ ] 9.3 Suspend on an incident and monitor
    - Depends on 9.2.
    - A critical incident suspends the affected task type until regression and authorised re-enablement. Add the monitoring the enablement record names.
    - _Requirements: 8.5_
    - _Old task: 12.10_
  - [ ] 9.4 Refuse with a coverage gap and keep copy honest
    - Depends on 1.2.
    - Refuse a request that maps to no enabled task type, scope and capability version with a coverage gap, and start no work. Add a test that product, profile and agent copy never describes legal agents as available before enablement (Property 11).
    - _Requirements: 8.1, 8.7_
    - _Old task: 12.10_
- [ ] 10. Phase 2: bulk review and open-web research
  - [ ] 10.1 Add bulk review
    - Depends on 9.2 and 5.3.
    - Add the `bulk_review` task type over a versioned review set in which every document is inside the same client authority, screening grant and matter scope. Split the work into committed steps inside one legal work task, with no onward assignment. Keep a per-document coverage ledger (read, partial, failed, unread), label sampling, and state no set-level conclusion from partial coverage. Present a cost and time estimate before starting and approve the budget in stages.
    - _Requirements: 9.2, 9.3, 9.4_
    - _Old task: 12.12_
  - [ ] 10.2 Add open-web research
    - Depends on 9.2.
    - Add the `web_research` task type through one governed tool: an isolated fetcher with no credentials or internal network access, minimised queries with no private bytes or identifiers, and URLs only from the search step or an authorised firm member, never from a document, message or fetched page. Store results as web findings (URL, retrieval time, content hash, rights): untrusted data, never legal authority, never a corpus identifier. Legal reliance needs professional source verification, and client-bound reliance always gets exact human review.
    - _Requirements: 9.5, 9.6, 9.7_
    - _Old task: 12.13_
  - [ ] 10.3 Evaluate and enable phase 2
    - Depends on 10.1 and 10.2.
    - Write LA26 to LA30 and the fixtures for bulk review and open-web research, then record separate enablement per task type, scope and capability version under the conditions of task 9.2. The ban on arbitrary fetching stays for every other tool and agent.
    - _Requirements: 9.8, 8.3_
    - _Old task: 12.14_
- [ ] 11. Phase 3: negotiation and filing (blocked: open question 9)
  - [ ] 11.1 Add negotiation
    - Depends on 9.3.
    - Add the `negotiation_support` task type (positions, concession analysis, redlines, counter-proposal drafts, analysis of counterparty replies) and the professional agent's `negotiate` policy action, defaulting to prohibited. Require a recorded engagement and a client `NegotiationAuthority` naming the counterparty, objectives, limits, concessions, excluded terms and lifetime. Each outbound position is human-required by default. Accepting, settling, waiving or binding needs the client's specific approval of the exact terms and exact professional review. Counterparty messages are untrusted, attributed data, sent and received only on a channel the firm approved, through the outbox, with receipts the client can see. The legal agent never communicates externally.
    - Needs the dispatcher of `durable-runtime` task 3.
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5_
    - _Old task: 12.15_
  - [ ] 11.2 Add filing
    - Depends on 9.3.
    - Add the `filing_preparation` task type (filing package, forms, bundles, checklist) and the professional agent's `submit_filing` action, always human-required and never configurable as automatic. Require a recorded engagement, the client's authorisation of the exact filing, a professional's approval of the exact package and that professional's confirmation of forum, deadline and fees. A deadline an agent computes is an unconfirmed candidate; payment of fees is separate authority. Submit through a verified channel adapter for the forum, or record a person's manual filing with a receipt, under one stable action identity; reconcile an uncertain submission and never resend blindly. Timeout never files.
    - Needs the dispatcher of `durable-runtime` task 3.
    - _Requirements: 10.1, 10.6, 10.7, 10.8_
    - _Old task: 12.16_
  - [ ] 11.3 Evaluate and enable phase 3
    - Depends on 11.1 and 11.2.
    - Write LA31 to LA36 and the fixtures, then record enablement per jurisdiction, forum and channel after first enablement, a recorded period of reviewed operation without a critical incident and an operating-model review of who may negotiate and file and how AI assistance must be supervised and disclosed.
    - _Requirements: 10.9_
    - _Old task: 12.17_
## Notes
- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
- Old task IDs (the `_Old task:` lines) refer to the retired `public-platform` spec, group 12. Old task 11.5 (billing) is carried by `billing`; task 5.4 here supplies only the estimate.
- No task here is scheduled. Milestones M8 (groups 1 to 9), M9 (group 10) and M10 (group 11) are held by `roadmap`, and none is a prerequisite of a P0 task or of milestones M0 to M7.
- Build order inside the first catalogue follows Open question 3: document review, legal research and citation check first (tasks 4.2 to 4.4), then drafting, comparison and summary.
- No task adds a mock or canned path to production code. The stubbed legal agent of task 8.1 lives in simulation and tests only.
- Until a task type is enabled, every request for it is refused with a coverage gap, and no copy describes legal agents as available.
## Task Dependency Graph
Tasks in a wave can start once every task in earlier waves they depend on is complete. Blocked tasks stay in the graph and still wait on their open question.
```json
{
  "waves": [
    {
      "id": 0,
      "tasks": [
        "1.1",
        "1.2",
        "7.1"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "1.3",
        "1.4",
        "2.1",
        "3.5",
        "9.4"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "1.5",
        "2.2",
        "2.3",
        "3.2",
        "8.1"
      ]
    },
    {
      "id": 3,
      "tasks": [
        "2.4",
        "2.5",
        "3.1",
        "5.1"
      ]
    },
    {
      "id": 4,
      "tasks": [
        "2.6",
        "3.3",
        "3.4",
        "3.6",
        "4.1",
        "5.2",
        "5.3",
        "7.2"
      ]
    },
    {
      "id": 5,
      "tasks": [
        "3.7",
        "4.2",
        "4.3",
        "4.4",
        "4.5",
        "4.6",
        "4.7",
        "6.1",
        "7.3",
        "7.4",
        "8.3",
        "8.5"
      ]
    },
    {
      "id": 6,
      "tasks": [
        "4.8",
        "5.4",
        "6.2",
        "6.3",
        "6.5",
        "8.2",
        "8.4"
      ]
    },
    {
      "id": 7,
      "tasks": [
        "6.4",
        "8.6",
        "9.1"
      ]
    },
    {
      "id": 8,
      "tasks": [
        "6.6",
        "9.2"
      ]
    },
    {
      "id": 9,
      "tasks": [
        "9.3",
        "10.1",
        "10.2"
      ]
    },
    {
      "id": 10,
      "tasks": [
        "10.3",
        "11.1",
        "11.2"
      ]
    },
    {
      "id": 11,
      "tasks": [
        "11.3"
      ]
    }
  ]
}
```
