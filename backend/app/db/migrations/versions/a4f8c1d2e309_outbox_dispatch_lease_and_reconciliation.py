"""outbox dispatch lease and reconciliation

Revision ID: a4f8c1d2e309
Revises: d51ef4ffbdd5
Create Date: 2026-11-19 01:44:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a4f8c1d2e309"
down_revision: Union[str, Sequence[str], None] = "c3b7a9e1d402"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add fenced dispatch lease, action identity, receipt and wake state to outbox_events."""
    op.add_column(
        "outbox_events",
        sa.Column("lease_token", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "outbox_events",
        sa.Column("revision", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "outbox_events",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "outbox_events",
        sa.Column("action_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "outbox_events",
        sa.Column("dispatch_identity", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "outbox_events",
        sa.Column("receipt", sa.Text(), nullable=True),
    )
    op.add_column(
        "outbox_events",
        sa.Column("receipt_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "outbox_events",
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "outbox_events",
        sa.Column("last_error", sa.Text(), nullable=True),
    )
    op.add_column(
        "outbox_events",
        sa.Column("reconciliation_reason", sa.Text(), nullable=True),
    )
    op.add_column(
        "outbox_events",
        sa.Column("dispatch_seq", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "outbox_events",
        sa.Column("dispatch_attempts", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "outbox_events",
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "outbox_events",
        sa.Column("dispatch_error", sa.Text(), nullable=True),
    )
    op.create_check_constraint(
        "ck_outbox_status",
        "outbox_events",
        "status IN ('pending', 'paused', 'dispatching', "
        "'reconciliation_required', 'delivered', 'failed', 'cancelled')",
    )
    op.create_index("ix_outbox_events_status", "outbox_events", ["status"], unique=False)
    op.create_index(
        "uq_outbox_dispatch_identity",
        "outbox_events",
        ["dispatch_identity"],
        unique=True,
        postgresql_where=sa.text("dispatch_identity IS NOT NULL"),
    )


def downgrade() -> None:
    """Remove outbox dispatch lease, receipt and wake state columns."""
    op.drop_index("uq_outbox_dispatch_identity", table_name="outbox_events")
    op.drop_index("ix_outbox_events_status", table_name="outbox_events")
    op.drop_constraint("ck_outbox_status", "outbox_events", type_="check")
    op.drop_column("outbox_events", "dispatch_error")
    op.drop_column("outbox_events", "dispatched_at")
    op.drop_column("outbox_events", "dispatch_attempts")
    op.drop_column("outbox_events", "dispatch_seq")
    op.drop_column("outbox_events", "reconciliation_reason")
    op.drop_column("outbox_events", "last_error")
    op.drop_column("outbox_events", "acknowledged_at")
    op.drop_column("outbox_events", "receipt_hash")
    op.drop_column("outbox_events", "receipt")
    op.drop_column("outbox_events", "dispatch_identity")
    op.drop_column("outbox_events", "action_hash")
    op.drop_column("outbox_events", "lease_expires_at")
    op.drop_column("outbox_events", "revision")
    op.drop_column("outbox_events", "lease_token")
