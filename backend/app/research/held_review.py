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

from pydantic import ValidationError
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.held_review import HeldAssessmentReviewRequest
from app.models.professional import LawyerProfile, Verification
from app.models.research import EvidenceSnapshot, LegalAssessmentRevision, ResearchPlan
from app.research.assessing import cited_anchor_ids, load_assessment
from app.services import screening
from app.services.authority import PERM_REVIEW, agents_user_can_act_for
from app.services.durable_step import hash_payload


class HeldReviewError(RuntimeError):
    """Held assessment review cannot be created, assigned, or approved."""


class HeldReviewAuthorityError(HeldReviewError):
    """Held assessment review does not exist or reviewer lacks authority."""


class HeldReviewStateError(HeldReviewError):
    """Held assessment review state, scope, or content binding prevents this action."""


class HeldReviewInvalidatedError(HeldReviewError):
    """Recheck detected withdrawn/changed evidence, assessment, reading, or expiry."""


@dataclass(frozen=True)
class HeldReviewRecheckResult:
    valid: bool
    reasons: tuple[str, ...] = ()
    evidence_hash: str = ""
    reading_hash: str = ""
    assessment_hash: str = ""


@dataclass(frozen=True)
class HeldReviewSweepReport:
    examined: int = 0
    valid: int = 0
    invalidated: int = 0
    expired: int = 0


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


def build_exact_reply_text(
    assessment_row: LegalAssessmentRevision,
    *,
    fallback_message: str = "",
) -> str:
    """Build deterministic exact client-bound reply text from a held assessment."""
    parts: list[str] = []
    try:
        stored = load_assessment(assessment_row.payload)
    except (ValidationError, ValueError, TypeError):
        stored = None
    if stored is not None:
        summary_text = stored.summary.text.strip()
        if stored.summary.status == "supported" and summary_text:
            parts.append(summary_text)
        for finding in stored.findings:
            stmt = finding.statement.strip()
            if stmt and stmt not in parts:
                parts.append(stmt)
            if finding.recommendation and finding.recommendation.strip():
                parts.append(f"Recommendation: {finding.recommendation.strip()}")
        if not parts and summary_text:
            parts.append(summary_text)
    if parts:
        return "\n\n".join(parts)
    if fallback_message.strip():
        return fallback_message.strip()
    return "Held legal assessment awaiting lawyer review."


async def _profile_covers_scope(
    session: AsyncSession,
    profile: LawyerProfile,
    required_scope: dict[str, Any],
) -> bool:
    if profile.publication_state == "suspended":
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


async def _has_verified_lawyer_profile(session: AsyncSession, user_id: str) -> bool:
    profiles = (await session.execute(
        select(LawyerProfile).where(
            LawyerProfile.owner_user_id == user_id,
            LawyerProfile.publication_state != "suspended",
        )
    )).scalars().all()
    for profile in profiles:
        verified = (await session.execute(
            select(Verification.id).where(
                Verification.profile_id == profile.id,
                Verification.state == "verified",
            ).limit(1)
        )).scalar_one_or_none()
        if verified is not None:
            return True
    return False


async def _reviewer_qualified_for_scope(
    session: AsyncSession,
    reviewer_user_id: str,
    required_scope: dict[str, Any],
    *,
    recipient_agent_id: str | None = None,
) -> bool:
    """Verify reviewer holds an active verified non-suspended profile covering required scope."""
    profiles = (await session.execute(
        select(LawyerProfile).where(
            LawyerProfile.owner_user_id == reviewer_user_id,
            LawyerProfile.publication_state != "suspended",
        )
    )).scalars().all()
    for profile in profiles:
        if await _profile_covers_scope(session, profile, required_scope):
            return True
    if recipient_agent_id is not None:
        allowed_agents = set(await agents_user_can_act_for(session, reviewer_user_id, PERM_REVIEW))
        if recipient_agent_id in allowed_agents:
            firm_profile = (await session.execute(
                select(LawyerProfile).where(
                    LawyerProfile.agent_id == recipient_agent_id,
                    LawyerProfile.publication_state != "suspended",
                ).limit(1)
            )).scalar_one_or_none()
            if firm_profile is not None:
                return await _profile_covers_scope(session, firm_profile, required_scope)
    return False


