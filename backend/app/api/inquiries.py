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

import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.documents import get_storage
from app.api.schemas import (
    AddFactRequest,
    AgentReplyResponse,
    AskAgentRequest,
    ConversationRequestView,
    CorrectFactRequest,
    CreateInquiryRequest,
    FactView,
    InquiryResponse,
    InquirySummaryResponse,
    MatterDeletionIntentView,
    MatterDeletionStatusResponse,
    MatterExportListResponse,
    MatterExportResponse,
    MatterListResponse,
    MatterSummaryItem,
    RenameInquiryRequest,
    RerunReplyRequest,
    RetainedWindowDisclosure,
    TimelineResponse,
    TimelineTurnView,
    UpdateInquiryRequest,
)
from app.core.auth import Principal, get_principal
from app.core.config import Settings, get_settings
from app.core.problem import Problem, conflict, not_found
from app.db.session import get_session
from app.documents.interfaces import ObjectStorage
from app.models.conversation import ConversationRequest, ConversationTurn
from app.models.durable import DurableTask, ProcessingJob
from app.models.identity import AgentIdentity
from app.models.inquiry import Fact, Inquiry
from app.models.matter_lifecycle import (
    MatterDeletionIntent,
    MatterDeletionRequest,
    MatterExportPackage,
)
from app.models.network import AgentMessage, ThreadControlOperation
from app.services import (
    allowance_estimate,
    budget_policy,
    conversation_work,
    guest_chat,
    matter_lifecycle,
    people,
    task_service,
)
from app.services import inquiry_service as svc
from app.services import mandate_service as mandate_svc
from app.services import professional_service as prof_svc
from app.services.display_names import NameTooLongError
from app.workers import dispatch as dispatch_svc

router = APIRouter(prefix="/v1", tags=["inquiries"])


