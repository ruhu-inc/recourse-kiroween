"""Guest chat endpoints (.kiro/drafts/guest-chat.md).

- GET /v1/guest/availability: anyone, no token. Whether a visitor can chat
  without an account, so the app can say so before they type.
- POST /v1/guest/sessions: anyone, no token. Starts a guest session within the
  per-network and overall daily caps; 404 while guest chat is off.
- GET /v1/guest/status: a guest's allowance and expiry.
- POST /v1/guest/claim: a signed-in account moves a guest chat into itself.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import (
    GuestClaimRequest,
    GuestClaimResponse,
    GuestSessionResponse,
    GuestStatusResponse,
)
from app.core import guest
from app.core.auth import Principal, get_principal
from app.core.client_address import forwarded_shape
from app.core.config import Settings, get_settings
from app.core.telemetry import record_diagnostic
from app.db.session import get_session
from app.services import guest_chat

router = APIRouter(prefix="/v1/guest", tags=["guest"])


class GuestAvailabilityResponse(BaseModel):
    available: bool


@router.get("/availability", response_model=GuestAvailabilityResponse)
async def guest_availability(
    settings: Settings = Depends(get_settings),
) -> GuestAvailabilityResponse:
    # Says only whether guest chat is switched on; caps are checked on start.
    return GuestAvailabilityResponse(available=guest.guest_chat_active(settings))


@router.post("/sessions", response_model=GuestSessionResponse, status_code=201)
async def start_guest_session(
    request: Request,
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_session),
) -> GuestSessionResponse:
    if settings.log_forwarded_shape:
        record_diagnostic("guest_session_forwarded_shape",
                          forwarded_shape=forwarded_shape(request))
    started = await guest_chat.create_session(
        session, settings, network=guest.client_network(request, settings))
    return GuestSessionResponse(token=started.token, expires_at=started.expires_at,
                                free_replies=started.free_replies)


@router.get("/status", response_model=GuestStatusResponse)
async def guest_status(
    principal: Principal = Depends(get_principal),
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_session),
) -> GuestStatusResponse:
    current = await guest_chat.status(session, settings, principal)
    return GuestStatusResponse(free_replies=current.free_replies,
                               replies_used=current.replies_used,
                               expires_at=current.expires_at)


@router.post("/claim", response_model=GuestClaimResponse)
async def claim_guest_chat(
    body: GuestClaimRequest,
    principal: Principal = Depends(get_principal),
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_session),
) -> GuestClaimResponse:
    result = await guest_chat.claim(session, settings, principal, token=body.token)
    return GuestClaimResponse(outcome="adopted", matter_ids=result.matter_ids)
