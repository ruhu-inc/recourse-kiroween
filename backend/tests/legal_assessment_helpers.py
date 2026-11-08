"""Builders for legal-assessment-2 tests (pure, no DB)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from app.legal.assessment import (
    Assessment,
    ConfirmedFact,
    DocumentCitation,
    DocumentEvidenceFact,
    EvidenceSet,
    Finding,
    LawyerAddedCitation,
    LegalEvidenceFact,
    OpenAlvaryCitation,
    ResearchIssue,
    RightsFacts,
)
from app.legal.assessment.models import (
    Freshness,
    Option,
    ReadingRef,
    Summary,
    VersionRef,
)

NOW = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)
LEGAL_TEXT = "A party may end the agreement by written notice. Zoë’s 30 days."
DOC_TEXT = "8.1 Either party may terminate on 30 days written notice."


def legal_fact(anchor: str = "a1", **kw: Any) -> LegalEvidenceFact:
    base: dict[str, Any] = {
        "provider": "open_alvary",
        "anchor_id": anchor,
        "source_id": "s1",
        "version_id": "v1",
        "span_hash": "h-" + anchor,
        "text": LEGAL_TEXT,
        "complete": True,
        "currentness": "in_force",
        "binds": "binds",
        "rights": RightsFacts(quotation_allowed=True),
        "checked_at": NOW - timedelta(hours=1),
    }
    base.update(kw)
    return LegalEvidenceFact(**base)


def lawyer_fact(anchor: str = "L1", **kw: Any) -> LegalEvidenceFact:
    base: dict[str, Any] = {
        "provider": "lawyer_added",
        "source_id": "ls1",
        "version_id": "lv1",
        "verified": True,
        "verification_receipt_id": "rcpt1",
        "check_expires_at": NOW + timedelta(days=30),
        "checked_at": None,
    }
    base.update(kw)
    return legal_fact(anchor, **base)


def doc_fact(anchor: str = "d1", **kw: Any) -> DocumentEvidenceFact:
    base: dict[str, Any] = {
        "anchor_id": anchor,
        "document_version_id": "dv1",
        "extraction_version_id": "ev1",
        "reading_version_id": "rv1",
        "document_hash": "dh",
        "extraction_hash": "eh",
        "reading_hash": "rh",
        "text": DOC_TEXT,
    }
    base.update(kw)
    return DocumentEvidenceFact(**base)


def evidence(**kw: Any) -> EvidenceSet:
    return EvidenceSet.build(
        legal=kw.get("legal", [legal_fact()]),
        documents=kw.get("documents", [doc_fact()]),
        facts=kw.get("facts", [ConfirmedFact("f1", 1, True)]),
    )


def legal_cite(anchor: str = "a1", quote: str = "written notice", **kw: Any) -> OpenAlvaryCitation:
    start = LEGAL_TEXT.encode().index(quote.encode())
    base: dict[str, Any] = {
        "provider": "open_alvary",
        "source_id": "s1",
        "version_id": "v1",
        "anchor_id": anchor,
        "span_hash": "h-" + anchor,
        "byte_start": start,
        "byte_end": start + len(quote.encode()),
        "quote": quote,
        "currentness": "in_force",
        "binds": "binds",
        "rights": {"quotation_allowed": True},
    }
    base.update(kw)
    return OpenAlvaryCitation.model_validate(base)


def lawyer_cite(
    anchor: str = "L1", quote: str = "written notice", **kw: Any
) -> LawyerAddedCitation:
    start = LEGAL_TEXT.encode().index(quote.encode())
    base: dict[str, Any] = {
        "provider": "lawyer_added",
        "source_id": "ls1",
        "version_id": "lv1",
        "anchor_id": anchor,
        "verification_receipt_id": "rcpt1",
        "span_hash": "h-" + anchor,
        "byte_start": start,
        "byte_end": start + len(quote.encode()),
        "quote": quote,
        "rights": {"quotation_allowed": True},
        "check_expires_at": NOW + timedelta(days=30),
    }
    base.update(kw)
    return LawyerAddedCitation.model_validate(base)


def doc_cite(
    anchor: str = "d1", quote: str = "30 days written notice", **kw: Any
) -> DocumentCitation:
    start = DOC_TEXT.encode().index(quote.encode())
    base: dict[str, Any] = {
        "provider": "private_document",
        "document_version": {"id": "dv1", "hash": "dh"},
        "extraction_version": {"id": "ev1", "hash": "eh"},
        "reading_version_id": "rv1",
        "reading_hash": "rh",
        "anchor_id": anchor,
        "locator": "clause 8.1",
        "byte_start": start,
        "byte_end": start + len(quote.encode()),
        "quote": quote,
    }
    base.update(kw)
    return DocumentCitation.model_validate(base)


def finding(fid: str = "F1", issue: str = "i1", **kw: Any) -> Finding:
    base: dict[str, Any] = {
        "id": fid,
        "issue_id": issue,
        "claim_kind": "legal_rule",
        "statement": "Termination needs written notice.",
        "legal_refs": [legal_cite()],
    }
    base.update(kw)
    return Finding.model_validate(base)


def issue(iid: str = "i1", **kw: Any) -> ResearchIssue:
    base: dict[str, Any] = {"id": iid, "description": f"issue {iid}"}
    base.update(kw)
    return ResearchIssue.model_validate(base)


def assessment(
    findings: list[Finding] | None = None,
    issues: list[ResearchIssue] | None = None,
    **kw: Any,
) -> Assessment:
    base: dict[str, Any] = {
        "assessment_id": "as1",
        "revision": 1,
        "matter_id": "m1",
        "task_id": "t1",
        "goal": "end the agreement",
        "output_type": "contract_review",
        "selected_document_versions": [VersionRef(id="dv1", hash="dh")],
        "selected_readings": [
            ReadingRef(
                document_version=VersionRef(id="dv1", hash="dh"),
                extraction_version=VersionRef(id="ev1", hash="eh"),
                reading_version_id="rv1",
                reading_hash="rh",
            )
        ],
        "facts": [{"fact_id": "f1", "revision": 1}],
        "advisory_policy_version": "pol1",
        "admission_receipt_ref": "adm1",
        "issues": issues if issues is not None else [issue()],
        "findings": findings if findings is not None else [finding()],
        "outcome": "answer",
        "summary": Summary(text="Termination needs written notice.", finding_ids=["F1"]),
        "options": [Option(id="o1", text="Send written notice.", finding_ids=["F1"])],
        "freshness": Freshness(assessed_at=NOW),
    }
    base.update(kw)
    return Assessment.model_validate(base)
