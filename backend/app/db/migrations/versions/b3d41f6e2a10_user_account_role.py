"""user account role chosen after sign-up

Revision ID: b3d41f6e2a10
Revises: a82cfb907a65
Create Date: 2026-11-11 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b3d41f6e2a10'
down_revision: Union[str, Sequence[str], None] = 'a82cfb907a65'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Existing accounts keep no recorded choice: the app infers it from what
    # they already have, and never assumes anyone is a professional.
    op.add_column('users', sa.Column('account_role', sa.String(length=16), nullable=True))
    op.create_check_constraint(
        'ck_users_account_role', 'users',
        "account_role IS NULL OR account_role IN ('personal', 'professional')")


def downgrade() -> None:
    op.drop_constraint('ck_users_account_role', 'users', type_='check')
    op.drop_column('users', 'account_role')
