"""guest chat: guest accounts with expiry and a hashed network for the session cap

Revision ID: d4aa23691200
Revises: b4f1c8e2a7d3
Create Date: 2026-11-25 12:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'd4aa23691200'
down_revision: str | Sequence[str] | None = 'b4f1c8e2a7d3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Existing accounts are not guests.
    op.add_column('users', sa.Column('is_guest', sa.Boolean(), server_default='false',
                                     nullable=False))
    op.add_column('users', sa.Column('guest_subject', sa.String(length=64), nullable=True))
    op.add_column('users', sa.Column('guest_expires_at', sa.DateTime(timezone=True),
                                     nullable=True))
    # A keyed hash of the client network address, never the address itself.
    op.add_column('users', sa.Column('guest_network_hash', sa.String(length=64), nullable=True))
    op.create_index('uq_users_guest_subject', 'users', ['guest_subject'], unique=True,
                    postgresql_where=sa.text('guest_subject IS NOT NULL'))
    op.create_index('ix_users_guest_network', 'users', ['guest_network_hash', 'created_at'],
                    postgresql_where=sa.text('guest_network_hash IS NOT NULL'))
    op.create_index('ix_users_guest_expiry', 'users', ['guest_expires_at'],
                    postgresql_where=sa.text('is_guest'))


def downgrade() -> None:
    op.drop_index('ix_users_guest_expiry', table_name='users')
    op.drop_index('ix_users_guest_network', table_name='users')
    op.drop_index('uq_users_guest_subject', table_name='users')
    op.drop_column('users', 'guest_network_hash')
    op.drop_column('users', 'guest_expires_at')
    op.drop_column('users', 'guest_subject')
    op.drop_column('users', 'is_guest')
