"""Service layer for M8 firm-owned specialist legal agents.

Implements:
- Platform-supplied capability versioning with SHA-256 component hashing (refuses external/firm).
- Provisioning one LegalAgentInstance per (verified published principal, task_type).
- Strict (owner_principal_id, task_type) resolver immune to prompt/document text.
- Firm pause/resume per instance and operator suspension per capability or task type.
- Inherited-authority intersection gate (platform ∩ enabled scope ∩ delegation policy ∩
  client authority ∩ current screening & exact SubstantiveConsent ∩ work order limits;
  never wider than professional agent; later broader policy never enlarges a running order).
- Context-by-reference resolution & SHA-256 manifest recording (denies cross-matter,
  cross-firm, personal-memory, unapproved practice knowledge, and unscreened uploads).
- Idempotent work-order submission creating one child DurableTask (max_delegation_depth=0),
  bounded clarifications, cancel/pause propagation, and late-result inert archival.
- Invalidation-on-change for derived work products and live freshness verification.
- Pure-stdlib OOXML tracked-change DOCX export (<w:ins>, <w:del>, comments).
"""
from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from xml.sax.saxutils import escape as xml_escape
from xml.sax.saxutils import quoteattr as xml_quoteattr

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.documents import (
    ContractSetVersion,
    DocumentReadingVersion,
    PrivateDocument,
    PrivateDocumentVersion,
)
from app.models.durable import DurableTask
from app.models.identity import AgentIdentity
from app.models.inquiry import Fact, Inquiry
from app.models.legal_agents import (
    INITIAL_TASK_TYPES,
    LEGAL_AGENT_TYPE,
    TASK_TYPE_LABELS,
    WORK_ORDER_IN_FLIGHT_STATES,
    WORK_ORDER_TERMINAL_STATES,
    WORK_PRODUCT_STATUSES,
    LegalAgentCapabilityVersion,
    LegalAgentInstance,
    LegalTaskTypeVersion,
    LegalWorkOrder,
    LegalWorkOrderRevision,
    LegalWorkProduct,
)
from app.models.network import AgentMandate
from app.models.professional import AgentConfiguration, LawyerProfile
from app.models.screening import CLEARED, ConflictScreening, SubstantiveConsent
from app.research.pipeline_identity import deployed_identity
from app.services import professional_service, release_lifecycle, screening, task_service
from app.services.authority import (
    PERM_EDIT,
    PERM_PUBLISH,
    PERM_REVIEW,
    agents_user_can_act_for,
    can_act_for_agent,
    can_act_for_principal,
    format_org_principal,
    format_user_principal,
)
from app.services.durable_step import hash_payload

DEFAULT_CAPABILITY_VERSION_KEY = "platform-legal-v1"
# Who produced a work product's body (see complete_work_order).
PREPARED_BY_AGENT = "legal_agent_runner"
PREPARED_BY_PERSON = "person"
HUMAN_AUTHORED_LIMIT = "prepared_by_a_person_not_a_legal_agent"
FORBIDDEN_CONTEXT_KEYS = frozenset(
    {
        "raw_text",
        "document_text",
        "fact_values",
        "copied_context",
        "message_narrative",
    }
)
FORBIDDEN_MEMORY_KEYS = frozenset(
    {
        "personal_memory_ids",
        "memory_item_ids",
        "agent_memory_ids",
        "personal_agent_memory",
    }
)

# --------------------------------------------------------------------------- errors


class LegalAgentError(RuntimeError):
    """Base error for legal-agent domain operations."""

    def __init__(self, message: str, *, code: str = "legal_agent_error") -> None:
        super().__init__(message)
        self.code = code


class LegalAgentAccessError(LegalAgentError):
    """Caller lacks firm/owner access; API maps to 404 to prevent enumeration."""

    def __init__(self, message: str = "Resource not accessible") -> None:
        super().__init__(message, code="not_found")


class LegalAgentCapabilityError(LegalAgentError):
    """Capability version is invalid or not platform-supplied."""

    def __init__(self, message: str, *, code: str = "invalid_capability") -> None:
        super().__init__(message, code=code)


class LegalAgentEligibilityError(LegalAgentError):
    """Caller is not an eligible verified, published, unsuspended professional."""

    def __init__(self, message: str, *, code: str = "caller_not_eligible") -> None:
        super().__init__(message, code=code)


class LegalAgentUnsupportedTaskTypeError(LegalAgentError):
    """Task type is unknown or does not match the receiving legal agent instance."""

    def __init__(self, message: str = "Task type is not supported by this legal agent") -> None:
        super().__init__(message, code="unsupported_task_type")


class LegalAgentCoverageGapError(LegalAgentError):
    """Requested task type/scope is not enabled on the capability version."""

    def __init__(self, message: str = "Task type is not enabled for this scope") -> None:
        super().__init__(message, code="unsupported_scope")


class LegalAgentSuspendedError(LegalAgentError):
    """Legal agent instance, task type, or capability version is paused or suspended."""

    def __init__(self, message: str = "Legal agent or capability is paused or suspended") -> None:
        super().__init__(message, code="suspended")


