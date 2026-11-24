"""Authenticated private professional builder and firm onboarding."""

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.auth import Principal, get_principal
from app.core.config import Settings, get_settings
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.models.builder import BuilderGeneration
from app.models.durable import DurableTask, ProcessingJob
from app.models.identity import Membership, Organisation, User
from app.services import agent_builder as builder
from app.services import builder_work, invite_mail
from app.services import firm_invitations as invitations
from app.services import firm_service as firms
from app.services.professional_service import OwnershipError, PublicationError
from app.workers import dispatch as dispatch_service

router = APIRouter(prefix="/v1/professional", tags=["professional"])


class FirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=255)


class MemberRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    permissions: list[str] = Field(max_length=7)
    active: bool
    expected_revision: int = Field(ge=0)


@router.get("/firms")
async def my_firms(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    rows = (
        await session.execute(
            select(Organisation, Membership)
            .join(
                Membership,
                Membership.organisation_id == Organisation.id,
            )
            .where(
                Membership.user_id == principal.user_id,
                Membership.status == "active",
                Organisation.status == "active",
            )
        )
    ).all()
    from app.api.firm_presence import firm_handle_fields

    return {
        "user_id": principal.user_id,
        "permissions": sorted(firms.PERMISSIONS),
        "firms": [
            {"id": org.id, "name": org.name, "permissions": member.permissions.split(","),
             **await firm_handle_fields(session, org)}
            for org, member in rows
        ],
    }


@router.post("/firms", status_code=201)
async def create_firm(
    body: FirmRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    org = await firms.create(session, user_id=principal.user_id, name=body.name)
    return {"id": org.id, "name": org.name}


@router.get("/firms/{organisation_id}/members")
async def members(
    organisation_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        await firms.member_access(session, organisation_id, principal.user_id)
        # Each member's chosen display name, so colleagues are named rather than
        # shown as account IDs. Only members of this firm can read the list.
        rows = (
            await session.execute(
                select(Membership, User.display_name)
                .join(User, User.id == Membership.user_id)
                .where(
                    Membership.organisation_id == organisation_id,
                )
                .order_by(Membership.created_at)
            )
        ).all()
        return {
            "members": [
                {
                    "user_id": m.user_id,
                    "display_name": name,
                    "permissions": m.permissions.split(",") if m.permissions else [],
                    "active": m.status == "active",
                    "revision": m.revision,
                }
                for m, name in rows
            ]
        }
    except OwnershipError as exc:
        raise not_found() from exc


@router.put("/firms/{organisation_id}/members/{user_id}")
async def update_member(
    organisation_id: str,
    user_id: str,
    body: MemberRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        member = await firms.set_member(
            session,
            organisation_id=organisation_id,
            actor_id=principal.user_id,
            user_id=user_id,
            permissions=body.permissions,
            active=body.active,
            expected_revision=body.expected_revision,
        )
        return {"user_id": member.user_id, "revision": member.revision}
    except OwnershipError as exc:
        raise not_found() from exc
    except PublicationError as exc:
        raise Problem(409, "team_state", str(exc)) from exc


class InvitationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=320)
    permissions: list[str] = Field(min_length=1, max_length=8)


def _invitation_errors(exc: Exception) -> Exception:
    if isinstance(exc, OwnershipError | invitations.InvitationNotFound):
        return not_found()
    if isinstance(exc, invitations.InvalidInvitation):
        return Problem(422, "invitation_invalid", str(exc))
    if isinstance(exc, PublicationError):
        return Problem(409, "invitation_state", str(exc))
    return exc


@router.post("/firms/{organisation_id}/invitations", status_code=201)
async def invite(
    organisation_id: str, body: InvitationRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Invite an email with explicit permissions; the email is sent if mail is set up."""
    try:
        inv = await invitations.create(
            session, settings, organisation_id=organisation_id, actor_id=principal.user_id,
            email=body.email, permissions=body.permissions)
    except (OwnershipError, invitations.InvalidInvitation, PublicationError) as exc:
        raise _invitation_errors(exc) from exc
    return invitations.invitation_json(inv, settings)


@router.get("/firms/{organisation_id}/invitations")
async def pending_invitations(
    organisation_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        rows = await invitations.list_pending(
            session, organisation_id=organisation_id, actor_id=principal.user_id)
    except OwnershipError as exc:
        raise not_found() from exc
    return {"invitations": [invitations.invitation_json(i, settings) for i in rows],
            "email_enabled": invite_mail.mail_configured(settings)}


@router.post("/firms/{organisation_id}/invitations/{invitation_id}/resend")
async def resend_invitation(
    organisation_id: str, invitation_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        inv = await invitations.resend(
            session, settings, organisation_id=organisation_id, actor_id=principal.user_id,
            invitation_id=invitation_id)
    except (OwnershipError, invitations.InvitationNotFound, PublicationError) as exc:
        raise _invitation_errors(exc) from exc
    return invitations.invitation_json(inv, settings)


@router.post("/firms/{organisation_id}/invitations/{invitation_id}/revoke")
async def revoke_invitation(
    organisation_id: str, invitation_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        inv = await invitations.revoke(
            session, organisation_id=organisation_id, actor_id=principal.user_id,
            invitation_id=invitation_id)
    except (OwnershipError, invitations.InvitationNotFound) as exc:
        raise _invitation_errors(exc) from exc
    return invitations.invitation_json(inv, settings)


@router.get("/invitations/mine")
async def my_invitations(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Pending firm invitations addressed to this account's verified email."""
    return {"invitations": await invitations.mine(session, principal),
            "email_verified": principal.verified_email is not None}


@router.post("/invitations/{invitation_id}/accept")
async def accept_invitation(
    invitation_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        inv, already = await invitations.accept(session, principal, invitation_id)
    except invitations.InvitationNotFound as exc:
        # Unknown, expired, revoked or for another email: indistinguishable.
        raise not_found() from exc
    org = await session.get(Organisation, inv.organisation_id)
    return {"organisation_id": inv.organisation_id, "firm_name": org.name if org else None,
            "already_member": already}


@router.get("/profiles/{profile_id}/builder")
async def get_builder(
    profile_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        draft = await builder.load(session, profile_id, principal.user_id)
        result = await builder.view(session, draft, principal.user_id)
        await session.commit()
        return result
    except OwnershipError as exc:
        raise not_found() from exc


@router.post("/profiles/{profile_id}/builder")
async def builder_command(
    profile_id: str,
    body: builder.BuilderAction,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await builder.apply(
            session, profile_id=profile_id, user_id=principal.user_id, command=body
        )
    except OwnershipError as exc:
        raise not_found() from exc
    except PublicationError as exc:
        raise Problem(409, "builder_state", str(exc)) from exc


@router.post("/profiles/{profile_id}/builder/generations", status_code=202)
async def generate_workflow(
    profile_id: str,
    body: builder_work.GenerateRequest,
    background: BackgroundTasks,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    dispatcher: dispatch_service.WorkerDispatcher | None = Depends(dispatch_service.get_dispatcher),
) -> dict[str, Any]:
    try:
        request, job = await builder_work.enqueue(
            session,
            profile_id=profile_id,
            user_id=principal.user_id,
            command=body,
        )
    except OwnershipError as exc:
        raise not_found() from exc
    except PublicationError as exc:
        raise Problem(409, "builder_state", str(exc)) from exc
    if dispatcher is not None:
        background.add_task(
            _wake_generation,
            async_sessionmaker(session.bind, expire_on_commit=False),
            dispatcher,
            job.id,
        )
    return {
        "generation_id": request.id,
        "job_id": job.id,
        "task_id": request.task_id,
        "state": job.state,
        "dispatch_state": "scheduled" if dispatcher is not None else "not_configured",
    }


async def _wake_generation(
    sessions: async_sessionmaker[AsyncSession],
    dispatcher: dispatch_service.WorkerDispatcher,
    job_id: str,
) -> None:
    # The durable row is already committed. Reconciliation can recover a lost
    # wake, while the caller immediately receives an ID for status/cancellation.
    async with sessions() as session:
        await dispatch_service.dispatch_job(session, dispatcher, job_id)


@router.get("/profiles/{profile_id}/builder/generations/{generation_id}")
async def generation_status(
    profile_id: str,
    generation_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        from app.models.builder import AgentBuilderDraft

        generation = await session.get(BuilderGeneration, generation_id)
        draft = await session.get(AgentBuilderDraft, generation.draft_id) if generation else None
        if generation is None or draft is None or draft.profile_id != profile_id:
            raise not_found()
        if generation.actor_user_id != principal.user_id:
            await builder.access(session, profile_id, principal.user_id)
        # A requester can read status or cancel after team access is revoked;
        # this endpoint exposes no private draft or generated client content.
        job = (
            await session.execute(
                select(ProcessingJob).where(
                    ProcessingJob.builder_generation_id == generation.id,
                )
            )
        ).scalar_one()
        task = await session.get(DurableTask, generation.task_id)
        result = {
            "generation_id": generation.id,
            "job_id": job.id,
            "task_id": generation.task_id,
            "state": job.state,
            "reason": job.error,
            "task_state": task.state if task else "missing",
        }
        await session.commit()
        return result
    except OwnershipError as exc:
        raise not_found() from exc


@router.post("/profiles/{profile_id}/builder/generations/{generation_id}/cancel")
async def cancel_generation(
    profile_id: str,
    generation_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    from app.models.builder import AgentBuilderDraft
    from app.services import task_service

    generation = await session.get(BuilderGeneration, generation_id)
    draft = await session.get(AgentBuilderDraft, generation.draft_id) if generation else None
    if generation is None or draft is None or draft.profile_id != profile_id:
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
