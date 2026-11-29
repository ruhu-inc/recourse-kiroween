"""a private handle for every person (D54)

Revision ID: e5b9a3c4d812
Revises: c4e8b2f71a90
Create Date: 2026-11-29 12:00:00.000000

A person's own handle is an `agent_handles` row that names an account, so
people, agents and firms share one skeleton index and one rule set. It is
active or previous, never pending, and resolves for nobody
(identity-and-organisations Requirement 22). Accounts get their handle on
first use, so no rows are created here.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e5b9a3c4d812'
down_revision: Union[str, Sequence[str], None] = 'c4e8b2f71a90'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('handle_renamed_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('agent_handles', sa.Column(
        'account_user_id', sa.String(length=32), sa.ForeignKey('users.id'), nullable=True))
    op.drop_constraint('ck_agent_handles_owner', 'agent_handles', type_='check')
    op.create_check_constraint(
        'ck_agent_handles_owner', 'agent_handles',
        "state = 'reserved' OR ((profile_id IS NOT NULL)::int"
        " + (organisation_id IS NOT NULL)::int + (account_user_id IS NOT NULL)::int) = 1")
    op.create_check_constraint(
        'ck_agent_handles_account_state', 'agent_handles',
        "account_user_id IS NULL OR state IN ('active', 'previous')")
    op.create_index('ix_agent_handles_account_user_id', 'agent_handles', ['account_user_id'])
    op.create_index('uq_agent_handles_active_account', 'agent_handles', ['account_user_id'],
                    unique=True, postgresql_where=sa.text("state = 'active'"))


def downgrade() -> None:
    # Person handles cannot survive without the column; agent and firm handles are kept.
    op.execute("DELETE FROM agent_handles WHERE account_user_id IS NOT NULL")
    op.drop_index('uq_agent_handles_active_account', table_name='agent_handles')
    op.drop_index('ix_agent_handles_account_user_id', table_name='agent_handles')
    op.drop_constraint('ck_agent_handles_account_state', 'agent_handles', type_='check')
    op.drop_constraint('ck_agent_handles_owner', 'agent_handles', type_='check')
    op.create_check_constraint(
        'ck_agent_handles_owner', 'agent_handles',
        "state = 'reserved' OR ((profile_id IS NULL) <> (organisation_id IS NULL))")
    op.drop_column('agent_handles', 'account_user_id')
    op.drop_column('users', 'handle_renamed_at')
