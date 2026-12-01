"""Store evaluation runs and the history of verification decisions.

Evaluation evidence on an advisory category was typed in by an operator and
never checked against a stored run. `evaluation_runs` holds each run with its
case results; the server computes the run hash and gate results from them.

Verification decisions overwrote the record with no history. Each decision is
now appended to `verification_decisions`.

Revision ID: f3b9d2a6c815
Revises: 5d1f0c3a9b27
Create Date: 2026-12-01
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'f3b9d2a6c815'
down_revision: str | Sequence[str] | None = '5d1f0c3a9b27'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "evaluation_runs",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("run_hash", sa.String(length=64), nullable=False),
        sa.Column("dataset_hash", sa.String(length=64), nullable=False),
        sa.Column("pipeline_hash", sa.String(length=64), nullable=False),
        sa.Column("case_count", sa.Integer(), nullable=False),
        sa.Column("case_results", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("gate_results", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("recorded_by", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("run_hash", name="uq_evaluation_runs_run_hash"),
    )
    op.create_index("ix_evaluation_runs_pipeline_hash", "evaluation_runs", ["pipeline_hash"])

    op.create_table(
        "verification_decisions",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("verification_id", sa.String(length=32),
                  sa.ForeignKey("verifications.id"), nullable=False),
        sa.Column("profile_id", sa.String(length=32),
                  sa.ForeignKey("lawyer_profiles.id"), nullable=False),
        sa.Column("prior_state", sa.String(length=32), nullable=False),
        sa.Column("resulting_state", sa.String(length=32), nullable=False),
        sa.Column("decided_by_subject", sa.String(length=255), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("expires_at", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_verification_decisions_verification_id",
                    "verification_decisions", ["verification_id"])


def downgrade() -> None:
    op.drop_index("ix_verification_decisions_verification_id",
                  table_name="verification_decisions")
    op.drop_table("verification_decisions")
    op.drop_index("ix_evaluation_runs_pipeline_hash", table_name="evaluation_runs")
    op.drop_table("evaluation_runs")
