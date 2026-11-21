"""Multi-jurisdiction legal retrieval and Google Search Grounding adapters."""
from app.research.jurisdictions.base import (
    NON_BINDING_NOTICE,
    AdapterMetadata,
    AuthorityHit,
    DeadlineHint,
    JurisdictionAdapter,
    MinimizedQuery,
    ProvenanceClass,
    minimize_legal_query,
)
from app.research.jurisdictions.eu_eurlex import (
    EUEurLexAdapter,
    celex_to_eli_url,
    resolve_landmark_eli,
)
from app.research.jurisdictions.google_grounding import (
    SUPPORTED_GROUNDED_JURISDICTIONS,
    GoogleGroundingAdapter,
)
from app.research.jurisdictions.registry import (
    PUBLIC_API_JURISDICTIONS,
    SUPPORTED_JURISDICTIONS,
    GroundedSearchResult,
    JurisdictionRegistry,
    USCaliforniaStateAdapter,
    USFedCompositeAdapter,
    USNewYorkStateAdapter,
    build_registry,
)
from app.research.jurisdictions.uk_legislation import UKLegislationAdapter
from app.research.jurisdictions.us_courtlistener import USCourtListenerAdapter
from app.research.jurisdictions.us_ecfr import USECFRAdapter

__all__ = [
    "AdapterMetadata",
    "AuthorityHit",
    "DeadlineHint",
    "EUEurLexAdapter",
    "GoogleGroundingAdapter",
    "GroundedSearchResult",
    "JurisdictionAdapter",
    "JurisdictionRegistry",
    "MinimizedQuery",
    "NON_BINDING_NOTICE",
    "PUBLIC_API_JURISDICTIONS",
    "ProvenanceClass",
    "SUPPORTED_GROUNDED_JURISDICTIONS",
    "SUPPORTED_JURISDICTIONS",
    "UKLegislationAdapter",
    "USCaliforniaStateAdapter",
    "USCourtListenerAdapter",
    "USECFRAdapter",
    "USFedCompositeAdapter",
    "USNewYorkStateAdapter",
    "build_registry",
    "celex_to_eli_url",
    "minimize_legal_query",
    "resolve_landmark_eli",
]
