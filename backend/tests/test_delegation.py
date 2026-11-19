"""Immutable owner proposals, scope boundaries and explicit non-activation.

All scopes, references and usage ceilings below are synthetic fixtures, not
reviewed legal categories, provider prices or professional approval evidence.
"""
import asyncio
import copy
import json
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db.session import get_session
from app.main import create_app
from app.models.identity import Membership, Organisation
from app.models.professional import (
    AgentConfiguration,
    AgentWorkflowVersion,
    DelegationPolicyVersion,
)
from app.services import delegation_service as delegation
from app.services import professional_service as profiles
from app.services.delegation_contract import SaveDelegationDraft
from tests.conftest import auth_headers, requires_pg
from tests.test_professional_service import _pro, _verify

pytestmark = requires_pg


def proposal(reviewer_id=None):
    now = datetime.now(UTC)
    limits = dict(messages=6, model_calls=4, tokens=10000, tool_calls=0, cost_usd_nanos=1000000)
    return {
        "expected_revision": 0, "operation_id": "fixture_save_1",
        "workflow": {
            "name": "Synthetic service-information workflow",
            "accepted_goals": ["Describe approved services"],
            "completion_criteria": ["An attributed service response or unresolved status"],
            "entry_step": "service", "steps": [
                {"id": "service", "rule_id": "service_rule", "next_steps": [], "completion": True},
            ],
        },
        "policy": {
            "default_mode": "prohibited", "effective_at": now.isoformat(),
            "review_at": (now + timedelta(days=10)).isoformat(),
            "expires_at": (now + timedelta(days=20)).isoformat(),
            "jurisdictions": ["j"], "topics": ["p"], "languages": ["en"],
            "response_categories": [], "playbooks": [], "source_collections": [],
            "rules": [{
                "id": "service_rule", "action": "send_service_information",
                "request_types": ["service_query"], "mode": "automatic", "allowed_tools": [],
                "recipient_scope": "current_authorised_participant", "recipient_agent_ids": [],
                "channels": ["agent_thread"], "required_fact_keys": [], "required_checks": [],
                "data_classes": ["approved_catalogue"], "client_authority_required": False,
                "permitted_fact_keys": [], "excluded_fact_keys": [],
            }],
            "reuse_scope": "current_matter_only", "retention_policy_reference": None,
            "review": {"primary_user_id": reviewer_id, "backup_user_id": None,
                       "permission": "review", "deadline_seconds": 3600,
                       "timeout_action": "stop_and_report_unresolved"},
            "limits": {"max_active_tasks": 2, "per_task": limits, "aggregate": dict(limits),
                       "aggregate_window": "utc_day", "lifetime_seconds": 86400,
                       "max_hop_depth": 0, "max_retries": 1, "followup_delays_seconds": [],
                       "quiet_hours": None,
                       "stop_conditions": ["owner_cancelled", "mandate_revoked",
                                           "permission_expired", "budget_exhausted"]},
            "source_conversation_references": [], "confirmed_requirement_references": [],
        },
    }


async def _draft(session):
    user, agent = await _pro(session)
    profile = await profiles.create_profile(session, owner_user_id=user.id, agent_id=agent.id,
        display_name="Fixture professional", jurisdictions=["j"], practice_areas=["p"],
        languages=["en"])
    config = await profiles.draft_configuration(session, profile_id=profile.id,
        owner_user_id=user.id, agent_id=agent.id, draft=profiles.ConfigDraft(
            display_name="Fixture professional", allowed_jurisdictions=["j"], practice_areas=["p"],
            approved_services="Service catalogue", action_modes='{"service_query":"automatic"}'))
    return user, agent, profile, config


