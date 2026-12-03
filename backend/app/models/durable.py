"""Durable execution: tasks, the atomic application-step ledger, leases and outbox.
Implements the R12/R22 contracts from docs/08 and docs/11:
- DurableTask holds goal, plan, checkpoint pointer, budget, cancellation and lease.
- ApplicationStepCommit is the authoritative ledger; graph checkpoints are
  reconstructible projections of it, never assumed atomic with app writes.
- A guarded UPDATE ... RETURNING on (state_revision, lease_fencing_token) must
  succeed before any budget/memory/outbox mutation in the same transaction.
- OutboxEvent carries the idempotency key; duplicate delivery is a no-op.
"""
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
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

from app.models.base import Base, IdMixin, TimestampMixin

# Canonical task lifecycle states (docs/08 section 6).
TASK_STATES = (
    "queued", "running", "waiting_for_user", "waiting_for_agent", "waiting_for_lawyer",
    "scheduled", "paused", "succeeded", "failed", "cancelled", "expired",
)


class DurableTask(Base, IdMixin, TimestampMixin):
    __tablename__ = "durable_tasks"
    __table_args__ = (
        Index(
            "uq_root_task_mandate", "mandate_id", unique=True,
            postgresql_where=text("parent_task_id IS NULL AND mandate_id IS NOT NULL"),
        ),
    )
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    matter_id: Mapped[str | None] = mapped_column(ForeignKey("inquiries.id"), nullable=True)
    parent_task_id: Mapped[str | None] = mapped_column(
        ForeignKey("durable_tasks.id"), nullable=True, index=True,
    )
    mandate_id: Mapped[str | None] = mapped_column(ForeignKey("agent_mandates.id"), nullable=True)
    recipient_agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=True,
    )
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(String(32), default="queued", nullable=False)
    # Guards: optimistic concurrency + worker fencing.
    state_revision: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    lease_fencing_token: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    plan_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    checkpoint_id: Mapped[str] = mapped_column(String(64), nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    paused_from_state: Mapped[str | None] = mapped_column(String(32), nullable=True)
    paused_by_task_id: Mapped[str | None] = mapped_column(
        ForeignKey("durable_tasks.id"), nullable=True,
    )
    stop_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    budget_wait_id: Mapped[str | None] = mapped_column(
        ForeignKey("task_budget_waits.id", name="fk_task_budget_wait", use_alter=True),
        nullable=True,
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Budget
    max_messages: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    messages_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_hop_depth: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_tokens: Mapped[int] = mapped_column(BigInteger, default=200000, nullable=False)
    max_model_calls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_used: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    tokens_reserved: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    max_cost_usd_nanos: Mapped[int] = mapped_column(BigInteger, default=1000000000, nullable=False)
    cost_accounted_usd_nanos: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    cost_reserved_usd_nanos: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)


class ModelCall(Base, IdMixin, TimestampMixin):
    """Durable model reservation and usage receipt, independent of output commit.

    Uncertain calls retain their full reservation. Accounting uses the approved
    rate ceiling, not an invoice. Only the assistant draft is cached; prompts,
    raw responses and hidden reasoning are not stored in this receipt.
    """
    __tablename__ = "model_calls"
    __table_args__ = (
        UniqueConstraint("job_id", "lease_token", "call_key", name="uq_model_call"),
        Index("ix_model_calls_unassigned_usage", "created_at",
              postgresql_where=text("allowance_status <> 'bound'")),
        Index("ix_model_calls_unassigned_open", "state",
              postgresql_where=text("allowance_status <> 'bound'")),
    )
    task_id: Mapped[str] = mapped_column(ForeignKey("durable_tasks.id"), index=True, nullable=False)
    job_id: Mapped[str] = mapped_column(ForeignKey("processing_jobs.id"), nullable=False)
    lease_token: Mapped[int] = mapped_column(Integer, nullable=False)
    call_key: Mapped[str] = mapped_column(String(64), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(256), nullable=False)
    location: Mapped[str] = mapped_column(String(64), nullable=False)
    count_source: Mapped[str] = mapped_column(String(64), nullable=False)
    counted_input_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    max_output_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    input_rate_usd_nanos: Mapped[int] = mapped_column(BigInteger, nullable=False)
    output_rate_usd_nanos: Mapped[int] = mapped_column(BigInteger, nullable=False)
    rate_source: Mapped[str] = mapped_column(String(2048), nullable=False)
    rate_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reserved_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reserved_cost_usd_nanos: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # reserved | settled | uncertain | exceeded | reconciled | usage_disputed
    state: Mapped[str] = mapped_column(String(16), default="reserved", nullable=False)
    actual_input_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    actual_output_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    accounted_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    accounted_cost_usd_nanos: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    usage_source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    finish_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    result_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Legacy receipts have no proven aggregate-scope allocation.
    allowance_status: Mapped[str] = mapped_column(String(16), default="unassigned", nullable=False)
    allowance_scope_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


class ModelAdmission(Base, TimestampMixin):
    """Conditional lease/authority guard for a paid admission, not legal release."""
    __tablename__ = "model_admissions"
    call_id: Mapped[str] = mapped_column(ForeignKey("model_calls.id"), primary_key=True)
    snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class ModelAllowance(Base, IdMixin, TimestampMixin):
    """Platform resource quota for one UTC admission day and accountable owner.

    These guardrails may narrow a task's confirmed budget; they never enlarge
    it or stand in for a professional's published delegation policy.
    """
    __tablename__ = "model_allowances"
    __table_args__ = (UniqueConstraint("scope_key", "period_start", name="uq_model_allowance"),)
    scope_key: Mapped[str] = mapped_column(String(96), nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    max_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    max_cost_usd_nanos: Mapped[int] = mapped_column(BigInteger, nullable=False)
    max_model_calls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_used: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    tokens_reserved: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    cost_accounted_usd_nanos: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    cost_reserved_usd_nanos: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)


class ModelCallAllowance(Base):
    """Immutable allocation: settlement uses the original scopes and day."""
    __tablename__ = "model_call_allowances"
    call_id: Mapped[str] = mapped_column(ForeignKey("model_calls.id"), primary_key=True)
    allowance_id: Mapped[str] = mapped_column(
        ForeignKey("model_allowances.id"), primary_key=True, index=True,
    )


class ModelUsageResolution(Base, IdMixin, TimestampMixin):
    """Immutable operator attestation about resource accounting, never release authority."""
    __tablename__ = "model_usage_resolutions"
    __table_args__ = (UniqueConstraint("call_id", name="uq_model_usage_resolution_call"),)
    call_id: Mapped[str] = mapped_column(ForeignKey("model_calls.id"), nullable=False)
    resolved_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    receipt_snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_reference: Mapped[str] = mapped_column(String(256), nullable=False)
    evidence_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    reported_input_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reported_output_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tokens_accounted: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cost_accounted_usd_nanos: Mapped[int] = mapped_column(BigInteger, nullable=False)


class ModelUsageObservation(Base, IdMixin, TimestampMixin):
    """Append-only late-usage metadata; never stores a model answer or prompt."""
    __tablename__ = "model_usage_observations"
    __table_args__ = (
        UniqueConstraint("call_id", "observation_hash", name="uq_model_usage_observation"),
    )
    call_id: Mapped[str] = mapped_column(ForeignKey("model_calls.id"), nullable=False)
    observation_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    input_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    usage_source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tokens_added: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cost_added_usd_nanos: Mapped[int] = mapped_column(BigInteger, nullable=False)


class ModelAllocationReconstruction(Base, IdMixin, TimestampMixin):
    """Evidence-bound historical quota allocation, never a model or release grant."""
    __tablename__ = "model_allocation_reconstructions"
    __table_args__ = (UniqueConstraint("call_id", name="uq_model_allocation_reconstruction"),)
    call_id: Mapped[str] = mapped_column(ForeignKey("model_calls.id"), nullable=False)
    resolved_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    receipt_snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_reference: Mapped[str] = mapped_column(String(256), nullable=False)
    evidence_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    scope_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    scope_snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    tokens_reserved: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cost_reserved_usd_nanos: Mapped[int] = mapped_column(BigInteger, nullable=False)
    tokens_accounted: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cost_accounted_usd_nanos: Mapped[int] = mapped_column(BigInteger, nullable=False)


class ModelAccountingRepair(Base, IdMixin, TimestampMixin):
    """Immutable binding/counter repair with exact before/after metadata."""
    __tablename__ = "model_accounting_repairs"
    __table_args__ = (
        UniqueConstraint("call_id", "client_operation_id", name="uq_model_accounting_repair"),
    )
    call_id: Mapped[str] = mapped_column(ForeignKey("model_calls.id"), index=True, nullable=False)
    client_operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_reference: Mapped[str] = mapped_column(String(256), nullable=False)
    evidence_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    before_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    before_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    result_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    result_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class ModelUsageDisputeDecision(Base, IdMixin, TimestampMixin):
    """Append-only operator follow-up; original usage decisions remain intact."""
    __tablename__ = "model_usage_dispute_decisions"
    __table_args__ = (
        UniqueConstraint("call_id", "client_operation_id", name="uq_usage_dispute_operation"),
        UniqueConstraint("call_id", "revision", name="uq_usage_dispute_revision"),
    )
    call_id: Mapped[str] = mapped_column(ForeignKey("model_calls.id"), index=True, nullable=False)
    resolution_id: Mapped[str] = mapped_column(
        ForeignKey("model_usage_resolutions.id"), nullable=False,
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    client_operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    reported_input_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reported_output_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tokens_covered: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cost_covered_usd_nanos: Mapped[int] = mapped_column(BigInteger, nullable=False)
    evidence_reference: Mapped[str] = mapped_column(String(256), nullable=False)
    evidence_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    before_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    before_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    result_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    result_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class ModelBudgetPolicy(Base, TimestampMixin):
    """Owner-controlled daily model ceiling; never a task or payment grant."""
    __tablename__ = "model_budget_policies"
    __table_args__ = (
        CheckConstraint(
            "(owner_user_id IS NOT NULL AND owner_org_id IS NULL "
            "AND scope_key = 'user:' || owner_user_id) OR "
            "(owner_org_id IS NOT NULL AND owner_user_id IS NULL "
            "AND scope_key = 'organisation:' || owner_org_id)", name="ck_budget_policy_owner",
        ),
        CheckConstraint("revision > 0", name="ck_budget_policy_revision"),
    )
    scope_key: Mapped[str] = mapped_column(String(96), primary_key=True)
    owner_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    owner_org_id: Mapped[str | None] = mapped_column(ForeignKey("organisations.id"), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)


class ModelBudgetPolicyVersion(Base, IdMixin, TimestampMixin):
    """Exact owner instruction, actor and authority at one policy revision."""
    __tablename__ = "model_budget_policy_versions"
    __table_args__ = (
        UniqueConstraint("scope_key", "revision", name="uq_budget_policy_version"),
        UniqueConstraint("scope_key", "client_operation_id", name="uq_budget_policy_operation"),
    )
    scope_key: Mapped[str] = mapped_column(
        ForeignKey("model_budget_policies.scope_key"), nullable=False,
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    client_operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    max_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    max_cost_usd_nanos: Mapped[int] = mapped_column(BigInteger, nullable=False)
    max_model_calls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    authority_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    authority_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    policy_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class ModelCallBudgetPolicy(Base):
    """Immutable effective owner limits used at admission; absent is not approval."""
    __tablename__ = "model_call_budget_policies"
    call_id: Mapped[str] = mapped_column(ForeignKey("model_calls.id"), primary_key=True)
    scope_key: Mapped[str] = mapped_column(String(96), primary_key=True)
    policy_version_id: Mapped[str] = mapped_column(
        ForeignKey("model_budget_policy_versions.id"), nullable=False,
    )
    max_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    max_cost_usd_nanos: Mapped[int] = mapped_column(BigInteger, nullable=False)
    max_model_calls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class ApplicationStepCommit(Base, IdMixin, TimestampMixin):
    """Authoritative ledger of committed application steps.
    Every step writes exactly one row atomically with its guard, budget change
    and outbox intent. Graph checkpoints are projections of these rows.
    """
    __tablename__ = "application_step_commits"
    __table_args__ = (
        UniqueConstraint("task_id", "step_id", name="uq_task_step_id"),
        CheckConstraint("job_id IS NULL OR review_id IS NULL", name="ck_step_origin"),
    )
    task_id: Mapped[str] = mapped_column(ForeignKey("durable_tasks.id"), index=True, nullable=False)
    # Stable step identity; a reused step_id with changed inputs is rejected.
    step_id: Mapped[str] = mapped_column(String(128), nullable=False)
    fencing_token: Mapped[int] = mapped_column(Integer, nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    result_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    state_after: Mapped[str] = mapped_column(String(32), nullable=False)
    job_id: Mapped[str | None] = mapped_column(
        ForeignKey("processing_jobs.id"), nullable=True, index=True,
    )
    review_id: Mapped[str | None] = mapped_column(
        ForeignKey("human_reviews.id"), nullable=True, index=True,
    )
    state_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)
    snapshot_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    authority_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    projection_state: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)


class AuthorityDecision(Base, IdMixin, TimestampMixin):
    """Step-bound decision evidence; an internal receipt is not legal approval."""
    __tablename__ = "authority_decisions"
    __table_args__ = (UniqueConstraint("step_commit_id", name="uq_authority_step"),)
    step_commit_id: Mapped[str] = mapped_column(
        ForeignKey("application_step_commits.id"), nullable=False,
    )
    task_id: Mapped[str] = mapped_column(ForeignKey("durable_tasks.id"), nullable=False)
    actor_agent_id: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_codes: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class TaskProjection(Base, TimestampMixin):
    """Reconstructible progress projection; never grants execution authority."""
    __tablename__ = "task_projections"
    task_id: Mapped[str] = mapped_column(ForeignKey("durable_tasks.id"), primary_key=True)
    step_commit_id: Mapped[str] = mapped_column(
        ForeignKey("application_step_commits.id"), nullable=False,
    )
    state_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)


OUTBOX_STATUSES = (
    "pending", "paused", "dispatching", "reconciliation_required",
    "delivered", "failed", "cancelled",
)


class OutboxEvent(Base, IdMixin, TimestampMixin):
    """Transactional outbox. Delivery is reconciled by idempotency_key.
    status: pending | paused | dispatching | reconciliation_required |
    delivered | failed | cancelled. Uncertain provider delivery requires
    reconciliation, never a blind resend (R22).
    """
    __tablename__ = "outbox_events"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_outbox_idem"),
        CheckConstraint(
            "status IN ('pending', 'paused', 'dispatching', "
            "'reconciliation_required', 'delivered', 'failed', 'cancelled')",
            name="ck_outbox_status",
        ),
        Index("ix_outbox_events_status", "status"),
        Index(
            "uq_outbox_dispatch_identity", "dispatch_identity", unique=True,
            postgresql_where=text("dispatch_identity IS NOT NULL"),
        ),
    )
    task_id: Mapped[str] = mapped_column(ForeignKey("durable_tasks.id"), index=True, nullable=True)
    step_commit_id: Mapped[str | None] = mapped_column(
        ForeignKey("application_step_commits.id"), nullable=True,
    )
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Fenced dispatch claim, immutable action identity, receipt and wake state (R22.4).
    lease_token: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False,
    )
    revision: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False,
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    action_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    dispatch_identity: Mapped[str | None] = mapped_column(String(128), nullable=True)
    receipt: Mapped[str | None] = mapped_column(Text, nullable=True)
    receipt_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    reconciliation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    dispatch_seq: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False,
    )
    dispatch_attempts: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False,
    )
    dispatched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    dispatch_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class ProcessingJob(Base, IdMixin, TimestampMixin):
    """Durable unit of work: one inbound peer or private conversation request.
    Created in the same transaction that stores the request, so a crash after
    delivery never loses the work. Exactly one job per origin (unique). Workers
    claim with a monotonically increasing lease_token; outputs are committed
    together with a guarded completion on that token, so a replaced (stale)
    worker can never commit.
    state: queued | running | paused | cancelled | done | failed
    """
    __tablename__ = "processing_jobs"
    __table_args__ = (
        UniqueConstraint("message_id", name="uq_job_message"),
        UniqueConstraint("conversation_request_id", name="uq_job_conversation"),
        UniqueConstraint("builder_generation_id", name="uq_job_builder"),
        UniqueConstraint("delegation_followup_id", name="uq_job_delegation_followup"),
        CheckConstraint(
            "(kind = 'inbound_request' AND message_id IS NOT NULL "
            "AND conversation_request_id IS NULL AND builder_generation_id IS NULL "
            "AND delegation_followup_id IS NULL AND document_version_id IS NULL "
            "AND translation_id IS NULL AND document_work_id IS NULL) OR "
            "(kind = 'personal_conversation' AND message_id IS NULL "
            "AND conversation_request_id IS NOT NULL AND builder_generation_id IS NULL "
            "AND delegation_followup_id IS NULL AND document_version_id IS NULL "
            "AND translation_id IS NULL AND document_work_id IS NULL) OR "
            "(kind = 'professional_builder' AND message_id IS NULL "
            "AND conversation_request_id IS NULL AND builder_generation_id IS NOT NULL "
            "AND delegation_followup_id IS NULL AND document_version_id IS NULL "
            "AND translation_id IS NULL AND document_work_id IS NULL) OR "
            "(kind = 'delegation_followup' AND message_id IS NULL "
            "AND conversation_request_id IS NULL AND builder_generation_id IS NULL "
            "AND delegation_followup_id IS NOT NULL AND document_version_id IS NULL "
            "AND translation_id IS NULL AND document_work_id IS NULL) OR "
            "(kind = 'document_version' AND message_id IS NULL "
            "AND conversation_request_id IS NULL AND builder_generation_id IS NULL "
            "AND delegation_followup_id IS NULL AND document_version_id IS NOT NULL "
            "AND translation_id IS NULL AND document_work_id IS NULL) OR "
            # A translation is a cache deleted with its matter; its finished job
            # stays for accounting with the link cleared (ON DELETE SET NULL).
            "(kind = 'translation' AND message_id IS NULL "
            "AND conversation_request_id IS NULL AND builder_generation_id IS NULL "
            "AND delegation_followup_id IS NULL AND document_version_id IS NULL "
            "AND document_work_id IS NULL) OR "
            # Document work is deleted with its matter or document; its finished
            # job stays for accounting with the link cleared (ON DELETE SET NULL).
            "(kind = 'document_work' AND message_id IS NULL "
            "AND conversation_request_id IS NULL AND builder_generation_id IS NULL "
            "AND delegation_followup_id IS NULL AND document_version_id IS NULL "
            "AND translation_id IS NULL)",
            name="ck_job_origin",
        ),
        Index(
            "uq_job_document_version_active", "document_version_id", unique=True,
            postgresql_where=text(
                "kind = 'document_version' AND state IN ('queued', 'running')"),
        ),
        Index(
            "uq_job_translation_active", "translation_id", unique=True,
            postgresql_where=text(
                "kind = 'translation' AND state IN ('queued', 'running', 'paused')"),
        ),
        Index(
            "uq_job_document_work_active", "document_work_id", unique=True,
            postgresql_where=text(
                "kind = 'document_work' AND state IN ('queued', 'running', 'paused')"),
        ),
        CheckConstraint(
            "(task_fencing_token IS NULL AND task_state_revision IS NULL) OR "
            "(task_fencing_token IS NOT NULL AND task_fencing_token > 0 "
            "AND task_state_revision IS NOT NULL AND task_state_revision >= 0)",
            name="ck_job_task_binding",
        ),
    )
    message_id: Mapped[str | None] = mapped_column(ForeignKey("agent_messages.id"), nullable=True)
    conversation_request_id: Mapped[str | None] = mapped_column(
        ForeignKey("conversation_requests.id"), nullable=True,
    )
    builder_generation_id: Mapped[str | None] = mapped_column(
        ForeignKey("builder_generations.id", use_alter=True, name="fk_job_builder"), nullable=True,
    )
    delegation_followup_id: Mapped[str | None] = mapped_column(
        ForeignKey("delegation_followups.id", use_alter=True, name="fk_job_followup"),
        nullable=True,
    )
    document_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("private_document_versions.id"), nullable=True, index=True,
    )
    # A failed translation may be retried with a new job, so this is not unique.
    translation_id: Mapped[str | None] = mapped_column(
        ForeignKey("translations.id", use_alter=True, name="fk_job_translation",
                   ondelete="SET NULL"),
        nullable=True, index=True,
    )
    # Document work may also be retried with a new job, so this is not unique.
    document_work_id: Mapped[str | None] = mapped_column(
        ForeignKey("document_work.id", use_alter=True, name="fk_job_document_work",
                   ondelete="SET NULL"),
        nullable=True, index=True,
    )
    kind: Mapped[str] = mapped_column(String(48), default="inbound_request", nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="queued", nullable=False, index=True)
    lease_token: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    task_fencing_token: Mapped[int | None] = mapped_column(Integer, nullable=True)
    task_state_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Scope resolved SERVER-SIDE from the matter record at send time, never from
    # the client. The professional release gate scopes on these, so a client
    # cannot widen scope by supplying its own jurisdiction/category in the body.
    jurisdiction: Mapped[str | None] = mapped_column(String(64), nullable=True)
    category: Mapped[str | None] = mapped_column(String(128), nullable=True)
    outcome: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Wake dispatch (transactional outbox for the worker trigger, decision D35).
    # The job row is committed first; a Cloud Tasks wake is dispatched after
    # commit. dispatch_seq names the current wake (task "job-<id>-<seq>"), so a
    # retried dispatch of an unconfirmed wake reuses its name and Cloud Tasks
    # deduplicates it. dispatched_at is set only once the wake is confirmed
    # created; NULL means "not yet dispatched or unconfirmed" and the reconcile
    # sweep retries it. A dispatch failure never rolls back the job.
    dispatch_seq: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    dispatch_attempts: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    dispatched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    dispatch_error: Mapped[str | None] = mapped_column(Text, nullable=True)
