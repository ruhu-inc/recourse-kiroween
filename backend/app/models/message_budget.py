"""Sender-owned message resource limits, independent of disclosure or legal authority."""

from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin


class MessageBudgetEpoch(Base):
    """Actual start of resource enforcement, never an owner or release approval."""

    __tablename__ = "message_budget_epochs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MessageSenderGuard(Base):
    """Serialize resource admission without upgrading shared identity/role locks."""

    __tablename__ = "message_sender_guards"
    agent_id: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), primary_key=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MessageBudgetLegacyMessage(Base):
    """Pre-enforcement identity only; no inferred owner, quota charge or approval."""

    __tablename__ = "message_budget_legacy_messages"
    message_id: Mapped[str] = mapped_column(ForeignKey("agent_messages.id"), primary_key=True)


class MessageBudgetPolicy(Base, TimestampMixin):
    __tablename__ = "message_budget_policies"
    __table_args__ = (
        CheckConstraint(
            "(owner_user_id IS NOT NULL AND owner_org_id IS NULL "
            "AND scope_key = 'user:' || owner_user_id) OR "
            "(owner_org_id IS NOT NULL AND owner_user_id IS NULL "
            "AND scope_key = 'organisation:' || owner_org_id)",
            name="ck_message_budget_owner",
        ),
        CheckConstraint("revision > 0", name="ck_message_budget_revision"),
    )
    scope_key: Mapped[str] = mapped_column(String(96), primary_key=True)
    owner_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    owner_org_id: Mapped[str | None] = mapped_column(ForeignKey("organisations.id"), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)


class MessageBudgetVersion(Base, IdMixin, TimestampMixin):
    __tablename__ = "message_budget_versions"
    __table_args__ = (
        UniqueConstraint("scope_key", "revision", name="uq_message_budget_version"),
        UniqueConstraint("scope_key", "client_operation_id", name="uq_message_budget_operation"),
    )
    scope_key: Mapped[str] = mapped_column(ForeignKey("message_budget_policies.scope_key"))
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    client_operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    max_messages: Mapped[int] = mapped_column(Integer, nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class MessageAllowance(Base, IdMixin, TimestampMixin):
    __tablename__ = "message_allowances"
    __table_args__ = (UniqueConstraint("scope_key", "period_start", name="uq_message_allowance"),)
    scope_key: Mapped[str] = mapped_column(String(96), nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    max_messages: Mapped[int] = mapped_column(Integer, nullable=False)


class MessageAdmission(Base, TimestampMixin):
    __tablename__ = "message_admissions"
    message_id: Mapped[str] = mapped_column(ForeignKey("agent_messages.id"), primary_key=True)
    snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class MessageAdmissionScope(Base):
    __tablename__ = "message_admission_scopes"
    message_id: Mapped[str] = mapped_column(
        ForeignKey("message_admissions.message_id"), primary_key=True
    )
    allowance_id: Mapped[str] = mapped_column(
        ForeignKey("message_allowances.id"), primary_key=True, index=True
    )
    policy_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("message_budget_versions.id"), nullable=True
    )
    max_messages: Mapped[int] = mapped_column(Integer, nullable=False)


class TaskBudgetWait(Base, IdMixin, TimestampMixin):
    """Immutable resource stop evidence; the task points to its active wait."""

    __tablename__ = "task_budget_waits"
    task_id: Mapped[str] = mapped_column(ForeignKey("durable_tasks.id"), index=True)
    resource: Mapped[str] = mapped_column(String(32), nullable=False)
    snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class TaskBudgetResume(Base, IdMixin, TimestampMixin):
    """Explicit owner resume with checked capacity, without a new execution grant."""

    __tablename__ = "task_budget_resumes"
    wait_id: Mapped[str] = mapped_column(ForeignKey("task_budget_waits.id"), unique=True)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
