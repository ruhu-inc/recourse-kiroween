"""Service layer for Legal Agents Phase 2 (M9), Phase 3 (M10), and Work Plans.

Implements:
- Coordinated Work Plans & Internal Cost Estimates (Groups 5.4, 8.3-8.4):
  ordered multi-step plans with DAG dependency checks, live work-product freshness
  verification, payment-before-start gating via `billing.check_quote_work_release`,
  and internal cost estimates strictly labeled `firm_internal_cost` (never client price).
- M9 Bulk Review (Group 10.1):
  versioned multi-document review sets with per-document matter & screening/consent
  gate checks, staged budget approvals, per-document coverage transitions
  (`unread` | `read` | `partial` | `failed`), and strict refusal of set-level
  conclusions unless 100% of documents are `read` (and not sampled).
- M9 Open-Web Research (Group 10.2):
  governed open-web research via `app.research.jurisdictions.build_registry`,
  query minimization stripping client/party identifiers, rejection of URLs extracted
  from untrusted documents/messages or targeting private/internal networks, and
  storage strictly as `untrusted_web_finding` (never official authority, always
  requiring exact human review) with professional verification.
- M10 Negotiation Support (Group 11.1):
  matter-bound client `NegotiationAuthority`, draft `NegotiationPosition` where legal
  agents are strictly blocked from external contact, default-prohibited `negotiate`
  policy enforcement, approved-channel checks, and dual client + professional exact
  approvals for binding/settlement positions.
- M10 Filing Preparation & Submission (Group 11.2):
  matter-bound `FilingPackage` (deadlines always start `unconfirmed_candidate`),
  exact client authorization + professional package approval + forum/deadline/fee
  confirmation, always-`human_required` idempotent `FilingSubmission` under
  `action_identity`, and reconciliation of `uncertain` submissions.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import re
import uuid
from datetime import datetime
from typing import Any, Literal
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.billing import Invoice, Quote
from app.models.documents import PrivateDocument, PrivateDocumentVersion
from app.models.durable import DurableTask
from app.models.identity import AgentIdentity
from app.models.inquiry import Inquiry
from app.models.legal_agents import (
    INITIAL_TASK_TYPES,
    LEGAL_AGENT_TYPE,
    WORK_ORDER_IN_FLIGHT_STATES,
    WORK_ORDER_TERMINAL_STATES,
    LegalAgentCapabilityVersion,
    LegalAgentInstance,
    LegalTaskTypeVersion,
    LegalWorkOrder,
    LegalWorkOrderRevision,
    LegalWorkProduct,
)
from app.models.legal_agents_phases import (
    ALL_LEGAL_TASK_TYPES,
    BULK_DOC_COVERAGE_STATES,
    COST_LABEL_FIRM_INTERNAL,
    FILING_SUBMISSION_CHANNELS,
    NEGOTIATION_ACTION_MODES,
    PHASE_TASK_TYPE_LABELS,
    PHASE_TASK_TYPES,
    WEB_FINDING_PROVENANCE,
    WEB_URL_SOURCES,
    BulkReviewDocumentCoverage,
    BulkReviewSet,
    FilingPackage,
    FilingSubmission,
    LegalWorkPlan,
    LegalWorkPlanStep,
    NegotiationAuthority,
    NegotiationPosition,
    WebResearchFinding,
)
from app.models.professional import AgentConfiguration, LawyerProfile
from app.research.jurisdictions.base import minimize_legal_query
from app.research.jurisdictions.registry import JurisdictionRegistry, build_registry
from app.services import billing, legal_agents, professional_service, screening, task_service
from app.services.authority import PERM_EDIT, PERM_PUBLISH, PERM_REVIEW
from app.services.durable_step import hash_payload

_ISO_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_BINDING_POSITION_KINDS = frozenset(
    {"settlement_offer", "acceptance", "waiver", "binding_agreement"}
)
_FORBIDDEN_INTERNAL_HOST_SUFFIXES = (
    ".local",
    ".internal",
    ".localhost",
    ".lan",
    ".home",
    ".arpa",
)
_FORBIDDEN_EXACT_HOSTS = frozenset(
    {"localhost", "metadata.google.internal", "metadata", "169.254.169.254"}
)

_TASK_BASE_ESTIMATE_SECONDS: dict[str, int] = {
    "legal_research": 90,
    "contract_review": 120,
    "document_summary": 60,
    "document_comparison": 100,
    "legal_drafting": 150,
    "citation_check": 75,
    "bulk_review": 300,
    "web_research": 90,
    "negotiation_support": 120,
    "filing_preparation": 180,
}

_TASK_DEFAULT_COST_MINOR: dict[str, int] = {
    "legal_research": 50,
    "contract_review": 65,
    "document_summary": 35,
    "document_comparison": 55,
    "legal_drafting": 80,
    "citation_check": 40,
    "bulk_review": 120,
    "web_research": 50,
    "negotiation_support": 75,
    "filing_preparation": 90,
}


# --------------------------------------------------------------------------- phase catalogue


async def ensure_phase_catalogue_seeded(
    session: AsyncSession,
) -> tuple[LegalAgentCapabilityVersion, list[LegalTaskTypeVersion]]:
    """Idempotently ensure M8 + M9/M10 draft task types exist (never seeded enabled)."""
    cap, base_types = await legal_agents.ensure_catalogue_seeded(session)
    existing = {
        row.task_type: row
        for row in (
            await session.execute(
                select(LegalTaskTypeVersion).where(LegalTaskTypeVersion.version == "1")
            )
        ).scalars()
    }
    phase_rows: list[LegalTaskTypeVersion] = list(base_types)
    for task_type in PHASE_TASK_TYPES:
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
                default_max_tokens=250000 if task_type == "bulk_review" else 150000,
                max_tokens_ceiling=1000000 if task_type == "bulk_review" else 500000,
                default_max_cost_usd_nanos=1200000000
                if task_type == "bulk_review"
                else 750000000,
                max_cost_usd_nanos_ceiling=5000000000
                if task_type == "bulk_review"
                else 3000000000,
                evaluation_suite_ref=f"LA-suite-{task_type.replace('_', '-')}-v1",
            )
            session.add(row)
            await session.flush()
        phase_rows.append(row)
    return cap, phase_rows


async def enable_phase_task_type_scope(
    session: AsyncSession,
    *,
    task_type: str,
    capability_version_id: str,
    jurisdiction: str,
    source_scope: str,
    operator_subject: str,
    evaluation_evidence_refs: list[str],
) -> LegalTaskTypeVersion:
    """Operator enablement for M8 or Phase 2/3 task types (refuses fixture scopes)."""
    if task_type in INITIAL_TASK_TYPES:
        return await legal_agents.enable_task_type_scope(
            session,
            task_type=task_type,
            capability_version_id=capability_version_id,
            jurisdiction=jurisdiction,
            source_scope=source_scope,
            operator_subject=operator_subject,
            evaluation_evidence_refs=evaluation_evidence_refs,
        )
    if task_type not in PHASE_TASK_TYPES:
        raise legal_agents.LegalAgentUnsupportedTaskTypeError(f"Unknown task type: {task_type}")
    if legal_agents._is_fixture_scope(source_scope):
        raise legal_agents.LegalAgentCapabilityError(
            "Fixture scopes cannot be enabled.", code="fixture_scope_forbidden"
        )
    if not evaluation_evidence_refs:
        raise legal_agents.LegalAgentCapabilityError(
            "Evaluation evidence references are required before enablement.",
            code="evaluation_evidence_required",
        )
    cap = await session.get(
        LegalAgentCapabilityVersion, capability_version_id, populate_existing=True
    )
    if cap is None or cap.supplier != "platform":
        raise legal_agents.LegalAgentCapabilityError(
            "Capability version not found or not platform-supplied."
        )
    if cap.state == "suspended" or cap.suspended_at is not None:
        raise legal_agents.LegalAgentSuspendedError("Cannot enable a suspended capability version.")

    await ensure_phase_catalogue_seeded(session)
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
        raise legal_agents.LegalAgentUnsupportedTaskTypeError(f"Task type not found: {task_type}")
    if tt.state == "suspended" or tt.suspended_at is not None:
        raise legal_agents.LegalAgentSuspendedError("Cannot enable a suspended task type.")

    now = await task_service.database_time(session)
    cap.state = "enabled"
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
    tt.state = "enabled"
    tt.revision += 1
    await session.flush()
    return tt


async def provision_phase_legal_agents(
    session: AsyncSession,
    *,
    profile_id: str,
    actor_user_id: str,
    capability_version_id: str | None = None,
) -> list[LegalAgentInstance]:
    """Provision Phase 2 & Phase 3 LegalAgentInstances for a verified, published profile."""
    profile = await session.get(LawyerProfile, profile_id, populate_existing=True)
    if profile is None:
        raise legal_agents.LegalAgentAccessError()
    if not await legal_agents._can_act_for_professional_agent(
        session, actor_user_id, profile.agent_id, permissions=(PERM_EDIT, PERM_PUBLISH)
    ):
        raise legal_agents.LegalAgentAccessError()
    act_status = await professional_service.agent_may_act_now(session, profile.agent_id)
    if not act_status.allowed:
        raise legal_agents.LegalAgentEligibilityError(
            f"Profile is not eligible to provision legal agents ({act_status.code or 'ineligible'})"
        )

    default_cap, _ = await ensure_phase_catalogue_seeded(session)
    if capability_version_id is not None:
        cap = await session.get(
            LegalAgentCapabilityVersion, capability_version_id, populate_existing=True
        )
        if cap is None or cap.supplier != "platform":
            raise legal_agents.LegalAgentCapabilityError(
                "Requested capability version was not found or is not platform-supplied."
            )
    else:
        cap = default_cap

    owner_key = legal_agents.owner_principal_id_for_profile(profile)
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
    for task_type in PHASE_TASK_TYPES:
        inst = existing_rows.get(task_type)
        if inst is not None:
            instances.append(inst)
            continue
        label = PHASE_TASK_TYPE_LABELS[task_type]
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


async def submit_any_legal_work_order(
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
) -> tuple[LegalWorkOrder, bool]:
    """Submit an M8 or Phase 2/3 legal work order under full inherited authority checks."""
    if task_type in INITIAL_TASK_TYPES:
        return await legal_agents.submit_work_order(
            session,
            profile_id=profile_id,
            actor_user_id=actor_user_id,
            matter_id=matter_id,
            task_type=task_type,
            instruction=instruction,
            represented_party=represented_party,
            jurisdiction=jurisdiction,
            relevant_dates=relevant_dates,
            desired_output=desired_output,
            input_scope_refs=input_scope_refs,
            idempotency_key=idempotency_key,
            source_scope=source_scope,
            parent_task_id=parent_task_id,
            mandate_id=mandate_id,
        )
    if task_type not in PHASE_TASK_TYPES:
        raise legal_agents.LegalAgentUnsupportedTaskTypeError(f"Unsupported task type: {task_type}")

    profile = await session.get(LawyerProfile, profile_id, populate_existing=True)
    if profile is None:
        raise legal_agents.LegalAgentAccessError()
    prof_agent = await session.get(AgentIdentity, profile.agent_id, populate_existing=True)
    if prof_agent is None or prof_agent.agent_type == "personal":
        raise legal_agents.LegalAgentEligibilityError(
            "Personal agents cannot submit legal work orders."
        )
    if not await legal_agents._can_act_for_professional_agent(
        session, actor_user_id, profile.agent_id, permissions=(PERM_REVIEW, PERM_EDIT, PERM_PUBLISH)
    ):
        raise legal_agents.LegalAgentAccessError()

    owner_key = legal_agents.owner_principal_id_for_profile(profile)
    instance = (
        await session.execute(
            select(LegalAgentInstance)
            .where(
                LegalAgentInstance.owner_principal_id == owner_key,
                LegalAgentInstance.task_type == task_type,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if instance is None:
        raise legal_agents.LegalAgentEligibilityError(
            f"Legal agent for task type '{task_type}' is not provisioned for this firm",
            code="legal_agent_not_provisioned",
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
            raise legal_agents.LegalWorkOrderConflictError(
                "Idempotency key was already used with a different work order payload.",
                code="idempotency_conflict",
            )
        return existing, True

    matter = await session.get(Inquiry, matter_id, populate_existing=True)
    if matter is None or matter.deleted_at is not None:
        raise legal_agents.LegalAgentAccessError()

    # Validate parent task ownership, matter binding, and active state before any private read.
    parent_task: DurableTask | None = None
    if parent_task_id is not None:
        parent_task = await session.get(DurableTask, parent_task_id, populate_existing=True)
        if (
            parent_task is None
            or parent_task.agent_id != profile.agent_id
            or parent_task.matter_id not in (None, matter.id)
        ):
            raise legal_agents.LegalAgentAccessError()
        if parent_task.state in task_service.STOPPED:
            raise legal_agents.LegalWorkOrderConflictError(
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
        raise legal_agents.LegalAgentCoverageGapError("Catalogue entry or capability missing.")

    auth = await legal_agents.evaluate_inherited_authority(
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
        mandate_id=mandate_id,
    )
    manifest, _ = await legal_agents.resolve_input_scope_manifest(
        session,
        matter=matter,
        owner_principal_id=owner_key,
        input_scope_refs=input_scope_refs,
        allowed_fact_keys=auth.allowed_fact_keys,
        allowed_file_ids=auth.allowed_file_ids,
    )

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
    )
    session.add(child_task)
    await session.flush()

    if parent_task is not None and parent_task.state in task_service.EXECUTABLE:
        parent_task.state = "waiting_for_agent"
        parent_task.state_revision += 1

    wo = LegalWorkOrder(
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
        state="working",
    )
    session.add(wo)
    await session.flush()
    session.add(
        LegalWorkOrderRevision(
            work_order_id=wo.id,
            revision=1,
            change_kind="initial",
            actor_user_id=actor_user_id,
            actor_agent_id=profile.agent_id,
            input_scope_refs=wo.input_scope_refs,
            resolved_manifest=wo.resolved_manifest,
            authority_decision=auth.snapshot,
            authority_hash=auth.authority_hash,
            reason="initial_phase_work_order_admitted",
        )
    )
    await session.flush()
    return wo, False


# --------------------------------------------------------------------------- helpers


def _validate_currency(currency: str) -> str:
    clean = currency.strip().upper()
    if not _ISO_CURRENCY_RE.match(clean):
        raise legal_agents.LegalAgentCapabilityError(
            "Currency must be a 3-letter ISO-4217 uppercase code.", code="invalid_currency"
        )
    return clean


def _require_nonneg_int(value: object, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise legal_agents.LegalAgentCapabilityError(
            f"{field_name} must be a non-negative integer in minor units.",
            code="invalid_minor_amount",
        )
    return value


async def _load_owned_profile(
    session: AsyncSession,
    *,
    profile_id: str,
    actor_user_id: str,
    permissions: tuple[str, ...] = (PERM_REVIEW, PERM_EDIT, PERM_PUBLISH),
) -> tuple[LawyerProfile, str]:
    profile = await session.get(LawyerProfile, profile_id, populate_existing=True)
    if profile is None:
        raise legal_agents.LegalAgentAccessError()
    if not await legal_agents._can_act_for_professional_agent(
        session, actor_user_id, profile.agent_id, permissions=permissions
    ):
        raise legal_agents.LegalAgentAccessError()
    return profile, legal_agents.owner_principal_id_for_profile(profile)


async def _load_active_matter(session: AsyncSession, matter_id: str) -> Inquiry:
    matter = await session.get(Inquiry, matter_id, populate_existing=True)
    if matter is None or matter.deleted_at is not None:
        raise legal_agents.LegalAgentAccessError()
    return matter


def _parse_policy_action_mode(config: AgentConfiguration, key: str, default: str) -> str:
    try:
        modes = json.loads(config.action_modes or "{}")
    except (TypeError, ValueError):
        return default
    if not isinstance(modes, dict):
        return default
    val = modes.get(key)
    if isinstance(val, str) and val.strip():
        return val.strip()
    return default


# ===========================================================================
# 1. WORK PLANS & INTERNAL COST ESTIMATES (Groups 5.4, 8.3-8.4)
# ===========================================================================


async def compute_step_internal_estimate(
    session: AsyncSession,
    *,
    task_type: str,
    input_scope_refs: dict[str, Any],
) -> dict[str, Any]:
    """Compute a deterministic internal cost & duration estimate for one work-order step.

    Strictly labeled `firm_internal_cost` (never a client price).
    """
    if task_type not in ALL_LEGAL_TASK_TYPES:
        raise legal_agents.LegalAgentUnsupportedTaskTypeError(f"Unknown task type: {task_type}")

    tt = (
        await session.execute(
            select(LegalTaskTypeVersion)
            .where(LegalTaskTypeVersion.task_type == task_type)
            .order_by(LegalTaskTypeVersion.created_at.desc())
            .limit(1)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()

    if tt is not None:
        # Convert USD nanos to USD minor units (cents): 1 cent = 10_000_000 nanos.
        base_cost_minor = max(1, int(tt.default_max_cost_usd_nanos // 10_000_000))
    else:
        base_cost_minor = _TASK_DEFAULT_COST_MINOR.get(task_type, 50)

    doc_count = len(input_scope_refs.get("document_version_ids") or []) + len(
        input_scope_refs.get("reading_version_ids") or []
    )
    fact_count = len(input_scope_refs.get("fact_keys") or []) + len(
        input_scope_refs.get("fact_ids") or []
    )
    wp_count = len(input_scope_refs.get("work_product_ids") or [])
    input_weight = doc_count * 15 + fact_count * 2 + wp_count * 10

    estimated_cost_minor = base_cost_minor + input_weight
    base_dur = _TASK_BASE_ESTIMATE_SECONDS.get(task_type, 90)
    estimated_duration_seconds = base_dur + doc_count * 30 + fact_count * 5 + wp_count * 15

    return {
        "task_type": task_type,
        "cost_label": COST_LABEL_FIRM_INTERNAL,
        "is_client_price": False,
        "estimated_cost_minor": estimated_cost_minor,
        "estimated_duration_seconds": estimated_duration_seconds,
    }


async def _validate_quote_invoice_linkage(
    session: AsyncSession,
    *,
    matter_id: str,
    professional_agent_id: str,
    quote_id: str | None,
    invoice_id: str | None,
) -> tuple[str | None, str | None]:
    resolved_quote_id = quote_id
    resolved_invoice_id = invoice_id
    if invoice_id is not None:
        inv = await session.get(Invoice, invoice_id, populate_existing=True)
        if (
            inv is None
            or inv.matter_id != matter_id
            or inv.payee_agent_id != professional_agent_id
        ):
            raise legal_agents.LegalAgentAccessError()
        if resolved_quote_id is not None and inv.quote_id != resolved_quote_id:
            raise legal_agents.LegalWorkOrderConflictError(
                "Invoice does not belong to the referenced quote.",
                code="quote_invoice_mismatch",
            )
        resolved_quote_id = inv.quote_id
    if resolved_quote_id is not None:
        quote = await session.get(Quote, resolved_quote_id, populate_existing=True)
        if (
            quote is None
            or quote.matter_id != matter_id
            or quote.payee_agent_id != professional_agent_id
        ):
            raise legal_agents.LegalAgentAccessError()
    return resolved_quote_id, resolved_invoice_id


async def create_work_plan(
    session: AsyncSession,
    *,
    profile_id: str,
    actor_user_id: str,
    matter_id: str,
    title: str,
    jurisdiction: str,
    represented_party: str,
    steps: list[dict[str, Any]],
    currency: str = "USD",
    requires_payment_before_start: bool = False,
    quote_id: str | None = None,
    invoice_id: str | None = None,
    quoted_step_count: int | None = None,
) -> tuple[LegalWorkPlan, list[LegalWorkPlanStep]]:
    """Create an ordered legal work plan with internal cost estimates (never client price)."""
    profile, owner_key = await _load_owned_profile(
        session, profile_id=profile_id, actor_user_id=actor_user_id
    )
    matter = await _load_active_matter(session, matter_id)
    if not steps:
        raise legal_agents.LegalAgentCapabilityError(
            "A work plan requires at least one step.", code="empty_work_plan"
        )
    clean_currency = _validate_currency(currency)
    resolved_quote_id, resolved_invoice_id = await _validate_quote_invoice_linkage(
        session,
        matter_id=matter.id,
        professional_agent_id=profile.agent_id,
        quote_id=quote_id,
        invoice_id=invoice_id,
    )

    plan = LegalWorkPlan(
        owner_principal_id=owner_key,
        profile_id=profile.id,
        professional_agent_id=profile.agent_id,
        created_by_user_id=actor_user_id,
        matter_id=matter.id,
        title=title.strip(),
        jurisdiction=jurisdiction.strip(),
        represented_party=represented_party.strip(),
        status="draft",
        cost_label=COST_LABEL_FIRM_INTERNAL,
        currency=clean_currency,
        estimated_cost_minor=0,
        estimated_duration_seconds=0,
        is_client_price=False,
        grants_authority=False,
        readable_by_legal_agents=False,
        requires_payment_before_start=requires_payment_before_start,
        quote_id=resolved_quote_id,
        invoice_id=resolved_invoice_id,
        quoted_step_count=quoted_step_count,
    )
    session.add(plan)
    await session.flush()

    created_steps: list[LegalWorkPlanStep] = []
    order_to_step_id: dict[int, str] = {}
    total_cost = 0
    total_dur = 0

    for idx, raw_step in enumerate(steps, start=1):
        task_type = str(raw_step["task_type"]).strip()
        if task_type not in ALL_LEGAL_TASK_TYPES:
            raise legal_agents.LegalAgentUnsupportedTaskTypeError(
                f"Unsupported task type in work plan step {idx}: {task_type}"
            )
        step_scope = dict(raw_step.get("input_scope_refs") or {})
        est = await compute_step_internal_estimate(
            session, task_type=task_type, input_scope_refs=step_scope
        )

        # Resolve dependencies from 1-based step orders (must reference earlier steps -> acyclic).
        dep_ids: list[str] = []
        for dep_order in raw_step.get("depends_on_step_orders") or []:
            if not isinstance(dep_order, int) or dep_order < 1 or dep_order >= idx:
                raise legal_agents.LegalWorkOrderConflictError(
                    f"Step {idx} has invalid or cyclic dependency on step order {dep_order}.",
                    code="invalid_step_dependency",
                )
            dep_id = order_to_step_id[dep_order]
            if dep_id not in dep_ids:
                dep_ids.append(dep_id)

        step_q_id, step_inv_id = await _validate_quote_invoice_linkage(
            session,
            matter_id=matter.id,
            professional_agent_id=profile.agent_id,
            quote_id=raw_step.get("quote_id") or resolved_quote_id,
            invoice_id=raw_step.get("invoice_id") or resolved_invoice_id,
        )
        step = LegalWorkPlanStep(
            work_plan_id=plan.id,
            owner_principal_id=owner_key,
            step_order=idx,
            task_type=task_type,
            instruction=str(raw_step["instruction"]).strip(),
            desired_output=str(raw_step["desired_output"]).strip(),
            source_scope=str(raw_step.get("source_scope") or "official").strip(),
            relevant_dates=dict(raw_step.get("relevant_dates") or {}),
            input_scope_refs=step_scope,
            depends_on_step_ids=dep_ids,
            cost_label=COST_LABEL_FIRM_INTERNAL,
            estimated_cost_minor=est["estimated_cost_minor"],
            estimated_duration_seconds=est["estimated_duration_seconds"],
            requires_payment_before_start=bool(
                raw_step.get("requires_payment_before_start", requires_payment_before_start)
            ),
            quote_id=step_q_id,
            invoice_id=step_inv_id,
            status="pending",
        )
        session.add(step)
        await session.flush()
        order_to_step_id[idx] = step.id
        created_steps.append(step)
        total_cost += step.estimated_cost_minor
        total_dur += step.estimated_duration_seconds

    plan.estimated_cost_minor = total_cost
    plan.estimated_duration_seconds = total_dur
    await session.flush()
    return plan, created_steps


async def _load_owned_work_plan(
    session: AsyncSession,
    *,
    plan_id: str,
    actor_user_id: str,
    lock: bool = False,
) -> tuple[LegalWorkPlan, list[LegalWorkPlanStep]]:
    stmt = select(LegalWorkPlan).where(LegalWorkPlan.id == plan_id)
    if lock:
        stmt = stmt.with_for_update()
    plan = (
        await session.execute(stmt.execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if plan is None:
        raise legal_agents.LegalAgentAccessError()
    if not await legal_agents._can_act_for_owner_principal(
        session, actor_user_id, plan.owner_principal_id
    ):
        raise legal_agents.LegalAgentAccessError()
    steps_stmt = (
        select(LegalWorkPlanStep)
        .where(LegalWorkPlanStep.work_plan_id == plan.id)
        .order_by(LegalWorkPlanStep.step_order.asc())
    )
    if lock:
        steps_stmt = steps_stmt.with_for_update()
    steps = list(
        (await session.execute(steps_stmt.execution_options(populate_existing=True))).scalars()
    )
    return plan, steps


async def _sync_plan_steps_live(
    session: AsyncSession,
    plan: LegalWorkPlan,
    steps: list[LegalWorkPlanStep],
) -> None:
    """Sync step statuses from their linked work orders and live work-product freshness."""
    steps_by_id = {s.id: s for s in steps}
    for step in steps:
        if step.work_order_id is None:
            continue
        wo = await session.get(LegalWorkOrder, step.work_order_id, populate_existing=True)
        if wo is None:
            continue
        latest_wp = (
            await session.execute(
                select(LegalWorkProduct)
                .where(LegalWorkProduct.work_order_id == wo.id)
                .order_by(LegalWorkProduct.product_version.desc())
                .limit(1)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if latest_wp is not None:
            await legal_agents.check_work_product_freshness(session, latest_wp)
            step.work_product_id = latest_wp.id
            if latest_wp.invalidated_at is not None or latest_wp.archived_inert:
                step.status = "invalidated"
                step.blocked_reason = latest_wp.invalidation_reason or "work_product_invalidated"
            elif latest_wp.status == "partial":
                step.status = "partial"
                step.blocked_reason = "work_product_partial"
            elif latest_wp.status == "no_supported_result":
                step.status = "failed"
                step.blocked_reason = "no_supported_result"
            elif latest_wp.validation_results.get("passed") is False:
                step.status = "failed"
                step.blocked_reason = "validator_failed"
            else:
                step.status = "completed"
                step.blocked_reason = None
        elif wo.state == "cancelled":
            step.status = "cancelled"
        elif wo.state == "invalidated":
            step.status = "invalidated"
            step.blocked_reason = wo.state_reason or "work_order_invalidated"
        elif wo.state in ("failed", "expired", "refused"):
            step.status = "failed"
            step.blocked_reason = wo.state_reason or wo.state

    # Propagate dependency blocks to pending dependents.
    for step in steps:
        if step.status not in ("pending", "blocked_dependency"):
            continue
        for dep_id in step.depends_on_step_ids or []:
            dep = steps_by_id.get(dep_id)
            if dep is None:
                continue
            if dep.status in ("partial", "failed", "invalidated", "cancelled"):
                step.status = "blocked_dependency"
                step.blocked_reason = f"dependency_step_{dep.step_order}_{dep.status}"
                break

    if plan.status == "active" and steps and all(s.status == "completed" for s in steps):
        plan.status = "completed"
        plan.revision += 1
    await session.flush()


async def list_work_plans(
    session: AsyncSession,
    *,
    actor_user_id: str,
    matter_id: str | None = None,
) -> list[tuple[LegalWorkPlan, list[LegalWorkPlanStep]]]:
    principals = await legal_agents._user_firm_principals(session, actor_user_id)
    if not principals:
        raise legal_agents.LegalAgentAccessError()
    stmt = select(LegalWorkPlan).where(LegalWorkPlan.owner_principal_id.in_(principals))
    if matter_id is not None:
        stmt = stmt.where(LegalWorkPlan.matter_id == matter_id)
    plans = list(
        (
            await session.execute(
                stmt.order_by(LegalWorkPlan.created_at.desc()).execution_options(
                    populate_existing=True
                )
            )
        ).scalars()
    )
    result: list[tuple[LegalWorkPlan, list[LegalWorkPlanStep]]] = []
    for plan in plans:
        steps = list(
            (
                await session.execute(
                    select(LegalWorkPlanStep)
                    .where(LegalWorkPlanStep.work_plan_id == plan.id)
                    .order_by(LegalWorkPlanStep.step_order.asc())
                    .execution_options(populate_existing=True)
                )
            ).scalars()
        )
        await _sync_plan_steps_live(session, plan, steps)
        result.append((plan, steps))
    return result


async def get_work_plan(
    session: AsyncSession,
    *,
    plan_id: str,
    actor_user_id: str,
    caller_is_legal_agent: bool = False,
) -> tuple[LegalWorkPlan, list[LegalWorkPlanStep]]:
    if caller_is_legal_agent:
        raise legal_agents.LegalAgentChannelError(
            "Legal agents may never read or inspect a work plan."
        )
    plan, steps = await _load_owned_work_plan(
        session, plan_id=plan_id, actor_user_id=actor_user_id
    )
    await _sync_plan_steps_live(session, plan, steps)
    return plan, steps


async def get_work_plan_billing_estimate(
    session: AsyncSession,
    *,
    plan_id: str,
    actor_user_id: str,
) -> dict[str, Any]:
    """Expose firm-internal cost estimate to billing as quote basis (never creates a quote)."""
    plan, steps = await _load_owned_work_plan(
        session, plan_id=plan_id, actor_user_id=actor_user_id
    )
    return {
        "work_plan_id": plan.id,
        "work_plan_revision": plan.revision,
        "matter_id": plan.matter_id,
        "cost_label": COST_LABEL_FIRM_INTERNAL,
        "is_client_price": False,
        "creates_or_sends_quote": False,
        "currency": plan.currency,
        "estimated_cost_minor": plan.estimated_cost_minor,
        "estimated_duration_seconds": plan.estimated_duration_seconds,
        "step_estimates": [
            {
                "step_id": s.id,
                "step_order": s.step_order,
                "task_type": s.task_type,
                "cost_label": s.cost_label,
                "estimated_cost_minor": s.estimated_cost_minor,
                "estimated_duration_seconds": s.estimated_duration_seconds,
            }
            for s in steps
        ],
    }


async def start_work_plan_step(
    session: AsyncSession,
    *,
    plan_id: str,
    step_id: str,
    actor_user_id: str,
    idempotency_key: str,
    parent_task_id: str | None = None,
    mandate_id: str | None = None,
    caller_is_legal_agent: bool = False,
) -> tuple[LegalWorkPlan, LegalWorkPlanStep, LegalWorkOrder]:
    """Start one eligible step in a LegalWorkPlan as its own independent LegalWorkOrder.

    Enforces:
    - Legal agents can never read the plan or start steps.
    - Plan must not be paused or cancelled.
    - Stops at `quoted_step_count` when work exceeds an accepted quote's scope.
    - When `requires_payment_before_start` is True, holds until `billing.check_quote_work_release`
      confirms payment (payment NEVER bypasses screening/consent/policy gates).
    - Every dependency step must have a delivered, valid, fresh, complete work product
      (missing, partial, failed, or invalidated dependency refuses start).
    - Passes valid dependency work products to the step by reference.
    """
    if caller_is_legal_agent:
        raise legal_agents.LegalAgentChannelError(
            "Legal agents may never start steps in a work plan."
        )
    plan, steps = await _load_owned_work_plan(
        session, plan_id=plan_id, actor_user_id=actor_user_id, lock=True
    )
    if plan.status in ("paused", "cancelled"):
        raise legal_agents.LegalWorkOrderConflictError(
            f"Cannot start step while work plan is '{plan.status}'.",
            code="work_plan_not_active",
        )
    await _sync_plan_steps_live(session, plan, steps)

    steps_by_id = {s.id: s for s in steps}
    step = steps_by_id.get(step_id)
    if step is None:
        raise legal_agents.LegalAgentAccessError()
    if step.work_order_id is not None:
        existing_wo = await session.get(LegalWorkOrder, step.work_order_id, populate_existing=True)
        if existing_wo is not None:
            return plan, step, existing_wo
    if step.status in ("cancelled", "completed"):
        raise legal_agents.LegalWorkOrderConflictError(
            f"Step is already in terminal state '{step.status}'.",
            code="step_not_startable",
        )

    # Req 14.5: Stop at quoted scope when work grows beyond accepted quote.
    if plan.quoted_step_count is not None and step.step_order > plan.quoted_step_count:
        step.status = "held_payment"
        step.blocked_reason = "scope_exceeds_accepted_quote"
        await session.flush()
        raise legal_agents.LegalWorkOrderConflictError(
            "Work plan step exceeds the accepted quote scope; "
            "a new quote is required under billing.",
            code="scope_exceeds_quote",
        )

    # Req 14.4: Payment-before-start gate via billing.check_quote_work_release.
    if plan.requires_payment_before_start or step.requires_payment_before_start:
        effective_quote_id = step.quote_id or plan.quote_id
        if effective_quote_id is None and (step.invoice_id or plan.invoice_id):
            inv = await session.get(
                Invoice, step.invoice_id or plan.invoice_id, populate_existing=True
            )
            if inv is not None:
                effective_quote_id = inv.quote_id
        if effective_quote_id is None:
            step.status = "held_payment"
            step.blocked_reason = "quote_not_linked"
            await session.flush()
            raise legal_agents.LegalWorkOrderConflictError(
                "Payment is required before starting this work step; no accepted quote is linked.",
                code="payment_required",
            )
        decision = await billing.check_quote_work_release(session, quote_id=effective_quote_id)
        if not decision.allowed:
            step.status = "held_payment"
            step.blocked_reason = decision.reason_code
            await session.flush()
            raise legal_agents.LegalWorkOrderConflictError(
                f"Work step held awaiting payment confirmation ({decision.reason_code}).",
                code="payment_required",
            )

    # Req 13.3, 13.5, 13.6: Verify every dependency has a valid, fresh, complete work product.
    dep_work_product_ids: list[str] = []
    for dep_id in step.depends_on_step_ids or []:
        dep = steps_by_id.get(dep_id)
        if dep is None or dep.work_order_id is None:
            step.status = "blocked_dependency"
            step.blocked_reason = "dependency_not_started"
            await session.flush()
            raise legal_agents.LegalWorkOrderConflictError(
                "Dependent step cannot start: prerequisite work product is missing.",
                code="dependency_not_satisfied",
            )
        if dep.status in ("partial", "failed", "invalidated", "cancelled", "running", "pending"):
            step.status = "blocked_dependency"
            step.blocked_reason = f"dependency_{dep.status}"
            await session.flush()
            raise legal_agents.LegalWorkOrderConflictError(
                f"Dependent step cannot start: prerequisite step {dep.step_order} "
                f"is '{dep.status}'.",
                code="dependency_not_satisfied",
            )
        if dep.work_product_id is None:
            step.status = "blocked_dependency"
            step.blocked_reason = "dependency_work_product_missing"
            await session.flush()
            raise legal_agents.LegalWorkOrderConflictError(
                "Dependent step cannot start: prerequisite work product is missing.",
                code="dependency_not_satisfied",
            )
        wp = await session.get(LegalWorkProduct, dep.work_product_id, populate_existing=True)
        if wp is None:
            raise legal_agents.LegalWorkOrderConflictError(
                "Dependent step cannot start: prerequisite work product is missing.",
                code="dependency_not_satisfied",
            )
        await legal_agents.check_work_product_freshness(session, wp)
        if (
            wp.status != "complete"
            or wp.invalidated_at is not None
            or wp.archived_inert
            or wp.validation_results.get("passed") is False
        ):
            dep.status = (
                "invalidated"
                if (wp.invalidated_at is not None or wp.archived_inert)
                else ("partial" if wp.status == "partial" else "failed")
            )
            step.status = "blocked_dependency"
            step.blocked_reason = f"dependency_work_product_{dep.status}"
            await session.flush()
            raise legal_agents.LegalWorkOrderConflictError(
                f"Dependent step cannot start: prerequisite work product is '{dep.status}'.",
                code="dependency_not_satisfied",
            )
        dep_work_product_ids.append(wp.id)

    # Pass valid dependency work products by reference into step scope.
    effective_refs = dict(step.input_scope_refs or {})
    if dep_work_product_ids:
        existing_wp_ids = list(effective_refs.get("work_product_ids") or [])
        for wpid in dep_work_product_ids:
            if wpid not in existing_wp_ids:
                existing_wp_ids.append(wpid)
        effective_refs["work_product_ids"] = existing_wp_ids

    wo, _ = await submit_any_legal_work_order(
        session,
        profile_id=plan.profile_id,
        actor_user_id=actor_user_id,
        matter_id=plan.matter_id,
        task_type=step.task_type,
        instruction=step.instruction,
        represented_party=plan.represented_party,
        jurisdiction=plan.jurisdiction,
        relevant_dates=step.relevant_dates,
        desired_output=step.desired_output,
        input_scope_refs=effective_refs,
        idempotency_key=idempotency_key,
        source_scope=step.source_scope,
        parent_task_id=parent_task_id,
        mandate_id=mandate_id,
    )

    step.work_order_id = wo.id
    step.status = "running"
    step.blocked_reason = None
    step.revision += 1
    if plan.status == "draft":
        plan.status = "active"
        plan.revision += 1
    await session.flush()
    return plan, step, wo


async def pause_work_plan(
    session: AsyncSession,
    *,
    plan_id: str,
    actor_user_id: str,
    reason: str = "paused_by_firm",
) -> tuple[LegalWorkPlan, list[LegalWorkPlanStep]]:
    plan, steps = await _load_owned_work_plan(
        session, plan_id=plan_id, actor_user_id=actor_user_id, lock=True
    )
    if plan.status in ("cancelled", "completed"):
        raise legal_agents.LegalWorkOrderConflictError(
            f"Cannot pause work plan in state '{plan.status}'."
        )
    now = await task_service.database_time(session)
    plan.status = "paused"
    plan.paused_at = now
    plan.state_reason = reason.strip()
    plan.revision += 1

    for step in steps:
        if step.work_order_id is not None:
            wo = await session.get(LegalWorkOrder, step.work_order_id, populate_existing=True)
            if wo is not None and wo.state in WORK_ORDER_IN_FLIGHT_STATES:
                await legal_agents._pause_work_order_internal(
                    session, wo, now=now, reason=reason.strip(), actor_user_id=actor_user_id
                )
    await session.flush()
    return plan, steps


async def cancel_work_plan(
    session: AsyncSession,
    *,
    plan_id: str,
    actor_user_id: str,
    reason: str = "cancelled_by_firm",
) -> tuple[LegalWorkPlan, list[LegalWorkPlanStep]]:
    plan, steps = await _load_owned_work_plan(
        session, plan_id=plan_id, actor_user_id=actor_user_id, lock=True
    )
    if plan.status == "cancelled":
        return plan, steps
    if plan.status == "completed":
        raise legal_agents.LegalWorkOrderConflictError("Cannot cancel a completed work plan.")
    now = await task_service.database_time(session)
    plan.status = "cancelled"
    plan.cancelled_at = now
    plan.state_reason = reason.strip()
    plan.revision += 1

    for step in steps:
        if step.work_order_id is not None:
            wo = await session.get(LegalWorkOrder, step.work_order_id, populate_existing=True)
            if wo is not None and wo.state not in WORK_ORDER_TERMINAL_STATES:
                await legal_agents.cancel_work_order(
                    session, order_id=wo.id, actor_user_id=actor_user_id, reason=reason.strip()
                )
        if step.status not in ("completed", "cancelled"):
            step.status = "cancelled"
            step.blocked_reason = reason.strip()
            step.revision += 1
    await session.flush()
    return plan, steps


# ===========================================================================
# 2. M9 BULK REVIEW (Group 10.1)
# ===========================================================================


async def create_bulk_review_set(
    session: AsyncSession,
    *,
    profile_id: str,
    actor_user_id: str,
    matter_id: str,
    title: str,
    document_ids: list[str],
    total_stages: int = 1,
    stage_budget_minor: int = 0,
    is_sampled: bool = False,
    sampling_label: str | None = None,
    work_order_id: str | None = None,
) -> tuple[BulkReviewSet, list[BulkReviewDocumentCoverage]]:
    """Create a versioned BulkReviewSet validating EVERY document against matter & screening."""
    profile, owner_key = await _load_owned_profile(
        session, profile_id=profile_id, actor_user_id=actor_user_id
    )
    matter = await _load_active_matter(session, matter_id)

    dedup_doc_ids: list[str] = []
    for did in document_ids:
        clean = str(did).strip()
        if clean and clean not in dedup_doc_ids:
            dedup_doc_ids.append(clean)
    if not dedup_doc_ids:
        raise legal_agents.LegalAgentCapabilityError(
            "Bulk review set requires at least one document_id.", code="empty_review_set"
        )
    if total_stages < 1:
        raise legal_agents.LegalAgentCapabilityError(
            "total_stages must be at least 1.", code="invalid_stages"
        )
    _require_nonneg_int(stage_budget_minor, "stage_budget_minor")
    if is_sampled and not (sampling_label and sampling_label.strip()):
        raise legal_agents.LegalAgentCapabilityError(
            "Sampled bulk reviews must include an explicit sampling_label.",
            code="sampling_label_required",
        )

    if work_order_id is not None:
        wo = await session.get(LegalWorkOrder, work_order_id, populate_existing=True)
        if wo is None or wo.owner_principal_id != owner_key or wo.matter_id != matter.id:
            raise legal_agents.LegalAgentAccessError()

    # Validate EVERY document belongs to this matter and has a ready non-superseded version.
    resolved_docs: list[tuple[PrivateDocument, PrivateDocumentVersion]] = []
    for doc_id in dedup_doc_ids:
        doc = await session.get(PrivateDocument, doc_id, populate_existing=True)
        if doc is None or doc.matter_id != matter.id or doc.owner_user_id != matter.owner_user_id:
            raise legal_agents.LegalAgentScopeError(
                f"Document '{doc_id}' is unavailable or belongs to another matter.",
                code="cross_matter_access_denied",
            )
        if doc.state != "active":
            raise legal_agents.LegalAgentScopeError(
                f"Document '{doc_id}' is not active.", code="input_unavailable"
            )
        ver = (
            await session.execute(
                select(PrivateDocumentVersion)
                .where(
                    PrivateDocumentVersion.document_id == doc.id,
                    PrivateDocumentVersion.superseded.is_(False),
                    PrivateDocumentVersion.retention_state == "retained",
                )
                .order_by(PrivateDocumentVersion.revision.desc())
                .limit(1)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if ver is None or ver.state != "ready":
            raise legal_agents.LegalAgentScopeError(
                f"Document '{doc_id}' is not ready for bulk review.",
                code="unscreened_upload_denied",
            )
        resolved_docs.append((doc, ver))

    # Enforce shared screening & exact SubstantiveConsent gate across ALL documents in set.
    gate = await screening.evaluate_gate(
        session,
        screening.AttemptedAccess(
            matter_id=matter.id,
            recipient_agent_id=profile.agent_id,
            fact_keys=frozenset(),
            file_ids=frozenset(dedup_doc_ids),
        ),
    )
    if not gate.allowed or gate.screening_id is None or gate.consent_id is None:
        raise legal_agents.LegalAgentAuthorityError(
            "One or more documents are outside current conflict screening or substantive consent.",
            code="authority_missing",
            reasons=gate.reasons or ("gate_closed",),
        )

    effective_stages = min(total_stages, len(resolved_docs))
    docs_per_stage = math.ceil(len(resolved_docs) / effective_stages)
    set_hash = hash_payload(
        {
            "matter_id": matter.id,
            "documents": sorted(
                (doc.id, ver.id, ver.sha256 or "") for doc, ver in resolved_docs
            ),
        }
    )
    est_cost_minor = max(stage_budget_minor * effective_stages, len(resolved_docs) * 25)
    est_duration = len(resolved_docs) * 45

    review_set = BulkReviewSet(
        owner_principal_id=owner_key,
        profile_id=profile.id,
        created_by_user_id=actor_user_id,
        matter_id=matter.id,
        work_order_id=work_order_id,
        title=title.strip(),
        set_version=1,
        set_hash=set_hash,
        screening_id=gate.screening_id,
        substantive_consent_id=gate.consent_id,
        total_documents=len(resolved_docs),
        total_stages=effective_stages,
        approved_stages=0,
        current_stage=0,
        stage_budget_minor=stage_budget_minor,
        estimated_cost_minor=est_cost_minor,
        estimated_duration_seconds=est_duration,
        cost_label=COST_LABEL_FIRM_INTERNAL,
        is_sampled=is_sampled,
        sampling_label=sampling_label.strip() if sampling_label else None,
        conclusion_allowed=False,
        status="draft",
        max_delegation_depth=0,
    )
    session.add(review_set)
    await session.flush()

    coverages: list[BulkReviewDocumentCoverage] = []
    for idx, (doc, ver) in enumerate(resolved_docs):
        stage_num = min(effective_stages, (idx // docs_per_stage) + 1)
        cov = BulkReviewDocumentCoverage(
            bulk_review_set_id=review_set.id,
            owner_principal_id=owner_key,
            matter_id=matter.id,
            document_id=doc.id,
            document_version_id=ver.id,
            document_sha256=ver.sha256 or "",
            stage_number=stage_num,
            coverage_status="unread",
            is_sampled=is_sampled,
            findings_summary={},
        )
        session.add(cov)
        coverages.append(cov)
    await session.flush()
    return review_set, coverages


async def _load_owned_bulk_review_set(
    session: AsyncSession,
    *,
    set_id: str,
    actor_user_id: str,
    lock: bool = False,
) -> tuple[BulkReviewSet, list[BulkReviewDocumentCoverage]]:
    stmt = select(BulkReviewSet).where(BulkReviewSet.id == set_id)
    if lock:
        stmt = stmt.with_for_update()
    review_set = (
        await session.execute(stmt.execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if review_set is None:
        raise legal_agents.LegalAgentAccessError()
    if not await legal_agents._can_act_for_owner_principal(
        session, actor_user_id, review_set.owner_principal_id
    ):
        raise legal_agents.LegalAgentAccessError()
    cov_stmt = (
        select(BulkReviewDocumentCoverage)
        .where(BulkReviewDocumentCoverage.bulk_review_set_id == review_set.id)
        .order_by(
            BulkReviewDocumentCoverage.stage_number.asc(),
            BulkReviewDocumentCoverage.document_id.asc(),
        )
    )
    if lock:
        cov_stmt = cov_stmt.with_for_update()
    coverages = list(
        (await session.execute(cov_stmt.execution_options(populate_existing=True))).scalars()
    )
    return review_set, coverages


async def get_bulk_review_set(
    session: AsyncSession,
    *,
    set_id: str,
    actor_user_id: str,
) -> tuple[BulkReviewSet, list[BulkReviewDocumentCoverage]]:
    return await _load_owned_bulk_review_set(
        session, set_id=set_id, actor_user_id=actor_user_id
    )


async def approve_bulk_review_stage(
    session: AsyncSession,
    *,
    set_id: str,
    actor_user_id: str,
    stages_to_approve: int = 1,
) -> tuple[BulkReviewSet, list[BulkReviewDocumentCoverage]]:
    """Approve staged budget progression on a BulkReviewSet."""
    review_set, coverages = await _load_owned_bulk_review_set(
        session, set_id=set_id, actor_user_id=actor_user_id, lock=True
    )
    if review_set.status in ("completed", "cancelled"):
        raise legal_agents.LegalWorkOrderConflictError(
            f"Cannot approve stage for bulk review in state '{review_set.status}'."
        )
    if stages_to_approve < 1:
        raise legal_agents.LegalAgentCapabilityError(
            "stages_to_approve must be at least 1.", code="invalid_stages"
        )
    next_approved = min(review_set.total_stages, review_set.approved_stages + stages_to_approve)
    review_set.approved_stages = next_approved
    if review_set.current_stage == 0:
        review_set.current_stage = 1
    review_set.status = "in_progress"
    review_set.revision += 1
    await session.flush()
    return review_set, coverages


async def record_bulk_document_coverage(
    session: AsyncSession,
    *,
    set_id: str,
    document_id: str,
    actor_user_id: str,
    coverage_status: str,
    findings_summary: dict[str, Any] | None = None,
    failure_reason: str | None = None,
) -> tuple[BulkReviewSet, BulkReviewDocumentCoverage]:
    """Record per-document coverage transition enforcing staged budget approval."""
    if coverage_status not in BULK_DOC_COVERAGE_STATES:
        raise legal_agents.LegalAgentCapabilityError(
            f"Invalid coverage status: {coverage_status}", code="invalid_coverage_status"
        )
    review_set, coverages = await _load_owned_bulk_review_set(
        session, set_id=set_id, actor_user_id=actor_user_id, lock=True
    )
    if review_set.status in ("completed", "cancelled"):
        raise legal_agents.LegalWorkOrderConflictError(
            f"Cannot update coverage for bulk review in state '{review_set.status}'."
        )
    target = next((c for c in coverages if c.document_id == document_id), None)
    if target is None:
        raise legal_agents.LegalAgentAccessError()
    if target.stage_number > review_set.approved_stages:
        review_set.status = "awaiting_stage_approval"
        await session.flush()
        raise legal_agents.LegalWorkOrderConflictError(
            f"Stage {target.stage_number} has not been approved yet "
            f"(approved_stages={review_set.approved_stages}).",
            code="stage_approval_required",
        )

    target.coverage_status = coverage_status
    if findings_summary is not None:
        target.findings_summary = dict(findings_summary)
    target.failure_reason = failure_reason.strip() if failure_reason else None
    target.updated_by_user_id = actor_user_id
    target.revision += 1

    review_set.current_stage = max(review_set.current_stage, target.stage_number)
    all_read = all(c.coverage_status == "read" for c in coverages)
    review_set.conclusion_allowed = all_read and not review_set.is_sampled
    review_set.revision += 1
    await session.flush()
    return review_set, target


async def record_bulk_review_conclusion(
    session: AsyncSession,
    *,
    set_id: str,
    actor_user_id: str,
    conclusion: str,
) -> BulkReviewSet:
    """Record a set-level conclusion ONLY if 100% of documents are `read` and not sampled."""
    review_set, coverages = await _load_owned_bulk_review_set(
        session, set_id=set_id, actor_user_id=actor_user_id, lock=True
    )
    counts = {state: 0 for state in BULK_DOC_COVERAGE_STATES}
    for cov in coverages:
        counts[cov.coverage_status] = counts.get(cov.coverage_status, 0) + 1

    all_read = counts["read"] == len(coverages) and len(coverages) > 0
    review_set.conclusion_allowed = all_read and not review_set.is_sampled
    if not review_set.conclusion_allowed:
        reason = (
            "sampled_review_cannot_conclude_whole_set"
            if review_set.is_sampled
            else f"incomplete_coverage(read={counts['read']},unread={counts['unread']},"
            f"partial={counts['partial']},failed={counts['failed']})"
        )
        raise legal_agents.LegalWorkOrderConflictError(
            f"Set-level conclusion refused: {reason}. Every document in the review set must "
            "have coverage_status='read' before stating a set-level conclusion.",
            code="partial_coverage_conclusion_forbidden",
        )

    review_set.set_conclusion = conclusion.strip()
    review_set.status = "completed"
    review_set.revision += 1
    await session.flush()
    return review_set


# ===========================================================================
# 3. M9 OPEN-WEB RESEARCH (Group 10.2)
# ===========================================================================


def validate_governed_web_url(url: str, *, url_source: str) -> str:
    """Validate URL origin and block untrusted document URLs, credentials, and private networks."""
    if url_source not in WEB_URL_SOURCES:
        raise legal_agents.LegalAgentScopeError(
            f"URL source '{url_source}' is forbidden; only URLs from the search adapter "
            "or an authorised firm member may be used (never from untrusted documents/messages).",
            code="untrusted_url_source_forbidden",
        )
    clean_url = url.strip()
    parsed = urlsplit(clean_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise legal_agents.LegalAgentScopeError(
            "Web research URL must be a valid http(s) URL with a public hostname.",
            code="invalid_web_url",
        )
    if parsed.username or parsed.password:
        raise legal_agents.LegalAgentScopeError(
            "URLs containing embedded credentials are forbidden.",
            code="url_credentials_forbidden",
        )
    host = parsed.hostname.lower().rstrip(".")
    if host in _FORBIDDEN_EXACT_HOSTS or any(
        host.endswith(suffix) for suffix in _FORBIDDEN_INTERNAL_HOST_SUFFIXES
    ):
        raise legal_agents.LegalAgentScopeError(
            "Internal or loopback hostnames are forbidden for isolated web research.",
            code="internal_network_url_forbidden",
        )
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None
    if ip_obj is not None and (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        raise legal_agents.LegalAgentScopeError(
            "Private, loopback, or reserved IP addresses are forbidden for isolated web research.",
            code="internal_network_url_forbidden",
        )
    return clean_url


async def execute_web_research(
    session: AsyncSession,
    *,
    work_order_id: str,
    actor_user_id: str,
    query: str,
    jurisdictions: list[str] | None = None,
    topic: str | None = None,
    private_terms: list[str] | None = None,
    supplied_urls: list[dict[str, str]] | None = None,
    include_web_grounding: bool = False,
    limit: int = 4,
    registry: JurisdictionRegistry | None = None,
) -> dict[str, Any]:
    """Run governed open-web research for an active firm legal work order.

    Enforces:
    - Query minimization (auto-injects represented_party into private_terms).
    - Strict rejection of any URL sourced from untrusted documents/messages/fetched pages
      or targeting internal/private networks.
    - Stores every finding with `provenance_class='untrusted_web_finding'`,
      `is_official_authority=False`, `corpus_identifier=None`, and
      `requires_exact_human_review=True`.
    """
    wo = await legal_agents._load_owned_work_order(
        session, order_id=work_order_id, actor_user_id=actor_user_id
    )
    if wo.state in WORK_ORDER_TERMINAL_STATES or wo.paused_at is not None:
        raise legal_agents.LegalWorkOrderConflictError(
            f"Cannot execute web research on work order in state '{wo.state}'.",
            code="work_order_not_active",
        )

    # Validate all supplied URLs BEFORE executing any external query.
    validated_firm_urls: list[dict[str, str]] = []
    for item in supplied_urls or []:
        url_source = str(item.get("url_source", "")).strip()
        raw_url = str(item.get("url", "")).strip()
        clean_url = validate_governed_web_url(raw_url, url_source=url_source)
        validated_firm_urls.append(
            {
                "url": clean_url,
                "url_source": url_source,
                "title": str(item.get("title") or clean_url)[:300],
                "snippet": str(item.get("snippet") or "Firm-member supplied web reference")[:2000],
                "rights_note": str(
                    item.get("rights_note") or "firm_member_supplied_unverified_rights"
                )[:512],
            }
        )

    effective_private_terms = [t for t in (private_terms or []) if t and t.strip()]
    if wo.represented_party and wo.represented_party.strip():
        effective_private_terms.append(wo.represented_party.strip())

    try:
        minimized = minimize_legal_query(
            query,
            jurisdiction=jurisdictions[0] if jurisdictions and len(jurisdictions) == 1 else None,
            topic=topic,
            private_terms=effective_private_terms,
        )
    except ValueError as exc:
        raise legal_agents.LegalAgentScopeError(
            f"Query failed minimization policy: {exc}", code="query_minimization_failed"
        ) from exc

    active_registry = registry or build_registry(get_settings())
    search_result = await active_registry.search(
        minimized.query,
        jurisdictions=jurisdictions,
        topic=topic,
        private_terms=effective_private_terms,
        include_web_grounding=include_web_grounding,
        limit=limit,
    )

    now = await task_service.database_time(session)
    findings: list[WebResearchFinding] = []

    for hit in search_result.hits:
        clean_url = validate_governed_web_url(hit.url, url_source="search_adapter")
        content_hash = hashlib.sha256(
            f"{clean_url}|{hit.title}|{hit.snippet}".encode()
        ).hexdigest()
        finding = WebResearchFinding(
            owner_principal_id=wo.owner_principal_id,
            matter_id=wo.matter_id,
            work_order_id=wo.id,
            minimized_query=search_result.minimized_query,
            redactions=list(search_result.redactions or minimized.redactions),
            jurisdiction=hit.jurisdiction,
            title=hit.title[:300],
            snippet=hit.snippet,
            url=clean_url,
            url_source="search_adapter",
            source_api=hit.source_api[:64],
            retrieved_at=now,
            content_sha256=content_hash,
            rights_note="public_web_non_binding_unverified_rights",
            provenance_class=WEB_FINDING_PROVENANCE,
            is_official_authority=False,
            corpus_identifier=None,
            requires_exact_human_review=True,
        )
        session.add(finding)
        findings.append(finding)

    for entry in validated_firm_urls:
        content_hash = hashlib.sha256(
            f"{entry['url']}|{entry['title']}|{entry['snippet']}".encode()
        ).hexdigest()
        finding = WebResearchFinding(
            owner_principal_id=wo.owner_principal_id,
            matter_id=wo.matter_id,
            work_order_id=wo.id,
            minimized_query=search_result.minimized_query,
            redactions=list(minimized.redactions),
            jurisdiction=(jurisdictions[0] if jurisdictions else wo.jurisdiction).upper()[:32],
            title=entry["title"],
            snippet=entry["snippet"],
            url=entry["url"],
            url_source=entry["url_source"],
            source_api="firm_member_reference",
            retrieved_at=now,
            content_sha256=content_hash,
            rights_note=entry["rights_note"],
            provenance_class=WEB_FINDING_PROVENANCE,
            is_official_authority=False,
            corpus_identifier=None,
            requires_exact_human_review=True,
        )
        session.add(finding)
        findings.append(finding)

    await session.flush()
    return {
        "work_order_id": wo.id,
        "minimized_query": search_result.minimized_query,
        "redactions": sorted(set(minimized.redactions) | set(search_result.redactions)),
        "adapter_statuses": dict(search_result.adapter_statuses),
        "findings": findings,
    }


async def list_web_research_findings(
    session: AsyncSession,
    *,
    actor_user_id: str,
    work_order_id: str | None = None,
) -> list[WebResearchFinding]:
    principals = await legal_agents._user_firm_principals(session, actor_user_id)
    if not principals:
        raise legal_agents.LegalAgentAccessError()
    stmt = select(WebResearchFinding).where(
        WebResearchFinding.owner_principal_id.in_(principals)
    )
    if work_order_id is not None:
        stmt = stmt.where(WebResearchFinding.work_order_id == work_order_id)
    return list(
        (
            await session.execute(
                stmt.order_by(WebResearchFinding.created_at.desc()).execution_options(
                    populate_existing=True
                )
            )
        ).scalars()
    )


async def get_web_research_finding(
    session: AsyncSession,
    *,
    finding_id: str,
    actor_user_id: str,
) -> WebResearchFinding:
    finding = await session.get(WebResearchFinding, finding_id, populate_existing=True)
    if finding is None:
        raise legal_agents.LegalAgentAccessError()
    if not await legal_agents._can_act_for_owner_principal(
        session, actor_user_id, finding.owner_principal_id
    ):
        raise legal_agents.LegalAgentAccessError()
    return finding


async def verify_web_research_finding(
    session: AsyncSession,
    *,
    finding_id: str,
    actor_user_id: str,
    verification_notes: str,
) -> WebResearchFinding:
    """Professional verification of a web research finding.

    Preserves `provenance_class='untrusted_web_finding'`, `is_official_authority=False`,
    `corpus_identifier=None`, and `requires_exact_human_review=True`.
    """
    finding = (
        await session.execute(
            select(WebResearchFinding)
            .where(WebResearchFinding.id == finding_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if finding is None:
        raise legal_agents.LegalAgentAccessError()
    if not await legal_agents._can_act_for_owner_principal(
        session,
        actor_user_id,
        finding.owner_principal_id,
        permissions=(PERM_REVIEW, PERM_PUBLISH),
    ):
        raise legal_agents.LegalAgentAccessError()
    now = await task_service.database_time(session)
    finding.verified_by_professional_id = actor_user_id
    finding.verified_at = now
    finding.verification_notes = verification_notes.strip()
    finding.requires_exact_human_review = True
    finding.revision += 1
    await session.flush()
    return finding


# ===========================================================================
# 4. M10 NEGOTIATION SUPPORT (Group 11.1)
# ===========================================================================


async def create_negotiation_authority(
    session: AsyncSession,
    *,
    profile_id: str,
    actor_user_id: str,
    matter_id: str,
    engagement_reference: str,
    counterparty_name: str,
    objectives: list[str],
    limits: dict[str, Any],
    allowed_concessions: list[str],
    excluded_terms: list[str],
    expires_at: datetime,
    approved_channel: str | None = None,
) -> NegotiationAuthority:
    """Create a draft matter-bound client NegotiationAuthority."""
    profile, owner_key = await _load_owned_profile(
        session, profile_id=profile_id, actor_user_id=actor_user_id
    )
    matter = await _load_active_matter(session, matter_id)
    now = await task_service.database_time(session)
    if expires_at <= now:
        raise legal_agents.LegalAgentCapabilityError(
            "Negotiation authority expires_at must be in the future.", code="invalid_expiry"
        )
    clean_eng = engagement_reference.strip()
    clean_cp = counterparty_name.strip()
    if not clean_eng or not clean_cp:
        raise legal_agents.LegalAgentCapabilityError(
            "engagement_reference and counterparty_name are required.",
            code="missing_required_fields",
        )
    clean_channel = (
        approved_channel.strip() if approved_channel and approved_channel.strip() else None
    )
    clean_objectives = [str(o).strip() for o in objectives if str(o).strip()]
    clean_concessions = [str(c).strip() for c in allowed_concessions if str(c).strip()]
    clean_excluded = [str(e).strip() for e in excluded_terms if str(e).strip()]

    auth_hash = hash_payload(
        {
            "matter_id": matter.id,
            "engagement_reference": clean_eng,
            "counterparty_name": clean_cp,
            "approved_channel": clean_channel,
            "objectives": clean_objectives,
            "limits": limits,
            "allowed_concessions": clean_concessions,
            "excluded_terms": clean_excluded,
            "expires_at": expires_at.isoformat(),
        }
    )
    auth = NegotiationAuthority(
        owner_principal_id=owner_key,
        profile_id=profile.id,
        professional_agent_id=profile.agent_id,
        matter_id=matter.id,
        client_user_id=matter.owner_user_id,
        engagement_reference=clean_eng,
        counterparty_name=clean_cp,
        approved_channel=clean_channel,
        objectives=clean_objectives,
        limits=dict(limits),
        allowed_concessions=clean_concessions,
        excluded_terms=clean_excluded,
        expires_at=expires_at,
        authority_hash=auth_hash,
        status="draft",
    )
    session.add(auth)
    await session.flush()
    return auth


async def get_negotiation_authority(
    session: AsyncSession,
    *,
    authority_id: str,
    actor_user_id: str,
) -> NegotiationAuthority:
    auth = await session.get(NegotiationAuthority, authority_id, populate_existing=True)
    if auth is None:
        raise legal_agents.LegalAgentAccessError()
    is_client = auth.client_user_id == actor_user_id
    is_firm = await legal_agents._can_act_for_owner_principal(
        session, actor_user_id, auth.owner_principal_id
    )
    if not (is_client or is_firm):
        raise legal_agents.LegalAgentAccessError()
    return auth


async def client_approve_negotiation_authority(
    session: AsyncSession,
    *,
    authority_id: str,
    client_user_id: str,
    expected_authority_hash: str,
) -> NegotiationAuthority:
    """Client exact-hash approval activating a NegotiationAuthority."""
    auth = (
        await session.execute(
            select(NegotiationAuthority)
            .where(NegotiationAuthority.id == authority_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if auth is None or auth.client_user_id != client_user_id:
        raise legal_agents.LegalAgentAccessError()
    now = await task_service.database_time(session)
    if auth.status == "revoked":
        raise legal_agents.LegalWorkOrderConflictError(
            "Revoked negotiation authority cannot be approved.", code="authority_revoked"
        )
    if auth.expires_at <= now:
        auth.status = "expired"
        await session.flush()
        raise legal_agents.LegalWorkOrderConflictError(
            "Negotiation authority has expired.", code="authority_expired"
        )
    if expected_authority_hash.strip() != auth.authority_hash:
        raise legal_agents.LegalWorkOrderConflictError(
            "Client approval hash does not match the exact negotiation authority hash.",
            code="authority_hash_mismatch",
        )
    auth.client_approved_hash = auth.authority_hash
    auth.client_approved_at = now
    auth.status = "active"
    auth.revision += 1
    await session.flush()
    return auth


async def revoke_negotiation_authority(
    session: AsyncSession,
    *,
    authority_id: str,
    actor_user_id: str,
) -> NegotiationAuthority:
    auth = (
        await session.execute(
            select(NegotiationAuthority)
            .where(NegotiationAuthority.id == authority_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if auth is None:
        raise legal_agents.LegalAgentAccessError()
    is_client = auth.client_user_id == actor_user_id
    is_firm = await legal_agents._can_act_for_owner_principal(
        session, actor_user_id, auth.owner_principal_id
    )
    if not (is_client or is_firm):
        raise legal_agents.LegalAgentAccessError()
    now = await task_service.database_time(session)
    auth.status = "revoked"
    auth.revoked_at = now
    auth.revision += 1
    await session.flush()
    return auth


async def draft_negotiation_position(
    session: AsyncSession,
    *,
    authority_id: str,
    actor_user_id: str,
    position_kind: str,
    summary: str,
    terms_body: dict[str, Any],
    is_binding_or_settlement: bool = False,
    action_mode: str = "human_required",
    channel: str | None = None,
    work_order_id: str | None = None,
    drafted_by_agent_type: str = "legal",
) -> NegotiationPosition:
    """Draft a negotiation position under an active, client-approved NegotiationAuthority.

    Legal agents may draft ONLY (`external_contact_blocked=True`).
    Binding/settlement positions always require `human_required` mode.
    """
    auth = await session.get(NegotiationAuthority, authority_id, populate_existing=True)
    if auth is None:
        raise legal_agents.LegalAgentAccessError()
    if not await legal_agents._can_act_for_owner_principal(
        session, actor_user_id, auth.owner_principal_id
    ):
        raise legal_agents.LegalAgentAccessError()
    now = await task_service.database_time(session)
    if auth.status != "active" or auth.client_approved_hash != auth.authority_hash:
        raise legal_agents.LegalAgentAuthorityError(
            "An active, client-approved NegotiationAuthority is required "
            "before drafting positions.",
            code="negotiation_authority_inactive",
        )
    if auth.expires_at <= now:
        auth.status = "expired"
        await session.flush()
        raise legal_agents.LegalAgentAuthorityError(
            "NegotiationAuthority has expired.", code="negotiation_authority_expired"
        )
    if action_mode not in NEGOTIATION_ACTION_MODES:
        raise legal_agents.LegalAgentCapabilityError(
            f"Invalid negotiation action_mode: {action_mode}", code="invalid_action_mode"
        )
    effective_binding = is_binding_or_settlement or (
        position_kind.strip().lower() in _BINDING_POSITION_KINDS
    )
    if effective_binding and action_mode != "human_required":
        raise legal_agents.LegalAgentAuthorityError(
            "Settlement, acceptance, waiver, or binding positions must always be human_required.",
            code="binding_position_requires_human",
        )
    if work_order_id is not None:
        wo = await session.get(LegalWorkOrder, work_order_id, populate_existing=True)
        if (
            wo is None
            or wo.owner_principal_id != auth.owner_principal_id
            or wo.matter_id != auth.matter_id
        ):
            raise legal_agents.LegalAgentAccessError()

    clean_channel = channel.strip() if channel and channel.strip() else auth.approved_channel
    channel_approved = bool(
        clean_channel and auth.approved_channel and clean_channel == auth.approved_channel
    )
    terms_hash = hash_payload(
        {
            "authority_id": auth.id,
            "position_kind": position_kind.strip(),
            "summary": summary.strip(),
            "terms_body": terms_body,
            "is_binding_or_settlement": effective_binding,
        }
    )

    pos = NegotiationPosition(
        negotiation_authority_id=auth.id,
        owner_principal_id=auth.owner_principal_id,
        matter_id=auth.matter_id,
        work_order_id=work_order_id,
        position_kind=position_kind.strip(),
        summary=summary.strip(),
        terms_body=dict(terms_body),
        terms_hash=terms_hash,
        action_mode=action_mode,
        is_binding_or_settlement=effective_binding,
        channel=clean_channel,
        channel_approved=channel_approved,
        external_contact_blocked=True,
        drafted_by_agent_type=drafted_by_agent_type.strip() or "legal",
        client_visible_receipt=True,
        status="draft",
    )
    session.add(pos)
    await session.flush()
    return pos


async def get_negotiation_position(
    session: AsyncSession,
    *,
    position_id: str,
    actor_user_id: str,
) -> NegotiationPosition:
    pos = await session.get(NegotiationPosition, position_id, populate_existing=True)
    if pos is None:
        raise legal_agents.LegalAgentAccessError()
    auth = await session.get(
        NegotiationAuthority, pos.negotiation_authority_id, populate_existing=True
    )
    is_client = auth is not None and auth.client_user_id == actor_user_id
    is_firm = await legal_agents._can_act_for_owner_principal(
        session, actor_user_id, pos.owner_principal_id
    )
    if not (is_client or is_firm):
        raise legal_agents.LegalAgentAccessError()
    return pos


async def client_approve_negotiation_position(
    session: AsyncSession,
    *,
    position_id: str,
    client_user_id: str,
    expected_terms_hash: str,
) -> NegotiationPosition:
    """Client exact-terms approval for a NegotiationPosition."""
    pos = (
        await session.execute(
            select(NegotiationPosition)
            .where(NegotiationPosition.id == position_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if pos is None:
        raise legal_agents.LegalAgentAccessError()
    auth = await session.get(
        NegotiationAuthority, pos.negotiation_authority_id, populate_existing=True
    )
    if auth is None or auth.client_user_id != client_user_id:
        raise legal_agents.LegalAgentAccessError()
    if pos.status in ("dispatched", "withdrawn", "rejected"):
        raise legal_agents.LegalWorkOrderConflictError(
            f"Cannot approve position in state '{pos.status}'."
        )
    if expected_terms_hash.strip() != pos.terms_hash:
        raise legal_agents.LegalWorkOrderConflictError(
            "Client approval hash does not match the exact position terms_hash.",
            code="terms_hash_mismatch",
        )
    now = await task_service.database_time(session)
    pos.client_exact_approval_hash = pos.terms_hash
    pos.client_approved_by_user_id = client_user_id
    pos.client_approved_at = now
    if (
        pos.professional_exact_approval_id is not None
        and pos.professional_approved_hash == pos.terms_hash
    ):
        pos.status = "approved"
    else:
        pos.status = "awaiting_approvals"
    pos.revision += 1
    await session.flush()
    return pos


async def professional_approve_negotiation_position(
    session: AsyncSession,
    *,
    position_id: str,
    actor_user_id: str,
    expected_terms_hash: str,
    approved_channel: str | None = None,
) -> NegotiationPosition:
    """Professional exact review & approval of a NegotiationPosition."""
    pos = (
        await session.execute(
            select(NegotiationPosition)
            .where(NegotiationPosition.id == position_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if pos is None:
        raise legal_agents.LegalAgentAccessError()
    if not await legal_agents._can_act_for_owner_principal(
        session,
        actor_user_id,
        pos.owner_principal_id,
        permissions=(PERM_REVIEW, PERM_PUBLISH),
    ):
        raise legal_agents.LegalAgentAccessError()
    if pos.status in ("dispatched", "withdrawn", "rejected"):
        raise legal_agents.LegalWorkOrderConflictError(
            f"Cannot approve position in state '{pos.status}'."
        )
    if expected_terms_hash.strip() != pos.terms_hash:
        raise legal_agents.LegalWorkOrderConflictError(
            "Professional approval hash does not match the exact position terms_hash.",
            code="terms_hash_mismatch",
        )
    auth = await session.get(
        NegotiationAuthority, pos.negotiation_authority_id, populate_existing=True
    )
    if auth is None:
        raise legal_agents.LegalAgentAccessError()

    if approved_channel and approved_channel.strip():
        clean_ch = approved_channel.strip()
        auth.approved_channel = clean_ch
        pos.channel = clean_ch
        pos.channel_approved = True

    now = await task_service.database_time(session)
    pos.professional_exact_approval_id = actor_user_id
    pos.professional_approved_hash = pos.terms_hash
    pos.professional_approved_at = now
    if not pos.is_binding_or_settlement or pos.client_exact_approval_hash == pos.terms_hash:
        pos.status = "approved"
    else:
        pos.status = "awaiting_approvals"
    pos.revision += 1
    await session.flush()
    return pos


async def dispatch_negotiation_position(
    session: AsyncSession,
    *,
    position_id: str,
    actor_user_id: str,
    actor_type: Literal["professional_human", "professional_agent", "legal_agent"] = (
        "professional_human"
    ),
    channel: str | None = None,
    outbox_receipt_reference: str | None = None,
) -> NegotiationPosition:
    """Dispatch an outbound negotiation position through professional human/agent ONLY.

    Strictly enforces:
    - Legal agents can NEVER send externally (403).
    - Recorded engagement + active non-expired client-approved NegotiationAuthority.
    - Professional delegation policy `negotiate` rule (defaults to `prohibited`).
    - Firm-approved counterparty channel.
    - Exact client + professional approvals for any binding/settlement position,
      and professional exact approval for `human_required` positions.
    """
    if actor_type == "legal_agent":
        raise legal_agents.LegalAgentChannelError(
            "Legal agents may never communicate externally with a counterparty."
        )
    pos = (
        await session.execute(
            select(NegotiationPosition)
            .where(NegotiationPosition.id == position_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if pos is None:
        raise legal_agents.LegalAgentAccessError()
    if not await legal_agents._can_act_for_owner_principal(
        session, actor_user_id, pos.owner_principal_id
    ):
        raise legal_agents.LegalAgentAccessError()
    if pos.status == "dispatched":
        return pos
    if pos.status in ("rejected", "withdrawn"):
        raise legal_agents.LegalWorkOrderConflictError(
            f"Cannot dispatch position in state '{pos.status}'."
        )

    auth = await session.get(
        NegotiationAuthority, pos.negotiation_authority_id, populate_existing=True
    )
    if auth is None:
        raise legal_agents.LegalAgentAccessError()
    now = await task_service.database_time(session)
    if (
        auth.status != "active"
        or auth.client_approved_hash != auth.authority_hash
        or not auth.engagement_reference.strip()
    ):
        raise legal_agents.LegalAgentAuthorityError(
            "Outbound negotiation requires a recorded engagement and active "
            "client-approved authority.",
            code="negotiation_authority_inactive",
        )
    if auth.expires_at <= now:
        auth.status = "expired"
        await session.flush()
        raise legal_agents.LegalAgentAuthorityError(
            "Negotiation authority has expired.", code="negotiation_authority_expired"
        )

    # Check professional agent policy rule for `negotiate` / `proposal` (defaults to prohibited).
    act_status = await professional_service.agent_may_act_now(session, auth.professional_agent_id)
    if not act_status.allowed or act_status.config is None:
        raise legal_agents.LegalAgentEligibilityError(
            f"Professional agent may not act now ({act_status.code or 'ineligible'})."
        )
    negotiate_mode = _parse_policy_action_mode(act_status.config, "negotiate", "")
    if not negotiate_mode:
        negotiate_mode = _parse_policy_action_mode(act_status.config, "proposal", "prohibited")
    if negotiate_mode == "prohibited":
        raise legal_agents.LegalAgentAuthorityError(
            "Delegation policy prohibits negotiation (negotiate/proposal rule is prohibited).",
            code="negotiation_policy_prohibited",
        )

    # Verify firm-approved counterparty channel.
    effective_channel = (channel.strip() if channel and channel.strip() else pos.channel) or ""
    if (
        not effective_channel
        or not auth.approved_channel
        or effective_channel != auth.approved_channel
        or not pos.channel_approved
    ):
        raise legal_agents.LegalAgentAuthorityError(
            "Negotiation messages may only be sent on a firm-approved channel "
            "for this counterparty.",
            code="channel_not_approved",
        )

    # Verify required exact approvals (silence / timeout approve nothing).
    has_prof = (
        pos.professional_exact_approval_id is not None
        and pos.professional_approved_hash == pos.terms_hash
    )
    has_client = (
        pos.client_exact_approval_hash is not None
        and pos.client_exact_approval_hash == pos.terms_hash
    )
    if pos.is_binding_or_settlement:
        if not (has_client and has_prof):
            raise legal_agents.LegalWorkOrderConflictError(
                "Binding, settlement, acceptance, or waiver positions require BOTH "
                "client exact-terms approval AND professional exact review.",
                code="exact_approvals_required",
            )
    elif pos.action_mode == "human_required" or negotiate_mode == "human_required":
        if not has_prof:
            raise legal_agents.LegalWorkOrderConflictError(
                "Outbound human-required negotiation position requires exact professional review.",
                code="professional_approval_required",
            )

    pos.channel = effective_channel
    pos.dispatched_by_actor_type = actor_type
    pos.dispatched_by_user_id = actor_user_id
    pos.dispatched_at = now
    pos.outbox_receipt_reference = (
        outbox_receipt_reference.strip()
        if outbox_receipt_reference and outbox_receipt_reference.strip()
        else f"outbox-neg-{uuid.uuid4().hex[:12]}"
    )
    pos.status = "dispatched"
    pos.revision += 1
    await session.flush()
    return pos


# ===========================================================================
# 5. M10 FILING PREPARATION & SUBMISSION (Group 11.2)
# ===========================================================================


async def create_filing_package(
    session: AsyncSession,
    *,
    profile_id: str,
    actor_user_id: str,
    matter_id: str,
    engagement_reference: str,
    forum: str,
    jurisdiction: str,
    title: str,
    forms_and_bundles: list[dict[str, Any]],
    checklist: list[dict[str, Any]],
    computed_deadline_at: datetime | None = None,
    filing_fee_minor: int = 0,
    filing_fee_currency: str = "USD",
    fee_authority_reference: str | None = None,
    work_order_id: str | None = None,
) -> FilingPackage:
    """Create a matter-bound FilingPackage.

    Any agent-computed deadline ALWAYS starts with `deadline_status='unconfirmed_candidate'`
    until explicitly confirmed by a qualified professional.
    """
    profile, owner_key = await _load_owned_profile(
        session, profile_id=profile_id, actor_user_id=actor_user_id
    )
    matter = await _load_active_matter(session, matter_id)
    _require_nonneg_int(filing_fee_minor, "filing_fee_minor")
    clean_currency = _validate_currency(filing_fee_currency)
    clean_eng = engagement_reference.strip()
    clean_forum = forum.strip()
    clean_title = title.strip()
    if not clean_eng or not clean_forum or not clean_title:
        raise legal_agents.LegalAgentCapabilityError(
            "engagement_reference, forum, and title are required.",
            code="missing_required_fields",
        )
    if work_order_id is not None:
        wo = await session.get(LegalWorkOrder, work_order_id, populate_existing=True)
        if wo is None or wo.owner_principal_id != owner_key or wo.matter_id != matter.id:
            raise legal_agents.LegalAgentAccessError()

    package_hash = hash_payload(
        {
            "matter_id": matter.id,
            "engagement_reference": clean_eng,
            "forum": clean_forum,
            "jurisdiction": jurisdiction.strip(),
            "title": clean_title,
            "forms_and_bundles": forms_and_bundles,
            "checklist": checklist,
            "computed_deadline_at": computed_deadline_at.isoformat()
            if computed_deadline_at
            else None,
            "filing_fee_minor": filing_fee_minor,
            "filing_fee_currency": clean_currency,
        }
    )

    pkg = FilingPackage(
        owner_principal_id=owner_key,
        profile_id=profile.id,
        professional_agent_id=profile.agent_id,
        matter_id=matter.id,
        client_user_id=matter.owner_user_id,
        work_order_id=work_order_id,
        engagement_reference=clean_eng,
        forum=clean_forum,
        jurisdiction=jurisdiction.strip(),
        title=clean_title,
        forms_and_bundles=list(forms_and_bundles),
        checklist=list(checklist),
        package_hash=package_hash,
        computed_deadline_at=computed_deadline_at,
        deadline_status="unconfirmed_candidate",
        filing_fee_minor=filing_fee_minor,
        filing_fee_currency=clean_currency,
        fee_authority_reference=fee_authority_reference.strip()
        if fee_authority_reference and fee_authority_reference.strip()
        else None,
        professional_confirmed_forum_deadline_fees=False,
        status="draft",
    )
    session.add(pkg)
    await session.flush()
    return pkg


async def get_filing_package(
    session: AsyncSession,
    *,
    package_id: str,
    actor_user_id: str,
) -> tuple[FilingPackage, list[FilingSubmission]]:
    pkg = await session.get(FilingPackage, package_id, populate_existing=True)
    if pkg is None:
        raise legal_agents.LegalAgentAccessError()
    is_client = pkg.client_user_id == actor_user_id
    is_firm = await legal_agents._can_act_for_owner_principal(
        session, actor_user_id, pkg.owner_principal_id
    )
    if not (is_client or is_firm):
        raise legal_agents.LegalAgentAccessError()
    subs = list(
        (
            await session.execute(
                select(FilingSubmission)
                .where(FilingSubmission.filing_package_id == pkg.id)
                .order_by(FilingSubmission.created_at.asc())
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )
    return pkg, subs


async def client_authorize_filing_package(
    session: AsyncSession,
    *,
    package_id: str,
    client_user_id: str,
    expected_package_hash: str,
    fee_authority_reference: str | None = None,
) -> FilingPackage:
    """Client exact-package authorization (and optional separate fee payment authority)."""
    pkg = (
        await session.execute(
            select(FilingPackage)
            .where(FilingPackage.id == package_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if pkg is None or pkg.client_user_id != client_user_id:
        raise legal_agents.LegalAgentAccessError()
    if pkg.status in ("submitted", "confirmed", "cancelled"):
        raise legal_agents.LegalWorkOrderConflictError(
            f"Cannot authorize filing package in state '{pkg.status}'."
        )
    if expected_package_hash.strip() != pkg.package_hash:
        raise legal_agents.LegalWorkOrderConflictError(
            "Client authorization hash does not match the exact filing package_hash.",
            code="package_hash_mismatch",
        )
    now = await task_service.database_time(session)
    pkg.client_authorized_hash = pkg.package_hash
    pkg.client_authorized_at = now
    if fee_authority_reference and fee_authority_reference.strip():
        pkg.fee_authority_reference = fee_authority_reference.strip()
    if (
        pkg.professional_approved_hash == pkg.package_hash
        and pkg.professional_confirmed_forum_deadline_fees
    ):
        pkg.status = "ready_to_submit"
    else:
        pkg.status = "client_authorized"
    pkg.revision += 1
    await session.flush()
    return pkg


async def professional_approve_filing_package(
    session: AsyncSession,
    *,
    package_id: str,
    actor_user_id: str,
    expected_package_hash: str,
    confirm_forum_deadline_fees: bool = False,
    fee_authority_reference: str | None = None,
) -> FilingPackage:
    """Professional exact-package approval and explicit forum/deadline/fee confirmation."""
    pkg = (
        await session.execute(
            select(FilingPackage)
            .where(FilingPackage.id == package_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if pkg is None:
        raise legal_agents.LegalAgentAccessError()
    if not await legal_agents._can_act_for_owner_principal(
        session,
        actor_user_id,
        pkg.owner_principal_id,
        permissions=(PERM_REVIEW, PERM_PUBLISH),
    ):
        raise legal_agents.LegalAgentAccessError()
    if pkg.status in ("submitted", "confirmed", "cancelled"):
        raise legal_agents.LegalWorkOrderConflictError(
            f"Cannot approve filing package in state '{pkg.status}'."
        )
    if expected_package_hash.strip() != pkg.package_hash:
        raise legal_agents.LegalWorkOrderConflictError(
            "Professional approval hash does not match the exact filing package_hash.",
            code="package_hash_mismatch",
        )
    now = await task_service.database_time(session)
    pkg.professional_approved_hash = pkg.package_hash
    pkg.professional_approved_by_user_id = actor_user_id
    pkg.professional_approved_at = now
    if confirm_forum_deadline_fees:
        pkg.professional_confirmed_forum_deadline_fees = True
        pkg.deadline_status = "confirmed"
        if fee_authority_reference and fee_authority_reference.strip():
            pkg.fee_authority_reference = fee_authority_reference.strip()
    elif fee_authority_reference and fee_authority_reference.strip():
        raise legal_agents.LegalAgentCapabilityError(
            "fee_authority_reference requires confirm_forum_deadline_fees=True.",
            code="fee_confirmation_required",
        )
    if (
        pkg.client_authorized_hash == pkg.package_hash
        and pkg.professional_confirmed_forum_deadline_fees
    ):
        pkg.status = "ready_to_submit"
    pkg.revision += 1
    await session.flush()
    return pkg


async def submit_filing(
    session: AsyncSession,
    *,
    package_id: str,
    actor_user_id: str,
    action_identity: str,
    submission_channel: str,
    action_mode: str = "human_required",
    receipt_reference: str | None = None,
    initial_status: Literal["submitted", "uncertain", "confirmed"] | None = None,
    caller_is_legal_agent: bool = False,
) -> tuple[FilingSubmission, bool]:
    """Submit or record a filing under one idempotent `action_identity`.

    Strictly enforces:
    - Legal agents NEVER submit externally (403).
    - `action_mode` is ALWAYS `human_required` — never configurable as automatic (422).
    - Repeat calls with the same `action_identity` return the existing record without
      double-filing (including returning `uncertain` submissions for reconciliation).
    - Requires recorded engagement, exact client authorization, exact professional
      package approval, confirmed forum/deadline/fees, and separate fee payment authority
      when `filing_fee_minor > 0`.
    """
    if caller_is_legal_agent:
        raise legal_agents.LegalAgentChannelError(
            "Legal agents may never submit filings to a court, registry, or external forum."
        )
    if action_mode != "human_required":
        raise legal_agents.LegalAgentCapabilityError(
            "Filing submission is ALWAYS human_required and can never be configured as automatic.",
            code="filing_always_human_required",
        )
    if submission_channel not in FILING_SUBMISSION_CHANNELS:
        raise legal_agents.LegalAgentCapabilityError(
            f"Unsupported filing submission_channel: {submission_channel}",
            code="invalid_submission_channel",
        )
    clean_action_id = action_identity.strip()
    if not clean_action_id:
        raise legal_agents.LegalAgentCapabilityError(
            "action_identity is required for idempotent filing submission.",
            code="action_identity_required",
        )

    pkg = (
        await session.execute(
            select(FilingPackage)
            .where(FilingPackage.id == package_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if pkg is None:
        raise legal_agents.LegalAgentAccessError()
    if not await legal_agents._can_act_for_owner_principal(
        session,
        actor_user_id,
        pkg.owner_principal_id,
        permissions=(PERM_REVIEW, PERM_PUBLISH),
    ):
        raise legal_agents.LegalAgentAccessError()

    # Idempotency check under unique action_identity (never double-file or blindly resend).
    existing = (
        await session.execute(
            select(FilingSubmission)
            .where(FilingSubmission.action_identity == clean_action_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.owner_principal_id != pkg.owner_principal_id:
            raise legal_agents.LegalAgentAccessError()
        if (
            existing.filing_package_id != pkg.id
            or existing.package_hash != pkg.package_hash
        ):
            raise legal_agents.LegalWorkOrderConflictError(
                "action_identity was already used for a different filing package or revision.",
                code="action_identity_conflict",
            )
        return existing, True

    # Verify all mandatory pre-filing gates (timeout/silence never files).
    if not pkg.engagement_reference.strip():
        raise legal_agents.LegalWorkOrderConflictError(
            "Recorded engagement is required before filing.", code="engagement_required"
        )
    if pkg.client_authorized_hash != pkg.package_hash:
        raise legal_agents.LegalWorkOrderConflictError(
            "Client authorization of the exact filing package is required before submission.",
            code="client_authorization_required",
        )
    if pkg.professional_approved_hash != pkg.package_hash:
        raise legal_agents.LegalWorkOrderConflictError(
            "Professional approval of the exact filing package is required before submission.",
            code="professional_approval_required",
        )
    if not pkg.professional_confirmed_forum_deadline_fees or pkg.deadline_status != "confirmed":
        raise legal_agents.LegalWorkOrderConflictError(
            "A qualified professional must confirm forum, deadline, and fees before submission.",
            code="forum_deadline_fees_unconfirmed",
        )
    if pkg.filing_fee_minor > 0 and not (
        pkg.fee_authority_reference and pkg.fee_authority_reference.strip()
    ):
        raise legal_agents.LegalWorkOrderConflictError(
            "Separate payment authority (fee_authority_reference) is required for filing fees.",
            code="fee_authority_required",
        )
    clean_receipt = (
        receipt_reference.strip() if receipt_reference and receipt_reference.strip() else None
    )
    if submission_channel == "manual_with_receipt" and not clean_receipt:
        raise legal_agents.LegalAgentCapabilityError(
            "Manual filing recording requires a receipt_reference.",
            code="receipt_reference_required",
        )

    now = await task_service.database_time(session)
    if initial_status == "confirmed" and not (
        submission_channel == "manual_with_receipt" and clean_receipt
    ):
        raise legal_agents.LegalAgentCapabilityError(
            "initial_status='confirmed' is only permitted for manual_with_receipt with a receipt.",
            code="invalid_initial_status",
        )
    if initial_status is not None:
        sub_status = initial_status
    elif submission_channel == "manual_with_receipt":
        sub_status = "confirmed"
    else:
        sub_status = "submitted"

    sub = FilingSubmission(
        filing_package_id=pkg.id,
        owner_principal_id=pkg.owner_principal_id,
        matter_id=pkg.matter_id,
        action_mode="human_required",
        action_identity=clean_action_id,
        package_hash=pkg.package_hash,
        submission_channel=submission_channel,
        submitted_by_user_id=actor_user_id,
        receipt_reference=clean_receipt,
        status=sub_status,
        submitted_at=now,
        reconciled_at=now if sub_status == "confirmed" else None,
    )
    session.add(sub)
    pkg.status = "confirmed" if sub_status == "confirmed" else "submitted"
    pkg.revision += 1
    await session.flush()
    return sub, False


async def reconcile_filing_submission(
    session: AsyncSession,
    *,
    submission_id: str,
    actor_user_id: str,
    reconciled_status: Literal["confirmed", "failed"],
    receipt_reference: str | None = None,
    reconciliation_notes: str | None = None,
) -> FilingSubmission:
    """Reconcile an `uncertain` or `submitted` filing submission without blind resending."""
    sub = (
        await session.execute(
            select(FilingSubmission)
            .where(FilingSubmission.id == submission_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if sub is None:
        raise legal_agents.LegalAgentAccessError()
    if not await legal_agents._can_act_for_owner_principal(
        session,
        actor_user_id,
        sub.owner_principal_id,
        permissions=(PERM_REVIEW, PERM_PUBLISH),
    ):
        raise legal_agents.LegalAgentAccessError()
    if sub.status not in ("uncertain", "submitted"):
        raise legal_agents.LegalWorkOrderConflictError(
            f"Cannot reconcile filing submission in state '{sub.status}'.",
            code="reconciliation_not_allowed",
        )
    effective_receipt = (
        receipt_reference.strip()
        if receipt_reference and receipt_reference.strip()
        else sub.receipt_reference
    )
    if reconciled_status == "confirmed" and not effective_receipt:
        raise legal_agents.LegalAgentCapabilityError(
            "Confirming a reconciled filing requires a receipt_reference.",
            code="receipt_reference_required",
        )

    now = await task_service.database_time(session)
    sub.status = reconciled_status
    sub.receipt_reference = effective_receipt
    sub.reconciled_at = now
    sub.reconciliation_notes = (
        reconciliation_notes.strip() if reconciliation_notes else None
    )
    sub.revision += 1

    pkg = await session.get(FilingPackage, sub.filing_package_id, populate_existing=True)
    if pkg is not None:
        pkg.status = "confirmed" if reconciled_status == "confirmed" else "failed"
        pkg.revision += 1
    await session.flush()
    return sub
