"""Advisory category lifecycle (docs/11 section 2; legal-research group 6).

Controls only. Nothing is seeded, nothing ships active and no jurisdiction or topic
is baked in (D36: scope is data). An operator creates a draft. Moving it forward
needs recorded approvals from distinct qualified professionals whose current
verified qualification and scope cover the category's jurisdiction, topic and
review function, none of them the draft's author, and each bound to the draft's
current content hash and exact typed evaluation evidence hash:

  draft --(roadmap pilot-entry record + >=2 qualified `pilot_entry` approvals)--> approved_for_pilot
  approved_for_pilot --(roadmap pilot-completion record + >=2 qualified `activation`
                        approvals + typed evaluation evidence)--> active

Recording an approval NEVER changes state. The transition is a separate explicit
operational call that writes one immutable transition receipt — the sole activation
grant. Suspension is immediate on one operator's action with a reason; reactivation
after a suspension needs fresh qualified activation approvals recorded after it.
Editing a draft changes its content hash, voiding every earlier approval.
Services flush(); callers commit.
"""
from __future__ import annotations

from datetime import UTC, datetime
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
    AdvisoryCategoryApproval,
    AdvisoryCategoryTransitionReceipt,
    AdvisoryCategoryVersion,
)
from app.models.professional import LawyerProfile, Verification
from app.services import release_lifecycle, task_service
from app.services.durable_step import hash_payload

MIN_APPROVERS = 2
# A roster entry with this function may give any category approval; otherwise
# the entry must name the specific function, such as `category_activation`.
GENERAL_REVIEW_FUNCTION = "category_review"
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
EVALUATION_EVIDENCE_KEYS = frozenset({
    "dataset_hash", "run_hash", "gate_results", "producing_pipeline_hash",
    "reviewer_id", "review_scope",
})
REVIEW_SCOPE_KEYS = frozenset({"jurisdictions", "topic_families", "review_functions"})
NOTICE_OPTIONS_TEMPLATE_KEY = "services_contract_notice_options_v1"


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


def _opt_str(value: Any, field: str, *, max_len: int = 128, lower: bool = False) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise CategoryInvalid(f"{field} must be a string")
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > max_len:
        raise CategoryInvalid(f"{field} exceeds {max_len} characters")
    return cleaned.casefold() if lower else cleaned


def _opt_dt(value: Any, field: str) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise CategoryInvalid(f"{field} must be a valid ISO-8601 timestamp") from exc
    else:
        raise CategoryInvalid(f"{field} must be an ISO-8601 timestamp")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt


