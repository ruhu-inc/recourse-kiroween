"""Professional profiles, verification and immutable agent configuration.

Implements R04, R05, R16 data contracts (docs/01 FR06/FR08/FR09, docs/04).
Configuration is versioned and immutable once published: edits create a new
version. Publication requires an authorised professional and valid verification.
A delegation policy defines action modes per capability.
"""
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, RevisionMixin, TimestampMixin


class LawyerProfile(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Public professional identity (R04)."""

    __tablename__ = "lawyer_profiles"

    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    organisation_id: Mapped[str | None] = mapped_column(
        ForeignKey("organisations.id"), nullable=True
    )
    # The professional agent identity this profile publishes (lawyer or firm).
    # Provisioned with the profile; never a personal agent.
    agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), unique=True, nullable=False
    )
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Comma-separated controlled lists.
    jurisdictions: Mapped[str] = mapped_column(Text, default="", nullable=False)
    practice_areas: Mapped[str] = mapped_column(Text, default="", nullable=False)
    languages: Mapped[str] = mapped_column(Text, default="en", nullable=False)
    # draft | published | paused | suspended
    publication_state: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    # Previous publication_state before an operator suspension; restored on lift.
    state_before_suspension: Mapped[str | None] = mapped_column(String(32), nullable=True)
    paused_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resumed_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    resumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    suspended_by_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    suspension_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    suspension_lifted_by_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    suspension_lifted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    suspension_lift_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # When the agent's public handle last changed; renames are at most once
    # every 30 days (docs/14 section 6). Null until the first rename.
    handle_renamed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)


HANDLE_STATES = ("pending", "active", "previous", "released", "reserved")
# States whose skeleton nobody else may take.
HANDLE_HOLDING_STATES = ("pending", "active", "previous", "reserved")


class AgentHandle(Base, TimestampMixin, RevisionMixin):
    """A professional agent's handle and its history (docs/14).

    A row is never re-pointed to a different profile, except a `released` row,
    which is the only kind that can be claimed again. `previous` rows keep
    resolving to the agent forever, so a handle that has represented a
    published agent never names anyone else.
    """

    __tablename__ = "agent_handles"
    __table_args__ = (
        CheckConstraint(
            "handle ~ '^[a-z](?:[a-z0-9]|-(?=[a-z0-9])){2,29}$'", name="ck_agent_handles_format"),
        CheckConstraint(
            "state IN ('pending', 'active', 'previous', 'released', 'reserved')",
            name="ck_agent_handles_state"),
        # A row names exactly one of a profile (an agent's handle), an
        # organisation (a firm handle) or an account (a person's own private
        # handle, D54); reserved rows name none.
        CheckConstraint(
            "state = 'reserved' OR ((profile_id IS NOT NULL)::int"
            " + (organisation_id IS NOT NULL)::int + (account_user_id IS NOT NULL)::int) = 1",
            name="ck_agent_handles_owner"),
        # A person's handle is never pending: it is active, or previous.
        CheckConstraint(
            "account_user_id IS NULL OR state IN ('active', 'previous')",
            name="ck_agent_handles_account_state"),
        Index("uq_agent_handles_skeleton", "skeleton", unique=True,
              postgresql_where=text("state IN ('pending', 'active', 'previous', 'reserved')")),
        Index("uq_agent_handles_active_profile", "profile_id", unique=True,
              postgresql_where=text("state = 'active'")),
        Index("uq_agent_handles_pending_profile", "profile_id", unique=True,
              postgresql_where=text("state = 'pending'")),
        Index("uq_agent_handles_active_organisation", "organisation_id", unique=True,
              postgresql_where=text("state = 'active'")),
        Index("uq_agent_handles_pending_organisation", "organisation_id", unique=True,
              postgresql_where=text("state = 'pending'")),
        Index("uq_agent_handles_active_account", "account_user_id", unique=True,
              postgresql_where=text("state = 'active'")),
    )

    handle: Mapped[str] = mapped_column(String(30), primary_key=True)
    skeleton: Mapped[str] = mapped_column(String(30), nullable=False)
    profile_id: Mapped[str | None] = mapped_column(
        ForeignKey("lawyer_profiles.id"), index=True, nullable=True)
    # Set only for a firm handle, which names the firm itself (phase 2).
    organisation_id: Mapped[str | None] = mapped_column(
        ForeignKey("organisations.id"), index=True, nullable=True)
    # Set only for a person's own handle (D54), which is private: it never
    # resolves for anyone and names no agent or firm.
    account_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), index=True, nullable=True)
    owner_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


FIRM_DOMAIN_STATES = ("pending", "verified", "lapsed", "removed")


class FirmDomain(Base, IdMixin, TimestampMixin, RevisionMixin):
    """A domain a firm has claimed, and whether its DNS shows the firm controls
    it (professional-presence Requirement 37). Only `verified` rows are shown,
    and a domain is verified for at most one firm at a time."""

    __tablename__ = "firm_domains"
    __table_args__ = (
        CheckConstraint("state IN ('pending', 'verified', 'lapsed', 'removed')",
                        name="ck_firm_domains_state"),
        CheckConstraint("failed_checks >= 0", name="ck_firm_domains_failed_checks"),
        Index("uq_firm_domains_verified_domain", "domain", unique=True,
              postgresql_where=text("state = 'verified'")),
        Index("uq_firm_domains_firm_domain", "organisation_id", "domain", unique=True,
              postgresql_where=text("state <> 'removed'")),
        Index("ix_firm_domains_due", "next_check_at",
              postgresql_where=text("state = 'verified'")),
    )

    organisation_id: Mapped[str] = mapped_column(
        ForeignKey("organisations.id"), index=True, nullable=False)
    domain: Mapped[str] = mapped_column(String(253), nullable=False)
    # Published by the firm as `recourse-domain=<token>`; kept for the row's life.
    token: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failed_checks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # What the last check found, as a code the app turns into words.
    last_result: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)


class Verification(Base, IdMixin, TimestampMixin):
    """Auditable verification record (R04). A profile is 'verified' only while an
    active, unexpired verification exists."""

    __tablename__ = "verifications"

    profile_id: Mapped[str] = mapped_column(ForeignKey("lawyer_profiles.id"), nullable=False)
    check_type: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reviewer: Mapped[str] = mapped_column(String(255), nullable=False)
    # pending | verified | rejected | revoked (expiry is read from expires_at)
    state: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    checked_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    expires_at: Mapped[str | None] = mapped_column(String(32), nullable=True)


class VerificationDecision(Base, IdMixin, TimestampMixin):
    """Append-only history of every operator decision on a verification record."""

    __tablename__ = "verification_decisions"

    verification_id: Mapped[str] = mapped_column(
        ForeignKey("verifications.id"), index=True, nullable=False)
    profile_id: Mapped[str] = mapped_column(ForeignKey("lawyer_profiles.id"), nullable=False)
    prior_state: Mapped[str] = mapped_column(String(32), nullable=False)
    resulting_state: Mapped[str] = mapped_column(String(32), nullable=False)
    decided_by_subject: Mapped[str] = mapped_column(String(255), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    expires_at: Mapped[str | None] = mapped_column(String(32), nullable=True)


class AgentConfiguration(Base, IdMixin, TimestampMixin):
    """Immutable published agent contract (R05, R16).

    One row per version. Editing a live agent creates a NEW version; existing
    conversations keep the version they used. `status` tracks the lifecycle:
    draft | preview | awaiting_verification | published | paused | suspended | revoked.
    A published row is never mutated.
    """

    __tablename__ = "agent_configurations"
    __table_args__ = (
        UniqueConstraint("profile_id", "version", name="uq_profile_config_version"),
    )

    profile_id: Mapped[str] = mapped_column(
        ForeignKey("lawyer_profiles.id"), index=True, nullable=False
    )
    agent_id: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Approved service scope the agent may speak to.
    allowed_jurisdictions: Mapped[str] = mapped_column(Text, default="", nullable=False)
    practice_areas: Mapped[str] = mapped_column(Text, default="", nullable=False)
    approved_services: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # Approved FAQ knowledge (JSON array of {q,a}); intake questions (JSON array).
    approved_faqs: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    intake_questions: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    # Delegation policy: per-capability action mode
    # (automatic | human_required | prohibited). JSON object. Older rows may hold
    # prepare_only, which now reads exactly like human_required.
    action_modes: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    # Structured escalation triggers (JSON array of {type, ...}); evaluated in
    # application code, never interpreted free-text by the model.
    escalation_triggers: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    availability_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # The firm's confirmed fees (JSON array of {amount, currency, label}, at most
    # five; see services/firm_fees.py). A reply may quote these exactly.
    fees: Mapped[str] = mapped_column(Text, default="[]", server_default="[]", nullable=False)
    # Content hash over the substantive fields (docs/09 section 3: policy hash).
    # Binds simulation/coverage evidence to the exact configuration content; a
    # config change produces a new hash and invalidates prior coverage.
    content_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    # The authorised professional who published this exact version (set on publish).
    published_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    # Selected immutable delegation draft, not a live authority grant.
    builder_draft_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_builder_drafts.id", use_alter=True, name="fk_config_builder"),
        nullable=True,
    )
    policy_revision: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    policy_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    workflow_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)


class AgentWorkflowVersion(Base, IdMixin, TimestampMixin):
    __tablename__ = "agent_workflow_versions"
    __table_args__ = (UniqueConstraint("config_id", "version", name="uq_workflow_config_version"),)
    config_id: Mapped[str] = mapped_column(ForeignKey("agent_configurations.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    configuration_base_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    definition: Mapped[str] = mapped_column(Text, nullable=False)


class DelegationPolicyVersion(Base, IdMixin, TimestampMixin):
    """Immutable owner-authored proposal; publication is a separate future decision."""
    __tablename__ = "delegation_policy_versions"
    __table_args__ = (
        UniqueConstraint("config_id", "version", name="uq_policy_config_version"),
        UniqueConstraint("config_id", "operation_id", name="uq_policy_operation"),
    )
    config_id: Mapped[str] = mapped_column(ForeignKey("agent_configurations.id"), nullable=False)
    workflow_version_id: Mapped[str] = mapped_column(
        ForeignKey("agent_workflow_versions.id"), nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    owner_principal_key: Mapped[str] = mapped_column(String(96), nullable=False)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    configuration_base_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    definition: Mapped[str] = mapped_column(Text, nullable=False)
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class AgentCoverageRecord(Base, IdMixin, TimestampMixin):
    """Builder/simulation coverage evidence (R26, docs/11 section 5).

    Produced by a real, action-free dry-run simulation that runs the SAME
    release-gate code as runtime. Bound to the exact configuration content hash:
    any config change produces a new hash, so prior coverage no longer matches
    and publication is refused until re-simulated. Publishing requires a passing
    coverage record for the exact `config_hash` of the version being published.
    """

    __tablename__ = "agent_coverage_records"
    __table_args__ = (
        UniqueConstraint("config_id", "config_hash", name="uq_coverage_config_hash"),
    )

    config_id: Mapped[str] = mapped_column(
        ForeignKey("agent_configurations.id"), index=True, nullable=False
    )
    # The config content hash this evidence attests. Must match the config's
    # current content_hash at publish time.
    config_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # passed | failed
    result: Mapped[str] = mapped_column(String(16), default="failed", nullable=False)
    scenarios_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    scenarios_passed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # JSON: per-scenario expected/observed gate decisions (the coverage matrix).
    detail: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    simulated_by_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
