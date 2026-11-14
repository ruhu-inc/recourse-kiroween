"""A firm's own handle and its verified domains (professional-presence
Requirements 34 to 37).

Every route needs an active membership; changes need `manage_team`. A firm the
caller cannot act for answers 404, as every firm route does.
"""

from __future__ import annotations

import time
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.models.identity import Organisation
from app.models.professional import FirmDomain
from app.services import firm_domains, handle_service, handles
from app.services import firm_service as firms
from app.services.professional_service import OwnershipError

router = APIRouter(prefix="/v1/professional", tags=["professional"])


class FirmHandleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    handle: str = Field(max_length=64)
    # The firm handle's revision when the screen was opened (0 for none).
    expected_revision: int | None = Field(default=None, ge=0)


class DomainRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    domain: str = Field(min_length=1, max_length=300)


async def firm_handle_fields(session: AsyncSession, organisation: Organisation) -> dict[str, Any]:
    """The firm handle fields returned with each firm (Requirement 34.8)."""
    row = await handle_service.firm_current(session, organisation.id)
    rename_after = None
    if row is not None and row.state == "active" and organisation.handle_renamed_at is not None:
        cooldown = timedelta(days=handle_service.RENAME_COOLDOWN_DAYS)
        rename_after = (organisation.handle_renamed_at + cooldown).isoformat()
    return {
        "handle": row.handle if row else None,
        "handle_state": row.state if row else None,
        "handle_expires_at": row.expires_at.isoformat() if row and row.expires_at else None,
        "handle_rename_after": rename_after,
        "handle_revision": row.revision if row else 0,
    }


async def _firm(
    session: AsyncSession, organisation_id: str, user_id: str, *, manage: bool
) -> Organisation:
    try:
        await firms.member_access(session, organisation_id, user_id, manage=manage)
    except OwnershipError as exc:
        raise not_found() from exc
    organisation = await session.get(Organisation, organisation_id)
    if organisation is None:
        raise not_found()
    return organisation


@router.put("/firms/{organisation_id}/handle")
async def claim_firm_handle(
    organisation_id: str,
    body: FirmHandleRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    organisation = await _firm(session, organisation_id, principal.user_id, manage=True)
    current = await handle_service.firm_current(session, organisation.id)
    if body.expected_revision is not None and body.expected_revision != (
        current.revision if current else 0
    ):
        raise Problem(409, "revision_conflict",
                      "The firm's handle changed since you opened it. Reload and try again.")
    try:
        await handle_service.claim_firm(
            session, organisation, body.handle, user_id=principal.user_id)
    except handles.HandleError as exc:
        raise Problem(422, exc.code, str(exc)) from exc
    except handle_service.FirmPrefixTaken as exc:
        raise Problem(409, "handle_taken", exc.message) from exc
    except handle_service.HandleTaken as exc:
        detail = (f"@{exc.handle} is taken." if exc.similar_to in (None, exc.handle)
                  else f"Too similar to @{exc.similar_to}.")
        raise Problem(409, "handle_taken", detail) from exc
    except handle_service.RenameTooSoon as exc:
        raise Problem(429, "rename_too_soon",
                      "A firm's handle can change once every 30 days.") from exc
    await session.commit()
    await session.refresh(organisation)
    return {"id": organisation.id, "name": organisation.name,
            **await firm_handle_fields(session, organisation)}


# ---------------------------------------------------------------------- domains

_MESSAGES = {
    firm_domains.MATCHED: "Found the record. This domain is verified.",
    firm_domains.NO_RECORD: "No TXT record found yet. DNS changes can take a while to appear.",
    firm_domains.WRONG_VALUE: "Found a TXT record, but its value doesn't match.",
    firm_domains.DNS_UNREACHABLE: "Couldn't reach DNS for this domain. Try again in a few minutes.",
    firm_domains.TAKEN: "Another firm has already verified this domain.",
}

_CHECKS_PER_MINUTE = 10
_check_log: dict[str, list[float]] = {}


def _check_rate(organisation_id: str) -> None:
    """Domain checks per firm, per process (Requirement 37.11)."""
    now = time.monotonic()
    recent = [t for t in _check_log.get(organisation_id, []) if now - t < 60]
    if len(recent) >= _CHECKS_PER_MINUTE:
        raise Problem(429, "rate_limited", "Too many domain checks. Try again in a minute.")
    recent.append(now)
    _check_log[organisation_id] = recent


def _domain_view(row: FirmDomain) -> dict[str, Any]:
    return {
        "id": row.id,
        "domain": row.domain,
        "state": row.state,
        "record_name": firm_domains.record_name(row.domain),
        "record_value": firm_domains.record_value(row.token),
        "verified_at": row.verified_at.isoformat() if row.verified_at else None,
        "checked_at": row.checked_at.isoformat() if row.checked_at else None,
        "last_result": row.last_result,
        "message": _MESSAGES.get(row.last_result or ""),
    }


@router.get("/firms/{organisation_id}/domains")
async def list_domains(
    organisation_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _firm(session, organisation_id, principal.user_id, manage=False)
    rows = await firm_domains.listing(session, organisation_id)
    return {"domains": [_domain_view(r) for r in rows]}


@router.post("/firms/{organisation_id}/domains", status_code=201)
async def add_domain(
    organisation_id: str,
    body: DomainRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    organisation = await _firm(session, organisation_id, principal.user_id, manage=True)
    try:
        row = await firm_domains.add(session, organisation, body.domain, user_id=principal.user_id)
    except firm_domains.DomainError as exc:
        raise Problem(422, exc.code, str(exc)) from exc
    except firm_domains.DomainExists as exc:
        raise Problem(409, "domain_exists", "This firm has already added this domain.") from exc
    except firm_domains.DomainLimit as exc:
        raise Problem(429, "limit_reached",
                      f"A firm can add up to {firm_domains.MAX_DOMAINS_PER_FIRM} domains.") from exc
    await session.commit()
    return _domain_view(row)


@router.post("/firms/{organisation_id}/domains/{domain_id}/check")
async def check_domain(
    organisation_id: str,
    domain_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _firm(session, organisation_id, principal.user_id, manage=True)
    row = await firm_domains.get(session, organisation_id, domain_id)
    if row is None:
        raise not_found()
    _check_rate(organisation_id)
    domain, token = row.domain, row.token
    # No lock is held while DNS answers.
    await session.commit()
    outcome = await firm_domains.look_up(domain, token)
    await _firm(session, organisation_id, principal.user_id, manage=True)
    row = await firm_domains.get(session, organisation_id, domain_id)
    if row is None or row.domain != domain:
        raise not_found()
    try:
        await firm_domains.apply_check(session, row, outcome)
    except firm_domains.DomainTaken as exc:
        await session.commit()
        raise Problem(409, "domain_taken", _MESSAGES[firm_domains.TAKEN]) from exc
    await session.commit()
    await session.refresh(row)
    return _domain_view(row)


@router.delete("/firms/{organisation_id}/domains/{domain_id}", status_code=204)
async def remove_domain(
    organisation_id: str,
    domain_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await _firm(session, organisation_id, principal.user_id, manage=True)
    row = await firm_domains.get(session, organisation_id, domain_id)
    if row is None:
        raise not_found()
    await firm_domains.remove(session, row)
    await session.commit()
    return Response(status_code=204)
