"""Inquiry endpoints (R01, R02, R11).

All mutations derive the owner from the authenticated principal. Jurisdiction and
conversation language are stored independently. PATCH uses If-Match on the
inquiry revision; a stale write returns 409 conflict.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import (
    AddFactRequest,
    AgentReplyResponse,
    AskAgentRequest,
    CorrectFactRequest,
    CreateInquiryRequest,
    FactView,
    InquiryResponse,
    InquirySummaryResponse,
    UpdateInquiryRequest,
)
from app.core.auth import Principal, get_principal
from app.core.problem import conflict, not_found
from app.db.session import get_session
from app.llm.base import ModelProvider
from app.llm.factory import get_provider
from app.models.inquiry import Inquiry
from app.services import inquiry_service as svc
from app.services.personal_agent import explain

router = APIRouter(prefix="/v1", tags=["inquiries"])


def _to_inquiry_response(inq: Inquiry) -> InquiryResponse:
    return InquiryResponse(
        id=inq.id, jurisdiction=inq.jurisdiction, topic=inq.topic,
        conversation_language=inq.conversation_language,
        desired_outcome=inq.desired_outcome, status=inq.status, revision=inq.revision,
    )


def _to_fact_view(f) -> FactView:
    return FactView(
        id=f.id, key=f.key, value=f.value, origin=f.origin,
        confirmation_state=f.confirmation_state, version=f.version,
    )


@router.post("/inquiries", response_model=InquiryResponse, status_code=201)
async def create_inquiry(
    body: CreateInquiryRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> InquiryResponse:
    inq = await svc.create_inquiry(
        session, owner_user_id=principal.user_id,
        jurisdiction=body.jurisdiction, topic=body.topic,
        conversation_language=body.conversation_language,
        desired_outcome=body.desired_outcome,
    )
    return _to_inquiry_response(inq)


@router.get("/inquiries/{inquiry_id}/summary", response_model=InquirySummaryResponse)
async def inquiry_summary(
    inquiry_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> InquirySummaryResponse:
    try:
        facts = await svc.current_facts(
            session, inquiry_id=inquiry_id, owner_user_id=principal.user_id
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    inq = await session.get(Inquiry, inquiry_id)
    confirmed = [_to_fact_view(f) for f in facts if f.confirmation_state == svc.CONFIRMED]
    candidates = [_to_fact_view(f) for f in facts if f.confirmation_state == svc.CANDIDATE]
    return InquirySummaryResponse(
        inquiry=_to_inquiry_response(inq),
        confirmed_facts=confirmed, open_questions=candidates,
    )


@router.patch("/inquiries/{inquiry_id}", response_model=InquiryResponse)
async def update_inquiry(
    inquiry_id: str,
    body: UpdateInquiryRequest,
    principal: Principal = Depends(get_principal),
    if_match: str | None = Header(default=None, alias="If-Match"),
    session: AsyncSession = Depends(get_session),
) -> InquiryResponse:
    """Update matter-level fields. The contact flow needs the matter jurisdiction
    set server-side; this is where the user supplies it before sending."""
    try:
        inq = await svc.update_inquiry(
            session, inquiry_id=inquiry_id, owner_user_id=principal.user_id,
            jurisdiction=body.jurisdiction, topic=body.topic,
            desired_outcome=body.desired_outcome,
            expected_revision=int(if_match) if if_match is not None else None,
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    except svc.StaleRevisionError as exc:
        raise conflict("stale_inquiry", "inquiry already updated") from exc
    return _to_inquiry_response(inq)


@router.post("/inquiries/{inquiry_id}/facts", response_model=FactView, status_code=201)
async def add_fact(
    inquiry_id: str,
    body: AddFactRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> FactView:
    try:
        fact = await svc.add_fact(
            session, inquiry_id=inquiry_id, owner_user_id=principal.user_id,
            fact=svc.FactInput(key=body.key, value=body.value, origin=body.origin),
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    return _to_fact_view(fact)


@router.patch("/facts/{fact_id}", response_model=FactView)
async def correct_fact(
    fact_id: str,
    body: CorrectFactRequest,
    principal: Principal = Depends(get_principal),
    if_match: str | None = Header(default=None, alias="If-Match"),
    session: AsyncSession = Depends(get_session),
) -> FactView:
    try:
        new_fact = await svc.correct_fact(
            session, fact_id=fact_id, owner_user_id=principal.user_id,
            new_value=body.new_value,
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    except svc.StaleRevisionError as exc:
        raise conflict("stale_fact", "fact already superseded") from exc
    return _to_fact_view(new_fact)


@router.post("/inquiries/{inquiry_id}/messages", response_model=AgentReplyResponse)
async def ask_agent(
    inquiry_id: str,
    body: AskAgentRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    provider: ModelProvider = Depends(get_provider),
) -> AgentReplyResponse:
    # Ownership check + load current confirmed facts for context.
    try:
        facts = await svc.current_facts(
            session, inquiry_id=inquiry_id, owner_user_id=principal.user_id
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc

    # Optionally record the message as a confirmed fact.
    if body.remember_as:
        await svc.add_fact(
            session, inquiry_id=inquiry_id, owner_user_id=principal.user_id,
            fact=svc.FactInput(key=body.remember_as, value=body.message,
                               origin=svc.USER_ASSERTION),
        )
        facts = await svc.current_facts(
            session, inquiry_id=inquiry_id, owner_user_id=principal.user_id
        )

    confirmed = {f.key: f.value for f in facts if f.confirmation_state == svc.CONFIRMED}
    # No reviewed legal corpus is wired yet, so has_sources is False: the agent
    # gives preparation help and does not claim legal authority.
    reply = await explain(
        provider, narrative=body.message, confirmed_facts=confirmed, has_sources=False
    )
    return AgentReplyResponse(
        text=reply.text, model=reply.model, is_legal_authority=reply.is_legal_authority,
        confirmed_facts=[_to_fact_view(f) for f in facts
                         if f.confirmation_state == svc.CONFIRMED],
    )
