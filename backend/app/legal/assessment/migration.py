"""Explicit migration of legal-assessment-1 / earlier stored answers (docs/10 s6).

Rules enforced here:
  * Legacy external evidence is preserved verbatim as `unverified_legacy` and is
    NEVER converted into an Open Alvary / lawyer-added citation. The citation
    union needs verified corpus ids, span hashes and checks a legacy record does
    not have; inventing them would be fabrication.
  * No selected reading / contract set is guessed: `selected_readings` stays
    empty and `migration.reading_selection == "not_selected"`.
  * Every migrated finding is `legacy_unverified`; the validators withhold it
    until re-verification, so the migrated assessment cannot be `answer`.
  * A legacy review cannot carry over: the content (and its hash) changed.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from app.legal.assessment.hashing import canonical_hash
from app.legal.assessment.models import (
    SCHEMA_VERSION,
    Assessment,
    Finding,
    Freshness,
    IssueCoverage,
    LegacyEvidenceRecord,
    MigrationInfo,
    Option,
    ResearchIssue,
    Summary,
    UnansweredIssue,
)

_LEGACY_VERSIONS = ("legal-assessment-1", "legal-assessment-0")
_LEGACY_CLAIM_KINDS = {
    "document_observation",
    "legal_rule",
    "application",
    "commercial_suggestion",
    "service_information",
}


class MigrationError(ValueError):
    pass


def _s(value: Any, default: str = "") -> str:
    return value if isinstance(value, str) and value.strip() else default


def _json(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    except (TypeError, ValueError):
        return json.dumps(repr(value))


def migrate_to_v2(data: dict[str, Any], *, now: datetime) -> Assessment:
    """Migrate a stored legacy dict to a v2 Assessment. Raises on unknown versions."""
    if now.tzinfo is None:
        raise MigrationError("now must be timezone-aware")
    version = data.get("schema_version")
    if version == SCHEMA_VERSION:
        raise MigrationError("already legal-assessment-2; validate instead of migrating")
    if version is not None and version not in _LEGACY_VERSIONS:
        raise MigrationError(f"unsupported schema_version {version!r}")
    from_version = version if isinstance(version, str) else "legal-assessment-0"

    legacy: list[LegacyEvidenceRecord] = []

    def add_legacy(raw: Any, hint: str) -> str:
        legacy_id = f"legacy-{len(legacy) + 1}"
        legacy.append(
            LegacyEvidenceRecord(
                legacy_id=legacy_id,
                raw_json=_json({"hint": hint, "value": raw}),
            )
        )
        return legacy_id

    for key in ("citations", "sources", "evidence"):
        top = data.get(key)
        if isinstance(top, list):
            for item in top:
                add_legacy(item, f"top-level:{key}")

    findings: list[Finding] = []
    raw_findings = data.get("findings")
    for idx, raw in enumerate(raw_findings if isinstance(raw_findings, list) else [], 1):
        if not isinstance(raw, dict):
            continue
        ev_ids: list[str] = []
        for key in ("citations", "sources", "evidence", "legal_refs", "document_refs"):
            items = raw.get(key)
            if isinstance(items, list):
                ev_ids.extend(add_legacy(i, f"finding:{key}") for i in items)
        kind = raw.get("claim_kind")
        findings.append(
            Finding(
                id=_s(raw.get("id"), f"legacy-finding-{idx}"),
                issue_id=_s(raw.get("issue_id"), "legacy-issue"),
                # An unknown legacy kind is not guessed into a permissive one.
                claim_kind=kind if kind in _LEGACY_CLAIM_KINDS else "service_information",
                statement=_s(raw.get("statement") or raw.get("claim") or raw.get("issue")),
                recommendation=_s(raw.get("recommendation")) or None,
                legacy_unverified=True,
                legacy_evidence_ids=ev_ids,
                outcome="evidence_gap",
            )
        )

    issue_ids = sorted({f.issue_id for f in findings}) or ["legacy-issue"]
    issues = [
        ResearchIssue(
            id=i,
            description=f"Legacy issue {i}: re-verification required",
            gaps=["legacy evidence unverified"],
            completion_reason="migrated_unverified",
        )
        for i in issue_ids
    ]
    coverage = [
        IssueCoverage(issue_id=i, outcome="evidence_gap", reason_codes=["unverified_legacy"])
        for i in issue_ids
    ]
    unanswered = [
        UnansweredIssue(issue_id=i, outcome="evidence_gap", reasons=["unverified_legacy"])
        for i in issue_ids
    ]
    options: list[Option] = []
    raw_options = data.get("options")
    for idx, raw in enumerate(raw_options if isinstance(raw_options, list) else [], 1):
        text = _s(raw.get("text") if isinstance(raw, dict) else raw)
        if text:
            options.append(Option(id=f"legacy-option-{idx}", text=text, finding_ids=[]))

    return Assessment(
        assessment_id=_s(data.get("assessment_id") or data.get("id"), "legacy-unknown"),
        revision=int(data["revision"]) + 1
        if isinstance(data.get("revision"), int) and not isinstance(data.get("revision"), bool)
        else 1,
        matter_id=_s(data.get("matter_id"), "legacy-unknown"),
        task_id=_s(data.get("task_id"), "legacy-unknown"),
        goal=_s(data.get("goal"), "legacy goal not recorded"),
        output_type=_s(data.get("output_type"), "legacy"),
        jurisdiction=_s(data.get("jurisdiction")) or None,
        issues=issues,
        coverage=coverage,
        unanswered_issues=unanswered,
        outcome="evidence_gap",
        summary=Summary(
            text="Legacy answer withheld pending re-verification of its evidence.",
            status="withheld",
        ),
        findings=findings,
        options=options,
        limits=[
            "Migrated from "
            + from_version
            + "; external evidence is unverified and the document reading is not selected."
        ],
        review=None,
        attribution="automated_under_policy",
        freshness=Freshness(assessed_at=now),
        migration=MigrationInfo(
            from_version=from_version,
            migrated_at=now,
            unverified_legacy_evidence=len(legacy),
            dropped_review=bool(data.get("review")),
            legacy_payload_hash=canonical_hash(json.loads(_json(data))),
        ),
        legacy_evidence=legacy,
    )
