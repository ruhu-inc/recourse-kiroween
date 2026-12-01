"""Translations of chat text (.kiro/drafts/multilingual, Requirement 11).

A translation is a cache for one exact text and target language, owned by one
person and kept on the matter it was asked from. It is never a fact or a memory
item, and it is deleted with its matter. The original stays the text that counts.

`source_text` holds the text only while the job needs it and is erased (NULL)
once the translation is done or failed. It is never indexed or logged.
state: queued | running | done | failed
"""
from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin


class Translation(Base, IdMixin, TimestampMixin):
    __tablename__ = "translations"
    __table_args__ = (
        UniqueConstraint("owner_user_id", "text_hash", "target_language",
                         name="uq_translation_text_target"),
        CheckConstraint("state IN ('queued', 'running', 'done', 'failed')",
                        name="ck_translation_state"),
        CheckConstraint(
            "(state = 'done' AND translated_text IS NOT NULL AND source_language IS NOT NULL "
            "AND source_text IS NULL AND error_code IS NULL) OR "
            "(state = 'failed' AND translated_text IS NULL AND source_text IS NULL "
            "AND error_code IS NOT NULL) OR "
            "(state IN ('queued', 'running') AND translated_text IS NULL "
            "AND source_text IS NOT NULL)",
            name="ck_translation_content",
        ),
        Index("ix_translations_inquiry_id", "inquiry_id"),
        Index("ix_translations_task_id", "task_id"),
    )

    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    inquiry_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), nullable=False)
    # sha256 of the exact source text: the cache key, never the text itself.
    text_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    target_language: Mapped[str] = mapped_column(String(16), nullable=False)
    source_language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    source_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    translated_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(String(16), default="queued", nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("durable_tasks.id"), nullable=True)
    client_request_id: Mapped[str] = mapped_column(String(128), nullable=False)
