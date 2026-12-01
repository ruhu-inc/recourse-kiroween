"""Research quality tables and columns: requested items, support verdicts,
issue origin, repair/support counters and count-only metrics
(.kiro/drafts/research-quality Requirements 1, 2, 3, 4, 6, 8).

Revision ID: 8a4c6e1f2d90
Revises: f3b9d2a6c815
Create Date: 2026-12-01
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '8a4c6e1f2d90'
down_revision: str | Sequence[str] | None = 'f3b9d2a6c815'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_VERDICTS = "verdict IN ('supported', 'not_supported', 'unclear', 'unchecked')"


def upgrade() -> None:
    op.add_column(
        'research_plans',
        sa.Column('repair_rounds_used', sa.Integer(), server_default='0', nullable=False),
    )
    op.add_column(
        'research_plans',
        sa.Column('support_calls_used', sa.Integer(), server_default='0', nullable=False),
    )
    op.add_column(
        'research_plans',
        sa.Column('metrics', postgresql.JSONB(astext_type=sa.Text()),
                  server_default='{}', nullable=False),
    )
    op.add_column(
        'research_issues',
        sa.Column('origin', sa.String(length=16), server_default='planner', nullable=False),
    )
    op.create_table(
        'research_requested_items',
        sa.Column('plan_id', sa.String(length=32), nullable=False),
        sa.Column('key', sa.String(length=32), nullable=False),
        sa.Column('text', sa.String(length=300), nullable=False),
        sa.Column('issue_keys', postgresql.JSONB(astext_type=sa.Text()),
                  server_default='[]', nullable=False),
        sa.Column('disposition', sa.String(length=24), nullable=True),
        sa.Column('reason', sa.String(length=128), nullable=True),
        sa.Column('refused', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['plan_id'], ['research_plans.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('plan_id', 'key', name='uq_research_requested_item_key'),
    )
    op.create_index(op.f('ix_research_requested_items_plan_id'),
                    'research_requested_items', ['plan_id'], unique=False)
    op.create_table(
        'research_support_verdicts',
        sa.Column('plan_id', sa.String(length=32), nullable=False),
        sa.Column('run_number', sa.Integer(), nullable=False),
        sa.Column('finding_key', sa.String(length=64), nullable=False),
        sa.Column('citation_ref', sa.String(length=256), nullable=False),
        sa.Column('passage_hash', sa.String(length=64), nullable=False),
        sa.Column('statement_hash', sa.String(length=64), nullable=False),
        sa.Column('verdict', sa.String(length=24), nullable=False),
        sa.Column('missing_condition', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('reason', sa.String(length=200), nullable=True),
        sa.Column('model', sa.String(length=128), nullable=True),
        sa.Column('checked_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.CheckConstraint(_VERDICTS, name='ck_research_support_verdict_value'),
        sa.ForeignKeyConstraint(['plan_id'], ['research_plans.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'plan_id', 'run_number', 'finding_key', 'citation_ref',
            'passage_hash', 'statement_hash',
            name='uq_research_support_verdict_key',
        ),
    )
    op.create_index(op.f('ix_research_support_verdicts_plan_id'),
                    'research_support_verdicts', ['plan_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_research_support_verdicts_plan_id'),
                  table_name='research_support_verdicts')
    op.drop_table('research_support_verdicts')
    op.drop_index(op.f('ix_research_requested_items_plan_id'),
                  table_name='research_requested_items')
    op.drop_table('research_requested_items')
    op.drop_column('research_issues', 'origin')
    op.drop_column('research_plans', 'metrics')
    op.drop_column('research_plans', 'support_calls_used')
    op.drop_column('research_plans', 'repair_rounds_used')
