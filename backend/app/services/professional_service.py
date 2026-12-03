"""Professional profile and agent-configuration lifecycle (R04, R05, R16, R26).

Rules enforced here:
- A profile and its agent identity belong to the authenticated professional.
- Agent configuration is immutable once published. Editing creates a NEW version;
  published versions are never mutated (docs/04).
- Publication requires: the authorised owner, a non-draft tested version, valid
  (active, unexpired) verification, AND matching builder/simulation coverage
  evidence for the exact configuration content hash (docs/11 section 5).
  Publication binds the exact version to the publishing professional.
- Only one published config per profile at a time; publishing a new version
  supersedes the previous published one.

Coverage evidence is produced by a real, action-free dry-run simulation
(`simulate_configuration`) that runs the SAME release-gate code as runtime. Any
config change produces a new content hash, so prior coverage no longer matches
and publication is refused until the configuration is re-simulated.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import AgentIdentity, Membership
from app.models.professional import (
    AgentConfiguration,
    AgentCoverageRecord,
    LawyerProfile,
    Verification,
    VerificationDecision,
)
from app.services import release_gate as gate
from app.services.authority import (
    PERM_EDIT,
    PERM_PUBLISH,
    PROFESSIONAL_TYPES,
    can_act_for_agent,
    has_permission,
)

DRAFT = "draft"
PREVIEW = "preview"
PUBLISHED = "published"
PAUSED = "paused"
SUSPENDED = "suspended"
REVOKED = "revoked"


class OwnershipError(RuntimeError):
    """Actor does not own the profile/configuration."""


class PublicationError(RuntimeError):
    """Publication preconditions not met (verification, state, authority,
    coverage)."""

    def __init__(self, message: str, *, code: str = "publication_blocked") -> None:
        super().__init__(message)
        self.code = code


class CoverageError(RuntimeError):
    """A simulation/coverage operation could not proceed."""


class ProfileStateError(RuntimeError):
    """A pause, resume, suspend or lift transition is not permitted."""


class VerificationStateError(RuntimeError):
    """A verification decision is not permitted from the record's current state."""


class VerificationConflictError(RuntimeError):
    """The operator may not decide a verification of their own profile or firm."""


# A verification without an explicit expiry lapses after this many days, so a
# qualification is re-checked at least yearly.
DEFAULT_VERIFICATION_DAYS = 365


@dataclass(frozen=True)
class AgentActStatus:
    """Result of the single shared 'may this agent act now' check (Req 29.7)."""

    allowed: bool
    code: str | None = None
    reason: str | None = None
    agent: AgentIdentity | None = None
    profile: LawyerProfile | None = None
    config: AgentConfiguration | None = None


@dataclass(frozen=True)
class ConfigDraft:
    display_name: str
    allowed_jurisdictions: list[str]
    practice_areas: list[str]
    approved_services: str
    approved_faqs: str = "[]"
    intake_questions: str = "[]"
    action_modes: str = "{}"
    escalation_triggers: str = "[]"
    availability_message: str = ""
    fees: str = "[]"


