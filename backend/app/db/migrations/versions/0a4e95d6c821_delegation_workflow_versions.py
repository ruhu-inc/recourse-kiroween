"""delegation workflow versions

Revision ID: 0a4e95d6c821
Revises: f7a6180c3e42
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0a4e95d6c821"
down_revision: str | Sequence[str] | None = "f7a6180c3e42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Preserve legacy configuration content and hashes. No owner policy or
    # approval is inferred from the earlier action-mode map.
    for name, kind, default in (
        ("policy_revision", sa.Integer(), "0"), ("policy_hash", sa.String(64), ""),
        ("workflow_hash", sa.String(64), ""),
    ):
        op.add_column("agent_configurations", sa.Column(
            name, kind, nullable=False, server_default=default,
        ))
        op.alter_column("agent_configurations", name, server_default=None)
    op.create_table(
        "agent_workflow_versions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("config_id", sa.String(32), sa.ForeignKey("agent_configurations.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_by_user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("configuration_base_hash", sa.String(64), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("definition", sa.Text(), nullable=False),
        sa.UniqueConstraint("config_id", "version", name="uq_workflow_config_version"),
    )
    op.create_table(
        "delegation_policy_versions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("config_id", sa.String(32), sa.ForeignKey("agent_configurations.id"), nullable=False),
        sa.Column("workflow_version_id", sa.String(32),
                  sa.ForeignKey("agent_workflow_versions.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_by_user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("owner_principal_key", sa.String(96), nullable=False),
        sa.Column("agent_id", sa.String(32), sa.ForeignKey("agent_identities.id"), nullable=False),
        sa.Column("configuration_base_hash", sa.String(64), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("definition", sa.Text(), nullable=False),
        sa.Column("operation_id", sa.String(128), nullable=False),
        sa.Column("operation_hash", sa.String(64), nullable=False),
        sa.UniqueConstraint("config_id", "version", name="uq_policy_config_version"),
        sa.UniqueConstraint("config_id", "operation_id", name="uq_policy_operation"),
    )


def downgrade() -> None:
    op.drop_table("delegation_policy_versions")
    op.drop_table("agent_workflow_versions")
    for name in ("workflow_hash", "policy_hash", "policy_revision"):
        op.drop_column("agent_configurations", name)