@pytest.mark.parametrize("case", [
    "missing_cost", "boolean_cost", "private_without_consent", "required_excluded_fact",
    "overlapping_rules", "missing_step", "unreachable_step", "loop_without_exit",
    "missing_stop", "followup_after_expiry", "aggregate_below_task", "invalid_timezone",
    "naive_effective_time", "owner_injected",
])
def test_contradictory_or_unbounded_proposals_are_not_saved(case):
    body = proposal()
    policy, workflow = body["policy"], body["workflow"]
    rule, limits = policy["rules"][0], policy["limits"]
    if case == "missing_cost":
        del limits["per_task"]["cost_usd_nanos"]
    elif case == "boolean_cost":
        limits["per_task"]["cost_usd_nanos"] = True
    elif case == "private_without_consent":
        rule["data_classes"] = ["client_fact"]
    elif case == "required_excluded_fact":
        rule["required_fact_keys"] = ["party"]
        rule["excluded_fact_keys"] = ["party"]
    elif case == "overlapping_rules":
        another = copy.deepcopy(rule)
        another["id"] = "overlapping"
        policy["rules"].append(another)
    elif case == "missing_step":
        workflow["entry_step"] = "absent"
    elif case == "unreachable_step":
        workflow["steps"].append({"id": "lost", "rule_id": "service_rule",
                                  "next_steps": [], "completion": True})
    elif case == "loop_without_exit":
        workflow["steps"][0].update(completion=False, next_steps=["service"])
    elif case == "missing_stop":
        limits["stop_conditions"].remove("mandate_revoked")
    elif case == "followup_after_expiry":
        limits["followup_delays_seconds"] = [86400]
    elif case == "aggregate_below_task":
        limits["aggregate"]["messages"] = 1
    elif case == "invalid_timezone":
        limits["quiet_hours"] = {
            "timezone": "unrecognised/fixture", "start": "22:00", "end": "08:00",
        }
    elif case == "naive_effective_time":
        policy["effective_at"] = "2026-11-05T10:00:00"
    elif case == "owner_injected":
        policy["owner_principal_id"] = "someone_else"
    with pytest.raises(ValidationError):
        SaveDelegationDraft.model_validate(body)


async def test_snapshots_bind_the_owner_and_config_without_activating_a_policy(session):
    user, agent, _, config = await _draft(session)
    old_hash = config.content_hash
    command = SaveDelegationDraft.model_validate(proposal(user.id))
    first = await delegation.save(session, config_id=config.id, user_id=user.id, command=command)
    retry = await delegation.save(session, config_id=config.id, user_id=user.id, command=command)
    assert retry.id == first.id
    view = await delegation.inspect(session, config_id=config.id, user_id=user.id)
    assert view["owner_principal"] == f"user:{user.id}" and view["agent_id"] == agent.id
    assert view["status"] == "draft" and view["runtime_enforced"] is False
    assert view["configuration_matches"] and view["selected"]
    await session.refresh(config)
    assert config.policy_revision == 1 and config.content_hash != old_hash
    assert config.status == "draft"
    assert config.action_modes == '{"service_query":"automatic"}'
    assert await session.scalar(select(func.count()).select_from(DelegationPolicyVersion)) == 1


async def test_revisions_preserve_history_and_invalidate_prior_configuration_coverage(session):
    user, _, _, config = await _draft(session)
    await profiles.simulate_configuration(session, config_id=config.id, owner_user_id=user.id)
    body = proposal(user.id)
    first = await delegation.save(session, config_id=config.id, user_id=user.id,
                                  command=SaveDelegationDraft.model_validate(body))
    old_definition = first.definition
    assert await profiles.matching_coverage(session, config) is None
    second = copy.deepcopy(body)
    second.update(expected_revision=1, operation_id="fixture_save_2")
    second["policy"]["rules"][0]["mode"] = "human_required"
    await delegation.save(session, config_id=config.id, user_id=user.id,
                          command=SaveDelegationDraft.model_validate(second))
    historical = await delegation.inspect(session, config_id=config.id, user_id=user.id, version=1)
    current = await delegation.inspect(session, config_id=config.id, user_id=user.id)
    assert not historical["selected"] and current["selected"]
    assert historical["policy"]["rules"][0]["mode"] == "automatic"
    assert current["policy"]["rules"][0]["mode"] == "human_required"
    await session.refresh(first)
    assert first.definition == old_definition


async def test_current_scope_and_reviewer_authority_cannot_be_widened(session):
    user, _, _, config = await _draft(session)
    user_id, config_id = user.id, config.id
    for body in (proposal("unrelated_user"), proposal(user_id)):
        if body["policy"]["review"]["primary_user_id"] == user_id:
            body["policy"]["jurisdictions"] = ["unapproved_scope"]
        with pytest.raises(delegation.DelegationConflictError):
            await delegation.save(session, config_id=config_id, user_id=user_id,
                                  command=SaveDelegationDraft.model_validate(body))
        await session.rollback()
    assert await session.scalar(select(func.count()).select_from(DelegationPolicyVersion)) == 0


