"""firm handles and verified firm domains (handles phase 2)

Revision ID: d8f3b2c6a710
Revises: c7e2a9d4b501
Create Date: 2026-11-14 10:00:00.000000

A firm handle is an `agent_handles` row that names an organisation instead of
a profile, so agents and firms share one skeleton index. `firm_domains` holds
the domains a firm has shown it controls through DNS.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd8f3b2c6a710'
down_revision: Union[str, Sequence[str], None] = 'c7e2a9d4b501'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('organisations', sa.Column('handle_renamed_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('agent_handles', sa.Column(
        'organisation_id', sa.String(length=32), sa.ForeignKey('organisations.id'), nullable=True))
    op.drop_constraint('ck_agent_handles_owner', 'agent_handles', type_='check')
    op.create_check_constraint(
        'ck_agent_handles_owner', 'agent_handles',
        "state = 'reserved' OR ((profile_id IS NULL) <> (organisation_id IS NULL))")
    op.create_index('ix_agent_handles_organisation_id', 'agent_handles', ['organisation_id'])
    op.create_index('uq_agent_handles_active_organisation', 'agent_handles', ['organisation_id'],
                    unique=True, postgresql_where=sa.text("state = 'active'"))
    op.create_index('uq_agent_handles_pending_organisation', 'agent_handles', ['organisation_id'],
                    unique=True, postgresql_where=sa.text("state = 'pending'"))

    op.create_table(
        'firm_domains',
        sa.Column('id', sa.String(length=32), primary_key=True),
        sa.Column('organisation_id', sa.String(length=32), sa.ForeignKey('organisations.id'), nullable=False),
        sa.Column('domain', sa.String(length=253), nullable=False),
        sa.Column('token', sa.String(length=64), nullable=False),
        sa.Column('state', sa.String(length=16), nullable=False, server_default='pending'),
        sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('checked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('next_check_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('failed_checks', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('last_result', sa.String(length=64), nullable=True),
        sa.Column('created_by_user_id', sa.String(length=32), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False, server_default='1'),
        sa.CheckConstraint("state IN ('pending', 'verified', 'lapsed', 'removed')", name='ck_firm_domains_state'),
        sa.CheckConstraint("failed_checks >= 0", name='ck_firm_domains_failed_checks'),
    )
    op.create_index('ix_firm_domains_organisation_id', 'firm_domains', ['organisation_id'])
    op.create_index('uq_firm_domains_verified_domain', 'firm_domains', ['domain'], unique=True,
                    postgresql_where=sa.text("state = 'verified'"))
    op.create_index('uq_firm_domains_firm_domain', 'firm_domains', ['organisation_id', 'domain'],
                    unique=True, postgresql_where=sa.text("state <> 'removed'"))
    op.create_index('ix_firm_domains_due', 'firm_domains', ['next_check_at'],
                    postgresql_where=sa.text("state = 'verified'"))


def downgrade() -> None:
    op.drop_index('ix_firm_domains_due', table_name='firm_domains')
    op.drop_index('uq_firm_domains_firm_domain', table_name='firm_domains')
    op.drop_index('uq_firm_domains_verified_domain', table_name='firm_domains')
    op.drop_index('ix_firm_domains_organisation_id', table_name='firm_domains')
    op.drop_table('firm_domains')
    # Firm handles cannot survive without the column; agent handles are kept.
    op.execute("DELETE FROM agent_handles WHERE organisation_id IS NOT NULL")
    op.drop_index('uq_agent_handles_pending_organisation', table_name='agent_handles')
    op.drop_index('uq_agent_handles_active_organisation', table_name='agent_handles')
    op.drop_index('ix_agent_handles_organisation_id', table_name='agent_handles')
    op.drop_constraint('ck_agent_handles_owner', 'agent_handles', type_='check')
    op.create_check_constraint(
        'ck_agent_handles_owner', 'agent_handles', "state = 'reserved' OR profile_id IS NOT NULL")
    op.drop_column('agent_handles', 'organisation_id')
    op.drop_column('organisations', 'handle_renamed_at')