def _normalise_evaluation_evidence(value: Any) -> dict[str, Any] | None:
    """Validate and canonicalise the typed evaluation evidence record (Req 19.8, 22.7)."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise CategoryInvalid(
            "evaluation_evidence must be a typed object record, not a free-text string or list"
        )
    unknown = set(value) - EVALUATION_EVIDENCE_KEYS
    if unknown:
        raise CategoryInvalid("evaluation_evidence has unknown keys")
    missing = EVALUATION_EVIDENCE_KEYS - set(value)
    if missing:
        raise CategoryInvalid(
            "evaluation_evidence is missing required fields: " + ", ".join(sorted(missing))
        )
    dataset_hash = _opt_str(value.get("dataset_hash"), "evaluation_evidence.dataset_hash",
                            max_len=128)
    run_hash = _opt_str(value.get("run_hash"), "evaluation_evidence.run_hash", max_len=128)
    pipeline_hash = _opt_str(
        value.get("producing_pipeline_hash"),
        "evaluation_evidence.producing_pipeline_hash",
        max_len=128,
    )
    reviewer_id = _opt_str(value.get("reviewer_id"), "evaluation_evidence.reviewer_id",
                           max_len=128)
    if not all((dataset_hash, run_hash, pipeline_hash, reviewer_id)):
        raise CategoryInvalid(
            "evaluation_evidence hashes and reviewer_id must be non-empty strings"
        )

    scope_in = value.get("review_scope")
    if not isinstance(scope_in, dict) or set(scope_in) - REVIEW_SCOPE_KEYS:
        raise CategoryInvalid("evaluation_evidence.review_scope is invalid")
    review_scope = {
        "jurisdictions": _strings(
            scope_in.get("jurisdictions", []),
            "evaluation_evidence.review_scope.jurisdictions",
            lower=True,
        ),
        "topic_families": _strings(
            scope_in.get("topic_families", []),
            "evaluation_evidence.review_scope.topic_families",
            lower=True,
        ),
        "review_functions": _strings(
            scope_in.get("review_functions", []),
            "evaluation_evidence.review_scope.review_functions",
            lower=True,
        ),
    }

    gates_in = value.get("gate_results")
    if not isinstance(gates_in, dict) or not gates_in or len(gates_in) > MAX_ITEMS:
        raise CategoryInvalid(
            "evaluation_evidence.gate_results must be a non-empty map per category/issue family"
        )
    gate_results: dict[str, Any] = {}
    for gate_key, result in sorted(gates_in.items()):
        if not isinstance(gate_key, str) or not 1 <= len(gate_key.strip()) <= MAX_TEXT:
            raise CategoryInvalid("evaluation_evidence.gate_results has an invalid key")
        if not isinstance(result, dict) or not isinstance(result.get("passed"), bool):
            raise CategoryInvalid(
                f"evaluation_evidence.gate_results[{gate_key!r}] must include boolean 'passed'"
            )
        gate_results[gate_key.strip()] = dict(result)

    return {
        "dataset_hash": dataset_hash,
        "run_hash": run_hash,
        "producing_pipeline_hash": pipeline_hash,
        "reviewer_id": reviewer_id,
        "review_scope": review_scope,
        "gate_results": gate_results,
    }


def _normalise_qualified_approvers(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_ITEMS:
        raise CategoryInvalid(f"qualified_approvers must be a list of at most {MAX_ITEMS} entries")
    normalised: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in value:
        if not isinstance(entry, dict):
            raise CategoryInvalid("qualified_approvers entries must be objects")
        uid = _opt_str(entry.get("user_id"), "qualified_approvers.user_id", max_len=64)
        if not uid or uid in seen:
            raise CategoryInvalid("qualified_approvers must have distinct non-empty user_id")
        scope_in = entry.get("scope")
        if not isinstance(scope_in, dict) or set(scope_in) - REVIEW_SCOPE_KEYS:
            raise CategoryInvalid("qualified_approvers.scope is invalid")
        scope = {
            "jurisdictions": _strings(
                scope_in.get("jurisdictions", []),
                "qualified_approvers.scope.jurisdictions",
                lower=True,
            ),
            "topic_families": _strings(
                scope_in.get("topic_families", []),
                "qualified_approvers.scope.topic_families",
                lower=True,
            ),
            "review_functions": _strings(
                scope_in.get("review_functions", []),
                "qualified_approvers.scope.review_functions",
                lower=True,
            ),
        }
        seen.add(uid)
        normalised.append({"user_id": uid, "scope": scope})
    return sorted(normalised, key=lambda item: item["user_id"])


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

    evidence = _normalise_evaluation_evidence(fields.get("evaluation_evidence"))
    evidence_hash = hash_payload(evidence) if evidence is not None else None
    effective_at = _opt_dt(fields.get("effective_at"), "effective_at")
    expires_at = _opt_dt(fields.get("expires_at"), "expires_at")
    if effective_at and expires_at and expires_at <= effective_at:
        raise CategoryInvalid("expires_at must be later than effective_at")

    return {
        "title": title,
        "scope": scope,
        "required_facts": _strings(fields.get("required_facts", []), "required_facts"),
        "required_source_classes": _strings(
            fields.get("required_source_classes", []), "required_source_classes"),
        "source_checks": {
            "currentness_required": bool(checks_in.get("currentness_required")),
            "applicability_required": bool(checks_in.get("applicability_required")),
        },
        "permitted_claim_kinds": claim_kinds,
        "permitted_recommendation_types": _strings(
            fields.get("permitted_recommendation_types", []), "permitted_recommendation_types"),
        "prohibited_outputs": _strings(
            fields.get("prohibited_outputs", []), "prohibited_outputs", lower=True),
        "review_triggers": _strings(
            fields.get("review_triggers", []), "review_triggers", lower=True),
        "evaluation_evidence": evidence,
        "evaluation_evidence_hash": evidence_hash,
        "contract_family": _opt_str(
            fields.get("contract_family"), "contract_family", max_len=128, lower=True),
        "supported_languages": _strings(
            fields.get("supported_languages", []), "supported_languages", lower=True),
        "qualified_approvers": _normalise_qualified_approvers(
            fields.get("qualified_approvers", [])),
        "generator_version": _opt_str(
            fields.get("generator_version"), "generator_version", max_len=64),
        "validator_version": _opt_str(
            fields.get("validator_version"), "validator_version", max_len=64),
        "prompt_version": _opt_str(
            fields.get("prompt_version"), "prompt_version", max_len=64),
        "producing_pipeline_hash": _opt_str(
            fields.get("producing_pipeline_hash"), "producing_pipeline_hash", max_len=64),
        "effective_at": effective_at,
        "expires_at": expires_at,
    }


def _serialisable_content(content: dict[str, Any]) -> dict[str, Any]:
    out = dict(content)
    for dt_key in ("effective_at", "expires_at"):
        val = out.get(dt_key)
        out[dt_key] = val.isoformat() if isinstance(val, datetime) else val
    return out


def content_hash(category_key: str, version: int, content: dict[str, Any]) -> str:
    return hash_payload({
        "category_key": category_key,
        "version": version,
        **_serialisable_content(content),
    })


def _content_of(row: AdvisoryCategoryVersion) -> dict[str, Any]:
    return {
        "title": row.title,
        "scope": row.scope,
        "required_facts": row.required_facts,
        "required_source_classes": row.required_source_classes,
        "source_checks": row.source_checks,
        "permitted_claim_kinds": row.permitted_claim_kinds,
        "permitted_recommendation_types": row.permitted_recommendation_types,
        "prohibited_outputs": row.prohibited_outputs,
        "review_triggers": row.review_triggers,
        "evaluation_evidence": row.evaluation_evidence,
        "evaluation_evidence_hash": row.evaluation_evidence_hash,
        "contract_family": row.contract_family,
        "supported_languages": row.supported_languages,
        "qualified_approvers": row.qualified_approvers,
        "generator_version": row.generator_version,
        "validator_version": row.validator_version,
        "prompt_version": row.prompt_version,
        "producing_pipeline_hash": row.producing_pipeline_hash,
        "effective_at": row.effective_at,
        "expires_at": row.expires_at,
    }


def activation_blockers(row: AdvisoryCategoryVersion) -> list[str]:
    """Why this record cannot be activated; empty means every required field is present,
    typed evaluation gates passed, and no placeholder or fixture value is used."""
    blockers: list[str] = []
    jurisdictions = row.scope.get("jurisdictions", [])
    if not jurisdictions:
        blockers.append("scope.jurisdictions is empty")
    if any(j in UNSPECIFIED_JURISDICTIONS or j.startswith(("fixture", "test_", "test-"))
           for j in jurisdictions):
        blockers.append("scope.jurisdictions holds an unspecified or fixture value")
    if not row.scope.get("topic_families"):
        blockers.append("scope.topic_families is empty")
    if not row.contract_family:
        blockers.append("contract_family is missing")
    if not row.supported_languages:
        blockers.append("supported_languages is empty")
    if not row.required_facts:
        blockers.append("required_facts is empty")
    if not row.required_source_classes:
        blockers.append("required_source_classes is empty")
    if not (row.source_checks.get("currentness_required")
            and row.source_checks.get("applicability_required")):
        blockers.append("currentness and applicability checks are both required")
    if not row.permitted_claim_kinds:
        blockers.append("permitted_claim_kinds is empty")
    if len(row.qualified_approvers or []) < MIN_APPROVERS:
        blockers.append(f"at least {MIN_APPROVERS} qualified_approvers with scope are required")
    if not row.generator_version:
        blockers.append("generator_version is missing")
    if not row.validator_version:
        blockers.append("validator_version is missing")
    if not row.prompt_version:
        blockers.append("prompt_version is missing")
    if not row.producing_pipeline_hash:
        blockers.append("producing_pipeline_hash is missing")
    if row.effective_at is None or row.expires_at is None:
        blockers.append("effective_at and expires_at are both required")
    elif row.expires_at <= row.effective_at:
        blockers.append("expires_at must be later than effective_at")

    ev = row.evaluation_evidence
    if not isinstance(ev, dict) or not row.evaluation_evidence_hash:
        blockers.append("typed evaluation_evidence record is missing")
    else:
        try:
            normalised_ev = _normalise_evaluation_evidence(ev)
        except CategoryInvalid as exc:
            blockers.append(str(exc))
            normalised_ev = None
        if normalised_ev is not None:
            if (row.producing_pipeline_hash
                    and normalised_ev["producing_pipeline_hash"] != row.producing_pipeline_hash):
                blockers.append(
                    "evaluation_evidence.producing_pipeline_hash does not match "
                    "producing_pipeline_hash"
                )
            failed_gates = [
                k for k, v in normalised_ev["gate_results"].items() if not v.get("passed")
            ]
            if failed_gates:
                blockers.append(
                    "evaluation_evidence has failing gates: " + ", ".join(sorted(failed_gates))
                )
    return blockers


async def evaluation_run_blockers(
    session: AsyncSession, row: AdvisoryCategoryVersion,
) -> list[str]:
    """Bind the typed evidence to a stored, server-scored run of the deployed pipeline.

    The evidence fields are otherwise only what an operator typed. Activation
    needs the named run to exist, to cover the same dataset and pipeline, to
    carry exactly the gate results the server computed, and to have passed;
    and the pipeline must be the one this deployment runs.
    """
    from app.research.pipeline_identity import deployed_pipeline_hash
    from app.services.evaluation_runs import get_run

    ev = row.evaluation_evidence if isinstance(row.evaluation_evidence, dict) else None
    if ev is None:
        return ["typed evaluation_evidence record is missing"]
    blockers: list[str] = []
    if row.producing_pipeline_hash != deployed_pipeline_hash():
        blockers.append("producing_pipeline_hash is not the pipeline deployed now")
    run = await get_run(session, str(ev.get("run_hash") or ""))
    if run is None:
        blockers.append("evaluation_evidence.run_hash does not name a recorded evaluation run")
        return blockers
    if ev.get("dataset_hash") != run.dataset_hash:
        blockers.append("evaluation_evidence.dataset_hash does not match the recorded run")
    if row.producing_pipeline_hash != run.pipeline_hash:
        blockers.append("the recorded run evaluated a different pipeline")
    if ev.get("gate_results") != run.gate_results:
        blockers.append("evaluation_evidence.gate_results do not match the recorded run")
    if not run.passed:
        blockers.append("the recorded evaluation run did not pass its gates")
    return blockers


# --- Qualified category approver resolution (Req 19.4, 19.10) ---------------


def _csv_set(raw: str | None) -> set[str]:
    return {item.strip().casefold() for item in (raw or "").split(",") if item.strip()}


async def _active_verified_profiles(
    session: AsyncSession, user_id: str,
) -> list[tuple[LawyerProfile, Verification]]:
    today = (await task_service.database_time(session)).date().isoformat()
    rows = (
        await session.execute(
            select(LawyerProfile, Verification)
            .join(Verification, Verification.profile_id == LawyerProfile.id)
            .where(
                LawyerProfile.owner_user_id == user_id,
                LawyerProfile.publication_state != "suspended",
                Verification.state == "verified",
            )
            .order_by(Verification.created_at.desc(), Verification.id.desc())
        )
    ).all()
    active: list[tuple[LawyerProfile, Verification]] = []
    for profile, verification in rows:
        if verification.expires_at and verification.expires_at < today:
            continue
        active.append((profile, verification))
    return active


async def is_qualified_approver(session: AsyncSession, user_id: str) -> bool:
    """True when `user_id` currently holds at least one active verified professional
    qualification (used for read visibility under Req 19.10)."""
    return bool(await _active_verified_profiles(session, user_id))


async def resolve_qualified_approver_scope(
    session: AsyncSession,
    *,
    user_id: str,
    jurisdictions: list[str],
    topic_families: list[str],
    required_function: str = "category_review",
) -> dict[str, Any]:
    """Verify `user_id` holds a current verified professional qualification whose
    recorded scope covers the category's jurisdiction, topic and review function.
    Operator status alone never satisfies this check."""
    profiles = await _active_verified_profiles(session, user_id)
    if not profiles:
        raise ApprovalError(
            "approver lacks a current verified professional qualification; "
            "operator status alone is not sufficient"
        )
    req_j = {j.casefold() for j in jurisdictions if j.strip()}
    req_t = {t.casefold() for t in topic_families if t.strip()}
    for profile, verification in profiles:
        prof_j = _csv_set(profile.jurisdictions)
        prof_t = _csv_set(profile.practice_areas)
        if req_j and not req_j.issubset(prof_j):
            continue
        if req_t and not req_t.issubset(prof_t):
            continue
        return {
            "profile_id": profile.id,
            "verification_id": verification.id,
            "check_type": verification.check_type,
            "jurisdictions": sorted(prof_j),
            "topic_families": sorted(prof_t),
            "review_function": required_function,
            "verified_at": verification.checked_at,
            "expires_at": verification.expires_at,
        }
    raise ApprovalError(
        "approver's verified professional scope does not cover this category's "
        "jurisdiction, topic and review function"
    )


# --- CRUD & draft template (Req 19.1, 19.2, 19.7, 19.11) --------------------


async def _load(
    session: AsyncSession, category_id: str, *, lock: bool = False,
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
        category_key=key,
        version=version,
        state=DRAFT,
        created_by_user_id=operator_user_id,
        content_hash=content_hash(key, version, content),
        **content,
    )
    session.add(row)
    await session.flush()
    return row


async def create_notice_options_template_draft(
    session: AsyncSession, *, operator_user_id: str,
) -> AdvisoryCategoryVersion:
    """Load `services_contract_notice_options_v1` as an editable DRAFT with no
    jurisdiction. Never seeds or activates a category (Req 19.11)."""
    template_fields: dict[str, Any] = {
        "title": "Services contract notice and termination options (draft template)",
        "contract_family": "services_contract",
        "supported_languages": ["en"],
        "scope": {
            "jurisdictions": [],
            "topic_families": ["services_contract"],
            "issue_families": [],
            "party_roles": ["client", "supplier"],
        },
        "required_facts": ["contract_type", "notice_given"],
        "required_source_classes": ["legislation"],
        "source_checks": {"currentness_required": True, "applicability_required": True},
        "permitted_claim_kinds": ["document_observation", "legal_rule", "application"],
        "permitted_recommendation_types": ["conditional_option"],
        "prohibited_outputs": ["guaranteed outcome"],
        "review_triggers": ["terminate immediately", "litigation", "fraud"],
        "evaluation_evidence": None,
    }
    return await create_draft(
        session,
        operator_user_id=operator_user_id,
        category_key=NOTICE_OPTIONS_TEMPLATE_KEY,
        fields=template_fields,
    )


async def update_draft(
    session: AsyncSession, *, category_id: str, expected_revision: int,
    fields: dict[str, Any],
) -> AdvisoryCategoryVersion:
    row = await _load(session, category_id, lock=True)
    if row.state != DRAFT:
        raise CategoryStateError("only a draft can be edited")
    if row.revision != expected_revision:
        raise CategoryStateError("the draft changed; reload before editing")
    merged = {**_content_of(row), **fields}
    content = normalise(merged)
    for name, value in content.items():
        setattr(row, name, value)
    row.content_hash = content_hash(row.category_key, row.version, content)
    row.revision += 1
    await session.flush()
    return row


# --- Approvals & operational transitions with receipts (Req 19.4-19.6, 19.9) -


async def record_approval(
    session: AsyncSession, *, approver_user_id: str, category_id: str, kind: str,
    statement: str = "", evidence_refs: list[str] | None = None,
) -> AdvisoryCategoryApproval:
    """Record one qualified-approver approval bound to the current content hash
    and exact typed evaluation hash. Changes no state."""
    if kind not in APPROVAL_KINDS:
        raise ApprovalError("unknown approval kind")
    row = await _load(session, category_id, lock=True)
    allowed = {
        APPROVAL_PILOT_ENTRY: (DRAFT,),
        APPROVAL_ACTIVATION: (APPROVED_FOR_PILOT, SUSPENDED),
    }[kind]
    if row.state not in allowed:
        raise ApprovalError(f"a {kind} approval cannot be recorded in state {row.state}")
    if approver_user_id == row.created_by_user_id:
        raise ApprovalError("the author of a draft cannot approve it")
    if kind == APPROVAL_ACTIVATION and not row.evaluation_evidence_hash:
        raise ApprovalError("record typed evaluation_evidence before activation approval")

    required_function = f"category_{kind}"
    roster_entry = next(
        (e for e in row.qualified_approvers or [] if e.get("user_id") == approver_user_id),
        None,
    )
    if roster_entry is None:
        raise ApprovalError("the approver is not on this category's qualified_approvers roster")
    functions = set((roster_entry.get("scope") or {}).get("review_functions") or [])
    if not functions & {required_function, GENERAL_REVIEW_FUNCTION}:
        raise ApprovalError(
            f"the approver's roster entry does not include the {required_function} "
            f"or {GENERAL_REVIEW_FUNCTION} review function"
        )

    verified_scope = await resolve_qualified_approver_scope(
        session,
        user_id=approver_user_id,
        jurisdictions=row.scope.get("jurisdictions", []),
        topic_families=row.scope.get("topic_families", []),
        required_function=required_function,
    )

    existing = (await session.execute(select(AdvisoryCategoryApproval).where(
        AdvisoryCategoryApproval.category_version_id == row.id,
        AdvisoryCategoryApproval.approver_user_id == approver_user_id,
        AdvisoryCategoryApproval.kind == kind,
        AdvisoryCategoryApproval.content_hash == row.content_hash,
    ))).scalar_one_or_none()
    if existing is not None:
        # Re-affirming after a suspension counts again; update bound scope/eval hash.
        existing.evaluation_evidence_hash = row.evaluation_evidence_hash
        existing.verified_scope = verified_scope
        existing.updated_at = await task_service.database_time(session)
        await session.flush()
        return existing

    approval = AdvisoryCategoryApproval(
        category_version_id=row.id,
        approver_user_id=approver_user_id,
        kind=kind,
        content_hash=row.content_hash,
        evaluation_evidence_hash=row.evaluation_evidence_hash,
        verified_scope=verified_scope,
        statement=statement.strip()[:500],
        evidence_refs=_strings(evidence_refs or [], "evidence_refs"),
    )
    session.add(approval)
    await session.flush()
    return approval


async def _qualified_approvals(
    session: AsyncSession, row: AdvisoryCategoryVersion, kind: str, *,
    after: datetime | None = None, operator_user_id: str | None = None,
) -> list[AdvisoryCategoryApproval]:
    """Approvals that still count now.

    An approval counts only while its approver is on the roster, still holds a
    current verification covering the category, and is neither the draft's
    author nor the operator making the transition.
    """
    stmt = select(AdvisoryCategoryApproval).where(
        AdvisoryCategoryApproval.category_version_id == row.id,
        AdvisoryCategoryApproval.kind == kind,
        AdvisoryCategoryApproval.content_hash == row.content_hash,
    ).order_by(AdvisoryCategoryApproval.created_at, AdvisoryCategoryApproval.id)
    if after is not None:
        stmt = stmt.where(AdvisoryCategoryApproval.updated_at > after)
    rows = list((await session.execute(stmt)).scalars())
    roster = {e.get("user_id") for e in row.qualified_approvers or []}
    by_user: dict[str, AdvisoryCategoryApproval] = {}
    for approval in rows:
        if approval.approver_user_id == row.created_by_user_id:
            continue
        if operator_user_id and approval.approver_user_id == operator_user_id:
            continue
        if approval.approver_user_id not in roster:
            continue
        if not approval.verified_scope:
            continue
        if (row.evaluation_evidence_hash is not None
                and approval.evaluation_evidence_hash != row.evaluation_evidence_hash):
            continue
        if kind == APPROVAL_ACTIVATION and not approval.evaluation_evidence_hash:
            continue
        by_user[approval.approver_user_id] = approval
    current: list[AdvisoryCategoryApproval] = []
    for user_id, approval in by_user.items():
        try:
            await resolve_qualified_approver_scope(
                session,
                user_id=user_id,
                jurisdictions=row.scope.get("jurisdictions", []),
                topic_families=row.scope.get("topic_families", []),
                required_function=f"category_{kind}",
            )
        except ApprovalError:
            continue  # verification revoked, expired or narrowed since approving
        current.append(approval)
    return current


async def advance(
    session: AsyncSession,
    *,
    category_id: str,
    target: str,
    operator_user_id: str | None = None,
    reason: str = "",
    roadmap_approval_record_ids: list[str] | None = None,
) -> AdvisoryCategoryVersion:
    """Explicit operational state transition with immutable transition receipt."""
    row = await _load(session, category_id, lock=True)
    prior_state = row.state
    try:
        canonical_target = release_lifecycle.assert_transition(
            prior_state,
            target,
            profile=release_lifecycle.ADVISORY_CATEGORY_PROFILE,
            subject="category",
        )
    except release_lifecycle.ReleaseLifecycleError as exc:
        raise CategoryStateError(f"a {prior_state} category cannot become {target}") from exc
    target = release_lifecycle.to_advisory_category_state(canonical_target)
    now = await task_service.database_time(session)
    roadmap_ids = _strings(roadmap_approval_record_ids or [], "roadmap_approval_record_ids")
    approver_records: list[dict[str, Any]] = []

    if target == APPROVED_FOR_PILOT:
        if not roadmap_ids:
            raise ApprovalError(
                "approved_for_pilot requires the current roadmap pilot-entry approval record id"
            )
        approvals = await _qualified_approvals(
            session, row, APPROVAL_PILOT_ENTRY, operator_user_id=operator_user_id)
        if len(approvals) < MIN_APPROVERS:
            raise ApprovalError(
                f"{MIN_APPROVERS} distinct qualified pilot-entry approvals for the current "
                "content and evaluation hashes are required"
            )
        approver_records = [
            {
                "user_id": a.approver_user_id,
                "approval_id": a.id,
                "verified_scope": a.verified_scope,
            }
            for a in approvals
        ]
    elif target == ACTIVE:
        blockers = activation_blockers(row) + await evaluation_run_blockers(session, row)
        if blockers:
            raise CategoryInvalid("cannot activate: " + "; ".join(blockers))
        if not roadmap_ids:
            raise ApprovalError(
                "activation requires the current roadmap pilot-completion approval record id"
            )
        after = row.suspended_at if prior_state == SUSPENDED else None
        approvals = await _qualified_approvals(
            session, row, APPROVAL_ACTIVATION, after=after, operator_user_id=operator_user_id
        )
        if len(approvals) < MIN_APPROVERS:
            raise ApprovalError(
                f"{MIN_APPROVERS} distinct qualified activation approvals for the current "
                "content and evaluation hashes (recorded after any suspension) are required"
            )
        approver_records = [
            {
                "user_id": a.approver_user_id,
                "approval_id": a.id,
                "verified_scope": a.verified_scope,
            }
            for a in approvals
        ]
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

    receipt_payload = {
        "category_version_id": row.id,
        "category_key": row.category_key,
        "category_version": row.version,
        "prior_state": prior_state,
        "resulting_state": target,
        "operator_user_id": operator_user_id,
        "roadmap_approval_record_ids": roadmap_ids,
        "qualified_approvers": approver_records,
        "category_hash": row.content_hash,
        "evaluation_hash": row.evaluation_evidence_hash,
        "producing_pipeline_hash": row.producing_pipeline_hash,
        "reason": row.state_reason,
    }
    receipt = AdvisoryCategoryTransitionReceipt(
        **receipt_payload,
        receipt_hash=hash_payload(receipt_payload),
    )
    session.add(receipt)
    await session.flush()
    return row


async def list_transition_receipts(
    session: AsyncSession, category_id: str,
) -> list[AdvisoryCategoryTransitionReceipt]:
    return list(
        (
            await session.execute(
                select(AdvisoryCategoryTransitionReceipt)
                .where(AdvisoryCategoryTransitionReceipt.category_version_id == category_id)
                .order_by(
                    AdvisoryCategoryTransitionReceipt.created_at,
                    AdvisoryCategoryTransitionReceipt.id,
                )
            )
        ).scalars()
    )


async def get_transition_receipt(
    session: AsyncSession, receipt_id: str,
) -> AdvisoryCategoryTransitionReceipt:
    row = await session.get(AdvisoryCategoryTransitionReceipt, receipt_id)
    if row is None:
        raise CategoryNotFound("transition receipt not found")
    return row


def receipt_view(row: AdvisoryCategoryTransitionReceipt) -> dict[str, Any]:
    return {
        "id": row.id,
        "category_version_id": row.category_version_id,
        "category_key": row.category_key,
        "category_version": row.category_version,
        "prior_state": row.prior_state,
        "resulting_state": row.resulting_state,
        "operator_user_id": row.operator_user_id,
        "roadmap_approval_record_ids": row.roadmap_approval_record_ids,
        "qualified_approvers": row.qualified_approvers,
        "category_hash": row.category_hash,
        "evaluation_hash": row.evaluation_hash,
        "producing_pipeline_hash": row.producing_pipeline_hash,
        "reason": row.reason,
        "receipt_hash": row.receipt_hash,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def public_view(row: AdvisoryCategoryVersion) -> dict[str, Any]:
    content = _serialisable_content(_content_of(row))
    return {
        "id": row.id,
        "category_key": row.category_key,
        "version": row.version,
        "state": row.state,
        "revision": row.revision,
        "content_hash": row.content_hash,
        "created_by_user_id": row.created_by_user_id,
        "state_reason": row.state_reason,
        **content,
        "activation_blockers": activation_blockers(row),
        "activated_at": row.activated_at.isoformat() if row.activated_at else None,
        "suspended_at": row.suspended_at.isoformat() if row.suspended_at else None,
    }
