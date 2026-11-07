"""Align the existing builder-profile unique constraint with model metadata.

Revision ID: 5e2d16f407ab
Revises: 4cd062e9317a
"""
from alembic import op

revision = "5e2d16f407ab"
down_revision = "4cd062e9317a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE agent_builder_drafts RENAME CONSTRAINT "
        "agent_builder_drafts_profile_id_key TO uq_builder_profile"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE agent_builder_drafts RENAME CONSTRAINT "
        "uq_builder_profile TO agent_builder_drafts_profile_id_key"
    )
