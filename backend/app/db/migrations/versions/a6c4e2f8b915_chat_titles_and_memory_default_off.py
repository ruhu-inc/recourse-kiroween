"""chat titles, and cross-chat memory off by default

Revision ID: a6c4e2f8b915
Revises: d4e2a7c9b513
Create Date: 2026-12-03 12:00:00.000000

Two small changes from the 2 December manual test:

* A9: people can rename a chat. The name is the owner's own and lives in
  `inquiries.title`, apart from `topic`, which travels with requests to lawyers
  and is bound into consent and conflict checks.
* A10: using what a person says about themselves across chats is off until
  they turn it on. Accounts that already exist keep what they had: those
  without a stored choice had it on, so they are given a row saying so.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'a6c4e2f8b915'
down_revision: str | Sequence[str] | None = 'd4e2a7c9b513'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('inquiries', sa.Column('title', sa.String(length=120), nullable=True))
    # Keep today's behaviour for every existing person (no row meant "on").
    op.execute(
        "INSERT INTO memory_preferences (user_id, cross_session_preferences_enabled,"
        " created_at, updated_at)"
        " SELECT u.id, true, now(), now() FROM users u"
        " WHERE NOT EXISTS (SELECT 1 FROM memory_preferences p WHERE p.user_id = u.id)"
    )
    op.alter_column('memory_preferences', 'cross_session_preferences_enabled',
                    server_default=sa.text('false'))


def downgrade() -> None:
    op.alter_column('memory_preferences', 'cross_session_preferences_enabled',
                    server_default=sa.text('true'))
    op.drop_column('inquiries', 'title')
