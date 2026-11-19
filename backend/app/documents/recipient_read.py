"""Guarded Recipient read behind the exact screening Gate (private-documents task 11.1).

This module owns read enforcement ONLY:
- It decides neither consent nor conflict screening and creates no package membership.
- Every attempted read passes the exact target (file version or excerpt anchor),
  purpose, package hash, and package revision to `screening.evaluate_gate`.
- A matter-and-recipient-only check is status, not authority, and never grants a read.
- Reads only non-superseded, active, non-tombstoned versions inside the consented package;
  withdrawal, deletion, or supersession stops reads immediately.
- Never stores recipient-side payloads before the Gate, and never exposes storage_ref,
  object names, signed URLs, or another client's data.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.documents import (
    ExtractionVersion,
    PrivateDocument,
    PrivateDocumentAnchor,
    PrivateDocumentVersion,
)
from app.models.identity import AgentIdentity
from app.services import screening
from app.services.authority import (
    PERM_EDIT,
    PERM_PUBLISH,
    PERM_REVIEW,
    PROFESSIONAL_TYPES,
    can_act_for_agent,
)


class RecipientReadDenied(RuntimeError):
    """Raised when a Recipient read is refused by authority, Gate, or document state."""

    def __init__(self, code: str, message: str, *, status_code: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


async def _require_recipient_actor(
    session: AsyncSession, *, actor_user_id: str, recipient_agent_id: str
) -> AgentIdentity:
    agent = await session.get(AgentIdentity, recipient_agent_id, populate_existing=True)
    if agent is None or agent.agent_type not in PROFESSIONAL_TYPES or agent.status != "active":
        raise RecipientReadDenied("not_found", "Resource not found.", status_code=404)
    for perm in (PERM_REVIEW, PERM_EDIT, PERM_PUBLISH):
        if await can_act_for_agent(session, actor_user_id, agent, perm):
            return agent
    raise RecipientReadDenied("not_found", "Resource not found.", status_code=404)


async def read_shared_document(
    session: AsyncSession,
    *,
    actor_user_id: str,
    recipient_agent_id: str,
    matter_id: str,
    purpose: str,
    package_hash: str,
    package_revision: int,
    version_id: str | None = None,
    anchor_id: str | None = None,
) -> dict[str, Any]:
    """Read ONE consented file version OR ONE consented excerpt anchor for a named Recipient.

    Fails closed unless:
    1. `actor_user_id` is currently authorized to act for the active `recipient_agent_id`.
    2. Exactly one of `version_id` or `anchor_id` is specified.
    3. `screening.evaluate_gate` allows the exact AttemptedAccess (matter, recipient,
       purpose, exact file_id or excerpt_id, package_hash, package_revision).
    4. The underlying document, version, extraction, and (if excerpt) anchor are active,
       not tombstoned, not superseded, and not invalidated.
    """
    await _require_recipient_actor(
        session, actor_user_id=actor_user_id, recipient_agent_id=recipient_agent_id
    )
    if bool(version_id) == bool(anchor_id):
        raise RecipientReadDenied(
            "invalid_read_target",
            "Specify exactly one of version_id or anchor_id.",
            status_code=422,
        )

    attempt = screening.AttemptedAccess(
        matter_id=matter_id,
        recipient_agent_id=recipient_agent_id,
        purpose=purpose,
        file_ids=frozenset({version_id}) if version_id else frozenset(),
        excerpt_ids=frozenset({anchor_id}) if anchor_id else frozenset(),
        package_hash=package_hash,
        package_revision=package_revision,
        require_purpose=True,
        require_package_revision=True,
    )
    decision = await screening.evaluate_gate(session, attempt)
    if not decision.allowed:
        raise RecipientReadDenied(
            "screening_required",
            "Substantive access gate is closed for this file or excerpt.",
            status_code=409,
        )

    if version_id is not None:
        return await _read_version(
            session, matter_id=matter_id, version_id=version_id, decision=decision
        )
    assert anchor_id is not None
    return await _read_excerpt(
        session, matter_id=matter_id, anchor_id=anchor_id, decision=decision
    )


async def _read_version(
    session: AsyncSession,
    *,
    matter_id: str,
    version_id: str,
    decision: screening.GateDecision,
) -> dict[str, Any]:
    version = await session.get(PrivateDocumentVersion, version_id, populate_existing=True)
    if (
        version is None
        or version.matter_id != matter_id
        or version.superseded
        or version.retention_state != "retained"
        or version.state not in ("ready", "partial")
    ):
        raise RecipientReadDenied(
            "not_found", "Document version is not available.", status_code=404
        )
    doc = await session.get(PrivateDocument, version.document_id, populate_existing=True)
    if (
        doc is None
        or doc.matter_id != matter_id
        or doc.state != "active"
        or doc.tombstoned_at is not None
    ):
        raise RecipientReadDenied("not_found", "Document is not available.", status_code=404)
    ext = (
        await session.execute(
            select(ExtractionVersion)
            .where(
                ExtractionVersion.document_version_id == version.id,
                ExtractionVersion.matter_id == matter_id,
                ExtractionVersion.status != "invalidated",
            )
            .order_by(ExtractionVersion.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if ext is None or ext.text_content is None:
        raise RecipientReadDenied(
            "not_found", "Document extraction is not available.", status_code=404
        )
    # Never expose storage_ref, signed URLs, or other clients' identifiers.
    return {
        "kind": "file",
        "version_id": version.id,
        "document_id": doc.id,
        "sha256": version.sha256,
        "detected_type": version.detected_type,
        "page_count": version.page_count,
        "status": ext.status,
        "text_content": ext.text_content,
        "warnings": list(ext.warnings or ()),
        "screening_id": decision.screening_id,
        "screening_revision": decision.screening_revision,
        "consent_id": decision.consent_id,
        "consent_revision": decision.consent_revision,
    }


async def _read_excerpt(
    session: AsyncSession,
    *,
    matter_id: str,
    anchor_id: str,
    decision: screening.GateDecision,
) -> dict[str, Any]:
    anchor = await session.get(PrivateDocumentAnchor, anchor_id, populate_existing=True)
    if anchor is None or anchor.matter_id != matter_id or not anchor.valid:
        raise RecipientReadDenied("not_found", "Excerpt is not available.", status_code=404)
    ext = await session.get(ExtractionVersion, anchor.extraction_version_id, populate_existing=True)
    if (
        ext is None
        or ext.matter_id != matter_id
        or ext.status == "invalidated"
        or ext.text_content is None
    ):
        raise RecipientReadDenied("not_found", "Excerpt is not available.", status_code=404)
    version = await session.get(
        PrivateDocumentVersion, ext.document_version_id, populate_existing=True
    )
    if (
        version is None
        or version.matter_id != matter_id
        or version.superseded
        or version.retention_state != "retained"
        or version.state not in ("ready", "partial")
    ):
        raise RecipientReadDenied("not_found", "Excerpt is not available.", status_code=404)
    doc = await session.get(PrivateDocument, version.document_id, populate_existing=True)
    if (
        doc is None
        or doc.matter_id != matter_id
        or doc.state != "active"
        or doc.tombstoned_at is not None
    ):
        raise RecipientReadDenied("not_found", "Excerpt is not available.", status_code=404)
    raw = ext.text_content.encode("utf-8")
    quote = raw[anchor.byte_start : anchor.byte_end].decode("utf-8", errors="replace")
    # Excerpt read returns ONLY the consented excerpt, never the full document or storage_ref.
    return {
        "kind": "excerpt",
        "anchor_id": anchor.id,
        "version_id": version.id,
        "block_kind": anchor.block_kind,
        "block_ref": anchor.block_ref,
        "page": anchor.page,
        "printed_page_label": anchor.printed_page_label,
        "quote": quote,
        "quote_hash": anchor.quote_hash,
        "screening_id": decision.screening_id,
        "screening_revision": decision.screening_revision,
        "consent_id": decision.consent_id,
        "consent_revision": decision.consent_revision,
    }
