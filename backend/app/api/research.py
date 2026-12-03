"""Legal research and assessments (docs/10 s4-s6, tasks 5.8-5.12).

Every route is owner-scoped: a matter or plan that is not the caller's is
indistinguishable from a missing one (404). Request bodies are parsed by hand so a
validation failure never echoes the question. Neither the question, any query, nor
evidence text appears in a URL, a log line or an error body; the typed outcome is
returned in the response and written to the matter timeline.

Start is idempotent on `client_request_id`. Research runs in the durable worker;
a Cloud Scheduler call to the existing POST /tasks/reconcile resumes expired waits,
rechecks evidence-gap plans whose coverage changed and consumes the change feed.
"""
from __future__ import annotations

from datetime import date
from typing import Any, TypeVar

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.config import Settings, get_settings
from app.core.problem import Problem, conflict, not_found
from app.db.session import get_session
from app.documents import service as document_service
from app.models.research import LegalAssessmentRevision
from app.research import adapter, release
from app.research import service as research
from app.services import inquiry_service, task_service
from app.workers import dispatch as dispatch_svc

router = APIRouter(prefix="/v1/matters", tags=["research"])


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class StartResearchBody(_Body):
    client_request_id: str = Field(min_length=1, max_length=64)
    question: str = Field(min_length=1, max_length=4000)
    as_of: date | None = None
    as_of_omitted: bool = False
    current_law: bool = False
    review_scope_id: str | None = Field(default=None, min_length=1, max_length=32)
    explanation_language: str | None = Field(default=None, min_length=2, max_length=16)


T = TypeVar("T", bound=BaseModel)


async def _parse(request: Request, model: type[T]) -> T:
    try:
        return model.model_validate(await request.json())
    except (ValidationError, ValueError):
        raise Problem(422, "invalid_request", "The request body is not valid.") from None


async def _matter(session: AsyncSession, matter_id: str, principal: Principal) -> None:
    try:
        await inquiry_service._load_owned(session, matter_id, principal.user_id)
    except inquiry_service.OwnershipError:
        raise not_found() from None


async def _plan(
    session: AsyncSession, matter_id: str, plan_id: str, principal: Principal,
) -> Any:
    try:
        return await research.load_plan(
            session, plan_id=plan_id, matter_id=matter_id, owner_user_id=principal.user_id)
    except inquiry_service.OwnershipError:
        raise not_found() from None


@router.post("/{matter_id}/research", status_code=202)
async def start_research(
    matter_id: str, request: Request, response: Response,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    dispatcher: dispatch_svc.WorkerDispatcher | None = Depends(dispatch_svc.get_dispatcher),
) -> dict[str, Any]:
    body = await _parse(request, StartResearchBody)
    try:
        started = await research.start(
            session, matter_id=matter_id, owner_user_id=principal.user_id,
            client_request_id=body.client_request_id, question=body.question,
            as_of=body.as_of, as_of_omitted=body.as_of_omitted, current_law=body.current_law,
            review_scope_id=body.review_scope_id, explanation_language=body.explanation_language)
    except inquiry_service.OwnershipError:
        await session.rollback()
        raise not_found() from None
    except document_service.DocumentNotFound:
        await session.rollback()
        raise not_found() from None
    except (research.ResearchConflict, task_service.TaskStateError) as exc:
        await session.rollback()
        raise conflict("research_conflict", str(exc)) from None
    dispatch_state = "not_needed"
    if started.job is not None:
        dispatch_state = await dispatch_svc.dispatch_job(session, dispatcher, started.job.id)
    if not started.created:
        response.status_code = 200
    view = await research.plan_view(session, started.plan)
    view["created"] = started.created
    view["dispatch_state"] = dispatch_state
    return view


