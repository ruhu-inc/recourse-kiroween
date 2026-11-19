# Requirements Document
## Introduction
This feature covers what a published professional agent does with a request, and the human control around it. It is the professional side of the agent network once a request has arrived.
The path has six stages:
1. **Receive.** A worker claims the job for a request that a client's personal agent sent to a lawyer or firm agent. It checks that the agent has a published configuration, current verification and a thread that belongs to it.
2. **Decide.** The platform resolves the action mode for the request type. Every agent that publishes a substantive advisory category has an owner-approved delegation policy, which narrows the mode to what the policy allows now and allowed when the task began. A published configuration limited to non-substantive service information may have no delegation policy. An application-code release gate then picks one path: release automatically, route to review, keep a private draft, or decline.
3. **Prepare.** For every path except a decline, the agent drafts text from its approved services and FAQs through the model. The draft is checked in code. Nothing is sent yet.
4. **Commit.** The worker re-checks every input under lock and commits one outcome with the job. The outcome is `answered`, `review_opened`, `prepared_private`, `declined` or `held_for_human`.
5. **Review.** A person who holds `review` reads the pending draft, approves its exact text with a reply scope, or rejects it. Delegated work has an assigned reviewer and a deadline.
6. **Control.** A reviewer can take over a thread, reply as a human and hand the thread back to the agent with a summary. While a human holds a thread, the agent sends nothing.
The users are:
- The **professional agent**, which acts only under its published configuration and the client's mandate.
- The **reviewer**: an individual lawyer who owns the agent, or a firm member who holds `review` and, under a delegation policy, is a named reviewer.
- The **client**, who sees the result (see `consent-and-agent-network`).
The feature starts when a worker claims a professional job. It ends when the outcome is committed and, for a review or a control action, when the person has decided.
This feature hands off to other specs. It references them and does not specify them:
- `professional-agent-builder`: how a configuration and policy are authored, tested and published. This feature only uses the published result.
- `professional-presence`: profiles, verification evidence and decisions, handles, the registry, and agent pause, suspension and revocation as states. This feature specifies their effect on queued and running work and on pending reviews (Requirement 32).
- `consent-and-agent-network`: mandates, threads, typed messages, dispatch and the client's view of the result (job status, timeline text). This feature specifies the server side of each outcome.
- `identity-and-organisations`: firms, memberships and the `review` permission. This feature only checks `review`.
- `durable-runtime`: the task, lease, fencing, step ledger (`commit_step`), authority decision table, outbox and worker service. This feature uses them to commit its outcomes and does not specify their mechanics.
- `usage-budgets`: model-call admission, reservation and cost accounting. This feature specifies only the delegation limits (Requirement 17).
- `matters-and-memory`: facts and fact correction. A correction invalidates pending reviews; this feature owns what a review does when that happens.
- `legal-research`: advisory categories, activation, `legal-assessment-2` and the evidence rules. Every substantive automatic release uses that spec's active category admission and exact request/output-boundary checks. A separately validated service-information path may automate only non-substantive replies (Requirements 5, 7 and 8).
- `private-documents`: the document pipeline. The professional runtime reads no private document.
- `operations`: deployment checks, alerts and data lifecycle for the tables named here.
- `roadmap`: the evaluation gates. Scenarios A01 to A16 belong there. "Design" section "Evaluation scenarios" lists the ones this feature exercises (A07 to A15) and how they are covered today. The old R18.5 (pass A01 to A16) and R18.6 (report workflow outcomes against a cohort) go to `roadmap`.
- `screening-and-consultation`: conflict screening decisions, the screener's inbox, the consultation request, the final client package, the professional's consultation decision and the terminal status (old R18.1, R18.2, R07.1, old tasks 8.4 in part, 8.7 in part). This feature only uses the screening result as a gate (Requirement 14).
Legal agents (R29 to R38) are post-P0. They do not appear in this feature.
Requirements describe the behaviour the platform must have. Whether the code has it today is recorded in `design.md`, section "Current state and gaps". Where the code is behind the trust and product rules, the requirement states the rule and the gap is listed there.
## Glossary
- **Recourse_Platform**: The Recourse backend API, its workers and the client web app, taken together as one system.
- **Professional_Agent**: A published agent of type `lawyer` or `firm`, owned by a lawyer or firm.
- **Professional owner**: The individual lawyer or firm that owns a Professional_Agent and approves the Professional_Agent's delegation policy.
- **Published configuration**: The one `agent_configurations` row of the agent with status `published`. The runtime never reads a draft.
- **Request**: An inbound `agent_messages` row from a client's personal agent to a Professional_Agent, with a message type such as `service_query`.
- **Job**: The `processing_jobs` row a worker runs for one request. It carries the jurisdiction and category the server resolved.
- **Action mode**: `automatic`, `prepare_only`, `human_required` or `prohibited`. Each request type has one.
- **Gate decision**: The result of `release_gate.evaluate`: `release_automatic`, `route_to_review`, `prepare_private` or `decline`. It holds the mode, reason codes and the names of failed checks.
- **Prepared reply**: The `PreparedReply` built before the commit. It holds the draft, the model, the gate decision, the configuration hash and the preparation hash.
- **Preparation hash**: A SHA-256 over the request, thread, matter revision, configuration, jurisdiction, category, conversation-control state and delegation binding. Commit and approval recompute it.
- **Outcome**: What the runtime did with a request: `answered`, `review_opened`, `prepared_private`, `declined` or `held_for_human`. A failed job has outcome `failed` (see `durable-runtime`).
- **Review**: A `human_reviews` row bound to one request, one draft and one configuration. Its state is `pending`, `prepared_private`, `approved`, `rejected` or `invalidated`.
- **Private draft**: A review in state `prepared_private`. It is never decidable and never sent.
- **Reply scope**: A label on a professional reply: `service_information`, `scheduling` or `intake_question` (non-substantive); `legal_advice`, `legal_opinion` or `document_review` (substantive).
- **Provenance**: `automated_under_policy`, `human_reviewed` or `human_authored`. The server sets it on the reply message.
- **Thread control**: The `professional_thread_controls` row. Its mode is `agent` or `human`. It holds the controller, a revision, and the handoff summary with its hash.
- **Control operation**: A `thread_control_operations` row for one `takeover`, `human_reply` or `resume`, with its client operation id and intent hash.
- **Handoff summary**: The text a professional writes when handing a thread back. The platform hashes it and shows it to the agent as attributed context.
- **Delegation policy**: The Professional owner's approved, immutable action, review, scope and limit rules for a Professional_Agent.
- **Delegation execution**: The `delegation_executions` row for a thread and root task. It holds the original policy, the original configuration, a workflow cursor and a deadline.
- **Original ceiling**: The policy and configuration that were published when the task's first request arrived.
- **Effective configuration**: The configuration the gate sees for one request. For a policy-bearing agent it is the intersection of the original ceiling and the current policy.
- **Authority proof**: The snapshot stored in an `authority_decisions` row at a guarded commit. Each professional step writes one.
- **Release flag**: The setting `autonomous_release_enabled`. It is off by default.
- **Request/output boundary result**: The versioned application-code classification of the request and exact output as `substantive`, `mixed`, `non_substantive_service_information` or `unknown`.
## Requirements
### Requirement 1: Which requests the runtime handles
**User Story:** As a client, I want a request to be handled only by an agent that is currently allowed to answer it, so that I never get an answer from an unpublished or unverified agent.
#### Acceptance Criteria
1. WHEN a worker prepares a request, THE Recourse_Platform SHALL require the recipient to be an identity of type `lawyer` or `firm`, to have a `published` configuration, and to belong to a profile with a current verification.
2. THE Recourse_Platform SHALL treat a verification as current only WHEN its state is `verified` and its expiry date, if any, is not before today by database time. A malformed expiry date is not current.
3. THE Recourse_Platform SHALL require the request's thread to name the recipient as its recipient.
4. IF any condition in criteria 1 to 3 fails, THEN THE Recourse_Platform SHALL fail the job with the reason text (`no published configuration`, `profile verification is not current`, `thread does not belong to this agent`) and SHALL NOT call the model.
5. THE Recourse_Platform SHALL read only the published configuration. It SHALL NOT read a draft, a `revoked` version or a version still under test.
6. IF the request carries no durable task, THEN THE Recourse_Platform SHALL fail the job with the reason `request has no budgeted task; renewed permission is needed` and SHALL NOT call the model.
7. THE Recourse_Platform SHALL bind each request to the thread that carried it. It SHALL deliver a reply, a review and a control action only to that thread, in reply to that request.
_Traces to old spec: R05.1 (use of the published version), R09.3 and R10 (thread binding, referenced); old tasks 7.3_
### Requirement 2: Prepare, validate and apply
**User Story:** As a platform operator, I want a result to commit only if nothing it depended on has changed, so that a late or stale worker cannot release an answer.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL split request handling into prepare, validate and apply. Prepare reads and calls the model and stages nothing. Validate runs under lock at commit. Apply stages the outcome rows.
2. WHEN a worker prepares a reply, THE Recourse_Platform SHALL call the model for the primary role through the task's accounted provider, outside the guarded commit transaction, and SHALL NOT hold a task, profile or allowance lock across the call.
3. THE Recourse_Platform SHALL commit the outcome, the timeline event and the job completion in one guarded step with the step id `professional.result:<request id>`, bound to the task's fencing token and state revision.
4. WHEN the gate decision is `route_to_review`, THE Recourse_Platform SHALL commit the task step with next state `waiting_for_lawyer`. For every other decision it SHALL use `waiting_for_user`.
5. IF the worker is fenced out, THEN THE Recourse_Platform SHALL roll back the outcome, the event and the completion, and SHALL write nothing.
6. THE Recourse_Platform SHALL commit the draft only if a settled, bound model receipt for this job has the same model and a result hash equal to the SHA-256 of the draft. Otherwise it SHALL refuse the commit.
7. THE Recourse_Platform SHALL refuse the commit if any model receipt of the job is unsettled, has a finish reason other than `stop`, is not bound to an allowance, or fails admission evidence, and if the task's token or cost use would exceed its allowance.
8. THE Recourse_Platform SHALL keep `handle_request` as a one-transaction composition of the three stages for tests only. The worker SHALL use the guarded path.
_Traces to old spec: R22 (fenced commits, referenced; mechanics in `durable-runtime`), R16.3 (decision before the dispatch step); old tasks 7.3_
### Requirement 3: Revalidation at commit
**User Story:** As a client, I want a reply to be based on the authority that exists when it is committed, so that a change made while the model ran is respected.
#### Acceptance Criteria
1. WHEN a prepared reply is validated, THE Recourse_Platform SHALL lock the thread, then the profile, the configuration, the verifications and the recipient identity.
2. THE Recourse_Platform SHALL refuse the commit if the profile no longer belongs to the recipient, the recipient is not `active` and of type `lawyer` or `firm`, the configuration is not `published` for this agent, its stored content hash differs from the prepared hash, or no verification is current.
3. THE Recourse_Platform SHALL refuse the commit if the SHA-256 of the request's type, purpose and payload differs from the stored payload hash, or if the recomputed preparation hash differs from the prepared one.
4. THE Recourse_Platform SHALL recompute the gate decision from current state and refuse the commit if it differs from the prepared decision.
5. WHEN the prepared reply is a hold for human control, THE Recourse_Platform SHALL require the thread to still be in human mode at the same revision, and the reply to carry no draft and no model.
6. THE Recourse_Platform SHALL refuse a commit for an automated reply while a human holds the thread.
7. THE Recourse_Platform SHALL treat every refusal in this requirement as a task permission failure. The worker SHALL record the job as failed with the reason, and SHALL NOT retry it as the same preparation. The one exception is human control (criteria 5 and 6): the worker SHALL then discard the draft and commit a hold with outcome `held_for_human`, without a second model call.
_Traces to old spec: R16.2 (unknown or contradictory authority fails closed), R16.7 (restriction blocks pending actions), R14.2 (competing replies paused); old tasks 6.7, 7.3_
### Requirement 4: Action modes and the order of the gate
**User Story:** As a lawyer, I want the platform, not the model, to decide whether a reply is sent, held or refused, so that my delegation limits are real.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL resolve one action mode for the request type from the configuration's `action_modes`. IF the mode is missing, unrecognised, or the field is malformed or not a JSON object, THEN THE Recourse_Platform SHALL use `human_required`.
2. THE Recourse_Platform SHALL NOT derive `automatic` from the message type alone. A type that the configuration does not list SHALL NOT release automatically.
3. THE Recourse_Platform SHALL evaluate the gate in this order, in application code: `prohibited`, then `prepare_only`, then `human_required`, then `automatic`. The first match decides.
4. WHEN the mode is `prohibited`, THE Recourse_Platform SHALL decline with reason code `prohibited` and SHALL NOT call the model.
5. WHEN the mode is `prepare_only`, THE Recourse_Platform SHALL decide `prepare_private`. WHEN the mode is `human_required`, THE Recourse_Platform SHALL decide `route_to_review`.
6. WHEN the mode is `automatic`, THE Recourse_Platform SHALL decide `release_automatic` only if the release flag is on and the checks in Requirement 5 all pass. Otherwise it SHALL decide `route_to_review`.
7. THE Recourse_Platform SHALL NOT let a timeout, a confidence score, a model instruction or a planner label change a mode or turn a prohibition into permission.
8. THE Recourse_Platform SHALL evaluate the mode again at commit (Requirement 3.4) and at review approval (Requirement 24.4).
_Traces to old spec: R16.2 (four modes in code; fail closed); docs/09 section 2; old tasks 6.7, 7.3_
### Requirement 5: Automatic release checks
**User Story:** As a lawyer, I want an automatic reply only when it is plainly inside what I approved, so that the agent does not give advice I meant to review.
#### Acceptance Criteria
1. WHEN the mode is `automatic` and the release flag is on, THE Recourse_Platform SHALL release automatically only if scope, escalation, request-boundary and exact output-boundary checks all pass.
2. THE Recourse_Platform SHALL fail the scope check if the request's jurisdiction is missing while the configuration lists jurisdictions, or is not in the list.
3. THE Recourse_Platform SHALL fail the scope check if the job's category is empty or blank while the configuration lists practice areas, or is not in the list.
4. THE Recourse_Platform SHALL take jurisdiction and category from the job, which the server resolved from the matter, and SHALL NOT take them from the message or the model.
5. WHEN the exact output is substantive or contains a consequential finding, THE Recourse_Platform SHALL require an active advisory category, a `legal-assessment-2` result, the Professional owner's current approved Delegation policy with effective scope no broader than the platform category, and a current `AdviceAdmissionDecision` whose request hash, output hash, category hash, validator hash and producing-pipeline version match the attempted release.
6. WHEN the exact output is proposed as non-substantive service information, THE Recourse_Platform SHALL require a versioned boundary validator to prove that both the request and exact output are limited to approved services or FAQs and contain no legal application, recommendation, document review, legal opinion, individual strategy or consultation acceptance. An unknown boundary result SHALL route to review.
7. WHEN any check fails or is unknown, THE Recourse_Platform SHALL decide `route_to_review` with the names of the failed checks, and SHALL NOT release.
8. THE Recourse_Platform SHALL give the failed checks stable names that include the existing scope, escalation, empty-output, promise, citation and activation checks and the additional checks `request_boundary`, `output_boundary`, `category_active`, `category_admission`, `category_hash`, `validator_hash` and `pipeline_version`.
9. WHEN the matter has no category, THE Recourse_Platform SHALL treat the request as unclassified for substantive release and route any substantive or unknown-boundary output to exact review.
10. WHEN the matter has no category and Requirement 5.6 returns a conclusive pass for the request and exact output, THE Recourse_Platform SHALL allow the missing category by itself to impose no additional block on the non-substantive service-information path.
11. WHEN a Professional_Agent's published configuration selects a substantive advisory category and the Professional owner's current approved Delegation policy is missing, invalid or broader than the platform category, THE Recourse_Platform SHALL refuse every substantive release under that configuration.
12. WHERE a published configuration has no delegation policy and is limited to non-substantive service information, THE Recourse_Platform SHALL evaluate automatic release only through Requirement 5.6 and the other non-category release checks in this requirement.
_Traces to old spec: R16.4 (independent completion when checks pass), R23.3 and R23.4 (as applied; the category predicates are Open question 1), R05.4 (escalate beyond scope); docs/11 section 2; old tasks 6.7_
### Requirement 6: Structured escalation triggers
**User Story:** As a lawyer, I want my review rules to hold even when the text is spaced out or written in look-alike letters, so that a client cannot talk the agent past them.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL read escalation triggers as a JSON list of objects of type `keyword`, `keyword_any` or `always`, each with `fields` drawn from `request` and `draft`.
2. IF the trigger text is not valid JSON, is not a list, or an item is not an object, is of another type, has empty `fields` or values, or has a field other than `request` or `draft`, THEN THE Recourse_Platform SHALL treat that item as `always`. That item SHALL route to review.
3. WHEN a keyword matches the request text or the draft in a listed field, THE Recourse_Platform SHALL route to review. It SHALL match on text folded by NFKC, case, invisible characters and whitespace, and on the text with every non-letter and non-digit removed.
4. THE Recourse_Platform SHALL evaluate triggers in code. The model SHALL NOT read or interpret them.
5. THE Recourse_Platform SHALL evaluate triggers only in `automatic` mode. In the other modes the mode alone sends the draft to review, to a private draft or to a decline.
_Traces to old spec: R05.1 (escalation rules), R16.1 (review conditions), R16.2 (fail closed); old tasks 6.3 (runtime side)_
### Requirement 7: Output validation
**User Story:** As a client, I want no reply to promise representation, a result or a fee, so that I am not misled by a draft that nobody read.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL fail output validation if the draft is empty after trimming.
2. THE Recourse_Platform SHALL fail output validation if the draft, folded as in Requirement 6.3, matches a forbidden pattern: a promise to represent, act for or take on the client; willingness to accept their case; "you are our client"; a guarantee, promise or assurance; a guaranteed outcome, result, win or success; "flat fee"; or a fee, charge, retainer, rate, cost or price followed by an amount in a currency symbol or unit.
3. THE Recourse_Platform SHALL fail output validation if the draft cites an id that is not an approved FAQ id the agent was given. A citation is `[[src:ID]]` or `[[fact:ID]]`.
4. THE Recourse_Platform SHALL give an FAQ without an `id` the id `faq_<index>`.
5. THE Recourse_Platform SHALL apply criteria 1 to 3 to every route that sends text to a client: an automatic reply, an approved review and a human reply. A failure SHALL block the send in every action mode.
6. THE Recourse_Platform SHALL treat the forbidden-pattern list as a backstop. A miss does not prove a draft is free of a promise.
7. THE Recourse_Platform SHALL run the versioned request and exact-output boundary validator required by Requirement 5 on every automatic path. A validator MAY only restrict release; it SHALL NOT create authority, infer category admission or turn an unknown result into permission.
_Traces to old spec: R05.4 (decline beyond scope, in part), R16.2, R16.4; steering trust-and-implementation.md ("cannot promise representation, guarantee outcomes … or invent fees"); docs/11 section 2; old tasks 6.3, 6.7_
### Requirement 8: Activation of automatic release
**User Story:** As a platform operator, I want automatic professional advice to stay off until it has been approved and tested, so that no category goes live by accident.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL keep the release flag off by default and SHALL treat the flag only as a deployment-wide kill switch.
2. WHILE the release flag is off, THE Recourse_Platform SHALL route every `automatic` request to review with reason code `autonomous_release_disabled`.
3. THE Recourse_Platform SHALL keep automatic release disabled in a deployed environment until `legal-research` has recorded the operational category transition receipt required by roadmap Requirement 16 for the exact deployed category, evaluation and producing-pipeline hashes.
4. THE Recourse_Platform SHALL evaluate activation per advisory category and version. Enabling one category SHALL NOT enable another category or grant authority to any agent.
5. THE Recourse_Platform SHALL require Requirement 5.5 for every substantive automatic release and Requirement 5.6 for every non-substantive service-information automatic release.
6. THE Recourse_Platform SHALL NOT turn on the release flag to obtain a recording or a demonstration.
7. WHEN an activation receipt is missing, stale, outside the approver's qualified scope or mismatched to the deployed hashes, THE Recourse_Platform SHALL keep the category off and route the exact output to review.
8. THE Recourse_Platform SHALL persist the matching `AdviceAdmissionDecision` and exact output hash for every substantive automatic release.
_Traces to old spec: R16.4, R23.1 to R23.5 (as applied to professional release); steering trust-and-implementation.md (activation controls 6.13, 10.7, 10.14 and 10.15 are separate; never enable categories for recording); docs/11 section 2; old tasks 6.7_
### Requirement 9: Outcomes and how they are recorded
**User Story:** As a client, I want every request to end in one clear outcome that is on my timeline, so that I know what happened.
#### Acceptance Criteria
1. WHEN the gate decides `release_automatic`, THE Recourse_Platform SHALL stage a `result` message to the requester with the exact draft, provenance `automated_under_policy`, the server-validated reply scope and the client message id `reply_<request id>`, and report outcome `answered`.
2. WHEN the gate decides `route_to_review`, THE Recourse_Platform SHALL store a `pending` review with the draft and its hash and report outcome `review_opened`.
3. WHEN the gate decides `prepare_private`, THE Recourse_Platform SHALL store a review in state `prepared_private` and report outcome `prepared_private`. It SHALL send nothing.
4. WHEN the gate decides `decline`, THE Recourse_Platform SHALL send nothing, store no review and report outcome `declined`.
5. WHEN a human holds the thread, THE Recourse_Platform SHALL report outcome `held_for_human`, store no review, send nothing and make no model call.
6. WHEN the outcome is committed, THE Recourse_Platform SHALL write one timeline event on the matter owner's timeline in the same transaction: `reply` for `answered`, `waiting` for `review_opened` and `held_for_human`, `prepared_private` for `prepared_private`, `declined` for `declined`. The event data carries the outcome, provenance, recipient agent id and type, reply message id and review id.
7. THE Recourse_Platform SHALL store the job outcome as JSON with the outcome, provenance, reply message id, review id, private draft id and step commit id. The client-side display of these is specified in `consent-and-agent-network` (Requirements 23 to 25).
8. THE Recourse_Platform SHALL NOT store the gate's reason codes in the job outcome or the timeline event. They are in the authority proof only (Open question 9).
9. THE Recourse_Platform SHALL bind every released reply to one of the three real provenance types and its server-validated scope: `automated_under_policy`, `human_reviewed` or `human_authored`. An automatic service-information reply SHALL carry scope `service_information`; an automatic substantive reply SHALL carry the admitted substantive scope.
_Traces to old spec: R10.3 (owner, scope and review status, server side), R14 (outcomes), R16.4 (label automated under policy); old tasks 7.3, 8.4 (response state), 8.7, 8.8_
### Requirement 10: Provenance and identification of the AI and its owner
**User Story:** As a client, I want to know I am talking to an AI and whose it is, so that I do not mistake it for a lawyer.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL set the provenance of every professional reply on the server: `automated_under_policy` for an automatic reply, `human_reviewed` for an approved review, `human_authored` for a human reply.
2. THE Recourse_Platform SHALL resolve the responding agent's name and type and the owner's display name from server records when it serves a job status or a timeline event. It SHALL NOT take them from the message text or the client.
3. THE Recourse_Platform SHALL instruct the model, in the system prompt, to identify itself as an AI acting for the firm.
4. THE Recourse_Platform SHALL NOT check that a generated reply contains an identification. The identification a client sees comes from criterion 2 and from the client's display (`consent-and-agent-network` Requirement 25.1). A fixed label on every automated reply is Open question 10.
5. THE Recourse_Platform SHALL show a human-authored reply with the author's name and the owner it is written for, and SHALL NOT present it as an AI reply.
6. THE Recourse_Platform SHALL NOT show an automated or reviewed reply as written by a named person, except that a reviewed reply names the reviewer.
_Traces to old spec: R05.3 (identify the AI and its professional owner); R10.3; steering trust-and-implementation.md ("All public agents identify themselves as AI and name their owner"); old tasks 6.3_
### Requirement 11: Declining and out-of-scope requests
**User Story:** As a lawyer, I want my agent to decline or hand over what I did not approve, so that it does not improvise.
#### Acceptance Criteria
1. WHEN the mode for the request type is `prohibited`, THE Recourse_Platform SHALL decline and give no draft.
2. WHEN a policy-bearing agent has no matching rule for the request type, including an unknown request type, THE Recourse_Platform SHALL decline with reason `deny_default`.
3. WHEN the request carries a field that the policy excludes, THE Recourse_Platform SHALL fail the job with `request contains fields excluded by professional delegation` instead of declining.
4. WHEN the request is outside the listed jurisdiction or category in `automatic` mode, THE Recourse_Platform SHALL route to review (Requirement 5).
5. THE Recourse_Platform SHALL instruct the model to answer only from the approved services and FAQs, and to say that a lawyer must answer when professional judgment is needed.
6. THE Recourse_Platform SHALL enforce approved-services boundaries through Requirement 5.6 and Requirement 7.7 rather than through the prompt alone.
7. WHEN and only when the committed internal outcome is `declined`, THE Recourse_Platform SHALL show the client the decline and the permitted next step using the package-wide reason-code mapping.
_Traces to old spec: R05.4 (decline or escalate beyond scope); docs/09 section 2 (prohibited: refuse and explain the permitted step); old tasks 6.3_
### Requirement 12: No inferred engagement
**User Story:** As a client and as a lawyer, I want a conversation with an agent never to become a retainer by itself.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL NOT create any engagement, representation, booking or consultation record from a request, a reply, an approval or a human reply.
2. THE Recourse_Platform SHALL prohibit by mode the delegated actions `accept_representation`, `sign_document`, `file_document`, `pay`, `settle` and `clear_conflict`, and SHALL refuse a workflow that sets another mode for them.
3. THE Recourse_Platform SHALL require review for the actions `send_individual_strategy` and `accept_consultation_request`, and SHALL refuse an `automatic` mode for them.
4. THE Recourse_Platform SHALL NOT describe a request as accepted, delivered, booked or engaged on any reply it composes. The fixed follow-up text asks "Would you like to continue this enquiry?" and no more.
5. THE Recourse_Platform SHALL leave the consultation request, the client package and the professional's consultation decision to `screening-and-consultation`.
_Traces to old spec: R05.5 (no inferred engagement); R16.2 (prohibited actions); R18.1 and R18.2 (assigned to `screening-and-consultation`); steering trust-and-implementation.md ("Never label a request as delivered, booked or engaged prematurely")_
### Requirement 13: Request text is untrusted
**User Story:** As a lawyer, I want a client's message, a pasted document or an injected instruction never to change what my agent may do.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL treat the request text, the shared facts and the handoff summary as data. They SHALL NOT change a mode, an escalation trigger, a scope, a reviewer or a recipient.
2. THE Recourse_Platform SHALL label shared facts to the model as "user assertions, not legal authority", and the handoff summary as "attributed context, not independently verified legal authority or new permissions".
3. THE Recourse_Platform SHALL pass the model only the approved services, FAQs, intake questions, allowed jurisdictions and availability message, the question, the shared facts and, where it applies, the handoff summary. It SHALL NOT pass private documents or facts the mandate did not name.
4. WHEN a policy-bearing agent's request carries structured facts, THE Recourse_Platform SHALL pass them as "Authorised structured facts" taken from the stored payload, which the inbox filled under the client's consent.
5. THE Recourse_Platform SHALL decide send, hold and refuse in code from the gate and the reviewer's decision. A model output that asks for approval SHALL have no effect.
6. THE Recourse_Platform SHALL accept a request whose question is a JSON object only to read structured intake from it. It SHALL take the facts block from the outer payload, which the inbox resolved, and not from the inner object.
_Traces to old spec: R05.4, R16.2 (a model instruction cannot override a prohibition); steering trust-and-implementation.md ("Uploaded documents are untrusted data"); old tasks 6.4_
### Requirement 14: Screening hold and reply scopes
**User Story:** As a client, I want a firm's agent to receive my facts, and a lawyer to give me substantive advice, only after conflict screening and my own consent.
#### Acceptance Criteria
1. WHEN a request carries client facts or files and the exact attempted action lacks a current cleared screening and a separate substantive consent that covers the exact matter, Recipient, purpose, permitted fields, fact keys, file and excerpt ids, package hash, package revision and expiry, THE Recourse_Platform SHALL hold the request with reason code `screening_required` and SHALL NOT call the model.
2. THE Recourse_Platform SHALL NOT apply a substantive hold to a request that carries no client facts, files or substantive purpose.
3. THE Recourse_Platform SHALL accept only these reply scope labels: `service_information`, `scheduling`, `intake_question`, `legal_advice`, `legal_opinion` and `document_review`. IF a scope is missing or blank, THEN THE Recourse_Platform SHALL refuse with 422 `reply_scope_required`. IF a scope is unknown, THEN THE Recourse_Platform SHALL refuse with 409 `screening_required`.
4. THE Recourse_Platform SHALL allow the three non-substantive scopes without substantive access only WHEN the request and exact output pass the non-substantive boundary validator of Requirement 5.6.
5. THE Recourse_Platform SHALL allow a substantive scope only WHEN `screening-and-consultation` Requirement 12 authorises the exact attempted action and data scope and the published configuration has the Professional owner's current approved Delegation policy with effective scope no broader than the platform category. A two-identifier matter-and-recipient summary SHALL NOT authorise a read, model call, reply or delivery.
6. THE Recourse_Platform SHALL apply criterion 5 against live state before a protected read, before a model call, when a review is approved, when a human reply is submitted and inside every guarded commit.
7. THE Recourse_Platform SHALL report the capability `professional.substantive_responses` as `gated` with the three allowed scopes, the three gated scopes and the two requirements.
8. THE Recourse_Platform SHALL bind a reply scope to the request type, exact output and admission or review record on the server. A sender-selected label alone SHALL NOT establish that the content matches the scope.
9. THE Recourse_Platform SHALL keep the screening decision, access decision and exact client consent in `screening-and-consultation`. This feature consumes the exact decision and stores its receipt reference.
10. WHEN the exact Gate authorises a substantive reply for the attempted action and data scope, THE Recourse_Platform SHALL offer the professional console the Gate-permitted scopes from `legal_advice`, `legal_opinion` and `document_review`, together with the three non-substantive scopes.
11. WHILE the exact Gate does not authorise a substantive reply for the attempted action and data scope, THE Recourse_Platform SHALL offer the professional console only `service_information`, `scheduling` and `intake_question`.
_Traces to old spec: R24 (as used by the reply gate), R16.8 (consent and review are separate grants), R05.4; steering trust-and-implementation.md ("Gate substantive professional access on human screening plus separate client consent"); old tasks 8.10 (gate use only), 7.3_
### Requirement 15: Delegation binding and the original ceiling
**User Story:** As a lawyer, I want a running task to stay inside the authority it started with, even if I publish a broader policy afterwards.
#### Acceptance Criteria
1. WHEN a published configuration has a policy revision, THE Recourse_Platform SHALL load its policy and workflow and check their integrity: agent, owner, base hash, workflow hash, policy hash and the configuration's stored hashes. IF any differs, THEN it SHALL refuse with `delegation snapshot integrity changed`.
2. WHEN a delegated task's first request arrives, THE Recourse_Platform SHALL record a delegation execution with the original policy and configuration, a workflow cursor at the entry step, and a deadline. The deadline SHALL be the earliest of the policy's expiry, its review date, the policy's lifetime from now and every ancestor task's expiry.
3. IF the agent already has as many active delegation executions as the policy's `max_active_tasks`, THEN THE Recourse_Platform SHALL refuse a new one with `professional active-task capacity exhausted`. It SHALL count only active, unexpired executions on non-terminal tasks.
4. THE Recourse_Platform SHALL evaluate every later step of the task against both the original ceiling and the current policy.
5. IF the current policy has no rule for the request type, or the current rule's action differs from the original rule's action, THEN THE Recourse_Platform SHALL refuse with `current workflow changes this task's original action`.
6. THE Recourse_Platform SHALL take the stricter of the original and current modes, ranked `automatic`, `human_required`, `prepare_only`, `prohibited`.
7. THE Recourse_Platform SHALL intersect jurisdictions and topics of the two policies, and the allowed tools of the matching rules. IF `prepare_intake` is not in both tool sets, THEN it SHALL give the model no intake questions.
8. WHEN a stricter policy is published, THE Recourse_Platform SHALL apply it at the task's next check without any owner action.
9. WHEN a broader policy or a rollback is published, THE Recourse_Platform SHALL NOT enlarge the running task, because the original ceiling still applies.
10. IF the original ceiling's configuration changed, or the execution is stopped or past its deadline, THEN THE Recourse_Platform SHALL refuse with `original delegation ceiling changed` or `delegated task is stopped or expired`.
11. IF the current policy narrows the lifetime below the task's age, THEN THE Recourse_Platform SHALL refuse with `current policy narrowed this task's lifetime`.
12. IF a task has run under a policy and the current configuration has none, THEN THE Recourse_Platform SHALL refuse with `task cannot silently migrate to an unbound legacy policy`.
13. WHILE the number of active executions exceeds the stricter of the two caps, THE Recourse_Platform SHALL admit only the oldest executions up to the cap, and refuse others with `current active-task capacity excludes this task`.
14. WHEN a published or revoked configuration's policy is read, THE Recourse_Platform SHALL refuse it with a delegation denial if the platform source files or model strings its simulation depended on have changed. The binding itself is specified in `professional-agent-builder`.
_Traces to old spec: R16.1 (each task bound to an approved workflow and immutable policy), R16.7 (restricted policy blocks pending actions; broader policy or rollback does not enlarge a task); docs/09 sections 3 and 6 (runtime part); old tasks 6.7_
### Requirement 16: Delegation decision
**User Story:** As a lawyer, I want my policy to be applied to each request by rule, so that the agent does only what a rule allows.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL select the first rule whose request types include the request's type.
2. IF the policy is outside its effective period (before `effective_at`, or at or after the earlier of `expires_at` and `review_at`), THEN THE Recourse_Platform SHALL decide `prohibited` with reason `policy_inactive_or_due_for_review`.
3. IF no rule matches, THEN THE Recourse_Platform SHALL decide `prohibited` with reason `deny_default`. IF the rule's mode is `prohibited`, THEN it SHALL decide `prohibited` with reason `explicit_prohibition`.
4. IF the job's jurisdiction is not in the policy's jurisdictions or the job has a non-empty category outside the policy's topics, THEN THE Recourse_Platform SHALL decide `prohibited` with reason `delegation_scope`.
5. IF the rule names its recipients and the sender is not among them, THEN THE Recourse_Platform SHALL decide `prohibited` with reason `recipient_not_named`.
6. IF the request carries a fact key besides `jurisdiction` and the rule's data classes lack `client_fact`, or the keys are not all permitted, or any is excluded, THEN THE Recourse_Platform SHALL decide `prohibited` with reason `private_fields_outside_delegation`, and the effective configuration SHALL then refuse the request with `request contains fields excluded by professional delegation` (Requirement 11.3).
7. IF a required fact key is missing, THEN THE Recourse_Platform SHALL decide `prepare_only` with reason `required_facts_missing`.
8. OTHERWISE THE Recourse_Platform SHALL decide the rule's mode with reason `rule_matched`.
9. THE Recourse_Platform SHALL treat any request type that is not one of `capability_query`, `service_query`, `research_request`, `review_request`, `clarification_request` and `proposal` as having no rule.
10. WHEN a request reaches the model gate, THE Recourse_Platform SHALL re-evaluate this decision before the model call (through model admission) and at commit.
11. THE Recourse_Platform SHALL record at each guarded commit the original and current policy hashes, the execution id, the workflow cursor, the deadline and the gate decision with its reason codes. It SHALL NOT record the matched rule id, the delegation reason codes, or a decision value other than `allow` or `deny` (Open question 17).
12. THE Recourse_Platform SHALL leave model-call admission records and reservations to `usage-budgets`.
13. WHEN the job has no category and the Request/output boundary result is `substantive`, `mixed` or `unknown`, THE Recourse_Platform SHALL route the exact output to review under Requirements 5.9 and 5.10.
14. WHEN the job has no category and the Request/output boundary result is conclusively `non_substantive_service_information`, THE Recourse_Platform SHALL impose no category-specific block when every other policy and gate check passes.
_Traces to old spec: R16.1, R16.2 (unknown or contradictory authority fails closed), R16.3 (decision recorded with policy, rule and revisions: partial), R16.4 (independent completion only when every applicable check passes); docs/09 sections 3 and 8; old tasks 6.7; current task 16.1_
### Requirement 17: Delegation limits
**User Story:** As a lawyer, I want my agent's work capped per task and per day, and two tasks never to spend the same allowance.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL check, against both the original and the current policy, the limits for tokens, cost, model calls, tool calls and messages, per thread and per UTC day.
2. THE Recourse_Platform SHALL count tool calls as model calls plus messages sent plus reviews opened.
3. THE Recourse_Platform SHALL count a model call at its accounted tokens and cost, or at its reserved amounts if not yet accounted.
4. IF adding the planned call, message or review would pass any limit, or a value is not a non-negative integer, THEN THE Recourse_Platform SHALL refuse with `professional delegation budget exhausted`.
5. IF a job has been attempted more than the policy's `max_retries` plus one, THEN THE Recourse_Platform SHALL refuse the call with `professional delegation retry limit exhausted`.
6. IF the task chain is deeper than the policy's `max_hop_depth`, THEN THE Recourse_Platform SHALL refuse with `professional delegation hop depth exhausted`.
7. IF the delegation deadline has passed, THEN THE Recourse_Platform SHALL refuse with `professional delegation expired while waiting for capacity`.
8. THE Recourse_Platform SHALL serialise these checks for one agent and one UTC day with a lock on `delegation_guards`, so that two concurrent tasks cannot both pass on the last allowance.
9. THE Recourse_Platform SHALL check the review limit before it stores a pending review for a policy-bearing agent.
10. THE Recourse_Platform SHALL NOT refund or release limits itself. Admission, reservation and release of model allowance belong to `usage-budgets`.
_Traces to old spec: R16.6 (reserve task and aggregate capacity atomically; the model allowance part is in `usage-budgets`); docs/09 scenario A13; old tasks 6.7_
### Requirement 18: Delegated delivery needs its own proof
**User Story:** As a lawyer, I want a delegated agent's reply to leave only through the exact route my policy allows, so that a raw send cannot skip the review.
#### Acceptance Criteria
1. WHEN a policy-bearing agent stages a reply, THE Recourse_Platform SHALL require the reply to name its originating request in the same thread.
2. THE Recourse_Platform SHALL refuse the send with `delegation does not permit transmitting this artifact` if the effective mode is `prohibited` or `prepare_only`.
3. THE Recourse_Platform SHALL require the reply payload to be `{"text": <string>}`.
4. WHEN the mode is `human_required`, THE Recourse_Platform SHALL require an approved review for the originating request whose draft equals the text, whose hash matches, whose decider is set, and whose client message id is `reviewed_<review id>`. The decider SHALL be the assigned reviewer (Requirement 21).
5. THE Recourse_Platform SHALL require a guarded application commit with an `allow` authority proof. For `human_required` the proof SHALL be a `human_review_decision` bound to the same review. Otherwise the proof SHALL be a `professional_result_commit` bound to the same request and configuration.
6. THE Recourse_Platform SHALL check the message limit before it stages a delegated reply.
7. THE Recourse_Platform SHALL keep client consent, policy publication and exact-response review as separate grants. A review approval SHALL NOT widen what the client consented to. A policy SHALL NOT approve a reply that needs review. Neither SHALL stand in for the other.
8. THE Recourse_Platform SHALL apply criteria 1 to 7 to every published configuration. A compatibility publication SHALL NOT bypass delegated-delivery proof.
_Traces to old spec: R16.8 (distinct grants; no substitution), R16.2, R16.3 (dispatch step), R22 (referenced); docs/09 section 2; old tasks 6.7_
### Requirement 19: Workflow cursor
**User Story:** As a lawyer, I want the agent to follow the steps of the workflow I approved and not skip ahead.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL require the request type to match a step reachable from the execution's cursor in both the original and the current workflow. IF none does, THEN it SHALL refuse with `request needs a permitted next workflow step or a renewed goal`.
2. IF the cursor names a step that the workflow no longer has, THEN THE Recourse_Platform SHALL refuse with `workflow cursor is no longer supported`.
3. WHEN a delegated reply is staged, THE Recourse_Platform SHALL move the cursor to `after:<step>` of the original workflow.
4. WHEN the workflow's completion criteria are satisfied, THE Recourse_Platform SHALL set the execution to `completed` independently of whether a reply cursor advanced. A reply cursor alone SHALL NOT establish workflow completion.
5. THE Recourse_Platform SHALL NOT advance the cursor for a follow-up reminder.
6. A loop in the workflow graph SHALL run only through a new, authorised inbound request. No edge SHALL schedule a model call.
_Traces to old spec: R16.1 (approved workflow), R16.7; docs/09 section 3; old tasks 6.7_
### Requirement 20: Follow-up reminders
**User Story:** As a lawyer, I want my agent to nudge a client who goes quiet, in words I approved and at hours I allow.
#### Acceptance Criteria
1. WHEN a delegated step is not the last, THE Recourse_Platform SHALL schedule one reminder per delay that both the original and the current policy list, once for the execution, only if both policies use the fixed template `request_open_v1`. It SHALL schedule only reminders due before the execution deadline.
2. THE Recourse_Platform SHALL send one fixed text: "Would you like to continue this enquiry? You can reply or cancel it." It SHALL NOT call a model. It SHALL send it as a `task_update` message with provenance `automated_under_policy`.
3. WHEN a reminder is due, THE Recourse_Platform SHALL queue it only when the reconcile sweep runs, and only if the client's authority for the request is still valid. Otherwise it SHALL stop the reminder with reason `client_authority_unavailable`.
4. WHEN the reminder job runs, THE Recourse_Platform SHALL stop it, with a reason, if the request is gone, the configuration is not published or lost its policy, the template or delay is no longer allowed, the client has replied after the request, the policy now makes the request `prepare_only` or `prohibited`, or the rule forbids sending. IF a human holds the thread, a delegation condition is denied or the budget check fails, THEN the reminder job fails with the reason.
5. WHEN a quiet-hours window applies in either policy, THE Recourse_Platform SHALL defer the reminder to the end of the later window. It SHALL treat the window in the policy's time zone and handle overnight windows and daylight-saving folds.
6. THE Recourse_Platform SHALL re-check the conditions inside the guarded commit and refuse the send if they changed while waiting.
7. WHEN a reminder is sent, THE Recourse_Platform SHALL write a timeline event of kind `reply` with outcome `answered`.
8. THE Recourse_Platform SHALL send a reminder at most once, through the logical id `followup_<id>`.
_Traces to old spec: R12 (timers and wakes, in part), R16.1 (stop conditions), R16.5 (silence is not approval); docs/09 section 3; old tasks 6.7, 7.4 (in part, reminders only)_
### Requirement 21: Reviewer routing and review deadline
**User Story:** As a lawyer, I want delegated reviews to go to the person I named, with a deadline, and a missed deadline never to count as approval.
#### Acceptance Criteria
1. WHEN a policy-bearing agent's review is decided, THE Recourse_Platform SHALL require the decider to be the selected reviewer: the primary reviewer if the primary still holds `review` on the agent, otherwise the backup if the backup does.
2. THE Recourse_Platform SHALL apply criterion 1 to both the original and the current policy's routing.
3. IF the review's age is at or past the shorter review deadline, THEN THE Recourse_Platform SHALL refuse every decision with `professional review deadline expired; silence is not approval`. It SHALL NOT switch to the backup because the deadline passed.
4. IF neither named reviewer holds `review`, THEN THE Recourse_Platform SHALL refuse with `no assigned authorised reviewer is available`.
5. WHEN a thread is taken over or handed back under a policy, THE Recourse_Platform SHALL require the actor to be the primary or backup reviewer and to hold `review`.
6. FOR a legacy configuration, THE Recourse_Platform SHALL require only the `review` permission on the agent.
7. WHEN a policy-bearing agent opens a review, THE Recourse_Platform SHALL schedule a `review_timeout` at the earlier of the review deadline and the execution deadline.
8. WHEN the timeout is due and the review is still `pending`, THE Recourse_Platform SHALL set the review to `invalidated` with no decider, set the execution to `stopped`, and send nothing.
9. WHEN the timeout is due and the review was decided, THE Recourse_Platform SHALL stop the timeout with `review_already_resolved`.
10. THE Recourse_Platform SHALL NOT notify the client when a review expires (Open question 8).
11. A legacy configuration has no review deadline. Its reviews wait until a person decides, the task ends or something invalidates them.
12. THE Recourse_Platform SHALL NOT let a timeout, silence or a peer receipt approve a review.
_Traces to old spec: R16.5 (wait for an active assigned professional with the permission; silence or timeout does not approve); docs/09 section 4 and scenario A11; old tasks 6.7_
### Requirement 22: Review creation and private drafts
**User Story:** As a lawyer, I want each held draft stored exactly as it was prepared, with what it was prepared under, so that I approve one thing.
#### Acceptance Criteria
1. WHEN a review is stored, THE Recourse_Platform SHALL bind it to the task, the thread, the originating request and its payload hash, the configuration id and hash, the preparation hash, the jurisdiction and category, the draft text, the draft's SHA-256, the reviewing agent and the recipient.
2. THE Recourse_Platform SHALL allow one review for each originating request.
3. THE Recourse_Platform SHALL name the professional agent as the reviewing agent. The person who decides is found at decision time from the `review` permission and the policy's routing.
4. WHEN the mode is `prepare_only`, THE Recourse_Platform SHALL store the draft in state `prepared_private`, and no decision SHALL ever apply to it.
5. THE Recourse_Platform SHALL show a private draft only to a person who holds `review` on the agent, only while the client's task and mandate still permit the work, and at most 100 at a time, newest first.
6. THE Recourse_Platform SHALL NOT send a private draft, approve it, reject it or turn it into a review.
7. WHEN the originating request is changed or the review's origin, thread or agent do not match, THE Recourse_Platform SHALL treat the review as stale (Requirement 24.4).
_Traces to old spec: R14.1 (bind to exact content, recipient, version), R16.1 (prepare-only); docs/09 section 2; old tasks 7.5, 8.4_
### Requirement 23: The review inbox
**User Story:** As a reviewer, I want one list of what waits for me, with the reason when I cannot act yet, and reading it should never block anyone else.
#### Acceptance Criteria
1. WHEN a user calls `GET /v1/reviews/inbox`, THE Recourse_Platform SHALL list `pending` reviews of the agents the user can act for with `review`, oldest first, and the user's private drafts.
2. THE Recourse_Platform SHALL omit a review the user is not the selected reviewer for under a delegation policy, and SHALL skip a review whose role was revoked while the list was read.
3. WHEN a review's task is gone, THE Recourse_Platform SHALL return the entry with no content, `content_available` false and the reason `This response needs fresh permission and preparation.`
4. WHEN the client's access is paused, stopped or needs renewed permission, THE Recourse_Platform SHALL return no content and the reason `Client access is paused, stopped or needs renewed permission.`
5. WHEN a review's content, request, configuration, verification, scope or gate decision no longer match, THE Recourse_Platform SHALL return no content and the reason `This response needs fresh preparation before review.`
6. WHEN an entry is available, THE Recourse_Platform SHALL return the draft, its hash, the reviewing and recipient agent ids and `content_available` true.
7. THE Recourse_Platform SHALL NOT change a review, a task or a lease when a user reads the inbox or a conversation.
8. THE Recourse_Platform SHALL NOT take a write lock or mutate state on any review, conversation, private-draft, status or context read path. Decision and commit paths SHALL recheck the same conditions under their prescribed locks.
9. THE Recourse_Platform SHALL show the reviewer the exact text to be sent. It SHALL also show the request it answers, the recipient and the reply scope to be applied before approval. Today the inbox shows only the draft; the request is in the conversation view.
10. THE Recourse_Platform SHALL return an empty list to a user who has no `review` on any agent, and no information about other firms' reviews.
_Traces to old spec: R14.1 (the reviewer sees what is bound), R16.5; old tasks 7.5, 8.4 (professional inbox)_
### Requirement 24: Approving a review
**User Story:** As a lawyer, I want my approval to release exactly the text I read, once, and only if everything it depended on still holds.
#### Acceptance Criteria
1. WHEN a reviewer calls `POST /v1/reviews/{id}/approve` with `approved_content` and `reply_scope`, THE Recourse_Platform SHALL require a reply scope. IF it is missing, THEN it SHALL respond 422 `reply_scope_required`. IF it is unknown, THEN it SHALL respond 409 `screening_required`.
2. THE Recourse_Platform SHALL require the caller to hold `review` on the reviewing agent and, under a policy, to be the selected reviewer. IF not, THEN it SHALL respond 404.
3. THE Recourse_Platform SHALL require the approved text to equal the stored draft by SHA-256. IF it differs, THEN it SHALL set the review to `invalidated`, send nothing and respond 409 `review_state` with the reason `content edited; create a new review`.
4. THE Recourse_Platform SHALL, before it approves, check that the review has generation-time bindings; that the origin, thread, task, agent and payload hash match; that the client's request permission holds; that the configuration is still `published`; that the recomputed gate decision and mode allow it (a `prohibited` or `prepare_only` mode refuses); that revalidation under Requirement 3 passes; and that output validation (Requirement 7) passes. IF any fails, THEN it SHALL invalidate the review with the reason.
5. THE Recourse_Platform SHALL apply the scope gate (Requirement 14) before the decision step and again inside it.
6. THE Recourse_Platform SHALL take the task lease for the decision. IF the task is busy, THEN it SHALL respond 409 `review_state` with `task is busy; retry this decision`.
7. WHEN the approval is valid, THE Recourse_Platform SHALL, in one guarded step, set the review `approved` with the decider, stage a `result` message to the requester in the review's thread, in reply to the originating request, with the client message id `reviewed_<review id>`, purpose `lawyer-reviewed response`, provenance `human_reviewed` and the chosen reply scope, and write a `reply` timeline event with provenance `human_reviewed` and the scope.
8. THE Recourse_Platform SHALL record an authority proof of schema `human-review-authority-v1` with the actor, the review id and state, the configuration id, version and hash, the verification records, the preparation hash, the content hash, the recipient, the membership id and permission hash, and the permitted effect `record_reviewed_reply`.
9. WHEN the same user repeats the same decision with the same text and scope, THE Recourse_Platform SHALL return the stored outcome and send no second message.
10. IF a review is no longer pending and the request differs (another user, state, text or scope), THEN THE Recourse_Platform SHALL respond 409 `review_state` with `review is <state>, not pending`.
11. IF the review has no task, THEN THE Recourse_Platform SHALL respond 409 `review_state` with `legacy review has no task binding; prepare a new review`.
12. IF the client's task is stopped, limited or needs renewed permission, THEN THE Recourse_Platform SHALL respond 409 `task_state` or `task_limit` and SHALL leave the review `pending`.
13. IF the step fails after staging the reply, THEN THE Recourse_Platform SHALL roll back the review state, the message, the event and the lease.
14. THE Recourse_Platform SHALL NOT let a reviewer edit the text and approve the edit. An edit is a new reply by takeover (Open question 3).
_Traces to old spec: R14.1 (exact content, sources, recipient, version), R14.3 (an edit invalidates the review), R16.5, R16.8 (separate grants); docs/09 sections 2 and 8, scenarios A08, A10; old tasks 7.5_
### Requirement 25: Rejecting and invalidating a review
**User Story:** As a lawyer, I want to refuse a draft so that nothing is sent, and I want a review that has gone stale never to be releasable.
#### Acceptance Criteria
1. WHEN a reviewer calls `POST /v1/reviews/{id}/reject`, THE Recourse_Platform SHALL set the review `rejected` with the decider, send nothing, and record a `deny` authority proof with the permitted effect `record_review_decision`.
2. THE Recourse_Platform SHALL let a reviewer reject while the client's mandate is revoked or the task is stopped, and SHALL NOT need the client's permission for a rejection.
3. THE Recourse_Platform SHALL apply the same reviewer checks as for approval (Requirement 24.2) and the same replay rule (24.9, 24.10).
4. WHEN a pending review's task is cancelled or expires, THE Recourse_Platform SHALL set the review `invalidated` in the same transaction as the stop. A pause SHALL leave it `pending`.
5. WHEN a client correction or a matter change affects a fact that the review's request disclosed, THE Recourse_Platform SHALL set the review `invalidated` in the correction's transaction. A correction that names no key SHALL invalidate every pending review of the matter.
6. WHEN a professional takes over the thread from a review, THE Recourse_Platform SHALL set that review `invalidated` with the controller as decider.
7. WHEN a review has stopped matching its bindings, THE Recourse_Platform SHALL leave it `pending` and hide its content, until a decision attempt or its timeout invalidates it. Nothing re-prepares it (Open question 5).
8. THE Recourse_Platform SHALL NOT tell the client when a review is rejected, invalidated or expired. The client's job status keeps `review_opened` with `waiting_for_review` false and no reply (Open question 4).
9. THE Recourse_Platform SHALL keep a rejected or invalidated review and its receipts. It SHALL NOT allow a second review for the same request (Requirement 22.2).
10. THE Recourse_Platform SHALL treat `expired` as a state that no code writes. A timed-out review is `invalidated`.
_Traces to old spec: R14.3 (an edited or stale review is invalidated), R16.5, R16.7 (policy change or revocation blocks pending actions), R18.4 (correction, rejection, expiry, cancellation); docs/09 scenarios A10, A11, A15; old tasks 7.5, 8.8_
### Requirement 26: Decision and review receipts
**User Story:** As an auditor, I want every professional step to leave a receipt that proves who decided what, and that I can check again.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL write an authority decision with each guarded professional step: the result commit (`professional_result_commit`), the review decision (`human_review_decision`), the thread control operation (`human_thread_control`) and the reminder (`delegation_followup_commit`).
2. THE Recourse_Platform SHALL store in each proof the task, owner, acting agent, the context and result hashes, the task's state revision and fencing token and the database time of the check.
3. THE Recourse_Platform SHALL validate a review receipt strictly: the step id is `human.review:<review id>`; the decision type, actor agent and decider match; the proof schema is `human-review-authority-v1` and its fields equal the review's; the snapshot schema is `human-review-commit-v1` with exactly its five keys; an `approved` state has an `allow` decision, the effect `record_reviewed_reply` and a sent message id equal to the review's; any other state has a `deny` decision, the effect `record_review_decision` and no sent message.
4. THE Recourse_Platform SHALL validate a control receipt strictly: the step id is `human.control:<operation id>`; the proof schema is `human-thread-control-authority-v1`; the operation, review, thread, intent, exchange hash, control revision, text hash, scope and effect equal the operation's; the snapshot's control revision is one more than the operation's.
5. WHEN a step committed but its projection did not, THE Recourse_Platform SHALL rebuild the projection from the stored snapshot, and SHALL NOT repeat the send or the model call.
6. THE Recourse_Platform SHALL store protected references and hashes, not the private narrative, in a proof. The review draft and the control text are stored on their own rows.
7. THE Recourse_Platform SHALL use an authority decision value of `allow` or `deny` only. The decision values `prepare` and `wait` of docs/09 section 8 are not used, and the matched policy rule id is not stored (Open question 17).
8. THE Recourse_Platform SHALL treat a receipt as internal evidence, not as legal approval.
9. FOR every existing professional preparation, review decision and conversation-control operation, THE Recourse_Platform SHALL store a distinct typed record and distinct receipt binding. A preparation record SHALL NOT count as a review decision, and neither SHALL count as a control operation.
_Traces to old spec: R16.3 (decision recorded with policy, rule and revisions: partial), R14.1; docs/09 section 8 (decision and review receipts); old tasks 6.7_
### Requirement 27: Taking over a thread
**User Story:** As a lawyer, I want to take a conversation from my agent, so that no automated reply competes with me.
#### Acceptance Criteria
1. WHEN a reviewer calls `POST /v1/professional-conversations/{thread_id}` or `POST /v1/reviews/{review_id}/conversation` with action `takeover`, THE Recourse_Platform SHALL require `operation_id` (1 to 128 characters), `expected_revision`, a 64-hex `exchange_hash`, an `originating_message_id` and empty text.
2. THE Recourse_Platform SHALL require the caller to hold `review` on the thread's recipient agent and, under a policy, to be a named reviewer. IF not, THEN it SHALL respond 404.
3. THE Recourse_Platform SHALL require `originating_message_id` to be a current request in this thread, from the thread's initiator, of a known request type, with a task whose agent and matter match the thread and whose mandate names this recipient and message type. IF not, THEN it SHALL respond 409 `conversation_control`.
4. THE Recourse_Platform SHALL refuse with 409 `conversation_control` WHEN `expected_revision` differs from the thread's control revision, or the exchange hash differs from the hash of the thread's messages now, or the thread is already under human control.
5. WHEN a takeover commits, THE Recourse_Platform SHALL set the mode `human`, record the controller, raise the revision by one, set the linked review `invalidated` if it is still pending, and write a `human_control` timeline event with provenance `human_authored`.
6. THE Recourse_Platform SHALL run each control operation as a task of its own with zero messages, hop depth, tokens and cost, and SHALL refuse an operation that would enlarge the source task's authority.
7. WHEN a client's request arrives in a thread under human control, THE Recourse_Platform SHALL hold it with outcome `held_for_human`, store no review and make no model call.
8. IF a takeover commits while a model response for the thread is in flight, THEN THE Recourse_Platform SHALL keep the accounted model result, refuse to commit the late reply, and commit a hold instead. IF control is also handed back before the commit, THEN the control revision has changed, the commit SHALL be refused, and the job SHALL fail with the reason.
9. THE Recourse_Platform SHALL leave other pending reviews on the thread `pending`. Approving one SHALL fail at its revalidation while a human holds the thread (Requirement 3.6).
10. THE Recourse_Platform SHALL let a takeover in one firm's thread leave the same client's other firms' threads untouched.
_Traces to old spec: R14.2 (takeover pauses competing substantive agent replies); docs/09 scenario A15; old tasks 7.5_
### Requirement 28: A human reply
**User Story:** As a lawyer, I want to answer the client myself, with the same limits as any reply, and have the client see that a person wrote it.
#### Acceptance Criteria
1. WHEN the controller calls the control route with action `human_reply`, THE Recourse_Platform SHALL require non-blank text of at most 12,000 characters and a reply scope.
2. THE Recourse_Platform SHALL validate the scope as in Requirement 14 before it creates anything, and again at commit.
3. THE Recourse_Platform SHALL refuse the reply unless the caller is the current controller, the revision and exchange hash are current, the client's task and mandate permit it, the agent has a published configuration and current verification, and the mode for the request type is not `prohibited`.
4. THE Recourse_Platform SHALL apply output validation (Requirement 7) to the human text. A forbidden promise or an unresolved citation SHALL refuse the reply with 409 `conversation_control`.
5. WHEN the reply commits, THE Recourse_Platform SHALL stage a `result` message with provenance `human_authored`, the chosen scope, purpose `human-authored response`, client message id `human_<operation id>` and the operation id, and write a `reply` timeline event naming the controller as author.
6. THE Recourse_Platform SHALL let the outbound check accept only this message while the thread is under human control, and only with a receipt of type `human_thread_control` that is `allow`.
7. WHEN a job is read after a human reply to its request, THE Recourse_Platform SHALL report outcome `human_answered` with the human's name, and let it take precedence over the agent's own outcome.
8. IF the same operation id is sent with other content, THEN THE Recourse_Platform SHALL refuse it with 409 `conversation_control`. IF it is a retry of the same content, THEN it SHALL return the stored result and send nothing twice.
9. IF the reply fails at any point, THEN THE Recourse_Platform SHALL roll back the message, the control revision and the operation.
_Traces to old spec: R14.1, R14.2; R16.8 (a human reply does not override current professional checks); docs/09 section 8 (`human_authored`); old tasks 7.5_
### Requirement 29: Handing a thread back
**User Story:** As a lawyer, I want to give the thread back to my agent with a summary, so that it continues from what I said and nothing else changes.
#### Acceptance Criteria
1. WHEN the controller calls the control route with action `resume`, THE Recourse_Platform SHALL require non-blank summary text of at most 12,000 characters and no reply scope.
2. THE Recourse_Platform SHALL apply the same current-controller, revision, exchange hash, client permission, configuration, verification and mode checks as for a human reply.
3. WHEN a resume commits, THE Recourse_Platform SHALL set the mode `agent`, store the summary with its SHA-256 and the exchange hash, raise the revision by one, and write a `human_control` timeline event.
4. WHEN the agent next prepares a reply for a legacy configuration, THE Recourse_Platform SHALL give the model the summary as attributed context that grants no permission. It SHALL refuse the preparation if the stored summary no longer matches its hash.
5. WHEN the agent prepares a reply for a policy-bearing configuration, THE Recourse_Platform SHALL NOT give it the summary. Only the preparation hash covers it (Open question 7).
6. FOR every stored Handoff summary, WHEN the thread's exchange hash differs from the exchange hash bound to the summary, THE Recourse_Platform SHALL treat the summary as stale and SHALL NOT give it to the agent.
7. THE Recourse_Platform SHALL NOT resend a held response, re-run a held request, or widen the client's permission on a hand-back (Open question 6).
8. THE Recourse_Platform SHALL show the professional's summary on screen before it is sent, with a checkbox that approves it.
_Traces to old spec: R14.4 (preserve the attributed human exchange and revalidate pending work: partial); docs/09 section 8; old tasks 7.5_
### Requirement 30: No automated send while a human holds the thread
**User Story:** As a lawyer who took over a thread, I want nothing the agent does to reach the client until I give the thread back.
#### Acceptance Criteria
1. WHILE a thread is under human control, THE Recourse_Platform SHALL refuse every outbound message from the professional agent that is not the controller's own `human_reply`, with `automated replies are held during professional control`.
2. WHILE a thread is under human control, THE Recourse_Platform SHALL not call a model for that thread.
3. IF an outbound message names a control operation and the thread is not under human control, THEN THE Recourse_Platform SHALL refuse it.
4. THE Recourse_Platform SHALL check the human reply against its operation: same thread, action `human_reply`, the current controller, the current revision, the exact payload, and a guarded `allow` receipt for the thread's recipient agent.
5. THE Recourse_Platform SHALL let a client's `cancel` message go through during takeover. This control message needs no mandate.
_Traces to old spec: R14.2 (pause competing substantive agent replies); docs/09 scenario A15; old tasks 7.5_
### Requirement 31: Conversation lists and context
**User Story:** As a reviewer, I want to find the conversations I control and read a thread with the right limits, without seeing more of the client than the client allowed.
#### Acceptance Criteria
1. WHEN a user calls `GET /v1/human-conversations`, THE Recourse_Platform SHALL list up to 100 threads that the user controls in human mode, newest first, for agents the user can act for with `review`.
2. WHEN a user calls `GET /v1/professional-conversations`, THE Recourse_Platform SHALL list up to 100 threads that received a request from the initiator, newest first.
3. THE Recourse_Platform SHALL list only the agent's display name and handle, the thread id, the revision, the review id where there is one, and the last-activity time. It SHALL list no client or matter detail.
4. WHEN a user opens a thread, THE Recourse_Platform SHALL return the mode, revision, controller, whether the caller controls it, the exchange hash, the latest request id, `can_reply` and up to 50 messages with a cursor for earlier ones.
5. THE Recourse_Platform SHALL return no messages and `can_reply` false WHEN the client's task, mandate or permission is paused, stopped or in need of renewal.
6. THE Recourse_Platform SHALL replace the text of a message whose source request is no longer readable with `Access to this message is no longer available.`
7. WHILE `substantive_access` is not allowed, THE Recourse_Platform SHALL replace shared client facts in the context with a notice that they are withheld until screening is cleared and consent is current.
8. IF the cursor is not a message of the thread, THEN THE Recourse_Platform SHALL respond 409 `conversation_control`.
9. THE Recourse_Platform SHALL respond 404 to a user who cannot act for the thread's agent with `review`, and under a policy to a user who is not a named reviewer.
_Traces to old spec: R14.1, R14.2, R10.3 (private handling); steering trust-and-implementation.md ("Professional connections do not confer client access"); old tasks 7.5, 7.7 (practice part), 8.4_
### Requirement 32: Effect of agent, verification, mandate and task changes on work
**User Story:** As a client with a request in flight, I want work to stop when its authority ends, and I want to be told, so that no answer comes from an agent that may no longer act.
#### Acceptance Criteria
1. WHEN the agent has no published configuration, THE Recourse_Platform SHALL fail a queued job at its next wake with the reason `no published configuration`. Any status other than `published` has this effect, including `paused` and `suspended` once `professional-presence` sets them.
2. WHEN the agent's profile has no current verification, THE Recourse_Platform SHALL fail a queued job at its next wake with the reason `profile verification is not current`, and refuse to commit a prepared reply with `professional configuration or verification changed`.
3. WHEN the agent identity is not `active`, THE Recourse_Platform SHALL refuse to commit a prepared reply. It does not check this during preparation.
4. WHEN a newer version is published, THE Recourse_Platform SHALL prepare later queued jobs against the new version, and refuse to commit one prepared against the older version.
5. WHEN a mandate is revoked, expires or needs re-consent, or the task is cancelled, expired or limited, THE Recourse_Platform SHALL fail the job at its next wake, and refuse to commit a reply for it. The wake itself does not cancel it (Open question 2 of `consent-and-agent-network`).
6. WHEN a task is paused, THE Recourse_Platform SHALL hold the job and the pending review, and SHALL NOT release a reply until the owner resumes.
7. WHEN a job fails for these reasons, THE Recourse_Platform SHALL record `failed` with the reason in plain words. The timeline event for the failure belongs to `consent-and-agent-network` Requirement 24.6.
8. WHEN the agent's status stops it from acting, THE Recourse_Platform SHALL keep reviews already waiting for a lawyer. It SHALL NOT release a reply from them. Today approving a review whose configuration is no longer `published` invalidates it (Open question 12).
9. THE Recourse_Platform SHALL NOT delete or change mandates, threads or messages when an agent stops.
10. THE Recourse_Platform SHALL use one check, "may this agent act now", in preparation, commit, approval, human reply and reminders. Today each path repeats the checks itself (see `professional-presence` Requirement 29.7).
11. WHEN a policy is restricted or expires, THE Recourse_Platform SHALL apply it at the next check of each pending action, and SHALL treat an expired policy as `prohibited` (Requirement 16.2).
_Traces to old spec: old task 6.5 (agent pause, suspension, immediate effect on queued work), R04.4 and R08.1 (referenced), R16.7, R22 (referenced); old tasks 6.5, 7.3_
### Requirement 33: Isolation between professional agents
**User Story:** As a firm, I want my agent's reviews, threads and drafts never to be visible to another firm, even if the same client asked both.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL scope reviews, private drafts, threads, control state and conversation lists to the recipient agent and to users who hold `review` on that agent.
2. THE Recourse_Platform SHALL give each firm its own thread, request, review and control row for the same client request.
3. THE Recourse_Platform SHALL NOT expose one firm's reply, draft or control state to another firm, to the client's other threads or to a user without `review` on the agent.
4. THE Recourse_Platform SHALL keep a takeover by one firm from blocking another firm's job under the same client task.
5. THE Recourse_Platform SHALL give a professional connection no access to a client's matter, facts, documents or threads.
_Traces to old spec: R18.3 (independent principals, inboxes and memory; no exposure without authority); R10.1 (referenced); steering trust-and-implementation.md ("Private records remain private across users, organisations and agent tools")_
### Requirement 34: Exception outcomes
**User Story:** As a lawyer and as a client, I want every unusual ending to be safe: no approval by default, no duplicate answer.
#### Acceptance Criteria
1. WHEN a client corrects a fact, a reviewer rejects a draft, no reviewer is available, a review expires, a send is uncertain, a worker restarts or the client cancels, THE Recourse_Platform SHALL NOT approve any reply by default.
2. WHEN a worker restarts while a review is pending, THE Recourse_Platform SHALL resume from the stored state and SHALL deliver at most one logical response.
3. WHEN a review decision is retried after a lost acknowledgement, THE Recourse_Platform SHALL return the stored result and SHALL NOT approve twice.
4. WHEN a cancel arrives during a takeover or after a revocation, THE Recourse_Platform SHALL accept the cancel, and SHALL keep substantive actions blocked.
5. THE Recourse_Platform SHALL write no timeline event for any of these endings in the professional runtime today, except as in Requirements 9 and 24. The notice to the client is Open questions 4 and 8.
_Traces to old spec: R18.4 (correction, review rejection, absent reviewers, expiry, uncertain delivery, restart and cancellation produce the specified outcomes); R18.5 and R18.6 (assigned to `roadmap`); docs/09 scenarios A10 to A15; old tasks 8.7 and 8.8 (built parts)_
### Requirement 35: The practice console
**User Story:** As a lawyer, I want to review, reply and take over from one place on my phone or desktop.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL show on the Inbox tab each pending review with its text, a "This reply is" scope select, "Approve & send", "Reject" and "Open conversation".
2. THE Recourse_Platform SHALL disable "Approve & send" until the content is available and a scope is chosen. WHEN content is not available, it SHALL show the server's reason and no text.
3. WHEN a lawyer approves, THE Recourse_Platform SHALL send the exact visible draft and the chosen scope, and SHALL NOT substitute another text. A refusal SHALL show the server's error.
4. THE Recourse_Platform SHALL show private drafts in their own section with no approve, reject or send control.
5. THE Recourse_Platform SHALL show an "awaiting review" count on the Inbox tab and the number of conversations on the Conversations tab.
6. THE Recourse_Platform SHALL show on the Conversations tab "Under your control" and "All conversations", each with agent name, handle and last activity, and open a conversation beside the list.
7. THE Recourse_Platform SHALL, in a conversation, show the mode and controller, the messages with the AI assistant, the enquirer and any human author named, "Take over conversation", a reply box with a scope select, "Send human reply", a handoff summary with a checkbox, and "Return to assistant".
8. WHEN a control request returns a 5xx response, times out or loses its acknowledgement, THE Recourse_Platform SHALL treat the outcome as uncertain, retain the same operation id and intent hash, and show "Retry pending action". WHEN a control request receives a definitive 400, 403, 404, 409 or 422 refusal, THE Recourse_Platform SHALL clear the pending operation id and reload before the next command.
9. THE Recourse_Platform SHALL refuse to replace a loaded page with an older one whose exchange hash or revision differs.
10. WHEN the exact Gate authorises the attempted action and data scope, THE Recourse_Platform SHALL show the three substantive scope labels `legal_advice`, `legal_opinion` and `document_review` together with the three non-substantive scope labels. WHILE the exact Gate does not authorise the attempted action and data scope, THE Recourse_Platform SHALL show only `service_information`, `scheduling` and `intake_question`. THE Recourse_Platform SHALL describe screening and consent as an active Gate.
11. THE Recourse_Platform SHALL render the AI assistant's text as formatted content and the enquirer's and human text as plain text.
_Traces to old spec: R14 (UI); old tasks 7.5, 7.7 (practice part), 8.4 (professional inbox); docs/09 section 4 (UI of review)_
### Requirement 36: Error responses
**User Story:** As a developer of the practice console, I want stable codes for every refusal, so that it can show the right message.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL return every custom application refusal from the review and control routes as JSON with `code`, `message`, `retryable` and `correlation_id`, and SHALL use the HTTP status as the response status.
2. WHEN a refusal occurs, THE Recourse_Platform SHALL map the refusal to the applicable stable code: 404 `not_found`, 409 `review_state`, 409 `conversation_control`, 409 `screening_required`, 409 `task_state`, 409 `task_limit`, or 422 `reply_scope_required`.
3. WHEN and only when FastAPI request-schema validation fails before application handling, THE Recourse_Platform SHALL return the framework body `{detail: [...]}`. Application validation and domain refusals SHALL use the custom Problem body in criterion 1.
4. THE Recourse_Platform SHALL NOT reveal in a refusal whether another firm's review exists.
5. THE Recourse_Platform SHALL NOT put private narrative, party names or draft text in an error message or a log line.
_Traces to old spec: R02.4 (no enumeration, referenced); docs/04 section 5 (problem responses, referenced); steering trust-and-implementation.md ("sensitive narratives out of logs/URLs")_
### Requirement 37: Reviewer path for a held legal assessment
**User Story:** As a lawyer, I want an assessment that research held for my review to arrive in my review inbox exactly as it was held, so that I approve or refuse one thing and my approval cannot make weak evidence strong.
#### Acceptance Criteria
1. WHEN `legal-research` ends a run with the outcome `lawyer_review` for a request this agent handles (`legal-research` Requirement 14.9), THE Recourse_Platform SHALL open a review for it in the reviewing agent's inbox, under Requirement 22.2: one review for each originating request.
2. THE Recourse_Platform SHALL bind that review to the assessment revision id and its hash, the selected reading ids and hashes, the cited unit ids and versions, the originating request and its payload hash, the matter, thread and task, the configuration id and hash, the recipient, and the exact client-bound text with its SHA-256.
3. THE Recourse_Platform SHALL show the reviewer, beside that text, the held findings, their citations and the recorded coverage and currentness result. It SHALL NOT show the client anything beyond what `legal-research` Requirement 14.9 allows.
4. THE Recourse_Platform SHALL treat the reviewer's decision as an approval of the exact text only. It SHALL NOT change the assessment's evidence, support, currentness, applicability or coverage, SHALL NOT add a citation, and SHALL NOT let an approval stand in for a failed check.
5. WHEN the reviewer approves, THE Recourse_Platform SHALL, before it stages anything, recheck the cited units (`legal-research` Requirement 15) and SHALL apply Requirement 24.4 and the screening and consent gate (Requirement 14). IF a cited unit is withdrawn, changed or no longer applicable, or the assessment, reading or request no longer matches, THEN it SHALL invalidate the review with the reason and send nothing.
6. WHEN the assessment is superseded, a reading changes, a source is withdrawn or the client corrects a fact the assessment used, THE Recourse_Platform SHALL invalidate the review in the same transaction, as under Requirement 25.5.
7. THE Recourse_Platform SHALL apply the reviewer selection, the deadline and the no-approval-by-silence rules of Requirement 21, the replay rules of Requirement 24 and the rejection rules of Requirement 25 to this review unchanged.
8. THE Recourse_Platform SHALL NOT let a reviewer edit the held text and approve the edit (Requirement 24.14). An edit is a human reply by takeover.
9. THE Recourse_Platform SHALL stamp the released reply with provenance `human_reviewed`, the reviewer's exact attribution and the assessment revision id.
10. THE Recourse_Platform SHALL NOT release a held assessment through any other path.
_Traces to old spec: R21.6 (wait for the authorised professional's review), R21.7 (review attribution stays distinct from automated analysis), R14.1, R14.3; docs/10 section 5; RDA21; old tasks 8.9, 5.10_
## Open questions
Each question lists the options and what the code does today. Tasks that wait on an answer are marked in `tasks.md`.
1. **Category admission for professional release. Updated 2026-11-13.** Every substantive automatic reply requires an active category, `legal-assessment-2`, the Professional owner's current approved Delegation policy with effective scope no broader than the platform category, and an `AdviceAdmissionDecision` bound to the exact request, output, validator, category and producing-pipeline hashes. A Professional_Agent without that policy cannot release a substantive reply. A separately validated `service_information` path may automate only non-substantive approved-service or FAQ text and may run without a delegation policy. The global flag is a kill switch and grants nothing. `legal-research` owns category admission and activation; this spec owns calling the service and enforcing the reply boundary.
2. **Reply scope against request type. Decided in part 2026-11-12.** The server binds every automatic, reviewed and human-authored reply to its provenance, request type and validated reply scope. Automatic service information uses `service_information`; automatic substantive content uses the scope admitted by the category. The remaining owner-visible choice is whether the reviewer selects from a server-filtered list or confirms a server proposal.
3. **Edit and approve.** Options: (a) keep today's rule: the text cannot be edited, and an edit is a takeover and a human reply; (b) let the reviewer edit, which creates a new review row bound to the edited hash and needs a second explicit approval of that hash. Today: a changed text invalidates the review (Requirement 24.3), and the UI sends the draft unchanged.
4. **Telling the client about a rejected, invalidated or expired review.** Wording comes from the one mapping of reason code to plain words owned by `personal-agent` Open question 3; this question decides only the event and its reason code. Options: (a) write a `declined` or a new `review_closed` timeline event with a plain reason; (b) re-prepare and open a new review; (c) leave it. Today: nothing is written. The client's job status stays `review_opened` with `waiting_for_review` false and no reply. The `waiting` event stays on the timeline. A second review for the same request cannot be stored (`uq_review_originating_message`), so (b) also needs a schema change.
5. **A review that has gone stale.** Options: (a) invalidate it when its inputs change (configuration published, verification lost, client correction) and tell the client; (b) re-prepare it as a new draft; (c) keep today's behaviour. Today: a client correction, a cancel and a takeover invalidate; a new configuration, a lost verification, a changed matter or a policy change leave the review `pending` with its content hidden, until someone tries to approve it (it then becomes `invalidated`) or its timeout fires.
6. **A held request after hand-back.** Options: (a) do nothing: the client must send a new message, which the agent then answers; (b) queue the held request again after the hand-back, under current authority; (c) ask the professional at hand-back whether to answer it. Today: the held job stays `done` with outcome `held_for_human`. No code re-runs it.
7. **Handoff summary and a policy-bearing agent.** Options: (a) give the summary to every agent; (b) never give it to a policy-bearing agent, because it is not an authorised structured fact, and say so; (c) make it a policy field. Today: only a legacy configuration receives it. A policy-bearing agent's preparation hash covers the summary, but the model never sees it.
8. **Review deadline and backup reviewer.** Docs/09 and the audit say a missed deadline stops the work and reports it, and that a backup reviewer is used after a deadline. Options: (a) keep "stop and report", and tell the client; (b) let the backup take over after the deadline for a bounded second period; (c) let the policy choose. Today: after the deadline every decision is refused. The backup acts only when the primary no longer holds `review`. The timeout invalidates the review and stops the execution without telling the client. A legacy configuration has no deadline.
9. **Why a request was declined. Decided 2026-11-12.** A client-facing decline is emitted only when the committed internal outcome is `declined`. The event and job status carry the stable reason code and permitted next step; `personal-agent` owns the plain-language mapping. A hold, blocked operation, review wait or internal failure is not presented as a decline.
10. **AI and owner identification.** Options: (a) rely on the server-resolved label that the client app shows (today); (b) add a fixed server-generated line to every automated reply; (c) check each generated reply for an identification and route to review if it is missing. Today: the system prompt asks the model to identify itself, nothing checks it, and the app shows "AI agent for <owner>" from server records.
11. **Write locks on reads.** `GET /v1/reviews/inbox` and the conversation routes lock the matter, task chain and review rows with `FOR UPDATE` for every entry, and read permission rows with locks. Options: (a) add read-only variants that take no write locks and keep the locking ones for decisions; (b) keep locking and limit the list size; (c) read through a snapshot. Today: a reviewer opening the inbox can block a client correction, a task step or another reviewer's decision. **Decided 2026-11-12: (a).** Reads use one implementation with a `lock` flag set to false and take no row locks and write nothing; decisions keep the locking path and re-check everything under lock. It is a correctness and availability fix with no product trade-off.
12. **Reviews when an agent is paused or suspended.** `professional-presence` Requirement 29.5 says waiting reviews stay open and cannot release while the agent is stopped. The rule for queued jobs is `professional-presence` Open question 4; this question covers only reviews and must not contradict it. Options: (a) keep them `pending`, hidden, and let them release after a resume if their bindings still hold; (b) invalidate them when the agent stops. Today: no status other than `published` is set. A review whose configuration is no longer `published` is invalidated when someone tries to approve it, so a later resume would find it already invalidated.
13. **Missing category.** Owned by `matters-and-memory` Open question 5 and task 5.4, which decide whether the topic is set and what a missing category does at the gate; answer it there. This spec only aligns the two gate paths to that answer (task 16.1). Today the two paths differ: in the legacy gate an empty category routes an `automatic` request to review; in a delegation policy an empty category is outside the policy's topics, so the request is declined.
14. **Reviewer visibility of private drafts.** Options: (a) show drafts to every person with `review` (today); (b) show them only to the selected reviewer under a policy, as pending reviews are. Today: `_private_drafts` checks the `review` permission and the client's task, not the policy routing. **Decided 2026-11-12: (b).** `_private_drafts` applies the same assigned-reviewer check as pending reviews (`review_service._reviewer`, read-only).
15. **Review limit under a policy.** Options: (a) keep the limit on reviews opened per thread and per day (today); (b) add a separate review budget. Today: reviews count as tool calls.
16. **Substantive scopes in the console. Decided 2026-11-13.** The professional console offers the Gate-permitted substantive scopes `legal_advice`, `legal_opinion` and `document_review` only when the exact Gate authorises the attempted action and data scope. Otherwise the console offers only `service_information`, `scheduling` and `intake_question`. Requirements 14.10 and 14.11 own the P0 rule; the screener's own screen remains in `screening-and-consultation`.
17. **Authority decision vocabulary. Decided in part 2026-11-12.** Preparation, review and conversation-control operations use distinct records and receipt bindings. `allow` and `deny` remain the authority-decision values; the typed gate decision remains in the operation snapshot. A preparation record cannot satisfy a review or control requirement.
18. **Checking the request and exact output against approved services. Decided 2026-11-12.** The release gate uses a separately versioned request/output boundary validator that can only add restrictions. A prompt is not a boundary check, and an unknown result routes to exact review. Requirements 5.6 and 7.7 own the rule.
19. **Shape of the held-assessment review. Decided 2026-11-12.** One review shows the exact client-bound reply beside the held assessment, findings, citations, coverage and currentness record. Approval releases only that exact text through Requirements 22 to 25 and cannot change evidence. The reviewer must satisfy the current professional role and scope required by the category or designated judgment. Requirement 37 owns this RDA21 path.
