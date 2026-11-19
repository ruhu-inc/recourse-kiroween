"""Principal-scoped in-app notification endpoints (operations Requirement 35, task 17.3).

Returns only notifications owned by the authenticated principal whose protected
objects remain authorised at read time. Unauthorised or missing notifications are
omitted / answered with 404 without revealing that any object exists.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.problem import not_found
from app.db.session import get_session
from app.services import notifications as svc

router = APIRouter(prefix="/v1/notifications", tags=["notifications"])


@router.get("")
async def list_notifications(
    after_id: str | None = Query(default=None, min_length=1, max_length=32),
    limit: int = Query(default=50, ge=1, le=100),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    items, unread_count = await svc.list_notifications(
        session,
        user_id=principal.user_id,
        after_id=after_id,
        limit=limit,
    )
    return {"notifications": items, "unread_count": unread_count}


@router.post("/{notification_id}/read")
async def mark_notification_read(
    notification_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    result = await svc.mark_read(
        session,
        user_id=principal.user_id,
        notification_id=notification_id,
    )
    if result is None:
        raise not_found()
    await session.commit()
    item, unread_count = result
    return {"notification": item, "unread_count": unread_count}
