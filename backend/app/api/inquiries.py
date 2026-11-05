"""Inquiry endpoints (R01, R02, R11).

All mutations derive the owner from the authenticated principal. Jurisdiction and
conversation language are stored independently. PATCH /inquiries uses If-Match on
the inquiry revision; a stale write returns 409. PATCH /facts uses If-Match on
the fact version (missing -> 428, mismatch -> 412) and atomically invalidates
every artefact that depended on the old value.

Conversations and the matter timeline are persisted server-side: a user message
is stored as a turn, the model proposes discrete candidate facts with provenance
to that turn (never a single opaque "note"), and the agent reply is stored as a
turn. Reloading the app lists the user's matters and replays the timeline.
"""
from __future__ import annotations

from typing import Any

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
    MatterListResponse,
    MatterSummaryItem,
    TimelineResponse,
    TimelineTurnView,
    UpdateInquiryRequest,
)
from app.core.auth import Principal, get_principal
from app.core.problem import Problem, conflict, not_found
from app.db.session import get_session
from app.llm.base import ModelProvider
from app.llm.factory import get_provider
from app.models.conversation import ConversationTurn
from app.models.identity import AgentIdentity
from app.models.inquiry import Fact, Inquiry
from app.models.network import AgentMessage
from app.services import extraction as extract_svc
from app.services import inquiry_service as svc
from app.services import mandate_service as mandate_svc
from app.services import professional_service as prof_svc
from app.services.personal_agent import explain

router = APIRouter(prefix="/v1", tags=["inquiries"])


def _to_inquiry_response(inq: Inquiry) -> InquiryResponse:
    return InquiryResponse(
        id=inq.id, jurisdiction=inq.jurisdiction, topic=inq.topic,
        conversation_language=inq.conversation_language,
        desired_outcome=inq.desired_outcome, status=inq.status, revision=inq.revision,
    )


def _to_fact_view(f: Fact) -> FactView:
    return FactView(
        id=f.id, key=f.key, value=f.value, origin=f.origin,
        confirmation_state=f.confirmation_state, version=f.version,
        source_turn_id=f.source_turn_id, source_quote=f.source_quote,
        controlled_key=f.controlled_key,
    )


async def _enrich_event(session: AsyncSession, data: dict[str, Any]) -> dict[str, Any]:
    """Resolve display details for a persisted network event from server data:
    the responding agent's name/owner and, for a reply, the real reply text. The
    event row only stores ids; nothing here is canned or client-supplied."""
    import json
    agent_id = data.get("recipient_agent_id")
    if agent_id:
        agent = await session.get(AgentIdentity, agent_id)
        if agent is not None:
            config = await prof_svc.published_config_for_agent(session, agent.id)
            data["recipient_display_name"] = (
                config.display_name if config else agent.display_name
            )
            data["responding_owner_display_name"] = await mandate_svc._owner_display_name(
                session, agent
            )
    reply_id = data.get("reply_message_id")
    if reply_id:
        msg = await session.get(AgentMessage, reply_id)
        if msg is not None:
            try:
                payload = json.loads(msg.payload or "{}")
            except (json.JSONDecodeError, TypeError):
                payload = {}
            data["reply_text"] = (
                payload.get("text") if isinstance(payload, dict) else None
            ) or msg.payload
            data["provenance"] = msg.provenance or data.get("provenance")
    return data


