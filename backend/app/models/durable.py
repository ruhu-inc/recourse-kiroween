"""Durable execution: tasks, the atomic application-step ledger, leases and outbox.
Implements the R12/R22 contracts from docs/08 and docs/11:
- DurableTask holds goal, plan, checkpoint pointer, budget, cancellation and lease.
- ApplicationStepCommit is the authoritative ledger; graph checkpoints are
  reconstructible projections of it, never assumed atomic with app writes.
- A guarded UPDATE ... RETURNING on (state_revision, lease_fencing_token) must
  succeed before any budget/memory/outbox mutation in the same transaction.
- OutboxEvent carries the idempotency key; duplicate delivery is a no-op.
"""
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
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
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), nullable=True)
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(String(32), default="queued", nullable=False)
    # Guards: optimistic concurrency + worker fencing.
    state_revision: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    lease_fencing_token: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    plan_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    checkpoint_id: Mapped[str] = mapped_column(String(64), nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Budget
    max_messages: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    messages_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_hop_depth: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class ApplicationStepCommit(Base, IdMixin, TimestampMixin):
    """Authoritative ledger of committed application steps.
    Every step writes exactly one row atomically with its guard, budget change
    and outbox intent. Graph checkpoints are projections of these rows.
    """
    __tablename__ = "application_step_commits"
    __table_args__ = (UniqueConstraint("step_id", name="uq_step_id"),)
    task_id: Mapped[str] = mapped_column(ForeignKey("durable_tasks.id"), index=True, nullable=False)
    # Stable step identity; a reused step_id with changed inputs is rejected.
    step_id: Mapped[str] = mapped_column(String(128), nullable=False)
    fencing_token: Mapped[int] = mapped_column(Integer, nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    result_hash: Mapped[str] = mapped_column(String(64), nullable=True)
    state_after: Mapped[str] = mapped_column(String(32), nullable=False)


class OutboxEvent(Base, IdMixin, TimestampMixin):
    """Transactional outbox. Delivery is reconciled by idempotency_key.
    status: pending | delivered | failed. Uncertain provider delivery stays
    pending and is reconciled, never blindly resent (R22).
    """
    __tablename__ = "outbox_events"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_outbox_idem"),)
    task_id: Mapped[str] = mapped_column(ForeignKey("durable_tasks.id"), index=True, nullable=True)
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class ProcessingJob(Base, IdMixin, TimestampMixin):
    """Durable unit of work: process one inbound peer request.
    Created in the same transaction that stores the request, so a crash after
    delivery never loses the work. Exactly one job per message (unique). Workers
    claim with a monotonically increasing lease_token; outputs are committed
    together with a guarded completion on that token, so a replaced (stale)
    worker can never commit.
    state: queued | running | done | failed
    """
    __tablename__ = "processing_jobs"
    __table_args__ = (UniqueConstraint("message_id", name="uq_job_message"),)
    message_id: Mapped[str] = mapped_column(ForeignKey("agent_messages.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(48), default="inbound_request", nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="queued", nullable=False, index=True)
    lease_token: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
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