async def test_changed_operation_and_stale_revision_do_not_append_versions(session):
    user, _, _, config = await _draft(session)
    user_id, config_id = user.id, config.id
    body = proposal(user.id)
    await delegation.save(session, config_id=config.id, user_id=user.id,
                          command=SaveDelegationDraft.model_validate(body))
    changed = copy.deepcopy(body)
    changed["policy"]["rules"][0]["mode"] = "prohibited"
    with pytest.raises(delegation.DelegationConflictError, match="operation"):
        await delegation.save(session, config_id=config_id, user_id=user_id,
                              command=SaveDelegationDraft.model_validate(changed))
    await session.rollback()
    changed["operation_id"] = "new_operation"
    with pytest.raises(delegation.DelegationConflictError, match="revision"):
        await delegation.save(session, config_id=config_id, user_id=user_id,
                              command=SaveDelegationDraft.model_validate(changed))
    assert await session.scalar(select(func.count()).select_from(DelegationPolicyVersion)) == 1


async def test_concurrent_editors_cannot_select_two_versions_from_the_same_revision(session):
    user, _, _, config = await _draft(session)
    user_id, config_id = user.id, config.id
    body = proposal(user_id)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def save(operation):
        command = SaveDelegationDraft.model_validate({**body, "operation_id": operation})
        async with maker() as other:
            try:
                return await delegation.save(other, config_id=config_id,
                                             user_id=user_id, command=command)
            except delegation.DelegationConflictError as exc:
                return exc

    results = await asyncio.wait_for(asyncio.gather(save("one"), save("two")), timeout=10)
    assert sum(isinstance(result, DelegationPolicyVersion) for result in results) == 1
    assert sum(isinstance(result, delegation.DelegationConflictError) for result in results) == 1


async def test_proposals_cannot_publish_through_the_earlier_gate_simulation(session):
    user, _, profile, config = await _draft(session)
    await _verify(session, profile.id)
    await delegation.save(session, config_id=config.id, user_id=user.id,
                          command=SaveDelegationDraft.model_validate(proposal(user.id)))
    await profiles.simulate_configuration(session, config_id=config.id, owner_user_id=user.id)
    with pytest.raises(profiles.PublicationError, match="governed builder"):
        await profiles.publish_configuration(session, config_id=config.id, owner_user_id=user.id)


async def test_publication_racing_a_new_policy_cannot_activate_the_proposal(session):
    from tests.conftest import governed_publish_service

    user, _, profile, _ = await _draft(session)
    await _verify(session, profile.id)
    view, config = await governed_publish_service(
        session, profile_id=profile.id, user_id=user.id, publish=False,
    )
    config_id, user_id, tested_hash = config.id, user.id, view["values_hash"]
    command = SaveDelegationDraft.model_validate(proposal(user_id))
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def save():
        async with maker() as other:
            try:
                await delegation.save(other, config_id=config_id, user_id=user_id, command=command)
                return "saved"
            except delegation.DelegationConflictError:
                return "blocked"

    async def publish():
        async with maker() as other:
            try:
                await profiles.publish_configuration(
                    other, config_id=config_id, owner_user_id=user_id,
                    expected_hash=tested_hash,
                )
                return "published"
            except profiles.PublicationError:
                return "blocked"

    saved, published = await asyncio.wait_for(asyncio.gather(save(), publish()), timeout=10)
    current = await session.get(AgentConfiguration, config_id, populate_existing=True)
    if current.status == "published":
        assert (saved, published) == ("blocked", "published")
        assert current.policy_revision == 0 and not current.policy_hash
    else:
        assert (saved, published) == ("saved", "blocked")
        assert current.status == "draft" and current.policy_revision == 1


async def test_concurrent_configuration_version_allocation_is_serialised(session):
    user, agent, profile, _ = await _draft(session)
    user_id, agent_id, profile_id = user.id, agent.id, profile.id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def draft(name):
        async with maker() as other:
            row = await profiles.draft_configuration(other, profile_id=profile_id,
                owner_user_id=user_id, agent_id=agent_id, draft=profiles.ConfigDraft(
                    display_name=name, allowed_jurisdictions=["j"], practice_areas=["p"],
                    approved_services="Services"))
            return row.version

    versions = await asyncio.wait_for(asyncio.gather(draft("First"), draft("Second")), timeout=10)
    assert sorted(versions) == [2, 3]


