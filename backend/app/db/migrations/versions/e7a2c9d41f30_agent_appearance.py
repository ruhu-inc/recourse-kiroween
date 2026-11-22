"""how a personal agent looks to its owner

Revision ID: e7a2c9d41f30
Revises: d1e5b7c8a905
Create Date: 2026-11-22 12:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'e7a2c9d41f30'
down_revision: str | Sequence[str] | None = 'd1e5b7c8a905'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Existing agents keep the default look (null). The API validates the
    # "style:color" pair; the check only keeps the stored shape well-formed.
    op.add_column('agent_identities', sa.Column('appearance', sa.String(length=32), nullable=True))
    op.create_check_constraint(
        'ck_agent_identities_appearance', 'agent_identities',
        "appearance IS NULL OR appearance ~ '^[a-z]+:[a-z]+$'")


def downgrade() -> None:
    op.drop_constraint('ck_agent_identities_appearance', 'agent_identities', type_='check')
    op.drop_column('agent_identities', 'appearance')
