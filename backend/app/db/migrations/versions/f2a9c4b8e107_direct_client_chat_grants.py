"""direct client chat previews, immutable grants, and owner-private held quarantine

Revision ID: f2a9c4b8e107
Revises: d51ef4ffbdd5
Create Date: 2026-11-19 02:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f2a9c4b8e107"
down_revision: Union[str, Sequence[str], None] = "d51ef4ffbdd5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create direct_chat_previews, direct_chat_grants, and direct_chat_held_messages."""
    op.create_table(
        "direct_chat_previews",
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
        sa.Column("owner_user_id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("recipient_agent_id", sa.String(length=32), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("permitted_fields", sa.Text(), nullable=False),
        sa.Column("permitted_fact_keys", sa.Text(), nullable=False),
        sa.Column("selected_file_ids", sa.Text(), nullable=False),
        sa.Column("selected_excerpt_ids", sa.Text(), nullable=False),
        sa.Column("workflow_version", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("jurisdiction", sa.String(length=64), nullable=False),
        sa.Column("package_snapshot", sa.Text(), nullable=False),
        sa.Column("preview_hash", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.CheckConstraint(
            "state IN ('open', 'consumed', 'stale')",
            name="ck_direct_chat_preview_state",
        ),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["recipient_agent_id"], ["agent_identities.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_direct_chat_previews_owner_user_id", "direct_chat_previews", ["owner_user_id"])
    op.create_index("ix_direct_chat_previews_matter_id", "direct_chat_previews", ["matter_id"])
    op.create_index("ix_direct_chat_previews_preview_hash", "direct_chat_previews", ["preview_hash"])
    op.create_index(
        "ix_direct_chat_preview_owner_matter",
        "direct_chat_previews",
        ["owner_user_id", "matter_id"],
    )

    op.create_table(
        "direct_chat_grants",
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
        sa.Column("owner_user_id", sa.String(length=32), nullable=False),
        sa.Column("initiator_agent_id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("recipient_agent_id", sa.String(length=32), nullable=False),
        sa.Column("thread_id", sa.String(length=32), nullable=False),
        sa.Column("preview_id", sa.String(length=32), nullable=True),
        sa.Column("task_id", sa.String(length=32), nullable=True),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("permitted_fields", sa.Text(), nullable=False),
        sa.Column("permitted_fact_keys", sa.Text(), nullable=False),
        sa.Column("selected_file_ids", sa.Text(), nullable=False),
        sa.Column("selected_excerpt_ids", sa.Text(), nullable=False),
        sa.Column("workflow_version", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("grant_hash", sa.String(length=64), nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("max_messages", sa.Integer(), server_default="20", nullable=False),
        sa.Column("messages_used", sa.Integer(), server_default="0", nullable=False),
        sa.CheckConstraint(
            "state IN ('active', 'revoked', 'expired')",
            name="ck_direct_chat_grant_state",
        ),
        sa.CheckConstraint(
            "max_messages >= 0 AND messages_used >= 0",
            name="ck_direct_chat_budget",
        ),
        sa.ForeignKeyConstraint(["initiator_agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["preview_id"], ["direct_chat_previews.id"]),
        sa.ForeignKeyConstraint(["recipient_agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["task_id"], ["durable_tasks.id"]),
        sa.ForeignKeyConstraint(["thread_id"], ["network_threads.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("preview_id", name="uq_direct_chat_grant_preview"),
        sa.UniqueConstraint("thread_id", name="uq_direct_chat_grant_thread"),
    )
    op.create_index("ix_direct_chat_grants_owner_user_id", "direct_chat_grants", ["owner_user_id"])
    op.create_index("ix_direct_chat_grants_matter_id", "direct_chat_grants", ["matter_id"])
    op.create_index(
        "ix_direct_chat_grant_owner_matter",
        "direct_chat_grants",
        ["owner_user_id", "matter_id"],
    )

    op.create_table(
        "direct_chat_held_messages",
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
        sa.Column("grant_id", sa.String(length=32), nullable=False),
        sa.Column("owner_user_id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("thread_id", sa.String(length=32), nullable=False),
        sa.Column("recipient_agent_id", sa.String(length=32), nullable=False),
        sa.Column("client_message_id", sa.String(length=128), nullable=False),
        sa.Column("message_type", sa.String(length=48), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("released_message_id", sa.String(length=32), nullable=True),
        sa.CheckConstraint(
            "state IN ('held', 'released', 'cancelled')",
            name="ck_direct_chat_held_state",
        ),
        sa.ForeignKeyConstraint(["grant_id"], ["direct_chat_grants.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["recipient_agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["released_message_id"], ["agent_messages.id"]),
        sa.ForeignKeyConstraint(["thread_id"], ["network_threads.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("thread_id", "client_message_id", name="uq_direct_chat_held_msg"),
    )
    op.create_index("ix_direct_chat_held_messages_grant_id", "direct_chat_held_messages", ["grant_id"])
    op.create_index(
        "ix_direct_chat_held_messages_owner_user_id",
        "direct_chat_held_messages",
        ["owner_user_id"],
    )


def downgrade() -> None:
    """Drop direct-chat tables."""
    op.drop_index("ix_direct_chat_held_messages_owner_user_id", table_name="direct_chat_held_messages")
    op.drop_index("ix_direct_chat_held_messages_grant_id", table_name="direct_chat_held_messages")
    op.drop_table("direct_chat_held_messages")
    op.drop_index("ix_direct_chat_grant_owner_matter", table_name="direct_chat_grants")
    op.drop_index("ix_direct_chat_grants_matter_id", table_name="direct_chat_grants")
    op.drop_index("ix_direct_chat_grants_owner_user_id", table_name="direct_chat_grants")
    op.drop_table("direct_chat_grants")
    op.drop_index("ix_direct_chat_preview_owner_matter", table_name="direct_chat_previews")
    op.drop_index("ix_direct_chat_previews_preview_hash", table_name="direct_chat_previews")
    op.drop_index("ix_direct_chat_previews_matter_id", table_name="direct_chat_previews")
    op.drop_index("ix_direct_chat_previews_owner_user_id", table_name="direct_chat_previews")
    op.drop_table("direct_chat_previews")