async def test_published_configs_cannot_receive_a_new_delegation_draft(session):
    from tests.conftest import governed_publish_service

    user, _, profile, _ = await _draft(session)
    await _verify(session, profile.id)
    _, config = await governed_publish_service(
        session, profile_id=profile.id, user_id=user.id, publish=True,
    )
    with pytest.raises(delegation.DelegationConflictError, match="new configuration"):
        await delegation.save(session, config_id=config.id, user_id=user.id,
                              command=SaveDelegationDraft.model_validate(proposal(user.id)))


async def test_configuration_edits_mark_saved_bindings_stale_and_tampering_is_rejected(session):
    user, _, _, config = await _draft(session)
    policy = await delegation.save(session, config_id=config.id, user_id=user.id,
        command=SaveDelegationDraft.model_validate(proposal(user.id)))
    config.approved_services = "An edited catalogue"
    await session.commit()
    assert not (await delegation.inspect(session, config_id=config.id,
                                        user_id=user.id))["configuration_matches"]
    policy.definition = json.dumps({"a": "tampered policy"})
    await session.commit()
    with pytest.raises(delegation.DelegationConflictError, match="integrity"):
        await delegation.inspect(session, config_id=config.id, user_id=user.id)


async def test_firm_edit_permission_is_explicit_and_revocation_takes_effect(session):
    owner, _ = await _pro(session)
    organisation = Organisation(name="Fixture firm", org_type="firm")
    session.add(organisation)
    await session.flush()
    member = Membership(user_id=owner.id, organisation_id=organisation.id,
                        role="editor", permissions="publish,edit,review", status="active")
    session.add(member)
    await session.commit()
    profile = await profiles.create_profile(session, owner_user_id=owner.id,
        organisation_id=organisation.id, display_name="Fixture firm", jurisdictions=["j"],
        practice_areas=["p"], languages=["en"])
    config = await profiles.draft_configuration(session, profile_id=profile.id,
        owner_user_id=owner.id, agent_id=profile.agent_id, draft=profiles.ConfigDraft(
            display_name="Firm", allowed_jurisdictions=["j"], practice_areas=["p"],
            approved_services="Services"))
    await delegation.save(session, config_id=config.id, user_id=owner.id,
        command=SaveDelegationDraft.model_validate(proposal(owner.id)))
    owner_id, config_id, member_id = owner.id, config.id, member.id
    member.permissions = "review"
    await session.commit()
    with pytest.raises(delegation.DelegationAccessError):
        await delegation.inspect(session, config_id=config_id, user_id=owner_id)
    await session.rollback()
    member = await session.get(Membership, member_id)
    member.permissions = "publish"
    await session.commit()
    assert (await delegation.inspect(session, config_id=config_id,
                                      user_id=owner_id))["runtime_enforced"] is False
    with pytest.raises(delegation.DelegationAccessError):
        await delegation.save(session, config_id=config_id, user_id=owner_id,
            command=SaveDelegationDraft.model_validate(proposal(owner_id)))


async def test_api_uses_authenticated_ownership_and_accepts_timezone_aware_json(session):
    user, _, _, config = await _draft(session)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def sessions():
        async with maker() as other:
            yield other

    app = create_app()
    app.dependency_overrides[get_session] = sessions
    path = f"/v1/agents/configs/{config.id}/delegation"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
        assert (await api.get(path)).status_code == 401
        assert (await api.get(path, headers=auth_headers("unrelated"))).status_code == 404
        response = await api.post(path, headers=auth_headers(user.auth_subject),
                                  json=proposal(user.id))
        assert response.status_code == 201, response.text
        assert response.json()["runtime_enforced"] is False
        reloaded = await api.get(path, headers=auth_headers(user.auth_subject))
        assert reloaded.json()["policy_hash"] == response.json()["policy_hash"]
    assert await session.scalar(select(func.count()).select_from(AgentWorkflowVersion)) == 1
    stored = await session.get(AgentConfiguration, config.id, populate_existing=True)
    assert stored.status == "draft"
