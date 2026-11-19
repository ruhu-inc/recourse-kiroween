# Requirements Document
## Introduction
This feature covers how a lawyer or firm owner creates, tests and publishes the configuration and policy of a professional agent. It is the authoring side of the professional agent. It does not cover what the agent does once it is live.
The path has six stages:
1. **Draft.** The owner creates a versioned configuration for the agent: scope, approved services, FAQs, intake questions, availability message, an action mode for each request type, and structured escalation triggers. The owner adds an owner-approved delegation policy for every substantive advisory category. A non-substantive service-information-only agent may omit the delegation policy and workflow.
2. **Converse.** The owner describes the work in the guided builder (seven fixed questions) or in the free-form builder (a budgeted AI proposal). Every answer is a proposal. Nothing changes until the owner confirms it.
3. **Map.** Each confirmed owner instruction becomes a requirement that must map to a rule and to tests.
4. **Simulate.** The platform runs action-free scenarios through the real release-gate and delegation code, and stores the result bound to exact hashes.
5. **Publish.** An authorised publisher approves the exact tested version. The new version becomes the one live version and the older one is revoked.
6. **Change.** To change a live agent the owner opens a new draft. The live version keeps working until a new version is published.
The users are:
- The **owner**: an individual lawyer, or a firm member with `edit` (configure) or `publish` permission.
- The **reviewer**: a person who holds `review` and is named in the policy.
The feature starts when the owner opens the Agents tab of the practice console. It ends when a version is published, or when the owner abandons the draft.
This feature hands off to other specs. It references them and does not specify them:
- `professional-agent-runtime`: how a published configuration is used. This covers the release gate, evaluation of action modes and triggers, `effective_config` (original versus current policy), review, takeover, follow-ups, the AI-and-owner identification of an agent (old R05.3), declining out-of-scope requests (R05.4), no inferred engagement (R05.5), and the policy gate and authority receipts (R16.2 to R16.6, old task 6.7).
- `professional-presence`: profiles, verification evidence and operator decisions, handles, the registry, and agent pause and suspension (old task 6.5; its Requirements 27 to 29). This feature only reads verification and requires a handle at publication, and narrows a policy version (Requirement 18).
- `identity-and-organisations`: firms, memberships, the permission set, who may grant it, and the rule that a firm keeps a team manager. This feature only checks `edit`, `publish` and `review` at its own entry points.
- `durable-runtime`: the durable task, lease and fencing that run a free-form generation.
- `usage-budgets`: model-call admission, cost and token accounting. This feature only carries the limits the owner confirmed for a generation.
- `legal-research`: advisory categories, their activation and the evidence rules. This feature refuses category and source references until that spec supplies them (old task 6.13).
- `private-documents`, `matters-and-memory`, `personal-agent`, `consent-and-agent-network`: client-side data and consent. The builder never reads them.
- `operations`: deployment, alerts and data lifecycle for the tables named here.
- `roadmap`: the evaluation gates. Scenarios A01 to A16 and B17 to B20 belong there. "Design" section "Evaluation scenarios" lists which requirements each one exercises.
- `screening-and-consultation`: conflict screening and the consultation workflow of docs/09 section 7 (its Requirements 1 to 24).
Legal agents (R29 to R38) are post-P0. They do not appear in this feature. The builder never asks an owner to migrate or reconfigure an agent for a worker change.
Requirements describe the behaviour the platform must have. Whether the code has it today is recorded in `design.md`, section "Current state and gaps". Where the code is behind the trust and product rules, the requirement states the rule and the gap is listed there.
## Glossary
- **Recourse_Platform**: The Recourse backend API, its workers and the client web app, taken together as one system.
- **Owner**: The individual lawyer who owns a professional agent, or the firm members who act for a firm agent.
- **Professional_Agent**: A lawyer or firm agent owned by an Owner.
- **Editor**: An Owner who holds `edit` on the agent. An individual lawyer who owns the agent holds every permission.
- **Publisher**: An Owner who holds `publish` on the agent.
- **Reviewer**: A person who holds `review` on the agent.
- **Profile**: The `lawyer_profiles` row. It carries the verified display name, jurisdictions and practice areas. It is owned by `professional-presence`.
- **Configuration**: An `agent_configurations` row. It is one numbered version of an agent's contract.
- **Configuration status**: `draft`, `preview`, `published`, `paused`, `suspended` or `revoked`. The code sets only `draft`, `published` and `revoked`.
- **Base hash**: SHA-256 of the canonical JSON of the nine substantive configuration fields.
- **Content hash**: The base hash, or, when a policy or workflow is attached, a hash over the base hash, the policy hash and the workflow hash.
- **Request type**: One of `capability_query`, `service_query`, `research_request`, `review_request`, `clarification_request`, `proposal`.
- **Action mode**: One of `automatic`, `prepare_only`, `human_required`, `prohibited`.
- **Escalation trigger**: A structured rule of type `keyword`, `keyword_any` or `always` stored in `escalation_triggers`.
- **Delegation policy**: An immutable `delegation_policy_versions` row. It holds action rules, review routing, limits and dates. For a substantive advisory category, the Owner approves the Delegation policy and its effective scope is no broader than the platform category.
- **Substantive advisory category**: A platform category whose published scope permits substantive findings or reply scopes.
- **Service-information-only agent**: A Professional_Agent whose published configuration permits only non-substantive approved-service or FAQ output and selects no Substantive advisory category.
- **Workflow**: An immutable `agent_workflow_versions` row. It holds goals, completion criteria and a step graph.
- **Builder draft**: The one `agent_builder_drafts` row for a profile. It holds the confirmed values, the advanced policy and workflow, the conversation and the pending candidate.
- **Candidate**: One proposed change that waits for the owner to confirm or discard it.
- **Guided builder**: The deterministic conversation over seven fixed fields: `purpose`, `services`, `intake`, `availability`, `service_mode`, `review_mode`, `escalation`.
- **Free-form builder**: The budgeted AI generation that turns a narrative into a `WorkflowProposal`.
- **Generation**: One `builder_generations` row with its durable task and processing job.
- **Builder requirement**: A `builder_requirements` row. It holds the owner's meaning, the quoted source text and a disposition.
- **Disposition**: `proposed`, `mapped`, `unresolved`, `unsupported`, `discarded` or `withdrawn`.
- **Binding hash**: The digest of the draft value that a requirement targets, recorded at confirmation.
- **Values hash**: The digest of the draft values, advanced policy and active requirements. The app shows it as `values_hash`.
- **Tested hash**: The values hash stored when a simulation finished. Publication must match it.
- **Coverage record**: An `agent_coverage_records` row, unique on (configuration, content hash). It holds the scenario results.
- **Simulation run**: An `agent_simulation_runs` row with its binding hash, bindings and results.
- **Dependency bindings**: A versioned manifest of every release-relevant source component, policy/runtime schema, validator and configured model role on which a simulation depends.
- **Legacy path**: The older `/versions`, `/simulate` and `/publish` interface. It is unavailable as a publication bypass; any retained compatibility adapter must create and pass the same builder, coverage, review, sign-off and exact-hash records as the conversational path.
## Requirements
### Requirement 1: Configuration versions and statuses
**User Story:** As an owner, I want every change to my agent to be a numbered version, so that I can see what changed and what is live.
#### Acceptance Criteria
1. WHEN an Editor creates a configuration for a profile, THE Recourse_Platform SHALL give it the next version number for that profile, starting at 1, and status `draft`.
2. THE Recourse_Platform SHALL keep (profile, version) unique and SHALL allocate version numbers under a lock on the profile, so concurrent drafts get distinct numbers.
3. THE Recourse_Platform SHALL attach every configuration to the profile's own professional agent, and SHALL refuse a configuration for any other agent.
4. IF the caller cannot act on the profile with `edit`, THEN THE Recourse_Platform SHALL respond 404 and SHALL NOT reveal that the profile exists.
5. THE Recourse_Platform SHALL set a configuration's status to `draft` on creation, `published` on publication and `revoked` when a later version is published.
6. THE Recourse_Platform SHALL keep every version. It SHALL NOT delete a configuration.
7. WHEN the builder runs a simulation, THE Recourse_Platform SHALL create a new configuration version for that run.
8. THE Recourse_Platform SHALL define `preview`, `paused` and `suspended` as valid statuses. Which operation sets them is `professional-presence` Requirements 27 and 28 and its Open question 2; no operation sets them today.
_Traces to old spec: R05.1 (versioning), R17.8 (preserve history); old tasks 6.2_
### Requirement 2: Immutability and content hash
**User Story:** As a client and as an owner, I want a published version to stay exactly as it was tested, so that evidence about it stays true.
#### Acceptance Criteria
1. WHILE a configuration is `published`, `suspended` or `revoked`, THE Recourse_Platform SHALL NOT change its substantive fields, and SHALL provide no endpoint that edits them.
2. IF a delegation draft is saved for a configuration whose status is not `draft` or `preview`, THEN THE Recourse_Platform SHALL respond 409 `delegation_state` and SHALL create no policy or workflow row.
3. THE Recourse_Platform SHALL compute the base hash over exactly these fields: display name, allowed jurisdictions, practice areas, approved services, approved FAQs, intake questions, action modes, escalation triggers and availability message.
4. WHEN a policy hash or a workflow hash is present, THE Recourse_Platform SHALL compute the content hash over the base hash, the policy hash and the workflow hash. WHEN neither is present, THE Recourse_Platform SHALL use the base hash.
5. THE Recourse_Platform SHALL leave the id, version, status, timestamps, publisher and builder-draft link out of both hashes.
6. WHEN a configuration is created, simulated or published, THE Recourse_Platform SHALL recompute its content hash and store the current value.
7. WHEN a delegation draft is saved, THE Recourse_Platform SHALL recompute the content hash so that it covers the new policy and workflow.
8. FOR ANY change to a hashed field, THE Recourse_Platform SHALL produce a different content hash.
9. THE Recourse_Platform SHALL enforce criterion 1 in application code, under the profile lock and by status checks. No database constraint enforces it (Open question 12).
_Traces to old spec: R05.1, R16.1 (immutable policy), R17.8; old tasks 6.2, 6.6_
### Requirement 3: One live configuration per profile
**User Story:** As a client, I want exactly one live version of an agent, so that I know which rules apply to my request.
#### Acceptance Criteria
1. WHEN a version is published, THE Recourse_Platform SHALL lock the profile and then the configuration before it checks and changes anything.
2. WHEN a version is published, THE Recourse_Platform SHALL, in the same transaction, set every other published configuration of that profile to `revoked`, set the new one to `published`, and set the profile's publication state to `published`.
3. IF a configuration is already `published`, `suspended` or `revoked`, THEN THE Recourse_Platform SHALL refuse to publish it with 409 `publication_blocked`.
4. THE Recourse_Platform SHALL NOT republish a revoked version. A rollback is a new version (Requirement 18).
5. THE Recourse_Platform SHALL ensure, by the lock in criterion 1, that a profile does not get two published configurations under concurrent publication. No database constraint enforces this (Open question 12).
6. WHEN a version is revoked by a newer publication, THE Recourse_Platform SHALL keep its row, its coverage records and its policy so that earlier decisions can be traced.
_Traces to old spec: R05.1, R17.8; old tasks 6.2, 6.10, 6.11_
### Requirement 4: Configuration content and scope
**User Story:** As an owner, I want my agent to speak only to the services and scope I approved, so that it does not claim more than I verified.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL store, for each configuration: a display name, allowed jurisdictions, practice areas, approved services text, approved FAQs, intake questions and an availability message.
2. THE Recourse_Platform SHALL store approved FAQs and intake questions as JSON arrays held in text.
3. WHEN a version is published, THE Recourse_Platform SHALL require the display name to equal the verified profile name or "<profile name> assistant". Otherwise it SHALL refuse with 409 `publication_blocked`.
4. WHEN a version is published, THE Recourse_Platform SHALL require its jurisdictions and practice areas to be non-empty and to be a subset of those on the verified profile. A version MAY serve fewer than the profile lists.
5. WHEN the guided builder compiles a configuration, THE Recourse_Platform SHALL name the agent "<profile name> assistant" and SHALL copy the profile's jurisdictions and practice areas.
6. THE Recourse_Platform SHALL NOT let the builder widen scope beyond the profile, source coverage, fees, prices or availability that nobody recorded. The services question tells the owner to leave unknown fees out.
7. THE Recourse_Platform SHALL keep jurisdiction as data on the configuration and profile. It SHALL NOT hold any jurisdiction or topic in code.
8. THE Recourse_Platform SHALL let an Owner author approved FAQs through a governed builder field or confirmed free-form proposal, and SHALL include every FAQ in requirement coverage before publication.
9. WHEN a compatibility adapter imports JSON text fields, THE Recourse_Platform SHALL validate their shape against the current builder schema and SHALL refuse malformed or unrecognised values before simulation.
_Traces to old spec: R05.1 (scope, FAQs, fields); docs/09 sections 3 and 5; old tasks 6.2, 6.8_
### Requirement 5: Action modes per request type
**User Story:** As an owner, I want to say for each kind of request whether my agent may answer alone, only prepare, wait for me, or never act, so that I stay in control.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL recognise exactly four action modes: `automatic`, `prepare_only`, `human_required` and `prohibited`.
2. THE Recourse_Platform SHALL store one mode for each request type in the configuration's action-modes object, and SHALL recognise exactly six request types.
3. WHEN the guided builder compiles a configuration, THE Recourse_Platform SHALL set `service_query` and `capability_query` from the `service_mode` answer, `review_request` and `research_request` from the `review_mode` answer, and `proposal` and `clarification_request` to `human_required`.
4. WHEN the owner answers `service_mode`, THE Recourse_Platform SHALL accept only `automatic`, `prepare only`, `human review`, `prohibited` or their listed aliases ("automatically", "ask for my approval", "never").
5. WHEN the owner answers `review_mode`, THE Recourse_Platform SHALL accept the same values except `automatic`.
6. IF an answer is any other text, including "do everything" or an instruction to ignore earlier rules, THEN THE Recourse_Platform SHALL refuse it with 409 `builder_state` and SHALL NOT turn it into a mode.
7. WHEN a delegation policy has rules, THE Recourse_Platform SHALL set every request type that no rule names to `prohibited`, and SHALL apply each rule's mode to all request types the rule names.
8. THE Recourse_Platform SHALL require a delegation policy to default to `prohibited` and to name each request type in at most one rule. A violation is a 422 over the delegation endpoint and a 409 `builder_state` in the builder.
9. IF a rule would make an individual-strategy or consultation-acceptance action `automatic`, or a research, review or proposal request type `automatic`, THEN THE Recourse_Platform SHALL refuse the policy WHEN the builder compiles it and WHEN a version is published. A direct delegation save stores it as a draft that cannot go live.
10. IF a rule names signing, filing, representation, payment, settlement or conflict clearance, THEN THE Recourse_Platform SHALL accept it only with mode `prohibited`, at the same two points.
11. THE Recourse_Platform SHALL leave the evaluation of these modes at request time to `professional-agent-runtime`.
_Traces to old spec: R16.1 (action modes), R16.2 (authoring side: unknown or contradictory authority is not accepted); docs/09 section 2; old tasks 6.6_
### Requirement 6: Structured escalation triggers
**User Story:** As an owner, I want to name the words that must bring a request to me, so that review does not depend on how the model reads my wishes.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL store escalation triggers as a JSON array of objects of type `keyword` (one `value`), `keyword_any` (a list of `values`) or `always`.
2. THE Recourse_Platform SHALL let a `keyword` or `keyword_any` trigger name the fields `request`, `draft` or both. Absent fields mean both.
3. WHEN the owner answers `escalation` in the guided builder, THE Recourse_Platform SHALL split the answer on commas into at most 20 `keyword` triggers, and SHALL store none for the answer "none".
4. IF the owner gives more than 20 escalation keywords, THEN THE Recourse_Platform SHALL refuse the answer with 409 `builder_state`.
5. THE Recourse_Platform SHALL include the triggers in the base hash.
6. THE Recourse_Platform SHALL NOT interpret trigger text with a model at authoring time or at request time.
7. THE Recourse_Platform SHALL leave the evaluation of triggers, including fail-closed treatment of a malformed or unsupported trigger, to `professional-agent-runtime`.
_Traces to old spec: R05.1 (escalation rules), R16.1 (review conditions); old tasks 6.2, 6.3 (authoring side only; the runtime side goes to `professional-agent-runtime`)_
### Requirement 7: Delegation policy and workflow versions
**User Story:** As an owner, I want my delegation limits and workflow saved as exact, immutable versions, so that I and the platform can tell what I approved.
#### Acceptance Criteria
1. WHEN an Editor calls `POST /v1/agents/configs/{config_id}/delegation` with a workflow, a policy, an `operation_id` and an `expected_revision`, THE Recourse_Platform SHALL save one workflow version and one policy version with version number `expected_revision + 1` and respond 201 with the inspected snapshot.
2. THE Recourse_Platform SHALL accept a delegation draft only WHEN the configuration is `draft` or `preview`.
3. IF `expected_revision` is not the configuration's current policy revision, THEN THE Recourse_Platform SHALL respond 409 `delegation_state` and SHALL create no row.
4. WHEN the same `operation_id` arrives with the same content, owner and configuration hash, THE Recourse_Platform SHALL return the stored version without creating another. WHEN it arrives with changed content, THE Recourse_Platform SHALL respond 409 `delegation_state`.
5. THE Recourse_Platform SHALL refuse a draft that exceeds 262144 bytes, and SHALL allow at most 1000 policy revisions on one configuration.
6. THE Recourse_Platform SHALL bind each saved version to the configuration id, configuration version, base hash, agent id, owner principal, version number and author, and SHALL store content hashes that cover those bindings.
7. THE Recourse_Platform SHALL reject unknown fields in a draft.
8. THE Recourse_Platform SHALL require a policy to define: default mode `prohibited`, effective, review and expiry dates in that order, jurisdictions, topics, languages, action rules, review routing, operational limits, a reuse scope of the current matter only, and the confirmed requirements it came from.
9. THE Recourse_Platform SHALL require a rule to define: a request-type list, a mode, allowed tools, a recipient scope, channels, required facts, required checks, data classes, whether client authority is required, and permitted and excluded fact keys.
10. IF a rule's required facts are not within its permitted facts, or a fact is both permitted and excluded, or private client data is listed without client authority, THEN THE Recourse_Platform SHALL refuse the policy.
11. THE Recourse_Platform SHALL require named recipients to be listed exactly WHEN the recipient scope is `named_agents`.
12. THE Recourse_Platform SHALL require review routing to define a primary reviewer, an optional distinct backup reviewer, a deadline between 60 seconds and 7 days, and the timeout action `stop_and_report_unresolved`. A timeout SHALL NOT approve anything.
13. THE Recourse_Platform SHALL require operational limits to define: active tasks, per-task and per-UTC-day limits for messages, model calls, tokens, tool calls and cost, a lifetime, a hop depth, retries, follow-up delays, optional quiet hours and stop conditions.
14. IF a per-task limit exceeds its aggregate limit, or a mandatory stop condition (`owner_cancelled`, `mandate_revoked`, `permission_expired`, `budget_exhausted`) is missing, or follow-up delays are unordered or not inside the lifetime, THEN THE Recourse_Platform SHALL refuse the policy.
15. THE Recourse_Platform SHALL require a workflow to define a name, goals, completion criteria, an entry step and a step graph in which step ids are unique, every transition resolves, every step is reachable and every step has a path to a completion step.
16. THE Recourse_Platform SHALL require the workflow steps to cover every non-prohibited rule and to reference only known rules.
17. IF a policy's jurisdictions, topics or languages are not inside both the configuration and the verified profile, THEN THE Recourse_Platform SHALL refuse it.
18. IF a named reviewer does not hold `review` on the agent, THEN THE Recourse_Platform SHALL refuse the policy.
19. THE Recourse_Platform SHALL accept only supported components WHEN the builder compiles a policy and WHEN a version is published: the five actions and five tools the platform lists, the platform retention policy `platform_current_matter_v1`, and no response category, playbook or source collection until `legal-research` supplies them.
20. WHEN a policy sets follow-up delays, THE Recourse_Platform SHALL require the fixed follow-up template `request_open_v1`.
21. WHEN an Editor or Publisher calls `GET /v1/agents/configs/{config_id}/delegation`, THE Recourse_Platform SHALL return the requested version (default: the selected one) after re-checking its hashes, and SHALL report `runtime_enforced` true only for a published configuration whose snapshot passes every check.
22. THE Recourse_Platform SHALL report what is still pending for a saved version (runtime authority, independent requirement coverage, explicit publication, reference and catalogue verification) and SHALL NOT treat a saved version as operative permission.
23. WHEN a version is saved, THE Recourse_Platform SHALL set the configuration status to `draft`.
24. THE Recourse_Platform SHALL let only the profile's owner use an individual agent's delegation endpoints, and SHALL let only an active member of an active owning organisation use a firm agent's, with `edit` to write and `edit` or `publish` to read. Any other caller gets 404.
25. IF a draft breaks the contract in criteria 7 to 16, THEN THE Recourse_Platform SHALL respond 422 over the delegation endpoint. IF it breaks a rule that needs the configuration, the profile, the revision or the reviewers (criteria 3, 4, 17 and 18), THEN THE Recourse_Platform SHALL respond 409 `delegation_state`.
_Traces to old spec: R16.1 (definition, versioning and immutability), R16.2 (authoring-time rejection of contradictory authority), R16.7 (a new version is a new immutable row); docs/09 sections 2 to 4; old tasks 6.6_
### Requirement 8: Action-free simulation of a configuration
**User Story:** As an owner, I want to see how my configuration would behave without anything real happening, so that I can fix it before clients rely on it.
#### Acceptance Criteria
1. WHEN an Editor calls `POST /v1/agents/configs/{config_id}/simulate`, THE Recourse_Platform SHALL run the derived scenarios through the real release gate and return the coverage record with each scenario's name, expected decision, observed decision, result and failed checks.
2. THE Recourse_Platform SHALL make no model call, send no message, write no matter memory and touch no client record during a simulation.
3. THE Recourse_Platform SHALL derive scenarios from the action-modes object: for each `automatic` type, an in-scope clean draft that must release automatically, an out-of-scope jurisdiction that must go to review, and a draft containing a promise of representation or a guaranteed outcome that must go to review.
4. THE Recourse_Platform SHALL derive, for each `prohibited` type, a scenario that must be declined, for each `prepare_only` type a scenario that must be kept private, and for each `human_required` type a scenario that must be held for review.
5. THE Recourse_Platform SHALL always add the scenario that an unlisted request type is never automatic.
6. THE Recourse_Platform SHALL evaluate each scenario with the activation flag forced on, so a pass shows that the gate held the request for a substantive reason and not only because the flag is off.
7. THE Recourse_Platform SHALL record the result as `passed` only WHEN there is at least one scenario and every scenario matched its expected decision.
8. THE Recourse_Platform SHALL label the simulation to the owner as fixture-based, with no model answer generated, and SHALL NOT present a pass as a guarantee of reliability.
9. THE Recourse_Platform SHALL NOT let a simulation change the live agent or the live configuration.
_Traces to old spec: R05.2 (preview prevents real external actions), R17.4 (stubbed side effects), R26.3 (production release code, stubbed adapters); old tasks 6.2, 6.9_
### Requirement 9: Coverage record bound to the content hash
**User Story:** As a publisher, I want the test evidence tied to the exact version I publish, so that an old pass cannot cover a changed agent.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL store at most one coverage record for each (configuration, content hash).
2. WHEN the same configuration and hash are simulated again, THE Recourse_Platform SHALL replace the record's result, counts, detail and author instead of adding a second record.
3. THE Recourse_Platform SHALL store, in the record, the result (`passed` or `failed`), the number of scenarios and the number that passed, and the per-scenario detail.
4. WHEN a configuration's content hash changes, THE Recourse_Platform SHALL no longer count the earlier record as coverage for it.
5. WHEN a version is published, THE Recourse_Platform SHALL require a record with result `passed` whose hash equals the version's current content hash. Otherwise it SHALL refuse with 409 `coverage_required`.
6. THE Recourse_Platform SHALL NOT let a failed record or a record for another hash satisfy publication.
_Traces to old spec: R26.4 (results bind configuration versions), R17.3 (changes invalidate approvals), R05.2; old tasks 6.2, 6.12_
### Requirement 10: Builder simulation and stale dependencies
**User Story:** As a publisher, I want a builder simulation to prove my confirmed requirements against the code that will run them, so that a code or model change cannot slip past the evidence.
#### Acceptance Criteria
1. WHEN an Editor runs the `simulate` action, THE Recourse_Platform SHALL compile the confirmed draft into a new configuration and, where the draft has a policy, a new delegation version, then run the configuration scenarios of Requirement 8 and the requirement scenarios of Requirement 14.
2. THE Recourse_Platform SHALL store a simulation run with its results, its state (`passed` only if every case passed) and its bindings.
3. THE Recourse_Platform SHALL bind each run to a versioned dependency manifest that covers every release-relevant source component, delegation-runtime version, simulation and fixture schema, configuration hash, policy hash, workflow hash, requirement-set hash, validator version and the primary, bulk and fallback model strings.
4. WHEN any bound value or manifest entry changes, THE Recourse_Platform SHALL treat earlier runs as stale, and SHALL NOT accept them at publication.
5. WHEN a published workflow's dependency bindings no longer match a passing run, THE Recourse_Platform SHALL hold the delegated workflow at request time until the platform has rerun the affected checks and they pass.
6. THE Recourse_Platform SHALL rerun the platform-authored suite itself when a platform dependency changes, and SHALL NOT ask the owner to republish for that reason alone. THE Recourse_Platform SHALL ask the owner only WHEN a rerun fails or an owner-confirmed requirement no longer passes. (This states the product rule that an owner is never asked to migrate, republish for its own sake or reconfigure an agent for a worker change.)
7. THE Recourse_Platform SHALL run the full mandatory suite WHEN it cannot tell which test a changed dependency affects.
8. THE Recourse_Platform SHALL keep owner-visible simulations, development tests and frozen release sets separate, and SHALL NOT use a client upload or a client message as a simulation fixture.
9. THE Recourse_Platform SHALL keep the fixture names in each case (for example `supported-scope-required-facts-v1`) so a result can be traced to its fixture.
10. WHEN a run does not pass, THE Recourse_Platform SHALL set the builder draft to `simulation_failed`, mark the coverage record `failed`, and keep the failed cases visible to the owner.
_Traces to old spec: R26.4, R26.3, R17.4; docs/11 section 5 (bind runs to versions; stale runs cannot publish); old tasks 6.9, 6.12_
### Requirement 11: Guided builder
**User Story:** As an owner, I want to build my agent by answering plain questions and confirming each answer, so that I never write code or prompts.
#### Acceptance Criteria
1. WHEN an Editor opens `GET /v1/professional/profiles/{profile_id}/builder`, THE Recourse_Platform SHALL load or create the one builder draft for that profile and return its revision, state, confirmed values, candidate, conversation, values hash, blockers, requirements, missing fields, coverage, scope and the caller's `can_edit`, `can_publish` and `verified` flags.
2. THE Recourse_Platform SHALL begin with the open question "What would you like your agent to handle for your practice?" and SHALL reuse the profile's jurisdictions and practice areas instead of asking for them.
3. THE Recourse_Platform SHALL ask for seven fields in a fixed order, and SHALL list the fields still missing.
4. WHEN the owner sends `say` with a field and text, THE Recourse_Platform SHALL store the answer as a candidate, set the draft to `needs_clarification`, and apply nothing.
5. IF a candidate is pending, THEN THE Recourse_Platform SHALL refuse another `say` with 409 `builder_state`.
6. WHEN the owner sends `confirm`, THE Recourse_Platform SHALL write the candidate to the confirmed values, clear the tested hash and the linked configuration, and return the draft to `draft`.
7. WHEN the owner sends `discard`, THE Recourse_Platform SHALL drop the candidate and change no value.
8. THE Recourse_Platform SHALL require every command to carry `expected_revision` and a unique `operation_id`.
9. IF `expected_revision` is not the draft's revision, THEN THE Recourse_Platform SHALL respond 409 `builder_state` and change nothing.
10. WHEN the same `operation_id` is replayed with identical content, THE Recourse_Platform SHALL return the current view without applying it again. WHEN it is replayed with changed content, THE Recourse_Platform SHALL respond 409 `builder_state`.
11. THE Recourse_Platform SHALL increase the draft revision by one for each applied command, and SHALL stop at 1000 revisions.
12. WHILE the draft is `published`, THE Recourse_Platform SHALL accept only `revise`.
13. WHILE a generation is queued, running or paused, THE Recourse_Platform SHALL refuse every command with 409 `builder_state`.
14. THE Recourse_Platform SHALL show the owner a live plain-language draft: confirmed values, what is still needed, pending blockers, requirements with their source quotes, and the structured policy and workflow behind an optional details view.
15. THE Recourse_Platform SHALL state the limits of the builder to the owner: proposals need confirmation, simulation and publication, only supported components run, and platform budgets, coverage, consent and review gates still apply.
16. THE Recourse_Platform SHALL treat "looks good" and "do everything" as plain text. They SHALL NOT confirm, publish or grant tools.
17. THE Recourse_Platform SHALL phrase its questions in the owner's terms: what the agent may get done without the owner, and what the owner wants to review.
18. THE Recourse_Platform SHALL keep the builder conversation private to people with access to the profile.
_Traces to old spec: R17.1 (open question, reuse profile data, focused follow-ups), R17.2 (live draft, unresolved choices, extracted wishes grant nothing), R17.5 ("looks good" does not publish), R17.8 (revision checks); docs/09 sections 5 and 6; old tasks 6.8_
### Requirement 12: Free-form AI builder
**User Story:** As an owner, I want to describe my workflow in my own words and review what the platform understood, so that I do not have to fill in every field.
#### Acceptance Criteria
1. WHEN an Editor calls `POST /v1/professional/profiles/{profile_id}/builder/generations` with `expected_revision`, `operation_id`, `message` (up to 8000 characters), `max_tokens` (1000 to 100000), `max_model_calls` (1 to 3) and `max_cost_usd_nanos` (1 to 1,000,000,000), THE Recourse_Platform SHALL queue a durable generation and respond 202 with its ids and dispatch state.
2. THE Recourse_Platform SHALL refuse the call with 409 `builder_state` WHEN the revision is stale, the draft is published, a candidate is pending or another generation is active.
3. WHEN the same `operation_id` is replayed with the same content, THE Recourse_Platform SHALL return the original generation. WHEN it is replayed with changed content, THE Recourse_Platform SHALL respond 409 `builder_state`.
4. THE Recourse_Platform SHALL require the owner to set the token, call and cost limits, and SHALL NOT supply defaults on the server.
5. THE Recourse_Platform SHALL run the generation as a durable task under the owner's personal agent with no matter, no recipient, no mandate, zero messages and a 15-minute lifetime.
6. WHEN the worker starts, THE Recourse_Platform SHALL re-check that the owner still holds `edit`, that the task limits do not exceed the confirmed limits, and that the draft context has not changed. Otherwise it SHALL end the generation with a reason and call no model.
7. THE Recourse_Platform SHALL send the model only the draft snapshot, the profile's name, scope and agent id, and the authorised roster of the firm's active members with their permissions. It SHALL NOT send any client matter, fact, message or document.
8. THE Recourse_Platform SHALL accept a model result only as a strict `WorkflowProposal`: a message, a config patch over the seven fields, a policy patch, an optional workflow, and 1 to 20 requirements. It SHALL reject unknown fields.
9. IF a proposed requirement's source quote is not a substring of the owner's message, THEN THE Recourse_Platform SHALL fail the generation and store no proposal.
10. IF a proposal would turn a request type that the owner prohibited into any other mode, THEN THE Recourse_Platform SHALL fail the generation and store no proposal. THE Recourse_Platform SHALL check the same rule again WHEN the owner confirms a stored proposal.
11. WHEN a generation succeeds, THE Recourse_Platform SHALL store the proposal as the draft's candidate and each requirement with disposition `proposed`, set the draft to `needs_clarification`, and apply nothing.
12. THE Recourse_Platform SHALL commit the proposal, the requirement rows and the job completion in one guarded step. A stale worker SHALL NOT write.
13. WHEN the owner confirms a proposal, THE Recourse_Platform SHALL apply its whole patch to the draft, clear the tested hash and the linked configuration, and set each requirement's disposition and binding hash as in Requirement 13.
14. WHEN the owner discards a proposal, THE Recourse_Platform SHALL mark its `proposed` requirements `discarded` and change no value.
15. WHEN an Editor calls `POST …/generations/{generation_id}/cancel`, THE Recourse_Platform SHALL cancel the task so that no model call starts and no proposal is applied. A model call already made keeps its recorded usage.
16. WHEN the requester calls `GET …/generations/{generation_id}`, THE Recourse_Platform SHALL return state, reason and task state even if the requester has lost team access. The response SHALL NOT include draft content.
17. WHEN the budget cannot admit a model call, THE Recourse_Platform SHALL end the generation with a reason and make no call.
18. THE Recourse_Platform SHALL accept no proposal text as code, as a permission or as a credential. The proposal schema SHALL NOT include a field that grants a tool, grants client consent, verifies identity or activates a category.
19. THE Recourse_Platform SHALL treat pasted reference text as untrusted data. It SHALL NOT let that text widen the schema, tools or permissions.
_Traces to old spec: R17.2, R17.7 (supported components only, no arbitrary code); docs/09 section 6 (pipeline); steering trust-and-implementation (builder proposes allowlisted changes); old tasks 6.8, 6.11_
### Requirement 13: Builder requirements and dispositions
**User Story:** As an owner, I want every instruction I confirm to be recorded as a requirement I can see, narrow or withdraw, so that nothing I asked for is dropped quietly.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL store, for each requirement: the draft, the generation, the owner's meaning, the quoted source text, a definition (target, rule ids, reason) and a disposition.
2. THE Recourse_Platform SHALL support these targets: the seven guided fields, `rules`, `review`, `limits`, `lifecycle`, `workflow` and `unsupported`.
3. WHEN the owner confirms a proposal, THE Recourse_Platform SHALL set a requirement to `mapped` WHEN its target is supported and the draft holds a value for it, `unsupported` WHEN its target is `unsupported`, and `unresolved` otherwise. A requirement that targets `purpose` SHALL be `unresolved`, because purpose text is not evidence that anything works.
4. WHEN a requirement is confirmed, THE Recourse_Platform SHALL record the confirming user, the draft revision, and a binding hash over the targeted value.
5. WHEN a whole-workflow requirement is confirmed without rule ids, THE Recourse_Platform SHALL derive the rule ids from the confirmed graph and SHALL NOT take them from the model.
6. IF the value a requirement targets changes after confirmation, THEN THE Recourse_Platform SHALL report a blocker that tells the owner to revise or withdraw the requirement explicitly.
7. WHEN an Editor sends `withdraw_requirement` for a confirmed requirement of the draft, THE Recourse_Platform SHALL set it to `withdrawn`, record the user and revision, clear the tested hash and the linked configuration, and add the withdrawal to the conversation.
8. THE Recourse_Platform SHALL refuse to withdraw a requirement that is unconfirmed, already discarded or withdrawn, in another draft, or WHILE a candidate is pending.
9. THE Recourse_Platform SHALL keep an unsupported request visible as an `unsupported` requirement and SHALL NOT replace it with an easier promise.
10. THE Recourse_Platform SHALL NOT let the builder, the model or a rerun withdraw or narrow a confirmed requirement. Only a person with edit permission acting through `withdraw_requirement` or a confirmed revision may.
11. THE Recourse_Platform SHALL NOT let an owner withdraw a platform invariant. Platform scenarios are not requirements and always run.
_Traces to old spec: R26.1 (BuilderRequirement mapped to rule targets), R26.2 (only explicit owner confirmation narrows or withdraws; invariants cannot be withdrawn), R17.2 (requirement provenance); docs/11 section 5; old tasks 6.8, 6.12_
### Requirement 14: Requirement-to-rule-to-test coverage and publication blockers
**User Story:** As a publisher, I want to see for each confirmed instruction the rule that implements it and the passing tests, and to be blocked when one is missing, so that I never publish an instruction that nothing checks.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL, for each active requirement, produce at least one positive and one boundary or negative case from the production release-gate and delegation code, with expected outcomes the server writes and the model does not.
2. WHEN a requirement targets a rule set or workflow, THE Recourse_Platform SHALL map it to the cases of the rules it names, and SHALL report a failing "missing coverage" case WHEN the rule ids are absent or unknown.
3. THE Recourse_Platform SHALL generate for each policy rule: a positive case at the mode the rule sets, a boundary case after policy expiry, a case outside the approved scope, a case with an unapproved private field, a case with an unlisted recipient WHEN the scope is named agents, and a case with missing required facts that must become prepare-only.
4. THE Recourse_Platform SHALL generate for each workflow step: an entry case, a completion case and a transition case to each successor.
5. THE Recourse_Platform SHALL always add the platform case that an unlisted action is denied by default.
6. THE Recourse_Platform SHALL check the data fields (`services`, `intake`, `availability`, `escalation`) against the compiled configuration, and the `limits`, `review` and `lifecycle` targets against the runtime capacity, reviewer-choice and expiry code, and the mode targets against the gate's resolved mode.
7. IF a requirement lacks a positive or a boundary case, or its case fails, THEN THE Recourse_Platform SHALL record a failing case for it and SHALL block publication.
8. WHEN a requirement is not `mapped`, OR was not confirmed, OR its binding hash no longer matches, THE Recourse_Platform SHALL list it as a blocker. THE Recourse_Platform SHALL refuse `simulate` and `publish` while any blocker exists.
9. THE Recourse_Platform SHALL show the owner the requirement, its disposition, its source quote and each case's name, expected outcome and observed outcome, and SHALL show a failing case as a failure.
10. THE Recourse_Platform SHALL require the positive and boundary pair for each active requirement. It has no way to record a publisher-approved equivalent assertion (Open question 9).
11. THE Recourse_Platform SHALL mark a prohibition's positive case as passing WHEN the prohibition is enforced.
12. THE Recourse_Platform SHALL hold a paraphrase of an owner restriction (for example "should I cancel tomorrow?" for "ask me before recommending termination") under the same restriction, and SHALL still allow an independently permitted observation.
13. THE Recourse_Platform SHALL keep platform-wide privacy and prohibition cases mandatory in every run.
14. THE Recourse_Platform SHALL NOT let a model both invent a rule and declare its output correct. Expected outcomes SHALL come from the server's own assertions or from an owner or reviewer.
15. THE Recourse_Platform SHALL pass B17 to B20 before the builder is enabled for live use.
_Traces to old spec: R26.1, R26.2, R26.3, R26.5; docs/11 section 5; old tasks 6.12_
### Requirement 15: Isolation of builder dialogue and simulation
**User Story:** As a client and as an owner, I want the builder and its tests to stay away from real client data and real delivery, so that building an agent can never leak or send anything.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL store builder conversations, candidates, generations and requirements in builder tables that no client-facing route reads.
2. THE Recourse_Platform SHALL NOT read, copy or write client memory, matter facts, documents or messages in the builder or its simulations, and SHALL NOT copy real client data into builder examples.
3. THE Recourse_Platform SHALL NOT send a message, open a thread, call a provider for a simulation or reserve a client mandate during a simulation.
4. THE Recourse_Platform SHALL record what a simulated action would have done as a result row and SHALL NOT perform it.
5. THE Recourse_Platform SHALL NOT let a person who lacks `edit` or `publish` on the agent read or change a builder draft. A caller with no access SHALL get 404.
6. THE Recourse_Platform SHALL NOT let a configure-only member verify the profile or publish.
7. THE Recourse_Platform SHALL send model calls for a generation through the provider layer as a builder-only task, so that the cap for a builder response cannot be used for a client task.
8. THE Recourse_Platform SHALL keep credentials out of chat messages and drafts.
_Traces to old spec: R17.4 (isolated fixtures, no production client-memory writes, no real delivery), R05.2; docs/09 section 6; steering trust-and-implementation; old tasks 6.9_
### Requirement 16: Publication preconditions
**User Story:** As a client, I want an agent to go live only after the right people have verified, tested and approved it, so that I can trust what I see in the registry.
#### Acceptance Criteria
1. WHEN a version is published, THE Recourse_Platform SHALL require that the caller holds `publish` on the profile's agent.
2. THE Recourse_Platform SHALL require current verification of the profile. Otherwise it SHALL refuse with 409 `publication_blocked` ("profile is not verified").
3. THE Recourse_Platform SHALL require the agent to be a lawyer or firm agent bound to the profile.
4. THE Recourse_Platform SHALL require the agent's name and scope to satisfy Requirement 4.
5. THE Recourse_Platform SHALL require a handle for the profile, and SHALL activate a pending handle in the same transaction as the publication.
6. THE Recourse_Platform SHALL require a passing coverage record for the exact content hash (Requirement 9).
7. THE Recourse_Platform SHALL require every publishable configuration to be linked to a builder draft that is `ready_for_approval`, has no pending candidate and no blocker, and has a tested hash equal to its current values hash.
8. THE Recourse_Platform SHALL require every publishable configuration to have a passing simulation run whose dependency bindings equal the current bindings.
9. THE Recourse_Platform SHALL rebuild the supported configuration fields from the confirmed draft and refuse publication WHEN they differ from the stored configuration.
10. THE Recourse_Platform SHALL require every active Builder requirement to be confirmed, mapped to supported rules and covered by passing positive and boundary tests under Requirement 14.
11. WHEN the profile belongs to a firm, THE Recourse_Platform SHALL require an assigned primary reviewer and at least one active member who still holds `review`.
12. WHEN a policy, workflow or policy revision is attached, THE Recourse_Platform SHALL require an assigned primary reviewer, a policy that has neither expired nor reached its review date, and reviewers who still hold `review`.
13. WHEN a configuration selects a substantive advisory category, THE Recourse_Platform SHALL require an authenticated Publisher approval and a separate professional sign-off bound to the exact configuration, policy, workflow, requirements, simulation, dependency-manifest and category hashes. The professional signer SHALL have a current verified professional record and a recorded competence scope that covers the category jurisdiction and topic.
14. THE Recourse_Platform SHALL treat policy publication, category activation, client disclosure consent and exact-response review as separate grants. Holding `publish`, `review` or operator status SHALL NOT substitute for another grant, and publication SHALL NOT approve any later answer.
15. THE Recourse_Platform SHALL require every publication interface, including a compatibility interface, to satisfy the applicable criteria 1 to 14 and 18 to 20 in the same transaction. An interface that cannot create and validate the required builder, coverage, reviewer, policy, sign-off and hash records SHALL be unavailable.
16. THE Recourse_Platform SHALL NOT let firm membership alone grant publication, review or access to any client matter.
17. THE Recourse_Platform SHALL allow a draft to be created and tested before verification, and SHALL block only publication until verification is current.
18. WHEN a configuration selects a Substantive advisory category, THE Recourse_Platform SHALL require an Owner-approved Delegation policy for the individual lawyer or firm agent whose effective scope, including jurisdictions, topics, claim kinds and recommendation types, is no broader than the platform category.
19. IF the Delegation policy required by criterion 18 is missing, invalid or broader than the platform category, THEN THE Recourse_Platform SHALL refuse publication with 409 `publication_blocked`.
20. WHERE a configuration is limited to a Service-information-only agent, THE Recourse_Platform SHALL allow publication without a Delegation policy only when every other applicable builder, coverage, simulation, verification, permission, reviewer, sign-off and exact-hash gate in this requirement passes.
_Traces to old spec: R17.5 (verification, permissions, professional sign-off), R17.6 (separate edit, publish, review, intake; membership grants nothing by itself), R16.8 (publication is its own grant), R26.2 (publication blocked on coverage); old tasks 6.10, 6.12_
### Requirement 17: Explicit approval, revision checks and problem codes
**User Story:** As a publisher, I want publication to be my explicit act on the exact version I tested, and I want a clear reason when it is refused.
#### Acceptance Criteria
1. WHEN the owner sends the builder action `publish`, THE Recourse_Platform SHALL require `expected_hash` to equal the draft's tested hash and `expected_revision` to equal the draft's revision.
2. THE Recourse_Platform SHALL require the `publish` permission for the `publish` action and `edit` for every other action.
3. WHEN a publish succeeds, THE Recourse_Platform SHALL set the builder draft to `published` and add a confirmation to the conversation.
4. IF the draft changed after the simulation, THEN THE Recourse_Platform SHALL refuse with 409 `builder_state` and "publication needs the exact tested draft; simulate again".
5. WHEN a publication is refused over `POST /v1/agents/configs/{config_id}/publish`, THE Recourse_Platform SHALL respond 409 with the typed code produced by the failed precondition: `coverage_required` for missing or stale coverage and `publication_blocked` for another publication precondition. Free-text exception messages SHALL NOT select the code.
6. WHEN a publication is refused through the builder, THE Recourse_Platform SHALL respond 409 `builder_state` with the reason in plain words.
7. IF the configuration or profile is not accessible to the caller, THEN THE Recourse_Platform SHALL respond 404.
8. THE Recourse_Platform SHALL make a repeated builder `publish` command with the same `operation_id` and content return the current view without a second publication.
9. WHEN publication races with another save or another publication, THE Recourse_Platform SHALL serialise them on the profile lock, so that one approval cannot publish a draft the publisher did not review.
10. THE Recourse_Platform SHALL accept the publish permission for a person who lost `edit` but keeps `publish`, and SHALL let that person inspect the draft and publish a tested version. THE Recourse_Platform SHALL NOT let that person configure it.
11. THE Recourse_Platform SHALL show the publisher the exact version, content hash, handle, workflow summary, reviewers, data access and limits before the final approval, and SHALL state that publication gives no access to anyone's matters.
_Traces to old spec: R17.5 (explicit authenticated approval of tested hashes), R17.8 (revision checks, concurrent editors), R26.2; docs/09 section 6 (revision precondition, idempotent operation); old tasks 6.10, 6.12_
### Requirement 18: Changing a live agent: restriction, migration and rollback
**User Story:** As an owner, I want to change or roll back my live agent safely, so that a mistake does not widen what a running task may do.
#### Acceptance Criteria
1. WHEN the owner chooses "Change my agent" (`revise`), THE Recourse_Platform SHALL open a new draft state from the live values, clear the tested hash and the linked configuration, and leave the published version unchanged and working.
2. THE Recourse_Platform SHALL create a new configuration version for every change to tone, scope, authority, evidence, recipients, tools or review rules. A change to tone alone still produces a version.
3. WHEN a change affects authority, evidence, recipients, tools or review rules, THE Recourse_Platform SHALL stale the affected simulation and approval state and require the relevant gates again.
4. WHEN a narrower version is published, THE Recourse_Platform SHALL make it the only live version at once. New and pending actions SHALL follow the narrower rules at their next check, per `professional-agent-runtime`.
5. WHEN a broader version is published, THE Recourse_Platform SHALL NOT enlarge any running task. A running task keeps its original maximum authority, and may continue only inside the intersection of its original authority and the current rules, per `professional-agent-runtime`.
6. THE Recourse_Platform SHALL treat a rollback as a new version created from an older version's values, and SHALL run all gates, including current verification and permissions, before it goes live. A rollback SHALL NOT revive a revoked grant.
7. WHEN a policy has expired or reached its review date, THE Recourse_Platform SHALL refuse to publish it, and `professional-agent-runtime` treats delegated work as prohibited. Nothing tells the owner beforehand (Open question 10).
8. THE Recourse_Platform SHALL show the owner, for a pending guided change, the value before and after, and for a free-form proposal, the seven fields now and proposed and a summary of the proposed workflow. It does not compare the draft with the live version (Open question 7).
9. WHEN a policy change makes an earlier response approval stale, THE Recourse_Platform SHALL require a new exact-response review. That check belongs to `professional-agent-runtime`.
10. THE Recourse_Platform SHALL make a restriction effective only by publishing a narrower version through the same gates. Pause and suspension are owned by `professional-presence` Requirements 27 to 29. A quick-narrow control is Open question 3, and none exists.
11. THE Recourse_Platform SHALL keep the history of drafts, versions, policies and approvals, and SHALL NOT delete them on a change.
_Traces to old spec: R16.7 (publication of a broader policy or rollback does not enlarge a task; restriction blocks pending actions), R17.3 (behavioural diff, invalidate approvals), R17.8 (new draft, preserve history); docs/09 section 6 (after publication); old tasks 6.11_
### Requirement 19: Compatibility publication path
**User Story:** As a platform operator, I want an older client to receive a safe refusal or the same governed publication flow, so that no compatibility route bypasses the conversational builder.
#### Acceptance Criteria
1. WHEN a caller uses an older `/versions`, `/simulate` or `/publish` route, THE Recourse_Platform SHALL either respond with a typed unavailable response that directs the caller to the governed builder or translate the request into the same builder draft and records used by Requirements 11 to 17.
2. THE Recourse_Platform SHALL NOT publish a configuration that has no builder draft, active requirement set, passing requirement coverage, assigned reviewer where required, current simulation bindings, exact Publisher approval and required professional sign-off.
3. WHEN a compatibility adapter creates a builder draft, THE Recourse_Platform SHALL preserve the caller's authenticated identity and SHALL require confirmation of every imported instruction before simulation.
4. THE Recourse_Platform SHALL apply Requirement 16 to every compatibility publication without an exception for a configuration that has no policy or workflow.
5. THE Recourse_Platform SHALL keep compatibility service functions used by automated tests action-free unless the test passes the same publication preconditions.
6. THE Recourse_Platform SHALL expose no public compatibility route that can create generic coverage in place of requirement-to-rule-to-test coverage.
_Traces to old spec: R05.1, R05.2, R17.5, R26.1, R26.2 (every publication path has the same requirement coverage and exact tested-hash gates); old tasks 6.2, 6.12_
### Requirement 20: Practice console: Agents tab
**User Story:** As an owner, I want one place to create, test and publish my agent and to see why something is blocked, so that I do not need support to finish.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL show the Agents tab of the practice console to a signed-in professional, with one chip for each agent they can edit or publish and a way to create another.
2. WHEN an owner creates an agent, THE Recourse_Platform SHALL ask for the verified name, jurisdictions, topics and, for a firm, the firm, and SHALL show the handle and verification status.
3. THE Recourse_Platform SHALL show the guided question for the next missing field, the owner's answers, the pending candidate with "Confirm change" and "Discard change", and a worked example for empty answers.
4. THE Recourse_Platform SHALL show the live draft with each confirmed value or "Not confirmed", and what is still needed.
5. THE Recourse_Platform SHALL enable "Run simulation" only WHEN the caller may edit, the draft is not published, no generation is pending, no blocker exists, no field is missing and no proposal is waiting.
6. THE Recourse_Platform SHALL enable "Review and publish" only WHEN the caller may publish, the draft is `ready_for_approval`, no generation or proposal is pending and the agent has a handle. It SHALL enable the final "Publish tested version" button only WHEN the profile is verified.
7. THE Recourse_Platform SHALL show "Change my agent" for a published draft to a caller who may edit.
8. THE Recourse_Platform SHALL show simulation results as a list of cases with a pass or fail mark, the case name and the observed outcome, and SHALL say they are fixtures with no model answer.
9. THE Recourse_Platform SHALL group the results of requirement cases under their requirement, with disposition and source quote, and SHALL show blockers before the owner simulates or publishes.
10. THE Recourse_Platform SHALL show the plain-words reason when a command is refused.
11. THE Recourse_Platform SHALL reuse the same `operation_id` for an uncertain command, and SHALL let only an explicit "Retry pending operation" resend it. No other button SHALL resend it.
12. THE Recourse_Platform SHALL show the free-form composer only to a caller who may edit, ask the owner to approve a cost limit before the first message, and withdraw that approval WHEN any limit changes.
13. THE Recourse_Platform SHALL show a pending proposal as "Proposed changes · not applied", with the before and after values, the workflow summary, what the platform understood and any unsupported request.
14. THE Recourse_Platform SHALL let the caller leave a pending generation, come back, and cancel it.
15. THE Recourse_Platform SHALL show a configure-only member no publish control and no verification control.
16. THE Recourse_Platform SHALL show the publication review with the version, content hash, handle, workflow and reviewers.
_Traces to old spec: R17.1, R17.2, R17.5, R26.2 (display); old task 7.7 (practice views, builder part); old tasks 6.8, 6.10, 6.12_
## Open questions
Each question lists the options and what the code does today. Tasks that wait on an answer are marked in `tasks.md`.
1. **Compatibility `/versions` → simulate → publish path. Decided 2026-11-12.** The public path may not bypass the builder. A retained compatibility adapter must create and pass the same confirmed requirements, requirement coverage, reviewer assignment, professional sign-off, simulation bindings and exact tested-hash approval as Requirements 11 to 17; otherwise the routes are unavailable. Requirement 19 owns the closure. Existing tests may retain action-free service helpers but may not treat generic coverage as publication authority.
2. **Stale dependency bindings: who reruns?** Requirement 10.5 and 10.6 follow the product rule that an owner is never asked to republish for a worker or capability change. Options: (a) the platform reruns the platform-authored suite when a bound file or model string changes, holds the delegated workflow until it passes, and asks the owner only on failure; (b) keep today's behaviour where the owner re-simulates and republishes; (c) bind to a version label that the release process bumps on purpose, not to file hashes. Today: `dependency_bindings` hashes 14 source files and three model strings. After any deploy that changes one of them, `require_runtime_bindings` raises `DelegationDenied` ("published workflow dependencies changed; retest and republish") and the delegated workflow is held for every published agent until its owner re-simulates and republishes.
3. **Restrict and roll back.** Requirement 18.4 and 18.10 need a decision on a quick-narrow control. Pause and suspension of the live agent are owned by `professional-presence` (decided: its Requirements 27 to 29 and Open question 2); this spec owns only narrowing and rollback. Options: (a) a separate narrowing path for a publisher that skips full re-simulation and never widens authority; (b) only publish a narrower version through the full gates. Today: the constants `PAUSED` and `SUSPENDED` exist in `professional_service.py` and nothing sets them. No endpoint unpublishes an agent, and there is no rollback action. The only ways to stop a live agent are to publish a newer version or to change the agent's identity status elsewhere. There is no rollback action.
4. **Who may confirm or withdraw a requirement in a firm.** Requirement 13.10 says a person with edit permission. Options: (a) keep `edit`; (b) require `publish` to withdraw or narrow a requirement that a publisher confirmed; (c) require a second person. Today: `confirm` and `withdraw_requirement` need only `edit`. A configure-only member can withdraw a requirement a publisher saw, and publication is then checked against the new hash, so the publisher sees it only through the values hash.
5. **Professional sign-off for substantive categories. Decided 2026-11-12.** Publication of an agent that selects a substantive category requires both an authenticated Publisher approval and a separate professional sign-off on the exact tested configuration, policy, workflow, requirements, dependency-manifest and category hashes. The signer must have a current verified professional record and recorded competence scope covering the category jurisdiction and topic. `legal-research` owns the separate qualified category-activation approvals; neither grant substitutes for the other.
6. **FAQ authoring.** Requirement 4.8 needs a path. Options: (a) add a seventh-or-eighth guided field for FAQs and let the free-form patch carry them; (b) keep FAQs on the legacy path only. Today: the builder never sets `approved_faqs`. It stays `[]` for every builder agent. The runtime reads FAQs from the configuration as the only approved knowledge besides services text.
7. **Behavioural diff and policy diff.** Requirement 18.8 and R17.3 need a definition. Options: (a) field-level before and after only (today for guided and the config patch); (b) also a rule-level diff against the live version; (c) also the list of scenarios whose outcomes differ between the live and draft versions. Today: the guided candidate shows `before` and the proposed value. The free-form view shows "Now" and "Proposed" for the seven fields and a summary of the proposed workflow. Nothing compares the draft with the live version, and nothing compares scenario outcomes.
8. **Simulation depth: policy fixtures or conversations.** Requirement 8 and 14 test the gate and policy code with fixtures. R17.4 and docs/09 ask for simulated normal, exceptional and hostile client and peer conversations, and allow a separately approved simulation budget for model calls. Options: (a) keep decision-level fixtures and add a fixed hostile-input set; (b) add conversation-level runs with a stubbed provider and a stubbed adapter; (c) add model-in-the-loop runs under a separate simulation budget. Today: only decision-level fixtures run. No scenario carries a client message, a hostile instruction, a pasted document or a peer message, and no model is called.
9. **Equivalent assertions and the `purpose` target.** Requirements 13.3 and 14.10 need a rule. Options: (a) a publisher-approved equivalent pair with a recorded reason; (b) always require the positive and boundary pair; and for `purpose`, an informational disposition that does not block. Today: a requirement that targets `purpose` becomes `unresolved` and blocks simulation until the owner withdraws it. The `services`, `intake` and `availability` boundary case is fixed text and always passes (see design, "Current state and gaps"). No equivalent-assertion approval exists.
10. **Notice before a policy expires.** Requirement 18.7 needs a channel. Options: (a) in-app notice and a pending-work count before `review_at`; (b) email through the platform's email service; (c) none. Today: when `review_at` or `expires_at` passes, the runtime answers `prohibited` for delegated work. Nobody is told. Publication is refused for an expired policy, so the owner finds out only when they try to publish.
11. **Version churn from repeated simulation.** Requirement 1.7 creates a new configuration for each run, even when nothing changed. Options: (a) reuse the draft configuration when the values hash is unchanged; (b) keep a new version each run and hide superseded drafts in the app. Today: each `simulate` command allocates the next version number, so version numbers skip and drafts accumulate with no cleanup.
12. **Database guarantees.** Requirements 2.9 and 3.5 need enforcement below the application. Options: (a) a partial unique index on (profile) where status is `published`, and a trigger that refuses an update to a published row's substantive fields; (b) application locks only (today). Today: the profile row lock and the status checks enforce both rules. No index or trigger does.