class LegalAgentAuthorityError(LegalAgentError):
    """Inherited-authority intersection denied the attempted step or assignment."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "authority_missing",
        reasons: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message, code=code)
        self.reasons = reasons


class LegalAgentScopeError(LegalAgentError):
    """Input reference scope violates matter/firm isolation or reference-only rules."""

    def __init__(self, message: str, *, code: str = "input_unavailable") -> None:
        super().__init__(message, code=code)


class LegalAgentChannelError(LegalAgentError):
    """Attempted message violates legal-agent no-client-channel isolation."""

    def __init__(self, message: str = "Legal agents have no client-facing channel") -> None:
        super().__init__(message, code="no_client_channel")


class LegalWorkOrderConflictError(LegalAgentError):
    """Idempotency or state conflict on a legal work order or work product."""

    def __init__(self, message: str, *, code: str = "work_order_conflict") -> None:
        super().__init__(message, code=code)


# --------------------------------------------------------------------------- helpers


def compute_capability_hash(
    *,
    model_version: str,
    prompts_version: str,
    validators_version: str,
    retrieval_version: str,
    extraction_version: str,
    orchestration_version: str,
) -> str:
    """Deterministic SHA-256 hash over the 6 capability component digests.

    The components come from `app.research.pipeline_identity`, so the result
    equals the deployed pipeline hash when the version matches deployed code.
    """
    return hash_payload(
        {
            "model_version": model_version,
            "prompts_version": prompts_version,
            "validators_version": validators_version,
            "retrieval_version": retrieval_version,
            "extraction_version": extraction_version,
            "orchestration_version": orchestration_version,
        }
    )


def _require_deployed_capability(cap: LegalAgentCapabilityVersion) -> None:
    """Refuse a capability version whose hash is not the code now deployed.

    Evaluation and enablement are bound to one exact pipeline. When prompts,
    validators, retrieval, orchestration or models change, the version must be
    registered, evaluated and enabled again rather than silently run new code.
    """
    if cap.component_hash != deployed_identity().pipeline_hash:
        raise LegalAgentCapabilityError(
            f"Capability version '{cap.version_key}' does not match the deployed pipeline; "
            "register, evaluate and enable the deployed version instead.",
            code="capability_not_deployed",
        )


def owner_principal_id_for_profile(profile: LawyerProfile) -> str:
    """Canonical accountable principal key for a solo lawyer or firm profile."""
    if profile.organisation_id:
        return format_org_principal(profile.organisation_id, short=True)
    return format_user_principal(profile.owner_user_id)


def _split_csv(value: str | None) -> set[str]:
    if not value:
        return set()
    return {item.strip() for item in value.split(",") if item.strip()}


def _is_fixture_scope(source_scope: str) -> bool:
    lowered = source_scope.strip().lower()
    return (
        not lowered
        or lowered == "fixture"
        or lowered.startswith("fixture")
        or lowered.startswith("test_fixture")
        or "fixture" in lowered
    )


async def _user_firm_principals(
    session: AsyncSession,
    user_id: str,
    *,
    permissions: tuple[str, ...] = (PERM_REVIEW, PERM_EDIT, PERM_PUBLISH),
) -> set[str]:
    """All owner_principal_id keys that `user_id` is authorised to act for."""
    agent_ids: set[str] = set()
    for perm in permissions:
        agent_ids.update(await agents_user_can_act_for(session, user_id, perm))
    if not agent_ids:
        return set()
    agents = list(
        (
            await session.execute(
                select(AgentIdentity).where(AgentIdentity.id.in_(agent_ids))
            )
        ).scalars()
    )
    principals: set[str] = set()
    for agent in agents:
        if agent.owner_org_id:
            principals.add(format_org_principal(agent.owner_org_id, short=True))
        elif agent.owner_user_id:
            principals.add(format_user_principal(agent.owner_user_id))
    return principals


async def _can_act_for_professional_agent(
    session: AsyncSession,
    user_id: str,
    professional_agent_id: str,
    *,
    permissions: tuple[str, ...] = (PERM_REVIEW, PERM_EDIT, PERM_PUBLISH),
) -> bool:
    agent = await session.get(AgentIdentity, professional_agent_id, populate_existing=True)
    if agent is None:
        return False
    for perm in permissions:
        if await can_act_for_agent(session, user_id, agent, perm):
            return True
    return False


async def _can_act_for_owner_principal(
    session: AsyncSession,
    user_id: str,
    owner_principal_id: str,
    *,
    permissions: tuple[str, ...] = (PERM_REVIEW, PERM_EDIT, PERM_PUBLISH),
) -> bool:
    return await can_act_for_principal(
        session,
        user_id,
        owner_principal_id,
        permissions=permissions,
    )


# --------------------------------------------------------------------------- catalogue


async def ensure_catalogue_seeded(
    session: AsyncSession,
) -> tuple[LegalAgentCapabilityVersion, list[LegalTaskTypeVersion]]:
    """Idempotently seed the default platform capability and 6 draft task types.

    All task types start as `draft` and are NEVER seeded as `enabled`.
    """
    cap = (
        await session.execute(
            select(LegalAgentCapabilityVersion).where(
                LegalAgentCapabilityVersion.version_key == DEFAULT_CAPABILITY_VERSION_KEY
            )
        )
    ).scalar_one_or_none()
    if cap is None:
        components = deployed_identity().components()
        cap = LegalAgentCapabilityVersion(
            version_key=DEFAULT_CAPABILITY_VERSION_KEY,
            supplier="platform",
            **components,
            component_hash=compute_capability_hash(**components),
            state="draft",
            evaluation_evidence_refs=[],
        )
        session.add(cap)
        await session.flush()

    existing = {
        row.task_type: row
        for row in (
            await session.execute(
                select(LegalTaskTypeVersion).where(LegalTaskTypeVersion.version == "1")
            )
        ).scalars()
    }
    task_types: list[LegalTaskTypeVersion] = []
    for task_type in INITIAL_TASK_TYPES:
        row = existing.get(task_type)
        if row is None:
            row = LegalTaskTypeVersion(
                task_type=task_type,
                version="1",
                capability_version_id=cap.id,
                state="draft",
                enabled_scopes=[],
                required_inputs=["matter_id", "represented_party", "jurisdiction"],
                allowed_tools=["evidence_adapter", "private_documents", "readings"],
                output_schema="legal-assessment-2",
                validators=["citation_validator", "currentness_validator", "boundary_validator"],
                evaluation_suite_ref=f"LA-suite-{task_type.replace('_', '-')}-v1",
            )
            session.add(row)
            await session.flush()
        task_types.append(row)
    return cap, task_types


async def register_capability_version(
    session: AsyncSession,
    *,
    version_key: str,
    supplier: str = "platform",
    evaluation_evidence_refs: list[str] | None = None,
) -> LegalAgentCapabilityVersion:
    """Register the deployed pipeline as a platform capability version.

    The component versions are content digests of the code this process runs,
    never caller-supplied labels, so a registered hash always names real code.
    Refuses external and firm suppliers.
    """
    if supplier != "platform":
        raise LegalAgentCapabilityError(
            "Only platform-supplied capabilities are accepted; "
            "firm-supplied and external capabilities are refused.",
            code="unsupported_capability_supplier",
        )
    components = deployed_identity().components()
    cap = LegalAgentCapabilityVersion(
        version_key=version_key,
        supplier="platform",
        **components,
        component_hash=compute_capability_hash(**components),
        state="draft",
        evaluation_evidence_refs=list(evaluation_evidence_refs or []),
    )
    session.add(cap)
    await session.flush()
    return cap


async def enable_task_type_scope(
    session: AsyncSession,
    *,
    task_type: str,
    capability_version_id: str,
    jurisdiction: str,
    source_scope: str,
    operator_subject: str,
    evaluation_evidence_refs: list[str],
) -> LegalTaskTypeVersion:
    """Operator enablement of one task type for a non-fixture scope and capability version."""
    if task_type not in INITIAL_TASK_TYPES:
        raise LegalAgentUnsupportedTaskTypeError(f"Unknown task type: {task_type}")
    if _is_fixture_scope(source_scope):
        raise LegalAgentCapabilityError(
            "Fixture scopes cannot be enabled.", code="fixture_scope_forbidden"
        )
    if not evaluation_evidence_refs:
        raise LegalAgentCapabilityError(
            "Evaluation evidence references are required before enablement.",
            code="evaluation_evidence_required",
        )
    cap = await session.get(
        LegalAgentCapabilityVersion, capability_version_id, populate_existing=True
    )
    if cap is None or cap.supplier != "platform":
        raise LegalAgentCapabilityError("Capability version not found or not platform-supplied.")
    if release_lifecycle.is_suspended(cap.state, suspended_at=cap.suspended_at):
        raise LegalAgentSuspendedError("Cannot enable a suspended capability version.")
    _require_deployed_capability(cap)
    try:
        release_lifecycle.assert_transition(
            cap.state,
            release_lifecycle.ACTIVE,
            profile=release_lifecycle.LEGAL_AGENT_PROFILE,
            subject="capability version",
        )
    except release_lifecycle.ReleaseLifecycleError as exc:
        raise LegalAgentCapabilityError(str(exc), code="invalid_capability_state") from exc

    tt = (
        await session.execute(
            select(LegalTaskTypeVersion)
            .where(LegalTaskTypeVersion.task_type == task_type)
            .order_by(LegalTaskTypeVersion.created_at.desc())
            .limit(1)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if tt is None:
        raise LegalAgentUnsupportedTaskTypeError(f"Task type not found: {task_type}")
    if release_lifecycle.is_suspended(tt.state, suspended_at=tt.suspended_at):
        raise LegalAgentSuspendedError("Cannot enable a suspended task type.")
    try:
        release_lifecycle.assert_transition(
            tt.state,
            release_lifecycle.ACTIVE,
            profile=release_lifecycle.LEGAL_AGENT_PROFILE,
            subject="task type",
        )
    except release_lifecycle.ReleaseLifecycleError as exc:
        raise LegalAgentCapabilityError(str(exc), code="invalid_task_type_state") from exc

    now = await task_service.database_time(session)
    enabled_state = release_lifecycle.to_legal_agent_state(release_lifecycle.ACTIVE)
    cap.state = enabled_state
    cap.evaluation_evidence_refs = sorted(
        set(cap.evaluation_evidence_refs or []) | set(evaluation_evidence_refs)
    )
    cap.revision += 1

    scopes = list(tt.enabled_scopes or [])
    norm_j = jurisdiction.strip().lower()
    norm_s = source_scope.strip().lower()
    already = any(
        s.get("jurisdiction", "").lower() == norm_j
        and s.get("source_scope", "").lower() == norm_s
        and s.get("capability_version_id") == cap.id
        for s in scopes
    )
    if not already:
        scopes.append(
            {
                "jurisdiction": jurisdiction.strip(),
                "source_scope": source_scope.strip(),
                "capability_version_id": cap.id,
                "enabled_by": operator_subject,
                "enabled_at": now.isoformat(),
                "evidence_refs": list(evaluation_evidence_refs),
            }
        )
    tt.enabled_scopes = scopes
    tt.capability_version_id = cap.id
    tt.state = enabled_state
    tt.revision += 1
    await session.flush()
    return tt


# --------------------------------------------------------------------------- provisioning


async def provision_legal_agents(
    session: AsyncSession,
    *,
    profile_id: str,
    actor_user_id: str,
    capability_version_id: str | None = None,
) -> list[LegalAgentInstance]:
    """Provision one LegalAgentInstance per task type for a verified, published profile."""
    profile = await session.get(LawyerProfile, profile_id, populate_existing=True)
    if profile is None:
        raise LegalAgentAccessError()
    if not await _can_act_for_professional_agent(
        session, actor_user_id, profile.agent_id, permissions=(PERM_EDIT, PERM_PUBLISH)
    ):
        raise LegalAgentAccessError()

    act_status = await professional_service.agent_may_act_now(session, profile.agent_id)
    if not act_status.allowed:
        raise LegalAgentEligibilityError(
            f"Profile is not eligible to provision legal agents ({act_status.code or 'ineligible'})"
        )

    default_cap, _ = await ensure_catalogue_seeded(session)
    if capability_version_id is not None:
        cap = await session.get(
            LegalAgentCapabilityVersion, capability_version_id, populate_existing=True
        )
        if cap is None:
            raise LegalAgentCapabilityError(
                "Requested capability version was not found or is external/unregistered.",
                code="invalid_capability",
            )
        if cap.supplier != "platform":
            raise LegalAgentCapabilityError(
                "Firm-supplied or external capabilities are refused.",
                code="unsupported_capability_supplier",
            )
    else:
        cap = default_cap

    owner_key = owner_principal_id_for_profile(profile)
    existing_rows = {
        row.task_type: row
        for row in (
            await session.execute(
                select(LegalAgentInstance).where(
                    LegalAgentInstance.owner_principal_id == owner_key
                )
            )
        ).scalars()
    }

    instances: list[LegalAgentInstance] = []
    for task_type in INITIAL_TASK_TYPES:
        inst = existing_rows.get(task_type)
        if inst is not None:
            instances.append(inst)
            continue
        label = TASK_TYPE_LABELS[task_type]
        firm_display = f"{profile.display_name}'s {label} agent"
        client_attr = f"{profile.display_name}'s AI legal agent"
        agent_identity = AgentIdentity(
            agent_type=LEGAL_AGENT_TYPE,
            owner_user_id=None if profile.organisation_id else profile.owner_user_id,
            owner_org_id=profile.organisation_id,
            display_name=firm_display,
            status="active",
            capability_version=cap.version_key,
            verification_state="platform_supplied",
        )
        session.add(agent_identity)
        await session.flush()

        inst = LegalAgentInstance(
            agent_id=agent_identity.id,
            agent_type=LEGAL_AGENT_TYPE,
            owner_principal_id=owner_key,
            owner_user_id=None if profile.organisation_id else profile.owner_user_id,
            owner_org_id=profile.organisation_id,
            profile_id=profile.id,
            professional_agent_id=profile.agent_id,
            task_type=task_type,
            capability_version_id=cap.id,
            display_name=firm_display,
            client_attribution=client_attr,
            inbox_key=f"legal-inbox:{agent_identity.id}",
            client_facing_channel=False,
            public_discoverable=False,
            card_version=1,
            status="active",
        )
        session.add(inst)
        await session.flush()
        instances.append(inst)
    return instances


async def resolve_legal_agent(
    session: AsyncSession,
    *,
    owner_principal_id: str,
    task_type: str,
    target_instance_id: str | None = None,
) -> LegalAgentInstance:
    """Strict resolver from (owner_principal_id, task_type) to a firm's LegalAgentInstance.

    Never inspects prompt text, instruction text, or document content.
    Refuses mismatched target_instance_id with `unsupported_task_type` before any private read.
    """
    if task_type not in INITIAL_TASK_TYPES:
        raise LegalAgentUnsupportedTaskTypeError(f"Unsupported task type: {task_type}")

    if target_instance_id is not None:
        target = await session.get(LegalAgentInstance, target_instance_id, populate_existing=True)
        if target is None or target.owner_principal_id != owner_principal_id:
            raise LegalAgentAccessError()
        if target.task_type != task_type:
            raise LegalAgentUnsupportedTaskTypeError(
                f"Target legal agent is bound to '{target.task_type}', not '{task_type}'"
            )
        return target

    inst = (
        await session.execute(
            select(LegalAgentInstance)
            .where(
                LegalAgentInstance.owner_principal_id == owner_principal_id,
                LegalAgentInstance.task_type == task_type,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if inst is None:
        raise LegalAgentEligibilityError(
            f"Legal agent for task type '{task_type}' is not provisioned for this firm",
            code="legal_agent_not_provisioned",
        )
    return inst


async def build_instance_card(
    session: AsyncSession, inst: LegalAgentInstance
) -> dict[str, Any]:
    """Versioned firm-only card for a LegalAgentInstance (not a credential or public listing)."""
    cap = await session.get(
        LegalAgentCapabilityVersion, inst.capability_version_id, populate_existing=True
    )
    tt = (
        await session.execute(
            select(LegalTaskTypeVersion)
            .where(LegalTaskTypeVersion.task_type == inst.task_type)
            .order_by(LegalTaskTypeVersion.created_at.desc())
            .limit(1)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    return {
        "id": inst.id,
        "agent_id": inst.agent_id,
        "agent_type": inst.agent_type,
        "owner_principal_id": inst.owner_principal_id,
        "profile_id": inst.profile_id,
        "professional_agent_id": inst.professional_agent_id,
        "task_type": inst.task_type,
        "display_name": inst.display_name,
        "client_attribution": inst.client_attribution,
        "supplier": cap.supplier if cap else "platform",
        "capability_version_id": inst.capability_version_id,
        "capability_version": cap.version_key if cap else None,
        "capability_hash": cap.component_hash if cap else None,
        "capability_state": cap.state if cap else "draft",
        "task_type_state": tt.state if tt else "draft",
        "enabled_scopes": list(tt.enabled_scopes) if tt else [],
        "inbox_key": inst.inbox_key,
        "client_facing_channel": False,
        "public_discoverable": False,
        "is_credential": False,
        "is_authority_grant": False,
        "card_version": inst.card_version,
        "status": inst.status,
        "paused_at": inst.paused_at.isoformat() if inst.paused_at else None,
        "suspended_at": inst.suspended_at.isoformat() if inst.suspended_at else None,
    }


async def list_firm_legal_agents(
    session: AsyncSession,
    *,
    actor_user_id: str,
    profile_id: str | None = None,
) -> list[dict[str, Any]]:
    """Firm-only listing of legal agents; raises 404 (LegalAgentAccessError) to outsiders."""
    principals = await _user_firm_principals(session, actor_user_id)
    if not principals:
        raise LegalAgentAccessError()

    stmt = select(LegalAgentInstance).where(
        LegalAgentInstance.owner_principal_id.in_(principals)
    )
    if profile_id is not None:
        profile = await session.get(LawyerProfile, profile_id, populate_existing=True)
        if profile is None or owner_principal_id_for_profile(profile) not in principals:
            raise LegalAgentAccessError()
        stmt = stmt.where(LegalAgentInstance.profile_id == profile_id)

    rows = list(
        (
            await session.execute(
                stmt.order_by(LegalAgentInstance.task_type.asc()).execution_options(
                    populate_existing=True
                )
            )
        ).scalars()
    )
    return [await build_instance_card(session, row) for row in rows]


# --------------------------------------------------------------------------- pause / suspend


async def pause_legal_agent(
    session: AsyncSession,
    *,
    instance_id: str,
    actor_user_id: str,
) -> LegalAgentInstance:
    """Firm owner pauses one legal agent without pausing the firm's other legal agents."""
    inst = (
        await session.execute(
            select(LegalAgentInstance)
            .where(LegalAgentInstance.id == instance_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if inst is None:
        raise LegalAgentAccessError()
    if not await _can_act_for_professional_agent(
        session, actor_user_id, inst.professional_agent_id, permissions=(PERM_EDIT, PERM_PUBLISH)
    ):
        raise LegalAgentAccessError()
    if inst.status == "suspended" or inst.suspended_at is not None:
        raise LegalAgentSuspendedError("Legal agent is suspended by platform operator")

    now = await task_service.database_time(session)
    inst.status = "paused"
    inst.paused_at = now
    inst.paused_by_user_id = actor_user_id
    inst.revision += 1

    # Pause in-flight work orders and child durable tasks for this instance only.
    in_flight = list(
        (
            await session.execute(
                select(LegalWorkOrder)
                .where(
                    LegalWorkOrder.legal_agent_instance_id == inst.id,
                    LegalWorkOrder.state.in_(WORK_ORDER_IN_FLIGHT_STATES),
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )
    for wo in in_flight:
        await _pause_work_order_internal(
            session, wo, now=now, reason="legal_agent_paused", actor_user_id=actor_user_id
        )
    await session.flush()
    return inst


async def resume_legal_agent(
    session: AsyncSession,
    *,
    instance_id: str,
    actor_user_id: str,
) -> LegalAgentInstance:
    """Firm owner resumes a paused legal agent. Refused while operator-suspended."""
    inst = (
        await session.execute(
            select(LegalAgentInstance)
            .where(LegalAgentInstance.id == instance_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if inst is None:
        raise LegalAgentAccessError()
    if not await _can_act_for_professional_agent(
        session, actor_user_id, inst.professional_agent_id, permissions=(PERM_EDIT, PERM_PUBLISH)
    ):
        raise LegalAgentAccessError()
    if inst.status == "suspended" or inst.suspended_at is not None:
        raise LegalAgentSuspendedError("Cannot resume an operator-suspended legal agent")

    cap = await session.get(
        LegalAgentCapabilityVersion, inst.capability_version_id, populate_existing=True
    )
    if cap is not None and release_lifecycle.is_suspended(
        cap.state, suspended_at=cap.suspended_at
    ):
        raise LegalAgentSuspendedError("Underlying capability version is suspended")

    inst.status = "active"
    inst.paused_at = None
    inst.paused_by_user_id = None
    inst.revision += 1
    await session.flush()
    return inst


async def suspend_capability(
    session: AsyncSession,
    *,
    capability_id: str,
    operator_subject: str,
    reason: str,
    task_type: str | None = None,
) -> dict[str, Any]:
    """Operator suspends a capability version (or one task type) across all firms.

    Pauses in-flight work orders and stops new admissions without accessing client content.
    """
    clean_reason = reason.strip()
    if not clean_reason:
        raise LegalAgentCapabilityError("Suspension reason is required.", code="invalid_reason")
    cap = (
        await session.execute(
            select(LegalAgentCapabilityVersion)
            .where(LegalAgentCapabilityVersion.id == capability_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if cap is None:
        raise LegalAgentAccessError()

    now = await task_service.database_time(session)
    if task_type is not None:
        if task_type not in INITIAL_TASK_TYPES:
            raise LegalAgentUnsupportedTaskTypeError(f"Unknown task type: {task_type}")
        tt_rows = list(
            (
                await session.execute(
                    select(LegalTaskTypeVersion)
                    .where(LegalTaskTypeVersion.task_type == task_type)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).scalars()
        )
        suspended_state = release_lifecycle.to_legal_agent_state(release_lifecycle.SUSPENDED)
        for tt in tt_rows:
            release_lifecycle.assert_transition(
                tt.state,
                release_lifecycle.SUSPENDED,
                profile=release_lifecycle.LEGAL_AGENT_PROFILE,
                subject="task type",
            )
            tt.state = suspended_state
            tt.suspended_at = now
            tt.suspended_by_subject = operator_subject
            tt.suspension_reason = clean_reason
            tt.revision += 1

        inst_stmt = (
            select(LegalAgentInstance)
            .where(
                LegalAgentInstance.capability_version_id == cap.id,
                LegalAgentInstance.task_type == task_type,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    else:
        release_lifecycle.assert_transition(
            cap.state,
            release_lifecycle.SUSPENDED,
            profile=release_lifecycle.LEGAL_AGENT_PROFILE,
            subject="capability version",
        )
        cap.state = release_lifecycle.to_legal_agent_state(release_lifecycle.SUSPENDED)
        cap.suspended_at = now
        cap.suspended_by_subject = operator_subject
        cap.suspension_reason = clean_reason
        cap.revision += 1
        inst_stmt = (
            select(LegalAgentInstance)
            .where(LegalAgentInstance.capability_version_id == cap.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    instances = list((await session.execute(inst_stmt)).scalars())
    paused_orders = 0
    for inst in instances:
        inst.status = "suspended"
        inst.suspended_at = now
        inst.suspended_by_subject = operator_subject
        inst.suspension_reason = clean_reason
        inst.revision += 1

        in_flight = list(
            (
                await session.execute(
                    select(LegalWorkOrder)
                    .where(
                        LegalWorkOrder.legal_agent_instance_id == inst.id,
                        LegalWorkOrder.state.in_(WORK_ORDER_IN_FLIGHT_STATES),
                    )
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).scalars()
        )
        for wo in in_flight:
            await _pause_work_order_internal(
                session, wo, now=now, reason="operator_suspended", actor_user_id=None
            )
            paused_orders += 1

    await session.flush()
    # Content-free operator audit summary.
    return {
        "capability_id": cap.id,
        "version_key": cap.version_key,
        "task_type": task_type,
        "state": "suspended",
        "suspended_at": now.isoformat(),
        "suspended_by_subject": operator_subject,
        "reason": clean_reason,
        "affected_instance_count": len(instances),
        "paused_work_order_count": paused_orders,
    }


# --------------------------------------------------------------------------- channel isolation


def validate_legal_agent_message_route(
    *,
    instance: LegalAgentInstance,
    recipient_agent_id: str,
    work_order: LegalWorkOrder | None,
) -> None:
    """Enforce zero client-facing channel: a legal agent may ONLY message its own
    firm's professional agent on an active work order owned by the same principal.
    """
    if instance.client_facing_channel or instance.agent_type != LEGAL_AGENT_TYPE:
        raise LegalAgentChannelError("Invalid legal agent channel configuration")
    if recipient_agent_id != instance.professional_agent_id:
        raise LegalAgentChannelError(
            "Legal agents may only exchange messages with their own firm's professional agent"
        )
    if work_order is None or work_order.owner_principal_id != instance.owner_principal_id:
        raise LegalAgentChannelError(
            "Legal agent messages require an active work order within the owning firm"
        )


# --------------------------------------------------------------------------- authority gate


@dataclass(frozen=True)
class AuthorityEvaluation:
    allowed: bool
    action_mode: str
    policy_config: AgentConfiguration
    screening_row: ConflictScreening
    consent_row: SubstantiveConsent
    mandate_id: str | None
    allowed_fact_keys: frozenset[str]
    allowed_file_ids: frozenset[str]
    allowed_fields: frozenset[str]
    effective_max_tokens: int
    effective_max_cost_usd_nanos: int
    effective_max_clarification_rounds: int
    snapshot: dict[str, Any]
    authority_hash: str


def _parse_action_mode(config: AgentConfiguration, task_type: str) -> str:
    try:
        modes = json.loads(config.action_modes or "{}")
    except (TypeError, ValueError):
        modes = {}
    if not isinstance(modes, dict):
        return "human_required"
    research_types = ("legal_research", "citation_check")
    fallback_keys = (
        ("research_request", "review_request")
        if task_type in research_types
        else ("review_request", "research_request")
    )
    for key in (f"assign_legal_work:{task_type}", "assign_legal_work", *fallback_keys):
        val = modes.get(key)
        if isinstance(val, str) and val:
            return val
    return "human_required"


def _scope_is_enabled(
    tt: LegalTaskTypeVersion,
    *,
    capability_version_id: str,
    jurisdiction: str,
    source_scope: str,
) -> bool:
    if _is_fixture_scope(source_scope):
        return False
    norm_j = jurisdiction.strip().lower()
    norm_s = source_scope.strip().lower()
    for entry in tt.enabled_scopes or []:
        if not isinstance(entry, dict):
            continue
        e_scope = str(entry.get("source_scope", "")).strip().lower()
        if _is_fixture_scope(e_scope):
            continue
        e_jur = str(entry.get("jurisdiction", "")).strip().lower()
        e_cap = str(entry.get("capability_version_id", ""))
        if e_jur == norm_j and e_scope == norm_s and e_cap == capability_version_id:
            return True
    return False


async def evaluate_inherited_authority(
    session: AsyncSession,
    *,
    instance: LegalAgentInstance,
    profile: LawyerProfile,
    matter: Inquiry,
    actor_user_id: str,
    task_type_version: LegalTaskTypeVersion,
    capability_version: LegalAgentCapabilityVersion,
    jurisdiction: str,
    source_scope: str,
    input_scope_refs: dict[str, Any],
    requested_max_tokens: int | None = None,
    requested_max_cost_usd_nanos: int | None = None,
    requested_max_clarification_rounds: int | None = None,
    mandate_id: str | None = None,
    existing_work_order: LegalWorkOrder | None = None,
) -> AuthorityEvaluation:
    """Evaluate the inherited-authority intersection before any protected read or dispatch.

    Intersection:
        platform constraints
      ∩ enabled task-type scope
      ∩ professional delegation policy & eligibility
      ∩ client authority (mandate if applicable)
      ∩ current conflict screening & exact SubstantiveConsent (via screening.evaluate_gate)
      ∩ work order input scope & budget limits
      ∩ (if existing_work_order) existing authority ceiling so later broader policy never widens.
    """
    # 1. Platform constraints & pause/suspension state.
    if capability_version.supplier != "platform":
        raise LegalAgentCapabilityError(
            "Non-platform capability is refused.", code="unsupported_capability_supplier"
        )
    if release_lifecycle.is_suspended(
        capability_version.state, suspended_at=capability_version.suspended_at
    ):
        raise LegalAgentSuspendedError("Capability version is suspended.")
    _require_deployed_capability(capability_version)
    if release_lifecycle.is_suspended(
        task_type_version.state, suspended_at=task_type_version.suspended_at
    ):
        raise LegalAgentSuspendedError("Task type is suspended.")
    if instance.status == "suspended" or instance.suspended_at is not None:
        raise LegalAgentSuspendedError("Legal agent instance is suspended.")
    if instance.status == "paused" or instance.paused_at is not None:
        raise LegalAgentSuspendedError("Legal agent instance is paused.")
    if instance.agent_type != LEGAL_AGENT_TYPE or instance.client_facing_channel:
        raise LegalAgentChannelError("Invalid legal agent identity or channel state.")
    if instance.task_type != task_type_version.task_type:
        raise LegalAgentUnsupportedTaskTypeError()

    # 2. Enabled task-type scope (coverage gap check).
    if not release_lifecycle.is_live(capability_version.state) or not release_lifecycle.is_live(
        task_type_version.state
    ):
        raise LegalAgentCoverageGapError(
            f"Task type '{task_type_version.task_type}' is not enabled on capability "
            f"'{capability_version.version_key}'."
        )
    if not _scope_is_enabled(
        task_type_version,
        capability_version_id=capability_version.id,
        jurisdiction=jurisdiction,
        source_scope=source_scope,
    ):
        raise LegalAgentCoverageGapError(
            f"Scope ({jurisdiction}, {source_scope}) is not enabled for '{instance.task_type}'."
        )

    # 3. Professional agent eligibility & current delegation policy.
    act_status = await professional_service.agent_may_act_now(session, profile.agent_id)
    if not act_status.allowed or act_status.config is None:
        raise LegalAgentEligibilityError(
            f"Instructing professional agent may not act now ({act_status.code or 'ineligible'})."
        )
    config = act_status.config
    if not await _can_act_for_professional_agent(
        session, actor_user_id, profile.agent_id, permissions=(PERM_REVIEW, PERM_EDIT, PERM_PUBLISH)
    ):
        raise LegalAgentAccessError()

    allowed_jurisdictions = {j.lower() for j in _split_csv(config.allowed_jurisdictions)}
    if allowed_jurisdictions and jurisdiction.strip().lower() not in allowed_jurisdictions:
        raise LegalAgentAuthorityError(
            f"Jurisdiction '{jurisdiction}' is outside the professional agent's policy scope.",
            code="jurisdiction_not_permitted",
            reasons=("jurisdiction_outside_policy",),
        )

    action_mode = _parse_action_mode(config, instance.task_type)
    if action_mode == "prohibited":
        raise LegalAgentAuthorityError(
            f"Delegation policy prohibits legal work for '{instance.task_type}'.",
            code="policy_prohibited",
            reasons=("policy_prohibited",),
        )

    # Extract requested fact keys and file IDs from input_scope_refs for exact Gate check.
    req_fact_keys = {
        str(k).strip() for k in (input_scope_refs.get("fact_keys") or []) if str(k).strip()
    }
    exclusions = input_scope_refs.get("exclusions") or {}
    excl_fact_keys = {
        str(k).strip() for k in (exclusions.get("fact_keys") or []) if str(k).strip()
    }
    excl_file_ids = {
        str(f).strip() for f in (exclusions.get("file_ids") or []) if str(f).strip()
    }

    # Resolve any referenced document/reading file IDs up front for Gate evaluation.
    req_file_ids: set[str] = set()
    for dvid in input_scope_refs.get("document_version_ids") or []:
        dv = await session.get(PrivateDocumentVersion, str(dvid), populate_existing=True)
        if dv is not None and dv.matter_id == matter.id:
            req_file_ids.add(dv.document_id)
    for rid in input_scope_refs.get("reading_version_ids") or []:
        rv = await session.get(DocumentReadingVersion, str(rid), populate_existing=True)
        if rv is not None and rv.matter_id == matter.id:
            req_file_ids.add(rv.document_id)
    for fid in input_scope_refs.get("file_ids") or []:
        if str(fid).strip():
            req_file_ids.add(str(fid).strip())

    # 4. Current conflict screening & exact SubstantiveConsent via the shared Gate.
    gate_decision = await screening.evaluate_gate(
        session,
        screening.AttemptedAccess(
            matter_id=matter.id,
            recipient_agent_id=profile.agent_id,
            fact_keys=frozenset(req_fact_keys - excl_fact_keys),
            file_ids=frozenset(req_file_ids - excl_file_ids),
        ),
    )
    if (
        not gate_decision.allowed
        or gate_decision.screening_id is None
        or gate_decision.consent_id is None
    ):
        raise LegalAgentAuthorityError(
            "Substantive access gate is closed for this matter and firm.",
            code="authority_missing",
            reasons=gate_decision.reasons or ("gate_closed",),
        )

    screening_row = await session.get(
        ConflictScreening, gate_decision.screening_id, populate_existing=True
    )
    consent_row = await session.get(
        SubstantiveConsent, gate_decision.consent_id, populate_existing=True
    )
    if screening_row is None or consent_row is None:
        raise LegalAgentAuthorityError(
            "Screening or substantive consent record unavailable.",
            code="authority_missing",
            reasons=("screening_or_consent_missing",),
        )

    # Professional agent's current ceiling from screening ∩ substantive consent.
    allowed_fact_keys: set[str] = {str(k) for k in (consent_row.fact_keys or [])}
    allowed_file_ids: set[str] = (
        set()
        if screening_row.files_allowed is False
        else {str(f) for f in (consent_row.file_ids or [])}
    )
    allowed_fields: set[str] = {str(f) for f in (consent_row.permitted_fields or [])}
    if screening_row.permitted_field_classes is not None:
        allowed_fields &= {str(f) for f in screening_row.permitted_field_classes}

    # Optional client mandate intersection (never widens; only narrows or denies if inactive).
    resolved_mandate_id: str | None = mandate_id
    if mandate_id is not None:
        mandate = await session.get(AgentMandate, mandate_id, populate_existing=True)
        now = await task_service.database_time(session)
        if (
            mandate is None
            or mandate.matter_id != matter.id
            or mandate.state != "active"
            or mandate.needs_reconsent
            or (mandate.expires_at and mandate.expires_at < now.date().isoformat())
            or profile.agent_id not in _split_csv(mandate.allowed_recipient_agent_ids)
        ):
            raise LegalAgentAuthorityError(
                "Referenced client mandate is not active for this matter and professional.",
                code="mandate_inactive",
                reasons=("mandate_inactive",),
            )
        mandate_keys = _split_csv(mandate.shareable_fact_keys)
        if mandate_keys:
            allowed_fact_keys &= mandate_keys

    # 5. Work order narrowing & explicit scope bounds.
    effective_fact_keys = (
        (req_fact_keys & allowed_fact_keys) if req_fact_keys else set(allowed_fact_keys)
    ) - excl_fact_keys
    if req_fact_keys and not ((req_fact_keys - excl_fact_keys) <= allowed_fact_keys):
        raise LegalAgentAuthorityError(
            "Requested fact keys exceed professional agent's current authority.",
            code="scope_exceeds_authority",
            reasons=("fact_keys_exceed_authority",),
        )

    effective_file_ids = (
        (req_file_ids & allowed_file_ids) if req_file_ids else set(allowed_file_ids)
    ) - excl_file_ids
    if req_file_ids and not ((req_file_ids - excl_file_ids) <= allowed_file_ids):
        raise LegalAgentAuthorityError(
            "Requested files exceed professional agent's current authority.",
            code="scope_exceeds_authority",
            reasons=("files_exceed_authority",),
        )

    eff_tokens = min(
        requested_max_tokens
        if requested_max_tokens is not None
        else task_type_version.default_max_tokens,
        task_type_version.max_tokens_ceiling,
    )
    eff_cost = min(
        requested_max_cost_usd_nanos
        if requested_max_cost_usd_nanos is not None
        else task_type_version.default_max_cost_usd_nanos,
        task_type_version.max_cost_usd_nanos_ceiling,
    )
    eff_clarif = min(
        requested_max_clarification_rounds
        if requested_max_clarification_rounds is not None
        else task_type_version.default_max_clarification_rounds,
        task_type_version.max_clarification_rounds_ceiling,
    )
    if eff_tokens <= 0 or eff_cost <= 0 or eff_clarif < 0:
        raise LegalAgentAuthorityError(
            "Budget or clarification limits must be positive.",
            code="invalid_limits",
            reasons=("invalid_limits",),
        )

    # 6. Monotonic non-widening for running work orders (Req 3.4):
    # A broader policy or broader consent published AFTER the work order started
    # NEVER enlarges the running work order's effective authority or budget.
    if existing_work_order is not None:
        prior = existing_work_order.authority_snapshot or {}
        prior_fact_keys = {str(k) for k in prior.get("allowed_fact_keys", [])}
        prior_file_ids = {str(f) for f in prior.get("allowed_file_ids", [])}
        prior_fields = {str(f) for f in prior.get("allowed_fields", [])}
        effective_fact_keys &= prior_fact_keys
        effective_file_ids &= prior_file_ids
        allowed_fields &= prior_fields
        eff_tokens = min(eff_tokens, existing_work_order.budget_max_tokens)
        eff_cost = min(eff_cost, existing_work_order.budget_max_cost_usd_nanos)
        eff_clarif = min(eff_clarif, existing_work_order.max_clarification_rounds)
        # Never widen action mode from human_required/prepare_only to automatic mid-order.
        mode_rank = {"prohibited": 0, "human_required": 1, "prepare_only": 2, "automatic": 3}
        prior_mode = str(prior.get("action_mode", "human_required"))
        if mode_rank.get(action_mode, 1) > mode_rank.get(prior_mode, 1):
            action_mode = prior_mode

    snapshot: dict[str, Any] = {
        "capability_version_id": capability_version.id,
        "capability_hash": capability_version.component_hash,
        "task_type": instance.task_type,
        "task_type_version_id": task_type_version.id,
        "jurisdiction": jurisdiction.strip(),
        "source_scope": source_scope.strip(),
        "policy_config_id": config.id,
        "policy_version": config.version,
        "policy_hash": config.content_hash,
        "action_mode": action_mode,
        "screening_id": screening_row.id,
        "screening_revision": screening_row.revision,
        "substantive_consent_id": consent_row.id,
        "substantive_consent_revision": consent_row.revision,
        "mandate_id": resolved_mandate_id,
        "allowed_fact_keys": sorted(effective_fact_keys),
        "allowed_file_ids": sorted(effective_file_ids),
        "allowed_fields": sorted(allowed_fields),
        "max_tokens": eff_tokens,
        "max_cost_usd_nanos": eff_cost,
        "max_clarification_rounds": eff_clarif,
        "max_delegation_depth": 0,
    }
    auth_hash = hash_payload(snapshot)
    return AuthorityEvaluation(
        allowed=True,
        action_mode=action_mode,
        policy_config=config,
        screening_row=screening_row,
        consent_row=consent_row,
        mandate_id=resolved_mandate_id,
        allowed_fact_keys=frozenset(effective_fact_keys),
        allowed_file_ids=frozenset(effective_file_ids),
        allowed_fields=frozenset(allowed_fields),
        effective_max_tokens=eff_tokens,
        effective_max_cost_usd_nanos=eff_cost,
        effective_max_clarification_rounds=eff_clarif,
        snapshot=snapshot,
        authority_hash=auth_hash,
    )


# --------------------------------------------------------------------------- context by reference


async def resolve_input_scope_manifest(
    session: AsyncSession,
    *,
    matter: Inquiry,
    owner_principal_id: str,
    input_scope_refs: dict[str, Any],
    allowed_fact_keys: frozenset[str],
    allowed_file_ids: frozenset[str],
) -> tuple[dict[str, Any], str]:
    """Resolve references live from DB and record exact version/hash manifest.

    Denies:
    - Raw copied context (fact values / document text) instead of references.
    - Personal-agent memory references.
    - Unapproved practice knowledge.
    - Cross-matter facts, documents, readings, contract sets, or work products.
    - Cross-firm work products.
    - Unscreened / unready / unconsented document uploads.
    """
    for key in FORBIDDEN_MEMORY_KEYS:
        if input_scope_refs.get(key):
            raise LegalAgentScopeError(
                "Personal-agent memory is not accessible to legal agents.",
                code="personal_memory_denied",
            )
    for key in FORBIDDEN_CONTEXT_KEYS:
        if input_scope_refs.get(key):
            raise LegalAgentScopeError(
                "Context must be passed by reference, never as copied text or fact values.",
                code="context_must_be_by_reference",
            )

    # Practice knowledge versions must be owner-approved only.
    practice_entries: list[dict[str, Any]] = []
    for pk in input_scope_refs.get("practice_knowledge_versions") or []:
        if not isinstance(pk, dict) or not pk.get("approved"):
            raise LegalAgentScopeError(
                "Unapproved practice knowledge cannot be used by a legal agent.",
                code="unapproved_practice_knowledge_denied",
            )
        if pk.get("owner_principal_id") not in (None, owner_principal_id):
            raise LegalAgentScopeError(
                "Practice knowledge from another firm is denied.",
                code="cross_firm_access_denied",
            )
        practice_entries.append(
            {
                "id": str(pk.get("id", "")),
                "version": int(pk.get("version", 1)),
                "sha256": str(pk.get("sha256", "")),
            }
        )

    exclusions = input_scope_refs.get("exclusions") or {}
    excl_fact_keys = {str(k) for k in (exclusions.get("fact_keys") or [])}

    # 1. Resolve confirmed facts by ID or key.
    fact_entries: list[dict[str, Any]] = []
    explicit_fact_ids = [str(fid) for fid in (input_scope_refs.get("fact_ids") or [])]
    if explicit_fact_ids:
        for fid in explicit_fact_ids:
            fact = await session.get(Fact, fid, populate_existing=True)
            if fact is None:
                raise LegalAgentScopeError(
                    "Referenced fact is unavailable.", code="input_unavailable"
                )
            if fact.inquiry_id != matter.id:
                raise LegalAgentScopeError(
                    "Cross-matter fact access is denied.", code="cross_matter_access_denied"
                )
            if (
                fact.confirmation_state != "confirmed"
                or fact.deleted_at is not None
                or fact.retention_state == "deleted"
            ):
                raise LegalAgentScopeError(
                    "Only active confirmed facts may be referenced.", code="fact_not_confirmed"
                )
            if fact.key not in allowed_fact_keys or fact.key in excl_fact_keys:
                raise LegalAgentAuthorityError(
                    f"Fact key '{fact.key}' is outside current authority.",
                    code="scope_exceeds_authority",
                )
            fact_entries.append(
                {
                    "fact_id": fact.id,
                    "key": fact.key,
                    "version": fact.version,
                    "value_sha256": hashlib.sha256(fact.value.encode("utf-8")).hexdigest(),
                }
            )
    else:
        target_keys = sorted(
            (
                {str(k) for k in (input_scope_refs.get("fact_keys") or [])}
                if input_scope_refs.get("fact_keys")
                else set(allowed_fact_keys)
            )
            - excl_fact_keys
        )
        if target_keys:
            facts = list(
                (
                    await session.execute(
                        select(Fact)
                        .where(
                            Fact.inquiry_id == matter.id,
                            Fact.key.in_(target_keys),
                            Fact.confirmation_state == "confirmed",
                            Fact.deleted_at.is_(None),
                            Fact.retention_state != "deleted",
                        )
                        .order_by(Fact.key.asc(), Fact.version.desc())
                        .execution_options(populate_existing=True)
                    )
                ).scalars()
            )
            seen_keys: set[str] = set()
            for fact in facts:
                if fact.key in seen_keys:
                    continue
                seen_keys.add(fact.key)
                fact_entries.append(
                    {
                        "fact_id": fact.id,
                        "key": fact.key,
                        "version": fact.version,
                        "value_sha256": hashlib.sha256(fact.value.encode("utf-8")).hexdigest(),
                    }
                )

    # 2. Resolve private document versions.
    doc_entries: list[dict[str, Any]] = []
    for dvid in input_scope_refs.get("document_version_ids") or []:
        dv = await session.get(PrivateDocumentVersion, str(dvid), populate_existing=True)
        if dv is None:
            raise LegalAgentScopeError(
                "Referenced document version is unavailable.", code="input_unavailable"
            )
        doc = await session.get(PrivateDocument, dv.document_id, populate_existing=True)
        if (
            doc is None
            or dv.matter_id != matter.id
            or doc.matter_id != matter.id
            or dv.owner_user_id != matter.owner_user_id
        ):
            raise LegalAgentScopeError(
                "Cross-matter document access is denied.", code="cross_matter_access_denied"
            )
        if doc.state != "active" or dv.superseded or dv.retention_state != "retained":
            raise LegalAgentScopeError(
                "Referenced document version is superseded or tombstoned.",
                code="input_unavailable",
            )
        if dv.state not in ("ready", "partial"):
            raise LegalAgentScopeError(
                "Unscreened or unready upload cannot be read by a legal agent.",
                code="unscreened_upload_denied",
            )
        if dv.document_id not in allowed_file_ids and dv.id not in allowed_file_ids:
            raise LegalAgentScopeError(
                "Document is not included in current screening and substantive consent.",
                code="unscreened_upload_denied",
            )
        doc_entries.append(
            {
                "document_id": dv.document_id,
                "document_version_id": dv.id,
                "revision": dv.revision,
                "sha256": dv.sha256 or "",
            }
        )

    # 3. Resolve selected confirmed readings.
    reading_entries: list[dict[str, Any]] = []
    for rid in input_scope_refs.get("reading_version_ids") or []:
        rv = await session.get(DocumentReadingVersion, str(rid), populate_existing=True)
        if rv is None:
            raise LegalAgentScopeError(
                "Referenced reading version is unavailable.", code="input_unavailable"
            )
        if rv.matter_id != matter.id or rv.owner_user_id != matter.owner_user_id:
            raise LegalAgentScopeError(
                "Cross-matter reading access is denied.", code="cross_matter_access_denied"
            )
        if rv.state != "confirmed":
            raise LegalAgentScopeError(
                "Only confirmed readings may be bound to a legal work order.",
                code="reading_not_confirmed",
            )
        if (
            rv.document_id not in allowed_file_ids
            and rv.document_version_id not in allowed_file_ids
        ):
            raise LegalAgentScopeError(
                "Reading's document is not permitted under current screening and consent.",
                code="unscreened_upload_denied",
            )
        reading_entries.append(
            {
                "reading_id": rv.id,
                "document_id": rv.document_id,
                "document_version_id": rv.document_version_id,
                "revision": rv.revision,
                "reading_hash": rv.reading_hash,
                "extraction_hash": rv.extraction_hash,
                "document_sha256": rv.document_sha256,
            }
        )

    # 4. Resolve optional contract set version.
    contract_set_entry: dict[str, Any] | None = None
    cs_id = input_scope_refs.get("contract_set_version_id")
    if cs_id:
        cs = await session.get(ContractSetVersion, str(cs_id), populate_existing=True)
        if cs is None:
            raise LegalAgentScopeError(
                "Referenced contract set is unavailable.", code="input_unavailable"
            )
        if cs.matter_id != matter.id or cs.owner_user_id != matter.owner_user_id:
            raise LegalAgentScopeError(
                "Cross-matter contract set access is denied.", code="cross_matter_access_denied"
            )
        if cs.state != "confirmed":
            raise LegalAgentScopeError(
                "Contract set must be confirmed.", code="contract_set_not_confirmed"
            )
        contract_set_entry = {
            "contract_set_version_id": cs.id,
            "revision": cs.revision,
            "set_hash": cs.set_hash,
        }

    # 5. Resolve earlier valid work products on the SAME firm and SAME matter only.
    wp_entries: list[dict[str, Any]] = []
    for wpid in input_scope_refs.get("work_product_ids") or []:
        wp = await session.get(LegalWorkProduct, str(wpid), populate_existing=True)
        if wp is None:
            raise LegalAgentScopeError(
                "Referenced work product is unavailable.", code="input_unavailable"
            )
        if wp.owner_principal_id != owner_principal_id:
            raise LegalAgentScopeError(
                "Cross-firm work product access is denied.", code="cross_firm_access_denied"
            )
        if wp.matter_id != matter.id:
            raise LegalAgentScopeError(
                "Cross-matter work product access is denied.", code="cross_matter_access_denied"
            )
        if wp.invalidated_at is not None or wp.archived_inert:
            raise LegalAgentScopeError(
                "Referenced work product is invalidated or archived inert.",
                code="work_product_invalidated",
            )
        wp_entries.append(
            {
                "work_product_id": wp.id,
                "work_order_id": wp.work_order_id,
                "product_version": wp.product_version,
                "content_hash": wp.content_hash,
                "manifest_hash": wp.manifest_hash,
            }
        )

    manifest: dict[str, Any] = {
        "matter_id": matter.id,
        "facts": sorted(fact_entries, key=lambda x: (x["key"], x["fact_id"])),
        "documents": sorted(doc_entries, key=lambda x: x["document_version_id"]),
        "readings": sorted(reading_entries, key=lambda x: x["reading_id"]),
        "contract_set": contract_set_entry,
        "work_products": sorted(wp_entries, key=lambda x: x["work_product_id"]),
        "practice_knowledge": sorted(practice_entries, key=lambda x: x["id"]),
        "focus": input_scope_refs.get("focus"),
        "exclusions": exclusions,
    }
    return manifest, hash_payload(manifest)


# --------------------------------------------------------------------------- work orders


async def _pause_work_order_internal(
    session: AsyncSession,
    wo: LegalWorkOrder,
    *,
    now: datetime,
    reason: str,
    actor_user_id: str | None,
) -> None:
    wo.paused_at = now
    wo.state_reason = reason
    wo.revision += 1
    child_task = await session.get(DurableTask, wo.durable_task_id, populate_existing=True)
    if child_task is not None and child_task.state not in task_service.TERMINAL:
        child_task.paused_from_state = child_task.state
        child_task.state = "paused"
        child_task.stop_reason = reason
        child_task.state_revision += 1
    session.add(
        LegalWorkOrderRevision(
            work_order_id=wo.id,
            revision=wo.revision,
            change_kind="pause",
            actor_user_id=actor_user_id,
            actor_agent_id=wo.instructing_agent_id,
            input_scope_refs=wo.input_scope_refs,
            resolved_manifest=wo.resolved_manifest,
            authority_decision=wo.authority_snapshot,
            authority_hash=wo.authority_hash,
            reason=reason,
        )
    )


async def submit_work_order(
    session: AsyncSession,
    *,
    profile_id: str,
    actor_user_id: str,
    matter_id: str,
    task_type: str,
    instruction: str,
    represented_party: str,
    jurisdiction: str,
    relevant_dates: dict[str, Any],
    desired_output: str,
    input_scope_refs: dict[str, Any],
    idempotency_key: str,
    source_scope: str = "official",
    parent_task_id: str | None = None,
    mandate_id: str | None = None,
    target_instance_id: str | None = None,
    budget_max_tokens: int | None = None,
    budget_max_cost_usd_nanos: int | None = None,
    max_clarification_rounds: int | None = None,
    deadline_at: datetime | None = None,
    expires_at: datetime | None = None,
) -> tuple[LegalWorkOrder, bool]:
    """Create a typed, idempotent LegalWorkOrder with exactly one child DurableTask."""
    profile = await session.get(LawyerProfile, profile_id, populate_existing=True)
    if profile is None:
        raise LegalAgentAccessError()
    prof_agent = await session.get(AgentIdentity, profile.agent_id, populate_existing=True)
    if prof_agent is None or prof_agent.agent_type == "personal":
        raise LegalAgentEligibilityError("Personal agents cannot submit legal work orders.")
    if not await _can_act_for_professional_agent(
        session, actor_user_id, profile.agent_id, permissions=(PERM_REVIEW, PERM_EDIT, PERM_PUBLISH)
    ):
        raise LegalAgentAccessError()

    owner_key = owner_principal_id_for_profile(profile)
    # Strict resolver: never reads instruction text; rejects mismatched task type before any read.
    instance = await resolve_legal_agent(
        session,
        owner_principal_id=owner_key,
        task_type=task_type,
        target_instance_id=target_instance_id,
    )

    request_hash = hash_payload(
        {
            "profile_id": profile_id,
            "matter_id": matter_id,
            "task_type": task_type,
            "instruction": instruction,
            "represented_party": represented_party,
            "jurisdiction": jurisdiction,
            "source_scope": source_scope,
            "relevant_dates": relevant_dates,
            "desired_output": desired_output,
            "input_scope_refs": input_scope_refs,
            "parent_task_id": parent_task_id,
            "mandate_id": mandate_id,
            "target_instance_id": instance.id,
        }
    )

    # Idempotency check: same (owner_principal_id, idempotency_key) returns original order & task.
    existing = (
        await session.execute(
            select(LegalWorkOrder)
            .where(
                LegalWorkOrder.owner_principal_id == owner_key,
                LegalWorkOrder.idempotency_key == idempotency_key,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.request_hash != request_hash:
            raise LegalWorkOrderConflictError(
                "Idempotency key was already used with a different work order payload.",
                code="idempotency_conflict",
            )
        return existing, True

    matter = await session.get(Inquiry, matter_id, populate_existing=True)
    if matter is None or matter.deleted_at is not None:
        raise LegalAgentAccessError()

    # Validate parent task if supplied (same firm professional agent + same matter, no probing).
    parent_task: DurableTask | None = None
    if parent_task_id is not None:
        parent_task = await session.get(DurableTask, parent_task_id, populate_existing=True)
        if (
            parent_task is None
            or parent_task.agent_id != profile.agent_id
            or parent_task.matter_id not in (None, matter.id)
        ):
            raise LegalAgentAccessError()
        if parent_task.state in task_service.STOPPED:
            raise LegalWorkOrderConflictError(
                f"Cannot attach legal work order to stopped parent task ({parent_task.state}).",
                code="parent_task_stopped",
            )

    cap = await session.get(
        LegalAgentCapabilityVersion, instance.capability_version_id, populate_existing=True
    )
    tt = (
        await session.execute(
            select(LegalTaskTypeVersion)
            .where(LegalTaskTypeVersion.task_type == task_type)
            .order_by(LegalTaskTypeVersion.created_at.desc())
            .limit(1)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if cap is None or tt is None:
        raise LegalAgentCoverageGapError("Catalogue entry or capability version missing.")

    # Evaluate inherited authority intersection BEFORE any private read.
    auth = await evaluate_inherited_authority(
        session,
        instance=instance,
        profile=profile,
        matter=matter,
        actor_user_id=actor_user_id,
        task_type_version=tt,
        capability_version=cap,
        jurisdiction=jurisdiction,
        source_scope=source_scope,
        input_scope_refs=input_scope_refs,
        requested_max_tokens=budget_max_tokens,
        requested_max_cost_usd_nanos=budget_max_cost_usd_nanos,
        requested_max_clarification_rounds=max_clarification_rounds,
        mandate_id=mandate_id,
    )

    # Resolve context strictly by reference and record version/hash manifest.
    manifest, _ = await resolve_input_scope_manifest(
        session,
        matter=matter,
        owner_principal_id=owner_key,
        input_scope_refs=input_scope_refs,
        allowed_fact_keys=auth.allowed_fact_keys,
        allowed_file_ids=auth.allowed_file_ids,
    )

    # Create exactly ONE child DurableTask with max_hop_depth=0.
    child_task = DurableTask(
        owner_user_id=actor_user_id,
        agent_id=instance.agent_id,
        matter_id=matter.id,
        parent_task_id=parent_task_id,
        goal=f"legal_work:{task_type}:{desired_output}",
        state="queued",
        max_messages=max(2, auth.effective_max_clarification_rounds * 2 + 2),
        max_hop_depth=0,
        max_tokens=auth.effective_max_tokens,
        tokens_reserved=auth.effective_max_tokens,
        max_cost_usd_nanos=auth.effective_max_cost_usd_nanos,
        cost_reserved_usd_nanos=auth.effective_max_cost_usd_nanos,
        expires_at=expires_at,
    )
    session.add(child_task)
    await session.flush()

    if parent_task is not None and parent_task.state in task_service.EXECUTABLE:
        parent_task.state = "waiting_for_agent"
        parent_task.state_revision += 1

    work_order = LegalWorkOrder(
        owner_principal_id=owner_key,
        instructing_agent_id=profile.agent_id,
        instructing_user_id=actor_user_id,
        legal_agent_instance_id=instance.id,
        legal_agent_id=instance.agent_id,
        task_type=task_type,
        task_type_version_id=tt.id,
        capability_version_id=cap.id,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        matter_id=matter.id,
        instruction=instruction,
        represented_party=represented_party,
        jurisdiction=jurisdiction.strip(),
        source_scope=source_scope.strip(),
        relevant_dates=dict(relevant_dates),
        desired_output=desired_output,
        input_scope_refs=dict(input_scope_refs),
        resolved_manifest=manifest,
        policy_config_id=auth.policy_config.id,
        policy_version=auth.policy_config.version,
        policy_hash=auth.policy_config.content_hash,
        screening_id=auth.screening_row.id,
        screening_revision=auth.screening_row.revision,
        substantive_consent_id=auth.consent_row.id,
        substantive_consent_revision=auth.consent_row.revision,
        mandate_id=auth.mandate_id,
        authority_snapshot=auth.snapshot,
        authority_hash=auth.authority_hash,
        durable_task_id=child_task.id,
        parent_task_id=parent_task_id,
        max_delegation_depth=0,
        max_clarification_rounds=auth.effective_max_clarification_rounds,
        clarification_rounds_used=0,
        clarifications=[],
        budget_max_tokens=auth.effective_max_tokens,
        budget_max_cost_usd_nanos=auth.effective_max_cost_usd_nanos,
        budget_reserved_tokens=auth.effective_max_tokens,
        budget_reserved_cost_usd_nanos=auth.effective_max_cost_usd_nanos,
        budget_used_tokens=0,
        budget_used_cost_usd_nanos=0,
        deadline_at=deadline_at,
        expires_at=expires_at,
        state="working",
    )
    session.add(work_order)
    await session.flush()

    session.add(
        LegalWorkOrderRevision(
            work_order_id=work_order.id,
            revision=1,
            change_kind="initial",
            actor_user_id=actor_user_id,
            actor_agent_id=profile.agent_id,
            input_scope_refs=work_order.input_scope_refs,
            resolved_manifest=work_order.resolved_manifest,
            authority_decision=auth.snapshot,
            authority_hash=auth.authority_hash,
            reason="initial_work_order_admitted",
        )
    )
    await session.flush()
    return work_order, False


async def _load_owned_work_order(
    session: AsyncSession,
    *,
    order_id: str,
    actor_user_id: str,
    lock: bool = False,
) -> LegalWorkOrder:
    stmt = select(LegalWorkOrder).where(LegalWorkOrder.id == order_id)
    if lock:
        stmt = stmt.with_for_update()
    wo = (
        await session.execute(stmt.execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if wo is None:
        raise LegalAgentAccessError()
    if not await _can_act_for_owner_principal(session, actor_user_id, wo.owner_principal_id):
        raise LegalAgentAccessError()
    return wo


async def list_work_orders(
    session: AsyncSession,
    *,
    actor_user_id: str,
    matter_id: str | None = None,
) -> list[LegalWorkOrder]:
    principals = await _user_firm_principals(session, actor_user_id)
    if not principals:
        raise LegalAgentAccessError()
    stmt = select(LegalWorkOrder).where(LegalWorkOrder.owner_principal_id.in_(principals))
    if matter_id is not None:
        stmt = stmt.where(LegalWorkOrder.matter_id == matter_id)
    return list(
        (
            await session.execute(
                stmt.order_by(LegalWorkOrder.created_at.desc()).execution_options(
                    populate_existing=True
                )
            )
        ).scalars()
    )


async def get_work_order(
    session: AsyncSession,
    *,
    order_id: str,
    actor_user_id: str,
) -> tuple[LegalWorkOrder, list[LegalWorkOrderRevision]]:
    wo = await _load_owned_work_order(session, order_id=order_id, actor_user_id=actor_user_id)
    revs = list(
        (
            await session.execute(
                select(LegalWorkOrderRevision)
                .where(LegalWorkOrderRevision.work_order_id == wo.id)
                .order_by(LegalWorkOrderRevision.revision.asc())
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )
    return wo, revs


async def cancel_work_order(
    session: AsyncSession,
    *,
    order_id: str,
    actor_user_id: str,
    reason: str = "cancelled_by_firm",
) -> LegalWorkOrder:
    """Cancel a work order, propagate cancellation to child DurableTask, release reservation."""
    wo = await _load_owned_work_order(
        session, order_id=order_id, actor_user_id=actor_user_id, lock=True
    )
    if wo.state == "cancelled":
        return wo
    if wo.state in WORK_ORDER_TERMINAL_STATES:
        raise LegalWorkOrderConflictError(
            f"Cannot cancel work order in terminal state '{wo.state}'."
        )
    now = await task_service.database_time(session)
    wo.state = "cancelled"
    wo.state_reason = reason
    wo.cancelled_at = now
    wo.budget_reserved_tokens = 0
    wo.budget_reserved_cost_usd_nanos = 0
    wo.revision += 1

    child_task = await session.get(DurableTask, wo.durable_task_id, populate_existing=True)
    if child_task is not None and child_task.state not in task_service.TERMINAL:
        child_task.state = "cancelled"
        child_task.cancel_requested = True
        child_task.stop_reason = reason
        child_task.tokens_reserved = 0
        child_task.cost_reserved_usd_nanos = 0
        child_task.state_revision += 1

    session.add(
        LegalWorkOrderRevision(
            work_order_id=wo.id,
            revision=wo.revision,
            change_kind="cancel",
            actor_user_id=actor_user_id,
            actor_agent_id=wo.instructing_agent_id,
            input_scope_refs=wo.input_scope_refs,
            resolved_manifest=wo.resolved_manifest,
            authority_decision=wo.authority_snapshot,
            authority_hash=wo.authority_hash,
            reason=reason,
        )
    )
    await session.flush()
    return wo


async def propagate_parent_control(
    session: AsyncSession,
    *,
    parent_task_id: str,
    action: Literal["pause", "cancel", "expire"],
    reason: str = "parent_task_propagated",
) -> int:
    """Propagate parent task pause, cancel, or expiry to all attached legal work orders."""
    now = await task_service.database_time(session)
    orders = list(
        (
            await session.execute(
                select(LegalWorkOrder)
                .where(
                    LegalWorkOrder.parent_task_id == parent_task_id,
                    LegalWorkOrder.state.in_(WORK_ORDER_IN_FLIGHT_STATES),
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )
    for wo in orders:
        if action == "pause":
            await _pause_work_order_internal(
                session, wo, now=now, reason=reason, actor_user_id=None
            )
        else:
            target_state = "cancelled" if action == "cancel" else "expired"
            wo.state = target_state
            wo.state_reason = reason
            if action == "cancel":
                wo.cancelled_at = now
            wo.budget_reserved_tokens = 0
            wo.budget_reserved_cost_usd_nanos = 0
            wo.revision += 1
            child_task = await session.get(DurableTask, wo.durable_task_id, populate_existing=True)
            if child_task is not None and child_task.state not in task_service.TERMINAL:
                child_task.state = target_state
                child_task.cancel_requested = action == "cancel"
                child_task.stop_reason = reason
                child_task.tokens_reserved = 0
                child_task.cost_reserved_usd_nanos = 0
                child_task.state_revision += 1
            session.add(
                LegalWorkOrderRevision(
                    work_order_id=wo.id,
                    revision=wo.revision,
                    change_kind=action,
                    actor_user_id=None,
                    actor_agent_id=wo.instructing_agent_id,
                    input_scope_refs=wo.input_scope_refs,
                    resolved_manifest=wo.resolved_manifest,
                    authority_decision=wo.authority_snapshot,
                    authority_hash=wo.authority_hash,
                    reason=reason,
                )
            )
    await session.flush()
    return len(orders)


async def add_clarification(
    session: AsyncSession,
    *,
    order_id: str,
    actor_user_id: str,
    direction: Literal["question", "answer"],
    text: str,
) -> LegalWorkOrder:
    """Record a bounded clarification exchange on an active firm work order."""
    wo = await _load_owned_work_order(
        session, order_id=order_id, actor_user_id=actor_user_id, lock=True
    )
    if wo.state in WORK_ORDER_TERMINAL_STATES:
        raise LegalWorkOrderConflictError(
            f"Cannot add clarification to work order in state '{wo.state}'."
        )
    if wo.paused_at is not None:
        raise LegalAgentSuspendedError("Work order is paused.")

    instance = await session.get(
        LegalAgentInstance, wo.legal_agent_instance_id, populate_existing=True
    )
    if instance is None:
        raise LegalAgentAccessError()
    # Legal agent may only message its own firm's professional agent.
    validate_legal_agent_message_route(
        instance=instance,
        recipient_agent_id=wo.instructing_agent_id,
        work_order=wo,
    )

    if direction == "question":
        if wo.clarification_rounds_used >= wo.max_clarification_rounds:
            raise LegalWorkOrderConflictError(
                "Maximum clarification rounds reached for this work order.",
                code="clarification_limit_reached",
            )
        wo.clarification_rounds_used += 1
        wo.state = "waiting_clarification"
    else:
        wo.state = "working"

    now = await task_service.database_time(session)
    entries = list(wo.clarifications or [])
    entries.append(
        {
            "id": uuid.uuid4().hex,
            "round": wo.clarification_rounds_used,
            "direction": direction,
            "text": text.strip(),
            "actor_user_id": actor_user_id,
            "recorded_at": now.isoformat(),
        }
    )
    wo.clarifications = entries
    wo.revision += 1

    session.add(
        LegalWorkOrderRevision(
            work_order_id=wo.id,
            revision=wo.revision,
            change_kind="clarification",
            actor_user_id=actor_user_id,
            actor_agent_id=wo.instructing_agent_id,
            input_scope_refs=wo.input_scope_refs,
            resolved_manifest=wo.resolved_manifest,
            authority_decision=wo.authority_snapshot,
            authority_hash=wo.authority_hash,
            reason=f"clarification_{direction}_round_{wo.clarification_rounds_used}",
        )
    )
    await session.flush()
    return wo


async def _verify_manifest_still_current(
    session: AsyncSession,
    manifest: dict[str, Any],
) -> tuple[bool, str | None]:
    """Verify every version/hash recorded in a manifest is still live and unaltered."""
    matter_id = manifest.get("matter_id")
    if not matter_id:
        return False, "manifest_missing_matter"
    matter = await session.get(Inquiry, str(matter_id), populate_existing=True)
    if matter is None or matter.deleted_at is not None:
        return False, "matter_deleted"

    for entry in manifest.get("facts") or []:
        fact = await session.get(Fact, str(entry["fact_id"]), populate_existing=True)
        if (
            fact is None
            or fact.confirmation_state != "confirmed"
            or fact.deleted_at is not None
            or fact.retention_state == "deleted"
            or fact.version != entry["version"]
            or hashlib.sha256(fact.value.encode("utf-8")).hexdigest() != entry["value_sha256"]
        ):
            return False, f"confirmed_fact_changed:{entry['key']}"
        # Check if a newer confirmed fact superseded this key.
        newer = (
            await session.execute(
                select(Fact.id)
                .where(
                    Fact.inquiry_id == matter.id,
                    Fact.key == entry["key"],
                    Fact.confirmation_state == "confirmed",
                    Fact.deleted_at.is_(None),
                    Fact.id != fact.id,
                )
                .limit(1)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if newer is not None:
            return False, f"confirmed_fact_superseded:{entry['key']}"

    for entry in manifest.get("readings") or []:
        rv = await session.get(
            DocumentReadingVersion, str(entry["reading_id"]), populate_existing=True
        )
        if rv is None or rv.state != "confirmed" or rv.reading_hash != entry["reading_hash"]:
            return False, f"reading_changed:{entry['reading_id']}"

    for entry in manifest.get("documents") or []:
        dv = await session.get(
            PrivateDocumentVersion, str(entry["document_version_id"]), populate_existing=True
        )
        if (
            dv is None
            or dv.superseded
            or dv.retention_state != "retained"
            or (dv.sha256 or "") != entry["sha256"]
        ):
            return False, f"document_changed:{entry['document_version_id']}"

    return True, None


async def complete_work_order(
    session: AsyncSession,
    *,
    order_id: str,
    actor_user_id: str,
    status: str = "complete",
    body: dict[str, Any],
    evidence: list[dict[str, Any]] | None = None,
    validation_results: dict[str, Any] | None = None,
    limits: list[str] | None = None,
    unresolved_issues: list[str] | None = None,
    used_tokens: int = 0,
    used_cost_usd_nanos: int = 0,
    docx_diff_payload: dict[str, Any] | None = None,
    prepared_by: str = PREPARED_BY_PERSON,
) -> tuple[LegalWorkOrder, LegalWorkProduct, bool]:
    """Deliver a private LegalWorkProduct for a work order.

    `prepared_by` says who produced the body. Only the legal-agent runner, which
    metered its own model calls, passes PREPARED_BY_AGENT; the product is then
    labelled AI-prepared and its usage is accounted. Anything posted by a person
    through the API is labelled human-authored: it is not AI work, it carries no
    agent validation, and the person's token and cost figures are not recorded
    as model usage.

    - Archives late results inertly if the work order or child task is cancelled/expired.
    - Re-evaluates inherited authority (monotonic non-widening) and live manifest freshness.
    - Ignores any release/review status asserted by the legal agent (always private & unreviewed).
    - Never creates or sends any client message.
    """
    if status not in WORK_PRODUCT_STATUSES:
        raise LegalWorkOrderConflictError(f"Invalid work product status: {status}")
    if prepared_by not in (PREPARED_BY_AGENT, PREPARED_BY_PERSON):
        raise LegalWorkOrderConflictError(f"Invalid prepared_by: {prepared_by}")
    ai_prepared = prepared_by == PREPARED_BY_AGENT
    if not ai_prepared:
        used_tokens = 0
        used_cost_usd_nanos = 0
        if validation_results:
            validation_results = {"asserted_by_person": dict(validation_results)}
        limits = [*(limits or []), HUMAN_AUTHORED_LIMIT]

    wo = await _load_owned_work_order(
        session, order_id=order_id, actor_user_id=actor_user_id, lock=True
    )
    now = await task_service.database_time(session)
    child_task = await session.get(DurableTask, wo.durable_task_id, populate_existing=True)

    # Check if work order or child task expired by wall clock.
    expired_now = wo.expires_at is not None and wo.expires_at <= now
    if expired_now and wo.state not in WORK_ORDER_TERMINAL_STATES:
        wo.state = "expired"
        wo.state_reason = "deadline_or_expiry_exceeded"
        wo.budget_reserved_tokens = 0
        wo.budget_reserved_cost_usd_nanos = 0
        if child_task is not None and child_task.state not in task_service.TERMINAL:
            child_task.state = "expired"
            child_task.stop_reason = "deadline_or_expiry_exceeded"
            child_task.tokens_reserved = 0
            child_task.cost_reserved_usd_nanos = 0
            child_task.state_revision += 1

    # Late-result inert archival (Req 2.6).
    is_terminated = (
        wo.state in ("cancelled", "expired", "invalidated")
        or (child_task is not None and child_task.state in ("cancelled", "expired"))
    )
    next_version = (
        len(
            (
                await session.execute(
                    select(LegalWorkProduct.id).where(LegalWorkProduct.work_order_id == wo.id)
                )
            ).scalars().all()
        )
        + 1
    )

    if is_terminated:
        manifest_hash = hash_payload(wo.resolved_manifest)
        inert_product = LegalWorkProduct(
            work_order_id=wo.id,
            work_order_revision=wo.revision,
            product_version=next_version,
            owner_principal_id=wo.owner_principal_id,
            matter_id=wo.matter_id,
            legal_agent_instance_id=wo.legal_agent_instance_id,
            task_type=wo.task_type,
            capability_version_id=wo.capability_version_id,
            status="no_supported_result",
            is_private=True,
            ai_prepared=ai_prepared,
            human_reviewed=False,
            archived_inert=True,
            body={"archived_inert": True, "original_state": wo.state},
            evidence=[],
            validation_results={"archived_inert": True},
            limits=["late_result_archived_inert"],
            unresolved_issues=["work_order_terminated_before_delivery"],
            usage={
                "tokens_used": used_tokens,
                "cost_usd_nanos": used_cost_usd_nanos,
            },
            resolved_input_manifest=wo.resolved_manifest,
            manifest_hash=manifest_hash,
            content_hash=hash_payload({"archived_inert": True, "work_order_id": wo.id}),
            invalidated_at=now,
            invalidation_reason=f"late_result_after_{wo.state}",
            docx_diff_payload=None,
        )
        session.add(inert_product)
        late = list(wo.late_results or [])
        late.append(
            {
                "archived_at": now.isoformat(),
                "work_order_state": wo.state,
                "content_hash": hash_payload(body),
            }
        )
        wo.late_results = late
        wo.revision += 1
        session.add(
            LegalWorkOrderRevision(
                work_order_id=wo.id,
                revision=wo.revision,
                change_kind="late_result_archived",
                actor_user_id=actor_user_id,
                actor_agent_id=wo.legal_agent_id,
                input_scope_refs=wo.input_scope_refs,
                resolved_manifest=wo.resolved_manifest,
                authority_decision=wo.authority_snapshot,
                authority_hash=wo.authority_hash,
                reason=f"late_result_after_{wo.state}",
            )
        )
        await session.flush()
        return wo, inert_product, True

    if wo.paused_at is not None:
        raise LegalAgentSuspendedError("Work order is paused and cannot accept delivery.")

    # Re-evaluate inherited authority with monotonic non-widening before delivery.
    instance = await session.get(
        LegalAgentInstance, wo.legal_agent_instance_id, populate_existing=True
    )
    if instance is None:
        raise LegalAgentAccessError()
    profile = await session.get(LawyerProfile, instance.profile_id, populate_existing=True)
    matter = await session.get(Inquiry, wo.matter_id, populate_existing=True)
    cap = await session.get(
        LegalAgentCapabilityVersion, wo.capability_version_id, populate_existing=True
    )
    tt = await session.get(LegalTaskTypeVersion, wo.task_type_version_id, populate_existing=True)
    if profile is None or matter is None or cap is None or tt is None:
        raise LegalAgentAccessError()

    try:
        recheck = await evaluate_inherited_authority(
            session,
            instance=instance,
            profile=profile,
            matter=matter,
            actor_user_id=actor_user_id,
            task_type_version=tt,
            capability_version=cap,
            jurisdiction=wo.jurisdiction,
            source_scope=wo.source_scope,
            input_scope_refs=wo.input_scope_refs,
            mandate_id=wo.mandate_id,
            existing_work_order=wo,
        )
    except LegalAgentAuthorityError as exc:
        wo.state = "invalidated"
        wo.state_reason = "authority_revoked"
        wo.budget_reserved_tokens = 0
        wo.budget_reserved_cost_usd_nanos = 0
        wo.revision += 1
        if child_task is not None and child_task.state not in task_service.TERMINAL:
            child_task.state = "cancelled"
            child_task.stop_reason = "authority_revoked"
            child_task.tokens_reserved = 0
            child_task.cost_reserved_usd_nanos = 0
            child_task.state_revision += 1
        await session.flush()
        raise LegalAgentAuthorityError(
            f"Authority revoked or narrowed before delivery ({exc.code}).",
            code="authority_revoked",
            reasons=exc.reasons,
        ) from exc

    # Re-verify that every input in resolved_manifest is still live & unaltered.
    manifest_ok, manifest_reason = await _verify_manifest_still_current(
        session, wo.resolved_manifest
    )
    if not manifest_ok:
        wo.state = "invalidated"
        wo.state_reason = manifest_reason or "input_changed"
        wo.budget_reserved_tokens = 0
        wo.budget_reserved_cost_usd_nanos = 0
        wo.revision += 1
        await session.flush()
        raise LegalAgentAuthorityError(
            f"Work order input changed during execution ({manifest_reason}).",
            code="input_changed",
            reasons=(manifest_reason or "input_changed",),
        )

    # Enforce budget ceiling; exhaustion yields explicit partial result with no further spend.
    final_status = status
    final_limits = list(limits or [])
    if used_tokens > wo.budget_max_tokens or used_cost_usd_nanos > wo.budget_max_cost_usd_nanos:
        final_status = "partial"
        final_limits.append("budget_exhausted")
        used_tokens = min(used_tokens, wo.budget_max_tokens)
        used_cost_usd_nanos = min(used_cost_usd_nanos, wo.budget_max_cost_usd_nanos)

    # Validate docx_diff_payload binding if provided (must bind to a reading hash).
    clean_docx_payload: dict[str, Any] | None = None
    if docx_diff_payload is not None:
        reading_hash = str(docx_diff_payload.get("reading_hash", "")).strip()
        if not reading_hash:
            raise LegalWorkOrderConflictError(
                "docx_diff_payload must include reading_hash bound to a selected reading.",
                code="missing_reading_hash",
            )
        clean_docx_payload = dict(docx_diff_payload)

    # Strip any asserted review/release claims from legal agent body (Req 4.3).
    sanitized_body = dict(body)
    sanitized_body.pop("release_approved", None)
    sanitized_body.pop("human_reviewed", None)
    sanitized_body.pop("auto_release", None)

    manifest_hash = hash_payload(wo.resolved_manifest)
    usage_record = {
        "owner_principal_id": wo.owner_principal_id,
        "matter_id": wo.matter_id,
        "parent_task_id": wo.parent_task_id,
        "work_order_id": wo.id,
        "capability_version_id": wo.capability_version_id,
        "task_type": wo.task_type,
        "tokens_used": used_tokens,
        "cost_usd_nanos": used_cost_usd_nanos,
    }
    content_hash = hash_payload(
        {
            "body": sanitized_body,
            "evidence": evidence or [],
            "manifest_hash": manifest_hash,
            "status": final_status,
        }
    )

    product = LegalWorkProduct(
        work_order_id=wo.id,
        work_order_revision=wo.revision,
        product_version=next_version,
        owner_principal_id=wo.owner_principal_id,
        matter_id=wo.matter_id,
        legal_agent_instance_id=wo.legal_agent_instance_id,
        task_type=wo.task_type,
        capability_version_id=wo.capability_version_id,
        status=final_status,
        is_private=True,
        ai_prepared=ai_prepared,
        human_reviewed=False,
        archived_inert=False,
        body=sanitized_body,
        evidence=list(evidence or []),
        validation_results=dict(validation_results or {}),
        limits=final_limits,
        unresolved_issues=list(unresolved_issues or []),
        usage=usage_record,
        resolved_input_manifest=wo.resolved_manifest,
        manifest_hash=manifest_hash,
        content_hash=content_hash,
        docx_diff_payload=clean_docx_payload,
    )
    session.add(product)
    await session.flush()

    wo.state = "delivered"
    wo.completed_at = now
    wo.budget_used_tokens = used_tokens
    wo.budget_used_cost_usd_nanos = used_cost_usd_nanos
    wo.budget_reserved_tokens = 0
    wo.budget_reserved_cost_usd_nanos = 0
    wo.authority_snapshot = recheck.snapshot
    wo.authority_hash = recheck.authority_hash
    wo.revision += 1

    if child_task is not None and child_task.state not in task_service.TERMINAL:
        child_task.state = "succeeded"
        child_task.tokens_used = used_tokens
        child_task.tokens_reserved = 0
        child_task.cost_accounted_usd_nanos = used_cost_usd_nanos
        child_task.cost_reserved_usd_nanos = 0
        child_task.state_revision += 1

    session.add(
        LegalWorkOrderRevision(
            work_order_id=wo.id,
            revision=wo.revision,
            change_kind="complete",
            actor_user_id=actor_user_id,
            actor_agent_id=wo.legal_agent_id,
            input_scope_refs=wo.input_scope_refs,
            resolved_manifest=wo.resolved_manifest,
            authority_decision=recheck.snapshot,
            authority_hash=recheck.authority_hash,
            reason=f"work_product_delivered_v{next_version}",
        )
    )
    await session.flush()
    return wo, product, False


# --------------------------------------------------------------------------- invalidation on change


def _product_depends_on(
    product: LegalWorkProduct,
    work_order: LegalWorkOrder | None,
    *,
    fact_key: str | None = None,
    fact_id: str | None = None,
    reading_id: str | None = None,
    document_id: str | None = None,
    screening_id: str | None = None,
    consent_id: str | None = None,
    policy_config_id: str | None = None,
) -> bool:
    # If no specific filter is given, invalidate all products on the matter.
    if not any(
        [fact_key, fact_id, reading_id, document_id, screening_id, consent_id, policy_config_id]
    ):
        return True
    manifest = product.resolved_input_manifest or {}
    if fact_key or fact_id:
        for f in manifest.get("facts") or []:
            if (fact_key and f.get("key") == fact_key) or (fact_id and f.get("fact_id") == fact_id):
                return True
    if reading_id:
        for r in manifest.get("readings") or []:
            if r.get("reading_id") == reading_id:
                return True
    if document_id:
        for d in manifest.get("documents") or []:
            if d.get("document_id") == document_id:
                return True
        for r in manifest.get("readings") or []:
            if r.get("document_id") == document_id:
                return True
    if work_order is not None:
        if screening_id and work_order.screening_id == screening_id:
            return True
        if consent_id and work_order.substantive_consent_id == consent_id:
            return True
        if policy_config_id and work_order.policy_config_id == policy_config_id:
            return True
    return False


async def invalidate_derived_work_products(
    session: AsyncSession,
    *,
    matter_id: str,
    reason: str,
    fact_key: str | None = None,
    fact_id: str | None = None,
    reading_id: str | None = None,
    document_id: str | None = None,
    screening_id: str | None = None,
    consent_id: str | None = None,
    policy_config_id: str | None = None,
) -> list[str]:
    """Invalidate derived LegalWorkProducts and block in-flight LegalWorkOrders when
    authority, screening, substantive consent, a reading, or a confirmed fact changes.
    """
    now = await task_service.database_time(session)
    orders_by_id = {
        wo.id: wo
        for wo in (
            await session.execute(
                select(LegalWorkOrder)
                .where(LegalWorkOrder.matter_id == matter_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalars()
    }
    products = list(
        (
            await session.execute(
                select(LegalWorkProduct)
                .where(
                    LegalWorkProduct.matter_id == matter_id,
                    LegalWorkProduct.invalidated_at.is_(None),
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )

    invalidated_ids: list[str] = []
    for product in products:
        wo = orders_by_id.get(product.work_order_id)
        if _product_depends_on(
            product,
            wo,
            fact_key=fact_key,
            fact_id=fact_id,
            reading_id=reading_id,
            document_id=document_id,
            screening_id=screening_id,
            consent_id=consent_id,
            policy_config_id=policy_config_id,
        ):
            product.invalidated_at = now
            product.invalidation_reason = reason
            product.revision += 1
            invalidated_ids.append(product.id)

    # Also invalidate non-terminal in-flight work orders depending on the changed input/authority.
    for wo in orders_by_id.values():
        if wo.state not in WORK_ORDER_IN_FLIGHT_STATES:
            continue
        dummy_product = LegalWorkProduct(
            work_order_id=wo.id,
            work_order_revision=wo.revision,
            product_version=0,
            owner_principal_id=wo.owner_principal_id,
            matter_id=wo.matter_id,
            legal_agent_instance_id=wo.legal_agent_instance_id,
            task_type=wo.task_type,
            capability_version_id=wo.capability_version_id,
            resolved_input_manifest=wo.resolved_manifest,
            manifest_hash="",
            content_hash="",
        )
        if _product_depends_on(
            dummy_product,
            wo,
            fact_key=fact_key,
            fact_id=fact_id,
            reading_id=reading_id,
            document_id=document_id,
            screening_id=screening_id,
            consent_id=consent_id,
            policy_config_id=policy_config_id,
        ):
            wo.state = "invalidated"
            wo.state_reason = reason
            wo.budget_reserved_tokens = 0
            wo.budget_reserved_cost_usd_nanos = 0
            wo.revision += 1
            child_task = await session.get(DurableTask, wo.durable_task_id, populate_existing=True)
            if child_task is not None and child_task.state not in task_service.TERMINAL:
                child_task.state = "cancelled"
                child_task.stop_reason = reason
                child_task.tokens_reserved = 0
                child_task.cost_reserved_usd_nanos = 0
                child_task.state_revision += 1
            session.add(
                LegalWorkOrderRevision(
                    work_order_id=wo.id,
                    revision=wo.revision,
                    change_kind="invalidate",
                    actor_user_id=None,
                    actor_agent_id=wo.instructing_agent_id,
                    input_scope_refs=wo.input_scope_refs,
                    resolved_manifest=wo.resolved_manifest,
                    authority_decision=wo.authority_snapshot,
                    authority_hash=wo.authority_hash,
                    reason=reason,
                )
            )
    await session.flush()
    return invalidated_ids


async def check_work_product_freshness(
    session: AsyncSession,
    product: LegalWorkProduct,
) -> LegalWorkProduct:
    """Live freshness check so a stale cached work product is never served after change."""
    if product.invalidated_at is not None:
        return product
    now = await task_service.database_time(session)
    wo = await session.get(LegalWorkOrder, product.work_order_id, populate_existing=True)
    if wo is not None:
        scr = await session.get(ConflictScreening, wo.screening_id, populate_existing=True)
        if (
            scr is None
            or scr.state != CLEARED
            or scr.revision != wo.screening_revision
            or (scr.expires_at is not None and scr.expires_at <= now)
        ):
            product.invalidated_at = now
            product.invalidation_reason = "screening_changed_or_revoked"
            product.revision += 1
            await session.flush()
            return product
        consent = await session.get(
            SubstantiveConsent, wo.substantive_consent_id, populate_existing=True
        )
        if (
            consent is None
            or consent.revoked_at is not None
            or consent.expires_at <= now
            or consent.revision != wo.substantive_consent_revision
        ):
            product.invalidated_at = now
            product.invalidation_reason = "substantive_consent_changed_or_revoked"
            product.revision += 1
            await session.flush()
            return product

    ok, reason = await _verify_manifest_still_current(session, product.resolved_input_manifest)
    if not ok:
        product.invalidated_at = now
        product.invalidation_reason = reason or "input_changed"
        product.revision += 1
        await session.flush()
    return product


async def get_work_product(
    session: AsyncSession,
    *,
    product_id: str,
    actor_user_id: str,
) -> LegalWorkProduct:
    """Firm-only read of a private LegalWorkProduct with live invalidation check."""
    product = await session.get(LegalWorkProduct, product_id, populate_existing=True)
    if product is None:
        raise LegalAgentAccessError()
    if not await _can_act_for_owner_principal(session, actor_user_id, product.owner_principal_id):
        raise LegalAgentAccessError()
    return await check_work_product_freshness(session, product)


# --------------------------------------------------------------------------- tracked-change DOCX


_CONTENT_TYPES_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
    '  <Default Extension="rels"'
    ' ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
    '  <Default Extension="xml" ContentType="application/xml"/>\n'
    '  <Override PartName="/word/document.xml"'
    ' ContentType="application/vnd.openxmlformats-officedocument.'
    'wordprocessingml.document.main+xml"/>\n'
    '  <Override PartName="/word/comments.xml"'
    ' ContentType="application/vnd.openxmlformats-officedocument.'
    'wordprocessingml.comments+xml"/>\n'
    '  <Override PartName="/docProps/core.xml"'
    ' ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>\n'
    "</Types>\n"
)

_ROOT_RELS_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
    '  <Relationship Id="rId1"'
    ' Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"'
    ' Target="word/document.xml"/>\n'
    '  <Relationship Id="rId2"'
    ' Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"'
    ' Target="docProps/core.xml"/>\n'
    "</Relationships>\n"
)

_DOCUMENT_RELS_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
    '  <Relationship Id="rId1"'
    ' Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"'
    ' Target="comments.xml"/>\n'
    "</Relationships>\n"
)


def export_tracked_changes_docx(
    product: LegalWorkProduct,
    *,
    author_fallback: str = "AI Legal Agent",
) -> tuple[bytes, dict[str, Any]]:
    """Generate a valid OOXML `.docx` with `<w:ins>`, `<w:del>`, and `<w:comment>` markup.

    Uses only Python stdlib (`zipfile`, `io`, `xml.sax.saxutils`). Zero extra dependencies.
    Bound to the selected reading's hash and marked as proposed redline (never operative text).
    """
    if product.archived_inert:
        raise LegalWorkOrderConflictError(
            "Cannot export an inert archived work product.", code="work_product_inert"
        )
    if product.invalidated_at is not None:
        raise LegalWorkOrderConflictError(
            f"Cannot export invalidated work product ({product.invalidation_reason}).",
            code="work_product_invalidated",
        )
    payload = product.docx_diff_payload
    if not isinstance(payload, dict):
        raise LegalWorkOrderConflictError(
            "Work product does not include a tracked-change DOCX diff payload.",
            code="docx_payload_missing",
        )

    reading_id = str(payload.get("reading_id", "")).strip()
    reading_hash = str(payload.get("reading_hash", "")).strip()
    if not reading_hash:
        raise LegalWorkOrderConflictError(
            "Tracked-change DOCX export requires a bound reading_hash.",
            code="missing_reading_hash",
        )
    title = str(payload.get("title") or f"Proposed Redline ({product.task_type})")
    changes = payload.get("changes") or []
    unsupported_features = [str(f) for f in (payload.get("unsupported_features") or [])]
    iso_now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    rev_id = 1
    comment_id = 0
    comment_xml_parts: list[str] = []
    paragraph_runs: list[str] = []

    for item in changes:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind", "equal")).strip().lower()
        text_val = str(item.get("text", ""))
        author = str(item.get("author") or author_fallback)
        change_date = str(item.get("date") or iso_now)
        comment_text = item.get("comment")

        c_start = ""
        c_end = ""
        if comment_text:
            cid_str = str(comment_id)
            c_start = f'<w:commentRangeStart w:id={xml_quoteattr(cid_str)}/>'
            c_end = (
                f'<w:commentRangeEnd w:id={xml_quoteattr(cid_str)}/>'
                f'<w:r><w:commentReference w:id={xml_quoteattr(cid_str)}/></w:r>'
            )
            comment_xml_parts.append(
                f'<w:comment w:id={xml_quoteattr(cid_str)} '
                f'w:author={xml_quoteattr(author)} w:date={xml_quoteattr(change_date)}>'
                f'<w:p><w:r><w:t xml:space="preserve">{xml_escape(str(comment_text))}'
                f"</w:t></w:r></w:p></w:comment>"
            )
            comment_id += 1

        if kind == "ins":
            rid = str(rev_id)
            rev_id += 1
            run_xml = (
                f"{c_start}"
                f'<w:ins w:id={xml_quoteattr(rid)} w:author={xml_quoteattr(author)} '
                f'w:date={xml_quoteattr(change_date)}>'
                f'<w:r><w:t xml:space="preserve">{xml_escape(text_val)}</w:t></w:r>'
                f"</w:ins>"
                f"{c_end}"
            )
            paragraph_runs.append(run_xml)
        elif kind == "del":
            rid = str(rev_id)
            rev_id += 1
            run_xml = (
                f"{c_start}"
                f'<w:del w:id={xml_quoteattr(rid)} w:author={xml_quoteattr(author)} '
                f'w:date={xml_quoteattr(change_date)}>'
                f'<w:r><w:delText xml:space="preserve">{xml_escape(text_val)}</w:delText></w:r>'
                f"</w:del>"
                f"{c_end}"
            )
            paragraph_runs.append(run_xml)
        else:
            run_xml = (
                f"{c_start}"
                f'<w:r><w:t xml:space="preserve">{xml_escape(text_val)}</w:t></w:r>'
                f"{c_end}"
            )
            paragraph_runs.append(run_xml)

    notice = (
        f"PROPOSED REDLINE ONLY (NOT OPERATIVE TEXT) | "
        f"Work Product: {product.id} v{product.product_version} | "
        f"Reading: {reading_id or 'unspecified'} | Reading Hash: {reading_hash}"
    )
    body_paragraphs = [
        f'<w:p><w:r><w:t xml:space="preserve">{xml_escape(notice)}</w:t></w:r></w:p>',
        f"<w:p>{''.join(paragraph_runs)}</w:p>",
    ]
    if unsupported_features:
        uf_line = "Unrepresented document features: " + ", ".join(unsupported_features)
        body_paragraphs.append(
            f'<w:p><w:r><w:t xml:space="preserve">{xml_escape(uf_line)}</w:t></w:r></w:p>'
        )

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(body_paragraphs)}<w:sectPr/></w:body>"
        "</w:document>"
    )
    comments_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"{''.join(comment_xml_parts)}"
        "</w:comments>"
    )
    core_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties '
        'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        f"<dc:title>{xml_escape(title)}</dc:title>"
        f"<dc:creator>{xml_escape(author_fallback)}</dc:creator>"
        f"<dc:description>{xml_escape(notice)}</dc:description>"
        f'<dcterms:created xsi:type="dcterms:W3CDTF">{iso_now}</dcterms:created>'
        "</cp:coreProperties>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _CONTENT_TYPES_XML.encode("utf-8"))
        zf.writestr("_rels/.rels", _ROOT_RELS_XML.encode("utf-8"))
        zf.writestr("word/_rels/document.xml.rels", _DOCUMENT_RELS_XML.encode("utf-8"))
        zf.writestr("docProps/core.xml", core_xml.encode("utf-8"))
        zf.writestr("word/document.xml", document_xml.encode("utf-8"))
        zf.writestr("word/comments.xml", comments_xml.encode("utf-8"))

    docx_bytes = buf.getvalue()
    metadata = {
        "work_product_id": product.id,
        "product_version": product.product_version,
        "reading_id": reading_id,
        "reading_hash": reading_hash,
        "unsupported_features": unsupported_features,
        "proposed_only": True,
        "sha256": hashlib.sha256(docx_bytes).hexdigest(),
    }
    return docx_bytes, metadata