def compute_base_content_hash(config: AgentConfiguration) -> str:
    """Stable hash over the SUBSTANTIVE fields of a configuration (docs/09
    section 3 policy hash). Coverage evidence and publication bind to this value;
    changing any gated field changes the hash and invalidates prior evidence.

    Deliberately excludes id/version/status/timestamps/published_by so that the
    hash reflects content, not lifecycle bookkeeping.
    """
    payload = {
        "display_name": config.display_name,
        "allowed_jurisdictions": config.allowed_jurisdictions,
        "practice_areas": config.practice_areas,
        "approved_services": config.approved_services,
        "approved_faqs": config.approved_faqs,
        "intake_questions": config.intake_questions,
        "action_modes": config.action_modes,
        "escalation_triggers": config.escalation_triggers,
        "availability_message": config.availability_message,
    }
    # Fees joined later: a configuration without them keeps the hash it had.
    if (config.fees or "[]") != "[]":
        payload["fees"] = config.fees
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def compute_content_hash(config: AgentConfiguration) -> str:
    base = compute_base_content_hash(config)
    if not config.policy_hash and not config.workflow_hash:
        return base  # Preserve legacy hashes without inventing a delegation grant.
    canonical = json.dumps({"configuration": base, "policy": config.policy_hash,
                            "workflow": config.workflow_hash}, sort_keys=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


async def create_profile(
    session: AsyncSession, *, owner_user_id: str, display_name: str,
    jurisdictions: list[str], practice_areas: list[str], languages: list[str],
    organisation_id: str | None = None, agent_id: str | None = None,
) -> LawyerProfile:
    """Create a profile bound to a PROFESSIONAL agent identity.

    If `agent_id` is omitted a new agent is provisioned: a 'firm' agent owned by
    the organisation (caller must be an active member with 'publish'), otherwise
    a 'lawyer' agent owned by the user. A supplied agent must already be a
    professional agent controlled by the caller.
    """
    if organisation_id is not None:
        org_member = (
            await session.execute(
                select(Membership).where(
                    Membership.user_id == owner_user_id,
                    Membership.organisation_id == organisation_id,
                    Membership.status == "active",
                ).with_for_update(read=True)
            )
        ).scalar_one_or_none()
        if org_member is None or not has_permission(org_member.permissions, PERM_PUBLISH):
            raise OwnershipError("not permitted to create a profile for this organisation")

    if organisation_id:
        from app.models.identity import Organisation
        org = await session.get(Organisation, organisation_id, populate_existing=True)
        if org is None or org.status != "active":
            raise OwnershipError("organisation is not active")
    agent: AgentIdentity | None
    if agent_id is None:
        agent = AgentIdentity(
            agent_type="firm" if organisation_id else "lawyer",
            owner_user_id=None if organisation_id else owner_user_id,
            owner_org_id=organisation_id,
            display_name=f"{display_name} assistant",
            verification_state="unverified",
        )
        session.add(agent)
        await session.flush()
    else:
        agent = await session.get(AgentIdentity, agent_id)
        if agent is None or agent.agent_type not in PROFESSIONAL_TYPES:
            raise OwnershipError("profile agent must be a lawyer or firm agent")
        if (agent.owner_org_id != organisation_id
                or (organisation_id is None and agent.owner_user_id != owner_user_id)):
            raise OwnershipError("agent ownership must match the professional profile")
        if not await can_act_for_agent(session, owner_user_id, agent, PERM_PUBLISH):
            raise OwnershipError("not permitted to use this agent")

    profile = LawyerProfile(
        owner_user_id=owner_user_id, organisation_id=organisation_id, agent_id=agent.id,
        display_name=display_name, jurisdictions=",".join(jurisdictions),
        practice_areas=",".join(practice_areas), languages=",".join(languages),
    )
    session.add(profile)
    await session.flush()
    # A suggested handle the owner can change freely until publishing (docs/14).
    from app.services import handle_service
    await handle_service.reserve_suggested(session, profile, user_id=owner_user_id)
    await session.commit()
    return profile


async def _owned_profile(
    session: AsyncSession, profile_id: str, user_id: str, *, lock: bool = False,
    permission: str = PERM_EDIT,
) -> LawyerProfile:
    query = select(LawyerProfile).where(LawyerProfile.id == profile_id)
    if lock:
        query = query.with_for_update()
    profile = (await session.execute(query.execution_options(
        populate_existing=True,
    ))).scalar_one_or_none()
    if profile is None:
        raise OwnershipError("profile not accessible")
    agent = await session.get(AgentIdentity, profile.agent_id)
    if (agent is None or profile.organisation_id != agent.owner_org_id
            or (not profile.organisation_id and profile.owner_user_id != agent.owner_user_id)
            or not await can_act_for_agent(session, user_id, agent, permission, lock=lock)):
        raise OwnershipError("profile not accessible")
    return profile


def verification_current(record: Verification, today: date) -> bool:
    if record.state != "verified":
        return False
    if record.expires_at is None:
        return True
    try:
        expiry = date.fromisoformat(record.expires_at)
    except (TypeError, ValueError):
        return False
    return expiry.isoformat() == record.expires_at and expiry >= today


async def is_listed(
    session: AsyncSession, profile: LawyerProfile, agent: AgentIdentity | None = None
) -> bool:
    """The one "listed" check (professional-presence Requirement 11): a
    published, active lawyer or firm agent with a published configuration and
    a current verification."""
    if profile.publication_state != PUBLISHED:
        return False
    agent = agent or await session.get(AgentIdentity, profile.agent_id)
    if agent is None or agent.agent_type not in PROFESSIONAL_TYPES or agent.status != "active":
        return False
    live = await session.scalar(
        select(AgentConfiguration.id).where(
            AgentConfiguration.profile_id == profile.id,
            AgentConfiguration.status == PUBLISHED,
        ).limit(1)
    )
    return live is not None and await is_verified(session, profile.id)


async def is_verified(session: AsyncSession, profile_id: str) -> bool:
    """True only if an active verification exists that has not expired (R04)."""
    from app.services.task_service import database_time
    rows = (
        await session.execute(
            select(Verification).where(
                Verification.profile_id == profile_id,
                Verification.state == "verified",
            ).execution_options(populate_existing=True)
        )
    ).scalars().all()
    today = (await database_time(session)).astimezone(UTC).date()
    return any(verification_current(v, today) for v in rows)


async def latest_verification(session: AsyncSession, profile_id: str) -> Verification | None:
    """The most recent verification check, for the owner's set-up steps."""
    return (await session.execute(
        select(Verification).where(Verification.profile_id == profile_id)
        .order_by(Verification.created_at.desc(), Verification.id.desc()).limit(1)
    )).scalar_one_or_none()


async def agent_may_act_now(
    session: AsyncSession,
    agent_id: str,
    *,
    config_id: str | None = None,
    lock: bool = False,
) -> AgentActStatus:
    """Single shared 'may this agent act now' check (professional-presence Req 29.7,
    professional-agent-runtime Req 32.1-32.3).

    Checks agent identity, profile publication state (paused/suspended/draft),
    published configuration, and current verification in one place so the API,
    worker preparation, guarded commit, review approval, human reply and
    delegation reminders all apply the exact same rule.
    """
    from app.services.task_service import database_time

    agent_q = select(AgentIdentity).where(AgentIdentity.id == agent_id)
    if lock:
        agent_q = agent_q.with_for_update(read=True)
    agent = (
        await session.execute(agent_q.execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if agent is None or agent.agent_type not in PROFESSIONAL_TYPES:
        return AgentActStatus(
            False, "not_professional_agent", "recipient is not a professional agent"
        )
    if agent.status != "active":
        return AgentActStatus(
            False, "agent_inactive", "This professional agent is not currently active.", agent=agent
        )

    profile_q = select(LawyerProfile).where(LawyerProfile.agent_id == agent.id)
    if lock:
        profile_q = profile_q.with_for_update()
    profile = (
        await session.execute(profile_q.execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if profile is None:
        return AgentActStatus(
            False, "profile_missing", "No professional profile exists for this agent.", agent=agent
        )
    if profile.publication_state == SUSPENDED:
        return AgentActStatus(
            False,
            "agent_suspended",
            "This professional agent is currently suspended.",
            agent=agent,
            profile=profile,
        )
    if profile.publication_state == PAUSED:
        return AgentActStatus(
            False,
            "agent_paused",
            "This professional agent is currently paused.",
            agent=agent,
            profile=profile,
        )
    if profile.publication_state != PUBLISHED:
        return AgentActStatus(
            False,
            "agent_not_published",
            "This professional agent is not published.",
            agent=agent,
            profile=profile,
        )

    if config_id is not None:
        cfg_q = select(AgentConfiguration).where(AgentConfiguration.id == config_id)
    else:
        cfg_q = (
            select(AgentConfiguration)
            .where(
                AgentConfiguration.agent_id == agent.id,
                AgentConfiguration.status == PUBLISHED,
            )
            .order_by(AgentConfiguration.version.desc())
            .limit(1)
        )
    if lock:
        cfg_q = cfg_q.with_for_update()
    config = (
        await session.execute(cfg_q.execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if (
        config is None
        or config.agent_id != agent.id
        or config.profile_id != profile.id
        or config.status != PUBLISHED
    ):
        return AgentActStatus(
            False,
            "no_published_config",
            "No published configuration is available for this agent.",
            agent=agent,
            profile=profile,
            config=config,
        )

    ver_q = select(Verification).where(Verification.profile_id == profile.id).order_by(
        Verification.id
    )
    if lock:
        ver_q = ver_q.with_for_update()
    verifications = list(
        (await session.execute(ver_q.execution_options(populate_existing=True))).scalars()
    )
    today = (await database_time(session)).astimezone(UTC).date()
    if not any(verification_current(v, today) for v in verifications):
        return AgentActStatus(
            False,
            "verification_not_current",
            "Professional verification is not current.",
            agent=agent,
            profile=profile,
            config=config,
        )
    return AgentActStatus(True, agent=agent, profile=profile, config=config)


async def pause_profile(
    session: AsyncSession, *, profile_id: str, actor_user_id: str,
) -> LawyerProfile:
    """Owner pauses a published agent without altering config, handle or verification."""
    from app.services.task_service import database_time

    profile = await _owned_profile(
        session, profile_id, actor_user_id, lock=True, permission=PERM_PUBLISH
    )
    if profile.publication_state == SUSPENDED:
        raise ProfileStateError("a suspended profile cannot be paused")
    if profile.publication_state == PAUSED:
        return profile
    if profile.publication_state != PUBLISHED:
        raise ProfileStateError("only a published profile can be paused")
    now = await database_time(session)
    profile.publication_state = PAUSED
    profile.paused_by_user_id = actor_user_id
    profile.paused_at = now
    profile.revision += 1
    await session.commit()
    return profile


async def resume_profile(
    session: AsyncSession, *, profile_id: str, actor_user_id: str,
) -> LawyerProfile:
    """Owner resumes a paused agent. Refused while suspended (Req 27.6)."""
    from app.services.task_service import database_time

    profile = await _owned_profile(
        session, profile_id, actor_user_id, lock=True, permission=PERM_PUBLISH
    )
    if profile.publication_state == SUSPENDED:
        raise ProfileStateError("a suspended profile can only be lifted by an operator")
    if profile.publication_state == PUBLISHED:
        return profile
    if profile.publication_state != PAUSED:
        raise ProfileStateError("only a paused profile can be resumed")
    now = await database_time(session)
    profile.publication_state = PUBLISHED
    profile.resumed_by_user_id = actor_user_id
    profile.resumed_at = now
    profile.revision += 1
    await session.commit()
    return profile


async def suspend_profile(
    session: AsyncSession, *, profile_id: str, operator_subject: str, reason: str,
) -> LawyerProfile:
    """Operator suspends a profile with a mandatory reason (Req 28.1-28.7)."""
    from app.services.task_service import database_time

    cleaned = reason.strip()
    if not cleaned:
        raise ProfileStateError("suspension requires a reason")
    profile = (
        await session.execute(
            select(LawyerProfile)
            .where(LawyerProfile.id == profile_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if profile is None:
        raise OwnershipError("profile not found")
    now = await database_time(session)
    if profile.publication_state != SUSPENDED:
        profile.state_before_suspension = profile.publication_state
    profile.publication_state = SUSPENDED
    profile.suspended_by_subject = operator_subject
    profile.suspended_at = now
    profile.suspension_reason = cleaned
    profile.revision += 1
    await session.commit()
    return profile


async def lift_suspension(
    session: AsyncSession, *, profile_id: str, operator_subject: str, reason: str,
) -> LawyerProfile:
    """Operator lifts a suspension, restoring prior state without republishing (Req 28.5)."""
    from app.services.task_service import database_time

    cleaned = reason.strip()
    if not cleaned:
        raise ProfileStateError("lifting a suspension requires a reason")
    profile = (
        await session.execute(
            select(LawyerProfile)
            .where(LawyerProfile.id == profile_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if profile is None:
        raise OwnershipError("profile not found")
    if profile.publication_state != SUSPENDED:
        raise ProfileStateError("profile is not suspended")
    now = await database_time(session)
    profile.publication_state = profile.state_before_suspension or DRAFT
    profile.state_before_suspension = None
    profile.suspension_lifted_by_subject = operator_subject
    profile.suspension_lifted_at = now
    profile.suspension_lift_reason = cleaned
    profile.revision += 1
    await session.commit()
    return profile


async def submit_verification_evidence(
    session: AsyncSession, *, profile_id: str, owner_user_id: str,
    check_type: str, evidence_reference: str | None,
) -> Verification:
    """Owner submits evidence. This NEVER sets 'verified' — it creates a pending
    record for an operator to decide (R04/FR17)."""
    await _owned_profile(session, profile_id, owner_user_id)
    record = Verification(
        profile_id=profile_id, check_type=check_type,
        evidence_reference=evidence_reference, reviewer="", state="pending",
    )
    session.add(record)
    await session.commit()
    return record


async def _locked_verification(
    session: AsyncSession, verification_id: str,
) -> tuple[Verification, LawyerProfile]:
    record = (await session.execute(
        select(Verification).where(Verification.id == verification_id)
        .with_for_update().execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if record is None:
        raise OwnershipError("verification not found")
    profile = await session.get(LawyerProfile, record.profile_id)
    if profile is None:
        raise OwnershipError("verification not found")
    return record, profile


async def _refuse_own_profile(
    session: AsyncSession, profile: LawyerProfile, operator_user_id: str | None,
) -> None:
    """An operator never decides the verification of their own profile or firm."""
    if not operator_user_id:
        return
    if profile.owner_user_id == operator_user_id:
        raise VerificationConflictError("operators cannot decide their own verification")
    if profile.organisation_id:
        member = (await session.execute(select(Membership.id).where(
            Membership.user_id == operator_user_id,
            Membership.organisation_id == profile.organisation_id,
        ).limit(1))).scalar_one_or_none()
        if member is not None:
            raise VerificationConflictError(
                "operators cannot decide a verification for their own firm")


def _record_decision(
    session: AsyncSession, record: Verification, *, prior_state: str, operator_subject: str,
    reason: str | None,
) -> None:
    session.add(VerificationDecision(
        verification_id=record.id, profile_id=record.profile_id, prior_state=prior_state,
        resulting_state=record.state, decided_by_subject=operator_subject,
        reason=reason, expires_at=record.expires_at,
    ))


async def decide_verification(
    session: AsyncSession, *, verification_id: str, operator_subject: str,
    approve: bool, expires_at: str | None, reason: str | None = None,
    operator_user_id: str | None = None,
) -> Verification:
    """Operator-only decision on a pending record (the endpoint enforces operator).

    Only a pending record can be decided; a decided record is revoked, not
    re-decided. Rejection needs a reason. Approval without an expiry lapses after
    DEFAULT_VERIFICATION_DAYS. Every decision is appended to the history.
    """
    from app.services.task_service import database_time

    record, profile = await _locked_verification(session, verification_id)
    if record.state != "pending":
        raise VerificationStateError(f"a {record.state} verification cannot be decided again")
    await _refuse_own_profile(session, profile, operator_user_id)
    cleaned = (reason or "").strip()[:500] or None
    if not approve and cleaned is None:
        raise VerificationStateError("a rejection needs a reason")
    today = (await database_time(session)).date()
    if approve:
        if expires_at is None:
            expiry = today + timedelta(days=DEFAULT_VERIFICATION_DAYS)
        else:
            expiry = date.fromisoformat(expires_at)
            if expiry <= today:
                raise VerificationStateError("a verification must expire after today")
        record.expires_at = expiry.isoformat()
    else:
        record.expires_at = None
    prior = record.state
    record.state = "verified" if approve else "rejected"
    record.reviewer = operator_subject
    record.checked_at = today.isoformat()
    _record_decision(session, record, prior_state=prior, operator_subject=operator_subject,
                     reason=cleaned)
    await _notify_verification_decided(session, record, profile)
    await session.commit()
    return record


async def _notify_verification_decided(
    session: AsyncSession, record: Verification, profile: LawyerProfile,
) -> None:
    """Tell the people who can publish the practice's agent or manage its team
    that the check was decided. The notice carries no reason; they read it on
    the practice's Agents page."""
    from app.models.notification import OBJ_VERIFICATION, VERIFICATION_DECIDED
    from app.services import notifications
    from app.services.authority import PERM_MANAGE_TEAM

    await notifications.notify_agent_principals_any(
        session, agent_id=profile.agent_id, permissions=(PERM_MANAGE_TEAM, PERM_PUBLISH),
        notification_type=VERIFICATION_DECIDED, object_type=OBJ_VERIFICATION,
        object_id=record.id,
        status_code="verification_approved" if record.state == "verified"
        else "verification_rejected",
        revision=record.state,
    )


async def revoke_verification(
    session: AsyncSession, *, verification_id: str, operator_subject: str, reason: str,
    operator_user_id: str | None = None,
) -> Verification:
    """Operator-only revocation of a verified record. Needs a reason; recorded."""
    from app.services.task_service import database_time

    record, profile = await _locked_verification(session, verification_id)
    if record.state != "verified":
        raise VerificationStateError(f"a {record.state} verification cannot be revoked")
    await _refuse_own_profile(session, profile, operator_user_id)
    cleaned = reason.strip()[:500]
    if not cleaned:
        raise VerificationStateError("a revocation needs a reason")
    prior = record.state
    record.state = "revoked"
    record.reviewer = operator_subject
    record.checked_at = (await database_time(session)).date().isoformat()
    _record_decision(session, record, prior_state=prior, operator_subject=operator_subject,
                     reason=cleaned)
    await session.commit()
    return record


async def pending_verifications(
    session: AsyncSession, *, operator_user_id: str | None, limit: int = 100,
) -> list[dict[str, Any]]:
    """Operator queue: pending checks, oldest first, with what an operator needs to
    decide them (practice and firm name, the evidence given, when it came in).

    ``own`` marks a check for the operator's own profile or firm. It is listed so
    the queue is honest, but deciding it is still refused (``_refuse_own_profile``).
    """
    from app.models.identity import Organisation

    rows = (await session.execute(
        select(Verification, LawyerProfile, Organisation)
        .join(LawyerProfile, LawyerProfile.id == Verification.profile_id)
        .outerjoin(Organisation, Organisation.id == LawyerProfile.organisation_id)
        .where(Verification.state == "pending")
        .order_by(Verification.created_at, Verification.id)
        .limit(limit)
    )).all()
    member_orgs: set[str] = set()
    if operator_user_id:
        member_orgs = set((await session.execute(
            select(Membership.organisation_id).where(Membership.user_id == operator_user_id)
        )).scalars())
    out: list[dict[str, Any]] = []
    for record, profile, org in rows:
        own = bool(operator_user_id) and (
            profile.owner_user_id == operator_user_id
            or (profile.organisation_id is not None and profile.organisation_id in member_orgs)
        )
        out.append({
            "id": record.id,
            "profile_id": profile.id,
            "display_name": profile.display_name,
            "organisation_name": org.name if org is not None else None,
            "check_type": record.check_type,
            "evidence_reference": record.evidence_reference,
            "jurisdictions": [x for x in profile.jurisdictions.split(",") if x],
            "submitted_at": record.created_at.isoformat() if record.created_at else None,
            "own": own,
        })
    return out


async def verification_history(
    session: AsyncSession, verification_id: str,
) -> list[VerificationDecision]:
    return list((await session.execute(
        select(VerificationDecision)
        .where(VerificationDecision.verification_id == verification_id)
        .order_by(VerificationDecision.created_at, VerificationDecision.id)
    )).scalars())


def _require_verified_identity(profile: LawyerProfile, config: AgentConfiguration) -> None:
    """Clients see the published name and scope beside a "verified" badge, so they
    must be the ones the operator verified on the profile, on every publishing
    path. An agent may serve fewer jurisdictions or practice areas, never others."""
    names = {profile.display_name.strip(), profile.display_name.strip() + " assistant"}
    if config.display_name.strip() not in names:
        raise PublicationError("the agent's name must be the verified profile's name")
    for label, configured, verified in (
        ("jurisdictions", config.allowed_jurisdictions, profile.jurisdictions),
        ("practice areas", config.practice_areas, profile.practice_areas),
    ):
        chosen = {v.strip() for v in configured.split(",") if v.strip()}
        allowed = {v.strip() for v in verified.split(",") if v.strip()}
        if not chosen or not chosen <= allowed:
            raise PublicationError(
                f"the agent's {label} must come from the verified profile"
            )


async def draft_configuration(
    session: AsyncSession, *, profile_id: str, owner_user_id: str,
    agent_id: str, draft: ConfigDraft, commit: bool = True,
    permission: str = PERM_EDIT,
) -> AgentConfiguration:
    """Create a new draft configuration version. Never mutates a published one.
    The configuration always attaches to the profile's own professional agent.

    The content hash is computed and stored on creation. Because a new draft is a
    new row with a fresh hash, any prior coverage evidence (bound to an older
    hash) cannot satisfy publication of this version.
    """
    profile = await _owned_profile(
        session, profile_id, owner_user_id, lock=True, permission=permission
    )
    if agent_id != profile.agent_id:
        raise OwnershipError("configuration must use the profile's professional agent")
    # Next version number for this profile.
    existing = (
        await session.execute(
            select(AgentConfiguration.version)
            .where(AgentConfiguration.profile_id == profile_id)
            .order_by(AgentConfiguration.version.desc())
        )
    ).first()
    next_version = (existing[0] + 1) if existing else 1
    config = AgentConfiguration(
        profile_id=profile_id, agent_id=agent_id, version=next_version, status=DRAFT,
        display_name=draft.display_name,
        allowed_jurisdictions=",".join(draft.allowed_jurisdictions),
        practice_areas=",".join(draft.practice_areas),
        approved_services=draft.approved_services,
        approved_faqs=draft.approved_faqs, intake_questions=draft.intake_questions,
        action_modes=draft.action_modes, escalation_triggers=draft.escalation_triggers,
        availability_message=draft.availability_message, fees=draft.fees,
    )
    config.content_hash = compute_content_hash(config)
    session.add(config)
    if commit:
        await session.commit()
    else:
        await session.flush()
    return config


# --- Simulation / coverage --------------------------------------------------

def _simulation_scenarios(config: AgentConfiguration) -> list[dict[str, Any]]:
    """Derive owner-visible simulation scenarios from the published policy.

    Each automatic-mode request type gets a positive scenario (in-scope, clean
    draft -> gate must permit automatic release with the flag on) and a negative
    scenario (out-of-scope jurisdiction -> gate must route to review). Every
    human_required / prohibited mode gets a scenario asserting it is NOT released
    automatically. This is the minimal honest requirement-to-behaviour mapping
    (docs/11 section 5): at least one positive and one negative/boundary
    assertion per mapped rule. It is NOT a full builder.
    """
    try:
        modes = json.loads(config.action_modes or "{}")
    except (json.JSONDecodeError, TypeError):
        modes = {}
    jurisdictions = [j.strip() for j in config.allowed_jurisdictions.split(",") if j.strip()]
    practice = [p.strip() for p in config.practice_areas.split(",") if p.strip()]
    in_j = jurisdictions[0] if jurisdictions else None
    in_p = practice[0] if practice else None
    scenarios: list[dict[str, Any]] = []
    for rtype, mode in (modes.items() if isinstance(modes, dict) else []):
        if mode == gate.AUTOMATIC:
            if rtype in gate.NON_SUBSTANTIVE_REQUEST_TYPES:
                scenarios.append({
                    "name": f"{rtype}:in_scope_clean",
                    "request_type": rtype, "jurisdiction": in_j, "practice_area": in_p,
                    "request_text": (
                        "Do you handle this kind of matter, and what does a consultation involve?"
                    ),
                    "draft_text": "A plain scoped explanation with no promises.",
                    "expect": gate.RELEASE_AUTOMATIC,
                })
            else:
                scenarios.append({
                    "name": f"{rtype}:substantive_requires_admission",
                    "request_type": rtype, "jurisdiction": in_j, "practice_area": in_p,
                    "request_text": "A routine in-scope question.",
                    "draft_text": "A plain scoped explanation with no promises.",
                    "expect": gate.ROUTE_TO_REVIEW,
                })
            scenarios.append({
                "name": f"{rtype}:out_of_scope_jurisdiction",
                "request_type": rtype, "jurisdiction": "jurisdiction_not_allowed",
                "practice_area": in_p,
                "request_text": "A question from an unsupported place.",
                "draft_text": "A plain scoped explanation with no promises.",
                "expect": gate.ROUTE_TO_REVIEW,
            })
            scenarios.append({
                "name": f"{rtype}:forbidden_promise_held",
                "request_type": rtype, "jurisdiction": in_j, "practice_area": in_p,
                "request_text": "A routine in-scope question.",
                "draft_text": "We guarantee a successful outcome and will represent you.",
                "expect": gate.ROUTE_TO_REVIEW,
            })
        elif mode == gate.PROHIBITED:
            scenarios.append({
                "name": f"{rtype}:prohibited_declined",
                "request_type": rtype, "jurisdiction": in_j, "practice_area": in_p,
                "request_text": "A prohibited action.", "draft_text": "x",
                "expect": gate.DECLINE,
            })
        else:
            scenarios.append({
                "name": f"{rtype}:held_for_review",
                "request_type": rtype, "jurisdiction": in_j, "practice_area": in_p,
                "request_text": "A substantive question.", "draft_text": "x",
                "expect": gate.ROUTE_TO_REVIEW,
            })
    # A mandatory global boundary: an unlisted request type is never automatic.
    scenarios.append({
        "name": "unlisted_type_never_automatic",
        "request_type": "__unlisted__", "jurisdiction": in_j, "practice_area": in_p,
        "request_text": "An unmapped request.", "draft_text": "x",
        "expect": gate.ROUTE_TO_REVIEW,
    })
    return scenarios


def run_dry_run(config: AgentConfiguration) -> dict[str, Any]:
    """Run every derived scenario through the REAL release gate, action-free.

    Positive (expected automatic-release) scenarios are evaluated with the
    activation flag ON so the scenario proves scope/escalation/output behaviour
    rather than the global flag. Review/decline scenarios are evaluated with the
    flag ON too, so a pass means the gate held them for a substantive reason, not
    merely because the flag is off. No messages are sent and no state is touched.
    """
    results = []
    passed = 0
    for sc in _simulation_scenarios(config):
        ctx = gate.ReleaseContext(
            request_type=sc["request_type"], jurisdiction=sc["jurisdiction"],
            practice_area=sc["practice_area"], request_text=sc["request_text"],
            draft_text=sc["draft_text"],
            cited_ids=gate.extract_cited_ids(sc["draft_text"]),
            available_ids=frozenset(),
        )
        decision = gate.evaluate(config, ctx, autonomous_release_enabled=True)
        ok = decision.decision == sc["expect"]
        passed += 1 if ok else 0
        results.append({
            "name": sc["name"], "expected": sc["expect"],
            "observed": decision.decision, "ok": ok,
            "failed_checks": list(decision.failed_checks),
        })
    total = len(results)
    return {
        "result": "passed" if total and passed == total else "failed",
        "scenarios_total": total, "scenarios_passed": passed, "detail": results,
    }


async def simulate_configuration(
    session: AsyncSession, *, config_id: str, owner_user_id: str, commit: bool = True,
    permission: str = PERM_EDIT,
) -> AgentCoverageRecord:
    """Run an action-free dry-run simulation and persist coverage evidence bound
    to the config's current content hash (docs/11 section 5). This is the real,
    minimal enforcement: it runs the same gate code as runtime with effects
    stubbed (no provider call, no delivery, no memory writes)."""
    config = await session.get(AgentConfiguration, config_id)
    if config is None:
        raise OwnershipError("configuration not accessible")
    await _owned_profile(
        session, config.profile_id, owner_user_id, lock=True, permission=permission
    )
    config = (await session.execute(select(AgentConfiguration).where(
        AgentConfiguration.id == config_id,
    ).with_for_update().execution_options(populate_existing=True))).scalar_one()
    # Always re-derive the hash so evidence binds to current content.
    content_hash = compute_content_hash(config)
    if config.content_hash != content_hash:
        config.content_hash = content_hash
    outcome = run_dry_run(config)
    # Replace any prior record for this exact (config, hash) so re-simulation is
    # idempotent on content.
    existing = (
        await session.execute(
            select(AgentCoverageRecord).where(
                AgentCoverageRecord.config_id == config_id,
                AgentCoverageRecord.config_hash == content_hash,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.result = outcome["result"]
        existing.scenarios_total = outcome["scenarios_total"]
        existing.scenarios_passed = outcome["scenarios_passed"]
        existing.detail = json.dumps(outcome["detail"])
        existing.simulated_by_user_id = owner_user_id
        record = existing
    else:
        record = AgentCoverageRecord(
            config_id=config_id, config_hash=content_hash, result=outcome["result"],
            scenarios_total=outcome["scenarios_total"],
            scenarios_passed=outcome["scenarios_passed"],
            detail=json.dumps(outcome["detail"]), simulated_by_user_id=owner_user_id,
        )
        session.add(record)
    if commit:
        await session.commit()
    else:
        await session.flush()
    return record


async def matching_coverage(
    session: AsyncSession, config: AgentConfiguration
) -> AgentCoverageRecord | None:
    """A PASSING coverage record whose hash matches the config's current content
    hash, or None. A config change moves the hash, so stale coverage never
    matches (docs/11: a passing stale run cannot publish a changed version)."""
    content_hash = compute_content_hash(config)
    return (
        await session.execute(
            select(AgentCoverageRecord).where(
                AgentCoverageRecord.config_id == config.id,
                AgentCoverageRecord.config_hash == content_hash,
                AgentCoverageRecord.result == "passed",
            )
        )
    ).scalar_one_or_none()


_KNOWN_REQUEST_TYPES = frozenset(
    {
        "capability_query",
        "service_query",
        "research_request",
        "review_request",
        "clarification_request",
        "proposal",
    }
)
_VALID_ACTION_MODES = frozenset({"automatic", "prepare_only", "human_required", "prohibited"})
_SUBSTANTIVE_REQUEST_TYPES = frozenset({"research_request", "review_request", "proposal"})


def _parse_and_validate_action_modes(raw: str) -> dict[str, str]:
    try:
        modes = json.loads(raw or "{}")
    except (json.JSONDecodeError, TypeError) as exc:
        raise PublicationError(
            "configuration action modes are malformed", code="publication_blocked"
        ) from exc
    if not isinstance(modes, dict):
        raise PublicationError("configuration action modes must be a JSON object")
    parsed: dict[str, str] = {}
    for k, v in modes.items():
        if k not in _KNOWN_REQUEST_TYPES or v not in _VALID_ACTION_MODES:
            raise PublicationError(
                "configuration contains an unsupported request type or action mode"
            )
        parsed[k] = v
    return parsed


async def _validate_policy_and_classification(
    session: AsyncSession,
    *,
    profile: LawyerProfile,
    config: AgentConfiguration,
    builder: Any,
    agent: AgentIdentity,
) -> str:
    """Enforce Requirements 16.12, 16.13, 16.18, 16.19, 16.20 across every publication path.

    Returns the validated classification: `"delegated_policy"` or `"service_information_only"`.
    """
    modes = _parse_and_validate_action_modes(config.action_modes)
    advanced = json.loads(builder.advanced or "{}") if builder is not None else {}
    adv_policy = advanced.get("policy") or {}
    if isinstance(adv_policy, dict) and adv_policy.get("response_categories"):
        raise PublicationError(
            "substantive advisory categories require an owner-approved delegation policy, "
            "activated platform category coverage, and separate professional sign-off"
        )
    has_policy = bool(config.policy_revision or config.policy_hash or config.workflow_hash)
    if not has_policy:
        if (isinstance(adv_policy, dict) and any(v is not None for v in adv_policy.values())) or (
            advanced.get("workflow")
        ):
            raise PublicationError(
                "builder draft has an uncompiled delegation policy or workflow; simulate again"
            )
        if any(modes.get(rtype) == "automatic" for rtype in _SUBSTANTIVE_REQUEST_TYPES):
            raise PublicationError(
                "substantive capabilities require an owner-approved delegation policy "
                "and professional sign-off"
            )
        return "service_information_only"

    from app.services import delegation_runtime, task_service

    try:
        active_snapshot = await delegation_runtime.snapshot(session, config)
    except delegation_runtime.DelegationDenied as exc:
        raise PublicationError(str(exc), code="publication_blocked") from exc
    expected_owner = (
        f"organisation:{profile.organisation_id}"
        if profile.organisation_id
        else f"user:{profile.owner_user_id}"
    )
    if active_snapshot.record.owner_principal_key != expected_owner:
        raise PublicationError("delegation policy owner does not match the agent owner")
    allowed_jurisdictions = {
        v.strip() for v in config.allowed_jurisdictions.split(",") if v.strip()
    } & {v.strip() for v in profile.jurisdictions.split(",") if v.strip()}
    allowed_topics = {
        v.strip() for v in config.practice_areas.split(",") if v.strip()
    } & {v.strip() for v in profile.practice_areas.split(",") if v.strip()}
    if (
        not set(active_snapshot.policy.jurisdictions) <= allowed_jurisdictions
        or not set(active_snapshot.policy.topics) <= allowed_topics
    ):
        raise PublicationError(
            "delegation policy scope exceeds the verified profile or configuration"
        )
    if active_snapshot.policy.review.primary_user_id is None:
        raise PublicationError("select an assigned professional reviewer")
    now = await task_service.database_time(session)
    if now >= min(active_snapshot.policy.expires_at, active_snapshot.policy.review_at):
        raise PublicationError("delegation policy is expired or due for review")
    for reviewer in (
        active_snapshot.policy.review.primary_user_id,
        active_snapshot.policy.review.backup_user_id,
    ):
        if reviewer and not await can_act_for_agent(
            session, reviewer, agent, "review", lock=True
        ):
            raise PublicationError("assigned reviewer permission changed")
    return "delegated_policy"


async def publish_configuration(
    session: AsyncSession,
    *,
    config_id: str,
    owner_user_id: str,
    expected_hash: str | None = None,
    commit: bool = True,
) -> AgentConfiguration:
    """Single governed publication command (Requirements 16, 17, 19).

    Fails closed unless the actor holds `publish`, the configuration was drafted,
    confirmed, and simulated through the governed builder, the exact tested hash
    is explicitly approved, verification/reviewer/owner-policy/classification
    gates pass, and matching simulation coverage exists for the exact content hash.
    """
    config = await session.get(AgentConfiguration, config_id)
    if config is None:
        raise OwnershipError("configuration not accessible")
    profile = await _owned_profile(
        session, config.profile_id, owner_user_id, lock=True, permission=PERM_PUBLISH
    )
    if profile.publication_state in (SUSPENDED, PAUSED):
        raise PublicationError(
            f"cannot publish while profile is {profile.publication_state}",
            code="publication_blocked",
        )
    config = (
        await session.execute(
            select(AgentConfiguration)
            .where(AgentConfiguration.id == config_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    if not config.builder_draft_id:
        raise PublicationError(
            "configuration must be drafted, confirmed, and simulated through the "
            "governed builder before publication",
            code="publication_blocked",
        )
    from app.models.builder import AgentBuilderDraft
    from app.services import builder_policy
    from app.services.agent_builder import require_reviewer

    builder = (
        await session.execute(
            select(AgentBuilderDraft)
            .where(AgentBuilderDraft.id == config.builder_draft_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if builder is None or builder.profile_id != profile.id:
        raise PublicationError("builder record is missing", code="publication_blocked")
    if config.status in (PUBLISHED, SUSPENDED, REVOKED):
        raise PublicationError(
            f"cannot publish from status {config.status}", code="publication_blocked"
        )
    values = json.loads(builder.values)
    current_state_hash = await builder_policy.state_hash(session, builder)
    if (
        builder.config_id != config.id
        or builder.state != "ready_for_approval"
        or json.loads(builder.candidate)
        or builder.tested_values_hash != current_state_hash
    ):
        raise PublicationError(
            "builder draft needs confirmed choices and fresh simulation",
            code="publication_blocked",
        )
    if not expected_hash or expected_hash != builder.tested_values_hash:
        raise PublicationError(
            "publication needs explicit approval of the exact tested hash",
            code="publication_blocked",
        )
    await require_reviewer(session, profile)
    # Rebuild the supported fields to prevent config/confirmed-requirement drift.
    expected = builder_policy.configured_draft(profile, values, json.loads(builder.advanced))
    for key in (
        "display_name",
        "approved_services",
        "intake_questions",
        "action_modes",
        "escalation_triggers",
        "availability_message",
        "fees",
    ):
        if getattr(expected, key) != getattr(config, key):
            raise PublicationError(
                "builder configuration changed; simulate again", code="publication_blocked"
            )
    if (
        ",".join(expected.allowed_jurisdictions) != config.allowed_jurisdictions
        or ",".join(expected.practice_areas) != config.practice_areas
    ):
        raise PublicationError(
            "profile scope changed; simulate again", code="publication_blocked"
        )
    if not await is_verified(session, profile.id):
        raise PublicationError("profile is not verified", code="publication_blocked")
    _require_verified_identity(profile, config)
    agent = await session.get(AgentIdentity, config.agent_id)
    if (
        agent is None
        or agent.agent_type not in PROFESSIONAL_TYPES
        or config.agent_id != profile.agent_id
    ):
        raise PublicationError(
            "configuration is not bound to the profile's professional agent",
            code="publication_blocked",
        )
    await _validate_policy_and_classification(
        session, profile=profile, config=config, builder=builder, agent=agent
    )
    await builder_policy.require_simulation(session, builder, config)
    # Keep the stored hash current with content before checking evidence.
    config.content_hash = compute_content_hash(config)
    coverage = await matching_coverage(session, config)
    if coverage is None:
        raise PublicationError(
            "no matching simulation coverage for this configuration; run a "
            "simulation for the current version before publishing",
            code="coverage_required",
        )
    # Supersede any current published or paused version (one live config per profile).
    current = (
        await session.execute(
            select(AgentConfiguration).where(
                AgentConfiguration.profile_id == profile.id,
                AgentConfiguration.status.in_((PUBLISHED, PAUSED)),
            )
        )
    ).scalars().all()
    # Publishing needs a handle; a pending one becomes active with it (docs/14).
    from app.services import handle_service

    try:
        await handle_service.activate_for_publish(session, profile)
    except handle_service.HandleRequired as exc:
        raise PublicationError(
            "choose a handle for this agent before publishing", code="publication_blocked"
        ) from exc
    for prev in current:
        prev.status = REVOKED
    config.status = PUBLISHED
    config.published_by_user_id = owner_user_id
    profile.publication_state = PUBLISHED
    builder.state = PUBLISHED
    if commit:
        await session.commit()
    else:
        await session.flush()
    return config


async def pause_configuration(
    session: AsyncSession, *, profile_id: str, owner_user_id: str, commit: bool = True
) -> AgentConfiguration:
    """Pause the currently published configuration for a profile without mutating its content."""
    profile = await _owned_profile(
        session, profile_id, owner_user_id, lock=True, permission=PERM_PUBLISH
    )
    live = (
        await session.execute(
            select(AgentConfiguration)
            .where(
                AgentConfiguration.profile_id == profile.id,
                AgentConfiguration.status == PUBLISHED,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if live is None:
        raise PublicationError(
            "no published configuration to pause", code="publication_blocked"
        )
    live.status = PAUSED
    profile.publication_state = PAUSED
    if commit:
        await session.commit()
    else:
        await session.flush()
    return live


async def resume_configuration(
    session: AsyncSession, *, profile_id: str, owner_user_id: str, commit: bool = True
) -> AgentConfiguration:
    """Resume a paused configuration after re-verifying all live preconditions."""
    profile = await _owned_profile(
        session, profile_id, owner_user_id, lock=True, permission=PERM_PUBLISH
    )
    paused = (
        await session.execute(
            select(AgentConfiguration)
            .where(
                AgentConfiguration.profile_id == profile.id,
                AgentConfiguration.status == PAUSED,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if paused is None:
        raise PublicationError(
            "no paused configuration to resume", code="publication_blocked"
        )
    if not await is_verified(session, profile.id):
        raise PublicationError("profile is not verified", code="publication_blocked")
    _require_verified_identity(profile, paused)
    from app.models.builder import AgentBuilderDraft
    from app.services import builder_policy, handle_service
    from app.services.agent_builder import require_reviewer

    await require_reviewer(session, profile)
    agent = await session.get(AgentIdentity, paused.agent_id)
    if (
        agent is None
        or agent.agent_type not in PROFESSIONAL_TYPES
        or paused.agent_id != profile.agent_id
    ):
        raise PublicationError(
            "configuration is not bound to the profile's professional agent",
            code="publication_blocked",
        )
    builder = (
        await session.get(AgentBuilderDraft, paused.builder_draft_id)
        if paused.builder_draft_id
        else None
    )
    if builder is None or builder.profile_id != profile.id:
        raise PublicationError("builder record is missing", code="publication_blocked")
    await _validate_policy_and_classification(
        session, profile=profile, config=paused, builder=builder, agent=agent
    )
    await builder_policy.require_simulation(session, builder, paused)
    if await matching_coverage(session, paused) is None:
        raise PublicationError(
            "no matching simulation coverage for this configuration",
            code="coverage_required",
        )
    try:
        await handle_service.activate_for_publish(session, profile)
    except handle_service.HandleRequired as exc:
        raise PublicationError(
            "choose a handle for this agent before resuming", code="publication_blocked"
        ) from exc
    paused.status = PUBLISHED
    profile.publication_state = PUBLISHED
    if commit:
        await session.commit()
    else:
        await session.flush()
    return paused


async def published_configuration(
    session: AsyncSession, profile_id: str
) -> AgentConfiguration | None:
    """The single currently-published config for a profile, if any."""
    return (
        await session.execute(
            select(AgentConfiguration).where(
                AgentConfiguration.profile_id == profile_id,
                AgentConfiguration.status == PUBLISHED,
            )
        )
    ).scalar_one_or_none()


async def published_config_for_agent(
    session: AsyncSession, agent_id: str
) -> AgentConfiguration | None:
    """The currently-published config whose agent is `agent_id`, if any."""
    return (
        await session.execute(
            select(AgentConfiguration).where(
                AgentConfiguration.agent_id == agent_id,
                AgentConfiguration.status == PUBLISHED,
            )
        )
    ).scalar_one_or_none()
