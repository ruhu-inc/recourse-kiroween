"""Principal and agent identity.

A principal is the accountable owner (user or organisation). An agent is a
distinct persistent identity representing exactly one principal, with its own
credential, memory partition and inbox. Personal and professional agents never
share a principal (invariant 9, R09/R10).
"""
from datetime import datetime

from sqlalchemy import (
    Boolean,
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
        # Guest chat: the guest session id survives a claim so claiming twice
        # is answered consistently; at most one row per guest session.
        Index("uq_users_guest_subject", "guest_subject", unique=True,
              postgresql_where=text("guest_subject IS NOT NULL")),
        # Per-network guest session cap (keyed hash only, never the address).
        Index("ix_users_guest_network", "guest_network_hash", "created_at",
              postgresql_where=text("guest_network_hash IS NOT NULL")),
        # Retention sweep over unclaimed guests.
        Index("ix_users_guest_expiry", "guest_expires_at", postgresql_where=text("is_guest")),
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
    # Guest chat. A guest row is created by POST /v1/guest/sessions, never by
    # sign-in. Claiming it into a new account clears is_guest, the expiry and
    # the network hash and gives it the account's sign-in subject; the guest
    # session id stays so a repeated claim is answered consistently.
    is_guest: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    guest_subject: Mapped[str | None] = mapped_column(String(64), nullable=True)
    guest_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    # HMAC-SHA256 of the client network address keyed by GUEST_TOKEN_SECRET.
    guest_network_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # When the person last changed their own handle (D54); at most once every
    # 30 days. Null until the first change, so leaving the automatic handle is
    # never limited.
    handle_renamed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)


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


class FirmInvitation(Base, IdMixin, TimestampMixin, RevisionMixin):
    """An invitation to join a firm, addressed to one email with explicit permissions.

    Only someone signed in with that email, verified by the sign-in provider,
    can accept it, so the link that carries its id grants nothing by itself.
    Accepting creates or reactivates the Membership with exactly these
    permissions; it never grants access to anyone's matters.
    """
    __tablename__ = "firm_invitations"
    __table_args__ = (
        Index(
            "uq_firm_invitation_pending_email", "organisation_id", "email", unique=True,
            postgresql_where=text("state = 'pending'"),
        ),
        CheckConstraint("state IN ('pending', 'accepted', 'revoked')",
                        name="ck_firm_invitations_state"),
    )

    organisation_id: Mapped[str] = mapped_column(
        ForeignKey("organisations.id"), index=True, nullable=False)
    # Lower-cased; matched against the accepting account's verified email.
    email: Mapped[str] = mapped_column(String(320), index=True, nullable=False)
    # comma-separated scopes, as on Membership
    permissions: Mapped[str] = mapped_column(String, nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    invited_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    send_count: Mapped[int] = mapped_column(default=0, server_default="0", nullable=False)
    # A stable code when the last email could not be sent; never provider text.
    last_send_error: Mapped[str | None] = mapped_column(String(64), nullable=True)
    accepted_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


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
        # Kept equal to migration f2c7a9e4b318: `style:color[:shape]`.
        CheckConstraint("appearance IS NULL OR appearance ~ '^[a-z]+:[a-z]+(:[a-z]+)?$'",
                        name="ck_agent_identities_appearance"),
    )

    agent_type: Mapped[str] = mapped_column(String(32), nullable=False)
    # The accountable principal: either a user or an organisation (exactly one set)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=True)
    owner_org_id: Mapped[str] = mapped_column(
        ForeignKey("organisations.id"), nullable=True
    )
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    # How a personal agent looks to its owner, "style:color:shape" (see
    # app.api.schemas.AGENT_AVATAR_STYLES / _COLORS / _SHAPES; older rows have
    # no shape and are round). Null means the default
    # look. Cosmetic only: it is never shown to anyone else and grants nothing.
    appearance: Mapped[str | None] = mapped_column(String(32), nullable=True)
    capability_version: Mapped[str] = mapped_column(String(32), default="1", nullable=False)
    verification_state: Mapped[str] = mapped_column(String(32), default="demo_only", nullable=False)
