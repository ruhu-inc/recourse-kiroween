"""Principal and agent identity.

A principal is the accountable owner (user or organisation). An agent is a
distinct persistent identity representing exactly one principal, with its own
credential, memory partition and inbox. Personal and professional agents never
share a principal (invariant 9, R09/R10).
"""
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, RevisionMixin, TimestampMixin

ACCOUNT_ROLES = ("personal", "professional")


class User(Base, IdMixin, TimestampMixin):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("account_role IS NULL OR account_role IN ('personal', 'professional')",
                        name="ck_users_account_role"),
    )

    # Clerk subject — the external auth identity
    auth_subject: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    preferred_language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    # How the person said they use Recourse after signing up: "personal" (their
    # own matters) or "professional" (a lawyer or firm, who also has their own
    # matters). Null until they choose. It decides what the app shows first and
    # grants nothing: professional authority comes only from a verified profile
    # and explicit firm permissions.
    account_role: Mapped[str | None] = mapped_column(String(16), nullable=True)


class Organisation(Base, IdMixin, TimestampMixin):
    __tablename__ = "organisations"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    org_type: Mapped[str] = mapped_column(String(32), nullable=False)  # firm | legal_aid
    jurisdiction: Mapped[str] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    # When the firm's own handle last changed; at most once every 30 days
    # (professional-presence Requirement 34.6). Null until the first rename.
    handle_revision: Mapped[int] = mapped_column(default=0, server_default="0")
    handle_renamed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)


class Membership(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Staff authority within an organisation. Explicit assignment only."""
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("user_id", "organisation_id", name="uq_user_org"),)

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    organisation_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(64), nullable=False)
    # comma-separated scopes
    permissions: Mapped[str] = mapped_column(String, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)


class AgentIdentity(Base, IdMixin, TimestampMixin, RevisionMixin):
    """A persistent agent principal, distinct from any chat session or model call.

    agent_type: personal | lawyer | firm. Each has an isolated memory partition
    and inbox; independence means distinct principal_id, not a shared context.
    """
    __tablename__ = "agent_identities"
    __table_args__ = (
        Index(
            "uq_personal_agent_owner", "owner_user_id", unique=True,
            postgresql_where=text("agent_type = 'personal' AND owner_user_id IS NOT NULL"),
        ),
    )

    agent_type: Mapped[str] = mapped_column(String(32), nullable=False)
    # The accountable principal: either a user or an organisation (exactly one set)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=True)
    owner_org_id: Mapped[str] = mapped_column(
        ForeignKey("organisations.id"), nullable=True
    )
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    # How a personal agent looks to its owner, "style:color" (see
    # app.api.schemas.AGENT_AVATAR_STYLES / _COLORS). Null means the default
    # look. Cosmetic only: it is never shown to anyone else and grants nothing.
    appearance: Mapped[str | None] = mapped_column(String(32), nullable=True)
    capability_version: Mapped[str] = mapped_column(String(32), default="1", nullable=False)
    verification_state: Mapped[str] = mapped_column(String(32), default="demo_only", nullable=False)
