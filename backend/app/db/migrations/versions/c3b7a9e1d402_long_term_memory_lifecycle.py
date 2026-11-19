"""long-term memory item contract, retrieval embeddings, and forgetting lifecycle

Revision ID: c3b7a9e1d402
Revises: d51ef4ffbdd5
Create Date: 2026-11-19 02:09:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c3b7a9e1d402"
down_revision: Union[str, Sequence[str], None] = "e7a4c2b910f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create memory tables and add exclude_from_long_term_memory column."""
    op.add_column(
        "inquiries",
        sa.Column(
            "exclude_from_long_term_memory",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
    )

    op.create_table(
        "agent_memory_items",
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
        sa.Column("agent_id", sa.String(length=32), nullable=True),
        sa.Column("inquiry_id", sa.String(length=32), nullable=True),
        sa.Column("fact_id", sa.String(length=32), nullable=True),
        sa.Column("memory_class", sa.String(length=32), nullable=False),
        sa.Column("origin", sa.String(length=32), nullable=False),
        sa.Column("confirmation_state", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("key", sa.String(length=128), nullable=True),
        sa.Column("value", sa.Text(), nullable=True),
        sa.Column("payload", sa.Text(), nullable=True),
        sa.Column("provenance_event_id", sa.String(length=64), nullable=True),
        sa.Column("source_turn_id", sa.String(length=32), nullable=True),
        sa.Column("source_quote", sa.Text(), nullable=True),
        sa.Column("source_pointer", sa.String(length=255), nullable=True),
        sa.Column("attributed_to_agent_id", sa.String(length=32), nullable=True),
        sa.Column("sensitivity", sa.String(length=32), server_default="ordinary", nullable=False),
        sa.Column("retention_state", sa.String(length=32), server_default="normal", nullable=False),
        sa.Column("applicable_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_by", sa.DateTime(timezone=True), nullable=True),
        sa.Column("supersedes_id", sa.String(length=32), nullable=True),
        sa.CheckConstraint(
            "memory_class IN ('profile', 'matter', 'task', 'professional_knowledge', 'source')",
            name="ck_memory_class",
        ),
        sa.CheckConstraint(
            "state IN ('candidate', 'active', 'disputed', 'superseded', 'expired', 'deleted')",
            name="ck_memory_state",
        ),
        sa.CheckConstraint(
            "confirmation_state IN ('candidate', 'confirmed')",
            name="ck_memory_confirmation_state",
        ),
        sa.CheckConstraint(
            "origin IN ('user_assertion', 'extracted', 'inferred', 'peer_claim', "
            "'retrieval', 'runtime', 'owner_publication')",
            name="ck_memory_origin",
        ),
        sa.CheckConstraint(
            "sensitivity IN ('ordinary', 'sensitive', 'restricted')",
            name="ck_memory_sensitivity",
        ),
        sa.CheckConstraint(
            "retention_state IN ('normal', 'retained', 'erased')",
            name="ck_memory_retention_state",
        ),
        sa.CheckConstraint(
            "memory_class <> 'matter' OR inquiry_id IS NOT NULL",
            name="ck_memory_matter_requires_inquiry",
        ),
        sa.CheckConstraint(
            "memory_class <> 'source' OR provenance_event_id IS NOT NULL",
            name="ck_memory_source_requires_provenance",
        ),
        sa.ForeignKeyConstraint(["agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["attributed_to_agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["fact_id"], ["facts.id"]),
        sa.ForeignKeyConstraint(["inquiry_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["source_turn_id"], ["conversation_turns.id"]),
        sa.ForeignKeyConstraint(["supersedes_id"], ["agent_memory_items.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_user_id", "id", "revision", name="uq_memory_owner_id_revision"),
    )
    op.create_index("ix_agent_memory_items_owner_user_id", "agent_memory_items", ["owner_user_id"])
    op.create_index("ix_agent_memory_items_inquiry_id", "agent_memory_items", ["inquiry_id"])
    op.create_index(
        "ix_memory_owner_class_state",
        "agent_memory_items",
        ["owner_user_id", "memory_class", "state"],
    )
    op.create_index("ix_memory_inquiry_state", "agent_memory_items", ["inquiry_id", "state"])
    op.create_index(
        "uq_memory_fact_id",
        "agent_memory_items",
        ["fact_id"],
        unique=True,
        postgresql_where=sa.text("fact_id IS NOT NULL"),
    )
    op.create_index(
        "uq_memory_supersedes_id",
        "agent_memory_items",
        ["supersedes_id"],
        unique=True,
        postgresql_where=sa.text("supersedes_id IS NOT NULL"),
    )

    op.create_table(
        "memory_revisions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("item_id", sa.String(length=32), nullable=False),
        sa.Column("owner_user_id", sa.String(length=32), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("actor_user_id", sa.String(length=32), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["item_id"], ["agent_memory_items.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_memory_revisions_item", "memory_revisions", ["item_id", "revision"])

    op.create_table(
        "memory_dependencies",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("item_id", sa.String(length=32), nullable=False),
        sa.Column("inquiry_id", sa.String(length=32), nullable=True),
        sa.Column("dependent_type", sa.String(length=32), nullable=False),
        sa.Column("dependent_id", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["inquiry_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["item_id"], ["agent_memory_items.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("item_id", "dependent_type", "dependent_id", name="uq_memory_dependency"),
    )
    op.create_index("ix_memory_dependencies_item_id", "memory_dependencies", ["item_id"])
    op.create_index("ix_memory_dependencies_inquiry_id", "memory_dependencies", ["inquiry_id"])

    op.create_table(
        "memory_embeddings",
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
        sa.Column("item_id", sa.String(length=32), nullable=False),
        sa.Column("item_revision", sa.Integer(), nullable=False),
        sa.Column("embedding_model", sa.String(length=128), nullable=False),
        sa.Column("vector_json", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["agent_memory_items.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("item_id", "embedding_model", name="uq_memory_embedding_item_model"),
    )
    op.create_index("ix_memory_embeddings_item_id", "memory_embeddings", ["item_id"])

    op.create_table(
        "memory_tombstones",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("item_id", sa.String(length=32), nullable=False),
        sa.Column("memory_class", sa.String(length=32), nullable=False),
        sa.Column("owner_user_id", sa.String(length=32), nullable=False),
        sa.Column("inquiry_id", sa.String(length=32), nullable=True),
        sa.Column(
            "deleted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("retention_reason", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("backup_expiry_note", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('excluded', 'erased', 'backup_window', 'complete')",
            name="ck_memory_tombstone_status",
        ),
        sa.ForeignKeyConstraint(["inquiry_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["item_id"], ["agent_memory_items.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("item_id", name="uq_memory_tombstone_item"),
    )
    op.create_index("ix_memory_tombstones_owner_user_id", "memory_tombstones", ["owner_user_id"])
    op.create_index("ix_memory_tombstones_inquiry_id", "memory_tombstones", ["inquiry_id"])

    op.create_table(
        "memory_preferences",
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column(
            "cross_session_preferences_enabled",
            sa.Boolean(),
            server_default="true",
            nullable=False,
        ),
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
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("user_id"),
    )


def downgrade() -> None:
    """Drop memory tables and remove memory_epoch / exclusion columns."""
    op.drop_table("memory_preferences")
    op.drop_index("ix_memory_tombstones_inquiry_id", table_name="memory_tombstones")
    op.drop_index("ix_memory_tombstones_owner_user_id", table_name="memory_tombstones")
    op.drop_table("memory_tombstones")
    op.drop_index("ix_memory_embeddings_item_id", table_name="memory_embeddings")
    op.drop_table("memory_embeddings")
    op.drop_index("ix_memory_dependencies_inquiry_id", table_name="memory_dependencies")
    op.drop_index("ix_memory_dependencies_item_id", table_name="memory_dependencies")
    op.drop_table("memory_dependencies")
    op.drop_index("ix_memory_revisions_item", table_name="memory_revisions")
    op.drop_table("memory_revisions")
    op.drop_index("uq_memory_supersedes_id", table_name="agent_memory_items")
    op.drop_index("uq_memory_fact_id", table_name="agent_memory_items")
    op.drop_index("ix_memory_inquiry_state", table_name="agent_memory_items")
    op.drop_index("ix_memory_owner_class_state", table_name="agent_memory_items")
    op.drop_index("ix_agent_memory_items_inquiry_id", table_name="agent_memory_items")
    op.drop_index("ix_agent_memory_items_owner_user_id", table_name="agent_memory_items")
    op.drop_table("agent_memory_items")
    op.drop_column("inquiries", "exclude_from_long_term_memory")
