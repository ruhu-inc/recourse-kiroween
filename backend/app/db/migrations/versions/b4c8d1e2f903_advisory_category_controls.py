"""advisory category controls: typed evidence, qualified approvers and transition receipts

Revision ID: b4c8d1e2f903
Revises: d51ef4ffbdd5
Create Date: 2026-11-19 01:58:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b4c8d1e2f903"
down_revision: str | Sequence[str] | None = "a4f8c1d2e309"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column(
        "advisory_category_versions",
        "evaluation_evidence",
        existing_type=postgresql.JSONB(astext_type=sa.Text()),
        nullable=True,
        server_default=None,
    )
    op.execute(
        "UPDATE advisory_category_versions SET evaluation_evidence = NULL "
        "WHERE jsonb_typeof(evaluation_evidence) <> 'object'"
    )
    op.add_column(
        "advisory_category_versions",
        sa.Column("evaluation_evidence_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "advisory_category_versions",
        sa.Column("contract_family", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "advisory_category_versions",
        sa.Column(
            "supported_languages",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )
    op.add_column(
        "advisory_category_versions",
        sa.Column(
            "qualified_approvers",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )
    op.add_column(
        "advisory_category_versions",
        sa.Column("generator_version", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "advisory_category_versions",
        sa.Column("validator_version", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "advisory_category_versions",
        sa.Column("prompt_version", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "advisory_category_versions",
        sa.Column("producing_pipeline_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "advisory_category_versions",
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "advisory_category_versions",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.add_column(
        "advisory_category_approvals",
        sa.Column("evaluation_evidence_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "advisory_category_approvals",
        sa.Column(
            "verified_scope",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
    )

    op.create_table(
        "advisory_category_transition_receipts",
        sa.Column("category_version_id", sa.String(length=32), nullable=False),
        sa.Column("category_key", sa.String(length=64), nullable=False),
        sa.Column("category_version", sa.Integer(), nullable=False),
        sa.Column("prior_state", sa.String(length=24), nullable=False),
        sa.Column("resulting_state", sa.String(length=24), nullable=False),
        sa.Column("operator_user_id", sa.String(length=32), nullable=True),
        sa.Column(
            "roadmap_approval_record_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "qualified_approvers",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("category_hash", sa.String(length=64), nullable=False),
        sa.Column("evaluation_hash", sa.String(length=64), nullable=True),
        sa.Column("producing_pipeline_hash", sa.String(length=64), nullable=True),
        sa.Column("reason", sa.String(length=200), nullable=True),
        sa.Column("receipt_hash", sa.String(length=64), nullable=False),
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
        sa.CheckConstraint(
            "prior_state IN ('draft','approved_for_pilot','active','suspended','retired')",
            name="ck_advisory_receipt_prior_state",
        ),
        sa.CheckConstraint(
            "resulting_state IN ('draft','approved_for_pilot','active','suspended','retired')",
            name="ck_advisory_receipt_resulting_state",
        ),
        sa.ForeignKeyConstraint(["category_version_id"], ["advisory_category_versions.id"]),
        sa.ForeignKeyConstraint(["operator_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_advisory_receipt_category",
        "advisory_category_transition_receipts",
        ["category_version_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_advisory_category_transition_receipts_category_version_id"),
        "advisory_category_transition_receipts",
        ["category_version_id"],
        unique=False,
    )

    op.add_column(
        "advice_admission_decisions",
        sa.Column("generator_version", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "advice_admission_decisions",
        sa.Column("validator_version", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "advice_admission_decisions",
        sa.Column("prompt_version", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("advice_admission_decisions", "prompt_version")
    op.drop_column("advice_admission_decisions", "validator_version")
    op.drop_column("advice_admission_decisions", "generator_version")

    op.drop_index(
        op.f("ix_advisory_category_transition_receipts_category_version_id"),
        table_name="advisory_category_transition_receipts",
    )
    op.drop_index(
        "ix_advisory_receipt_category",
        table_name="advisory_category_transition_receipts",
    )
    op.drop_table("advisory_category_transition_receipts")

    op.drop_column("advisory_category_approvals", "verified_scope")
    op.drop_column("advisory_category_approvals", "evaluation_evidence_hash")

    op.drop_column("advisory_category_versions", "expires_at")
    op.drop_column("advisory_category_versions", "effective_at")
    op.drop_column("advisory_category_versions", "producing_pipeline_hash")
    op.drop_column("advisory_category_versions", "prompt_version")
    op.drop_column("advisory_category_versions", "validator_version")
    op.drop_column("advisory_category_versions", "generator_version")
    op.drop_column("advisory_category_versions", "qualified_approvers")
    op.drop_column("advisory_category_versions", "supported_languages")
    op.drop_column("advisory_category_versions", "contract_family")
    op.drop_column("advisory_category_versions", "evaluation_evidence_hash")
    op.execute(
        "UPDATE advisory_category_versions SET evaluation_evidence = '[]'::jsonb "
        "WHERE evaluation_evidence IS NULL"
    )
    op.alter_column(
        "advisory_category_versions",
        "evaluation_evidence",
        existing_type=postgresql.JSONB(astext_type=sa.Text()),
        nullable=False,
        server_default="[]",
    )
