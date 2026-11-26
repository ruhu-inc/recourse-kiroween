"""Owner-scoped memory inspection, correction, dispute, forgetting and preference routes (R11).

Endpoints (docs/08 section 6, Requirements 22 & 23):
- GET /v1/my-agent/memories
- POST /v1/my-agent/memories (profile preferences)
- POST /v1/my-agent/memories/{item_id}/corrections (If-Match required)
- POST /v1/my-agent/memories/{item_id}/dispute
- POST /v1/my-agent/memories/{item_id}/resolve
- DELETE /v1/my-agent/memories/{item_id}
- PATCH /v1/my-agent/memory-preferences
- GET|PATCH /v1/inquiries/{inquiry_id}/memory-settings
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.memory import lifecycle, store
from app.memory.store import (
    MemoryOwnershipError,
    MemoryRevisionError,
    MemoryStateError,
    MemoryWriteInput,
    MissingMemoryIfMatchError,
)
from app.models.memory import AgentMemoryItem, MemoryTombstone
from app.services import inquiry_service

router = APIRouter(prefix="/v1", tags=["memories"])


class MemoryItemView(BaseModel):
    id: str
    memory_class: str
    origin: str
    confirmation_state: str
    state: str
    revision: int
    inquiry_id: str | None = None
    fact_id: str | None = None
    key: str | None = None
    value: str | None = None
    source_turn_id: str | None = None
    source_quote: str | None = None
    source_pointer: str | None = None
    provenance_event_id: str | None = None
    attributed_to_agent_id: str | None = None
    sensitivity: str
    retention_state: str
    applicable_date: datetime | None = None
    supersedes_id: str | None = None
    matters_using: list[str] = Field(default_factory=list)


class MemoryListResponse(BaseModel):
    items: list[MemoryItemView]
    cross_session_preferences_enabled: bool


class CreateProfileMemoryRequest(BaseModel):
    key: str = Field(min_length=1, max_length=128)
    value: str = Field(min_length=1, max_length=4000)
    sensitivity: Literal["ordinary", "sensitive", "restricted"] = "ordinary"


class CorrectMemoryRequest(BaseModel):
    new_value: str = Field(min_length=1, max_length=4000)


class ForgetMemoryRequest(BaseModel):
    retention_reason: str | None = Field(default=None, max_length=512)


class MemoryTombstoneView(BaseModel):
    id: str
    item_id: str
    memory_class: str
    inquiry_id: str | None = None
    deleted_at: datetime
    status: str
    retention_reason: str | None = None
    backup_expiry_note: str | None = None


class MemoryPreferencesRequest(BaseModel):
    cross_session_preferences_enabled: bool


class MemoryPreferencesResponse(BaseModel):
    cross_session_preferences_enabled: bool


class MatterMemorySettingsRequest(BaseModel):
    exclude_from_long_term_memory: bool


class MatterMemorySettingsResponse(BaseModel):
    inquiry_id: str
    exclude_from_long_term_memory: bool
    minimal_record_notice: str


async def _item_view(session: AsyncSession, item: AgentMemoryItem) -> MemoryItemView:
    matters = await store.list_item_matters(session, item)
    # Deleted items never expose value or quote; show tombstone metadata only.
    is_deleted = item.state == "deleted"
    return MemoryItemView(
        id=item.id,
        memory_class=item.memory_class,
        origin=item.origin,
        confirmation_state=item.confirmation_state,
        state=item.state,
        revision=item.revision,
        inquiry_id=item.inquiry_id,
        fact_id=item.fact_id,
        key=item.key,
        value=None if is_deleted else item.value,
        source_turn_id=item.source_turn_id,
        source_quote=None if is_deleted else item.source_quote,
        source_pointer=item.source_pointer,
        provenance_event_id=item.provenance_event_id,
        attributed_to_agent_id=item.attributed_to_agent_id,
        sensitivity=item.sensitivity,
        retention_state=item.retention_state,
        applicable_date=item.applicable_date,
        supersedes_id=item.supersedes_id,
        matters_using=matters,
    )


def _tombstone_view(tomb: MemoryTombstone) -> MemoryTombstoneView:
    return MemoryTombstoneView(
        id=tomb.id,
        item_id=tomb.item_id,
        memory_class=tomb.memory_class,
        inquiry_id=tomb.inquiry_id,
        deleted_at=tomb.deleted_at,
        status=tomb.status,
        retention_reason=tomb.retention_reason,
        backup_expiry_note=tomb.backup_expiry_note,
    )


@router.get("/my-agent/memories", response_model=MemoryListResponse)
async def list_memories(
    matter_id: str | None = Query(default=None),
    memory_class: str | None = Query(default=None),
    include_history: bool = Query(default=True),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MemoryListResponse:
    if matter_id is not None:
        try:
            await inquiry_service._load_owned(session, matter_id, principal.user_id)
        except inquiry_service.OwnershipError as exc:
            raise not_found() from exc
    items = await store.list_memories(
        session,
        owner_user_id=principal.user_id,
        inquiry_id=matter_id,
        memory_class=memory_class,
        include_history=include_history,
    )
    pref = await store.get_cross_session_preference_enabled(
        session, user_id=principal.user_id,
    )
    views = [await _item_view(session, it) for it in items]
    return MemoryListResponse(items=views, cross_session_preferences_enabled=pref)


@router.post("/my-agent/memories", response_model=MemoryItemView, status_code=201)
async def create_profile_memory(
    body: CreateProfileMemoryRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MemoryItemView:
    try:
        item = await store.write_memory_item(
            session,
            MemoryWriteInput(
                owner_user_id=principal.user_id,
                memory_class="profile",
                origin="user_assertion",
                key=body.key.strip(),
                value=body.value.strip(),
                payload={"key": body.key.strip(), "value": body.value.strip()},
                sensitivity=body.sensitivity,
            ),
        )
    except MemoryStateError as exc:
        raise Problem(409, "invalid_memory_state", str(exc)) from exc
    return await _item_view(session, item)


@router.post("/my-agent/memories/{item_id}/corrections", response_model=MemoryItemView)
async def correct_memory(
    item_id: str,
    body: CorrectMemoryRequest,
    if_match: str | None = Header(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MemoryItemView:
    try:
        updated = await lifecycle.correct_memory_item(
            session,
            item_id=item_id,
            owner_user_id=principal.user_id,
            new_value=body.new_value,
            if_match=if_match,
        )
    except MissingMemoryIfMatchError as exc:
        raise Problem(428, "if_match_required", str(exc)) from exc
    except MemoryRevisionError as exc:
        raise Problem(412, "precondition_failed", str(exc)) from exc
    except MemoryStateError as exc:
        raise Problem(409, "invalid_memory_state", str(exc)) from exc
    except (MemoryOwnershipError, inquiry_service.OwnershipError) as exc:
        raise not_found() from exc
    except inquiry_service.InvalidationError as exc:
        raise Problem(500, "correction_rolled_back", str(exc)) from exc
    return await _item_view(session, updated)


@router.post("/my-agent/memories/{item_id}/dispute", response_model=MemoryItemView)
async def dispute_memory(
    item_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MemoryItemView:
    try:
        item = await lifecycle.dispute_memory_item(
            session, item_id=item_id, owner_user_id=principal.user_id,
        )
    except MemoryOwnershipError as exc:
        raise not_found() from exc
    except MemoryStateError as exc:
        raise Problem(409, "invalid_memory_state", str(exc)) from exc
    return await _item_view(session, item)


@router.post("/my-agent/memories/{item_id}/resolve", response_model=MemoryItemView)
async def resolve_disputed_memory(
    item_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MemoryItemView:
    try:
        item = await lifecycle.resolve_dispute_keep(
            session, item_id=item_id, owner_user_id=principal.user_id,
        )
    except MemoryOwnershipError as exc:
        raise not_found() from exc
    except MemoryStateError as exc:
        raise Problem(409, "invalid_memory_state", str(exc)) from exc
    return await _item_view(session, item)


@router.delete("/my-agent/memories/{item_id}", response_model=MemoryTombstoneView)
async def forget_memory(
    item_id: str,
    body: ForgetMemoryRequest | None = None,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MemoryTombstoneView:
    try:
        tomb = await lifecycle.forget_memory_item(
            session,
            item_id=item_id,
            owner_user_id=principal.user_id,
            retention_reason=body.retention_reason if body else None,
        )
    except (MemoryOwnershipError, inquiry_service.OwnershipError) as exc:
        raise not_found() from exc
    except inquiry_service.InvalidationError as exc:
        raise Problem(500, "forgetting_rolled_back", str(exc)) from exc
    return _tombstone_view(tomb)


@router.patch("/my-agent/memory-preferences", response_model=MemoryPreferencesResponse)
async def update_memory_preferences(
    body: MemoryPreferencesRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MemoryPreferencesResponse:
    pref = await store.set_cross_session_preference_memory(
        session,
        user_id=principal.user_id,
        enabled=body.cross_session_preferences_enabled,
    )
    return MemoryPreferencesResponse(
        cross_session_preferences_enabled=pref.cross_session_preferences_enabled,
    )


_MINIMAL_RECORD_NOTICE = (
    "Conversation turns remain stored as the minimal audit record for this matter; "
    "no long-term semantic embeddings or profile memories are written while excluded."
)


@router.get(
    "/inquiries/{inquiry_id}/memory-settings",
    response_model=MatterMemorySettingsResponse,
)
async def get_matter_memory_settings(
    inquiry_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MatterMemorySettingsResponse:
    """The chat's current choice, so its settings can show which one is in force."""
    from app.services.inquiry_service import _load_owned

    try:
        inq = await _load_owned(session, inquiry_id, principal.user_id)
    except inquiry_service.OwnershipError as exc:
        raise not_found() from exc
    return MatterMemorySettingsResponse(
        inquiry_id=inq.id,
        exclude_from_long_term_memory=inq.exclude_from_long_term_memory,
        minimal_record_notice=_MINIMAL_RECORD_NOTICE,
    )


@router.patch(
    "/inquiries/{inquiry_id}/memory-settings",
    response_model=MatterMemorySettingsResponse,
)
async def update_matter_memory_settings(
    inquiry_id: str,
    body: MatterMemorySettingsRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MatterMemorySettingsResponse:
    try:
        inq = await store.set_matter_long_term_memory_exclusion(
            session,
            inquiry_id=inquiry_id,
            owner_user_id=principal.user_id,
            excluded=body.exclude_from_long_term_memory,
        )
    except inquiry_service.OwnershipError as exc:
        raise not_found() from exc
    return MatterMemorySettingsResponse(
        inquiry_id=inq.id,
        exclude_from_long_term_memory=inq.exclude_from_long_term_memory,
        minimal_record_notice=_MINIMAL_RECORD_NOTICE,
    )
