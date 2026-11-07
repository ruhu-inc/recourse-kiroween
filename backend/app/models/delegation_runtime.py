"""Immutable admission ceilings and deterministic simulation bindings."""

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin


class AgentSimulationRun(Base, IdMixin, TimestampMixin):
    __tablename__ = "agent_simulation_runs"
    config_id: Mapped[str] = mapped_column(ForeignKey("agent_configurations.id"), nullable=False)
    draft_id: Mapped[str] = mapped_column(ForeignKey("agent_builder_drafts.id"), nullable=False)
    binding_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    bindings: Mapped[str] = mapped_column(Text, nullable=False)
    results: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)


class DelegationExecution(Base, IdMixin, TimestampMixin):
    __tablename__ = "delegation_executions"
    __table_args__ = (
        UniqueConstraint("thread_id", "root_task_id", name="uq_delegation_execution"),
    )
    thread_id: Mapped[str] = mapped_column(ForeignKey("network_threads.id"), nullable=False)
    root_task_id: Mapped[str] = mapped_column(ForeignKey("durable_tasks.id"), nullable=False)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    config_id: Mapped[str] = mapped_column(ForeignKey("agent_configurations.id"), nullable=False)
    policy_id: Mapped[str] = mapped_column(
        ForeignKey("delegation_policy_versions.id"), nullable=False
    )
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    cursor: Mapped[str] = mapped_column(String(128), nullable=False)
    deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class DelegationGuard(Base):
    __tablename__ = "delegation_guards"
    agent_id: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), primary_key=True)
    period: Mapped[date] = mapped_column(Date, primary_key=True)


class DelegationFollowup(Base, IdMixin, TimestampMixin):
    __tablename__ = "delegation_followups"
    __table_args__ = (
        UniqueConstraint(
            "execution_id", "origin_message_id", "ordinal", name="uq_delegation_followup"
        ),
    )
    execution_id: Mapped[str] = mapped_column(
        ForeignKey("delegation_executions.id"), nullable=False
    )
    origin_message_id: Mapped[str] = mapped_column(ForeignKey("agent_messages.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), default="reminder", nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    state: Mapped[str] = mapped_column(String(32), default="scheduled", nullable=False)
    result_message_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_messages.id"), nullable=True
    )
    stop_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
