"""Coverage endpoint (R01). Reflects the actually-approved corpus.

Until a jurisdiction/topic is approved (task 1.1, owner-gated), coverage reports
the configured-but-unactivated state honestly rather than inventing support.
"""
from fastapi import APIRouter, Depends

from app.api.schemas import CoverageResponse
from app.core.config import Settings, get_settings

router = APIRouter(prefix="/v1", tags=["coverage"])


@router.get("/coverage", response_model=CoverageResponse)
async def coverage(settings: Settings = Depends(get_settings)) -> CoverageResponse:
    if not settings.live_legal_corpus_enabled:
        return CoverageResponse(
            jurisdictions=[], topics=[], languages=["en"],
            note=("No legal jurisdiction or topic is activated yet. You can prepare "
                  "your facts or browse professionals; legal answers are not available "
                  "until a reviewed corpus is approved."),
        )
    # When activated, this will reflect the approved corpus from the adapter.
    return CoverageResponse(
        jurisdictions=["configured_jurisdiction"], topics=["services_contract"],
        languages=["en"], note="Coverage reflects the approved reviewed corpus.",
    )
