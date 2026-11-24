"""invite colleagues to a firm by email

Revision ID: b4f1c8e2a7d3
Revises: e7a2c9d41f30
Create Date: 2026-11-24 18:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'b4f1c8e2a7d3'
down_revision: str | Sequence[str] | None = 'e7a2c9d41f30'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'firm_invitations',
        sa.Column('id', sa.String(length=32), primary_key=True),
        sa.Column('organisation_id', sa.String(length=32), sa.ForeignKey('organisations.id'),
                  nullable=False),
        sa.Column('email', sa.String(length=320), nullable=False),
        sa.Column('permissions', sa.String(), nullable=False),
        sa.Column('state', sa.String(length=16), nullable=False),
        sa.Column('invited_by_user_id', sa.String(length=32), sa.ForeignKey('users.id'),
                  nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('send_count', sa.Integer(), server_default='0', nullable=False),
        sa.Column('last_send_error', sa.String(length=64), nullable=True),
        sa.Column('accepted_by_user_id', sa.String(length=32), sa.ForeignKey('users.id'),
                  nullable=True),
        sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.CheckConstraint("state IN ('pending', 'accepted', 'revoked')",
                           name='ck_firm_invitations_state'),
    )
    op.create_index('ix_firm_invitations_organisation_id', 'firm_invitations', ['organisation_id'])
    op.create_index('ix_firm_invitations_email', 'firm_invitations', ['email'])
    # One pending invitation per firm and email; a revoked or accepted one
    # does not block inviting the same person again.
    op.create_index('uq_firm_invitation_pending_email', 'firm_invitations',
                    ['organisation_id', 'email'], unique=True,
                    postgresql_where=sa.text("state = 'pending'"))


def downgrade() -> None:
    op.drop_index('uq_firm_invitation_pending_email', table_name='firm_invitations')
    op.drop_index('ix_firm_invitations_email', table_name='firm_invitations')
    op.drop_index('ix_firm_invitations_organisation_id', table_name='firm_invitations')
    op.drop_table('firm_invitations')
