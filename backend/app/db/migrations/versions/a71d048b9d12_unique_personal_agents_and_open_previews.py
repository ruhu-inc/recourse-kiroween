"""unique personal agents and open previews

Revision ID: a71d048b9d12
Revises: fe9a45be6eec
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a71d048b9d12"
down_revision: str | Sequence[str] | None = "fe9a45be6eec"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Do not silently delete or merge identities with existing matter history.
    duplicate = op.get_bind().execute(sa.text(
        "SELECT owner_user_id FROM agent_identities "
        "WHERE agent_type = 'personal' AND owner_user_id IS NOT NULL "
        "GROUP BY owner_user_id HAVING count(*) > 1 LIMIT 1"
    )).first()
    if duplicate is not None:
        raise RuntimeError(
            "Duplicate personal agents require an explicit identity/history repair "
            "before applying uq_personal_agent_owner"
        )
    op.create_index(
        "uq_personal_agent_owner", "agent_identities", ["owner_user_id"], unique=True,
        postgresql_where=sa.text("agent_type = 'personal' AND owner_user_id IS NOT NULL"),
    )
    # Identical legacy previews are interchangeable; keep the newest open one.
    op.execute(sa.text(
        "WITH ranked AS (SELECT id, row_number() OVER ("
        "PARTITION BY grantor_user_id, preview_hash ORDER BY created_at DESC, id DESC"
        ") AS n FROM mandate_previews WHERE state = 'open') "
        "UPDATE mandate_previews SET state = 'stale' "
        "WHERE id IN (SELECT id FROM ranked WHERE n > 1)"
    ))
    op.create_index(
        "uq_open_preview_hash", "mandate_previews", ["grantor_user_id", "preview_hash"],
        unique=True, postgresql_where=sa.text("state = 'open'"),
    )


def downgrade() -> None:
    op.drop_index("uq_open_preview_hash", table_name="mandate_previews")
    op.drop_index("uq_personal_agent_owner", table_name="agent_identities")
