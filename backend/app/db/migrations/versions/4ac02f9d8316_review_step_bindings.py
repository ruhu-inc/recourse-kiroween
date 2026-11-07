"""review input bindings and application step references

Revision ID: 4ac02f9d8316
Revises: 3f9ac5d82710
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "4ac02f9d8316"
down_revision: str | Sequence[str] | None = "3f9ac5d82710"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Legacy reviews have no proven generation-time bindings; leave them unknown.
    for column in (
        sa.Column("configuration_hash", sa.String(64), nullable=True),
        sa.Column("input_hash", sa.String(64), nullable=True),
        sa.Column("scope_jurisdiction", sa.String(64), nullable=True),
        sa.Column("scope_category", sa.String(128), nullable=True),
    ):
        op.add_column("human_reviews", column)
    op.add_column("application_step_commits", sa.Column("review_id", sa.String(32), nullable=True))
    op.create_foreign_key("fk_step_review", "application_step_commits", "human_reviews",
                          ["review_id"], ["id"])
    op.create_index("ix_application_step_commits_review_id", "application_step_commits", ["review_id"])
    op.create_check_constraint("ck_step_origin", "application_step_commits",
                               "job_id IS NULL OR review_id IS NULL")


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT 1 FROM application_step_commits WHERE review_id IS NOT NULL LIMIT 1")).first():
        raise RuntimeError("downgrade cannot preserve recorded review decisions")
    if op.get_bind().execute(sa.text("SELECT 1 FROM human_reviews WHERE configuration_hash IS NOT NULL OR input_hash IS NOT NULL OR scope_jurisdiction IS NOT NULL OR scope_category IS NOT NULL LIMIT 1")).first():
        raise RuntimeError("downgrade cannot preserve review input bindings")
    op.drop_index("ix_application_step_commits_review_id", table_name="application_step_commits")
    op.drop_constraint("ck_step_origin", "application_step_commits", type_="check")
    op.drop_constraint("fk_step_review", "application_step_commits", type_="foreignkey")
    op.drop_column("application_step_commits", "review_id")
    for name in ("scope_category", "scope_jurisdiction", "input_hash", "configuration_hash"):
        op.drop_column("human_reviews", name)
