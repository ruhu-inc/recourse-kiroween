"""LegalAssessment v2 models, migration, pure validators and freshness helpers."""

from app.legal.assessment.evidence import (
    ConfirmedFact,
    DocumentEvidenceFact,
    EvidenceFacts,
    EvidenceSet,
    LegalEvidenceFact,
    RightsFacts,
)
from app.legal.assessment.freshness import (
    DependencyEvent,
    StalenessReport,
    propagate_staleness,
)
from app.legal.assessment.hashing import canonical_hash, canonical_json
from app.legal.assessment.migration import MigrationError, migrate_to_v2
from app.legal.assessment.models import (
    SCHEMA_VERSION,
    Assessment,
    DocumentCitation,
    Finding,
    LawyerAddedCitation,
    LegalCitation,
    OpenAlvaryCitation,
    ResearchIssue,
    ReviewRecord,
    assessment_content_hash,
)
from app.legal.assessment.validators import (
    ISSUE_PRECEDENCE,
    ValidationResult,
    Violation,
    validate_and_recompute,
)

__all__ = [
    "ISSUE_PRECEDENCE",
    "SCHEMA_VERSION",
    "Assessment",
    "ConfirmedFact",
    "DependencyEvent",
    "DocumentCitation",
    "DocumentEvidenceFact",
    "EvidenceFacts",
    "EvidenceSet",
    "Finding",
    "LawyerAddedCitation",
    "LegalCitation",
    "LegalEvidenceFact",
    "MigrationError",
    "OpenAlvaryCitation",
    "ResearchIssue",
    "ReviewRecord",
    "RightsFacts",
    "StalenessReport",
    "ValidationResult",
    "Violation",
    "assessment_content_hash",
    "canonical_hash",
    "canonical_json",
    "migrate_to_v2",
    "propagate_staleness",
    "validate_and_recompute",
]
