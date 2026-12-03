"""Allowlisted model proposals; generated text never grants execution authority."""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.services.delegation_contract import (
    ActionRule,
    OperationalLimits,
    ReviewRouting,
    VersionReference,
    WorkflowDraft,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PolicyPatch(StrictModel):
    effective_at: AwareDatetime | None = None
    expires_at: AwareDatetime | None = None
    review_at: AwareDatetime | None = None
    rules: list[ActionRule] | None = Field(default=None, max_length=20)
    review: ReviewRouting | None = None
    limits: OperationalLimits | None = None
    followup_template: Literal["request_open_v1"] | None = None
    retention_policy_reference: str | None = Field(default=None, max_length=128)
    response_categories: list[VersionReference] | None = Field(default=None, max_length=20)
    playbooks: list[VersionReference] | None = Field(default=None, max_length=20)
    source_collections: list[VersionReference] | None = Field(default=None, max_length=20)


class ConfigPatch(StrictModel):
    purpose: str | None = Field(default=None, max_length=2000)
    services: str | None = Field(default=None, max_length=4000)
    intake: str | None = Field(default=None, max_length=4000)
    availability: str | None = Field(default=None, max_length=2000)
    service_mode: Literal["automatic", "prepare_only", "human_required", "prohibited"] | None = None
    review_mode: Literal["prepare_only", "human_required", "prohibited"] | None = None
    escalation: str | None = Field(default=None, max_length=2000)

    @field_validator("service_mode", "review_mode")
    @classmethod
    def _drafted_means_reviewed(cls, value: str | None) -> str | None:
        # "prepare_only" merged into human review: a proposal that still names
        # it is stored as the review it now means.
        return "human_required" if value == "prepare_only" else value


class RequirementProposal(StrictModel):
    meaning: str = Field(min_length=1, max_length=1000)
    source_quote: str = Field(min_length=1, max_length=2000)
    target: Literal[
        "purpose",
        "services",
        "intake",
        "availability",
        "service_mode",
        "review_mode",
        "escalation",
        "rules",
        "review",
        "limits",
        "lifecycle",
        "workflow",
        "unsupported",
    ]
    rule_ids: list[str] = Field(default_factory=list, max_length=20)
    unsupported_reason: str | None = Field(default=None, max_length=1000)


class WorkflowProposal(StrictModel):
    message: str = Field(min_length=1, max_length=2000)
    config: ConfigPatch
    policy: PolicyPatch
    workflow: WorkflowDraft | None = None
    requirements: list[RequirementProposal] = Field(min_length=1, max_length=20)
    clarification: str | None = Field(default=None, max_length=1000)
