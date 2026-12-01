"""Translations of chat text and their processing jobs.

.kiro/drafts/multilingual Requirement 11: a translation is a cache for one
exact text and target language, deleted with its matter. A processing job of
kind `translation` makes it through the model providers under the same task,
lease and budget rules as other private model work. The job keeps its accounting
after the translation is deleted, with `translation_id` cleared.

Revision ID: 7eb1c93c7802
Revises: c4e8b2f71a90
Create Date: 2026-12-01
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '7eb1c93c7802'
down_revision: str | Sequence[str] | None = 'c4e8b2f71a90'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KINDS = (
    "(kind = 'inbound_request' AND message_id IS NOT NULL "
    "AND conversation_request_id IS NULL AND builder_generation_id IS NULL "
    "AND delegation_followup_id IS NULL AND document_version_id IS NULL{t}) OR "
    "(kind = 'personal_conversation' AND message_id IS NULL "
    "AND conversation_request_id IS NOT NULL AND builder_generation_id IS NULL "
    "AND delegation_followup_id IS NULL AND document_version_id IS NULL{t}) OR "
    "(kind = 'professional_builder' AND message_id IS NULL "
    "AND conversation_request_id IS NULL AND builder_generation_id IS NOT NULL "
    "AND delegation_followup_id IS NULL AND document_version_id IS NULL{t}) OR "
    "(kind = 'delegation_followup' AND message_id IS NULL "
    "AND conversation_request_id IS NULL AND builder_generation_id IS NULL "
    "AND delegation_followup_id IS NOT NULL AND document_version_id IS NULL{t}) OR "
    "(kind = 'document_version' AND message_id IS NULL "
    "AND conversation_request_id IS NULL AND builder_generation_id IS NULL "
    "AND delegation_followup_id IS NULL AND document_version_id IS NOT NULL{t})"
)
_TRANSLATION_KIND = (
    " OR (kind = 'translation' AND message_id IS NULL "
    "AND conversation_request_id IS NULL AND builder_generation_id IS NULL "
    "AND delegation_followup_id IS NULL AND document_version_id IS NULL)"
)
_ACTIVE = "kind = 'translation' AND state IN ('queued', 'running', 'paused')"


def upgrade() -> None:
    op.create_table(
        'translations',
        sa.Column('owner_user_id', sa.String(length=32), nullable=False),
        sa.Column('inquiry_id', sa.String(length=32), nullable=False),
        sa.Column('text_hash', sa.String(length=64), nullable=False),
        sa.Column('target_language', sa.String(length=16), nullable=False),
        sa.Column('source_language', sa.String(length=16), nullable=True),
        sa.Column('source_text', sa.Text(), nullable=True),
        sa.Column('translated_text', sa.Text(), nullable=True),
        sa.Column('state', sa.String(length=16), nullable=False),
        sa.Column('error_code', sa.String(length=64), nullable=True),
        sa.Column('task_id', sa.String(length=32), nullable=True),
        sa.Column('client_request_id', sa.String(length=128), nullable=False),
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.CheckConstraint("state IN ('queued', 'running', 'done', 'failed')",
                           name='ck_translation_state'),
        sa.CheckConstraint(
            "(state = 'done' AND translated_text IS NOT NULL AND source_language IS NOT NULL "
            "AND source_text IS NULL AND error_code IS NULL) OR "
            "(state = 'failed' AND translated_text IS NULL AND source_text IS NULL "
            "AND error_code IS NOT NULL) OR "
            "(state IN ('queued', 'running') AND translated_text IS NULL "
            "AND source_text IS NOT NULL)",
            name='ck_translation_content'),
        sa.ForeignKeyConstraint(['inquiry_id'], ['inquiries.id']),
        sa.ForeignKeyConstraint(['owner_user_id'], ['users.id']),
        sa.ForeignKeyConstraint(['task_id'], ['durable_tasks.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('owner_user_id', 'text_hash', 'target_language',
                            name='uq_translation_text_target'),
    )
    op.create_index('ix_translations_inquiry_id', 'translations', ['inquiry_id'])
    op.create_index('ix_translations_task_id', 'translations', ['task_id'])
    op.add_column('processing_jobs',
                  sa.Column('translation_id', sa.String(length=32), nullable=True))
    op.create_foreign_key('fk_job_translation', 'processing_jobs', 'translations',
                          ['translation_id'], ['id'], ondelete='SET NULL')
    op.create_index(op.f('ix_processing_jobs_translation_id'), 'processing_jobs',
                    ['translation_id'], unique=False)
    op.create_index('uq_job_translation_active', 'processing_jobs', ['translation_id'],
                    unique=True, postgresql_where=sa.text(_ACTIVE))
    op.drop_constraint('ck_job_origin', 'processing_jobs', type_='check')
    op.create_check_constraint(
        'ck_job_origin', 'processing_jobs',
        _KINDS.format(t=" AND translation_id IS NULL") + _TRANSLATION_KIND)


def downgrade() -> None:
    bind = op.get_bind()
    # Translation jobs carry model accounting (receipts point at them), so they
    # cannot be dropped. Refuse rather than lose that record.
    if bind.execute(sa.text(
            "SELECT 1 FROM processing_jobs WHERE kind = 'translation' LIMIT 1")).first():
        raise RuntimeError("downgrade would discard translation jobs and their accounting")
    op.drop_constraint('ck_job_origin', 'processing_jobs', type_='check')
    op.create_check_constraint('ck_job_origin', 'processing_jobs', _KINDS.format(t=""))
    op.drop_index('uq_job_translation_active', table_name='processing_jobs',
                  postgresql_where=sa.text(_ACTIVE))
    op.drop_index(op.f('ix_processing_jobs_translation_id'), table_name='processing_jobs')
    op.drop_constraint('fk_job_translation', 'processing_jobs', type_='foreignkey')
    op.drop_column('processing_jobs', 'translation_id')
    op.drop_index('ix_translations_task_id', table_name='translations')
    op.drop_index('ix_translations_inquiry_id', table_name='translations')
    op.drop_table('translations')
