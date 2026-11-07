"""Owner budget instructions and actual admission references, without inferred approval.

Revision ID: c2abe38617d9
Revises: b19ad27506c8
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision: str = "c2abe38617d9"
down_revision: str | Sequence[str] | None = "b19ad27506c8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def timestamps() -> tuple[sa.Column[datetime], sa.Column[datetime]]:
    return (
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def upgrade() -> None:
    op.create_table(
        "model_budget_policies",
        sa.Column("scope_key", sa.String(96), primary_key=True),
        sa.Column("owner_user_id", sa.String(32), sa.ForeignKey("users.id")),
        sa.Column("owner_org_id", sa.String(32), sa.ForeignKey("organisations.id")),
        sa.Column("revision", sa.Integer(), nullable=False),
        *timestamps(),
        sa.CheckConstraint(
            "(owner_user_id IS NOT NULL AND owner_org_id IS NULL "
            "AND scope_key = 'user:' || owner_user_id) OR "
            "(owner_org_id IS NOT NULL AND owner_user_id IS NULL "
            "AND scope_key = 'organisation:' || owner_org_id)",
            name="ck_budget_policy_owner",
        ),
        sa.CheckConstraint("revision > 0", name="ck_budget_policy_revision"),
    )
    op.create_table(
        "model_budget_policy_versions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "scope_key",
            sa.String(96),
            sa.ForeignKey("model_budget_policies.scope_key"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("actor_user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("client_operation_id", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("max_tokens", sa.BigInteger(), nullable=False),
        sa.Column("max_cost_usd_nanos", sa.BigInteger(), nullable=False),
        sa.Column("authority_snapshot", sa.Text(), nullable=False),
        sa.Column("authority_hash", sa.String(64), nullable=False),
        sa.Column("policy_snapshot", sa.Text(), nullable=False),
        sa.Column("policy_hash", sa.String(64), nullable=False),
        *timestamps(),
        sa.UniqueConstraint("scope_key", "revision", name="uq_budget_policy_version"),
        sa.UniqueConstraint("scope_key", "client_operation_id", name="uq_budget_policy_operation"),
    )
    op.create_table(
        "model_call_budget_policies",
        sa.Column("call_id", sa.String(32), sa.ForeignKey("model_calls.id"), primary_key=True),
        sa.Column("scope_key", sa.String(96), primary_key=True),
        sa.Column(
            "policy_version_id",
            sa.String(32),
            sa.ForeignKey("model_budget_policy_versions.id"),
            nullable=False,
        ),
        sa.Column("max_tokens", sa.BigInteger(), nullable=False),
        sa.Column("max_cost_usd_nanos", sa.BigInteger(), nullable=False),
        sa.Column("snapshot", sa.Text(), nullable=False),
        sa.Column("snapshot_hash", sa.String(64), nullable=False),
    )


def downgrade() -> None:
    for table in (
        "model_call_budget_policies",
        "model_budget_policy_versions",
        "model_budget_policies",
    ):
        if op.get_bind().execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first():  # noqa: S608
            raise RuntimeError("downgrade cannot preserve owner budget evidence")
    op.drop_table("model_call_budget_policies")
    op.drop_table("model_budget_policy_versions")
    op.drop_table("model_budget_policies")
