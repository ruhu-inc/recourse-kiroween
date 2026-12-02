"""Stored draft and repair-round outputs, so a resumed research run doesn't repeat
a model call whose result is stored (.kiro/drafts/research-quality Requirement 6.4),
the other live issues that share a stored passage, and count-only metrics per run
(Requirement 8.1).

Revision ID: b7d3e5f1a204
Revises: c2e7b4a91f38
Create Date: 2026-12-02
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'b7d3e5f1a204'
down_revision: str | Sequence[str] | None = 'c2e7b4a91f38'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'evidence_snapshots',
        sa.Column('shared_issue_ids', postgresql.JSONB(astext_type=sa.Text()),
                  server_default='[]', nullable=False),
    )
    op.create_table(
        'research_model_outputs',
        sa.Column('plan_id', sa.String(length=32), nullable=False),
        sa.Column('run_number', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('input_hash', sa.String(length=64), nullable=False),
        sa.Column('output', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.CheckConstraint("kind IN ('draft', 'repair', 'window')",
                           name='ck_research_model_output_kind'),
        sa.ForeignKeyConstraint(['plan_id'], ['research_plans.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('plan_id', 'kind', 'input_hash', name='uq_research_model_output'),
    )
    op.create_index(op.f('ix_research_model_outputs_plan_id'), 'research_model_outputs',
                    ['plan_id'], unique=False)
    op.create_table(
        'research_run_metrics',
        sa.Column('plan_id', sa.String(length=32), nullable=False),
        sa.Column('run_number', sa.Integer(), nullable=False),
        sa.Column('outcome', sa.String(length=32), nullable=False),
        sa.Column('metrics', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['plan_id'], ['research_plans.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('plan_id', 'run_number', name='uq_research_run_metrics'),
    )
    op.create_index(op.f('ix_research_run_metrics_plan_id'), 'research_run_metrics',
                    ['plan_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_research_run_metrics_plan_id'), table_name='research_run_metrics')
    op.drop_table('research_run_metrics')
    op.drop_index(op.f('ix_research_model_outputs_plan_id'),
                  table_name='research_model_outputs')
    op.drop_table('research_model_outputs')
    op.drop_column('evidence_snapshots', 'shared_issue_ids')
