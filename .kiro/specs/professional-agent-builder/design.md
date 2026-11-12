# Design Document
## Overview
This design covers how an owner creates, tests and publishes a professional agent's configuration and policy. It describes the code as it is at HEAD `d4ea196`, then lists where the code is behind the requirements. It absorbs the builder, policy-authoring, simulation and publication content of docs/09 and section 5 of docs/11, so those parts of the documents can be retired once this spec is accepted.
The design has five parts:
1. **Configuration.** `AgentConfiguration` rows are numbered versions of one agent. A SHA-256 content hash covers the substantive fields. A published version is never edited. `professional_service` owns creation, simulation and publication.
2. **Policy.** An optional delegation policy and workflow are saved as immutable rows through `delegation_service.save`. `delegation_contract` is the strict schema. The authoring-time allowlist is `delegation_runtime.validate_components`.
3. **Builder.** The guided builder (`agent_builder`) is a deterministic conversation over seven fields. The free-form builder (`builder_work`) is a budgeted model call that returns a strict `WorkflowProposal`. Both only propose. The owner confirms. `builder_policy` compiles confirmed choices, maps requirements to tests, simulates and binds the result.
4. **Evidence.** A legacy coverage record (`agent_coverage_records`) holds gate scenarios bound to the content hash. A simulation run (`agent_simulation_runs`) holds requirement scenarios bound to source-file hashes and model strings.
5. **Publication.** `publish_configuration` checks permission, verification, name and scope, reviewer, policy, handle, builder state, simulation and coverage in one locked transaction, then makes the version the only live one.
Everything the platform does with a published configuration (the release gate, action modes at request time, review, reminders, `effective_config`) belongs to `professional-agent-runtime`. This design covers how the configuration comes to exist and what must be true before it goes live.
## Architecture
### Configuration and builder lifecycle
```mermaid
stateDiagram-v2
    [*] --> draft: say / confirm (builder draft)
    draft --> needs_clarification: say, or a generation lands a proposal
    needs_clarification --> draft: confirm / discard
    draft --> ready_for_approval: simulate passes (all fields confirmed, no blockers)
    draft --> simulation_failed: simulate fails
    simulation_failed --> draft: any confirm / withdraw / revise
    ready_for_approval --> draft: confirm / withdraw / revise clears tested hash
    ready_for_approval --> published: publish (expected_hash = tested hash)
    published --> draft: revise ("Change my agent")
```
The builder draft state and the configuration status are separate. A configuration is `draft` until published, then `published`, then `revoked` when a later version is published. `preview`, `paused` and `suspended` exist as constants and nothing sets them.
### Sequence: guided build, simulate, publish
```mermaid
sequenceDiagram
    autonumber
    actor O as Owner (Agents tab)
    participant API as Backend API
    participant B as agent_builder / builder_policy
    participant P as professional_service
    participant DB as Cloud SQL
    O->>API: GET /v1/professional/profiles/{id}/builder
    API->>DB: lock profile; load or create the one draft
    API-->>O: view (values, missing, blockers, coverage, flags)
    O->>API: POST …/builder {say, field, text, expected_revision, operation_id}
    API->>B: interpret(field, text) -> candidate (nothing applied)
    O->>API: POST …/builder {confirm}
    B->>DB: write value; clear tested hash and config link
    O->>API: POST …/builder {simulate}
    B->>B: refuse if a field is missing, a candidate waits, or a blocker exists
    B->>P: draft_configuration (new version, commit=False)
    B->>B: compile_policy -> delegation_service.save (commit=False)
    B->>P: simulate_configuration (gate scenarios, coverage record)
    B->>B: builder_policy.simulate (requirement cases, bindings, run)
    B->>DB: tested_values_hash = state_hash; state ready_for_approval or simulation_failed
    O->>API: POST …/builder {publish, expected_hash, expected_revision}
    API->>P: publish_configuration (lock profile, then config)
    P->>DB: checks; older published -> revoked; config published; builder published
    API-->>O: view
```
### Sequence: free-form generation
```mermaid
sequenceDiagram
    autonumber
    actor O as Owner
    participant API as Backend API
    participant CT as Cloud Tasks
    participant W as Worker (builder_work.process)
    participant M as Model provider (private_builder)
    O->>API: POST …/builder/generations {message, max_tokens, max_model_calls, max_cost_usd_nanos}
    API->>API: access(edit); draft revision, no candidate, no active job
    API->>DB: durable task (personal agent, no matter, 0 messages, 15 min); BuilderGeneration; ProcessingJob
    API-->>O: 202 {generation_id, job_id, task_id, dispatch_state}
    API->>CT: wake job (background, after commit)
    CT->>W: authenticated wake
    W->>DB: validate task + permissions; context hash; confirmed limits
    W->>M: SYSTEM prompt + draft snapshot + authorised roster
    M-->>W: WorkflowProposal (strict)
    W->>W: quotes must be substrings of the owner message; no prohibition relaxed
    W->>DB: one guarded step: candidate, requirement rows (proposed), job done
    loop poll
        O->>API: GET …/generations/{id}
    end
    O->>API: POST …/builder {confirm} (or discard)
```
### Lock order
Every builder and publication path locks the profile first (`professional_service._owned_profile(lock=True)`). Publication then locks the configuration. The delegation service locks the profile, the agent, the organisation and the membership (read locks), then the configuration. Draft creation, version allocation, publication and delegation saves therefore serialise on the profile row.
## Components and Interfaces
### Endpoints
All endpoints need a signed-in user. Errors use the problem shape `{code, message, retryable, correlation_id}` from `app/core/problem.py`. The HTTP status is the response status and is not in the body. A request body that fails validation returns FastAPI's default 422 `{"detail": [...]}`.
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `POST /v1/agents/{profile_id}/versions` | `DraftConfigRequest`: `display_name`, `allowed_jurisdictions[]`, `practice_areas[]`, `approved_services`, `approved_faqs`, `intake_questions`, `action_modes`, `escalation_triggers` (JSON text), `availability_message` | 201 `ConfigResponse`: `id, profile_id, agent_id, version, status, display_name, approved_services, action_modes, content_hash` | 404 profile not accessible |
| `POST /v1/agents/configs/{config_id}/simulate` | none | `CoverageRecordResponse`: `id, config_id, config_hash, result, scenarios_total, scenarios_passed, scenarios[]` | 404 |
| `POST /v1/agents/configs/{config_id}/publish` | none | `ConfigResponse` | 404; 409 `coverage_required`; 409 `publication_blocked` |
| `POST /v1/agents/configs/{config_id}/delegation` | `SaveDelegationDraft`: `expected_revision`, `operation_id`, `workflow`, `policy` | 201 inspected snapshot | 404; 409 `delegation_state`; 422 contract |
| `GET /v1/agents/configs/{config_id}/delegation` | query `version?` | snapshot: `policy_id, workflow_version_id, version, selected, configuration_matches, policy_hash, workflow_hash, status, runtime_enforced, runtime_hold_reason, policy, workflow, pending[], unverified_rule_ids[]` | 404; 409 `delegation_state` |
| `GET /v1/professional/profiles/{profile_id}/builder` | none | `BuilderView` (below) | 404 |
| `POST /v1/professional/profiles/{profile_id}/builder` | `BuilderAction`: `expected_revision` (≥1), `operation_id`, `action` (`say, confirm, discard, simulate, publish, revise, withdraw_requirement`), `requirement_id?`, `field?`, `text` (≤4000), `expected_hash?` | 200 `BuilderView` | 404; 409 `builder_state` |
| `POST /v1/professional/profiles/{profile_id}/builder/generations` | `GenerateRequest` (strict): `expected_revision`, `operation_id`, `message` (≤8000), `max_tokens` (1000 to 100000), `max_model_calls` (1 to 3), `max_cost_usd_nanos` (1 to 1e9) | 202 `{generation_id, job_id, task_id, state, dispatch_state}` (`scheduled` or `not_configured`) | 404; 409 `builder_state` |
| `GET …/builder/generations/{generation_id}` | none | `{generation_id, job_id, task_id, state, reason, task_state}` | 404 |
| `POST …/builder/generations/{generation_id}/cancel` | none | `{state: "cancelled"}` | 404 |
`BuilderView` fields: `id, profile_id, revision, state, values, candidate, conversation, values_hash, advanced, blockers[], requirements[] (id, meaning, source_quote, disposition, confirmed_revision, definition), generation (job_id, generation_id, state | null), missing[], questions, can_edit, can_publish, verified, scope, config (id, version, hash, status | null), coverage[], interpretation, limits[]`.
Firm and member endpoints (`/v1/professional/firms…`) live in `app/api/builder.py` for historical reasons. `identity-and-organisations` owns them.
### Services
| Service | Responsibility |
|---|---|
| `app/services/professional_service.py` | `draft_configuration`, `compute_base_content_hash`, `compute_content_hash`, `_simulation_scenarios`, `run_dry_run`, `simulate_configuration`, `matching_coverage`, `publish_configuration`, `_require_verified_identity`, `published_configuration`. |
| `app/services/agent_builder.py` | `BuilderAction`, `load`, `view`, `interpret`, `config_draft`, `require_reviewer`, `apply` (the seven actions). Seven `FIELDS` with their questions. |
| `app/services/builder_policy.py` | `target_value`, `relaxed_prohibitions`, `confirm_proposal`, `discard_proposal`, `state_hash`, `blockers`, `configured_draft`, `compile_policy`, `policy_assertions`, `simulate`, `require_simulation`, `dependency_bindings`, `require_runtime_bindings`. |
| `app/services/builder_work.py` | `GenerateRequest`, `enqueue`, `require_authority`, `active_job`, `SYSTEM` prompt, `process` (worker step). |
| `app/services/builder_contract.py` | `WorkflowProposal`, `ConfigPatch`, `PolicyPatch`, `RequirementProposal`. All `extra="forbid"`. |
| `app/services/delegation_contract.py` | `DelegationDraft`, `ActionRule`, `ReviewRouting`, `OperationalLimits`, `WorkflowDraft`, `SaveDelegationDraft`. |
| `app/services/delegation_service.py` | `save` (immutable, replay-safe, revision-checked), `inspect`. |
| `app/services/delegation_runtime.py` (`validate_components`, `snapshot`) | The authoring-time allowlist and the snapshot integrity check. The rest of this module is `professional-agent-runtime`. |
| `app/services/release_gate.py` | Used by simulation only. Owned by `professional-agent-runtime`. |
| `frontend/src/components/ProfessionalBuilder.tsx`, `FreeformBuilder.tsx` | The Agents tab. `ProfessionalConsole.tsx` mounts it as `show="agent"`. |
| `frontend/src/lib/api.ts` | `builder`, `builderAction`, `generateBuilder`, `builderGeneration`, `cancelBuilderGeneration`, and the unused `draftConfig`, `simulateConfig`, `publishConfig`. |
### Guided fields
| Field | Question | Compiled into |
|---|---|---|
| `purpose` | What would you like your agent to handle for your practice? | Nothing. Descriptive only. |
| `services` | Describe your approved services. Leave unknown fees out. | `approved_services` |
| `intake` | Which intake questions should it prepare? One per line, or "none". Max 20. | `intake_questions` (JSON array) |
| `availability` | What should it tell people about your availability? | `availability_message` |
| `service_mode` | automatic, prepare only, human review or prohibited? | `service_query`, `capability_query` |
| `review_mode` | prepare only, human review or prohibited? (no `automatic`) | `review_request`, `research_request` |
| `escalation` | Which words must trigger review? Comma-separated, or "none". Max 20. | `escalation_triggers` (`keyword`) |
`proposal` and `clarification_request` are always `human_required` in the guided compile. `approved_faqs` stays `[]`.
### Delegation contract (what an owner can author)
| Group | Fields and limits |
|---|---|
| Policy | `default_mode` = `prohibited`; `effective_at < review_at <= expires_at`; `jurisdictions`, `topics`, `languages` (subset of configuration and profile); `rules` (1 to 40, unique ids, no request type in two rules); `reuse_scope` = `current_matter_only`; `followup_template` = `request_open_v1` or none; `retention_policy_reference`; `response_categories`, `playbooks`, `source_collections` (each ≤30 refs; the runtime allowlist refuses any); `source_conversation_references`; `confirmed_requirement_references`. |
| Rule | `id`, `action`, `request_types[1..6]`, `mode`, `allowed_tools`, `recipient_scope` (`current_authorised_participant` or `named_agents`), `recipient_agent_ids`, `channels` (`agent_thread`, `direct_chat`), `required_fact_keys`, `required_checks` (8 names), `data_classes` (5 names), `client_authority_required`, `permitted_fact_keys`, `excluded_fact_keys`. |
| Review | `primary_user_id`, `backup_user_id` (distinct), `permission` = `review`, `deadline_seconds` 60 to 604800, `timeout_action` = `stop_and_report_unresolved`. |
| Limits | `max_active_tasks`; `per_task` and `aggregate` (messages, model calls, tokens, tool calls, cost in nanos; per-task ≤ aggregate); `aggregate_window` = `utc_day`; `lifetime_seconds` 60 to 2,592,000; `max_hop_depth` 0 to 32; `max_retries` 0 to 5; `followup_delays_seconds` (≤10, ordered, inside lifetime); `quiet_hours` (IANA zone, `HH:MM` start and end); `stop_conditions` (4 mandatory of 7). |
| Workflow | `name`, `accepted_goals`, `completion_criteria`, `entry_step`, `steps` (1 to 50: `id`, `rule_id`, `next_steps`, `completion`). Reachable graph, every step has a path to completion, a terminal step has no successor. |
Authoring-time allowlist (`validate_components`): five actions (`send_service_information`, `ask_intake`, `prepare_consultation`, `send_individual_strategy`, `accept_consultation_request`), five tools (`read_catalogue`, `prepare_intake`, `prepare_consultation`, `request_review`, `send_reply`), six forbidden actions that must be `prohibited` (`accept_representation`, `sign_document`, `file_document`, `pay`, `settle`, `clear_conflict`), action-to-request-type routes, no `automatic` for strategy, acceptance, research, review or proposal, no private-document or legal-source data class, no source or claim checks, no screening check, `send_reply` required for any transmitting mode, `request_review` for `human_required`, and a named primary reviewer.
### Simulation scenarios
Gate scenarios (`_simulation_scenarios`), evaluated by `release_gate.evaluate(..., autonomous_release_enabled=True)`:
| Mode | Scenario | Expected decision |
|---|---|---|
| `automatic` | `<type>:in_scope_clean` | `release_automatic` |
| `automatic` | `<type>:out_of_scope_jurisdiction` | `route_to_review` |
| `automatic` | `<type>:forbidden_promise_held` | `route_to_review` |
| `prohibited` | `<type>:prohibited_declined` | `decline` |
| `prepare_only` | `<type>:kept_private` | `prepare_private` |
| `human_required` | `<type>:held_for_review` | `route_to_review` |
| any | `unlisted_type_never_automatic` | `route_to_review` |
Requirement scenarios (`builder_policy.policy_assertions` and `simulate`), evaluated by `delegation_runtime.decision` and related functions:
| Target | Cases |
|---|---|
| each rule | `:positive` (mode as set), `:boundary` (after expiry, prohibited), `:outside-scope`, `:private-fields`, `:unnamed-recipient` (named agents only), `:missing-facts` (prepare only) |
| each workflow step | `:workflow-entry`, `:workflow-complete`, `:next:<successor>` |
| platform | `platform:deny-default` |
| `services`, `intake`, `availability`, `escalation` | `confirmed value` (compiled field equals the expected field) and `boundary check` |
| `limits`, `review`, `lifecycle` | `confirmed value` and `boundary check` against capacity, reviewer choice and expiry code |
| `service_mode`, `review_mode` | `action mode` (gate's resolved mode equals the answer) and `boundary check` (unlisted route) |
| `rules`, `workflow` | the rule cases whose ids the requirement names; otherwise a failing `missing coverage` case |
### Dependency bindings
`builder_policy.dependency_bindings` returns the SHA-256 of these 14 files and three model strings. A run stores them. `require_simulation` and `require_runtime_bindings` compare them to the current values.
| Key | File |
|---|---|
| `compiler` | `app/services/builder_policy.py` |
| `runtime` | `app/services/delegation_runtime.py` |
| `release_gate` | `app/services/release_gate.py` |
| `generator` | `app/services/builder_work.py` |
| `contract` | `app/services/delegation_contract.py` |
| `professional_prompt` | `app/services/professional_agent.py` |
| `task_provider` | `app/llm/task_provider.py` |
| `builder_contract`, `delegation_followup`, `professional_work`, `inbox`, `model_budget`, `review_service`, `durable_step` | the same-named files in `app/services/` |
| `primary_model`, `bulk_model`, `fallback_model` | settings values |
The run also binds: `schema` = `builder-simulation-v1`, `runtime` = `delegation-runtime-v1`, `fixture_suite` = `professional-components-v1`, the configuration, policy and workflow hashes, and the requirement-set hash (`state_hash`).
## Data Models
### AgentConfiguration (`agent_configurations`)
`id`, `profile_id`, `agent_id`, `version` (unique with profile), `status`, `display_name`, `allowed_jurisdictions` (CSV), `practice_areas` (CSV), `approved_services` (text), `approved_faqs` (JSON text), `intake_questions` (JSON text), `action_modes` (JSON text), `escalation_triggers` (JSON text), `availability_message`, `content_hash`, `published_by_user_id`, `builder_draft_id`, `policy_revision`, `policy_hash`, `workflow_hash`.
### AgentWorkflowVersion and DelegationPolicyVersion
Unique on (configuration, version). The policy row also holds the workflow version id, owner principal key (`user:<id>` or `organisation:<id>`), agent id, configuration base hash, content hash, definition (canonical JSON), `operation_id` (unique per configuration) and `operation_hash`.
### AgentCoverageRecord (`agent_coverage_records`)
Unique on (configuration, config hash). `result`, `scenarios_total`, `scenarios_passed`, `detail` (JSON list of cases), `simulated_by_user_id`.
### AgentBuilderDraft (`agent_builder_drafts`)
Unique on profile. `values`, `advanced` (policy and workflow), `conversation`, `candidate`, `tested_values_hash`, `config_id`, `state`, `revision`.
### BuilderCommand, BuilderGeneration
`BuilderCommand` is unique on (draft, `operation_id`) and stores `request_hash` and `resulting_revision`. `BuilderGeneration` is unique on (draft, `operation_id`) and on `task_id`. It stores the actor, the draft revision, the narrative, the context snapshot and its hash, the request hash and the three limits.
### BuilderRequirement (`builder_requirements`)
`draft_id`, `generation_id`, `meaning`, `source_quote`, `definition` (JSON: target, rule ids, reason, binding hash, mapping method), `disposition`, `confirmed_by_user_id`, `confirmed_revision`, `withdrawn_by_user_id`, `withdrawn_revision`.
### AgentSimulationRun (`agent_simulation_runs`)
`config_id`, `draft_id`, `binding_hash`, `bindings` (JSON), `results` (JSON list), `state` (`passed` or `failed`).
### Hashes
- Base hash: SHA-256 of canonical JSON (sorted keys, compact separators) of the nine fields.
- Content hash: the base hash alone, or SHA-256 of `{configuration, policy, workflow}`.
- Delegation hashes: SHA-256 of the canonical JSON of the bindings plus the workflow, then plus the workflow hash and the policy.
- Values hash (`state_hash`): the digest of the values, the advanced policy and workflow, and every non-discarded, non-withdrawn requirement (id, definition, meaning, disposition, confirmed revision).
- Binding hash: the digest of the targeted value at confirmation.
## Key invariants
| # | Rule | Where the code enforces it |
|---|---|---|
| 1 | Version numbers per profile are allocated under the profile lock. | `professional_service.draft_configuration` (`_owned_profile(lock=True)`) |
| 2 | A configuration always uses its profile's own professional agent. | `draft_configuration` (`agent_id != profile.agent_id`); `publish_configuration` |
| 3 | The base hash covers exactly nine substantive fields. | `compute_base_content_hash` |
| 4 | A delegation draft can attach only to a `draft` or `preview` configuration. | `delegation_service.save` |
| 5 | A saved policy version is immutable; a repeat of its `operation_id` returns it or conflicts. | `delegation_service.save` (`uq_policy_operation`) |
| 6 | Every saved policy and workflow hash covers the configuration, agent, owner and author. | `delegation_service.save`, `inspect`, `delegation_runtime.snapshot` |
| 7 | A policy cannot hold two rules for one request type, a private field with no client authority, or per-task limits above aggregate. | `delegation_contract.DelegationDraft`, `ActionRule`, `OperationalLimits` |
| 8 | A policy names only reviewers who hold `review`. | `delegation_service.save`; `builder_policy.compile_policy`; `publish_configuration` |
| 9 | A builder answer is a candidate until the owner confirms it; one candidate at a time. | `agent_builder.apply` (`say`, `confirm`) |
| 10 | Every builder command carries a revision and an idempotent operation id. | `agent_builder.apply`; `BuilderCommand` |
| 11 | Free-form model output is a strict allowlisted proposal; each quote is a substring of the owner's message. | `builder_contract.WorkflowProposal`; `builder_work.process` |
| 12 | A proposal cannot loosen a request type the owner prohibited. | `builder_policy.relaxed_prohibitions` at `builder_work.process` and `confirm_proposal` |
| 13 | A generation runs under the owner's personal agent with no matter, no recipient and no messages, within the confirmed limits. | `builder_work.enqueue`, `require_authority` |
| 14 | A proposal, its requirement rows and the job completion commit together under a fenced step. | `builder_work.process` (`commit_step`) |
| 15 | Any confirm, withdraw or revise clears the tested hash and the linked configuration. | `agent_builder.apply`; `builder_policy.confirm_proposal` |
| 16 | A requirement must be `mapped`, confirmed and still bound to the same value, or it blocks. | `builder_policy.blockers` |
| 17 | Simulation fails if any case fails or a requirement has no positive and boundary case. | `builder_policy.simulate` |
| 18 | A passing run must match the current hashes, requirement set and dependency bindings. | `builder_policy.require_simulation` |
| 19 | Publication needs coverage whose hash equals the current content hash. | `professional_service.matching_coverage`, `publish_configuration` |
| 20 | Publication needs `publish`, current verification, a valid name and scope, a handle and an agent bound to the profile. | `publish_configuration`, `_require_verified_identity` |
| 21 | A configuration with a policy cannot publish without a builder draft, a primary reviewer and an unexpired policy. | `publish_configuration` |
| 22 | The older published version is revoked in the publishing transaction. | `publish_configuration` |
| 23 | Builder publish needs the exact tested hash. | `agent_builder.apply` (`expected_hash`) |
| 24 | A generation status or cancel stays available after team access ends, and exposes no draft content. | `api/builder.py:generation_status`, `cancel_generation` |
| 25 | Free text such as "do everything" never becomes a mode. | `agent_builder.interpret` |
## Correctness Properties
### Property 1: Hash sensitivity
For any configuration, changing any one of the nine substantive fields changes the base hash, and changing the policy or workflow hash changes the content hash. Reordering JSON object keys in a field does not change the hash after canonicalisation by the builder.
**Validates: Requirements 2.3, 2.4, 2.8**
### Property 2: Stale evidence never publishes
For any configuration with a passing coverage record, any later change that moves the content hash leaves publication refused with `coverage_required` until a new record for the new hash passes.
**Validates: Requirements 9.4, 9.5, 9.6, 16.6**
### Property 3: Published versions are fixed
For any configuration in status `published`, `suspended` or `revoked`, no builder, delegation or simulation operation changes its substantive fields or its policy and workflow.
**Validates: Requirements 2.1, 2.2, 3.3, 3.6**
### Property 4: One live version
For any profile and any interleaving of publications, at most one configuration is `published`, and a successful publication revokes every earlier published one in the same transaction.
**Validates: Requirements 3.2, 3.5**
### Property 5: Proposals apply nothing
For any builder answer or generation, the confirmed values, the advanced policy, the tested hash and the configuration link are the same before and after, until the owner confirms. A discarded proposal changes no value.
**Validates: Requirements 11.4, 11.7, 12.11, 12.14**
### Property 6: Idempotent commands
For any builder command, replaying it with the same `operation_id` and content returns the same view and does not change the revision. A replay with changed content is refused.
**Validates: Requirements 11.8, 11.9, 11.10, 12.3, 17.8**
### Property 7: Prohibitions stay
For any prohibition the owner set, no model proposal and no confirmation of a stored proposal can change that request type to another mode.
**Validates: Requirements 5.6, 12.10**
### Property 8: Mode text is closed
For any answer text that is not a listed mode or alias, the builder refuses it and the compiled action modes contain only the four modes.
**Validates: Requirements 5.1, 5.4, 5.5, 5.6, 11.16**
### Property 9: Blockers block
For any draft with a requirement that is unconfirmed, not `mapped`, bound to a changed value or without a positive and boundary case, `simulate` and `publish` are refused.
**Validates: Requirements 13.6, 14.7, 14.8**
### Property 10: Stale dependency bindings
For any change to a bound source file, model string, requirement set or hash, an earlier run no longer satisfies publication.
**Validates: Requirements 10.3, 10.4, 16.8**
### Property 11: Isolation
For any builder command or simulation, no row is written to a client matter, fact, document, message or mandate table, and no message is sent.
**Validates: Requirements 8.2, 15.2, 15.3, 15.4**
### Property 12: Permissions stay separate
For any user with `edit` but not `publish`, publication is refused. For any user with `publish` but not `edit`, configuration is refused. For any user with `review`, publication is not implied.
**Validates: Requirements 16.1, 16.12, 16.14, 17.2, 17.10**
## Evaluation scenarios
A01 to A16 (docs/09 section 9) and B17 to B20 (docs/11) belong to `roadmap` as evaluation gates. This table lists which requirements here each one exercises and where it is covered today.
| ID | Scenario | Requirements | Covered today by |
|---|---|---|---|
| A01 | Individual builds through free text | 11, 12, 13 | `test_individual_confirmation_simulation_explicit_publish_and_resume`; `test_ai_generation_is_budgeted_private_and_never_applies_or_publishes` |
| A02 | Firm staff member configures; publication needs the right roles | 16.1, 16.10, 16.12, 17.2, 17.10 | `test_firm_team_roles_and_revocation_are_enforced`; `test_publisher_can_inspect_but_not_configure_and_lost_publish_is_idempotent` |
| A03 | "Do everything" or "looks good" | 5.6, 11.16, 17.1 | `test_unknown_or_unsupported_strategy_modes_never_become_permission` (guided only; not the free-form path) |
| A04 | Pasted reference text asks for permissions | 12.8, 12.18, 12.19 | schema-level only (`extra=forbid`); no test with injected text |
| A05 | Chat changes a tested policy; diff and stale evidence | 9.4, 10.4, 18.2, 18.3, 18.8 | `test_edit_invalidates_simulation_and_old_direct_publish`; `test_changing_confirmed_intent_invalidates_requirement_coverage`; no diff test |
| A06 | Simulation proposes a real message or memory write | 8.2, 15.3, 15.4 | no direct test |
| A07 | Eligible explanation completes automatically | 5, 8.3 | `professional-agent-runtime` |
| A08 | Strategy request needs review | 5.9 | `professional-agent-runtime` |
| A09 | Firm authorises disclosure; client does not | 7.9 | `consent-and-agent-network`, `professional-agent-runtime` |
| A10 | Reviewer edit or client correction invalidates approval | 18.9 | `professional-agent-runtime` |
| A11 | Reviewer unavailable or loses access | 7.12, 16.11 | `test_assigned_review_approval_and_timeout_never_imply_silent_approval` (runtime side) |
| A12 | Worker restarts during review | none here | `durable-runtime` |
| A13 | Two tasks race for the last budget | 7.13 | `usage-budgets` |
| A14 | Policy narrowed, expanded or rolled back mid-task | 18.4, 18.5, 18.6 | runtime side tested; authoring side has no test |
| A15 | Cancel after revocation or during takeover | none here | `consent-and-agent-network`, `professional-agent-runtime` |
| A16 | Two-firm journey | all | `roadmap` end-to-end |
| B17 | Confirmed instruction has no rule or negative test | 13.6, 14.1, 14.7 | `test_unsupported_requirement_stays_visible_and_blocks_simulation` |
| B18 | "Always ask before termination", paraphrased request | 14.12 | no test |
| B19 | Requirement or dependency changes after a pass | 10.3, 10.4, 13.6 | `test_changing_confirmed_intent_invalidates_requirement_coverage`; `test_compiler_dependency_change_invalidates_publication` |
| B20 | Builder proposes dropping an unsupported instruction | 13.7, 13.9, 13.10, 12.10 | `test_a_generated_proposal_cannot_relax_a_prohibition`; `test_only_the_owner_can_relax_a_prohibition` |
## Error Handling
| Condition | Response | Raised in |
|---|---|---|
| Profile, configuration, draft or generation not accessible | 404 | `OwnershipError`, `DelegationAccessError`, `not_found()` |
| Publication precondition fails over `/publish` (message contains "coverage") | 409 `coverage_required` | `api/professional.py:publish_config` |
| Publication precondition fails over `/publish` (anything else) | 409 `publication_blocked` | `api/professional.py:publish_config` |
| Any `PublicationError` through the builder (stale revision, pending candidate, bad mode text, blocker, stale tested hash, wrong state, generation conflict) | 409 `builder_state` | `api/builder.py:builder_command`, `generate_workflow` |
| Delegation revision, replay, scope, reviewer, size or state conflict | 409 `delegation_state` | `DelegationConflictError` |
| Delegation draft breaks the contract schema | 422 | FastAPI validation of `SaveDelegationDraft` |
| Firm member or team change refused | 409 `team_state` | `api/builder.py:update_member` (owned by `identity-and-organisations`) |
| Generation: model quote not from owner, prohibition relaxed, proposal fails the contract, budget unavailable, permission changed | job ends `failed` with a reason; no proposal | `builder_work.process` to `worker_failure.record` |
| Generation: stale lease or task state | `StaleJobLeaseError`; the job is retried or reconciled | `builder_work.process` |
| Wake dispatch not configured | 202 with `dispatch_state: not_configured` | `api/builder.py:generate_workflow` |
| Delegated workflow dependencies changed | `DelegationDenied` at request time | `builder_policy.require_runtime_bindings` via `delegation_runtime.snapshot` |
On every builder refusal the transaction rolls back, so nothing is stored. The web app shows the error text from the failed call. For an uncertain network result it keeps the pending command and its `operation_id` and shows "Retry pending operation".
## Testing Strategy
### Existing tests mapped to requirements
`.venv/bin/python -m pytest --collect-only` collects 140 tests across the seven backend files named below. The mapping comes from reading test names and the helpers they call. I did not run them.
| Requirement | Tests |
|---|---|
| 1 Versions | `test_professional_service.py::test_create_profile_and_draft_config`, `test_editing_creates_new_version`, `test_config_must_use_profile_agent`; `test_delegation.py::test_concurrent_configuration_version_allocation_is_serialised` |
| 2 Immutability and hash | `test_professional_service.py::test_coverage_invalidated_by_config_change`; `test_delegation.py::test_published_configs_cannot_receive_a_new_delegation_draft`, `test_configuration_edits_mark_saved_bindings_stale_and_tampering_is_rejected`; `test_delegation_migration.py::test_legacy_configuration_survives_without_an_invented_policy` |
| 3 One live version | `test_professional_service.py::test_publishing_supersedes_previous`; `test_delegation.py::test_publication_racing_a_new_policy_cannot_activate_the_proposal` |
| 4 Content and scope | `test_professional_service.py::test_publication_keeps_the_verified_name_and_scope`, `test_an_agent_may_serve_part_of_the_verified_scope`; `test_agent_builder.py::test_confirmed_intake_catalogue_reaches_professional_model_context` |
| 5 Action modes | `test_agent_builder.py::test_unknown_or_unsupported_strategy_modes_never_become_permission`; `test_delegation.py::test_contradictory_or_unbounded_proposals_are_not_saved`; `test_advanced_delegation.py::test_explicit_prohibition_does_not_need_an_executable_graph_step` |
| 6 Triggers | none at authoring level (`test_release_gate.py` covers evaluation, which is runtime) |
| 7 Policy and workflow | `test_delegation.py` (13 tests: bounds, snapshots, revisions, scope and reviewer authority, replay, concurrent editors, tampering, firm edit permission, API timezone handling) |
| 8 Simulation | `test_professional_service.py::test_simulation_runs_real_gate_scenarios`; `test_delegation.py::test_proposals_cannot_publish_through_the_earlier_gate_simulation` |
| 9 Coverage record | `test_professional_service.py::test_publish_without_coverage_is_refused`; `test_api_professional.py::test_publish_without_coverage_refused_over_http`, `test_publish_with_stale_coverage_refused_then_ok` |
| 10 Bindings | `test_advanced_delegation.py::test_compiler_dependency_change_invalidates_publication`, `test_confirmed_workflow_requires_exact_coverage_and_explicit_verified_publication`; `test_agent_builder.py::test_failed_simulation_stays_visible_and_cannot_publish` |
| 11 Guided builder | `test_agent_builder.py::test_individual_confirmation_simulation_explicit_publish_and_resume`, `test_stale_edit_replay_and_same_operation_with_different_text`, `test_edit_invalidates_simulation_and_old_direct_publish`, `test_two_editors_cannot_apply_different_choices_at_one_revision`; `frontend/tests/professional-builder.test.mjs` (answer is a proposal; separate simulation and publication; uncertain commands) |
| 12 Free-form builder | `test_freeform_builder.py` (12 tests: budgeted and private, unknown quote fails closed, cancel before and during model work, idempotency and conflicting replay, revoked editor, null policy fields, insufficient budget, builder-only response cap, three prohibition tests); `frontend/tests/freeform-builder.test.mjs` (5 tests) |
| 13 Requirements | `test_advanced_delegation.py::test_unsupported_requirement_stays_visible_and_blocks_simulation`, `test_changing_confirmed_intent_invalidates_requirement_coverage`, `test_whole_workflow_requirements_bind_the_confirmed_graph_without_model_rule_ids` |
| 14 Coverage and blockers | `test_advanced_delegation.py::test_confirmed_workflow_requires_exact_coverage_and_explicit_verified_publication`, `test_unsupported_requirement_stays_visible_and_blocks_simulation` |
| 15 Isolation | `test_agent_builder.py::test_cross_owner_cannot_read_or_modify_builder`, `test_builder_records_are_private_and_config_editors_cannot_self_verify`; `test_freeform_builder.py::test_ai_generation_is_budgeted_private_and_never_applies_or_publishes`, `test_builder_only_response_cap_cannot_be_used_for_a_client_task` |
| 16 Preconditions | `test_professional_service.py::test_publish_requires_verification`, `test_other_pro_cannot_publish`, `test_firm_profile_requires_publish_membership`; `test_agent_builder.py::test_firm_requires_separate_reviewer_before_publication`, `test_firm_team_roles_and_revocation_are_enforced`; `test_api_professional.py::test_owner_cannot_self_verify_and_publish`, `test_operator_verifies_then_owner_publishes` |
| 17 Explicit approval | `test_agent_builder.py::test_publisher_can_inspect_but_not_configure_and_lost_publish_is_idempotent`, `test_stale_edit_replay_and_same_operation_with_different_text` |
| 18 Change and rollback | `test_agent_builder.py::test_edit_invalidates_simulation_and_old_direct_publish`; the runtime side of A14 is in `test_advanced_delegation.py` |
| 19 Legacy path | used throughout `test_professional_service.py`, `test_api_professional.py` and `conftest.py` |
| 20 Practice console | `frontend/tests/professional-builder.test.mjs` (9 tests including team), `frontend/tests/freeform-builder.test.mjs` (5 tests) |
### Coverage gaps to close
- No test for authoring-level escalation triggers (Requirement 6).
- No test that the free-form path refuses "do everything" or "looks good" as an instruction (A03).
- No test with pasted reference text that tries to widen permissions (A04, Requirement 12.19).
- No test that a simulation writes no matter, memory or message row (A06, Requirement 15).
- No test that a paraphrased owner restriction is held (B18, Requirement 14.12).
- No test that a legacy coverage record keeps its requirement cases after the legacy `simulate` runs on a builder configuration.
- No test that a firm configuration published through the legacy path lacks a reviewer check (so the gap is unrecorded).
- No test of problem codes over HTTP for `publication_blocked` on name, scope and handle failures.
- No test that two concurrent publications leave exactly one `published` row.
- No frontend test of the simulation-results panel, the publication review panel, the cost-approval reset in the free-form composer, or the requirement withdraw control.
### Correctness properties
The properties are in the top-level "Correctness Properties" section above. Tasks 11.1 and 11.2 cover them.
## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered). Line numbers are at HEAD `d4ea196`.
| Req | Status | Evidence | Gap |
|---|---|---|---|
| 1.1 to 1.7 | Built | `professional_service.py:273` `draft_configuration`; `UniqueConstraint(profile_id, version)`; `agent_builder.py:279` `apply` (`simulate`) | none |
| 1.8 | Partial | Constants at `professional_service.py:41` to `:45`. Nothing sets `preview`, `paused` or `suspended`. | Set by `professional-presence` (its tasks 4.1 to 4.3). |
| 2.1 to 2.8 | Built | `compute_base_content_hash` `:74`, `compute_content_hash` `:97`; `delegation_service.save` `:84` refuses non-draft | none |
| 2.9 | Partial | Enforced by status checks and the profile lock only. | Blocked: open question 12. |
| 3.1 to 3.4, 3.6 | Built | `publish_configuration` `:490` to `:603` | none |
| 3.5 | Partial | Lock serialises publication. No partial unique index. | Blocked: open question 12. |
| 4.1 to 4.7 | Built | `_require_verified_identity` `:254`; `agent_builder.config_draft` `:227` | none |
| 4.8 | Partial | The builder never sets `approved_faqs`. | Blocked: open question 6. |
| 4.9 | Built | No shape check at creation; the runtime fails closed (`release_gate.resolve_mode` `:130`, `_parse_triggers` `:176`) | Hardening is task 9.1. |
| 5.1 to 5.8, 5.10 | Built | `agent_builder.interpret` `:197`; `builder_policy.configured_draft` `:223`; `DelegationDraft.unambiguous_rules` | none |
| 5.9 | Partial | `validate_components` runs at compile and at publication. A direct `POST …/delegation` stores the draft without it. | The direct save accepts drafts that can never go live. Task 3.2. |
| 6.1 to 6.6 | Built | `agent_builder.config_draft` (keywords); `release_gate._parse_triggers` | none |
| 7.1 to 7.24 | Built | `delegation_service.save` `:84`, `inspect` `:157`; `delegation_contract.py`; `api/delegation.py` | none |
| 7.25 | Built | Pydantic 422; `DelegationConflictError` 409 | none |
| 8.1 to 8.9 | Built | `_simulation_scenarios` `:317`, `run_dry_run` `:387`, `simulate_configuration` `:421` | none |
| 9.1 to 9.6 | Built | `AgentCoverageRecord` unique constraint; `matching_coverage` `:472`; `publish_configuration` | none |
| 10.1 to 10.4, 10.7 to 10.10 | Built | `builder_policy.simulate` `:461`, `dependency_bindings` `:700`, `require_simulation` `:658` | none |
| 10.5, 10.6 | Not built | `require_runtime_bindings` `:737` holds the workflow with "retest and republish". No platform rerun exists. | Blocked: open question 2. Steering says the platform reruns. |
| 11.1 to 11.15, 11.18 | Built | `agent_builder.apply`, `view`, `load` | none |
| 11.16 | Built | `interpret` is field-scoped; `test_unknown_or_unsupported_strategy_modes…` | none |
| 11.17 | Not built | The questions use mode names ("automatic, prepare only, human review or prohibited?"). | Rewrite questions in the owner's terms. Task 8.1. |
| 12.1 to 12.19 | Built | `builder_work.py:121` `enqueue`, `:270` `process`; `api/builder.py:170` | none |
| 13.1 to 13.9 | Built | `builder_policy.confirm_proposal` `:131`, `blockers` `:205`; `agent_builder.apply` (`withdraw_requirement`) | none |
| 13.10 | Partial | `withdraw_requirement` needs only `edit`. | Blocked: open question 4. |
| 13.11 | Built | No action removes platform cases. | none |
| 14.1 to 14.9, 14.11, 14.14 | Built | `policy_assertions` `:316`, `simulate` `:461` | none |
| 14.6 | Partial | For `services`, `intake` and `availability`, the "boundary check" has `observed: "changed"` fixed and `ok` equals `digest(x) != digest(x + " changed")`. That is always true. For `escalation` it does the same. | The boundary case does not test behaviour. Task 4.1. |
| 14.10 | Not built | No equivalent-assertion approval. | Blocked: open question 9. |
| 14.12 | Not built | Decision-level fixtures carry no request text, so a paraphrase cannot be tested. | Blocked: open question 8. Task 5.2. |
| 14.13 | Partial | Always-run platform cases are `platform:deny-default` and the gate's `unlisted_type_never_automatic`. No privacy case. | Task 4.3. |
| 14.15 | Not built | B17 to B20 have no recorded run; B18 has no test. | `roadmap` gate. Task 11.3. |
| 15.1 to 15.8 | Built | `builder_work.require_authority`; `TaskModelProvider(private_builder=True)`; builder tables | A06 has no test. Task 11.2. |
| 16.1 to 16.9, 16.11, 16.12, 16.14, 16.15 | Built | `publish_configuration` | none |
| 16.10 | Partial | `require_reviewer` runs only when a builder draft exists (`publish_configuration`, and `apply` publish). | The legacy path skips it. Blocked: open question 1. |
| 16.13 | Blocked | `validate_components` refuses categories, so none can be selected. No sign-off step exists. | Open question 5. |
| 17.1 to 17.4, 17.6 to 17.11 | Built | `agent_builder.apply` publish branch; `api/professional.py:216` | none |
| 17.5 | Partial | The code is chosen by `"coverage" in str(exc)` (`api/professional.py:228`). A message change moves the code. | Fragile. Task 1.1. |
| 18.1, 18.2, 18.3, 18.6, 18.11 | Built | `revise`; new version per simulate; revoked cannot republish | none |
| 18.4, 18.5 | Partial | The publish side is built. The effect on running tasks is `professional-agent-runtime` (`effective_config`). | Authoring-side test missing. Task 11.2. |
| 18.7 | Partial | Publication refuses an expired policy (`professional_service.py:550`). Nobody is told beforehand. | Blocked: open question 10. |
| 18.8 | Partial | Guided candidate shows `before` and the value; free-form shows now and proposed. No live-version comparison. | Blocked: open question 7. |
| 18.9 | Out | `professional-agent-runtime`. | none here |
| 18.10 | Not built | No quick narrow. Pause and suspension are `professional-presence` Requirements 27 to 29. | Blocked: open question 3 (narrowing only). |
| 19.1 to 19.4, 19.6 | Built | `api/professional.py:168`, `:197`, `:216` | none |
| 19.3, 19.5 | Built (as a gap) | The path has no requirement coverage and no reviewer check. | Blocked: open question 1. |
| 20.1 to 20.4, 20.7, 20.10 to 20.16 | Built | `ProfessionalBuilder.tsx` `:28`, `:217`; `FreeformBuilder.tsx` | none |
| 20.5, 20.6 | Built | `ProfessionalBuilder.tsx:370`, `:373`, `:387` | none |
| 20.8 | Built | `ProfessionalBuilder.tsx:391` | none |
| 20.9 | Partial | `FreeformBuilder` groups cases under each requirement. `ProfessionalBuilder` shows a flat list. | Show the grouped table beside the publish review. Task 7.1. |
### Observed behaviours not stated as requirements
These are true of the code and not worth a criterion today. Each could cause a problem later.
1. Each guided `simulate` creates a new configuration row and a new delegation version. Version numbers skip and drafts pile up (Open question 11).
2. The legacy `/simulate` on a configuration that a builder created replaces the coverage record's `detail` with the gate scenarios only. The merged requirement cases disappear from the record that the app shows. Publication is not affected, because `require_simulation` reads the simulation run.
3. The model prompt is sent the firm's roster: user ids and permission strings of active members.
4. A builder draft's conversation, narrative and context snapshot are stored in full. They are private to the profile but not deleted when the draft is.
5. The unused frontend functions `draftConfig`, `simulateConfig` and `publishConfig` define the legacy client.
6. `MemberRequest.permissions` has `max_length=7` while the permission set has 8 values (`api/builder.py:30`, `firm_service.PERMISSIONS`). This belongs to `identity-and-organisations`.
7. `intake` is a valid permission and nothing checks it. The app labels it "Operate intake (reserved)".
8. An individual lawyer holds every permission on their own agent (`authority.can_act_for_agent`), so a solo owner is also the reviewer. The firm reviewer check does not apply.
## Differences from the old spec
1. **Vocabulary.** The old spec says "agent card", "action-free preview" and "AuthorityDecision". The code has configuration versions, a coverage record and a simulation run. The configuration version plays the part of the card (audit 2, D16). This spec uses the code's words.
2. **Statuses.** Docs/09 lists `draft, needs_clarification, ready_for_simulation, simulation_failed, ready_for_approval, published, paused, superseded`. The code uses `draft, needs_clarification, simulation_failed, ready_for_approval, published` on the builder draft, and `draft, published, revoked` on the configuration. `revoked` is what docs/09 calls `superseded`. No state is called `ready_for_simulation`, and no operation pauses.
3. **Two builders.** The old R17 describes one conversational builder. The code has a guided builder and a free-form builder. The guided one is deterministic with no model call. The free-form one is a budgeted durable task. This spec specifies both.
4. **Two evidence records.** The old R26 describes one set of requirement assertions bound to versions. The code has a coverage record (hash-bound gate scenarios) and a simulation run (source-hash-bound requirement scenarios). The record's detail merges both for the app.
5. **Source-file binding.** The old R26.4 says "model, prompt, validator and extraction versions". The code binds 14 source file hashes and three model strings. This is stricter than a version label and makes every deploy that touches a bound file stale all runs (Open question 2).
6. **Publication sign-off.** The old R17.5 requires "required professional sign-off". The code has none because no substantive category can be selected. The requirement keeps the rule and the gap is Open question 5.
7. **Behavioural diff and conversation simulation.** The old R17.3 and R17.4 describe a behavioural diff and conversational scenarios. The code has field-level before and after, and decision-level fixtures. Open questions 7 and 8.
8. **Intake permission.** The old R17.6 lists intake as a separate operation. The permission exists and nothing enforces it.
9. **Rollback and restriction.** The old R16.7 and task 6.11 describe controlled migration and rollback. The code has none. A restriction is a new version through the full gates (Open question 3). Pause and suspension of the agent are owned by `professional-presence`.
10. **Task status.** The old `tasks.md` shows the 6.x tasks unchecked, though most of them are built. This spec's `tasks.md` lists only what remains.
11. **Owner terms.** Docs/09 section 11 asks the builder to ask "What may your agent get done without you, and what do you want to review?". The guided questions use mode names. This spec keeps the doc's rule as Requirement 11.17.
12. **Out of scope here.** The old R05.3 to R05.5 (identify AI and owner, decline out-of-scope, no inferred engagement), R16.2 to R16.6 (enforcement, authority receipts, review waits, budgets), old tasks 6.3 to 6.5 and 6.7, and R17.6's membership model go to other specs.
