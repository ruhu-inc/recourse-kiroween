"""Coverage endpoint (R01). Reflects what Open Alvary actually reports.

Flag off: the unactivated state is reported. Flag on: the adapter is called and
its real jurisdictions are returned; a missing key or an upstream failure is an
honest blocked/error state, never a placeholder.
"""
from fastapi import APIRouter, Depends, HTTPException

from app.api.schemas import CoverageResponse
from app.core.config import Settings, get_settings
from app.legal.open_alvary import build_adapter
from app.legal.open_alvary.errors import OpenAlvaryError, RetryLater

router = APIRouter(prefix="/v1", tags=["coverage"])


@router.get("/coverage", response_model=CoverageResponse, response_model_exclude_none=True)
async def coverage(settings: Settings = Depends(get_settings)) -> CoverageResponse:
    if not settings.live_legal_corpus_enabled:
        return CoverageResponse(
            jurisdictions=[], topics=[], languages=["en"],
            note=("No legal jurisdiction or topic is activated yet. You can prepare "
                  "your facts or browse professionals; legal answers are not available "
                  "until a reviewed corpus is approved."),
        )
    handle = build_adapter(settings)
    if handle.client is None:
        return CoverageResponse(
            jurisdictions=[], topics=[], languages=[], status="blocked", code=handle.state,
            note="The legal corpus adapter is not configured; legal answers are unavailable.",
        )
    try:
        async with handle.client as client:
            result = await client.coverage()
    except RetryLater as exc:
        raise HTTPException(503, detail={"code": exc.code, "status": "unavailable"}) from None
    except OpenAlvaryError as exc:
        raise HTTPException(
            502, detail={"code": exc.code, "status": "error", "request_id": exc.request_id},
        ) from None
    jurisdictions = result.jurisdictions or {}
    return CoverageResponse(
        jurisdictions=sorted(jurisdictions),
        topics=[],  # Open Alvary reports no topic breakdown; none is invented.
        languages=[],
        status="available",
        counts={
            "catalogued_sources": result.catalogued_sources,
            "open_full_text_sources": result.open_full_text_sources,
            "metadata_only_sources": result.metadata_only_sources,
            "published_versions": result.published_versions,
        },
        jurisdiction_document_counts=jurisdictions,
        note=(result.notice
              or "Coverage as reported by Open Alvary; topic coverage is not reported."),
    )
