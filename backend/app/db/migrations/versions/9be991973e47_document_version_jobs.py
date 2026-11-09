"""document version processing jobs

Revision ID: 9be991973e47
Revises: b833ec6a591f
Create Date: 2026-11-09 12:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '9be991973e47'
down_revision: Union[str, Sequence[str], None] = 'b833ec6a591f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OTHER = (
    "(kind = 'inbound_request' AND message_id IS NOT NULL "
    "AND conversation_request_id IS NULL AND builder_generation_id IS NULL "
    "AND delegation_followup_id IS NULL{doc}) OR "
    "(kind = 'personal_conversation' AND message_id IS NULL "
    "AND conversation_request_id IS NOT NULL AND builder_generation_id IS NULL "
    "AND delegation_followup_id IS NULL{doc}) OR "
    "(kind = 'professional_builder' AND message_id IS NULL "
    "AND conversation_request_id IS NULL AND builder_generation_id IS NOT NULL "
    "AND delegation_followup_id IS NULL{doc}) OR "
    "(kind = 'delegation_followup' AND message_id IS NULL "
    "AND conversation_request_id IS NULL AND builder_generation_id IS NULL "
    "AND delegation_followup_id IS NOT NULL{doc})"
)
_DOC_KIND = (
    " OR (kind = 'document_version' AND message_id IS NULL "
    "AND conversation_request_id IS NULL AND builder_generation_id IS NULL "
    "AND delegation_followup_id IS NULL AND document_version_id IS NOT NULL)"
)


def upgrade() -> None:
    op.add_column('processing_jobs', sa.Column('document_version_id', sa.String(length=32), nullable=True))
    op.create_foreign_key(
        'fk_processing_jobs_document_version', 'processing_jobs',
        'private_document_versions', ['document_version_id'], ['id'])
    op.create_index(op.f('ix_processing_jobs_document_version_id'), 'processing_jobs',
                    ['document_version_id'], unique=False)
    op.create_index(
        'uq_job_document_version_active', 'processing_jobs', ['document_version_id'],
        unique=True,
        postgresql_where=sa.text("kind = 'document_version' AND state IN ('queued', 'running')"))
    op.drop_constraint('ck_job_origin', 'processing_jobs', type_='check')
    op.create_check_constraint(
        'ck_job_origin', 'processing_jobs',
        _OTHER.format(doc=" AND document_version_id IS NULL") + _DOC_KIND)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.execute(sa.text(
            "SELECT 1 FROM processing_jobs WHERE kind = 'document_version' "
            "AND state IN ('queued', 'running') LIMIT 1")).first():
        raise RuntimeError("downgrade would discard queued document processing jobs")
    op.execute("DELETE FROM processing_jobs WHERE kind = 'document_version'")
    op.drop_constraint('ck_job_origin', 'processing_jobs', type_='check')
    op.create_check_constraint('ck_job_origin', 'processing_jobs', _OTHER.format(doc=""))
    op.drop_index('uq_job_document_version_active', table_name='processing_jobs',
                  postgresql_where=sa.text("kind = 'document_version' AND state IN ('queued', 'running')"))
    op.drop_index(op.f('ix_processing_jobs_document_version_id'), table_name='processing_jobs')
    op.drop_constraint('fk_processing_jobs_document_version', 'processing_jobs', type_='foreignkey')
    op.drop_column('processing_jobs', 'document_version_id')
