"""Lawyer-added legal sources API routes (legal-research Group 9.3, Req 23; B21–B24)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.problem import Problem
from app.db.session import get_session
from app.services import lawyer_sources as svc

router = APIRouter(prefix="/v1", tags=["lawyer-sources"])


class CandidateCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    client_request_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=255)
    source_kind: str = Field(pattern="^(pasted_law|uploaded_opinion|url_reference)$")
    text: str | None = Field(default=None, max_length=200_000)
    submitted_url: str | None = Field(default=None, max_length=1024)
    jurisdiction: str | None = Field(default=None, max_length=120)
    authority_kind: str | None = Field(default=None, max_length=120)
    scope_label: str = Field(default="this matter", max_length=255)


class VerifySourceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    client_request_id: str = Field(min_length=1, max_length=128)
    expected_revision: int = Field(ge=1)
    provenance: str = Field(min_length=1, max_length=255)
    authority: str = Field(min_length=1, max_length=255)
    jurisdiction: str = Field(min_length=1, max_length=120)
    relevant_date_status: str = Field(min_length=1, max_length=64)
    currentness_state: str = Field(
        pattern="^(in_force|not_in_force|unknown|contested|partly_in_force)$"
    )
    binds_state: str = Field(default="binds", pattern="^(binds|not_bound|unknown)$")
    completeness_attested: bool = True
    rights_attested: bool = True
    quotation_allowed: bool = True
    export_allowed: bool = False
    rights_note: str | None = Field(default=None, max_length=255)
    scope: str | None = Field(default=None, max_length=255)
    expires_at: datetime | None = None
    attested_by_kind: str = Field(default="human_professional", max_length=32)


class RestrictSourceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_revision: int = Field(ge=1)
    target_state: str = Field(pattern="^(restricted|withdrawn)$")
    reason: str = Field(min_length=1, max_length=128)


def _raise_problem(exc: svc.LawyerSourceError) -> None:
    raise Problem(exc.status, exc.code, exc.message) from exc


@router.post("/inquiries/{inquiry_id}/legal-source-candidates", status_code=201)
async def create_candidate_route(
    inquiry_id: str,
    body: CandidateCreateRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        source, version, created = await svc.create_candidate(
            session,
            matter_id=inquiry_id,
            actor_user_id=principal.user_id,
            client_request_id=body.client_request_id,
            title=body.title,
            source_kind=body.source_kind,
            text=body.text,
            submitted_url=body.submitted_url,
            jurisdiction=body.jurisdiction,
            authority_kind=body.authority_kind,
            scope_label=body.scope_label,
        )
        await session.commit()
    except svc.LawyerSourceError as exc:
        _raise_problem(exc)
    return {
        "created": created,
        "source_id": source.id,
        "version_id": version.id,
        "matter_id": source.matter_id,
        "state": version.state,
        "revision": version.revision,
        "original_sha256": version.original_sha256,
        "content_hash": version.content_hash,
        "anchor_ids": [a["anchor_id"] for a in version.anchors],
        "corpus_id": None,
        "verified": False,
    }


@router.post("/legal-sources/{source_id}/versions/{version_id}/verify")
async def verify_source_route(
    source_id: str,
    version_id: str,
    body: VerifySourceRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        version, receipt, created = await svc.verify_version(
            session,
            source_id=source_id,
            version_id=version_id,
            actor_user_id=principal.user_id,
            expected_revision=body.expected_revision,
            client_request_id=body.client_request_id,
            provenance=body.provenance,
            authority=body.authority,
            jurisdiction=body.jurisdiction,
            relevant_date_status=body.relevant_date_status,
            currentness_state=body.currentness_state,
            binds_state=body.binds_state,
            completeness_attested=body.completeness_attested,
            rights_attested=body.rights_attested,
            quotation_allowed=body.quotation_allowed,
            export_allowed=body.export_allowed,
            rights_note=body.rights_note,
            scope=body.scope,
            expires_at=body.expires_at,
            attested_by_kind=body.attested_by_kind,
        )
        await session.commit()
    except svc.LawyerSourceError as exc:
        _raise_problem(exc)
    return {
        "created": created,
        "source_id": source_id,
        "version_id": version.id,
        "state": version.state,
        "revision": version.revision,
        "verification_receipt_id": receipt.id,
        "checked_at": receipt.checked_at.isoformat(),
        "expires_at": receipt.expires_at.isoformat(),
        "attribution_line": svc.viewer_attribution_line(
            professional_name=receipt.verifier_display_name,
            checked_at=receipt.checked_at,
            scope=receipt.scope,
        ),
        "open_alvary_feed_covered": False,
    }


@router.post("/legal-sources/{source_id}/versions/{version_id}/restrict")
async def restrict_source_route(
    source_id: str,
    version_id: str,
    body: RestrictSourceRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        version, staled = await svc.restrict_or_withdraw_version(
            session,
            source_id=source_id,
            version_id=version_id,
            actor_user_id=principal.user_id,
            expected_revision=body.expected_revision,
            target_state=body.target_state,
            reason=body.reason,
        )
        await session.commit()
    except svc.LawyerSourceError as exc:
        _raise_problem(exc)
    return {
        "source_id": source_id,
        "version_id": version.id,
        "state": version.state,
        "revision": version.revision,
        "staled_assessment_revision_ids": staled,
    }


@router.get("/legal-sources/{source_id}/versions/{version_id}/anchors/{anchor_id}")
async def get_anchor_route(
    source_id: str,
    version_id: str,
    anchor_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await svc.get_anchor_view(
            session,
            source_id=source_id,
            version_id=version_id,
            anchor_id=anchor_id,
            actor_user_id=principal.user_id,
        )
    except svc.LawyerSourceError as exc:
        _raise_problem(exc)
    raise AssertionError("unreachable")
