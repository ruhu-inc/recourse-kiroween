"""Direct client-to-professional chat API under immutable entry grants (R26).

Endpoints:
- POST /v1/direct-chats/preview
- POST /v1/direct-chats
- GET /v1/direct-chats/{grant_id}
- POST /v1/direct-chats/{grant_id}/messages
- POST /v1/direct-chats/{grant_id}/revoke
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.models.direct_chat import DirectChatGrant, DirectChatPreview
from app.services import direct_chat, message_budget, task_service
from app.services.direct_chat import (
    DirectChatAuthorityError,
    DirectChatConflictError,
    DirectChatOwnershipError,
    DirectChatPreviewError,
    StaleDirectChatPreviewError,
)
from app.workers import dispatch as dispatch_svc

router = APIRouter(prefix="/v1", tags=["direct-chat"])


class DirectChatPreviewRequest(BaseModel):
    matter_id: str = Field(min_length=1, max_length=64)
    recipient_agent_id: str = Field(min_length=1, max_length=64)
    purpose: str = Field(min_length=1, max_length=2000)
    permitted_fields: list[str] = Field(default_factory=lambda: ["free_text"])
    permitted_fact_keys: list[str] = Field(default_factory=list)
    selected_file_ids: list[str] = Field(default_factory=list)
    selected_excerpt_ids: list[str] = Field(default_factory=list)
    workflow_version: str = Field(default="direct-chat-v1", min_length=1, max_length=64)
    expires_at: datetime | None = None


class DirectChatPreviewResponse(BaseModel):
    preview_id: str
    matter_id: str
    recipient_agent_id: str
    purpose: str
    permitted_fields: list[str]
    permitted_fact_keys: list[str]
    selected_file_ids: list[str]
    selected_excerpt_ids: list[str]
    workflow_version: str
    expires_at: datetime
    jurisdiction: str
    package: dict[str, Any]
    preview_hash: str
    state: str


class CreateDirectChatRequest(BaseModel):
    preview_id: str = Field(min_length=1, max_length=64)
    expected_hash: str = Field(min_length=64, max_length=64)
    max_messages: int = Field(default=20, ge=1, le=200)


class HeldDirectMessage(BaseModel):
    held_message_id: str
    client_message_id: str
    message_type: str
    text: str
    fact_keys: list[str]
    created_at: datetime


class DirectChatGrantResponse(BaseModel):
    grant_id: str
    matter_id: str
    recipient_agent_id: str
    thread_id: str
    task_id: str | None = None
    purpose: str
    permitted_fields: list[str]
    permitted_fact_keys: list[str]
    selected_file_ids: list[str]
    selected_excerpt_ids: list[str]
    workflow_version: str
    expires_at: datetime
    grant_hash: str
    revision: int
    state: str
    revoked_at: datetime | None = None
    max_messages: int
    messages_used: int
    # The owner's messages still held by the Gate; sending one again re-checks it.
    held_messages: list[HeldDirectMessage] = Field(default_factory=list)


class SendDirectMessageRequest(BaseModel):
    client_message_id: str = Field(min_length=1, max_length=128)
    message_type: str = Field(default="service_query", min_length=1, max_length=48)
    text: str = Field(default="", max_length=8000)
    disclosed_fact_keys: list[str] = Field(default_factory=list)
    selected_file_ids: list[str] = Field(default_factory=list)
    selected_excerpt_ids: list[str] = Field(default_factory=list)
    workflow_version: str | None = Field(default=None, max_length=64)


class DirectChatMessageResponse(BaseModel):
    state: Literal["accepted", "held"]
    grant_id: str
    thread_id: str
    client_message_id: str
    message_id: str | None = None
    job_id: str | None = None
    held_message_id: str | None = None
    duplicate: bool = False
    dispatch_state: Literal["dispatched", "pending_retry", "not_configured", "held"]


def _preview_view(preview: DirectChatPreview) -> DirectChatPreviewResponse:
    return DirectChatPreviewResponse(
        preview_id=preview.id,
        matter_id=preview.matter_id,
        recipient_agent_id=preview.recipient_agent_id,
        purpose=preview.purpose,
        permitted_fields=json.loads(preview.permitted_fields),
        permitted_fact_keys=json.loads(preview.permitted_fact_keys),
        selected_file_ids=json.loads(preview.selected_file_ids),
        selected_excerpt_ids=json.loads(preview.selected_excerpt_ids),
        workflow_version=preview.workflow_version,
        expires_at=preview.expires_at,
        jurisdiction=preview.jurisdiction,
        package=json.loads(preview.package_snapshot),
        preview_hash=preview.preview_hash,
        state=preview.state,
    )


def _grant_view(grant: DirectChatGrant) -> DirectChatGrantResponse:
    return DirectChatGrantResponse(
        grant_id=grant.id,
        matter_id=grant.matter_id,
        recipient_agent_id=grant.recipient_agent_id,
        thread_id=grant.thread_id,
        task_id=grant.task_id,
        purpose=grant.purpose,
        permitted_fields=json.loads(grant.permitted_fields),
        permitted_fact_keys=json.loads(grant.permitted_fact_keys),
        selected_file_ids=json.loads(grant.selected_file_ids),
        selected_excerpt_ids=json.loads(grant.selected_excerpt_ids),
        workflow_version=grant.workflow_version,
        expires_at=grant.expires_at,
        grant_hash=grant.grant_hash,
        revision=grant.revision,
        state=grant.state,
        revoked_at=grant.revoked_at,
        max_messages=grant.max_messages,
        messages_used=grant.messages_used,
    )


@router.post(
    "/direct-chats/preview",
    response_model=DirectChatPreviewResponse,
    status_code=201,
)
async def preview_direct_chat_route(
    body: DirectChatPreviewRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> DirectChatPreviewResponse:
    try:
        preview = await direct_chat.preview_direct_chat(
            session,
            owner_user_id=principal.user_id,
            matter_id=body.matter_id,
            recipient_agent_id=body.recipient_agent_id,
            purpose=body.purpose,
            permitted_fields=body.permitted_fields,
            permitted_fact_keys=body.permitted_fact_keys,
            selected_file_ids=body.selected_file_ids,
            selected_excerpt_ids=body.selected_excerpt_ids,
            workflow_version=body.workflow_version,
            expires_at=body.expires_at,
        )
    except DirectChatOwnershipError as exc:
        raise not_found() from exc
    except DirectChatPreviewError as exc:
        raise Problem(409, "direct_chat_preview_invalid", str(exc)) from exc
    return _preview_view(preview)


@router.post("/direct-chats", response_model=DirectChatGrantResponse, status_code=201)
async def create_direct_chat_route(
    body: CreateDirectChatRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> DirectChatGrantResponse:
    try:
        grant = await direct_chat.confirm_direct_chat(
            session,
            owner_user_id=principal.user_id,
            preview_id=body.preview_id,
            expected_hash=body.expected_hash,
            max_messages=body.max_messages,
        )
    except DirectChatOwnershipError as exc:
        raise not_found() from exc
    except StaleDirectChatPreviewError as exc:
        raise Problem(409, "stale_preview", str(exc)) from exc
    return _grant_view(grant)


@router.get("/direct-chats/{grant_id}", response_model=DirectChatGrantResponse)
async def get_direct_chat_route(
    grant_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> DirectChatGrantResponse:
    try:
        grant = await direct_chat.get_direct_chat_grant(
            session, grant_id=grant_id, owner_user_id=principal.user_id,
        )
    except DirectChatOwnershipError as exc:
        raise not_found() from exc
    view = _grant_view(grant)
    for held in await direct_chat.held_messages(
        session, grant_id=grant.id, owner_user_id=principal.user_id,
    ):
        body = json.loads(held.payload_json)
        view.held_messages.append(HeldDirectMessage(
            held_message_id=held.id, client_message_id=held.client_message_id,
            message_type=held.message_type, text=str(body.get("question", "")),
            fact_keys=sorted((body.get("facts") or {}).keys()), created_at=held.created_at,
        ))
    return view


@router.post(
    "/direct-chats/{grant_id}/messages",
    response_model=DirectChatMessageResponse,
    status_code=202,
)
async def send_direct_message_route(
    grant_id: str,
    body: SendDirectMessageRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    dispatcher: dispatch_svc.WorkerDispatcher | None = Depends(dispatch_svc.get_dispatcher),
) -> DirectChatMessageResponse:
    try:
        outcome = await direct_chat.send_direct_message(
            session,
            grant_id=grant_id,
            owner_user_id=principal.user_id,
            client_message_id=body.client_message_id,
            message_type=body.message_type,
            text_body=body.text,
            disclosed_fact_keys=body.disclosed_fact_keys,
            selected_file_ids=body.selected_file_ids,
            selected_excerpt_ids=body.selected_excerpt_ids,
            workflow_version=body.workflow_version,
        )
    except DirectChatOwnershipError as exc:
        raise not_found() from exc
    except DirectChatAuthorityError as exc:
        raise Problem(403, "direct_chat_violation", str(exc)) from exc
    except DirectChatConflictError as exc:
        raise Problem(409, "duplicate_conflict", str(exc)) from exc
    except message_budget.MessageBudgetUnavailable as exc:
        await message_budget.latch_failure(session, exc)
        raise Problem(429, "message_budget", "Today's message allowance is used up or being "
                      "checked. Nothing was sent.", retryable=True) from exc
    except task_service.TaskStateError as exc:
        await session.rollback()
        raise Problem(409, "task_state", str(exc)) from exc

    dispatch_state: Literal["dispatched", "pending_retry", "not_configured", "held"] = "held"
    if outcome.state == "accepted":
        if outcome.job_id is None:
            dispatch_state = "not_configured"
        else:
            res = await dispatch_svc.dispatch_job(session, dispatcher, outcome.job_id)
            if res in ("dispatched", "duplicate", "already_dispatched"):
                dispatch_state = "dispatched"
            elif res == "not_configured":
                dispatch_state = "not_configured"
            else:
                dispatch_state = "pending_retry"

    return DirectChatMessageResponse(
        state=outcome.state,
        grant_id=outcome.grant_id,
        thread_id=outcome.thread_id,
        client_message_id=outcome.client_message_id,
        message_id=outcome.message_id,
        job_id=outcome.job_id,
        held_message_id=outcome.held_message_id,
        duplicate=outcome.duplicate,
        dispatch_state=dispatch_state,
    )


@router.post("/direct-chats/{grant_id}/revoke", response_model=DirectChatGrantResponse)
async def revoke_direct_chat_route(
    grant_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> DirectChatGrantResponse:
    try:
        grant = await direct_chat.revoke_direct_chat(
            session, grant_id=grant_id, owner_user_id=principal.user_id,
        )
    except DirectChatOwnershipError as exc:
        raise not_found() from exc
    return _grant_view(grant)
