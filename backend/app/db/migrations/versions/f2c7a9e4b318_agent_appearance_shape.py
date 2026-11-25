"""Allow the agent look's shape in agent_identities.appearance.

The app stores the look as `style:color:shape`, but the check constraint from
e7a2c9d41f30 allowed only `style:color`, so every save failed. Two-part values
stay valid for looks saved before the shape existed.

Revision ID: f2c7a9e4b318
Revises: d4aa23691200
Create Date: 2026-11-25
"""
from collections.abc import Sequence

from alembic import op

revision: str = 'f2c7a9e4b318'
down_revision: str | Sequence[str] | None = 'd4aa23691200'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint('ck_agent_identities_appearance', 'agent_identities', type_='check')
    op.create_check_constraint(
        'ck_agent_identities_appearance', 'agent_identities',
        "appearance IS NULL OR appearance ~ '^[a-z]+:[a-z]+(:[a-z]+)?$'")


def downgrade() -> None:
    # Three-part looks cannot satisfy the old rule: drop their shape first.
    op.execute("UPDATE agent_identities "
               "SET appearance = split_part(appearance, ':', 1) || ':' "
               "|| split_part(appearance, ':', 2) "
               "WHERE appearance ~ '^[a-z]+:[a-z]+:[a-z]+$'")
    op.drop_constraint('ck_agent_identities_appearance', 'agent_identities', type_='check')
    op.create_check_constraint(
        'ck_agent_identities_appearance', 'agent_identities',
        "appearance IS NULL OR appearance ~ '^[a-z]+:[a-z]+$'")
