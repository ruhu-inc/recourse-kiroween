"""Held legal assessment reviewer handoff and pre-dispatch recheck (Tasks 7.3, 7.4, 18 / RDA21).

When a legal research run ends with outcome ``lawyer_review``:
1. The full held assessment stays private; only a reduced client view is exposed.
2. ``emit_held_assessment_review`` creates a bound ``HeldAssessmentReviewRequest``
   carrying the assessment revision id & hash, release decision hash, matter &
   recipient context, evidence and reading hashes, admission decision id,
   required reviewer scope, exact reply text & hash, and recheck token.
3. ``recheck_held_review`` runs before creation, when a review wait ends, and
   immediately before dispatch: any withdrawn/stale/mismatched evidence snapshot,
   superseded/changed assessment hash, reading version change, or passed
   deadline invalidates the review and prevents release.
4. ``approve_held_assessment_review`` verifies reviewer qualification & scope,
   refuses edited text (exact reply hash required), runs live recheck and
   screening Gate validation, and never manufactures or modifies source support.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.held_review import HeldAssessmentReviewRequest
from app.models.professional import LawyerProfile, Verification
from app.models.research import EvidenceSnapshot, LegalAssessmentRevision, ResearchPlan
from app.research.assessing import cited_anchor_ids, load_assessment
from app.services import screening
from app.services.durable_step import hash_payload


class HeldReviewError(RuntimeError):
    """Held assessment review cannot be created, assigned, or approved."""


class HeldReviewInvalidatedError(HeldReviewError):
    """Recheck detected withdrawn/changed evidence, assessment, reading, or expiry."""


@dataclass(frozen=True)
class HeldReviewRecheckResult:
    valid: bool
    reasons: tuple[str, ...] = ()
    evidence_hash: str = ""
    reading_hash: str = ""
    assessment_hash: str = ""


async def compute_evidence_hash(
    session: AsyncSession, plan_id: str, cited_anchors: set[str],
) -> tuple[str, list[str]]:
    """Compute canonical hash over cited snapshots and return any non-active anchor ids."""
    if not cited_anchors:
        return hash_payload([]), []
    snaps = (await session.execute(
        select(EvidenceSnapshot)
        .where(
            EvidenceSnapshot.plan_id == plan_id,
            EvidenceSnapshot.anchor_id.in_(cited_anchors),
        )
        .order_by(EvidenceSnapshot.anchor_id, EvidenceSnapshot.id)
    )).scalars().all()
    by_anchor = {s.anchor_id: s for s in snaps}
    records: list[dict[str, Any]] = []
    bad: list[str] = []
    for anchor in sorted(cited_anchors):
        s = by_anchor.get(anchor)
        if s is None or s.state != "active":
            bad.append(anchor)
            records.append({"anchor_id": anchor, "state": s.state if s else "missing"})
        else:
            records.append({
                "anchor_id": s.anchor_id,
                "id": s.id,
                "state": s.state,
                "content_hash": s.content_hash,
                "version_id": s.version_id,
            })
    return hash_payload(records), bad


def _reading_hash(plan: ResearchPlan) -> str:
    return hash_payload(sorted(str(x) for x in (plan.reading_version_ids or [])))


def _recheck_token(
    *,
    assessment_hash: str,
    release_decision_hash: str,
    evidence_hash: str,
    reading_hash: str,
    exact_reply_hash: str,
) -> str:
    return hash_payload({
        "assessment_hash": assessment_hash,
        "release_decision_hash": release_decision_hash,
        "evidence_hash": evidence_hash,
        "reading_hash": reading_hash,
        "exact_reply_hash": exact_reply_hash,
    })


def build_reduced_client_view(assessment_row: LegalAssessmentRevision) -> dict[str, Any]:
    """Reduced client view for a held assessment; keeps full draft/findings private."""
    return {
        "status": "held_for_lawyer_review",
        "assessment_revision_id": assessment_row.id,
        "message": (
            "Your legal assessment is held for review by a qualified lawyer before "
            "any substantive guidance is released."
        ),
    }


async def _reviewer_qualified_for_scope(
    session: AsyncSession,
    reviewer_user_id: str,
    required_scope: dict[str, Any],
) -> bool:
    """Verify reviewer holds an active verified non-suspended profile covering required scope."""
    profile = (await session.execute(
        select(LawyerProfile).where(
            LawyerProfile.owner_user_id == reviewer_user_id,
            LawyerProfile.publication_state != "suspended",
        ).limit(1)
    )).scalar_one_or_none()
    if profile is None:
        return False
    verified = (await session.execute(
        select(Verification.id).where(
            Verification.profile_id == profile.id,
            Verification.state == "verified",
        ).limit(1)
    )).scalar_one_or_none()
    if verified is None:
        return False
    req_j = {j.strip().casefold() for j in required_scope.get("jurisdictions", []) if j}
    prof_j = {j.strip().casefold() for j in (profile.jurisdictions or "").split(",") if j.strip()}
    if req_j and not (req_j <= prof_j):
        return False
    req_p = {p.strip().casefold() for p in required_scope.get("practice_areas", []) if p}
    prof_p = {p.strip().casefold() for p in (profile.practice_areas or "").split(",") if p.strip()}
    if req_p and not (req_p <= prof_p):
        return False
    return True


async def emit_held_assessment_review(
    session: AsyncSession,
    *,
    assessment_row: LegalAssessmentRevision,
    exact_reply_text: str,
    required_reviewer_scope: dict[str, Any],
    recipient_agent_id: str | None = None,
    assigned_reviewer_user_id: str | None = None,
    deadline_at: datetime | None = None,
    now: datetime | None = None,
) -> HeldAssessmentReviewRequest:
    """Emit a bound HeldAssessmentReviewRequest when outcome is ``lawyer_review`` (Task 7.4)."""
    if assessment_row.outcome != "lawyer_review":
        raise HeldReviewError(
            "held assessment review requires outcome 'lawyer_review', "
            f"got '{assessment_row.outcome}'"
        )
    if not exact_reply_text.strip():
        raise HeldReviewError("exact_reply_text cannot be empty")
    if assigned_reviewer_user_id is not None:
        if not await _reviewer_qualified_for_scope(
            session, assigned_reviewer_user_id, required_reviewer_scope,
        ):
            raise HeldReviewError("assigned reviewer does not satisfy required reviewer scope")

    plan = await session.get(ResearchPlan, assessment_row.plan_id, populate_existing=True)
    if plan is None:
        raise HeldReviewError("research plan not found for held assessment")

    stored = load_assessment(assessment_row.payload)
    cited = set(cited_anchor_ids(stored))
    ev_hash, bad_units = await compute_evidence_hash(session, plan.id, cited)
    if bad_units:
        raise HeldReviewInvalidatedError(
            f"cannot open held review with non-active cited units: {bad_units}"
        )

    rd_hash = _reading_hash(plan)
    release_dec = (assessment_row.validation or {}).get("release_decision") or {}
    rel_dec_hash = hash_payload(release_dec)
    admission_id = release_dec.get("admission_decision_id")
    reply_hash = hash_payload(exact_reply_text)
    token = _recheck_token(
        assessment_hash=assessment_row.content_hash,
        release_decision_hash=rel_dec_hash,
        evidence_hash=ev_hash,
        reading_hash=rd_hash,
        exact_reply_hash=reply_hash,
    )

    req = HeldAssessmentReviewRequest(
        assessment_revision_id=assessment_row.id,
        assessment_hash=assessment_row.content_hash,
        release_decision_hash=rel_dec_hash,
        matter_id=assessment_row.matter_id,
        owner_user_id=plan.owner_user_id,
        recipient_agent_id=recipient_agent_id,
        evidence_hash=ev_hash,
        reading_hash=rd_hash,
        admission_decision_id=str(admission_id) if admission_id else None,
        required_reviewer_scope=dict(required_reviewer_scope),
        recheck_token=token,
        client_reduced_view=build_reduced_client_view(assessment_row),
        exact_reply_text=exact_reply_text,
        exact_reply_hash=reply_hash,
        assigned_reviewer_user_id=assigned_reviewer_user_id,
        state="pending",
        deadline_at=deadline_at,
    )
    session.add(req)
    await session.commit()
    return req


async def recheck_held_review(
    session: AsyncSession,
    review_req: HeldAssessmentReviewRequest,
    *,
    now: datetime | None = None,
    invalidate_on_failure: bool = True,
) -> HeldReviewRecheckResult:
    """Recheck a held review after a wait and immediately before dispatch (Task 7.3).

    Any withdrawn/stale/mismatched cited unit, superseded or changed assessment
    hash, changed reading hash, or passed deadline invalidates the review.
    """
    now = now or datetime.now(UTC)
    reasons: list[str] = []

    if review_req.state != "pending":
        return HeldReviewRecheckResult(False, (f"review_state:{review_req.state}",))

    if review_req.deadline_at is not None and review_req.deadline_at <= now:
        reasons.append("review_deadline_passed")

    row = await session.get(
        LegalAssessmentRevision, review_req.assessment_revision_id, populate_existing=True,
    )
    if row is None:
        reasons.append("assessment_missing")
        ev_hash = ""
        rd_hash = ""
        cur_hash = ""
    else:
        cur_hash = row.content_hash
        if row.state != "current":
            reasons.append("assessment_stale")
        if row.content_hash != review_req.assessment_hash:
            reasons.append("assessment_hash_changed")
        if row.outcome != "lawyer_review":
            reasons.append(f"assessment_outcome_changed:{row.outcome}")

        # Check whether a newer revision superseded this assessment for the same plan.
        newer = (await session.execute(
            select(LegalAssessmentRevision.id).where(
                LegalAssessmentRevision.plan_id == row.plan_id,
                LegalAssessmentRevision.created_at > row.created_at,
            ).limit(1)
        )).scalar_one_or_none()
        if newer is not None:
            reasons.append("assessment_superseded")

        plan = await session.get(ResearchPlan, row.plan_id, populate_existing=True)
        rd_hash = _reading_hash(plan) if plan is not None else ""
        if rd_hash != review_req.reading_hash:
            reasons.append("reading_hash_changed")

        stored = load_assessment(row.payload)
        cited = set(cited_anchor_ids(stored))
        ev_hash, bad_units = await compute_evidence_hash(session, row.plan_id, cited)
        if bad_units:
            reasons.append(f"cited_units_not_active:{','.join(bad_units)}")
        if ev_hash != review_req.evidence_hash:
            reasons.append("evidence_hash_changed")

    if reasons:
        if invalidate_on_failure:
            review_req.state = "expired" if reasons == ["review_deadline_passed"] else "invalidated"
            review_req.invalidation_reason = ";".join(reasons)[:128]
            await session.commit()
        return HeldReviewRecheckResult(
            False, tuple(reasons), evidence_hash=ev_hash,
            reading_hash=rd_hash, assessment_hash=cur_hash,
        )

    return HeldReviewRecheckResult(
        True, (), evidence_hash=ev_hash, reading_hash=rd_hash, assessment_hash=cur_hash,
    )


async def build_reviewer_inbox_entry(
    session: AsyncSession,
    review_req: HeldAssessmentReviewRequest,
) -> dict[str, Any]:
    """Build the reviewer inbox entry showing exact reply beside held assessment (Task 18.1)."""
    row = await session.get(
        LegalAssessmentRevision, review_req.assessment_revision_id, populate_existing=True,
    )
    if row is None:
        raise HeldReviewError("assessment not found")
    return {
        "review_id": review_req.id,
        "state": review_req.state,
        "matter_id": review_req.matter_id,
        "assessment_revision_id": review_req.assessment_revision_id,
        "assessment_hash": review_req.assessment_hash,
        "exact_reply_text": review_req.exact_reply_text,
        "exact_reply_hash": review_req.exact_reply_hash,
        "required_reviewer_scope": review_req.required_reviewer_scope,
        "recheck_token": review_req.recheck_token,
        "deadline_at": review_req.deadline_at.isoformat() if review_req.deadline_at else None,
        "held_assessment": row.payload,
        "validation": row.validation,
    }


async def approve_held_assessment_review(
    session: AsyncSession,
    *,
    review_id: str,
    reviewer_user_id: str,
    expected_reply_text: str,
    expected_assessment_hash: str,
    now: datetime | None = None,
) -> HeldAssessmentReviewRequest:
    """Approve an exact held assessment reply after live recheck & Gate check (Task 18.2, RDA21).

    - Refuses unqualified reviewers or reviewers outside required scope.
    - Refuses edited reply text (exact hash binding required).
    - Runs ``recheck_held_review`` immediately before approval; withdrawn or
      stale cited units refuse approval and invalidate the review.
    - Checks screening Gate when recipient_agent_id is bound.
    - Never manufactures or modifies source support or citations on the assessment.
    """
    now = now or datetime.now(UTC)
    review_req = (await session.execute(
        select(HeldAssessmentReviewRequest)
        .where(HeldAssessmentReviewRequest.id == review_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if review_req is None:
        raise HeldReviewError("held assessment review not found")

    if (review_req.assigned_reviewer_user_id is not None
            and review_req.assigned_reviewer_user_id != reviewer_user_id):
        raise HeldReviewError("reviewer is not assigned to this held assessment review")

    if not await _reviewer_qualified_for_scope(
        session, reviewer_user_id, review_req.required_reviewer_scope,
    ):
        raise HeldReviewError("reviewer does not satisfy required professional scope")

    # Exact content binding: edited text or mismatched assessment hash is refused.
    if hash_payload(expected_reply_text) != review_req.exact_reply_hash:
        raise HeldReviewError("edited reply text cannot be approved under this review")
    if expected_assessment_hash != review_req.assessment_hash:
        raise HeldReviewError("assessment hash mismatch")

    # Live recheck immediately before approval/dispatch (Task 7.3).
    recheck = await recheck_held_review(session, review_req, now=now, invalidate_on_failure=True)
    if not recheck.valid:
        raise HeldReviewInvalidatedError(
            f"held assessment review invalidated on recheck: {','.join(recheck.reasons)}"
        )

    # Screening Gate check when a recipient agent is bound.
    if review_req.recipient_agent_id is not None:
        if not await screening._screening_ok(
            session, review_req.matter_id, review_req.recipient_agent_id, now,
        ):
            raise HeldReviewError("screening gate is closed; cannot release substantive reply")

    # Approve without touching LegalAssessmentRevision findings, citations, or outcome.
    review_req.state = "approved"
    review_req.decided_by_user_id = reviewer_user_id
    review_req.decided_at = now
    await session.commit()
    return review_req
