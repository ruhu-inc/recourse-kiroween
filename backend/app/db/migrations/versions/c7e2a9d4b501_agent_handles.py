"""agent handles for professional agents (docs/14)

Revision ID: c7e2a9d4b501
Revises: b3d41f6e2a10
Create Date: 2026-11-11 14:00:00.000000

"""
from datetime import datetime, timedelta, timezone
from typing import Any, Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c7e2a9d4b501'
down_revision: Union[str, Sequence[str], None] = 'b3d41f6e2a10'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_HOLDING = "state IN ('pending', 'active', 'previous', 'reserved')"


def upgrade() -> None:
    op.add_column('lawyer_profiles', sa.Column('handle_renamed_at', sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        'agent_handles',
        sa.Column('handle', sa.String(length=30), primary_key=True),
        sa.Column('skeleton', sa.String(length=30), nullable=False),
        sa.Column('profile_id', sa.String(length=32), sa.ForeignKey('lawyer_profiles.id'), nullable=True),
        sa.Column('owner_user_id', sa.String(length=32), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('state', sa.String(length=16), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False, server_default='1'),
        sa.CheckConstraint("handle ~ '^[a-z](?:[a-z0-9]|-(?=[a-z0-9])){2,29}$'", name='ck_agent_handles_format'),
        sa.CheckConstraint("state IN ('pending', 'active', 'previous', 'released', 'reserved')",
                           name='ck_agent_handles_state'),
        sa.CheckConstraint("state = 'reserved' OR profile_id IS NOT NULL", name='ck_agent_handles_owner'),
    )
    op.create_index('ix_agent_handles_profile_id', 'agent_handles', ['profile_id'])
    op.create_index('uq_agent_handles_skeleton', 'agent_handles', ['skeleton'], unique=True,
                    postgresql_where=sa.text(_HOLDING))
    op.create_index('uq_agent_handles_active_profile', 'agent_handles', ['profile_id'], unique=True,
                    postgresql_where=sa.text("state = 'active'"))
    op.create_index('uq_agent_handles_pending_profile', 'agent_handles', ['profile_id'], unique=True,
                    postgresql_where=sa.text("state = 'pending'"))
    _backfill()


def _backfill() -> None:
    """Every existing profile gets a handle through the same rules a person
    would meet: published agents an active one, drafts a pending one they can
    change freely. The first rename after this is not limited (renamed_at is
    null)."""
    from app.services import handles

    conn = op.get_bind()
    profiles: Sequence[Any] = conn.execute(sa.text(
        "SELECT id, owner_user_id, display_name, jurisdictions, practice_areas, publication_state "
        "FROM lawyer_profiles ORDER BY created_at, id")).all()
    used: set[str] = set()
    expires = datetime.now(timezone.utc) + timedelta(days=30)
    for pid, owner, name, places, areas, state in profiles:
        stems = handles.suggestions(name or "", jurisdictions=[p for p in (places or "").split(",") if p],
                                    practice_areas=[a for a in (areas or "").split(",") if a])
        stems = stems or ["agent-" + pid[:8].lower()]
        chosen = None
        for stem in stems:
            for candidate in [stem] + [handles.numbered(stem, n) for n in range(2, 100)]:
                try:
                    candidate = handles.validate(candidate)
                except handles.HandleError:
                    continue
                if handles.skeleton(candidate) not in used:
                    chosen = candidate
                    break
            if chosen:
                break
        if chosen is None:
            continue
        used.add(handles.skeleton(chosen))
        published = state == "published"
        conn.execute(sa.text(
            "INSERT INTO agent_handles (handle, skeleton, profile_id, owner_user_id, state, expires_at) "
            "VALUES (:h, :s, :p, :o, :st, :e)"),
            {"h": chosen, "s": handles.skeleton(chosen), "p": pid, "o": owner,
             "st": "active" if published else "pending", "e": None if published else expires})


def downgrade() -> None:
    op.drop_index('uq_agent_handles_pending_profile', table_name='agent_handles')
    op.drop_index('uq_agent_handles_active_profile', table_name='agent_handles')
    op.drop_index('uq_agent_handles_skeleton', table_name='agent_handles')
    op.drop_index('ix_agent_handles_profile_id', table_name='agent_handles')
    op.drop_table('agent_handles')
    op.drop_column('lawyer_profiles', 'handle_renamed_at')