async def _reviewer_can_access(
    session: AsyncSession,
    reviewer_user_id: str,
    review_req: HeldAssessmentReviewRequest,
    *,
    allowed_agents: set[str] | None = None,
) -> bool:
    """Enforce strict reviewer/firm isolation for held assessment reviews."""
    agents = (
        allowed_agents
        if allowed_agents is not None
        else set(await agents_user_can_act_for(session, reviewer_user_id, PERM_REVIEW))
    )
    if review_req.assigned_reviewer_user_id is not None:
        if review_req.assigned_reviewer_user_id != reviewer_user_id:
            return False
        if review_req.recipient_agent_id is not None:
            return review_req.recipient_agent_id in agents
        return True
    if review_req.recipient_agent_id is not None:
        return review_req.recipient_agent_id in agents
    # Unassigned, non-agent-bound held review (e.g. direct research run): never
    # exposed cross-firm or to non-professional clients.
    return (
        review_req.owner_user_id == reviewer_user_id
        and await _has_verified_lawyer_profile(session, reviewer_user_id)
    )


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
    commit: bool = True,
    idempotent: bool = False,
) -> HeldAssessmentReviewRequest:
    """Emit a bound HeldAssessmentReviewRequest when outcome is ``lawyer_review`` (Task 7.4)."""
    if assessment_row.outcome != "lawyer_review":
        raise HeldReviewError(
            "held assessment review requires outcome 'lawyer_review', "
            f"got '{assessment_row.outcome}'"
        )
    if not exact_reply_text.strip():
        raise HeldReviewError("exact_reply_text cannot be empty")

    if idempotent:
        existing = (await session.execute(
            select(HeldAssessmentReviewRequest)
            .where(HeldAssessmentReviewRequest.assessment_revision_id == assessment_row.id)
            .order_by(HeldAssessmentReviewRequest.created_at.desc())
            .limit(1)
        )).scalar_one_or_none()
        if existing is not None:
            return existing
    else:
        existing_pending = (await session.execute(
            select(HeldAssessmentReviewRequest)
            .where(
                HeldAssessmentReviewRequest.assessment_revision_id == assessment_row.id,
                HeldAssessmentReviewRequest.state == "pending",
                HeldAssessmentReviewRequest.exact_reply_hash == hash_payload(exact_reply_text),
                HeldAssessmentReviewRequest.recipient_agent_id == recipient_agent_id,
                HeldAssessmentReviewRequest.assigned_reviewer_user_id == assigned_reviewer_user_id,
            )
            .order_by(HeldAssessmentReviewRequest.created_at.desc())
            .limit(1)
        )).scalar_one_or_none()
        if existing_pending is not None:
            return existing_pending

    if assigned_reviewer_user_id is not None:
        if not await _reviewer_qualified_for_scope(
            session,
            assigned_reviewer_user_id,
            required_reviewer_scope,
            recipient_agent_id=recipient_agent_id,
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
    if commit:
        await session.commit()
    else:
        await session.flush()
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


async def _citations_with_live_state(
    session: AsyncSession,
    row: LegalAssessmentRevision,
) -> list[dict[str, Any]]:
    """Extract cited legal references alongside each snapshot's live state."""
    try:
        stored = load_assessment(row.payload)
    except (ValidationError, ValueError, TypeError):
        return []
    anchors = set(cited_anchor_ids(stored))
    snaps_by_anchor: dict[str, EvidenceSnapshot] = {}
    if anchors:
        snaps = (await session.execute(
            select(EvidenceSnapshot)
            .where(
                EvidenceSnapshot.plan_id == row.plan_id,
                EvidenceSnapshot.anchor_id.in_(anchors),
            )
            .order_by(EvidenceSnapshot.anchor_id, EvidenceSnapshot.id)
        )).scalars().all()
        snaps_by_anchor = {s.anchor_id: s for s in snaps}
    citations: list[dict[str, Any]] = []
    for finding in stored.findings:
        for ref in finding.legal_refs:
            anchor = getattr(ref, "anchor_id", None)
            snap = snaps_by_anchor.get(anchor) if isinstance(anchor, str) else None
            citations.append({
                "finding_id": finding.id,
                "provider": ref.provider,
                "anchor_id": anchor,
                "source_id": getattr(ref, "source_id", None),
                "version_id": getattr(ref, "version_id", None),
                "quote": getattr(ref, "quote", None),
                "currentness": getattr(ref, "currentness", None),
                "binds": getattr(ref, "binds", None),
                "snapshot_state": snap.state if snap is not None else "missing",
                "snapshot_content_hash": snap.content_hash if snap is not None else None,
            })
    return citations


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
        "assessment_revision": row.revision,
        "assessment_hash": review_req.assessment_hash,
        "exact_reply_text": review_req.exact_reply_text,
        "exact_reply_hash": review_req.exact_reply_hash,
        "required_reviewer_scope": review_req.required_reviewer_scope,
        "recheck_token": review_req.recheck_token,
        "deadline_at": review_req.deadline_at.isoformat() if review_req.deadline_at else None,
        "held_assessment": row.payload,
        "validation": row.validation,
    }


