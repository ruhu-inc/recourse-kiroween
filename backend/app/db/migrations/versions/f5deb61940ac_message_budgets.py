"""Sender message guards; do not infer historical ownership or owner approval.

Revision ID: f5deb61940ac
Revises: e4cda50839fb
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision: str = "f5deb61940ac"
down_revision: str | Sequence[str] | None = "e4cda50839fb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def timestamps() -> tuple[sa.Column[datetime], sa.Column[datetime]]:
    return (sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))


def upgrade() -> None:
    op.create_table("message_budget_epochs", sa.Column("id", sa.String(32), primary_key=True),
                    sa.Column("started_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("message_sender_guards",
                    sa.Column("agent_id", sa.String(32), sa.ForeignKey("agent_identities.id"), primary_key=True),
                    sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("message_budget_legacy_messages",
                    sa.Column("message_id", sa.String(32), sa.ForeignKey("agent_messages.id"), primary_key=True))
    op.create_table("message_budget_policies",
        sa.Column("scope_key", sa.String(96), primary_key=True),
        sa.Column("owner_user_id", sa.String(32), sa.ForeignKey("users.id")),
        sa.Column("owner_org_id", sa.String(32), sa.ForeignKey("organisations.id")),
        sa.Column("revision", sa.Integer(), nullable=False), *timestamps(),
        sa.CheckConstraint("(owner_user_id IS NOT NULL AND owner_org_id IS NULL AND scope_key = 'user:' || owner_user_id) OR (owner_org_id IS NOT NULL AND owner_user_id IS NULL AND scope_key = 'organisation:' || owner_org_id)", name="ck_message_budget_owner"),
        sa.CheckConstraint("revision > 0", name="ck_message_budget_revision"))
    op.create_table("message_budget_versions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("scope_key", sa.String(96), sa.ForeignKey("message_budget_policies.scope_key"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("actor_user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("client_operation_id", sa.String(128), nullable=False),
        sa.Column("max_messages", sa.Integer(), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("snapshot", sa.Text(), nullable=False), sa.Column("snapshot_hash", sa.String(64), nullable=False),
        *timestamps(),
        sa.UniqueConstraint("scope_key", "revision", name="uq_message_budget_version"),
        sa.UniqueConstraint("scope_key", "client_operation_id", name="uq_message_budget_operation"))
    op.create_table("message_allowances",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("scope_key", sa.String(96), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("max_messages", sa.Integer(), nullable=False), *timestamps(),
        sa.UniqueConstraint("scope_key", "period_start", name="uq_message_allowance"))
    op.create_table("message_admissions",
        sa.Column("message_id", sa.String(32), sa.ForeignKey("agent_messages.id"), primary_key=True),
        sa.Column("snapshot", sa.Text(), nullable=False), sa.Column("snapshot_hash", sa.String(64), nullable=False),
        *timestamps())
    op.create_table("message_admission_scopes",
        sa.Column("message_id", sa.String(32), sa.ForeignKey("message_admissions.message_id"), primary_key=True),
        sa.Column("allowance_id", sa.String(32), sa.ForeignKey("message_allowances.id"), primary_key=True),
        sa.Column("policy_version_id", sa.String(32), sa.ForeignKey("message_budget_versions.id")),
        sa.Column("max_messages", sa.Integer(), nullable=False))
    op.create_index("ix_message_admission_scopes_allowance_id", "message_admission_scopes", ["allowance_id"])


def downgrade() -> None:
    tables = ("message_admission_scopes", "message_admissions", "message_allowances",
              "message_budget_versions", "message_budget_policies", "message_budget_epochs", "message_sender_guards", "message_budget_legacy_messages")
    for table in tables:
        if op.get_bind().execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first():  # noqa: S608
            raise RuntimeError("downgrade cannot preserve message budget evidence")
    op.drop_index("ix_message_admission_scopes_allowance_id", table_name="message_admission_scopes")
    for table in tables:
        op.drop_table(table)
