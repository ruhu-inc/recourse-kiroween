"""The agent builder's Test tab: a private, budgeted test reply (manual test B3).

Only people who can edit the agent may start or read a test. Nothing is sent.
"""

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.models.builder import AgentBuilderDraft, BuilderGeneration
from app.services import agent_builder as builder
from app.services import builder_test_reply as test_reply
from app.services import task_service
from app.services.professional_service import OwnershipError, PublicationError
from app.workers import dispatch as dispatch_service

router = APIRouter(prefix="/v1/professional", tags=["professional"])


@router.post("/profiles/{profile_id}/builder/test-replies", status_code=202)
async def start_test_reply(
    profile_id: str,
    body: test_reply.TestReplyRequest,
    background: BackgroundTasks,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    dispatcher: dispatch_service.WorkerDispatcher | None = Depends(dispatch_service.get_dispatcher),
) -> dict[str, Any]:
    try:
        request, job = await test_reply.enqueue(
            session, profile_id=profile_id, user_id=principal.user_id, command=body,
        )
    except OwnershipError as exc:
        raise not_found() from exc
    except PublicationError as exc:
        raise Problem(409, "builder_state", str(exc)) from exc
    if dispatcher is not None:
        background.add_task(
            _wake,
            async_sessionmaker(session.bind, expire_on_commit=False),
            dispatcher,
            job.id,
        )
    return {
        "generation_id": request.id,
        "job_id": job.id,
        "state": job.state,
        "dispatch_state": "scheduled" if dispatcher is not None else "not_configured",
    }


async def _wake(
    sessions: async_sessionmaker[AsyncSession],
    dispatcher: dispatch_service.WorkerDispatcher,
    job_id: str,
) -> None:
    async with sessions() as session:
        await dispatch_service.dispatch_job(session, dispatcher, job_id)


@router.get("/profiles/{profile_id}/builder/test-replies/{generation_id}")
async def test_reply_status(
    profile_id: str,
    generation_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await test_reply.status(
            session, profile_id=profile_id, generation_id=generation_id,
            user_id=principal.user_id,
        )
    except OwnershipError as exc:
        raise not_found() from exc


@router.post("/profiles/{profile_id}/builder/test-replies/{generation_id}/cancel")
async def cancel_test_reply(
    profile_id: str,
    generation_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    generation = await session.get(BuilderGeneration, generation_id)
    draft = await session.get(AgentBuilderDraft, generation.draft_id) if generation else None
    if (generation is None or draft is None or draft.profile_id != profile_id
            or not test_reply.is_test(generation)):
        raise not_found()
    if generation.actor_user_id != principal.user_id:
        try:
            await builder.access(session, profile_id, principal.user_id)
        except OwnershipError as exc:
            raise not_found() from exc
    await task_service.cancel(
        session, task_id=generation.task_id, owner_user_id=generation.actor_user_id
    )
    return {"state": "cancelled"}
