# ruff: noqa: F811 - pytest injects the imported shared fixtures by name.
"""Tests for builder restrict/pause/rollback controls (group 6) and
legacy/compatibility publication closure (task 9.2).
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.models.builder import AgentBuilderDraft
from app.models.identity import User
from app.models.professional import (
    AgentConfiguration,
    LawyerProfile,
    Verification,
)
from app.services import agent_builder as builder
from app.services import professional_service as svc
from tests.conftest import (
    auth_headers as auth,
)
from tests.conftest import (
    governed_publish_http,
    governed_publish_service,
    requires_pg,
)
from tests.test_api_professional import OPERATOR_SUB, client  # noqa: F401

pytestmark = requires_pg


async def _setup_verified_profile(
    client,
    *,
    firm: bool = False,
    jurisdictions: list[str] | None = None,
    practice_areas: list[str] | None = None,
    assign_reviewer: bool = True,
):
    sub = "owner_" + uuid.uuid4().hex
    headers = auth(sub)
    org_id = None
    if firm:
        org_resp = await client.post(
            "/v1/professional/firms", headers=headers, json={"name": "Controls Firm"}
        )
        assert org_resp.status_code == 201, org_resp.text
        org_id = org_resp.json()["id"]
        # The creator starts as an administrator and reviewer; without a
        # reviewer the founder hands review away so publication must refuse.
        firms_view = (await client.get("/v1/professional/firms", headers=headers)).json()
        founder_id = firms_view["user_id"]
        grant = await client.put(
            f"/v1/professional/firms/{org_id}/members/{founder_id}",
            headers=headers,
            json={
                "permissions": ["edit", "publish", "manage_team"]
                + (["review"] if assign_reviewer else []),
                "active": True,
                "expected_revision": 1,
            },
        )
        assert grant.status_code == 200, grant.text

    prof_resp = await client.post(
        "/v1/profiles",
        headers=headers,
        json={
            "display_name": "Controls Practice",
            "jurisdictions": jurisdictions or ["Lagos", "Abuja"],
            "practice_areas": practice_areas or ["contract", "employment"],
            "languages": ["en"],
            "organisation_id": org_id,
        },
    )
    assert prof_resp.status_code == 201, prof_resp.text
    profile = prof_resp.json()

    ev = (
        await client.post(
            f"/v1/profiles/{profile['id']}/verification",
            headers=headers,
            json={"check_type": "bar", "evidence_reference": "bar-cert-1"},
        )
    ).json()
    dec = await client.post(
        f"/v1/verifications/{ev['id']}/decide",
        headers=auth(OPERATOR_SUB),
        json={"approve": True, "expires_at": "2099-01-01"},
    )
    assert dec.status_code == 200, dec.text
    return headers, profile


async def _act(client, headers, profile_id: str, revision: int, action: str, **extra):
    return await client.post(
        f"/v1/professional/profiles/{profile_id}/builder",
        headers=headers,
        json={
            "action": action,
            "expected_revision": revision,
            "operation_id": uuid.uuid4().hex,
            **extra,
        },
    )


# ---------------------------------------------------------------------------
# Task 9.2: Legacy & Compatibility Publication Closure
# ---------------------------------------------------------------------------


async def test_legacy_versions_and_simulate_routes_are_closed(client, session):
    headers, profile = await _setup_verified_profile(client)

    v_resp = await client.post(
        f"/v1/agents/{profile['id']}/versions",
        headers=headers,
        json={
            "display_name": "Controls Practice",
            "allowed_jurisdictions": ["Lagos"],
            "practice_areas": ["contract"],
            "approved_services": "Contract review",
            "action_modes": '{"service_query": "automatic"}',
        },
    )
    assert v_resp.status_code == 410
    assert v_resp.json()["code"] == "compatibility_route_unavailable"

    # No raw configuration row was created by the closed route.
    configs = (
        await session.execute(
            select(AgentConfiguration).where(AgentConfiguration.profile_id == profile["id"])
        )
    ).scalars().all()
    assert configs == []

    # Legacy simulate route is also closed and creates no coverage row.
    s_resp = await client.post("/v1/agents/configs/nonexistent/simulate", headers=headers)
    assert s_resp.status_code == 410
    assert s_resp.json()["code"] == "compatibility_route_unavailable"


async def test_unlinked_legacy_config_cannot_publish_even_with_generic_coverage(client, session):
    """Regression test: a configuration created outside the builder (builder_draft_id=None)
    cannot publish through either the service or /publish even with verification & coverage."""
    headers, profile = await _setup_verified_profile(client)
    profile_row = await session.get(LawyerProfile, profile["id"])
    assert profile_row is not None

    raw_config = await svc.draft_configuration(
        session,
        profile_id=profile["id"],
        owner_user_id=profile_row.owner_user_id,
        agent_id=profile_row.agent_id,
        draft=svc.ConfigDraft(
            display_name="Controls Practice",
            allowed_jurisdictions=["Lagos"],
            practice_areas=["contract"],
            approved_services="Contract review",
            action_modes='{"service_query": "automatic"}',
        ),
    )
    await svc.simulate_configuration(
        session, config_id=raw_config.id, owner_user_id=profile_row.owner_user_id
    )

    # HTTP /publish refuses it with 409 publication_blocked.
    pub = await client.post(
        f"/v1/agents/configs/{raw_config.id}/publish",
        headers=headers,
        json={"expected_hash": "a" * 64},
    )
    assert pub.status_code == 409
    assert pub.json()["code"] == "publication_blocked"

    # Service-level publish_configuration also refuses it.
    with pytest.raises(svc.PublicationError) as exc_info:
        await svc.publish_configuration(
            session,
            config_id=raw_config.id,
            owner_user_id=profile_row.owner_user_id,
            expected_hash="a" * 64,
        )
    assert exc_info.value.code == "publication_blocked"
    assert await svc.published_configuration(session, profile["id"]) is None


@pytest.mark.scenario("A02")
async def test_publish_route_requires_exact_tested_hash_and_firm_reviewer(client):
    """Compatibility /publish route enforces exact tested-hash approval and firm reviewer."""
    headers, profile = await _setup_verified_profile(client, firm=True, assign_reviewer=False)
    tested = await governed_publish_http(
        client,
        headers=headers,
        profile_id=profile["id"],
        service_mode="automatic",
        review_mode="human_required",
        publish=False,
    )
    config_id = tested["config"]["id"]
    tested_hash = tested["values_hash"]

    # Missing expected_hash -> blocked.
    missing_hash = await client.post(f"/v1/agents/configs/{config_id}/publish", headers=headers)
    assert missing_hash.status_code == 409
    assert missing_hash.json()["code"] == "publication_blocked"

    # Wrong expected_hash -> blocked.
    wrong_hash = await client.post(
        f"/v1/agents/configs/{config_id}/publish",
        headers=headers,
        json={"expected_hash": "0" * 64},
    )
    assert wrong_hash.status_code == 409
    assert wrong_hash.json()["code"] == "publication_blocked"

    # Exact tested_hash, but firm has no assigned reviewer -> blocked.
    no_reviewer = await client.post(
        f"/v1/agents/configs/{config_id}/publish",
        headers=headers,
        json={"expected_hash": tested_hash},
    )
    assert no_reviewer.status_code == 409
    assert no_reviewer.json()["code"] == "publication_blocked"
    assert "reviewer" in no_reviewer.json()["message"]

    # Assign a reviewer -> now /publish succeeds with exact tested_hash.
    firms_view = (await client.get("/v1/professional/firms", headers=headers)).json()
    founder_id = firms_view["user_id"]
    grant = await client.put(
        f"/v1/professional/firms/{profile['organisation_id']}/members/{founder_id}",
        headers=headers,
        json={
            "permissions": ["edit", "publish", "manage_team", "review"],
            "active": True,
            "expected_revision": 2,
        },
    )
    assert grant.status_code == 200

    ok = await client.post(
        f"/v1/agents/configs/{config_id}/publish",
        headers=headers,
        json={"expected_hash": tested_hash},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "published"


async def test_policy_free_substantive_capability_and_category_are_blocked(client, session):
    """Property 16: a policy-free config cannot publish automatic substantive capabilities
    or select a substantive advisory category."""
    headers, profile = await _setup_verified_profile(client)
    profile_row = await session.get(LawyerProfile, profile["id"])
    assert profile_row is not None

    # 1. Policy-free config with research_request = automatic -> blocked.
    view, config = await governed_publish_service(
        session,
        profile_id=profile["id"],
        user_id=profile_row.owner_user_id,
        service_mode="automatic",
        review_mode="human_required",
        mode_overrides={"service_query": "automatic", "research_request": "automatic"},
        publish=False,
    )
    pub = await client.post(
        f"/v1/agents/configs/{config.id}/publish",
        headers=headers,
        json={"expected_hash": view["values_hash"]},
    )
    assert pub.status_code == 409
    assert pub.json()["code"] == "publication_blocked"
    assert "policy" in pub.json()["message"].lower()

    # 2. Policy-free config whose draft selects response_categories -> blocked.
    draft = await session.get(AgentBuilderDraft, view["id"])
    assert draft is not None
    adv = json.loads(draft.advanced or "{}")
    adv["policy"] = {"response_categories": ["employment_termination"]}
    draft.advanced = builder.canonical(adv)
    await session.commit()

    pub_cat = await client.post(
        f"/v1/agents/configs/{config.id}/publish",
        headers=headers,
        json={"expected_hash": view["values_hash"]},
    )
    assert pub_cat.status_code == 409
    assert pub_cat.json()["code"] == "publication_blocked"


async def test_publication_error_codes_are_typed_not_substring_matched(client, monkeypatch):
    """Requirement 17.5: HTTP error code comes from PublicationError.code, never
    message text substrings."""
    headers, profile = await _setup_verified_profile(client)
    tested = await governed_publish_http(
        client, headers=headers, profile_id=profile["id"], publish=False
    )
    config_id = tested["config"]["id"]

    async def _raise_typed_coverage(*args, **kwargs):
        raise svc.PublicationError("reworded message without the c-word", code="coverage_required")

    monkeypatch.setattr(svc, "publish_configuration", _raise_typed_coverage)
    r1 = await client.post(f"/v1/agents/configs/{config_id}/publish", headers=headers)
    assert r1.status_code == 409
    assert r1.json()["code"] == "coverage_required"

    async def _raise_typed_blocked(*args, **kwargs):
        raise svc.PublicationError(
            "unrelated failure mentioning coverage in text", code="publication_blocked"
        )

    monkeypatch.setattr(svc, "publish_configuration", _raise_typed_blocked)
    r2 = await client.post(f"/v1/agents/configs/{config_id}/publish", headers=headers)
    assert r2.status_code == 409
    assert r2.json()["code"] == "publication_blocked"


# ---------------------------------------------------------------------------
# Group 6: Restrict, Pause/Resume, Rollback, Diff from Live, Policy Expiry Warning
# ---------------------------------------------------------------------------


@pytest.mark.scenario("A06")
async def test_restrict_narrows_live_agent_and_refuses_widening(client, session):
    """Task 6.1: restrict immediately publishes a narrower version and revokes the old one,
    while refusing any attempt to widen authority."""
    headers, profile = await _setup_verified_profile(
        client, jurisdictions=["Lagos", "Abuja"], practice_areas=["contract", "employment"]
    )
    live_view = await governed_publish_http(
        client,
        headers=headers,
        profile_id=profile["id"],
        service_mode="automatic",
        review_mode="human_required",
        escalation="court",
        publish=True,
    )
    v1_id = live_view["config"]["id"]
    assert live_view["state"] == "published"

    # Attempt to WIDEN review_request from human_required to automatic -> REFUSED.
    widen = await _act(
        client,
        headers,
        profile["id"],
        live_view["revision"],
        "restrict",
        restrictions={"action_modes": {"review_request": "automatic"}},
    )
    assert widen.status_code == 409
    assert "widen" in widen.json()["message"].lower()

    # No-op restriction -> REFUSED.
    noop = await _act(
        client,
        headers,
        profile["id"],
        live_view["revision"],
        "restrict",
        restrictions={"action_modes": {"service_query": "automatic"}},
    )
    assert noop.status_code == 409

    # Valid narrowing: pause_all_automatic + remove Abuja + add keyword "urgent".
    narrowed_resp = await _act(
        client,
        headers,
        profile["id"],
        live_view["revision"],
        "restrict",
        restrictions={
            "pause_all_automatic": True,
            "remove_jurisdictions": ["Abuja"],
            "add_escalation_keywords": ["urgent"],
        },
    )
    assert narrowed_resp.status_code == 200, narrowed_resp.text
    narrowed = narrowed_resp.json()
    assert narrowed["state"] == "published"
    assert narrowed["config"]["id"] != v1_id
    assert narrowed["config"]["version"] == live_view["config"]["version"] + 1

    # Previous live version is immediately REVOKED; new version is PUBLISHED.
    v1 = await session.get(AgentConfiguration, v1_id, populate_existing=True)
    v2 = await session.get(AgentConfiguration, narrowed["config"]["id"], populate_existing=True)
    assert v1 is not None and v1.status == svc.REVOKED
    assert v2 is not None and v2.status == svc.PUBLISHED
    assert v2.allowed_jurisdictions == "Lagos"
    v2_modes = json.loads(v2.action_modes)
    assert v2_modes["service_query"] == "human_required"
    assert v2_modes["capability_query"] == "human_required"
    assert any(t["value"] == "urgent" for t in json.loads(v2.escalation_triggers))

    # Runtime lookup immediately sees the narrowed version.
    live_now = await svc.published_configuration(session, profile["id"])
    assert live_now is not None and live_now.id == v2.id


async def test_pause_and_resume_with_precondition_recheck(client, session):
    """Pause removes the agent from live service without mutating content; resume
    re-checks all live preconditions (e.g. verification)."""
    headers, profile = await _setup_verified_profile(client)
    live_view = await governed_publish_http(
        client, headers=headers, profile_id=profile["id"], publish=True
    )
    config_id = live_view["config"]["id"]
    original_hash = live_view["config"]["hash"]

    # Pause.
    paused_resp = await _act(client, headers, profile["id"], live_view["revision"], "pause")
    assert paused_resp.status_code == 200, paused_resp.text
    paused = paused_resp.json()
    assert paused["state"] == "paused"

    cfg = await session.get(AgentConfiguration, config_id, populate_existing=True)
    prof_row = await session.get(LawyerProfile, profile["id"], populate_existing=True)
    assert cfg is not None and cfg.status == svc.PAUSED
    assert cfg.content_hash == original_hash
    assert prof_row is not None and prof_row.publication_state == svc.PAUSED
    assert await svc.published_configuration(session, profile["id"]) is None
    assert await svc.is_listed(session, prof_row) is False

    # Resume succeeds while verification is current.
    resumed_resp = await _act(client, headers, profile["id"], paused["revision"], "resume")
    assert resumed_resp.status_code == 200, resumed_resp.text
    resumed = resumed_resp.json()
    assert resumed["state"] == "published"
    assert await svc.published_configuration(session, profile["id"]) is not None

    # Pause again, expire verification, then resume MUST fail closed.
    paused2 = (
        await _act(client, headers, profile["id"], resumed["revision"], "pause")
    ).json()
    verifications = (
        await session.execute(
            select(Verification).where(Verification.profile_id == profile["id"])
        )
    ).scalars().all()
    for v in verifications:
        v.expires_at = "2020-01-01"
    await session.commit()

    blocked_resume = await _act(client, headers, profile["id"], paused2["revision"], "resume")
    assert blocked_resume.status_code == 409
    assert "not verified" in blocked_resume.json()["message"]
    assert await svc.published_configuration(session, profile["id"]) is None


async def test_firm_permissions_for_restrict_and_pause(client, session):
    """Configure-only member cannot restrict/pause/resume; publisher-only member can."""
    headers, profile = await _setup_verified_profile(client, firm=True)
    org_id = profile["organisation_id"]
    editor = User(auth_subject="editor_only_" + uuid.uuid4().hex, display_name="Editor")
    publisher = User(auth_subject="pub_only_" + uuid.uuid4().hex, display_name="Publisher")
    session.add_all([editor, publisher])
    await session.commit()

    await client.put(
        f"/v1/professional/firms/{org_id}/members/{editor.id}",
        headers=headers,
        json={"permissions": ["edit"], "active": True, "expected_revision": 0},
    )
    await client.put(
        f"/v1/professional/firms/{org_id}/members/{publisher.id}",
        headers=headers,
        json={"permissions": ["publish"], "active": True, "expected_revision": 0},
    )

    live_view = await governed_publish_http(
        client,
        headers=headers,
        profile_id=profile["id"],
        service_mode="automatic",
        publish=True,
    )

    # Editor-only gets 404 on restrict and pause.
    assert (
        await _act(
            client,
            auth(editor.auth_subject),
            profile["id"],
            live_view["revision"],
            "restrict",
            restrictions={"pause_all_automatic": True},
        )
    ).status_code == 404
    assert (
        await _act(
            client,
            auth(editor.auth_subject),
            profile["id"],
            live_view["revision"],
            "pause",
        )
    ).status_code == 404

    # Publisher-only CAN restrict, pause, and resume.
    restricted = await _act(
        client,
        auth(publisher.auth_subject),
        profile["id"],
        live_view["revision"],
        "restrict",
        restrictions={"pause_all_automatic": True},
    )
    assert restricted.status_code == 200, restricted.text
    paused = await _act(
        client,
        auth(publisher.auth_subject),
        profile["id"],
        restricted.json()["revision"],
        "pause",
    )
    assert paused.status_code == 200, paused.text
    resumed = await _act(
        client,
        auth(publisher.auth_subject),
        profile["id"],
        paused.json()["revision"],
        "resume",
    )
    assert resumed.status_code == 200, resumed.text


@pytest.mark.scenario("A14")
async def test_rollback_creates_new_version_through_full_gates_and_refuses_reviving_grants(
    client, session
):
    """Task 6.2: rollback opens a new draft from an older version's values, requires
    simulate + publish (creating a new version number), never republishes the old row,
    and refuses suspended or out-of-scope versions."""
    headers, profile = await _setup_verified_profile(client)
    v1_view = await governed_publish_http(
        client,
        headers=headers,
        profile_id=profile["id"],
        services="Version one services",
        service_mode="automatic",
        review_mode="human_required",
        publish=True,
    )
    v1_id = v1_view["config"]["id"]

    # Publish v2 with different services.
    v2_view = await governed_publish_http(
        client,
        headers=headers,
        profile_id=profile["id"],
        services="Version two services",
        service_mode="human_required",
        review_mode="prohibited",
        publish=True,
    )
    v2_id = v2_view["config"]["id"]
    assert v2_view["config"]["version"] == 2

    # Rolling back to the currently live version is refused.
    bad_live = await _act(
        client,
        headers,
        profile["id"],
        v2_view["revision"],
        "rollback",
        target_config_id=v2_id,
    )
    assert bad_live.status_code == 409

    # Rolling back to v1 opens a new draft with v1's values while v2 stays live.
    rb_resp = await _act(
        client,
        headers,
        profile["id"],
        v2_view["revision"],
        "rollback",
        target_config_id=v1_id,
    )
    assert rb_resp.status_code == 200, rb_resp.text
    rb_view = rb_resp.json()
    assert rb_view["state"] == "draft"
    assert rb_view["values"]["services"] == "Version one services"
    assert rb_view["values"]["service_mode"] == "automatic"
    assert rb_view["config"] is None

    # v1 is still REVOKED and v2 is still PUBLISHED until simulate + publish.
    v1_cur = await session.get(AgentConfiguration, v1_id, populate_existing=True)
    v2_cur = await session.get(AgentConfiguration, v2_id, populate_existing=True)
    assert v1_cur is not None and v1_cur.status == svc.REVOKED
    assert v2_cur is not None and v2_cur.status == svc.PUBLISHED

    # diff_from_live shows the changes between the rollback draft and live v2!
    diff = rb_view["diff_from_live"]
    assert diff is not None
    assert diff["live_config_id"] == v2_id
    assert diff["has_changes"] is True
    assert diff["widens_authority"] is True
    assert any(f["field"] == "approved_services" for f in diff["fields"])
    assert any(
        m["request_type"] == "service_query" and m["direction"] == "widened"
        for m in diff["action_modes"]
    )

    # Simulate + publish produces a BRAND-NEW v3!
    sim = (await _act(client, headers, profile["id"], rb_view["revision"], "simulate")).json()
    assert sim["state"] == "ready_for_approval"
    assert sim["config"]["version"] == 3
    pub = (
        await _act(
            client,
            headers,
            profile["id"],
            sim["revision"],
            "publish",
            expected_hash=sim["values_hash"],
        )
    ).json()
    assert pub["state"] == "published"
    assert pub["config"]["version"] == 3
    v1_after = await session.get(AgentConfiguration, v1_id, populate_existing=True)
    v2_after = await session.get(AgentConfiguration, v2_id, populate_existing=True)
    assert v1_after is not None and v1_after.status == svc.REVOKED
    assert v2_after is not None and v2_after.status == svc.REVOKED

    # A suspended configuration cannot be rolled back to.
    v1_row = await session.get(AgentConfiguration, v1_id, populate_existing=True)
    v1_row.status = svc.SUSPENDED
    await session.commit()
    refused_suspended = await _act(
        client,
        headers,
        profile["id"],
        pub["revision"],
        "rollback",
        target_config_id=v1_id,
    )
    assert refused_suspended.status_code == 409
    assert "suspended" in refused_suspended.json()["message"].lower()


async def test_policy_expiry_warning_in_builder_view(client, session):
    """Task 6.4: builder view warns when a policy is expiring soon or expired without
    extending its lifetime."""
    headers, profile = await _setup_verified_profile(client)
    url = f"/v1/professional/profiles/{profile['id']}/builder"
    initial = (await client.get(url, headers=headers)).json()
    assert initial["policy_expiry_warning"] is None

    draft = await session.get(AgentBuilderDraft, initial["id"])
    assert draft is not None
    now = datetime.now(UTC)

    # Far future (> 14 days): no warning.
    draft.advanced = builder.canonical(
        {
            "policy": {
                "effective_at": (now - timedelta(days=1)).isoformat(),
                "review_at": (now + timedelta(days=60)).isoformat(),
                "expires_at": (now + timedelta(days=90)).isoformat(),
            }
        }
    )
    await session.commit()
    far_view = (await client.get(url, headers=headers)).json()
    assert far_view["policy_expiry_warning"] is None

    # Within 14 days: expiring_soon warning.
    draft.advanced = builder.canonical(
        {
            "policy": {
                "effective_at": (now - timedelta(days=1)).isoformat(),
                "review_at": (now + timedelta(days=5)).isoformat(),
                "expires_at": (now + timedelta(days=30)).isoformat(),
            }
        }
    )
    await session.commit()
    soon_view = (await client.get(url, headers=headers)).json()
    warn = soon_view["policy_expiry_warning"]
    assert warn is not None
    assert warn["status"] == "expiring_soon"
    assert 4 <= warn["days_remaining"] <= 6

    # Past review_at: expired warning.
    draft.advanced = builder.canonical(
        {
            "policy": {
                "effective_at": (now - timedelta(days=10)).isoformat(),
                "review_at": (now - timedelta(hours=1)).isoformat(),
                "expires_at": (now + timedelta(days=5)).isoformat(),
            }
        }
    )
    await session.commit()
    expired_view = (await client.get(url, headers=headers)).json()
    assert expired_view["policy_expiry_warning"]["status"] == "expired"
    assert expired_view["policy_expiry_warning"]["seconds_remaining"] == 0
