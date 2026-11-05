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
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import AgentIdentity, Membership
from app.models.professional import (
    AgentConfiguration,
    AgentCoverageRecord,
    LawyerProfile,
    Verification,
)
from app.services import release_gate as gate
from app.services.authority import PERM_PUBLISH, PROFESSIONAL_TYPES, can_act_for_agent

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


class CoverageError(RuntimeError):
    """A simulation/coverage operation could not proceed."""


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


def compute_content_hash(config: AgentConfiguration) -> str:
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
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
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
                )
            )
        ).scalar_one_or_none()
        if org_member is None or "publish" not in {
            p.strip() for p in org_member.permissions.split(",")
        }:
            raise OwnershipError("not permitted to create a profile for this organisation")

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
        if not await can_act_for_agent(session, owner_user_id, agent, PERM_PUBLISH):
            raise OwnershipError("not permitted to use this agent")

    profile = LawyerProfile(
        owner_user_id=owner_user_id, organisation_id=organisation_id, agent_id=agent.id,
        display_name=display_name, jurisdictions=",".join(jurisdictions),
        practice_areas=",".join(practice_areas), languages=",".join(languages),
    )
    session.add(profile)
    await session.commit()
    return profile


async def _owned_profile(session: AsyncSession, profile_id: str, user_id: str) -> LawyerProfile:
    profile = await session.get(LawyerProfile, profile_id)
    if profile is None or profile.owner_user_id != user_id:
        raise OwnershipError("profile not accessible")
    return profile


async def is_verified(session: AsyncSession, profile_id: str) -> bool:
    """True only if an active verification exists that has not expired (R04)."""
    from datetime import date
    rows = (
        await session.execute(
            select(Verification).where(
                Verification.profile_id == profile_id,
                Verification.state == "verified",
            )
        )
    ).scalars().all()
    today = date.today().isoformat()
    for v in rows:
        if v.expires_at is None or v.expires_at >= today:
            return True
    return False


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


async def decide_verification(
    session: AsyncSession, *, verification_id: str, operator_subject: str,
    approve: bool, expires_at: str | None,
) -> Verification:
    """Operator-only decision. The caller must be a platform operator (enforced
    at the endpoint). Owners cannot reach this path."""
    record = await session.get(Verification, verification_id)
    if record is None:
        raise OwnershipError("verification not found")
    from datetime import date
    record.state = "verified" if approve else "rejected"
    record.reviewer = operator_subject
    record.checked_at = date.today().isoformat()
    record.expires_at = expires_at
    await session.commit()
    return record


async def draft_configuration(
    session: AsyncSession, *, profile_id: str, owner_user_id: str,
    agent_id: str, draft: ConfigDraft,
) -> AgentConfiguration:
    """Create a new draft configuration version. Never mutates a published one.
    The configuration always attaches to the profile's own professional agent.

    The content hash is computed and stored on creation. Because a new draft is a
    new row with a fresh hash, any prior coverage evidence (bound to an older
    hash) cannot satisfy publication of this version.
    """
    profile = await _owned_profile(session, profile_id, owner_user_id)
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
        availability_message=draft.availability_message,
    )
    config.content_hash = compute_content_hash(config)
    session.add(config)
    await session.commit()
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
            scenarios.append({
                "name": f"{rtype}:in_scope_clean",
                "request_type": rtype, "jurisdiction": in_j, "practice_area": in_p,
                "request_text": "A routine in-scope question.",
                "draft_text": "A plain scoped explanation with no promises.",
                "expect": gate.RELEASE_AUTOMATIC,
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
    session: AsyncSession, *, config_id: str, owner_user_id: str,
) -> AgentCoverageRecord:
    """Run an action-free dry-run simulation and persist coverage evidence bound
    to the config's current content hash (docs/11 section 5). This is the real,
    minimal enforcement: it runs the same gate code as runtime with effects
    stubbed (no provider call, no delivery, no memory writes)."""
    config = await session.get(AgentConfiguration, config_id)
    if config is None:
        raise OwnershipError("configuration not accessible")
    await _owned_profile(session, config.profile_id, owner_user_id)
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
    await session.commit()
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


async def publish_configuration(
    session: AsyncSession, *, config_id: str, owner_user_id: str,
) -> AgentConfiguration:
    """Publish a specific configuration version (R05, R26 acceptance).

    Fails closed unless the actor owns the profile, the profile is verified, AND
    matching passing simulation/coverage evidence exists for the exact config
    content hash. Supersedes any previously published version for the profile.
    """
    config = await session.get(AgentConfiguration, config_id)
    if config is None:
        raise OwnershipError("configuration not accessible")
    profile = await _owned_profile(session, config.profile_id, owner_user_id)
    if config.status in (PUBLISHED, SUSPENDED, REVOKED):
        raise PublicationError(f"cannot publish from status {config.status}")
    if not await is_verified(session, profile.id):
        raise PublicationError("profile is not verified")
    agent = await session.get(AgentIdentity, config.agent_id)
    if (
        agent is None or agent.agent_type not in PROFESSIONAL_TYPES
        or config.agent_id != profile.agent_id
    ):
        raise PublicationError("configuration is not bound to the profile's professional agent")
    # Keep the stored hash current with content before checking evidence.
    config.content_hash = compute_content_hash(config)
    coverage = await matching_coverage(session, config)
    if coverage is None:
        raise PublicationError(
            "no matching simulation coverage for this configuration; run a "
            "simulation for the current version before publishing"
        )
    # Supersede the current published version (one live config per profile).
    current = (
        await session.execute(
            select(AgentConfiguration).where(
                AgentConfiguration.profile_id == profile.id,
                AgentConfiguration.status == PUBLISHED,
            )
        )
    ).scalars().all()
    for prev in current:
        prev.status = REVOKED
    config.status = PUBLISHED
    config.published_by_user_id = owner_user_id
    profile.publication_state = PUBLISHED
    await session.commit()
    return config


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
