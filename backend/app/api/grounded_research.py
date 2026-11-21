"""Multi-jurisdiction grounded legal research API.

Exposes:
- `GET /v1/research/jurisdictions`: lists available jurisdiction adapters,
  provenance classes, and whether public-API adapters and Google Search
  Grounding are enabled.
- `POST /v1/matters/{matter_id}/research/grounded`: owner-only authenticated
  endpoint enforcing matter ownership and deterministic PII/narrative query
  minimization, returning provenance-tagged `AuthorityHit`s alongside an
  explicit `non_binding_notice` and `minimized_query`.

Request bodies are parsed manually so validation errors never echo raw queries.
"""
from __future__ import annotations

from typing import Literal, TypeVar

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.config import Settings, get_settings
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.models.inquiry import Fact
from app.research.jurisdictions import (
    NON_BINDING_NOTICE,
    AdapterMetadata,
    AuthorityHit,
    DeadlineHint,
    JurisdictionRegistry,
    build_registry,
)
from app.research.queries import GENERIC_FACT_KEYS
from app.services import inquiry_service

router = APIRouter(prefix="/v1", tags=["grounded-research"])

_PROVENANCE_CLASSES: list[dict[str, str]] = [
    {
        "code": "open_alvary_official",
        "description": (
            "Verified official legal corpus governed by Recourse evidence admission "
            "and currentness release gates."
        ),
        "verified_official_corpus": "true",
    },
    {
        "code": "public_api",
        "description": (
            "Public statutory, regulatory, and case-law APIs (EUR-Lex, eCFR, "
            "CourtListener, legislation.gov.uk). Non-binding research pointers only."
        ),
        "verified_official_corpus": "false",
    },
    {
        "code": "web_grounded",
        "description": (
            "Vertex AI / Gemini Google Search Grounding web chunks scoped to EU & US "
            "legal authorities. Non-binding web retrieval, strictly separate from the "
            "verified official corpus."
        ),
        "verified_official_corpus": "false",
    },
]


class _StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class GroundedResearchRequest(_StrictBody):
    query: str = Field(min_length=1, max_length=2000)
    jurisdictions: list[str] | None = Field(default=None, max_length=5)
    topic: str | None = Field(default=None, max_length=120)
    include_web_grounding: bool = False
    limit: int = Field(default=4, ge=1, le=10)


class JurisdictionsCatalogResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    jurisdictions: list[str]
    public_api_jurisdictions: list[str]
    grounded_jurisdictions: list[str]
    eu_us_legal_adapters_enabled: bool
    web_grounding_enabled: bool
    provenance_classes: list[dict[str, str]]
    adapters: list[AdapterMetadata]
    non_binding_notice: str = NON_BINDING_NOTICE


class GroundedResearchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    matter_id: str
    status: Literal["completed", "disabled"]
    minimized_query: str
    redactions: list[str]
    jurisdictions: list[str]
    hits: list[AuthorityHit]
    deadline_hints: list[DeadlineHint]
    provenance_summary: dict[str, int]
    adapter_statuses: dict[str, str]
    eu_us_legal_adapters_enabled: bool
    web_grounding_enabled: bool
    verified_official_corpus: Literal[False] = False
    non_binding_notice: str = NON_BINDING_NOTICE


T = TypeVar("T", bound=BaseModel)


async def _parse(request: Request, model: type[T]) -> T:
    try:
        return model.model_validate(await request.json())
    except (ValidationError, ValueError):
        raise Problem(422, "invalid_request", "The request body is not valid.") from None


def get_jurisdiction_registry(
    settings: Settings = Depends(get_settings),
) -> JurisdictionRegistry:
    return build_registry(settings)


async def _load_private_fact_values(session: AsyncSession, matter_id: str) -> list[str]:
    rows = (
        await session.execute(
            select(Fact.key, Fact.value).where(
                Fact.inquiry_id == matter_id,
                Fact.confirmation_state != "superseded",
            )
        )
    ).all()
    values: list[str] = []
    for key, value in rows:
        if key in GENERIC_FACT_KEYS:
            continue
        if isinstance(value, str) and len(value.strip()) >= 3:
            values.append(value.strip())
    return values


@router.get("/research/jurisdictions", response_model=JurisdictionsCatalogResponse)
async def list_research_jurisdictions(
    registry: JurisdictionRegistry = Depends(get_jurisdiction_registry),
) -> JurisdictionsCatalogResponse:
    """List available multi-jurisdiction legal adapters, provenance classes, and gating state."""
    return JurisdictionsCatalogResponse(
        jurisdictions=registry.jurisdictions(),
        public_api_jurisdictions=registry.public_api_jurisdictions(),
        grounded_jurisdictions=registry.grounded_jurisdictions(),
        eu_us_legal_adapters_enabled=registry.public_api_enabled,
        web_grounding_enabled=registry.web_grounding_enabled,
        provenance_classes=_PROVENANCE_CLASSES,
        adapters=registry.list_metadata(),
        non_binding_notice=NON_BINDING_NOTICE,
    )


@router.post(
    "/matters/{matter_id}/research/grounded",
    response_model=GroundedResearchResponse,
)
async def grounded_matter_research(
    matter_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    registry: JurisdictionRegistry = Depends(get_jurisdiction_registry),
) -> GroundedResearchResponse:
    """Owner-only multi-jurisdiction public-API / web-grounded legal research."""
    try:
        matter = await inquiry_service._load_owned(session, matter_id, principal.user_id)
    except inquiry_service.OwnershipError:
        raise not_found() from None

    body = await _parse(request, GroundedResearchRequest)
    private_terms = await _load_private_fact_values(session, matter.id)

    effective_topic = body.topic or (matter.topic if isinstance(matter.topic, str) else None)
    effective_jurisdictions = body.jurisdictions
    if not effective_jurisdictions and isinstance(matter.jurisdiction, str):
        candidate_jur = matter.jurisdiction.strip().upper()
        if registry.get(candidate_jur) is not None:
            effective_jurisdictions = [candidate_jur]

    try:
        result = await registry.search(
            body.query,
            jurisdictions=effective_jurisdictions,
            topic=effective_topic,
            private_terms=private_terms,
            include_web_grounding=body.include_web_grounding,
            limit=body.limit,
        )
    except ValueError:
        raise Problem(
            422,
            "query_not_minimizable",
            "Provide a generic legal issue or topic without private identifiers.",
        ) from None

    return GroundedResearchResponse(
        matter_id=matter.id,
        status=result.status,
        minimized_query=result.minimized_query,
        redactions=result.redactions,
        jurisdictions=result.jurisdictions,
        hits=result.hits,
        deadline_hints=result.deadline_hints,
        provenance_summary=result.provenance_summary,
        adapter_statuses=result.adapter_statuses,
        eu_us_legal_adapters_enabled=result.eu_us_legal_adapters_enabled,
        web_grounding_enabled=result.web_grounding_enabled,
        verified_official_corpus=False,
        non_binding_notice=result.non_binding_notice,
    )
