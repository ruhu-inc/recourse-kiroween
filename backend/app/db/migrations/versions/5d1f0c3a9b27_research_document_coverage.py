"""Whole-document reading for research: coverage per clause unit and stored
read windows (.kiro/drafts/research-quality Requirement 5).

Both tables hold unit references, pages and states only, never document text.

Revision ID: 5d1f0c3a9b27
Revises: 7eb1c93c7802
Create Date: 2026-12-01
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '5d1f0c3a9b27'
down_revision: str | Sequence[str] | None = '7eb1c93c7802'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATES = "state IN ('sent', 'read', 'partly_sent', 'not_read_budget', 'unreadable')"


def upgrade() -> None:
    op.create_table(
        'research_document_coverage',
        sa.Column('plan_id', sa.String(length=32), nullable=False),
        sa.Column('run_number', sa.Integer(), nullable=False),
        sa.Column('reading_version_id', sa.String(length=32), nullable=False),
        sa.Column('unit_ref', sa.String(length=64), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('first_page', sa.Integer(), nullable=True),
        sa.Column('last_page', sa.Integer(), nullable=True),
        sa.Column('state', sa.String(length=16), nullable=False),
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.CheckConstraint(_STATES, name='ck_research_document_coverage_state'),
        sa.ForeignKeyConstraint(['plan_id'], ['research_plans.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('plan_id', 'run_number', 'reading_version_id', 'unit_ref',
                            name='uq_research_document_coverage_unit'),
    )
    op.create_index(op.f('ix_research_document_coverage_plan_id'),
                    'research_document_coverage', ['plan_id'], unique=False)
    op.create_table(
        'research_read_windows',
        sa.Column('plan_id', sa.String(length=32), nullable=False),
        sa.Column('run_number', sa.Integer(), nullable=False),
        sa.Column('window_index', sa.Integer(), nullable=False),
        sa.Column('unit_refs', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('relevant', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('result_hash', sa.String(length=64), nullable=False),
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['plan_id'], ['research_plans.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('plan_id', 'run_number', 'window_index',
                            name='uq_research_read_window'),
    )
    op.create_index(op.f('ix_research_read_windows_plan_id'),
                    'research_read_windows', ['plan_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_research_read_windows_plan_id'), table_name='research_read_windows')
    op.drop_table('research_read_windows')
    op.drop_index(op.f('ix_research_document_coverage_plan_id'),
                  table_name='research_document_coverage')
    op.drop_table('research_document_coverage')