def _to_turn_view(t: ConversationTurn, data: dict[str, Any] | None = None) -> TimelineTurnView:
    import json
    if data is None:
        try:
            data = json.loads(t.data or "{}")
        except (json.JSONDecodeError, TypeError):
            data = {}
    return TimelineTurnView(
        id=t.id, role=t.role, text=t.text, kind=t.kind or None, data=data, seq=t.seq,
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


@router.get("/inquiries", response_model=MatterListResponse)
async def list_inquiries(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MatterListResponse:
    """Discovery: the caller's matters, newest first, for pick/resume on load."""
    matters = await svc.list_inquiries(session, owner_user_id=principal.user_id)
    return MatterListResponse(
        matters=[
            MatterSummaryItem(
                id=m.id, topic=m.topic, jurisdiction=m.jurisdiction,
                status=m.status, created_at=m.created_at.isoformat(),
            )
            for m in matters
        ]
    )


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
    if inq is None:
        raise not_found()
    confirmed = [_to_fact_view(f) for f in facts if f.confirmation_state == svc.CONFIRMED]
    candidates = [_to_fact_view(f) for f in facts if f.confirmation_state == svc.CANDIDATE]
    return InquirySummaryResponse(
        inquiry=_to_inquiry_response(inq),
        confirmed_facts=confirmed, open_questions=candidates,
    )


@router.get("/inquiries/{inquiry_id}/timeline", response_model=TimelineResponse)
async def inquiry_timeline(
    inquiry_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> TimelineResponse:
    """The persisted timeline for a matter (owner-scoped; 404 for others)."""
    try:
        turns = await svc.timeline(
            session, inquiry_id=inquiry_id, owner_user_id=principal.user_id
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    import json
    views = []
    for t in turns:
        try:
            data = json.loads(t.data or "{}")
        except (json.JSONDecodeError, TypeError):
            data = {}
        if t.role == "event":
            data = await _enrich_event(session, data)
        views.append(_to_turn_view(t, data))
    return TimelineResponse(turns=views)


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


@router.post("/facts/{fact_id}/confirm", response_model=FactView)
async def confirm_fact(
    fact_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> FactView:
    """Confirm a candidate fact. Only confirmed facts are ever shareable."""
    try:
        fact = await svc.confirm_fact(
            session, fact_id=fact_id, owner_user_id=principal.user_id
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    except svc.StaleRevisionError as exc:
        raise conflict("stale_fact", str(exc)) from exc
    return _to_fact_view(fact)


@router.post("/facts/{fact_id}/reject", response_model=FactView)
async def reject_fact(
    fact_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> FactView:
    """Reject a candidate fact. It is removed from retrieval and never shared."""
    try:
        fact = await svc.reject_fact(
            session, fact_id=fact_id, owner_user_id=principal.user_id
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    except svc.StaleRevisionError as exc:
        raise conflict("stale_fact", str(exc)) from exc
    return _to_fact_view(fact)


@router.patch("/facts/{fact_id}", response_model=FactView)
async def correct_fact(
    fact_id: str,
    body: CorrectFactRequest,
    principal: Principal = Depends(get_principal),
    if_match: str | None = Header(default=None, alias="If-Match"),
    session: AsyncSession = Depends(get_session),
) -> FactView:
    """Correct a fact. REQUIRES If-Match carrying the fact's current version:
    missing -> 428, mismatch -> 412. On success a new version supersedes the old
    one and every dependent artefact is invalidated in the same transaction."""
    try:
        new_fact = await svc.correct_fact(
            session, fact_id=fact_id, owner_user_id=principal.user_id,
            new_value=body.new_value, if_match=if_match,
        )
    except svc.MissingIfMatchError as exc:
        raise Problem(428, "if_match_required", str(exc)) from exc
    except svc.OwnershipError as exc:
        raise not_found() from exc
    except svc.StaleRevisionError as exc:
        raise Problem(412, "precondition_failed", str(exc)) from exc
    except svc.InvalidationError as exc:
        # A dependent invalidation failed; nothing was changed.
        raise Problem(500, "correction_rolled_back", str(exc)) from exc
    return _to_fact_view(new_fact)


@router.post("/inquiries/{inquiry_id}/messages", response_model=AgentReplyResponse)
async def ask_agent(
    inquiry_id: str,
    body: AskAgentRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    provider: ModelProvider = Depends(get_provider),
) -> AgentReplyResponse:
    # Ownership check + load current facts for context.
    try:
        await svc.current_facts(
            session, inquiry_id=inquiry_id, owner_user_id=principal.user_id
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc

    history = await svc.conversation_context(
        session, inquiry_id=inquiry_id, owner_user_id=principal.user_id
    )

    # 1. Persist the user's message as a turn (the timeline is durable).
    user_turn = await svc.add_turn(
        session, inquiry_id=inquiry_id, owner_user_id=principal.user_id,
        role="user", text=body.message, commit=False,
    )

    # 2. Deliberate extraction: the model proposes DISCRETE candidate facts with
    #    provenance to this turn. Each is stored as a candidate (never confirmed,
    #    never shareable until the user confirms it). No canned extraction.
    try:
        extracted = await extract_svc.extract_facts(provider, message=body.message)
    except Exception:  # noqa: BLE001 — extraction failure must not lose the turn
        extracted = extract_svc.ExtractedFacts(facts=[])
    for ef in extracted.facts:
        key = (ef.key or "").strip()
        value = (ef.value or "").strip()
        if not key or not value:
            continue
        await svc.add_fact(
            session, inquiry_id=inquiry_id, owner_user_id=principal.user_id,
            fact=svc.FactInput(
                key=key, value=value, origin=svc.EXTRACTED,
                source_turn_id=user_turn.id, source_quote=(ef.quote or None),
                controlled_key=extract_svc.is_controlled(key),
            ),
            commit=False,
        )

    # 3. The personal agent reasons over CONFIRMED facts only (candidates are not
    #    yet trusted). No reviewed legal corpus is wired, so has_sources is False.
    facts = await svc.current_facts(
        session, inquiry_id=inquiry_id, owner_user_id=principal.user_id
    )
    confirmed = {f.key: f.value for f in facts if f.confirmation_state == svc.CONFIRMED}
    reply = await explain(
        provider, narrative=body.message, confirmed_facts=confirmed, history=history,
        has_sources=False,
    )

    # 4. Persist the agent reply as a turn and commit everything together.
    await svc.add_turn(
        session, inquiry_id=inquiry_id, owner_user_id=principal.user_id,
        role="agent", text=reply.text, commit=False,
    )
    await session.commit()

    facts = await svc.current_facts(
        session, inquiry_id=inquiry_id, owner_user_id=principal.user_id
    )
    return AgentReplyResponse(
        text=reply.text, model=reply.model, is_legal_authority=reply.is_legal_authority,
        confirmed_facts=[_to_fact_view(f) for f in facts
                         if f.confirmation_state == svc.CONFIRMED],
        candidate_facts=[_to_fact_view(f) for f in facts
                         if f.confirmation_state == svc.CANDIDATE],
    )