def _to_inquiry_response(inq: Inquiry) -> InquiryResponse:
    return InquiryResponse(
        id=inq.id, jurisdiction=inq.jurisdiction, topic=inq.topic,
        conversation_language=inq.conversation_language,
        desired_outcome=inq.desired_outcome, status=inq.status, revision=inq.revision,
        title=inq.title,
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
            from app.services import handle_service
            data["recipient_handle"] = (
                await handle_service.active_by_agent(session, [agent.id])).get(agent.id)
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
            data["reply_scope"] = msg.reply_scope
            if msg.provenance == "human_authored":
                operation = (await session.execute(select(ThreadControlOperation).where(
                    ThreadControlOperation.result_message_id == msg.id,
                ))).scalar_one_or_none()
                data["human_author_display_name"] = await people.acting_person_name(
                    session, operation.actor_user_id if operation else None)
    elif data.get("human_author_user_id"):
        data["human_author_display_name"] = await people.acting_person_name(
            session, data["human_author_user_id"])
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
        created_at=t.created_at.isoformat() if t.created_at else None,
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
    previews = await svc.first_message_previews(
        session, inquiry_ids=[m.id for m in matters], owner_user_id=principal.user_id,
    )
    return MatterListResponse(
        matters=[
            MatterSummaryItem(
                id=m.id, topic=m.topic, jurisdiction=m.jurisdiction,
                status=m.status, created_at=m.created_at.isoformat(),
                preview=previews.get(m.id), title=m.title,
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
        expected = int(if_match.strip()) if if_match is not None else None
    except ValueError as exc:
        raise Problem(400, "invalid_if_match", "If-Match must be the inquiry revision") from exc
    try:
        inq = await svc.update_inquiry(
            session, inquiry_id=inquiry_id, owner_user_id=principal.user_id,
            jurisdiction=body.jurisdiction, topic=body.topic,
            desired_outcome=body.desired_outcome, expected_revision=expected,
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    except svc.StaleRevisionError as exc:
        raise conflict("stale_inquiry", "inquiry already updated") from exc
    except svc.InvalidationError as exc:
        raise Problem(500, "update_rolled_back", "The update was not saved.") from exc
    return _to_inquiry_response(inq)


@router.put("/inquiries/{inquiry_id}/title", response_model=InquiryResponse)
async def rename_inquiry(
    inquiry_id: str,
    body: RenameInquiryRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> InquiryResponse:
    """Rename a chat. The name is the owner's own: it is not the matter's topic,
    is never sent with a request, and so changes no consent, preview or check."""
    try:
        inq = await svc.rename_inquiry(
            session, inquiry_id=inquiry_id, owner_user_id=principal.user_id, title=body.title,
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    except NameTooLongError as exc:
        raise Problem(422, "name_too_long", str(exc)) from exc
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
        raise Problem(500, "correction_rolled_back", "The correction was not saved.") from exc
    return _to_fact_view(new_fact)


async def _conversation_view(
    session: AsyncSession, request: ConversationRequest, job: ProcessingJob,
    *, include_reply: bool = False, dispatch_state: str | None = None,
) -> ConversationRequestView:
    task = await session.get(DurableTask, request.task_id, populate_existing=True)
    result = None
    if include_reply and job.state == "done":
        outcome = json.loads(job.outcome or "{}")
        turn = (await session.get(ConversationTurn, outcome["reply_turn_id"])
                if outcome.get("reply_turn_id") else None)
        if (turn is not None and turn.owner_user_id == request.owner_user_id
                and turn.inquiry_id == request.inquiry_id):
            facts = await svc.current_facts(
                session, inquiry_id=request.inquiry_id, owner_user_id=request.owner_user_id,
            )
            result = AgentReplyResponse(
                text=turn.text, model=outcome.get("model", ""), is_legal_authority=False,
                confirmed_facts=[_to_fact_view(f) for f in facts
                                 if f.confirmation_state == svc.CONFIRMED],
                candidate_facts=[_to_fact_view(f) for f in facts
                                 if f.confirmation_state == svc.CANDIDATE],
                assessment=(json.loads(turn.data or "{}")
                            if turn.kind == "legal_assessment" else None),
            )
            if result.assessment is not None:
                result.is_legal_authority = bool(result.assessment.get("is_legal_authority"))
    if dispatch_state is None:
        dispatch_state = ("dispatched" if job.dispatched_at else
                          "pending_retry" if job.dispatch_attempts else "not_dispatched")
    return ConversationRequestView(
        request_id=request.id, client_request_id=request.client_request_id,
        user_turn_id=request.user_turn_id, task_id=request.task_id, job_id=job.id,
        state=job.state, task_state=task.state if task else "unavailable",
        dispatch_state=dispatch_state, reason=job.error, reply=result,
    )


@router.post("/inquiries/{inquiry_id}/messages", response_model=ConversationRequestView,
             status_code=202)
async def ask_agent(
    inquiry_id: str,
    body: AskAgentRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    dispatcher: dispatch_svc.WorkerDispatcher | None = Depends(dispatch_svc.get_dispatcher),
    settings: Settings = Depends(get_settings),
) -> ConversationRequestView:
    # Guests get a few free replies; the next message asks them to sign in
    # before anything is created (a retry of an accepted message still passes).
    await guest_chat.enforce_free_replies(
        session, settings, principal, inquiry_id=inquiry_id,
        client_request_id=body.client_request_id)
    try:
        request, job = await conversation_work.enqueue(
            session, inquiry_id=inquiry_id, owner_user_id=principal.user_id,
            message=body.message, client_request_id=body.client_request_id,
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    except (conversation_work.ConversationConflict, task_service.TaskStateError) as exc:
        raise conflict("conversation_conflict", str(exc)) from exc
    dispatched = await dispatch_svc.dispatch_job(session, dispatcher, job.id)
    return await _conversation_view(session, request, job, dispatch_state=dispatched)


@router.post("/inquiries/{inquiry_id}/requests/{request_id}/rerun",
             response_model=ConversationRequestView, status_code=202)
async def rerun_reply(
    inquiry_id: str,
    request_id: str,
    body: RerunReplyRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    dispatcher: dispatch_svc.WorkerDispatcher | None = Depends(dispatch_svc.get_dispatcher),
    settings: Settings = Depends(get_settings),
) -> ConversationRequestView:
    """Try a failed reply again for the same message, without sending it again.

    Only the latest message's failed reply can be run again; it is admitted
    against today's allowance like any reply. Repeating the call after it was
    run again returns the request as it is now."""
    await guest_chat.enforce_rerun(session, settings, principal)
    # Nothing is queued when today's allowance is already used up: the run
    # would only fail again. Admission still decides each call.
    try:
        today = await budget_policy.remaining_today(session, principal.user_id)
    except budget_policy.BudgetPolicyConflict as exc:
        raise Problem(409, "model_budget_policy", str(exc)) from exc
    if (today["tokens_available"] < 2 or today["cost_available_usd_nanos"] <= 0
            or today["model_calls_available"] < allowance_estimate.CHAT_REPLY_MODEL_CALLS):
        await session.rollback()
        raise Problem(429, "usage_limit_reached",
                      "You've used today's allowance. It starts again at "
                      f"{today['resets_at'][11:16]} UTC.")
    try:
        request, job = await conversation_work.rerun(
            session, inquiry_id=inquiry_id, owner_user_id=principal.user_id,
            request_id=request_id, expected_task_id=body.expected_task_id,
        )
    except svc.OwnershipError as exc:
        await session.rollback()
        raise not_found() from exc
    except (conversation_work.ConversationConflict, task_service.TaskStateError) as exc:
        await session.rollback()
        raise conflict("conversation_conflict", str(exc)) from exc
    dispatched = await dispatch_svc.dispatch_job(session, dispatcher, job.id)
    return await _conversation_view(session, request, job, dispatch_state=dispatched)


@router.get("/inquiries/{inquiry_id}/requests", response_model=list[ConversationRequestView])
async def conversation_requests(
    inquiry_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> list[ConversationRequestView]:
    try:
        await svc._load_owned(session, inquiry_id, principal.user_id)
    except svc.OwnershipError as exc:
        raise not_found() from exc
    rows = (await session.execute(select(ConversationRequest, ProcessingJob).join(
        ProcessingJob, ProcessingJob.conversation_request_id == ConversationRequest.id,
    ).where(ConversationRequest.inquiry_id == inquiry_id,
            ConversationRequest.owner_user_id == principal.user_id)
        .order_by(ConversationRequest.created_at.desc(), ConversationRequest.id.desc())
        .limit(20))).all()
    return [await _conversation_view(session, request, job) for request, job in rows]


@router.get("/inquiries/{inquiry_id}/requests/{request_id}", response_model=ConversationRequestView)
async def conversation_request(
    inquiry_id: str, request_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ConversationRequestView:
    try:
        await svc._load_owned(session, inquiry_id, principal.user_id)
    except svc.OwnershipError as exc:
        raise not_found() from exc
    row = (await session.execute(select(ConversationRequest, ProcessingJob).join(
        ProcessingJob, ProcessingJob.conversation_request_id == ConversationRequest.id,
    ).where(ConversationRequest.id == request_id, ConversationRequest.inquiry_id == inquiry_id,
            ConversationRequest.owner_user_id == principal.user_id))).one_or_none()
    if row is None:
        raise not_found()
    return await _conversation_view(session, row[0], row[1], include_reply=True)


# --- Owner-only revisioned Matter export & atomic deletion (Req 25) ---------


def _to_export_response(pkg: MatterExportPackage) -> MatterExportResponse:
    payload: dict[str, Any] | None = None
    if pkg.state == "ready" and pkg.package_payload:
        payload = json.loads(pkg.package_payload)
    return MatterExportResponse(
        id=pkg.id,
        matter_id=pkg.matter_id,
        matter_revision=pkg.matter_revision,
        state=pkg.state,
        format_version=pkg.format_version,
        exported_at=pkg.exported_at.isoformat() if pkg.exported_at else None,
        package_hash=pkg.package_hash,
        package_reference=pkg.package_reference,
        stale_reason=pkg.stale_reason,
        package=payload,
    )


def _to_deletion_response(
    req: MatterDeletionRequest, intents: list[MatterDeletionIntent]
) -> MatterDeletionStatusResponse:
    return MatterDeletionStatusResponse(
        id=req.id,
        matter_id=req.matter_id,
        deletion_generation=req.deletion_generation,
        state=req.state,
        committed_at=req.committed_at.isoformat(),
        completed_at=req.completed_at.isoformat() if req.completed_at else None,
        outstanding_retention_classes=list(req.outstanding_retention_classes or []),
        retained_windows=[
            RetainedWindowDisclosure(**w) for w in (req.retained_windows or [])
        ],
        intents=[
            MatterDeletionIntentView(
                id=i.id,
                target=i.target,
                retention_class=i.retention_class,
                status=i.status,
                receipt_reference=i.receipt_reference,
                acknowledged_at=i.acknowledged_at.isoformat() if i.acknowledged_at else None,
                attempts=i.attempts,
                last_error_code=i.last_error_code,
            )
            for i in intents
        ],
    )


@router.post(
    "/inquiries/{inquiry_id}/exports",
    response_model=MatterExportResponse,
    status_code=201,
)
async def create_matter_export(
    inquiry_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MatterExportResponse:
    try:
        pkg = await matter_lifecycle.create_matter_export(
            session, inquiry_id=inquiry_id, owner_user_id=principal.user_id
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    if pkg.state == "stale":
        raise conflict("export_stale", "Matter changed before export finalised")
    return _to_export_response(pkg)


@router.get("/inquiries/{inquiry_id}/exports", response_model=MatterExportListResponse)
async def list_matter_exports(
    inquiry_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MatterExportListResponse:
    try:
        packages = await matter_lifecycle.list_matter_exports(
            session, inquiry_id=inquiry_id, owner_user_id=principal.user_id
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    return MatterExportListResponse(exports=[_to_export_response(p) for p in packages])


@router.get(
    "/inquiries/{inquiry_id}/exports/{export_id}",
    response_model=MatterExportResponse,
)
async def get_matter_export(
    inquiry_id: str,
    export_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MatterExportResponse:
    try:
        pkg = await matter_lifecycle.get_matter_export(
            session,
            inquiry_id=inquiry_id,
            export_id=export_id,
            owner_user_id=principal.user_id,
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    return _to_export_response(pkg)


@router.delete("/inquiries/{inquiry_id}", response_model=MatterDeletionStatusResponse)
async def delete_matter(
    inquiry_id: str,
    response: Response,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    storage: ObjectStorage | None = Depends(get_storage),
) -> MatterDeletionStatusResponse:
    try:
        req = await matter_lifecycle.delete_matter(
            session, inquiry_id=inquiry_id, owner_user_id=principal.user_id
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    except matter_lifecycle.MatterDeletionError as exc:
        raise Problem(500, "deletion_rolled_back", "Matter deletion was not saved.") from exc
    if req.state == "pending":
        req = await matter_lifecycle.reconcile_matter_deletion(
            session, storage, inquiry_id=inquiry_id, owner_user_id=principal.user_id
        )
    req, intents = await matter_lifecycle.get_matter_deletion(
        session, inquiry_id=inquiry_id, owner_user_id=principal.user_id
    )
    response.status_code = 200 if req.state == "completed" else 202
    return _to_deletion_response(req, intents)


@router.get("/inquiries/{inquiry_id}/deletion", response_model=MatterDeletionStatusResponse)
async def get_matter_deletion(
    inquiry_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MatterDeletionStatusResponse:
    try:
        req, intents = await matter_lifecycle.get_matter_deletion(
            session, inquiry_id=inquiry_id, owner_user_id=principal.user_id
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    return _to_deletion_response(req, intents)
