"""Advisory category lifecycle (docs/11 section 2; tasks 5.13 and 6.13).

Controls only. Nothing is seeded, nothing ships active and no jurisdiction or topic
is baked in (D36: scope is data). An operator creates a draft. Moving it forward
needs recorded approvals from distinct authorised humans, none of them the draft's
creator, and each bound to the draft's current content hash:

  draft --(>=2 `pilot_entry` approvals, task 10.7)--> approved_for_pilot
  approved_for_pilot --(>=2 `activation` approvals + evaluation evidence, task 10.15)--> active

Recording an approval NEVER changes state. The transition is a separate explicit
call, so the two human gates (10.7 and 10.15) can never auto-advance one another.
Suspension is immediate and needs one operator; reactivation after a suspension
needs fresh activation approvals recorded after it. Editing a draft changes its
content hash, which voids every earlier approval.
Services flush(); callers commit.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.advisory import (
    ACTIVE,
    APPROVAL_ACTIVATION,
    APPROVAL_KINDS,
    APPROVAL_PILOT_ENTRY,
    APPROVED_FOR_PILOT,
    DRAFT,
    RETIRED,
    SUSPENDED,
    TRANSITIONS,
    AdvisoryCategoryApproval,
    AdvisoryCategoryVersion,
)
from app.services import task_service
from app.services.durable_step import hash_payload

MIN_APPROVERS = 2
KNOWN_CLAIM_KINDS = frozenset({
    "document_observation", "legal_rule", "application", "commercial_suggestion",
    "service_information"})
SCOPE_KEYS = ("jurisdictions", "topic_families", "issue_families", "party_roles")
# Placeholders and fixtures can never be activated (docs/11 s2, task 6.13).
UNSPECIFIED_JURISDICTIONS = frozenset({
    "", "*", "any", "all", "none", "unspecified", "unknown", "generic", "fixture", "test",
    "example", "demo", "sample", "xx", "zz"})
MAX_ITEMS = 50
MAX_TEXT = 200


class CategoryError(RuntimeError):
    """Base class. Messages are safe to return to the operator."""


class CategoryNotFound(CategoryError):
    pass


class CategoryInvalid(CategoryError):
    pass


class CategoryStateError(CategoryError):
    pass


class ApprovalError(CategoryError):
    pass


def _strings(value: Any, field: str, *, lower: bool = False) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_ITEMS:
        raise CategoryInvalid(f"{field} must be a list of at most {MAX_ITEMS} strings")
    out: set[str] = set()
    for item in value:
        if not isinstance(item, str) or not 1 <= len(item.strip()) <= MAX_TEXT:
            raise CategoryInvalid(f"{field} holds an invalid entry")
        out.add(item.strip().casefold() if lower else item.strip())
    return sorted(out)


def normalise(fields: dict[str, Any]) -> dict[str, Any]:
    """Validate and canonicalise the content of a draft (sorted, de-duplicated)."""
    scope_in = fields.get("scope") or {}
    if not isinstance(scope_in, dict) or set(scope_in) - set(SCOPE_KEYS):
        raise CategoryInvalid("scope has unknown keys")
    scope = {k: _strings(scope_in.get(k, []), f"scope.{k}", lower=True) for k in SCOPE_KEYS}
    claim_kinds = _strings(fields.get("permitted_claim_kinds", []), "permitted_claim_kinds")
    if set(claim_kinds) - KNOWN_CLAIM_KINDS:
        raise CategoryInvalid("permitted_claim_kinds holds an unknown claim kind")
    checks_in = fields.get("source_checks") or {}
    if not isinstance(checks_in, dict) or set(checks_in) - {
            "currentness_required", "applicability_required"}:
        raise CategoryInvalid("source_checks has unknown keys")
    title = str(fields.get("title", "")).strip()
    if not 1 <= len(title) <= 200:
        raise CategoryInvalid("title is required (up to 200 characters)")
    return {
        "title": title, "scope": scope,
        "required_facts": _strings(fields.get("required_facts", []), "required_facts"),
        "required_source_classes": _strings(
            fields.get("required_source_classes", []), "required_source_classes"),
        "source_checks": {"currentness_required": bool(checks_in.get("currentness_required")),
                          "applicability_required": bool(
                              checks_in.get("applicability_required"))},
        "permitted_claim_kinds": claim_kinds,
        "permitted_recommendation_types": _strings(
            fields.get("permitted_recommendation_types", []), "permitted_recommendation_types"),
        "prohibited_outputs": _strings(
            fields.get("prohibited_outputs", []), "prohibited_outputs", lower=True),
        "review_triggers": _strings(
            fields.get("review_triggers", []), "review_triggers", lower=True),
        "evaluation_evidence": _strings(
            fields.get("evaluation_evidence", []), "evaluation_evidence"),
    }


def content_hash(category_key: str, version: int, content: dict[str, Any]) -> str:
    return hash_payload({"category_key": category_key, "version": version, **content})


def _content_of(row: AdvisoryCategoryVersion) -> dict[str, Any]:
    return {
        "title": row.title, "scope": row.scope, "required_facts": row.required_facts,
        "required_source_classes": row.required_source_classes,
        "source_checks": row.source_checks, "permitted_claim_kinds": row.permitted_claim_kinds,
        "permitted_recommendation_types": row.permitted_recommendation_types,
        "prohibited_outputs": row.prohibited_outputs, "review_triggers": row.review_triggers,
        "evaluation_evidence": row.evaluation_evidence,
    }


def activation_blockers(row: AdvisoryCategoryVersion) -> list[str]:
    """Why this record cannot be activated; empty means every required field is present
    and no placeholder or fixture value is used."""
    blockers: list[str] = []
    jurisdictions = row.scope.get("jurisdictions", [])
    if not jurisdictions:
        blockers.append("scope.jurisdictions is empty")
    if any(j in UNSPECIFIED_JURISDICTIONS or j.startswith(("fixture", "test_", "test-"))
           for j in jurisdictions):
        blockers.append("scope.jurisdictions holds an unspecified or fixture value")
    if not row.scope.get("topic_families"):
        blockers.append("scope.topic_families is empty")
    if not row.required_facts:
        blockers.append("required_facts is empty")
    if not row.required_source_classes:
        blockers.append("required_source_classes is empty")
    if not (row.source_checks.get("currentness_required")
            and row.source_checks.get("applicability_required")):
        blockers.append("currentness and applicability checks are both required")
    if not row.permitted_claim_kinds:
        blockers.append("permitted_claim_kinds is empty")
    if not row.evaluation_evidence:
        blockers.append("evaluation evidence reference is missing")
    return blockers


async def _load(session: AsyncSession, category_id: str, *, lock: bool = False,
                ) -> AdvisoryCategoryVersion:
    stmt = select(AdvisoryCategoryVersion).where(AdvisoryCategoryVersion.id == category_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise CategoryNotFound("category not found")
    return row


async def get(session: AsyncSession, category_id: str) -> AdvisoryCategoryVersion:
    return await _load(session, category_id)


async def list_categories(
    session: AsyncSession, *, state: str | None = None, limit: int = 100,
) -> list[AdvisoryCategoryVersion]:
    stmt = select(AdvisoryCategoryVersion).order_by(
        AdvisoryCategoryVersion.category_key, AdvisoryCategoryVersion.version.desc()
    ).limit(limit)
    if state:
        stmt = stmt.where(AdvisoryCategoryVersion.state == state)
    return list((await session.execute(stmt)).scalars())


async def create_draft(
    session: AsyncSession, *, operator_user_id: str, category_key: str, fields: dict[str, Any],
) -> AdvisoryCategoryVersion:
    key = category_key.strip()
    if not 1 <= len(key) <= 64 or not all(c.isalnum() or c in "_-." for c in key):
        raise CategoryInvalid("category_key must be 1-64 letters, digits, _ - or .")
    content = normalise(fields)
    await session.execute(select(func.pg_advisory_xact_lock(
        func.hashtext("advisory_category:" + key))))
    version = int((await session.execute(select(func.coalesce(
        func.max(AdvisoryCategoryVersion.version), 0)).where(
        AdvisoryCategoryVersion.category_key == key))).scalar_one()) + 1
    row = AdvisoryCategoryVersion(
        category_key=key, version=version, state=DRAFT, created_by_user_id=operator_user_id,
        content_hash=content_hash(key, version, content), **content)
    session.add(row)
    await session.flush()
    return row


async def update_draft(
    session: AsyncSession, *, category_id: str, expected_revision: int,
    fields: dict[str, Any],
) -> AdvisoryCategoryVersion:
    row = await _load(session, category_id, lock=True)
    if row.state != DRAFT:
        raise CategoryStateError("only a draft can be edited")
    if row.revision != expected_revision:
        raise CategoryStateError("the draft changed; reload before editing")
    content = normalise({**_content_of(row), **fields})
    for name, value in content.items():
        setattr(row, name, value)
    row.content_hash = content_hash(row.category_key, row.version, content)
    row.revision += 1
    await session.flush()
    return row


async def record_approval(
    session: AsyncSession, *, approver_user_id: str, category_id: str, kind: str,
    statement: str = "", evidence_refs: list[str] | None = None,
) -> AdvisoryCategoryApproval:
    """Record one human approval bound to the current content hash. Changes no state."""
    if kind not in APPROVAL_KINDS:
        raise ApprovalError("unknown approval kind")
    row = await _load(session, category_id, lock=True)
    allowed = {APPROVAL_PILOT_ENTRY: (DRAFT,),
               APPROVAL_ACTIVATION: (APPROVED_FOR_PILOT, SUSPENDED)}[kind]
    if row.state not in allowed:
        raise ApprovalError(f"a {kind} approval cannot be recorded in state {row.state}")
    if approver_user_id == row.created_by_user_id:
        raise ApprovalError("the author of a draft cannot approve it")
    if kind == APPROVAL_ACTIVATION and not row.evaluation_evidence:
        raise ApprovalError("record the evaluation evidence reference before activation approval")
    existing = (await session.execute(select(AdvisoryCategoryApproval).where(
        AdvisoryCategoryApproval.category_version_id == row.id,
        AdvisoryCategoryApproval.approver_user_id == approver_user_id,
        AdvisoryCategoryApproval.kind == kind,
        AdvisoryCategoryApproval.content_hash == row.content_hash,
    ))).scalar_one_or_none()
    if existing is not None:
        # Re-affirming after a suspension counts again; the original row is kept.
        existing.updated_at = await task_service.database_time(session)
        await session.flush()
        return existing
    approval = AdvisoryCategoryApproval(
        category_version_id=row.id, approver_user_id=approver_user_id, kind=kind,
        content_hash=row.content_hash, statement=statement.strip()[:500],
        evidence_refs=_strings(evidence_refs or [], "evidence_refs"))
    session.add(approval)
    await session.flush()
    return approval


async def _distinct_approvers(
    session: AsyncSession, row: AdvisoryCategoryVersion, kind: str, *,
    after: datetime | None = None,
) -> set[str]:
    stmt = select(AdvisoryCategoryApproval).where(
        AdvisoryCategoryApproval.category_version_id == row.id,
        AdvisoryCategoryApproval.kind == kind,
        AdvisoryCategoryApproval.content_hash == row.content_hash)
    if after is not None:
        stmt = stmt.where(AdvisoryCategoryApproval.updated_at > after)
    return {a.approver_user_id for a in (await session.execute(stmt)).scalars()
            if a.approver_user_id != row.created_by_user_id}


async def advance(
    session: AsyncSession, *, category_id: str, target: str, reason: str = "",
) -> AdvisoryCategoryVersion:
    """Explicit state transition. Approvals are checked, never assumed."""
    row = await _load(session, category_id, lock=True)
    if target not in TRANSITIONS.get(row.state, frozenset()):
        raise CategoryStateError(f"a {row.state} category cannot become {target}")
    now = await task_service.database_time(session)
    if target == APPROVED_FOR_PILOT:
        if len(await _distinct_approvers(session, row, APPROVAL_PILOT_ENTRY)) < MIN_APPROVERS:
            raise ApprovalError(
                f"{MIN_APPROVERS} distinct pilot-entry approvals for the current content are "
                "required")
    elif target == ACTIVE:
        blockers = activation_blockers(row)
        if blockers:
            raise CategoryInvalid("cannot activate: " + "; ".join(blockers))
        after = row.suspended_at if row.state == SUSPENDED else None
        if len(await _distinct_approvers(
                session, row, APPROVAL_ACTIVATION, after=after)) < MIN_APPROVERS:
            raise ApprovalError(
                f"{MIN_APPROVERS} distinct activation approvals for the current content "
                "(recorded after any suspension) are required")
        row.activated_at = now
    elif target == SUSPENDED:
        if not reason.strip():
            raise CategoryInvalid("a suspension needs a reason")
        row.suspended_at = now
    elif target == RETIRED:
        row.retired_at = now
    row.state = target
    row.state_reason = reason.strip()[:200] or None
    row.revision += 1
    await session.flush()
    return row


def public_view(row: AdvisoryCategoryVersion) -> dict[str, Any]:
    return {
        "id": row.id, "category_key": row.category_key, "version": row.version,
        "state": row.state, "revision": row.revision, "content_hash": row.content_hash,
        "created_by_user_id": row.created_by_user_id, "state_reason": row.state_reason,
        **_content_of(row),
        "activation_blockers": activation_blockers(row),
        "activated_at": row.activated_at.isoformat() if row.activated_at else None,
        "suspended_at": row.suspended_at.isoformat() if row.suspended_at else None,
    }
