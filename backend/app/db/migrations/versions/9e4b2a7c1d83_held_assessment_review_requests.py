"""held assessment review requests for exact reviewer handoff (RDA21)

Revision ID: 9e4b2a7c1d83
Revises: f2a9c4b8e107
Create Date: 2026-11-19 02:51:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "9e4b2a7c1d83"
down_revision: Union[str, Sequence[str], None] = "f2a9c4b8e107"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create held_assessment_review_requests table."""
    op.create_table(
        "held_assessment_review_requests",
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
        sa.Column("assessment_revision_id", sa.String(length=32), nullable=False),
        sa.Column("assessment_hash", sa.String(length=64), nullable=False),
        sa.Column("release_decision_hash", sa.String(length=64), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("owner_user_id", sa.String(length=32), nullable=False),
        sa.Column("recipient_agent_id", sa.String(length=32), nullable=True),
        sa.Column("evidence_hash", sa.String(length=64), nullable=False),
        sa.Column("reading_hash", sa.String(length=64), nullable=False),
        sa.Column("admission_decision_id", sa.String(length=64), nullable=True),
        sa.Column(
            "required_reviewer_scope",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("recheck_token", sa.String(length=64), nullable=False),
        sa.Column(
            "client_reduced_view",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("exact_reply_text", sa.Text(), nullable=False),
        sa.Column("exact_reply_hash", sa.String(length=64), nullable=False),
        sa.Column("assigned_reviewer_user_id", sa.String(length=32), nullable=True),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by_user_id", sa.String(length=32), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invalidation_reason", sa.String(length=128), nullable=True),
        sa.CheckConstraint(
            "state IN ('pending', 'approved', 'rejected', 'invalidated', 'expired')",
            name="ck_held_assessment_review_state",
        ),
        sa.ForeignKeyConstraint(["assessment_revision_id"], ["legal_assessment_revisions.id"]),
        sa.ForeignKeyConstraint(["assigned_reviewer_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["decided_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["recipient_agent_id"], ["agent_identities.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_held_review_matter_state",
        "held_assessment_review_requests",
        ["matter_id", "state"],
    )
    op.create_index(
        "ix_held_review_assessment",
        "held_assessment_review_requests",
        ["assessment_revision_id"],
    )


def downgrade() -> None:
    """Drop held_assessment_review_requests table."""
    op.drop_index("ix_held_review_assessment", table_name="held_assessment_review_requests")
    op.drop_index("ix_held_review_matter_state", table_name="held_assessment_review_requests")
    op.drop_table("held_assessment_review_requests")
