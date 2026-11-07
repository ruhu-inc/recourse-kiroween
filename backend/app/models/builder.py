"""Private professional configuration conversations and replay-safe commands."""

from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, RevisionMixin, TimestampMixin


class AgentBuilderDraft(Base, IdMixin, TimestampMixin, RevisionMixin):
    __tablename__ = "agent_builder_drafts"
    __table_args__ = (UniqueConstraint("profile_id", name="uq_builder_profile"),)

    profile_id: Mapped[str] = mapped_column(ForeignKey("lawyer_profiles.id"), nullable=False)
    advanced: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    values: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    conversation: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    candidate: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    tested_values_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    config_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_configurations.id"),
        nullable=True,
    )
    state: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)


class BuilderCommand(Base, IdMixin, TimestampMixin):
    __tablename__ = "builder_commands"
    __table_args__ = (UniqueConstraint("draft_id", "operation_id", name="uq_builder_operation"),)

    draft_id: Mapped[str] = mapped_column(ForeignKey("agent_builder_drafts.id"), nullable=False)
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    resulting_revision: Mapped[int] = mapped_column(Integer, nullable=False)


class BuilderGeneration(Base, IdMixin, TimestampMixin):
    """One private, explicitly budgeted free-form interpretation request."""

    __tablename__ = "builder_generations"
    __table_args__ = (
        UniqueConstraint("draft_id", "operation_id", name="uq_builder_generation_op"),
    )
    draft_id: Mapped[str] = mapped_column(ForeignKey("agent_builder_drafts.id"), nullable=False)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(
        ForeignKey("durable_tasks.id"), unique=True, nullable=False
    )
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    draft_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    narrative: Mapped[str] = mapped_column(Text, nullable=False)
    context: Mapped[str] = mapped_column(Text, nullable=False)
    context_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    max_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    max_model_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    max_cost_usd_nanos: Mapped[int] = mapped_column(Integer, nullable=False)


class BuilderRequirement(Base, IdMixin, TimestampMixin):
    """Owner-reviewed intent with its original utterance and explicit disposition."""

    __tablename__ = "builder_requirements"
    draft_id: Mapped[str] = mapped_column(ForeignKey("agent_builder_drafts.id"), nullable=False)
    generation_id: Mapped[str] = mapped_column(ForeignKey("builder_generations.id"), nullable=False)
    meaning: Mapped[str] = mapped_column(Text, nullable=False)
    source_quote: Mapped[str] = mapped_column(Text, nullable=False)
    definition: Mapped[str] = mapped_column(Text, nullable=False)
    disposition: Mapped[str] = mapped_column(String(32), nullable=False)
    confirmed_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    confirmed_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    withdrawn_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    withdrawn_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
