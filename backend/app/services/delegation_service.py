"""Immutable delegation/workflow proposals for the professional builder (6.6).

No prompt, model output or saved proposal becomes operative permission here.
Publication and runtime admission remain separate, gated operations.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import AgentIdentity, Membership, Organisation
from app.models.professional import (
    AgentConfiguration,
    AgentWorkflowVersion,
    DelegationPolicyVersion,
    LawyerProfile,
)
from app.services import professional_service as profiles
from app.services.authority import PERM_EDIT, PERM_PUBLISH, PERM_REVIEW, can_act_for_agent
from app.services.delegation_contract import SaveDelegationDraft


class DelegationAccessError(RuntimeError):
    """The actor cannot inspect or configure this professional's policy."""


class DelegationConflictError(RuntimeError):
    """A revision, binding or operation identity changed."""


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _hash(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


async def _access(
    session: AsyncSession, config_id: str, user_id: str, *, write: bool,
) -> tuple[AgentConfiguration, LawyerProfile, AgentIdentity, str]:
    config = await session.get(AgentConfiguration, config_id)
    if config is None:
        raise DelegationAccessError("delegation draft not accessible")
    profile = (await session.execute(select(LawyerProfile).where(
        LawyerProfile.id == config.profile_id,
    ).with_for_update(read=not write).execution_options(populate_existing=True))).scalar_one()
    agent = (await session.execute(select(AgentIdentity).where(
        AgentIdentity.id == profile.agent_id,
    ).with_for_update(read=True).execution_options(populate_existing=True))).scalar_one_or_none()
    if (agent is None or agent.agent_type not in ("lawyer", "firm") or agent.status != "active"
            or agent.id != config.agent_id
            or bool(agent.owner_user_id) == bool(agent.owner_org_id)):
        raise DelegationAccessError("delegation draft not accessible")
    if agent.owner_user_id:
        if (agent.owner_user_id != user_id or profile.owner_user_id != user_id
                or profile.organisation_id is not None):
            raise DelegationAccessError("delegation draft not accessible")
        owner = f"user:{agent.owner_user_id}"
    else:
        organisation = (await session.execute(select(Organisation).where(
            Organisation.id == agent.owner_org_id,
        ).with_for_update(read=True).execution_options(populate_existing=True))).scalar_one_or_none()
        member = (await session.execute(select(Membership).where(
            Membership.organisation_id == agent.owner_org_id, Membership.user_id == user_id,
        ).with_for_update(read=True).execution_options(populate_existing=True))).scalar_one_or_none()
        required = {PERM_EDIT} if write else {PERM_EDIT, PERM_PUBLISH}
        if (organisation is None or organisation.status != "active"
                or profile.organisation_id != organisation.id
                or member is None or member.status != "active"
                or not required & {p.strip() for p in member.permissions.split(",")}):
            raise DelegationAccessError("delegation draft not accessible")
        owner = f"organisation:{organisation.id}"
    config = (await session.execute(select(AgentConfiguration).where(
        AgentConfiguration.id == config_id,
    ).with_for_update(read=not write).execution_options(populate_existing=True))).scalar_one()
    return config, profile, agent, owner


async def save(
    session: AsyncSession, *, config_id: str, user_id: str, command: SaveDelegationDraft,
    commit: bool = True,
) -> DelegationPolicyVersion:
    config, profile, agent, owner = await _access(session, config_id, user_id, write=True)
    if config.status not in (profiles.DRAFT, profiles.PREVIEW):
        raise DelegationConflictError("create a new configuration version to change delegation")
    base_hash = profiles.compute_base_content_hash(config)
    request_hash = _hash({"actor": user_id, "command": command.model_dump(mode="json")})
    existing = (await session.execute(select(DelegationPolicyVersion).where(
        DelegationPolicyVersion.config_id == config_id,
        DelegationPolicyVersion.operation_id == command.operation_id,
    ))).scalar_one_or_none()
    if existing is not None:
        if (existing.operation_hash != request_hash or existing.owner_principal_key != owner
                or existing.configuration_base_hash != base_hash):
            raise DelegationConflictError("operation reused with changed content or owner")
        if commit:
            await session.commit()
        return existing
    if config.policy_revision != command.expected_revision:
        raise DelegationConflictError("delegation revision changed; reload before saving")
    if config.policy_revision >= 1000:
        raise DelegationConflictError("create a new configuration version for further revisions")
    policy = command.policy
    scopes = (
        (policy.jurisdictions, config.allowed_jurisdictions, profile.jurisdictions),
        (policy.topics, config.practice_areas, profile.practice_areas),
        (policy.languages, profile.languages, profile.languages),
    )
    for requested, configured, verified_profile in scopes:
        if not set(requested) <= (set(configured.split(",")) & set(verified_profile.split(","))):
            raise DelegationConflictError("delegation scope must fit the profile and configuration")
    for reviewer in (policy.review.primary_user_id, policy.review.backup_user_id):
        if reviewer and not await can_act_for_agent(session, reviewer, agent, PERM_REVIEW):
            raise DelegationConflictError("reviewer does not hold the required permission")
    revision = config.policy_revision + 1
    bindings = {"config_id": config.id, "configuration_version": config.version,
                "configuration_base_hash": base_hash, "agent_id": agent.id,
                "owner_principal": owner, "version": revision, "created_by_user_id": user_id}
    workflow_data = command.workflow.model_dump(mode="json")
    policy_data = policy.model_dump(mode="json")
    if len(_canonical((workflow_data, policy_data)).encode()) > 262144:
        raise DelegationConflictError("delegation draft exceeds the supported size")
    workflow = AgentWorkflowVersion(
        config_id=config.id, version=revision, created_by_user_id=user_id,
        configuration_base_hash=base_hash,
        content_hash=_hash({**bindings, "workflow": workflow_data}),
        definition=_canonical(workflow_data),
    )
    session.add(workflow)
    await session.flush()
    record = DelegationPolicyVersion(
        config_id=config.id, workflow_version_id=workflow.id, version=revision,
        created_by_user_id=user_id, owner_principal_key=owner, agent_id=agent.id,
        configuration_base_hash=base_hash,
        content_hash=_hash({**bindings, "workflow_hash": workflow.content_hash,
                            "policy": policy_data}),
        definition=_canonical(policy_data), operation_id=command.operation_id,
        operation_hash=request_hash,
    )
    session.add(record)
    config.policy_revision = revision
    config.policy_hash, config.workflow_hash = record.content_hash, workflow.content_hash
    config.content_hash = profiles.compute_content_hash(config)
    config.status = profiles.DRAFT
    if commit:
        await session.commit()
    else:
        await session.flush()
    return record


async def inspect(
    session: AsyncSession, *, config_id: str, user_id: str, version: int | None = None,
) -> dict[str, Any]:
    config, _profile, _agent, owner = await _access(session, config_id, user_id, write=False)
    requested = config.policy_revision if version is None else version
    record = (await session.execute(select(DelegationPolicyVersion).where(
        DelegationPolicyVersion.config_id == config_id,
        DelegationPolicyVersion.version == requested,
    ))).scalar_one_or_none()
    if record is None:
        raise DelegationAccessError("delegation draft not accessible")
    workflow = await session.get(AgentWorkflowVersion, record.workflow_version_id)
    if workflow is None:
        raise DelegationConflictError("delegation workflow is missing")
    bindings = {"config_id": config.id, "configuration_version": config.version,
                "configuration_base_hash": record.configuration_base_hash,
                "agent_id": record.agent_id, "owner_principal": record.owner_principal_key,
                "version": record.version, "created_by_user_id": record.created_by_user_id}
    policy_data, workflow_data = json.loads(record.definition), json.loads(workflow.definition)
    if (workflow.config_id != config.id or workflow.version != record.version
            or workflow.created_by_user_id != record.created_by_user_id
            or workflow.configuration_base_hash != record.configuration_base_hash
            or _hash({**bindings, "workflow": workflow_data}) != workflow.content_hash
            or _hash({**bindings, "workflow_hash": workflow.content_hash,
                      "policy": policy_data}) != record.content_hash):
        raise DelegationConflictError("delegation snapshot integrity check failed")
    selected = config.policy_revision == requested
    matches = (record.owner_principal_key == owner and record.agent_id == config.agent_id
               and record.configuration_base_hash == profiles.compute_base_content_hash(config)
               and (not selected or (record.content_hash == config.policy_hash
                                    and workflow.content_hash == config.workflow_hash)))
    pending = ["runtime_authority", "independent_requirement_coverage",
               "explicit_professional_publication", "reference_verification",
               "catalogue_verification"]
    if policy_data["review"]["primary_user_id"] is None:
        pending.append("reviewer_selection")
    if policy_data["retention_policy_reference"] is None:
        pending.append("retention_policy_selection")
    if not policy_data["confirmed_requirement_references"]:
        pending.append("requirement_provenance")
    enforced = False
    hold: str | None = None
    if selected and matches and config.status == profiles.PUBLISHED:
        from app.services import delegation_runtime

        try:
            await delegation_runtime.snapshot(session, config)
            enforced = True
        except delegation_runtime.DelegationDenied as exc:
            hold = str(exc)
        if enforced:
            pending = [
                item
                for item in pending
                if item
                not in {
                    "runtime_authority",
                    "independent_requirement_coverage",
                    "explicit_professional_publication",
                }
            ]
    return {
        "policy_id": record.id,
        "workflow_version_id": workflow.id,
        "config_id": config.id,
        "version": record.version,
        "selected": selected,
        "configuration_matches": matches,
        "policy_hash": record.content_hash,
        "workflow_hash": workflow.content_hash,
        "created_by_user_id": record.created_by_user_id,
        "owner_principal": record.owner_principal_key,
        "agent_id": record.agent_id,
        "status": "published" if enforced else "held" if hold else "draft",
        "runtime_enforced": enforced,
        "runtime_hold_reason": hold,
        "policy": policy_data,
        "workflow": workflow_data,
        "pending": pending,
        "unverified_rule_ids": [rule["id"] for rule in policy_data["rules"]],
    }
