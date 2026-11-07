"""Private builder drafts and optimistic team changes.

Revision ID: 12ad48cb703e
Revises: 06efc72a51bd
"""
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "12ad48cb703e"
down_revision = "06efc72a51bd"
branch_labels = None
depends_on = None


def _common() -> list[sa.Column[Any]]:
    return [
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.add_column("memberships", sa.Column("revision", sa.Integer(), server_default="1", nullable=False))
    op.create_table("agent_builder_drafts", *_common(),
        sa.Column("profile_id", sa.String(32), sa.ForeignKey("lawyer_profiles.id"), nullable=False, unique=True),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("values", sa.Text(), server_default="{}", nullable=False),
        sa.Column("conversation", sa.Text(), server_default="[]", nullable=False),
        sa.Column("candidate", sa.Text(), server_default="{}", nullable=False),
        sa.Column("tested_values_hash", sa.String(64), nullable=True),
        sa.Column("config_id", sa.String(32), sa.ForeignKey("agent_configurations.id"), nullable=True),
        sa.Column("state", sa.String(32), server_default="draft", nullable=False))
    op.add_column("agent_configurations", sa.Column("builder_draft_id", sa.String(32), nullable=True))
    op.create_foreign_key("fk_config_builder", "agent_configurations", "agent_builder_drafts", ["builder_draft_id"], ["id"])
    op.create_table("builder_commands", *_common(),
        sa.Column("draft_id", sa.String(32), sa.ForeignKey("agent_builder_drafts.id"), nullable=False),
        sa.Column("operation_id", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("resulting_revision", sa.Integer(), nullable=False),
        sa.UniqueConstraint("draft_id", "operation_id", name="uq_builder_operation"))


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT 1 FROM agent_builder_drafts LIMIT 1")).first():
        raise RuntimeError("downgrade cannot preserve private builder evidence")
    op.drop_constraint("fk_config_builder", "agent_configurations", type_="foreignkey")
    op.drop_column("agent_configurations", "builder_draft_id")
    op.drop_table("builder_commands")
    op.drop_table("agent_builder_drafts")
    op.drop_column("memberships", "revision")
