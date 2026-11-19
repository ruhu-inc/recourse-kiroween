"""Professional substantive admission, category-receipt gating, and owner-policy narrowing.

Implements:
- legal-research tasks 7.1 & 7.2 (Requirements 20.7, 21.1-21.3, 21.6, 21.7)
- professional-agent-runtime tasks 7.1 & 7.2 (Requirements 4.6, 5.5, 5.7, 5.8,
  5.11, 5.12, 8.1, 8.3-8.5, 8.7, 8.8)

Key invariants:
- The `autonomous_release_enabled` flag is a kill switch only and grants no
  authority. Each advisory category/version requires a current operational
  `AdvisoryCategoryTransitionReceipt` matching exact category, evaluation, and
  producing-pipeline hashes and recorded after any suspension.
- Substantive automatic release requires a current immutable Delegation policy
  approved by the Professional owner (individual lawyer or firm). Effective
  authority is the strict intersection of the platform category and that owner
  policy: the owner policy can only narrow and can never widen.
- Missing, invalid, expired, or overbroad Professional-owner policy blocks
  every substantive finding with stable failed-check names
  (`owner_policy_missing`, `owner_policy_invalid`, `owner_policy_expired`,
  `owner_policy_broader_than_category`) and returns `route_to_review`.
- Policy-free non-substantive Service-information-only outputs are explicitly
  NOT handled here; they belong to `professional-agent-runtime`'s independent
  content-boundary validator and can never carry a legal-research finding.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.legal.assessment import Assessment
from app.models.advisory import (
    ACTIVE,
    ADMIT_AUTOMATIC,
    NOT_ADMITTED,
    REVIEW_REQUIRED,
    AdviceAdmissionDecision,
    AdvisoryCategoryTransitionReceipt,
    AdvisoryCategoryVersion,
)
from app.models.research import EvidenceSnapshot, LegalAssessmentRevision
from app.research import admission
from app.research.admission import (
    CURRENT_GENERATOR_VERSION,
    CURRENT_PROMPT_VERSION,
    CURRENT_VALIDATOR_VERSION,
    Authority,
    authority_of,
    narrower,
)
from app.services.content_boundary import BoundaryResult, hash_output, hash_request
from app.services.durable_step import hash_payload
from app.services.release_gate import (
    CHECK_CATEGORY_ACTIVE,
    CHECK_CATEGORY_ADMISSION,
    CHECK_CATEGORY_HASH,
    CHECK_OWNER_POLICY_BROADER_THAN_CATEGORY,
    CHECK_OWNER_POLICY_EXPIRED,
    CHECK_OWNER_POLICY_INVALID,
    CHECK_OWNER_POLICY_MISSING,
    CHECK_PIPELINE_VERSION,
    CHECK_VALIDATOR_HASH,
)


@dataclass(frozen=True)
class OwnerPolicyBinding:
    """Immutable Delegation-policy binding approved by the Professional owner."""

    policy_id: str
    policy_revision: int
    policy_hash: str
    owner_kind: Literal["individual", "firm"]
    jurisdictions: frozenset[str]
    topic_families: frozenset[str]
    claim_kinds: frozenset[str]
    recommendation_types: frozenset[str]
    prohibited_outputs: frozenset[str] = frozenset()
    review_triggers: frozenset[str] = frozenset()
    valid: bool = True
    expires_at: datetime | None = None


@dataclass(frozen=True)
class ProfessionalAdmissionResult:
    """Bound result consumed by `release_gate.evaluate` and persisted in AuthorityProof."""

    admitted: bool
    decision: Literal["admit_automatic", "route_to_review"]
    failed_checks: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()
    category_id: str | None = None
    category_key: str | None = None
    category_version: int | None = None
    category_hash: str | None = None
    transition_receipt_id: str | None = None
    transition_receipt_hash: str | None = None
    admission_decision_id: str | None = None
    owner_policy_id: str | None = None
    owner_policy_revision: int | None = None
    owner_policy_hash: str | None = None
    effective_scope_hash: str | None = None
    effective_authority: dict[str, Any] | None = None
    request_hash: str = ""
    output_hash: str = ""
    validator_version: str = CURRENT_VALIDATOR_VERSION
    pipeline_version: str = ""

    def authority_binding(self) -> dict[str, Any]:
        return {
            "admitted": self.admitted,
            "decision": self.decision,
            "failed_checks": list(self.failed_checks),
            "category_id": self.category_id,
            "category_key": self.category_key,
            "category_version": self.category_version,
            "category_hash": self.category_hash,
            "transition_receipt_id": self.transition_receipt_id,
            "transition_receipt_hash": self.transition_receipt_hash,
            "admission_decision_id": self.admission_decision_id,
            "owner_policy_id": self.owner_policy_id,
            "owner_policy_revision": self.owner_policy_revision,
            "owner_policy_hash": self.owner_policy_hash,
            "effective_scope_hash": self.effective_scope_hash,
            "request_hash": self.request_hash,
            "output_hash": self.output_hash,
            "validator_version": self.validator_version,
            "pipeline_version": self.pipeline_version,
        }


def _lower_set(values: frozenset[str]) -> frozenset[str]:
    return frozenset(v.strip().casefold() for v in values if v and v.strip())


def intersect_owner_policy(
    category_auth: Authority,
    owner_policy: OwnerPolicyBinding | None,
    *,
    now: datetime,
) -> tuple[Authority | None, list[str], list[str]]:
    """Compute effective authority as the strict intersection of category and owner policy.

    Returns (effective_authority_or_None, failed_checks, reasons).
    The owner policy can only narrow and can never add permission.
    """
    if owner_policy is None:
        return None, [CHECK_OWNER_POLICY_MISSING], ["professional_owner_policy_missing"]

    if (
        not owner_policy.valid
        or not owner_policy.policy_id.strip()
        or owner_policy.policy_revision <= 0
        or not owner_policy.policy_hash.strip()
        or owner_policy.owner_kind not in ("individual", "firm")
    ):
        return None, [CHECK_OWNER_POLICY_INVALID], ["professional_owner_policy_invalid"]

    if owner_policy.expires_at is not None and owner_policy.expires_at <= now:
        return None, [CHECK_OWNER_POLICY_EXPIRED], ["professional_owner_policy_expired"]

    cat_j = _lower_set(category_auth.jurisdictions)
    cat_t = _lower_set(category_auth.topic_families)
    cat_c = _lower_set(category_auth.claim_kinds)
    cat_r = _lower_set(category_auth.recommendation_types)

    own_j = _lower_set(owner_policy.jurisdictions)
    own_t = _lower_set(owner_policy.topic_families)
    own_c = _lower_set(owner_policy.claim_kinds)
    own_r = _lower_set(owner_policy.recommendation_types)

    if not own_j or not own_t or not own_c:
        return None, [CHECK_OWNER_POLICY_INVALID], ["owner_policy_scope_empty"]

    # Overbroad check: owner policy cannot claim any jurisdiction, topic, claim kind,
    # or recommendation type outside the active platform category.
    broader: list[str] = []
    if cat_j and not (own_j <= cat_j):
        broader.append("jurisdictions")
    if cat_t and not (own_t <= cat_t):
        broader.append("topic_families")
    if cat_c and not (own_c <= cat_c):
        broader.append("claim_kinds")
    if own_r and (not cat_r or not (own_r <= cat_r)):
        broader.append("recommendation_types")

    if broader:
        return (
            None,
            [CHECK_OWNER_POLICY_BROADER_THAN_CATEGORY],
            [f"owner_policy_broader_than_category:{','.join(broader)}"],
        )

    owner_auth = Authority(
        jurisdictions=own_j,
        topic_families=own_t,
        issue_families=category_auth.issue_families,
        party_roles=category_auth.party_roles,
        claim_kinds=own_c,
        recommendation_types=own_r,
        prohibited_outputs=owner_policy.prohibited_outputs,
        review_triggers=owner_policy.review_triggers,
        required_facts=category_auth.required_facts,
        required_source_classes=category_auth.required_source_classes,
        currentness_required=category_auth.currentness_required,
        applicability_required=category_auth.applicability_required,
        generator_version=category_auth.generator_version,
        validator_version=category_auth.validator_version,
        prompt_version=category_auth.prompt_version,
    )
    effective = narrower(category_auth, owner_auth)
    return effective, [], []


async def verify_category_transition_receipt(
    session: AsyncSession,
    category: AdvisoryCategoryVersion,
    *,
    now: datetime,
    expected_pipeline_hash: str | None = None,
) -> tuple[AdvisoryCategoryTransitionReceipt | None, list[str], list[str]]:
    """Verify the operational category transition receipt for exact deployed hashes (Task 7.1)."""
    if category.state != ACTIVE:
        return None, [CHECK_CATEGORY_ACTIVE], [f"category_state:{category.state}"]
    if category.expires_at is not None and category.expires_at <= now:
        return None, [CHECK_CATEGORY_ACTIVE], ["category_expired"]

    receipt = (await session.execute(
        select(AdvisoryCategoryTransitionReceipt)
        .where(
            AdvisoryCategoryTransitionReceipt.category_version_id == category.id,
            AdvisoryCategoryTransitionReceipt.resulting_state == ACTIVE,
        )
        .order_by(AdvisoryCategoryTransitionReceipt.created_at.desc())
        .limit(1)
    )).scalar_one_or_none()
    if receipt is None:
        return None, [CHECK_CATEGORY_ACTIVE], ["transition_receipt_missing"]

    if category.suspended_at is not None and receipt.created_at <= category.suspended_at:
        return None, [CHECK_CATEGORY_ACTIVE], ["transition_receipt_stale_after_suspension"]

    if receipt.category_hash != category.content_hash:
        return None, [CHECK_CATEGORY_HASH], ["transition_receipt_category_hash_mismatch"]

    if (category.evaluation_evidence_hash is None
            or receipt.evaluation_hash != category.evaluation_evidence_hash):
        return None, [CHECK_CATEGORY_HASH], ["transition_receipt_evaluation_hash_mismatch"]

    if (category.producing_pipeline_hash is None
            or receipt.producing_pipeline_hash != category.producing_pipeline_hash):
        return None, [CHECK_PIPELINE_VERSION], ["transition_receipt_pipeline_hash_mismatch"]

    if (expected_pipeline_hash is not None
            and receipt.producing_pipeline_hash != expected_pipeline_hash):
        return None, [CHECK_PIPELINE_VERSION], ["deployed_pipeline_hash_mismatch"]

    # Verify at least two distinct qualified approvers whose verified scopes cover
    # the category's jurisdictions.
    approvers = receipt.qualified_approvers or []
    cat_j = _lower_set(frozenset(category.scope.get("jurisdictions", [])))
    valid_approvers: set[str] = set()
    for entry in approvers:
        if not isinstance(entry, dict):
            continue
        uid = entry.get("user_id")
        vscope = entry.get("verified_scope") or {}
        app_j = _lower_set(frozenset(vscope.get("jurisdictions", [])))
        if uid and (not cat_j or cat_j <= app_j):
            valid_approvers.add(str(uid))
    if len(valid_approvers) < 2:
        return None, [CHECK_CATEGORY_ACTIVE], ["transition_receipt_approver_scope_insufficient"]

    return receipt, [], []


async def evaluate_professional_admission(
    session: AsyncSession,
    *,
    matter_id: str,
    category_key: str | None,
    assessment: Assessment | None,
    assessment_row: LegalAssessmentRevision | None,
    owner_policy: OwnerPolicyBinding | None,
    request_text: str,
    output_text: str,
    settings: Settings,
    request_type: str = "research_request",
    boundary: BoundaryResult | None = None,
    now: datetime | None = None,
    expected_generator_version: str = CURRENT_GENERATOR_VERSION,
    expected_validator_version: str = CURRENT_VALIDATOR_VERSION,
    expected_prompt_version: str = CURRENT_PROMPT_VERSION,
    expected_pipeline_hash: str | None = None,
    persist_decision: bool = True,
) -> ProfessionalAdmissionResult:
    """Evaluate substantive automatic admission for a professional reply (Tasks 7.1 & 7.2)."""
    now = now or datetime.now(UTC)
    req_hash = hash_request(request_type, request_text)
    out_hash = hash_output(output_text)
    failed: list[str] = []
    reasons: list[str] = []

    def _deny(
        *,
        cat: AdvisoryCategoryVersion | None = None,
        receipt: AdvisoryCategoryTransitionReceipt | None = None,
        eff_hash: str | None = None,
        eff_auth: dict[str, Any] | None = None,
        decision_id: str | None = None,
    ) -> ProfessionalAdmissionResult:
        return ProfessionalAdmissionResult(
            admitted=False,
            decision="route_to_review",
            failed_checks=tuple(dict.fromkeys(failed)),
            reasons=tuple(dict.fromkeys(reasons)),
            category_id=cat.id if cat else None,
            category_key=cat.category_key if cat else category_key,
            category_version=cat.version if cat else None,
            category_hash=cat.content_hash if cat else None,
            transition_receipt_id=receipt.id if receipt else None,
            transition_receipt_hash=receipt.receipt_hash if receipt else None,
            admission_decision_id=decision_id,
            owner_policy_id=owner_policy.policy_id if owner_policy else None,
            owner_policy_revision=owner_policy.policy_revision if owner_policy else None,
            owner_policy_hash=owner_policy.policy_hash if owner_policy else None,
            effective_scope_hash=eff_hash,
            effective_authority=eff_auth,
            request_hash=req_hash,
            output_hash=out_hash,
            validator_version=expected_validator_version,
            pipeline_version=expected_pipeline_hash or "",
        )

    # 1. Kill switch check (flag grants nothing; OFF always blocks).
    if not settings.autonomous_release_enabled:
        failed.append("autonomous_release_disabled")
        reasons.append("autonomous_release_disabled")

    # 2. Boundary validator check (if supplied, must not be drifted/unknown).
    if boundary is not None:
        if boundary.request_hash != req_hash or boundary.output_hash != out_hash:
            failed.append(CHECK_VALIDATOR_HASH)
            reasons.append("boundary_hash_mismatch")

    # 3. Active category + operational transition receipt (Task 7.1).
    category: AdvisoryCategoryVersion | None = None
    if category_key and category_key.strip():
        category = (await session.execute(
            select(AdvisoryCategoryVersion)
            .where(
                AdvisoryCategoryVersion.category_key == category_key.strip(),
                AdvisoryCategoryVersion.state == ACTIVE,
            )
            .order_by(AdvisoryCategoryVersion.version.desc())
            .limit(1)
        )).scalar_one_or_none()
    if category is None:
        failed.append(CHECK_CATEGORY_ACTIVE)
        reasons.append("active_category_missing")
        return _deny()

    receipt, r_failed, r_reasons = await verify_category_transition_receipt(
        session, category, now=now, expected_pipeline_hash=expected_pipeline_hash,
    )
    failed.extend(r_failed)
    reasons.extend(r_reasons)

    # 4. Pipeline/validator/generator/prompt version match (Req 20.10, 5.8).
    if category.validator_version and category.validator_version != expected_validator_version:
        failed.append(CHECK_VALIDATOR_HASH)
        reasons.append("validator_version_mismatch")
    if category.generator_version and category.generator_version != expected_generator_version:
        failed.append(CHECK_PIPELINE_VERSION)
        reasons.append("generator_version_mismatch")
    if category.prompt_version and category.prompt_version != expected_prompt_version:
        failed.append(CHECK_PIPELINE_VERSION)
        reasons.append("prompt_version_mismatch")

    # 5. Professional-owner policy narrowing (Task 7.2).
    cat_auth = authority_of(category)
    effective, p_failed, p_reasons = intersect_owner_policy(cat_auth, owner_policy, now=now)
    failed.extend(p_failed)
    reasons.extend(p_reasons)
    eff_dict = effective.to_json() if effective is not None else None
    eff_hash = hash_payload(eff_dict) if eff_dict is not None else None

    # 6. Require valid legal-assessment-2 result and active cited snapshots.
    if assessment is None or assessment_row is None:
        failed.append(CHECK_CATEGORY_ADMISSION)
        reasons.append("assessment_missing")
    else:
        if assessment.schema_version != CURRENT_VALIDATOR_VERSION:
            failed.append(CHECK_VALIDATOR_HASH)
            reasons.append("assessment_schema_mismatch")
        if assessment_row.outcome not in ("answer", "answer_partial"):
            failed.append(CHECK_CATEGORY_ADMISSION)
            reasons.append(f"assessment_outcome:{assessment_row.outcome}")
        if assessment_row.content_hash != assessment.content_hash():
            failed.append(CHECK_CATEGORY_HASH)
            reasons.append("assessment_content_hash_mismatch")

        # Recheck cited EvidenceSnapshot units are still active (not withdrawn/stale).
        cited_anchors = {
            c.anchor_id for f in assessment.findings for c in f.legal_refs if c.anchor_id
        }
        if cited_anchors:
            snaps = (await session.execute(
                select(EvidenceSnapshot).where(
                    EvidenceSnapshot.plan_id == assessment_row.plan_id,
                    EvidenceSnapshot.anchor_id.in_(cited_anchors),
                )
            )).scalars().all()
            snap_by_anchor = {s.anchor_id: s for s in snaps}
            for anchor in sorted(cited_anchors):
                snap = snap_by_anchor.get(anchor)
                if snap is None or snap.state != "active":
                    failed.append(CHECK_CATEGORY_ADMISSION)
                    reasons.append(f"cited_unit_not_active:{anchor}")

        # Check all findings fit within effective narrowed owner authority.
        if effective is not None:
            for finding in assessment.findings:
                if finding.claim_kind not in effective.claim_kinds:
                    failed.append(CHECK_CATEGORY_ADMISSION)
                    reasons.append(f"claim_kind_outside_effective_scope:{finding.claim_kind}")
            prohibited_hits = [
                p for p in effective.prohibited_outputs
                if p and p.casefold() in output_text.casefold()
            ]
            if prohibited_hits:
                failed.append(CHECK_CATEGORY_ADMISSION)
                reasons.append("prohibited_output_in_effective_scope")
            trigger_hits = [
                t for t in effective.review_triggers
                if t and (
                    t.casefold() in request_text.casefold()
                    or t.casefold() in output_text.casefold()
                )
            ]
            if trigger_hits:
                failed.append(CHECK_CATEGORY_ADMISSION)
                reasons.append("review_trigger_hit")

    admitted = not failed and effective is not None and receipt is not None
    decision_str = ADMIT_AUTOMATIC if admitted else (
        REVIEW_REQUIRED if assessment is not None else NOT_ADMITTED
    )

    decision_id: str | None = None
    if persist_decision and assessment_row is not None:
        dec = AdviceAdmissionDecision(
            owner_user_id=assessment_row.owner_user_id,
            plan_id=assessment_row.plan_id,
            matter_id=matter_id,
            run_number=assessment_row.run_number,
            kind="evaluate",
            category_version_id=category.id,
            category_key=category.category_key,
            category_version=category.version,
            category_hash=category.content_hash,
            decision=decision_str,
            autonomous_release_enabled=bool(settings.autonomous_release_enabled),
            predicates=[{"id": f, "result": "false"} for f in failed],
            per_issue={},
            boundary={
                "assessment_revision_id": assessment_row.id,
                "rule_id": admission.RULE_ID,
                "request_hash": req_hash,
                "output_hash": out_hash,
                "owner_policy_id": owner_policy.policy_id if owner_policy else None,
                "owner_policy_revision": owner_policy.policy_revision if owner_policy else None,
                "owner_policy_hash": owner_policy.policy_hash if owner_policy else None,
                "effective_scope_hash": eff_hash,
                "transition_receipt_id": receipt.id if receipt else None,
                "transition_receipt_hash": receipt.receipt_hash if receipt else None,
                "pipeline_hash": category.producing_pipeline_hash,
            },
            bound_authority=cat_auth.to_json(),
            effective_authority=eff_dict or {},
            generator_version=expected_generator_version,
            validator_version=expected_validator_version,
            prompt_version=expected_prompt_version,
            input_hash=req_hash,
            output_hash=out_hash,
        )
        session.add(dec)
        await session.flush()
        decision_id = dec.id

    if not admitted:
        return _deny(
            cat=category,
            receipt=receipt,
            eff_hash=eff_hash,
            eff_auth=eff_dict,
            decision_id=decision_id,
        )

    assert receipt is not None and owner_policy is not None and eff_hash is not None
    return ProfessionalAdmissionResult(
        admitted=True,
        decision="admit_automatic",
        failed_checks=(),
        reasons=(),
        category_id=category.id,
        category_key=category.category_key,
        category_version=category.version,
        category_hash=category.content_hash,
        transition_receipt_id=receipt.id,
        transition_receipt_hash=receipt.receipt_hash,
        admission_decision_id=decision_id,
        owner_policy_id=owner_policy.policy_id,
        owner_policy_revision=owner_policy.policy_revision,
        owner_policy_hash=owner_policy.policy_hash,
        effective_scope_hash=eff_hash,
        effective_authority=eff_dict,
        request_hash=req_hash,
        output_hash=out_hash,
        validator_version=expected_validator_version,
        pipeline_version=category.producing_pipeline_hash or "",
    )
