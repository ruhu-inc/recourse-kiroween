"""Add substantive_consents and held_requests tables for exact gate and quarantine.

Revision ID: c7e2b9f4a811
Revises: d51ef4ffbdd5
Create Date: 2026-11-19 02:10:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c7e2b9f4a811"
down_revision: str | Sequence[str] | None = "d51ef4ffbdd5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "substantive_consents",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), server_default="0", nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("owner_user_id", sa.String(length=32), nullable=False),
        sa.Column("recipient_agent_id", sa.String(length=32), nullable=False),
        sa.Column("screening_id", sa.String(length=32), nullable=False),
        sa.Column("screening_revision", sa.Integer(), nullable=False),
        sa.Column("purpose", sa.String(length=128), nullable=False),
        sa.Column(
            "permitted_fields",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "fact_keys",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "file_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "excerpt_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("package_hash", sa.String(length=64), nullable=False),
        sa.Column("package_revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("reply_scope", sa.String(length=32), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consent_hash", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["recipient_agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["screening_id"], ["conflict_screenings.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_substantive_consent_matter_recipient",
        "substantive_consents",
        ["matter_id", "recipient_agent_id"],
    )
    op.create_index(
        "ix_substantive_consent_owner",
        "substantive_consents",
        ["owner_user_id"],
    )

    op.create_table(
        "held_requests",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), server_default="0", nullable=False),
        sa.Column("owner_user_id", sa.String(length=32), nullable=False),
        sa.Column("sender_agent_id", sa.String(length=32), nullable=False),
        sa.Column("recipient_agent_id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("thread_id", sa.String(length=32), nullable=False),
        sa.Column("client_message_id", sa.String(length=128), nullable=False),
        sa.Column("mandate_id", sa.String(length=32), nullable=False),
        sa.Column("task_id", sa.String(length=32), nullable=True),
        sa.Column("message_type", sa.String(length=32), nullable=False),
        sa.Column("purpose", sa.String(length=128), nullable=False),
        sa.Column("quarantined_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "fact_keys",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "file_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "excerpt_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("package_hash", sa.String(length=64), nullable=False),
        sa.Column("opaque_reference", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=24), server_default="held", nullable=False),
        sa.Column("budget_reserved", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("released_message_id", sa.String(length=32), nullable=True),
        sa.Column("release_outbox_id", sa.String(length=32), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("terminal_reason", sa.String(length=64), nullable=True),
        sa.CheckConstraint(
            "state IN ('held','release_queued','released','withdrawn','revoked','cancelled',"
            "'expired')",
            name="ck_held_request_state",
        ),
        sa.ForeignKeyConstraint(["mandate_id"], ["agent_mandates.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["recipient_agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["sender_agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["task_id"], ["durable_tasks.id"]),
        sa.ForeignKeyConstraint(["thread_id"], ["network_threads.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("opaque_reference", name="uq_held_request_opaque_ref"),
        sa.UniqueConstraint("thread_id", "client_message_id", name="uq_held_request_message"),
    )
    op.create_index("ix_held_requests_owner_user_id", "held_requests", ["owner_user_id"])
    op.create_index("ix_held_requests_recipient_agent_id", "held_requests", ["recipient_agent_id"])
    op.create_index("ix_held_requests_matter_id", "held_requests", ["matter_id"])
    op.create_index(
        "ix_held_requests_matter_recipient",
        "held_requests",
        ["matter_id", "recipient_agent_id"],
    )
    op.create_index("ix_held_requests_state", "held_requests", ["state"])


def downgrade() -> None:
    op.drop_table("held_requests")
    op.drop_table("substantive_consents")