async def list_held_assessment_reviews(
    session: AsyncSession,
    *,
    reviewer_user_id: str,
    state: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """List held assessment reviews visible to an authorized reviewer without cross-firm leaks."""
    allowed_agents = set(await agents_user_can_act_for(session, reviewer_user_id, PERM_REVIEW))
    has_profile = await _has_verified_lawyer_profile(session, reviewer_user_id)

    predicates: list[Any] = [
        HeldAssessmentReviewRequest.assigned_reviewer_user_id == reviewer_user_id,
    ]
    if allowed_agents:
        predicates.append(
            and_(
                HeldAssessmentReviewRequest.assigned_reviewer_user_id.is_(None),
                HeldAssessmentReviewRequest.recipient_agent_id.in_(allowed_agents),
            )
        )
    if has_profile:
        predicates.append(
            and_(
                HeldAssessmentReviewRequest.assigned_reviewer_user_id.is_(None),
                HeldAssessmentReviewRequest.recipient_agent_id.is_(None),
                HeldAssessmentReviewRequest.owner_user_id == reviewer_user_id,
            )
        )

    bounded = max(1, min(limit, 200))
    stmt = (
        select(HeldAssessmentReviewRequest, LegalAssessmentRevision.revision)
        .join(
            LegalAssessmentRevision,
            LegalAssessmentRevision.id == HeldAssessmentReviewRequest.assessment_revision_id,
        )
        .where(or_(*predicates))
        .order_by(
            HeldAssessmentReviewRequest.created_at.desc(),
            HeldAssessmentReviewRequest.id.desc(),
        )
        .limit(bounded)
    )
    if state is not None:
        stmt = stmt.where(HeldAssessmentReviewRequest.state == state)

    rows = (await session.execute(stmt)).all()
    items: list[dict[str, Any]] = []
    for req, assessment_revision in rows:
        if not await _reviewer_can_access(
            session, reviewer_user_id, req, allowed_agents=allowed_agents,
        ):
            continue
        items.append({
            "review_id": req.id,
            "state": req.state,
            "matter_id": req.matter_id,
            "assessment_revision_id": req.assessment_revision_id,
            "assessment_revision": assessment_revision,
            "assessment_hash": req.assessment_hash,
            "exact_reply_hash": req.exact_reply_hash,
            "required_reviewer_scope": req.required_reviewer_scope,
            "recipient_agent_id": req.recipient_agent_id,
            "assigned_reviewer_user_id": req.assigned_reviewer_user_id,
            "recheck_token": req.recheck_token,
            "deadline_at": req.deadline_at.isoformat() if req.deadline_at else None,
            "decided_by_user_id": req.decided_by_user_id,
            "decided_at": req.decided_at.isoformat() if req.decided_at else None,
            "invalidation_reason": req.invalidation_reason,
            "created_at": req.created_at.isoformat(),
            # The reviewer may already read the exact reply (detail endpoint), so
            # its opening words label the row; approval still needs the full text.
            "reply_preview": _reply_preview(req.exact_reply_text),
        })
    return items


def _reply_preview(text: str | None, limit: int = 140) -> str:
    """First sentence of the exact reply, trimmed to ``limit`` characters."""
    clean = " ".join((text or "").split())
    if not clean:
        return ""
    end = min((i for i in (clean.find(". "), clean.find("? "), clean.find("! ")) if i >= 0),
              default=-1)
    first = clean[: end + 1] if 0 <= end < limit else clean
    if len(first) <= limit:
        return first
    cut = first[: limit - 1]
    # End on a whole word where there is one, so the preview never stops mid-word.
    return (cut.rsplit(" ", 1)[0] if " " in cut else cut).rstrip(" ,;:") + "…"


async def get_held_assessment_review_detail(
    session: AsyncSession,
    *,
    review_id: str,
    reviewer_user_id: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Fetch full held assessment detail, cited snapshot states, and read-only live validity."""
    review_req = await session.get(
        HeldAssessmentReviewRequest, review_id, populate_existing=True,
    )
    if review_req is None or not await _reviewer_can_access(session, reviewer_user_id, review_req):
        raise HeldReviewAuthorityError("held assessment review not found")

    row = await session.get(
        LegalAssessmentRevision, review_req.assessment_revision_id, populate_existing=True,
    )
    if row is None:
        raise HeldReviewError("assessment not found")

    live = await recheck_held_review(
        session, review_req, now=now, invalidate_on_failure=False,
    )
    citations = await _citations_with_live_state(session, row)
    entry = await build_reviewer_inbox_entry(session, review_req)
    entry.update({
        "recipient_agent_id": review_req.recipient_agent_id,
        "assigned_reviewer_user_id": review_req.assigned_reviewer_user_id,
        "decided_by_user_id": review_req.decided_by_user_id,
        "decided_at": review_req.decided_at.isoformat() if review_req.decided_at else None,
        "invalidation_reason": review_req.invalidation_reason,
        "created_at": review_req.created_at.isoformat(),
        "citations": citations,
        "live_recheck": {
            "valid": live.valid,
            "reasons": list(live.reasons),
            "evidence_hash": live.evidence_hash,
            "reading_hash": live.reading_hash,
            "assessment_hash": live.assessment_hash,
        },
    })
    return entry


async def recheck_held_assessment_review_for_reviewer(
    session: AsyncSession,
    *,
    review_id: str,
    reviewer_user_id: str,
    now: datetime | None = None,
) -> tuple[HeldAssessmentReviewRequest, HeldReviewRecheckResult]:
    """Recheck a held assessment review on behalf of an authorized reviewer."""
    review_req = (await session.execute(
        select(HeldAssessmentReviewRequest)
        .where(HeldAssessmentReviewRequest.id == review_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if review_req is None or not await _reviewer_can_access(session, reviewer_user_id, review_req):
        raise HeldReviewAuthorityError("held assessment review not found")
    result = await recheck_held_review(
        session, review_req, now=now, invalidate_on_failure=True,
    )
    return review_req, result


async def approve_held_assessment_review(
    session: AsyncSession,
    *,
    review_id: str,
    reviewer_user_id: str,
    expected_reply_text: str,
    expected_assessment_hash: str,
    expected_revision: int | None = None,
    now: datetime | None = None,
) -> HeldAssessmentReviewRequest:
    """Approve an exact held assessment reply after live recheck & Gate check (Task 18.2, RDA21).

    - Refuses unauthorized/cross-firm reviewers (HeldReviewAuthorityError).
    - Refuses unqualified reviewers or reviewers outside required scope.
    - Refuses edited reply text or revision/hash mismatch (exact binding required).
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
        raise HeldReviewAuthorityError("held assessment review not found")

    if not await _reviewer_can_access(session, reviewer_user_id, review_req):
        raise HeldReviewAuthorityError("reviewer is not authorized for this held assessment review")

    if review_req.state != "pending":
        if review_req.state in ("invalidated", "expired"):
            raise HeldReviewInvalidatedError(
                f"held assessment review is {review_req.state}"
            )
        raise HeldReviewStateError(f"held assessment review is already {review_req.state}")

    if not await _reviewer_qualified_for_scope(
        session,
        reviewer_user_id,
        review_req.required_reviewer_scope,
        recipient_agent_id=review_req.recipient_agent_id,
    ):
        raise HeldReviewStateError("reviewer does not satisfy required professional scope")

    # Exact content binding: edited text or mismatched assessment hash/revision is refused.
    if hash_payload(expected_reply_text) != review_req.exact_reply_hash:
        raise HeldReviewStateError("edited reply text cannot be approved under this review")
    if expected_assessment_hash != review_req.assessment_hash:
        raise HeldReviewStateError("assessment hash mismatch")
    if expected_revision is not None:
        row = await session.get(
            LegalAssessmentRevision, review_req.assessment_revision_id, populate_existing=True,
        )
        if row is None or row.revision != expected_revision:
            raise HeldReviewStateError("assessment revision mismatch")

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
            raise HeldReviewStateError(
                "screening gate is closed; cannot release substantive reply"
            )

    # Approve without touching LegalAssessmentRevision findings, citations, or outcome.
    review_req.state = "approved"
    review_req.decided_by_user_id = reviewer_user_id
    review_req.decided_at = now
    await session.commit()
    return review_req


async def reject_held_assessment_review(
    session: AsyncSession,
    *,
    review_id: str,
    reviewer_user_id: str,
    reason: str,
    now: datetime | None = None,
) -> HeldAssessmentReviewRequest:
    """Reject a pending held assessment review and record the rejection reason."""
    now = now or datetime.now(UTC)
    clean_reason = reason.strip()
    if not clean_reason:
        raise HeldReviewStateError("rejection reason cannot be empty")
    review_req = (await session.execute(
        select(HeldAssessmentReviewRequest)
        .where(HeldAssessmentReviewRequest.id == review_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if review_req is None or not await _reviewer_can_access(session, reviewer_user_id, review_req):
        raise HeldReviewAuthorityError("held assessment review not found")
    if review_req.state != "pending":
        raise HeldReviewStateError(f"held assessment review is already {review_req.state}")
    review_req.state = "rejected"
    review_req.decided_by_user_id = reviewer_user_id
    review_req.decided_at = now
    review_req.invalidation_reason = clean_reason[:128]
    await session.commit()
    return review_req


async def recheck_pending_held_reviews(
    session: AsyncSession,
    *,
    now: datetime | None = None,
    limit: int = 50,
) -> HeldReviewSweepReport:
    """Bounded sweep over pending HeldAssessmentReviewRequest rows.

    Rechecks cited snapshots, assessment currency/hash, reading hash, and
    deadlines, automatically invalidating or expiring any stale review.
    """
    now = now or datetime.now(UTC)
    bounded = max(1, min(limit, 500))
    ids = list((await session.execute(
        select(HeldAssessmentReviewRequest.id)
        .where(HeldAssessmentReviewRequest.state == "pending")
        .order_by(HeldAssessmentReviewRequest.created_at, HeldAssessmentReviewRequest.id)
        .limit(bounded)
    )).scalars())
    await session.commit()
    examined = valid = invalidated = expired = 0
    for review_id in ids:
        row = (await session.execute(
            select(HeldAssessmentReviewRequest)
            .where(
                HeldAssessmentReviewRequest.id == review_id,
                HeldAssessmentReviewRequest.state == "pending",
            )
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )).scalar_one_or_none()
        if row is None:
            await session.rollback()
            continue
        examined += 1
        result = await recheck_held_review(
            session, row, now=now, invalidate_on_failure=True,
        )
        if result.valid:
            valid += 1
            await session.commit()
        elif row.state == "expired":
            expired += 1
        else:
            invalidated += 1
    return HeldReviewSweepReport(
        examined=examined,
        valid=valid,
        invalidated=invalidated,
        expired=expired,
    )
