"""Guest chat endpoints (.kiro/drafts/guest-chat.md).

- POST /v1/guest/sessions: anyone, no token. Starts a guest session within the
  per-network and overall daily caps; 404 while guest chat is off.
- GET /v1/guest/status: a guest's allowance and expiry.
- POST /v1/guest/claim: a signed-in account moves a guest chat into itself.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Request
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
from app.db.session import get_session
from app.services import guest_chat

router = APIRouter(prefix="/v1/guest", tags=["guest"])
logger = logging.getLogger(__name__)


@router.post("/sessions", response_model=GuestSessionResponse, status_code=201)
async def start_guest_session(
    request: Request,
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_session),
) -> GuestSessionResponse:
    if settings.log_forwarded_shape:
        logger.info("guest_session_forwarded_shape",
                    extra={"forwarded_shape": forwarded_shape(request)})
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
