"""Evidence ledger: preserve Open Alvary units as EvidenceSnapshots and expose the
stored snapshots to the assessment validators as an authorised EvidenceSet.

Missing fields stay NULL; nothing is filled from memory. A reference that is not
an ACTIVE snapshot does not exist for the validators.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.legal.assessment.evidence import (
    Binds,
    ConfirmedFact,
    Currentness,
    DocumentEvidenceFact,
    EvidenceSet,
    LegalEvidenceFact,
    RightsFacts,
    SupportVerdict,
)
from app.legal.open_alvary.models import EvidenceUnit
from app.models.research import EvidenceSnapshot, ResearchIssue

_CURRENTNESS = ("in_force", "not_in_force", "unknown", "contested", "partly_in_force")
_DENY_KEYS = ("quotation_allowed", "quote_allowed", "quotable")


def derive_rights(licence: Any) -> tuple[bool, bool]:
    """(quotation_allowed, export_allowed) from the returned licence.

    Unknown rights are NOT permission: an absent licence forbids quoting. A
    licence object that explicitly sets a quotation key to false forbids it too.
    The licence shape is unverified, so only these explicit signals are read."""
    if licence in (None, "", {}, []):
        return False, False
    export = False
    if isinstance(licence, dict):
        for key in _DENY_KEYS:
            if licence.get(key) is False:
                return False, False
        export = licence.get("export_allowed") is True
    return True, export


def _jsonable(value: Any) -> Any:
    return value.model_dump(mode="json") if hasattr(value, "model_dump") else value


def usable_reason(unit: EvidenceUnit) -> str | None:
    """Why a returned unit cannot be cited at all (it is still preserved)."""
    for name in ("anchor_id", "span_hash", "source_id", "version_id"):
        if not getattr(unit, name):
            return f"missing_{name}"
    if not unit.text:
        return "no_text"
    return None


async def preserve_unit(
    session: AsyncSession, *, plan_id: str, issue_id: str | None, query_id: str | None,
    owner_user_id: str, matter_id: str, unit: EvidenceUnit,
) -> EvidenceSnapshot | None:
    """Store a unit idempotently. Units with no anchor/span cannot be keyed and
    are not stored (their absence is recorded by the query's units_returned)."""
    if not unit.anchor_id or not unit.span_hash:
        return None
    reason = usable_reason(unit)
    quotable, _ = derive_rights(unit.licence)
    values: dict[str, Any] = {
        "plan_id": plan_id, "issue_id": issue_id, "query_id": query_id,
        "owner_user_id": owner_user_id, "matter_id": matter_id, "provider": "open_alvary",
        "anchor_id": unit.anchor_id, "span_hash": unit.span_hash, "source_id": unit.source_id,
        "expression_id": unit.expression_id, "version_id": unit.version_id,
        "locator": _jsonable(unit.locator), "citation": unit.citation, "title": unit.title,
        "language": unit.language, "jurisdiction": unit.jurisdiction,
        "official_url": unit.official_url, "source_retrieved_at": unit.retrieved_at,
        "original_sha256": unit.original_sha256, "content_hash": unit.content_hash,
        "text": unit.text, "text_start_byte": unit.text_start_byte,
        "text_end_byte": unit.text_end_byte, "complete": unit.complete,
        "start_byte": unit.start_byte, "end_byte": unit.end_byte,
        "licence": _jsonable(unit.licence), "attribution_required": unit.attribution_required,
        "attribution_text": unit.attribution_text, "quotation_allowed": quotable,
        "currentness": _jsonable(unit.currentness), "authority": _jsonable(unit.authority),
        "applicability": _jsonable(unit.applicability), "context": _jsonable(unit.context),
        "warnings": list(unit.warnings or []),
        "state": "unusable" if reason else "active", "state_reason": reason,
    }
    stmt = insert(EvidenceSnapshot).values(**values).on_conflict_do_nothing(
        index_elements=["plan_id", "anchor_id", "span_hash"])
    await session.execute(stmt)
    await session.flush()
    row = (await session.execute(select(EvidenceSnapshot).where(
        EvidenceSnapshot.plan_id == plan_id, EvidenceSnapshot.anchor_id == unit.anchor_id,
        EvidenceSnapshot.span_hash == unit.span_hash,
    ).execution_options(populate_existing=True))).scalar_one()
    if issue_id is not None and row.issue_id != issue_id:
        # A re-planned plan supersedes its issues but keeps their snapshots. The same
        # passage found again belongs to the new issue, or the new plan would have
        # no evidence of its own for it.
        owner_state = (await session.scalar(select(ResearchIssue.state).where(
            ResearchIssue.id == row.issue_id)) if row.issue_id is not None else None)
        if row.issue_id is None or owner_state == "superseded":
            row.issue_id = issue_id
            row.query_id = query_id
        elif issue_id not in (row.shared_issue_ids or []):
            # Another live issue found the same passage: it is evidence for both.
            row.shared_issue_ids = [*(row.shared_issue_ids or []), issue_id]
        await session.flush()
    return row


def issue_ids_of(snapshot: EvidenceSnapshot) -> set[str]:
    """Every issue a stored passage is evidence for."""
    owners = {i for i in (snapshot.shared_issue_ids or []) if i}
    if snapshot.issue_id:
        owners.add(snapshot.issue_id)
    return owners


async def snapshots_for_plan(
    session: AsyncSession, plan_id: str, *, states: tuple[str, ...] | None = None,
) -> list[EvidenceSnapshot]:
    stmt = select(EvidenceSnapshot).where(EvidenceSnapshot.plan_id == plan_id)
    if states is not None:
        stmt = stmt.where(EvidenceSnapshot.state.in_(states))
    rows = (await session.execute(
        stmt.order_by(EvidenceSnapshot.created_at, EvidenceSnapshot.id)
        .execution_options(populate_existing=True))).scalars()
    return list(rows)


def withdraw(snapshot: EvidenceSnapshot, reason: str, *, state: str = "withdrawn") -> None:
    """Tombstone: identifiers and hashes remain, the text is not re-served."""
    snapshot.state = state
    snapshot.state_reason = reason
    if state == "withdrawn":
        snapshot.text = None
        snapshot.context = None


def binds_of(snapshot: EvidenceSnapshot) -> Binds:
    raw = (snapshot.applicability or {}).get("binds") if isinstance(
        snapshot.applicability, dict) else None
    if raw == "bound":
        return "binds"
    if raw == "not_bound":
        return "not_bound"
    return "unknown"


def currentness_of(snapshot: EvidenceSnapshot) -> Currentness:
    raw = (snapshot.currentness or {}).get("state") if isinstance(
        snapshot.currentness, dict) else None
    return cast(Currentness, raw) if raw in _CURRENTNESS else "unknown"


def legal_fact(snapshot: EvidenceSnapshot) -> LegalEvidenceFact | None:
    """The validator view of an ACTIVE, citable snapshot; None otherwise."""
    if (snapshot.state != "active" or not snapshot.text or not snapshot.source_id
            or not snapshot.version_id):
        return None
    quotable, export = derive_rights(snapshot.licence)
    return LegalEvidenceFact(
        provider="open_alvary", anchor_id=snapshot.anchor_id, source_id=snapshot.source_id,
        version_id=snapshot.version_id, span_hash=snapshot.span_hash, text=snapshot.text,
        complete=snapshot.complete is True, currentness=currentness_of(snapshot),
        binds=binds_of(snapshot), rights=RightsFacts(quotation_allowed=quotable,
                                                    export_allowed=export),
        expression_id=snapshot.expression_id, original_file_hash=snapshot.original_sha256,
        content_hash=snapshot.content_hash, jurisdiction=snapshot.jurisdiction,
        checked_at=snapshot.checked_at,
    )


def evidence_set(
    snapshots: list[EvidenceSnapshot],
    documents: list[DocumentEvidenceFact] | None = None,
    facts: list[ConfirmedFact] | None = None,
    support: Mapping[tuple[str, str], SupportVerdict] | None = None,
    lawyer_added: list[LegalEvidenceFact] | None = None,
) -> EvidenceSet:
    legal = [f for f in (legal_fact(s) for s in snapshots) if f is not None]
    if lawyer_added:
        legal.extend(f for f in lawyer_added if f.provider == "lawyer_added" and f.verified)
    return EvidenceSet.build(
        legal=legal, documents=documents or [], facts=facts or [], support=support,
    )


def now_utc() -> datetime:
    return datetime.now(UTC)
