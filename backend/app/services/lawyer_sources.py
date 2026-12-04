"""Lawyer-added legal sources service (legal-research Requirement 23; docs/11 s6; B21–B24).

Key invariants:
- Pasted laws, uploaded opinions, and URL references enter as `candidate` with no
  corpus ID and no verified-law status. They cannot be cited as legal authority.
- Submitted URLs are NEVER fetched automatically.
- Models may NEVER write a verification attestation (`attested_by_kind` must be
  `human_professional` and the caller must hold an active verified professional profile).
- Verification receipts are strictly separate from assessment approvals.
- Any assessment relying materially on a `lawyer_added` source requires exact
  professional review and never widens an autonomous category or claims Open Alvary
  change-feed coverage.
- Restricting, withdrawing, or expiring a lawyer-added source invalidates dependent
  current assessments and research plans in the same transaction.
- Matter isolation and quotation rights are strictly enforced; foreign/guessed IDs
  return not-found.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.legal.assessment.evidence import (
    Binds,
    Currentness,
    LegalEvidenceFact,
    RightsFacts,
)
from app.legal.assessment.hashing import canonical_hash
from app.models.inquiry import Inquiry
from app.models.lawyer_sources import (
    BINDS_STATES,
    CURRENTNESS_STATES,
    SOURCE_KINDS,
    LawyerAddedSource,
    LawyerAddedSourceVersion,
    LawyerSourceVerificationReceipt,
)
from app.models.professional import LawyerProfile
from app.models.research import LegalAssessmentRevision, ResearchPlan
from app.services import professional_service, screening
from app.services.authority import (
    PERM_EDIT,
    PERM_PUBLISH,
    PERM_REVIEW,
    agents_user_can_act_for,
)

DEFAULT_VERIFICATION_TTL_DAYS = 90
# A verification must be rechecked at least this often; a caller cannot set a longer expiry.
MAX_VERIFICATION_TTL_DAYS = 90
_PROFESSIONAL_MATTER_PERMISSIONS = (PERM_REVIEW, PERM_EDIT, PERM_PUBLISH)


class LawyerSourceError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


class LawyerSourceNotFound(LawyerSourceError):
    def __init__(self, message: str = "Source not found.") -> None:
        super().__init__("not_found", message, status=404)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_anchors(text: str) -> list[dict[str, Any]]:
    """Deterministic paragraph-level anchors with UTF-8 byte ranges and span hashes."""
    if not text.strip():
        return []
    anchors: list[dict[str, Any]] = []
    encoded = text.encode("utf-8")
    cursor = 0
    idx = 0
    for block in text.split("\n\n"):
        stripped = block.strip()
        if not stripped:
            cursor += len(block.encode("utf-8")) + 2
            continue
        idx += 1
        block_bytes = stripped.encode("utf-8")
        pos = encoded.find(block_bytes, cursor)
        if pos < 0:
            pos = cursor
        end = pos + len(block_bytes)
        span_hash = hashlib.sha256(block_bytes).hexdigest()
        anchors.append(
            {
                "anchor_id": f"las-p{idx}-{span_hash[:12]}",
                "locator": f"para {idx}",
                "text": stripped,
                "span_hash": span_hash,
                "byte_start": pos,
                "byte_end": end,
            }
        )
        cursor = end
    return anchors


def viewer_attribution_line(
    *,
    professional_name: str,
    checked_at: datetime,
    scope: str,
) -> str:
    """Requirement 23.7 exact attribution line for viewer and export."""
    date_str = checked_at.astimezone(UTC).strftime("%Y-%m-%d")
    return f"Source added and verified by {professional_name}, checked {date_str}, for {scope}"


async def _professional_has_matter_access(
    session: AsyncSession, *, matter_id: str, actor_user_id: str
) -> bool:
    """True only while the actor can act for a professional agent that holds a current
    human conflict clearance AND a separate, unrevoked substantive consent from the
    client for this matter (screening-and-consultation Requirement 12).

    Holding a verified profile, having submitted a source before, or knowing the matter
    ID grants nothing. Every call reads live rows; nothing is cached.
    """
    agent_ids: set[str] = set()
    for permission in _PROFESSIONAL_MATTER_PERMISSIONS:
        agent_ids.update(await agents_user_can_act_for(session, actor_user_id, permission))
    for agent_id in sorted(agent_ids):
        decision = await screening.evaluate_gate(
            session,
            screening.AttemptedAccess(matter_id=matter_id, recipient_agent_id=agent_id),
        )
        if decision.allowed:
            return True
    return False


async def _load_matter_for_actor(
    session: AsyncSession,
    *,
    matter_id: str,
    actor_user_id: str,
) -> tuple[Inquiry, bool]:
    """Return `(matter, is_owner)` for the matter owner, or for a professional with
    current screening and consent on the matter. Everyone else, and any deleted or
    unknown matter, gets the same not-found error so IDs reveal nothing."""
    matter = await session.get(Inquiry, matter_id)
    if matter is None or matter.deleted_at is not None:
        raise LawyerSourceNotFound()
    if matter.owner_user_id == actor_user_id:
        return matter, True
    if await _professional_has_matter_access(
        session, matter_id=matter_id, actor_user_id=actor_user_id
    ):
        return matter, False
    raise LawyerSourceNotFound()


async def _active_verified_profile(
    session: AsyncSession,
    user_id: str,
    *,
    now: datetime | None = None,
) -> LawyerProfile | None:
    del now  # professional_service.is_verified checks database_time()
    profiles = (
        await session.execute(
            select(LawyerProfile).where(LawyerProfile.owner_user_id == user_id)
        )
    ).scalars().all()
    for profile in profiles:
        if profile.suspended_at is not None:
            continue
        if await professional_service.is_verified(session, profile.id):
            return profile
    return None


async def create_candidate(
    session: AsyncSession,
    *,
    matter_id: str,
    actor_user_id: str,
    client_request_id: str,
    title: str,
    source_kind: str,
    text: str | None = None,
    submitted_url: str | None = None,
    jurisdiction: str | None = None,
    authority_kind: str | None = None,
    scope_label: str = "this matter",
    organisation_id: str | None = None,
) -> tuple[LawyerAddedSource, LawyerAddedSourceVersion, bool]:
    """Store a pasted law, uploaded opinion, or URL reference as a `candidate`.

    Never fetches `submitted_url`, never sets verified status, and never assigns
    an Open Alvary corpus ID.
    """
    if source_kind not in SOURCE_KINDS:
        raise LawyerSourceError("invalid_source_kind", f"Unsupported source_kind: {source_kind}")
    # The matter owner, or a verified professional with current screening and consent on
    # this matter, may submit a candidate. Everyone else gets 404.
    matter, is_owner = await _load_matter_for_actor(
        session, matter_id=matter_id, actor_user_id=actor_user_id
    )
    if not is_owner and await _active_verified_profile(session, actor_user_id) is None:
        raise LawyerSourceNotFound()

    if source_kind == "url_reference" and not (submitted_url or "").strip():
        raise LawyerSourceError("url_required", "A URL reference requires submitted_url.")
    if source_kind in ("pasted_law", "uploaded_opinion") and not (text or "").strip():
        raise LawyerSourceError("text_required", "Pasted or uploaded sources require text.")

    raw_body = (text or "").strip()
    req_hash = canonical_hash(
        {
            "matter_id": matter_id,
            "title": title.strip(),
            "source_kind": source_kind,
            "text": raw_body,
            "submitted_url": (submitted_url or "").strip() or None,
            "jurisdiction": jurisdiction,
            "authority_kind": authority_kind,
            "scope_label": scope_label.strip(),
        }
    )

    existing = (
        await session.execute(
            select(LawyerAddedSource).where(
                LawyerAddedSource.matter_id == matter_id,
                LawyerAddedSource.client_request_id == client_request_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.request_hash != req_hash:
            raise LawyerSourceError(
                "idempotency_conflict",
                "client_request_id reused with different payload.",
                status=409,
            )
        ver = (
            await session.execute(
                select(LawyerAddedSourceVersion)
                .where(LawyerAddedSourceVersion.source_id == existing.id)
                .order_by(LawyerAddedSourceVersion.version_number.desc())
            )
        ).scalars().first()
        assert ver is not None
        return existing, ver, False

    source = LawyerAddedSource(
        matter_id=matter_id,
        owner_user_id=matter.owner_user_id,
        submitted_by_user_id=actor_user_id,
        organisation_id=organisation_id,
        title=title.strip(),
        source_kind=source_kind,
        submitted_url=(submitted_url or "").strip() or None,
        jurisdiction=jurisdiction,
        authority_kind=authority_kind,
        scope_label=scope_label.strip() or "this matter",
        client_request_id=client_request_id,
        request_hash=req_hash,
    )
    session.add(source)
    await session.flush()

    anchors = build_anchors(raw_body)
    orig_hash = _sha256_text(raw_body or (submitted_url or ""))
    content_hash = canonical_hash({"text": raw_body, "anchors": anchors})
    version = LawyerAddedSourceVersion(
        source_id=source.id,
        matter_id=matter_id,
        version_number=1,
        state="candidate",
        state_reason="unverified_candidate",
        text=raw_body or None,
        original_sha256=orig_hash,
        content_hash=content_hash,
        anchors=anchors,
        complete=False,
        currentness_state="unknown",
        binds_state="unknown",
        quotation_allowed=False,
        export_allowed=False,
        revision=1,
    )
    session.add(version)
    await session.flush()
    return source, version, True


async def verify_version(
    session: AsyncSession,
    *,
    source_id: str,
    version_id: str,
    actor_user_id: str,
    expected_revision: int,
    client_request_id: str,
    provenance: str,
    authority: str,
    jurisdiction: str,
    relevant_date_status: str,
    currentness_state: str,
    binds_state: str = "binds",
    completeness_attested: bool = True,
    rights_attested: bool = True,
    quotation_allowed: bool = True,
    export_allowed: bool = False,
    rights_note: str | None = None,
    scope: str | None = None,
    expires_at: datetime | None = None,
    attested_by_kind: str = "human_professional",
    now: datetime | None = None,
) -> tuple[LawyerAddedSourceVersion, LawyerSourceVerificationReceipt, bool]:
    """Record a human professional verification receipt for a lawyer-added source version.

    Refuses model-written attestations, unverified/non-professional callers, stale
    revisions, and URL-only candidates that lack immutable text.
    """
    if attested_by_kind != "human_professional":
        raise LawyerSourceError(
            "model_attestation_forbidden",
            "A model cannot write a verification attestation.",
            status=403,
        )
    if currentness_state not in CURRENTNESS_STATES:
        raise LawyerSourceError("invalid_currentness", f"Bad currentness: {currentness_state}")
    if binds_state not in BINDS_STATES:
        raise LawyerSourceError("invalid_binds", f"Bad binds: {binds_state}")

    check_now = now or datetime.now(UTC)
    profile = await _active_verified_profile(session, actor_user_id, now=check_now)
    if profile is None:
        raise LawyerSourceError(
            "qualified_professional_required",
            "Only a verified professional may verify a lawyer-added source.",
            status=403,
        )

    source = await session.get(LawyerAddedSource, source_id)
    version = await session.get(LawyerAddedSourceVersion, version_id)
    if source is None or version is None or version.source_id != source.id:
        raise LawyerSourceNotFound()
    # A verified profile alone grants nothing: the verifier must own the matter or hold
    # current screening and consent on it.
    await _load_matter_for_actor(
        session, matter_id=source.matter_id, actor_user_id=actor_user_id
    )

    if version.state in ("restricted", "withdrawn", "superseded"):
        raise LawyerSourceError(
            "invalid_state",
            f"Cannot verify a source version in state '{version.state}'.",
            status=409,
        )
    if not version.text or not version.anchors:
        raise LawyerSourceError(
            "text_required_for_verification",
            "Immutable text and anchors are required before verifying a source.",
            status=422,
        )

    effective_scope = (scope or source.scope_label or "this matter").strip()
    effective_expires = expires_at or (check_now + timedelta(days=DEFAULT_VERIFICATION_TTL_DAYS))
    if effective_expires <= check_now:
        raise LawyerSourceError(
            "invalid_expiry", "Verification expiry must be in the future.", status=422
        )
    if effective_expires > check_now + timedelta(days=MAX_VERIFICATION_TTL_DAYS):
        raise LawyerSourceError(
            "invalid_expiry",
            f"Verification expiry cannot be more than {MAX_VERIFICATION_TTL_DAYS} days away.",
            status=422,
        )

    req_hash = canonical_hash(
        {
            "source_version_id": version.id,
            "provenance": provenance.strip(),
            "authority": authority.strip(),
            "jurisdiction": jurisdiction.strip(),
            "relevant_date_status": relevant_date_status.strip(),
            "currentness_state": currentness_state,
            "binds_state": binds_state,
            "completeness_attested": completeness_attested,
            "rights_attested": rights_attested,
            "quotation_allowed": quotation_allowed,
            "export_allowed": export_allowed,
            "scope": effective_scope,
        }
    )

    replay = (
        await session.execute(
            select(LawyerSourceVerificationReceipt).where(
                LawyerSourceVerificationReceipt.source_version_id == version.id,
                LawyerSourceVerificationReceipt.client_request_id == client_request_id,
            )
        )
    ).scalar_one_or_none()
    if replay is not None:
        if replay.request_hash != req_hash:
            raise LawyerSourceError(
                "idempotency_conflict",
                "client_request_id reused with different verification payload.",
                status=409,
            )
        return version, replay, False

    if version.revision != expected_revision:
        raise LawyerSourceError(
            "stale_revision",
            "Source version revision mismatch.",
            status=412,
        )

    receipt = LawyerSourceVerificationReceipt(
        source_version_id=version.id,
        matter_id=source.matter_id,
        verifier_user_id=actor_user_id,
        verifier_display_name=profile.display_name,
        verifier_profile_id=profile.id,
        attested_by_kind="human_professional",
        provenance=provenance.strip(),
        original_sha256=version.original_sha256,
        content_hash=version.content_hash,
        authority=authority.strip(),
        jurisdiction=jurisdiction.strip(),
        relevant_date_status=relevant_date_status.strip(),
        completeness_attested=completeness_attested,
        rights_attested=rights_attested,
        scope=effective_scope,
        checked_at=check_now,
        expires_at=effective_expires,
        client_request_id=client_request_id,
        request_hash=req_hash,
    )
    session.add(receipt)

    version.state = "verified"
    version.state_reason = (
        None
        if (currentness_state != "unknown" and rights_attested)
        else "verified_with_qualifications"
    )
    version.complete = completeness_attested
    version.currentness_state = currentness_state
    version.binds_state = binds_state
    version.quotation_allowed = quotation_allowed and rights_attested
    version.export_allowed = export_allowed and rights_attested
    version.rights_note = rights_note
    version.revision += 1
    await session.flush()
    return version, receipt, True


async def invalidate_dependants_for_source_version(
    session: AsyncSession,
    *,
    matter_id: str,
    source_id: str,
    version_id: str,
    reason: str,
) -> list[str]:
    """Mark current LegalAssessmentRevision and ResearchPlan rows relying on this
    lawyer-added source version stale in the same transaction (Requirement 23.6; B23)."""
    revisions = (
        await session.execute(
            select(LegalAssessmentRevision).where(
                LegalAssessmentRevision.matter_id == matter_id,
                LegalAssessmentRevision.state == "current",
            )
        )
    ).scalars().all()
    staled_revision_ids: list[str] = []
    staled_plan_ids: set[str] = set()
    for rev in revisions:
        payload = rev.payload if isinstance(rev.payload, dict) else {}
        findings = payload.get("findings") or []
        stale_finding_ids: list[str] = []
        for f in findings:
            if not isinstance(f, dict):
                continue
            for ref in f.get("legal_refs") or []:
                if not isinstance(ref, dict):
                    continue
                if ref.get("provider") != "lawyer_added":
                    continue
                if ref.get("source_id") == source_id or ref.get("version_id") == version_id:
                    fid = str(f.get("id") or "")
                    if fid:
                        stale_finding_ids.append(fid)
        if stale_finding_ids:
            rev.state = "stale"
            rev.stale_report = {
                "reason": reason,
                "source_id": source_id,
                "version_id": version_id,
                "stale_finding_ids": sorted(set(stale_finding_ids)),
            }
            staled_revision_ids.append(rev.id)
            staled_plan_ids.add(rev.plan_id)

    for plan_id in staled_plan_ids:
        plan = await session.get(ResearchPlan, plan_id)
        if plan is not None and plan.state == "completed":
            plan.state = "stale"
            plan.outcome_reason = reason

    await session.flush()
    return staled_revision_ids


async def restrict_or_withdraw_version(
    session: AsyncSession,
    *,
    source_id: str,
    version_id: str,
    actor_user_id: str,
    expected_revision: int,
    target_state: str,
    reason: str,
    now: datetime | None = None,
) -> tuple[LawyerAddedSourceVersion, list[str]]:
    """Transition a source version to `restricted` or `withdrawn`, revoke its active
    receipts, clear text on `withdrawn`, and invalidate dependent assessments."""
    if target_state not in ("restricted", "withdrawn"):
        raise LawyerSourceError(
            "invalid_target_state", "target_state must be 'restricted' or 'withdrawn'."
        )
    source = await session.get(LawyerAddedSource, source_id)
    version = await session.get(LawyerAddedSourceVersion, version_id)
    if source is None or version is None or version.source_id != source.id:
        raise LawyerSourceNotFound()

    # Only the matter owner, or the verified professional who submitted or verified this
    # source and still holds current screening and consent on the matter, may restrict
    # or withdraw it. Everyone else gets 404.
    _matter, is_owner = await _load_matter_for_actor(
        session, matter_id=source.matter_id, actor_user_id=actor_user_id
    )
    if not is_owner:
        is_submitter = source.submitted_by_user_id == actor_user_id
        is_verifier = (
            await session.execute(
                select(LawyerSourceVerificationReceipt.id).where(
                    LawyerSourceVerificationReceipt.source_version_id == version.id,
                    LawyerSourceVerificationReceipt.verifier_user_id == actor_user_id,
                )
            )
        ).scalars().first() is not None
        prof = await _active_verified_profile(session, actor_user_id, now=now)
        if prof is None or not (is_submitter or is_verifier):
            raise LawyerSourceNotFound()

    if version.revision != expected_revision:
        raise LawyerSourceError("stale_revision", "Source version revision mismatch.", status=412)

    check_now = now or datetime.now(UTC)
    version.state = target_state
    version.state_reason = reason.strip() or target_state
    version.quotation_allowed = False
    version.export_allowed = False
    if target_state == "withdrawn":
        version.text = None
    version.revision += 1

    receipts = (
        await session.execute(
            select(LawyerSourceVerificationReceipt).where(
                LawyerSourceVerificationReceipt.source_version_id == version.id,
                LawyerSourceVerificationReceipt.revoked_at.is_(None),
            )
        )
    ).scalars().all()
    for r in receipts:
        r.revoked_at = check_now
        r.revocation_reason = reason.strip() or target_state

    staled = await invalidate_dependants_for_source_version(
        session,
        matter_id=source.matter_id,
        source_id=source.id,
        version_id=version.id,
        reason=f"lawyer_source_{target_state}",
    )
    await session.flush()
    return version, staled


async def active_receipt_for_version(
    session: AsyncSession,
    version_id: str,
    *,
    now: datetime | None = None,
) -> LawyerSourceVerificationReceipt | None:
    check_now = now or datetime.now(UTC)
    receipt = (
        await session.execute(
            select(LawyerSourceVerificationReceipt)
            .where(
                LawyerSourceVerificationReceipt.source_version_id == version_id,
                LawyerSourceVerificationReceipt.revoked_at.is_(None),
            )
            .order_by(LawyerSourceVerificationReceipt.checked_at.desc())
        )
    ).scalars().first()
    if receipt is None or receipt.expires_at <= check_now:
        return None
    return receipt


async def legal_facts_for_matter(
    session: AsyncSession,
    *,
    matter_id: str,
    now: datetime | None = None,
) -> list[LegalEvidenceFact]:
    """Return verified, unexpired `lawyer_added` LegalEvidenceFacts strictly for `matter_id`.

    Candidates, restricted, withdrawn, superseded, and expired versions are excluded.
    """
    check_now = now or datetime.now(UTC)
    rows = (
        await session.execute(
            select(LawyerAddedSource, LawyerAddedSourceVersion)
            .join(
                LawyerAddedSourceVersion,
                LawyerAddedSourceVersion.source_id == LawyerAddedSource.id,
            )
            .where(
                LawyerAddedSource.matter_id == matter_id,
                LawyerAddedSourceVersion.state == "verified",
            )
        )
    ).all()
    facts: list[LegalEvidenceFact] = []
    for source, version in rows:
        if not version.text or not version.anchors:
            continue
        receipt = await active_receipt_for_version(session, version.id, now=check_now)
        if receipt is None:
            continue
        if (
            receipt.original_sha256 != version.original_sha256
            or receipt.content_hash != version.content_hash
        ):
            continue
        for anc in version.anchors:
            facts.append(
                LegalEvidenceFact(
                    provider="lawyer_added",
                    anchor_id=str(anc["anchor_id"]),
                    source_id=source.id,
                    version_id=version.id,
                    span_hash=str(anc["span_hash"]),
                    text=str(anc["text"]),
                    complete=version.complete,
                    currentness=cast(Currentness, version.currentness_state),
                    binds=cast(Binds, version.binds_state),
                    rights=RightsFacts(
                        quotation_allowed=version.quotation_allowed,
                        export_allowed=version.export_allowed,
                    ),
                    original_file_hash=version.original_sha256,
                    content_hash=version.content_hash,
                    jurisdiction=receipt.jurisdiction,
                    checked_at=receipt.checked_at,
                    withdrawn=False,
                    verified=True,
                    verification_receipt_id=receipt.id,
                    check_expires_at=receipt.expires_at,
                )
            )
    return facts


@dataclass(frozen=True)
class ReleaseCheckResult:
    ready: bool
    requires_exact_review: bool
    open_alvary_feed_covered: bool
    reasons: tuple[str, ...]
    staled_revision_ids: tuple[str, ...] = ()


async def check_release_readiness(
    session: AsyncSession,
    *,
    matter_id: str,
    referenced_version_ids: list[str],
    has_exact_professional_review: bool,
    now: datetime | None = None,
) -> ReleaseCheckResult:
    """Pre-release check for assessments relying on lawyer-added sources (Req 23.5–23.6).

    - Always requires exact professional review (`requires_exact_review=True`).
    - Never claims Open Alvary change-feed coverage (`open_alvary_feed_covered=False`).
    - Invalidates dependants when an expired, restricted, or withdrawn version is found.
    """
    check_now = now or datetime.now(UTC)
    reasons: list[str] = []
    staled_all: list[str] = []

    for vid in referenced_version_ids:
        version = await session.get(LawyerAddedSourceVersion, vid)
        if version is None or version.matter_id != matter_id:
            reasons.append("lawyer_source_not_accessible")
            continue
        if version.state != "verified":
            reasons.append(f"lawyer_source_state_{version.state}")
            staled_all.extend(
                await invalidate_dependants_for_source_version(
                    session,
                    matter_id=matter_id,
                    source_id=version.source_id,
                    version_id=version.id,
                    reason=f"lawyer_source_{version.state}",
                )
            )
            continue
        receipt = await active_receipt_for_version(session, version.id, now=check_now)
        if receipt is None:
            reasons.append("lawyer_source_verification_expired")
            staled_all.extend(
                await invalidate_dependants_for_source_version(
                    session,
                    matter_id=matter_id,
                    source_id=version.source_id,
                    version_id=version.id,
                    reason="lawyer_source_verification_expired",
                )
            )
            continue
        if (
            receipt.original_sha256 != version.original_sha256
            or receipt.content_hash != version.content_hash
        ):
            reasons.append("lawyer_source_hash_mismatch")

    if referenced_version_ids and not has_exact_professional_review:
        reasons.append("exact_professional_review_required")

    return ReleaseCheckResult(
        ready=len(reasons) == 0,
        requires_exact_review=bool(referenced_version_ids),
        open_alvary_feed_covered=False,
        reasons=tuple(sorted(set(reasons))),
        staled_revision_ids=tuple(sorted(set(staled_all))),
    )


async def get_anchor_view(
    session: AsyncSession,
    *,
    source_id: str,
    version_id: str,
    anchor_id: str,
    actor_user_id: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Return a single verified anchor for viewer/export with strict matter isolation,
    quotation rights enforcement, and Requirement 23.7 attribution line."""
    source = await session.get(LawyerAddedSource, source_id)
    version = await session.get(LawyerAddedSourceVersion, version_id)
    if source is None or version is None or version.source_id != source.id:
        raise LawyerSourceNotFound()

    # Matter isolation: only the matter owner, or the submitter while they still hold
    # current screening and consent on the matter.
    if source.owner_user_id != actor_user_id and source.submitted_by_user_id != actor_user_id:
        raise LawyerSourceNotFound()
    await _load_matter_for_actor(
        session, matter_id=source.matter_id, actor_user_id=actor_user_id
    )

    if version.state != "verified":
        raise LawyerSourceError(
            "source_not_verified",
            f"Source version is '{version.state}', not verified.",
            status=409,
        )
    receipt = await active_receipt_for_version(session, version.id, now=now)
    if receipt is None:
        raise LawyerSourceError(
            "verification_expired",
            "Source verification receipt is missing or expired.",
            status=409,
        )

    anchor = next((a for a in (version.anchors or []) if a.get("anchor_id") == anchor_id), None)
    if anchor is None:
        raise LawyerSourceNotFound("Anchor not found.")

    attribution = viewer_attribution_line(
        professional_name=receipt.verifier_display_name,
        checked_at=receipt.checked_at,
        scope=receipt.scope,
    )
    return {
        "source_id": source.id,
        "version_id": version.id,
        "matter_id": source.matter_id,
        "provider": "lawyer_added",
        "anchor_id": anchor["anchor_id"],
        "locator": anchor["locator"],
        "span_hash": anchor["span_hash"],
        "text": anchor["text"] if version.quotation_allowed else None,
        "quotation_allowed": version.quotation_allowed,
        "export_allowed": version.export_allowed,
        "attribution_line": attribution,
        "verification_receipt_id": receipt.id,
        "verified_by": receipt.verifier_display_name,
        "checked_at": receipt.checked_at.isoformat(),
        "expires_at": receipt.expires_at.isoformat(),
        "scope": receipt.scope,
        "open_alvary_feed_covered": False,
    }
