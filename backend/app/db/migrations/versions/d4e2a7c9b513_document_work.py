"""Document work: key facts and questions answered from the person's own documents.

Manual test 2 December 2026, D2 and D5. Reading the person's own document must
not depend on the law corpus, so a `document_work` row and a processing job of
kind `document_work` read chosen document versions through the model providers,
under the same task, lease and budget rules as other private model work. A
failed run keeps its row and a stable error code. The job keeps its accounting
after the row is deleted with its matter or document, with the link cleared.

Key facts become candidate document facts that carry the fact key and value
they propose, where their quote sits, and (once confirmed) the matter fact made
from them.

Revision ID: d4e2a7c9b513
Revises: e5b9a3c4d812
Create Date: 2026-12-03
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'd4e2a7c9b513'
down_revision: str | Sequence[str] | None = 'e5b9a3c4d812'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KINDS = (
    "(kind = 'inbound_request' AND message_id IS NOT NULL "
    "AND conversation_request_id IS NULL AND builder_generation_id IS NULL "
    "AND delegation_followup_id IS NULL AND document_version_id IS NULL "
    "AND translation_id IS NULL{w}) OR "
    "(kind = 'personal_conversation' AND message_id IS NULL "
    "AND conversation_request_id IS NOT NULL AND builder_generation_id IS NULL "
    "AND delegation_followup_id IS NULL AND document_version_id IS NULL "
    "AND translation_id IS NULL{w}) OR "
    "(kind = 'professional_builder' AND message_id IS NULL "
    "AND conversation_request_id IS NULL AND builder_generation_id IS NOT NULL "
    "AND delegation_followup_id IS NULL AND document_version_id IS NULL "
    "AND translation_id IS NULL{w}) OR "
    "(kind = 'delegation_followup' AND message_id IS NULL "
    "AND conversation_request_id IS NULL AND builder_generation_id IS NULL "
    "AND delegation_followup_id IS NOT NULL AND document_version_id IS NULL "
    "AND translation_id IS NULL{w}) OR "
    "(kind = 'document_version' AND message_id IS NULL "
    "AND conversation_request_id IS NULL AND builder_generation_id IS NULL "
    "AND delegation_followup_id IS NULL AND document_version_id IS NOT NULL "
    "AND translation_id IS NULL{w}) OR "
    "(kind = 'translation' AND message_id IS NULL "
    "AND conversation_request_id IS NULL AND builder_generation_id IS NULL "
    "AND delegation_followup_id IS NULL AND document_version_id IS NULL{w})"
)
_WORK_KIND = (
    " OR (kind = 'document_work' AND message_id IS NULL "
    "AND conversation_request_id IS NULL AND builder_generation_id IS NULL "
    "AND delegation_followup_id IS NULL AND document_version_id IS NULL "
    "AND translation_id IS NULL)"
)
_ACTIVE = "kind = 'document_work' AND state IN ('queued', 'running', 'paused')"


def upgrade() -> None:
    op.create_table(
        'document_work',
        sa.Column('owner_user_id', sa.String(length=32), nullable=False),
        sa.Column('matter_id', sa.String(length=32), nullable=False),
        sa.Column('purpose', sa.String(length=16), nullable=False),
        sa.Column('document_version_ids', postgresql.JSONB(astext_type=sa.Text()),
                  server_default='[]', nullable=False),
        sa.Column('question', sa.Text(), nullable=True),
        sa.Column('client_request_id', sa.String(length=128), nullable=False),
        sa.Column('state', sa.String(length=16), nullable=False),
        sa.Column('error_code', sa.String(length=64), nullable=True),
        sa.Column('result', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('task_id', sa.String(length=32), nullable=True),
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.CheckConstraint("purpose IN ('key_facts', 'question')",
                           name='ck_document_work_purpose'),
        sa.CheckConstraint("state IN ('queued', 'running', 'done', 'failed')",
                           name='ck_document_work_state'),
        sa.CheckConstraint("purpose = 'key_facts' OR question IS NOT NULL OR state = 'failed'",
                           name='ck_document_work_question'),
        sa.ForeignKeyConstraint(['matter_id'], ['inquiries.id']),
        sa.ForeignKeyConstraint(['owner_user_id'], ['users.id']),
        sa.ForeignKeyConstraint(['task_id'], ['durable_tasks.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('owner_user_id', 'client_request_id',
                            name='uq_document_work_request'),
    )
    op.create_index(op.f('ix_document_work_matter_id'), 'document_work', ['matter_id'])
    op.create_index(op.f('ix_document_work_owner_user_id'), 'document_work', ['owner_user_id'])
    op.create_index(op.f('ix_document_work_task_id'), 'document_work', ['task_id'])

    op.add_column('document_facts', sa.Column('fact_key', sa.String(length=64), nullable=True))
    op.add_column('document_facts', sa.Column('fact_value', sa.Text(), nullable=True))
    op.add_column('document_facts', sa.Column('quote_start', sa.Integer(), nullable=True))
    op.add_column('document_facts', sa.Column('quote_end', sa.Integer(), nullable=True))
    op.add_column('document_facts',
                  sa.Column('matter_fact_id', sa.String(length=32), nullable=True))
    op.create_foreign_key('document_facts_matter_fact_id_fkey', 'document_facts', 'facts',
                          ['matter_fact_id'], ['id'])

    op.add_column('processing_jobs',
                  sa.Column('document_work_id', sa.String(length=32), nullable=True))
    op.create_foreign_key('fk_job_document_work', 'processing_jobs', 'document_work',
                          ['document_work_id'], ['id'], ondelete='SET NULL')
    op.create_index(op.f('ix_processing_jobs_document_work_id'), 'processing_jobs',
                    ['document_work_id'], unique=False)
    op.create_index('uq_job_document_work_active', 'processing_jobs', ['document_work_id'],
                    unique=True, postgresql_where=sa.text(_ACTIVE))
    op.drop_constraint('ck_job_origin', 'processing_jobs', type_='check')
    op.create_check_constraint(
        'ck_job_origin', 'processing_jobs',
        _KINDS.format(w=" AND document_work_id IS NULL") + _WORK_KIND)


def downgrade() -> None:
    bind = op.get_bind()
    # Document work jobs carry model accounting (receipts point at them), so they
    # cannot be dropped. Refuse rather than lose that record.
    if bind.execute(sa.text(
            "SELECT 1 FROM processing_jobs WHERE kind = 'document_work' LIMIT 1")).first():
        raise RuntimeError("downgrade would discard document work jobs and their accounting")
    op.drop_constraint('ck_job_origin', 'processing_jobs', type_='check')
    op.create_check_constraint('ck_job_origin', 'processing_jobs', _KINDS.format(w=""))
    op.drop_index('uq_job_document_work_active', table_name='processing_jobs',
                  postgresql_where=sa.text(_ACTIVE))
    op.drop_index(op.f('ix_processing_jobs_document_work_id'), table_name='processing_jobs')
    op.drop_constraint('fk_job_document_work', 'processing_jobs', type_='foreignkey')
    op.drop_column('processing_jobs', 'document_work_id')

    op.drop_constraint('document_facts_matter_fact_id_fkey', 'document_facts',
                       type_='foreignkey')
    for column in ('matter_fact_id', 'quote_end', 'quote_start', 'fact_value', 'fact_key'):
        op.drop_column('document_facts', column)

    op.drop_index(op.f('ix_document_work_task_id'), table_name='document_work')
    op.drop_index(op.f('ix_document_work_owner_user_id'), table_name='document_work')
    op.drop_index(op.f('ix_document_work_matter_id'), table_name='document_work')
    op.drop_table('document_work')
