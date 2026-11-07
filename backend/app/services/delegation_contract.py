"""Structured delegation drafts (document 09 §3), never executable authority.

Owners supply explicit limits and choices. Saving references does not verify
source rights, category activation, requirement confirmation or legal coverage.
"""
from __future__ import annotations

from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StringConstraints,
    model_validator,
)

Identifier = Annotated[str, StringConstraints(
    strip_whitespace=True, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$",
)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Identifiers = Annotated[list[Identifier], Field(max_length=100)]
Mode = Literal["automatic", "prepare_only", "human_required", "prohibited"]
RequestType = Literal[
    "capability_query", "service_query", "research_request", "review_request",
    "clarification_request", "proposal",
]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VersionReference(ContractModel):
    id: Identifier
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class WorkflowStep(ContractModel):
    id: Identifier
    rule_id: Identifier
    next_steps: Annotated[list[Identifier], Field(max_length=10)]
    completion: StrictBool


class WorkflowDraft(ContractModel):
    name: Text
    accepted_goals: Annotated[list[Text], Field(min_length=1, max_length=20)]
    completion_criteria: Annotated[list[Text], Field(min_length=1, max_length=20)]
    entry_step: Identifier
    steps: Annotated[list[WorkflowStep], Field(min_length=1, max_length=50)]

    @model_validator(mode="after")
    def connected_workflow(self) -> WorkflowDraft:
        steps = {step.id: step for step in self.steps}
        if len(steps) != len(self.steps) or self.entry_step not in steps:
            raise ValueError("workflow step identities must be unique and include its entry")
        if not any(step.completion for step in self.steps):
            raise ValueError("workflow needs an explicit completion step")
        for step in self.steps:
            if (len(set(step.next_steps)) != len(step.next_steps)
                    or not set(step.next_steps) <= steps.keys()
                    or (step.completion and step.next_steps)
                    or (not step.completion and not step.next_steps)):
                raise ValueError("workflow transitions must resolve and terminal steps must finish")
        reachable: set[str] = set()
        frontier = [self.entry_step]
        while frontier:
            current = frontier.pop()
            if current not in reachable:
                reachable.add(current)
                frontier.extend(steps[current].next_steps)
        if reachable != steps.keys():
            raise ValueError("workflow contains unreachable steps")
        # A bounded loop may be represented, but every node needs a path out.
        finishes = {step.id for step in self.steps if step.completion}
        while True:
            expanded = finishes | {step.id for step in self.steps
                                   if set(step.next_steps) & finishes}
            if expanded == finishes:
                break
            finishes = expanded
        if finishes != steps.keys():
            raise ValueError("every workflow step needs a path to completion")
        return self


class ActionRule(ContractModel):
    id: Identifier
    action: Identifier
    request_types: Annotated[list[RequestType], Field(min_length=1, max_length=6)]
    mode: Mode
    allowed_tools: Identifiers
    recipient_scope: Literal["current_authorised_participant", "named_agents"]
    recipient_agent_ids: Identifiers
    channels: Annotated[list[Literal["agent_thread", "direct_chat"]], Field(min_length=1)]
    required_fact_keys: Identifiers
    required_checks: Annotated[list[Literal[
        "facts_confirmed", "source_access", "source_freshness", "claim_support",
        "jurisdiction_match", "no_review_trigger", "selected_document_reading",
        "screening_authorised",
    ]], Field(max_length=8)]
    data_classes: Annotated[list[Literal[
        "public_profile", "approved_catalogue", "client_fact", "private_document", "legal_source",
    ]], Field(max_length=5)]
    client_authority_required: StrictBool
    permitted_fact_keys: Identifiers
    excluded_fact_keys: Identifiers

    @model_validator(mode="after")
    def consistent_authority(self) -> ActionRule:
        if len(set(self.request_types)) != len(self.request_types):
            raise ValueError("duplicate request type")
        if bool(self.recipient_agent_ids) != (self.recipient_scope == "named_agents"):
            raise ValueError("named recipients must be explicit and match the recipient scope")
        if set(self.permitted_fact_keys) & set(self.excluded_fact_keys):
            raise ValueError("a fact cannot be both permitted and excluded")
        if not set(self.required_fact_keys) <= set(self.permitted_fact_keys):
            raise ValueError("required facts must fit the permitted field set")
        if ({"client_fact", "private_document"} & set(self.data_classes)
                and not self.client_authority_required):
            raise ValueError("private data requires client authority")
        return self


class ReviewRouting(ContractModel):
    primary_user_id: Identifier | None
    backup_user_id: Identifier | None
    permission: Literal["review"]
    deadline_seconds: StrictInt = Field(ge=60, le=604800)
    timeout_action: Literal["stop_and_report_unresolved"]

    @model_validator(mode="after")
    def distinct_reviewers(self) -> ReviewRouting:
        if self.primary_user_id and self.primary_user_id == self.backup_user_id:
            raise ValueError("backup reviewer must be distinct from the primary reviewer")
        return self


class ResourceLimits(ContractModel):
    messages: StrictInt = Field(ge=0, le=1000000)
    model_calls: StrictInt = Field(ge=0, le=1000000)
    tokens: StrictInt = Field(ge=0, le=1000000000)
    tool_calls: StrictInt = Field(ge=0, le=1000000)
    cost_usd_nanos: StrictInt = Field(ge=0, le=1000000000000)


class QuietHours(ContractModel):
    timezone: str = Field(min_length=1, max_length=64)
    start: str = Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    end: str = Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")

    @model_validator(mode="after")
    def valid_zone(self) -> QuietHours:
        try:
            ZoneInfo(self.timezone)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("quiet hours need a recognised timezone") from exc
        if self.start == self.end:
            raise ValueError("quiet hours need distinct start and end times")
        return self


class OperationalLimits(ContractModel):
    max_active_tasks: StrictInt = Field(ge=0, le=1000)
    per_task: ResourceLimits
    aggregate: ResourceLimits
    aggregate_window: Literal["utc_day"]
    lifetime_seconds: StrictInt = Field(ge=60, le=2592000)
    max_hop_depth: StrictInt = Field(ge=0, le=32)
    max_retries: StrictInt = Field(ge=0, le=5)
    followup_delays_seconds: Annotated[list[Annotated[StrictInt, Field(ge=60, le=2592000)]],
                                     Field(max_length=10)]
    quiet_hours: QuietHours | None
    stop_conditions: Annotated[list[Literal[
        "owner_cancelled", "mandate_revoked", "permission_expired", "budget_exhausted",
        "source_changed", "review_timeout", "recipient_unavailable",
    ]], Field(min_length=4, max_length=7)]

    @model_validator(mode="after")
    def bounded_limits(self) -> OperationalLimits:
        for name in ResourceLimits.model_fields:
            if getattr(self.per_task, name) > getattr(self.aggregate, name):
                raise ValueError("per-task limits cannot exceed the aggregate allowance")
        required = {"owner_cancelled", "mandate_revoked", "permission_expired", "budget_exhausted"}
        if not required <= set(self.stop_conditions):
            raise ValueError("mandatory stop conditions cannot be removed")
        delays = self.followup_delays_seconds
        if delays != sorted(set(delays)) or any(d >= self.lifetime_seconds for d in delays):
            raise ValueError("follow-ups must be distinct, ordered and within the task lifetime")
        return self


class DelegationDraft(ContractModel):
    default_mode: Literal["prohibited"]
    effective_at: AwareDatetime
    expires_at: AwareDatetime
    review_at: AwareDatetime
    jurisdictions: Annotated[list[Identifier], Field(min_length=1, max_length=50)]
    topics: Annotated[list[Identifier], Field(min_length=1, max_length=50)]
    languages: Annotated[list[Identifier], Field(min_length=1, max_length=20)]
    response_categories: Annotated[list[VersionReference], Field(max_length=30)]
    playbooks: Annotated[list[VersionReference], Field(max_length=30)]
    source_collections: Annotated[list[VersionReference], Field(max_length=30)]
    rules: Annotated[list[ActionRule], Field(min_length=1, max_length=40)]
    reuse_scope: Literal["current_matter_only"]
    followup_template: Literal["request_open_v1"] | None = None
    retention_policy_reference: Identifier | None
    review: ReviewRouting
    limits: OperationalLimits
    source_conversation_references: Identifiers
    confirmed_requirement_references: Identifiers

    @model_validator(mode="after")
    def unambiguous_rules(self) -> DelegationDraft:
        if not self.effective_at < self.review_at <= self.expires_at:
            raise ValueError("policy review and expiry must follow its effective time")
        ids = [rule.id for rule in self.rules]
        if len(ids) != len(set(ids)):
            raise ValueError("policy rule IDs must be unique")
        # One request route has one declared rule. More complex overlap needs
        # explicit disambiguation rather than relying on array order.
        request_types = [kind for rule in self.rules for kind in rule.request_types]
        if len(request_types) != len(set(request_types)):
            raise ValueError("overlapping request rules need clarification")
        return self


class SaveDelegationDraft(ContractModel):
    expected_revision: StrictInt = Field(ge=0)
    operation_id: Identifier
    workflow: WorkflowDraft
    policy: DelegationDraft

    @model_validator(mode="after")
    def bound_steps(self) -> SaveDelegationDraft:
        rules = {rule.id for rule in self.policy.rules}
        steps = {step.rule_id for step in self.workflow.steps}
        executable = {rule.id for rule in self.policy.rules if rule.mode != "prohibited"}
        if not executable <= steps <= rules:
            raise ValueError("workflow steps must cover executable rules and reference known rules")
        return self
