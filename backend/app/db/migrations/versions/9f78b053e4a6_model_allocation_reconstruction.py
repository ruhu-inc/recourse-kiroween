"""Historical allocation attestations; no inferred owners or scope grants.

Revision ID: 9f78b053e4a6
Revises: 8e67af42d395
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9f78b053e4a6"
down_revision: str | Sequence[str] | None = "8e67af42d395"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "model_allocation_reconstructions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("call_id", sa.String(32), sa.ForeignKey("model_calls.id"), nullable=False),
        sa.Column("resolved_by_user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("receipt_snapshot_hash", sa.String(64), nullable=False),
        sa.Column("evidence_reference", sa.String(256), nullable=False),
        sa.Column("evidence_sha256", sa.String(64), nullable=False),
        sa.Column("scope_snapshot", sa.Text(), nullable=False),
        sa.Column("scope_snapshot_hash", sa.String(64), nullable=False),
        sa.Column("tokens_reserved", sa.BigInteger(), nullable=False),
        sa.Column("cost_reserved_usd_nanos", sa.BigInteger(), nullable=False),
        sa.Column("tokens_accounted", sa.BigInteger(), nullable=False),
        sa.Column("cost_accounted_usd_nanos", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("call_id", name="uq_model_allocation_reconstruction"),
    )


def downgrade() -> None:
    if (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT 1 FROM model_allocation_reconstructions LIMIT 1",
            )
        )
        .first()
    ):
        raise RuntimeError("downgrade cannot preserve allocation reconstruction evidence")
    op.drop_table("model_allocation_reconstructions")
