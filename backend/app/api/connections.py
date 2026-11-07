"""Professional networking only. These endpoints do not accept client material."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.services import connections as svc

router = APIRouter(prefix="/v1/connections", tags=["connections"])


class Operation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation_id: str = Field(min_length=1, max_length=128)
    actor_profile_id: str = Field(min_length=32, max_length=32)
    expected_revision: int = Field(ge=0, strict=True)


class StartConnection(Operation):
    peer_profile_id: str = Field(min_length=32, max_length=32)
    action: Literal["request", "block"] = "request"


class RespondConnection(Operation):
    action: Literal["accept", "decline", "block"]


class OwnProfile(BaseModel):
    id: str
    display_name: str
    available: bool


class ConnectionView(BaseModel):
    id: str
    revision: int
    state: Literal["pending", "accepted", "declined", "blocked"]
    peer_profile_id: str
    peer_display_name: str
    direction: Literal["outgoing", "incoming", "none"]
    blocked_by_you: bool
    can_request: bool
    can_respond: bool


class ConnectionPage(BaseModel):
    connections: list[ConnectionView]
    before: str | None


class DirectoryItem(BaseModel):
    id: str
    display_name: str
    connection: ConnectionView | None
    can_request: bool


class DirectoryPage(BaseModel):
    profiles: list[DirectoryItem]
    after: str | None


class ConnectionResult(BaseModel):
    command_id: str
    committed_revision: int
    replayed: bool
    connection: ConnectionView


def _problem(exc: Exception) -> Problem:
    if isinstance(exc, svc.ConnectionAccessError):
        return not_found()
    if isinstance(exc, svc.ConnectionRateLimit):
        return Problem(429, "connection_rate_limit", str(exc))
    return Problem(409, "connection_state", str(exc))


@router.get("/profiles", response_model=list[OwnProfile])
async def profiles(
    principal: Principal = Depends(get_principal), session: AsyncSession = Depends(get_session)
) -> Any:
    return await svc.profiles(session, principal.user_id)


@router.get("/discover", response_model=DirectoryPage)
async def discover(
    profile_id: str = Query(min_length=32, max_length=32),
    q: str = Query(default="", max_length=100),
    after: str | None = Query(default=None, min_length=32, max_length=32),
    limit: int = Query(default=25, ge=1, le=50),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> Any:
    try:
        return await svc.discover(
            session, principal.user_id, profile_id, after=after, query=q, limit=limit
        )
    except (svc.ConnectionAccessError, svc.ConnectionConflict) as exc:
        raise _problem(exc) from exc


@router.get("", response_model=ConnectionPage)
async def listing(
    profile_id: str = Query(min_length=32, max_length=32),
    before: str | None = Query(default=None, min_length=32, max_length=32),
    limit: int = Query(default=25, ge=1, le=50),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> Any:
    try:
        return await svc.listing(session, principal.user_id, profile_id, before=before, limit=limit)
    except (svc.ConnectionAccessError, svc.ConnectionConflict) as exc:
        raise _problem(exc) from exc


@router.post("", response_model=ConnectionResult)
async def start(
    body: StartConnection,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> Any:
    try:
        return await svc.mutate(session, principal.user_id, svc.Command(**body.model_dump()))
    except (svc.ConnectionAccessError, svc.ConnectionConflict) as exc:
        raise _problem(exc) from exc


@router.post("/{connection_id}/respond", response_model=ConnectionResult)
async def respond(
    connection_id: str,
    body: RespondConnection,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> Any:
    try:
        peer = await svc.respond_peer(session, connection_id, body.actor_profile_id)
        return await svc.mutate(
            session, principal.user_id, svc.Command(peer_profile_id=peer, **body.model_dump())
        )
    except (svc.ConnectionAccessError, svc.ConnectionConflict) as exc:
        raise _problem(exc) from exc