@router.get("/{matter_id}/research")
async def list_research(
    matter_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """The matter's latest research runs, newest first, whatever their outcome.

    A blocked, waiting or stopped run has no assessment, so without this list it
    would vanish from the page once it ended (manual test 2 December 2026, D5)."""
    from app.models.research import ResearchPlan

    await _matter(session, matter_id, principal)
    plans = (await session.execute(select(ResearchPlan).where(
        ResearchPlan.matter_id == matter_id, ResearchPlan.owner_user_id == principal.user_id,
    ).order_by(ResearchPlan.created_at.desc(), ResearchPlan.id.desc()).limit(10)
    )).scalars().all()
    return {"plans": [await research.plan_view(session, p) for p in plans]}


@router.get("/{matter_id}/research/{plan_id}")
async def get_research(
    matter_id: str, plan_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    plan = await _plan(session, matter_id, plan_id, principal)
    return await research.plan_view(session, plan)


@router.post("/{matter_id}/research/{plan_id}/recheck", status_code=202)
async def recheck_research(
    matter_id: str, plan_id: str, response: Response,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    dispatcher: dispatch_svc.WorkerDispatcher | None = Depends(dispatch_svc.get_dispatcher),
) -> dict[str, Any]:
    """Matter reopened: re-run an evidence-gap/stale/blocked plan, or re-resolve a
    plan that was waiting on the user. The run compares current coverage with what
    the plan recorded and ends quietly when nothing has been published."""
    plan = await _plan(session, matter_id, plan_id, principal)
    try:
        started = await research.recheck(session, plan=plan)
    except (research.ResearchConflict, task_service.TaskStateError) as exc:
        await session.rollback()
        raise conflict("research_conflict", str(exc)) from None
    dispatch_state = "not_needed"
    if started.job is not None and started.created:
        dispatch_state = await dispatch_svc.dispatch_job(session, dispatcher, started.job.id)
    if not started.created:
        response.status_code = 200
    view = await research.plan_view(session, started.plan)
    view["created"] = started.created
    view["dispatch_state"] = dispatch_state
    return view


@router.get("/{matter_id}/assessments")
async def list_assessments(
    matter_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _matter(session, matter_id, principal)
    rows = (await session.execute(select(LegalAssessmentRevision).where(
        LegalAssessmentRevision.matter_id == matter_id,
        LegalAssessmentRevision.owner_user_id == principal.user_id,
    ).order_by(LegalAssessmentRevision.created_at.desc(), LegalAssessmentRevision.id)
        .limit(50))).scalars()
    return {"items": [research.assessment_view(r, full=False) for r in rows]}


async def _assessment(
    session: AsyncSession, matter_id: str, assessment_id: str, principal: Principal,
) -> LegalAssessmentRevision:
    row = (await session.execute(select(LegalAssessmentRevision).where(
        LegalAssessmentRevision.id == assessment_id,
        LegalAssessmentRevision.matter_id == matter_id,
        LegalAssessmentRevision.owner_user_id == principal.user_id,
    ).execution_options(populate_existing=True))).scalar_one_or_none()
    if row is None:
        raise not_found()
    return row


@router.get("/{matter_id}/assessments/{assessment_id}")
async def get_assessment(
    matter_id: str, assessment_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    row = await _assessment(session, matter_id, assessment_id, principal)
    return research.assessment_view(row, full=True)


@router.post("/{matter_id}/assessments/{assessment_id}/recheck")
async def recheck_assessment(
    matter_id: str, assessment_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Currentness recheck of the cited units immediately before release or dispatch."""
    row = await _assessment(session, matter_id, assessment_id, principal)
    handle = adapter.get_handle()
    if handle.client is None:
        raise Problem(503, "research_unavailable", "The legal research service is not available.")
    from app.services.task_service import database_time

    async with handle.client as client:
        result = await release.recheck_assessment(
            session, client, row, settings=settings, now=await database_time(session))
    row = await _assessment(session, matter_id, assessment_id, principal)
    return {**result, "assessment": research.assessment_view(row, full=True)}
