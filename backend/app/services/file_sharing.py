"""Client file and excerpt sharing workflow on top of the guarded Recipient reader
(screening-and-consultation Requirement 22, task 9.1).

Rules enforced here:
- Only the Matter owner can select file versions or excerpt anchors belonging to THAT
  Matter (and active, non-tombstoned, non-superseded, valid). Nothing derived from
  another client can enter a shared package.
- Immutable package membership is recorded on `SubstantiveConsent` (`file_ids`,
  `excerpt_ids`, `package_hash`, `package_revision`).
- Document content is strictly data: it changes no package, Gate, or approval.
- Withdrawing the share, deleting/tombstoning the document, or superseding the version
  stops Recipient reads immediately.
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
from app.models.screening import SubstantiveConsent
from app.services import screening, task_service


async def _validate_owned_membership(
    session: AsyncSession,
    *,
    owner_user_id: str,
    matter_id: str,
    version_ids: list[str],
    anchor_ids: list[str],
) -> tuple[list[str], list[str]]:
    clean_versions = sorted({v.strip() for v in version_ids if v and v.strip()})
    clean_anchors = sorted({a.strip() for a in anchor_ids if a and a.strip()})
    if not clean_versions and not clean_anchors:
        raise screening.ScreeningInputError(
            "select at least one document version or excerpt to share"
        )

    for vid in clean_versions:
        ver = await session.get(PrivateDocumentVersion, vid, populate_existing=True)
        if (
            ver is None
            or ver.owner_user_id != owner_user_id
            or ver.matter_id != matter_id
            or ver.superseded
            or ver.retention_state != "retained"
            or ver.state not in ("ready", "partial")
        ):
            raise screening.ScreeningInputError("selected document version is not shareable")
        doc = await session.get(PrivateDocument, ver.document_id, populate_existing=True)
        if (
            doc is None
            or doc.owner_user_id != owner_user_id
            or doc.matter_id != matter_id
            or doc.state != "active"
            or doc.tombstoned_at is not None
        ):
            raise screening.ScreeningInputError("selected document is not shareable")

    for aid in clean_anchors:
        anchor = await session.get(PrivateDocumentAnchor, aid, populate_existing=True)
        if (
            anchor is None
            or anchor.owner_user_id != owner_user_id
            or anchor.matter_id != matter_id
            or not anchor.valid
        ):
            raise screening.ScreeningInputError("selected excerpt is not shareable")
        ext = await session.get(
            ExtractionVersion, anchor.extraction_version_id, populate_existing=True
        )
        if ext is None or ext.matter_id != matter_id or ext.status == "invalidated":
            raise screening.ScreeningInputError("selected excerpt extraction is not current")
        ver = await session.get(
            PrivateDocumentVersion, ext.document_version_id, populate_existing=True
        )
        if (
            ver is None
            or ver.owner_user_id != owner_user_id
            or ver.matter_id != matter_id
            or ver.superseded
            or ver.retention_state != "retained"
        ):
            raise screening.ScreeningInputError("selected excerpt version is not shareable")
        doc = await session.get(PrivateDocument, ver.document_id, populate_existing=True)
        if (
            doc is None
            or doc.owner_user_id != owner_user_id
            or doc.matter_id != matter_id
            or doc.state != "active"
            or doc.tombstoned_at is not None
        ):
            raise screening.ScreeningInputError("selected excerpt document is not shareable")

    return clean_versions, clean_anchors


async def preview_shared_package(
    session: AsyncSession,
    *,
    owner_user_id: str,
    matter_id: str,
    recipient_agent_id: str,
    purpose: str,
    version_ids: list[str] | None = None,
    anchor_ids: list[str] | None = None,
    package_revision: int = 1,
    reply_scope: str | None = "document_review",
    valid_days: int = screening.DEFAULT_CLEARANCE_DAYS,
) -> dict[str, Any]:
    """Preview what file versions and excerpts will be shared with a named Recipient."""
    await screening._matter(session, matter_id, owner_user_id, lock=False)
    clean_v, clean_a = await _validate_owned_membership(
        session,
        owner_user_id=owner_user_id,
        matter_id=matter_id,
        version_ids=version_ids or [],
        anchor_ids=anchor_ids or [],
    )
    permitted_fields = []
    if clean_v:
        permitted_fields.append("files")
    if clean_a:
        permitted_fields.append("excerpts")
    return await screening.preview_substantive_consent(
        session,
        user_id=owner_user_id,
        matter_id=matter_id,
        recipient_agent_id=recipient_agent_id,
        purpose=purpose,
        permitted_fields=permitted_fields,
        file_ids=clean_v,
        excerpt_ids=clean_a,
        package_revision=package_revision,
        reply_scope=reply_scope,
        valid_days=valid_days,
    )


async def approve_shared_package(
    session: AsyncSession,
    *,
    owner_user_id: str,
    matter_id: str,
    recipient_agent_id: str,
    screening_id: str,
    screening_revision: int,
    purpose: str,
    package_hash: str,
    version_ids: list[str] | None = None,
    anchor_ids: list[str] | None = None,
    package_revision: int = 1,
    reply_scope: str | None = "document_review",
    valid_days: int = screening.DEFAULT_CLEARANCE_DAYS,
) -> SubstantiveConsent:
    """Approve immutable file/excerpt membership for a named Recipient after Clearance."""
    await screening._matter(session, matter_id, owner_user_id, lock=True)
    clean_v, clean_a = await _validate_owned_membership(
        session,
        owner_user_id=owner_user_id,
        matter_id=matter_id,
        version_ids=version_ids or [],
        anchor_ids=anchor_ids or [],
    )
    permitted_fields = []
    if clean_v:
        permitted_fields.append("files")
    if clean_a:
        permitted_fields.append("excerpts")
    return await screening.create_substantive_consent(
        session,
        user_id=owner_user_id,
        matter_id=matter_id,
        recipient_agent_id=recipient_agent_id,
        screening_id=screening_id,
        screening_revision=screening_revision,
        purpose=purpose,
        package_hash=package_hash,
        permitted_fields=permitted_fields,
        file_ids=clean_v,
        excerpt_ids=clean_a,
        package_revision=package_revision,
        reply_scope=reply_scope,
        valid_days=valid_days,
    )


async def withdraw_shared_package(
    session: AsyncSession, *, owner_user_id: str, consent_id: str
) -> SubstantiveConsent:
    """Immediately withdraw a file/excerpt sharing grant without touching Screening."""
    return await screening.revoke_substantive_consent(
        session, user_id=owner_user_id, consent_id=consent_id
    )


async def list_shared_packages(
    session: AsyncSession, *, owner_user_id: str, matter_id: str
) -> list[dict[str, Any]]:
    """List the client's shared file/excerpt packages for a Matter."""
    await screening._matter(session, matter_id, owner_user_id, lock=False)
    now = await task_service.database_time(session)
    rows = list(
        (
            await session.execute(
                select(SubstantiveConsent)
                .where(
                    SubstantiveConsent.matter_id == matter_id,
                    SubstantiveConsent.owner_user_id == owner_user_id,
                )
                .order_by(SubstantiveConsent.created_at.desc())
            )
        ).scalars()
    )
    result: list[dict[str, Any]] = []
    for row in rows:
        if not row.file_ids and not row.excerpt_ids:
            continue
        status = (
            "revoked"
            if row.revoked_at is not None
            else "expired"
            if row.expires_at <= now
            else "active"
        )
        result.append(
            {
                "id": row.id,
                "matter_id": row.matter_id,
                "recipient_agent_id": row.recipient_agent_id,
                "purpose": row.purpose,
                "file_ids": list(row.file_ids),
                "excerpt_ids": list(row.excerpt_ids),
                "package_hash": row.package_hash,
                "package_revision": row.package_revision,
                "reply_scope": row.reply_scope,
                "status": status,
                "expires_at": row.expires_at.isoformat(),
                "revoked_at": row.revoked_at.isoformat() if row.revoked_at else None,
            }
        )
    return result
