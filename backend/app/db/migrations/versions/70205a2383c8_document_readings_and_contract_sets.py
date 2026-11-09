"""document readings and contract sets

Revision ID: 70205a2383c8
Revises: 9be991973e47
Create Date: 2026-11-09 12:18:06.489010

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '70205a2383c8'
down_revision: Union[str, Sequence[str], None] = '9be991973e47'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('contract_set_versions',
    sa.Column('owner_user_id', sa.String(length=32), nullable=False),
    sa.Column('matter_id', sa.String(length=32), nullable=False),
    sa.Column('client_request_id', sa.String(length=64), nullable=False),
    sa.Column('request_hash', sa.String(length=64), nullable=False),
    sa.Column('assertions', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('gaps', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('unresolved_conflicts', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('set_hash', sa.String(length=64), nullable=False),
    sa.Column('state', sa.String(length=16), nullable=False),
    sa.Column('state_reason', sa.String(length=64), nullable=True),
    sa.Column('confirmed_by_user_id', sa.String(length=32), nullable=True),
    sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('supersedes_id', sa.String(length=32), nullable=True),
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['confirmed_by_user_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['matter_id'], ['inquiries.id'], ),
    sa.ForeignKeyConstraint(['owner_user_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['supersedes_id'], ['contract_set_versions.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('owner_user_id', 'client_request_id', name='uq_contract_set_request')
    )
    op.create_index(op.f('ix_contract_set_versions_matter_id'), 'contract_set_versions', ['matter_id'], unique=False)
    op.create_index(op.f('ix_contract_set_versions_owner_user_id'), 'contract_set_versions', ['owner_user_id'], unique=False)
    op.create_index('uq_contract_set_live_matter', 'contract_set_versions', ['matter_id'], unique=True, postgresql_where=sa.text("state IN ('unconfirmed', 'confirmed')"))
    op.create_table('document_reading_versions',
    sa.Column('owner_user_id', sa.String(length=32), nullable=False),
    sa.Column('matter_id', sa.String(length=32), nullable=False),
    sa.Column('document_id', sa.String(length=32), nullable=False),
    sa.Column('document_version_id', sa.String(length=32), nullable=False),
    sa.Column('extraction_version_id', sa.String(length=32), nullable=False),
    sa.Column('client_request_id', sa.String(length=64), nullable=False),
    sa.Column('request_hash', sa.String(length=64), nullable=False),
    sa.Column('document_sha256', sa.String(length=64), nullable=False),
    sa.Column('extraction_hash', sa.String(length=64), nullable=False),
    sa.Column('revision_map_hash', sa.String(length=64), nullable=False),
    sa.Column('view', sa.String(length=32), nullable=False),
    sa.Column('selected_revision_ids', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('detected_features', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('omitted_features', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('unsupported_features', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('revision_metadata', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('alternative_anchor_ids', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('reading_hash', sa.String(length=64), nullable=False),
    sa.Column('state', sa.String(length=16), nullable=False),
    sa.Column('state_reason', sa.String(length=64), nullable=True),
    sa.Column('confirmed_by_user_id', sa.String(length=32), nullable=True),
    sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('supersedes_id', sa.String(length=32), nullable=True),
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['confirmed_by_user_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['document_id'], ['private_documents.id'], ),
    sa.ForeignKeyConstraint(['document_version_id'], ['private_document_versions.id'], ),
    sa.ForeignKeyConstraint(['extraction_version_id'], ['document_extraction_versions.id'], ),
    sa.ForeignKeyConstraint(['matter_id'], ['inquiries.id'], ),
    sa.ForeignKeyConstraint(['owner_user_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['supersedes_id'], ['document_reading_versions.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('owner_user_id', 'client_request_id', name='uq_reading_request')
    )
    op.create_index(op.f('ix_document_reading_versions_document_id'), 'document_reading_versions', ['document_id'], unique=False)
    op.create_index(op.f('ix_document_reading_versions_document_version_id'), 'document_reading_versions', ['document_version_id'], unique=False)
    op.create_index(op.f('ix_document_reading_versions_extraction_version_id'), 'document_reading_versions', ['extraction_version_id'], unique=False)
    op.create_index(op.f('ix_document_reading_versions_matter_id'), 'document_reading_versions', ['matter_id'], unique=False)
    op.create_index(op.f('ix_document_reading_versions_owner_user_id'), 'document_reading_versions', ['owner_user_id'], unique=False)
    op.create_index('uq_reading_live_version', 'document_reading_versions', ['document_version_id'], unique=True, postgresql_where=sa.text("state IN ('unconfirmed', 'confirmed')"))
    op.create_table('contract_set_members',
    sa.Column('contract_set_id', sa.String(length=32), nullable=False),
    sa.Column('reading_version_id', sa.String(length=32), nullable=False),
    sa.Column('reading_hash', sa.String(length=64), nullable=False),
    sa.Column('role', sa.String(length=16), nullable=False),
    sa.Column('label', sa.String(length=64), nullable=True),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['contract_set_id'], ['contract_set_versions.id'], ),
    sa.ForeignKeyConstraint(['reading_version_id'], ['document_reading_versions.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('contract_set_id', 'reading_version_id', name='uq_set_member')
    )
    op.create_index(op.f('ix_contract_set_members_contract_set_id'), 'contract_set_members', ['contract_set_id'], unique=False)
    op.create_index(op.f('ix_contract_set_members_reading_version_id'), 'contract_set_members', ['reading_version_id'], unique=False)
    op.add_column('document_extraction_versions', sa.Column('revision_map', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('document_review_scopes', sa.Column('reading_version_ids', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False))
    op.add_column('document_review_scopes', sa.Column('contract_set_version_id', sa.String(length=32), nullable=True))
    op.create_foreign_key(
        'document_review_scopes_contract_set_version_id_fkey', 'document_review_scopes',
        'contract_set_versions', ['contract_set_version_id'], ['id'])


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    for table in ("contract_set_versions", "document_reading_versions"):
        if bind.execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first():
            raise RuntimeError("downgrade would discard confirmed reading evidence")
    op.drop_constraint('document_review_scopes_contract_set_version_id_fkey',
                       'document_review_scopes', type_='foreignkey')
    op.drop_column('document_review_scopes', 'contract_set_version_id')
    op.drop_column('document_review_scopes', 'reading_version_ids')
    op.drop_column('document_extraction_versions', 'revision_map')
    op.drop_index(op.f('ix_contract_set_members_reading_version_id'), table_name='contract_set_members')
    op.drop_index(op.f('ix_contract_set_members_contract_set_id'), table_name='contract_set_members')
    op.drop_table('contract_set_members')
    op.drop_index('uq_reading_live_version', table_name='document_reading_versions', postgresql_where=sa.text("state IN ('unconfirmed', 'confirmed')"))
    op.drop_index(op.f('ix_document_reading_versions_owner_user_id'), table_name='document_reading_versions')
    op.drop_index(op.f('ix_document_reading_versions_matter_id'), table_name='document_reading_versions')
    op.drop_index(op.f('ix_document_reading_versions_extraction_version_id'), table_name='document_reading_versions')
    op.drop_index(op.f('ix_document_reading_versions_document_version_id'), table_name='document_reading_versions')
    op.drop_index(op.f('ix_document_reading_versions_document_id'), table_name='document_reading_versions')
    op.drop_table('document_reading_versions')
    op.drop_index('uq_contract_set_live_matter', table_name='contract_set_versions', postgresql_where=sa.text("state IN ('unconfirmed', 'confirmed')"))
    op.drop_index(op.f('ix_contract_set_versions_owner_user_id'), table_name='contract_set_versions')
    op.drop_index(op.f('ix_contract_set_versions_matter_id'), table_name='contract_set_versions')
    op.drop_table('contract_set_versions')
