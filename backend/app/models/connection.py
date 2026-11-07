"""Professional relationships, separate from client matters and sharing grants."""

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, RevisionMixin, TimestampMixin


class ProfessionalConnection(Base, IdMixin, TimestampMixin, RevisionMixin):
    __tablename__ = "professional_connections"
    __table_args__ = (
        UniqueConstraint("profile_a_id", "profile_b_id", name="uq_connection_pair"),
        CheckConstraint("profile_a_id < profile_b_id AND revision > 0", name="ck_connection_pair"),
        CheckConstraint(
            "state IN ('pending','accepted','declined','blocked')", name="ck_connection_state"
        ),
        CheckConstraint(
            "(state = 'blocked') = (blocked_by_a OR blocked_by_b)", name="ck_connection_block"
        ),
        CheckConstraint(
            "(requested_by_profile_id IS NOT NULL AND "
            "requested_by_profile_id IN (profile_a_id, profile_b_id)) OR "
            "(requested_by_profile_id IS NULL AND state = 'blocked')",
            name="ck_connection_requester",
        ),
    )
    profile_a_id: Mapped[str] = mapped_column(ForeignKey("lawyer_profiles.id"), nullable=False)
    profile_b_id: Mapped[str] = mapped_column(ForeignKey("lawyer_profiles.id"), nullable=False)
    requested_by_profile_id: Mapped[str | None] = mapped_column(
        ForeignKey("lawyer_profiles.id"),
        nullable=True,
    )
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    blocked_by_a: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    blocked_by_b: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class ConnectionCommand(Base, IdMixin, TimestampMixin):
    """Immutable human networking intent and receipt; never a matter-access grant."""

    __tablename__ = "connection_commands"
    __table_args__ = (
        UniqueConstraint("actor_profile_id", "client_operation_id", name="uq_connection_operation"),
        UniqueConstraint("connection_id", "expected_revision", name="uq_connection_revision"),
        CheckConstraint(
            "action IN ('request','accept','decline','block') AND expected_revision >= 0",
            name="ck_connection_command",
        ),
    )
    connection_id: Mapped[str] = mapped_column(
        ForeignKey("professional_connections.id"), nullable=False, index=True
    )
    actor_profile_id: Mapped[str] = mapped_column(ForeignKey("lawyer_profiles.id"), nullable=False)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    client_operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    expected_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    intent_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    authority_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    authority_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    result_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    result_hash: Mapped[str] = mapped_column(String(64), nullable=False)
