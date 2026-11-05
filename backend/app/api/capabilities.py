"""Operator-only configuration capability report (task 1.4).

Reports configured / not configured per capability. It never claims live access
and never returns secret values. Non-operators get 404 (no enumeration).
"""
from typing import Any

from fastapi import APIRouter, Depends

from app.core.auth import Principal, get_principal
from app.core.capabilities import capability_report
from app.core.config import Settings, get_settings
from app.core.problem import not_found

router = APIRouter(prefix="/v1/operator", tags=["operator"])


@router.get("/capabilities")
async def capabilities(
    principal: Principal = Depends(get_principal),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    if not principal.is_operator:
        raise not_found()
    return capability_report(settings)
