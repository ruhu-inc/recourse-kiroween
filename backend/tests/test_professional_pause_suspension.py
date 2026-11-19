"""Tests for professional-presence group 4 (4.1-4.8) and
professional-agent-runtime tasks 4.1-4.2:
- Owner pause & resume, operator suspend & lift, publication refusal while stopped
- Single shared `agent_may_act_now` check across API, worker prepare/commit,
  review approval, human thread reply, and delegation reminders
- Stopped (paused, suspended, lapsed verification) agent answers nothing while
  mandates, threads, messages and waiting reviews remain intact.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db import session as db_session
from app.llm.mock_provider import MockProvider
from app.main import create_app
from app.models.identity import AgentIdentity, User
from app.models.network import (
    AgentMessage,
    HumanReview,
    NetworkThread,
)
from app.models.professional import Verification
from app.services import (
    delegation_followup,
    handle_service,
    inbox,
    mandate_service,
    professional_agent,
    professional_service,
    review_service,
    task_service,
    thread_control,
)
from tests.conftest import (
    TEST_DB_URL,
    auth_headers,
    grant_test_mandate,
    published_professional,
    requires_pg,
)

# --- 0. Fast unit tests (no PG required) ------------------------------------


def test_agent_act_status_and_moderation_schema():
    from pydantic import ValidationError

    from app.api.schemas import ProfileModerationReasonRequest, ProfileResponse

    status = professional_service.AgentActStatus(
        False, "agent_paused", "This professional agent is currently paused."
    )
    assert status.allowed is False
    assert status.code == "agent_paused"

    req = ProfileModerationReasonRequest(reason="misleading representation")
    assert req.reason == "misleading representation"
    with pytest.raises(ValidationError):
        ProfileModerationReasonRequest(reason="")

    resp = ProfileResponse(
        id="p1",
        agent_id="a1",
        agent_type="lawyer",
        display_name="Jane",
        jurisdictions=["ng"],
        practice_areas=["contract"],
        languages=["en"],
        publication_state="suspended",
        verified=True,
        paused_at=None,
        suspended_at="2026-11-19T00:00:00+00:00",
        suspension_reason="policy violation",
    )
    assert resp.publication_state == "suspended"
    assert resp.suspension_reason == "policy violation"


async def test_agent_may_act_now_unit_paths():
    """Verify every branch of the shared 'may this agent act now' check."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    class _Res:
        def __init__(self, one=None, many=None):
            self._one = one
            self._many = many or []

        def scalar_one_or_none(self):
            return self._one

        def scalars(self):
            return self._many

    def _session_with(*results):
        s = AsyncMock()
        s.execute = AsyncMock(side_effect=list(results))
        return s

    agent = SimpleNamespace(id="a1", agent_type="lawyer", status="active")

    # Paused profile -> refused with agent_paused
    paused = SimpleNamespace(id="p1", agent_id="a1", publication_state="paused")
    res = await professional_service.agent_may_act_now(
        _session_with(_Res(agent), _Res(paused)), "a1"
    )
    assert res.allowed is False and res.code == "agent_paused"

    # Suspended profile -> refused with agent_suspended
    suspended = SimpleNamespace(id="p1", agent_id="a1", publication_state="suspended")
    res = await professional_service.agent_may_act_now(
        _session_with(_Res(agent), _Res(suspended)), "a1"
    )
    assert res.allowed is False and res.code == "agent_suspended"

    # Draft profile -> refused with agent_not_published
    draft = SimpleNamespace(id="p1", agent_id="a1", publication_state="draft")
    res = await professional_service.agent_may_act_now(
        _session_with(_Res(agent), _Res(draft)), "a1"
    )
    assert res.allowed is False and res.code == "agent_not_published"

    # Published profile without published config -> refused with no_published_config
    published = SimpleNamespace(id="p1", agent_id="a1", publication_state="published")
    res = await professional_service.agent_may_act_now(
        _session_with(_Res(agent), _Res(published), _Res(None)), "a1"
    )
    assert res.allowed is False and res.code == "no_published_config"


@pytest_asyncio.fixture
async def api_env(session, monkeypatch):
    op_sub = "op_mod_" + uuid.uuid4().hex
    monkeypatch.setenv("OPERATOR_SUBJECTS", op_sub)
    get_settings.cache_clear()
    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override():
        async with maker() as s:
            yield s

    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, op_sub, maker
    await engine.dispose()
    get_settings.cache_clear()


async def _make_client_and_request(session, prof_agent):
    client_user = User(auth_subject="client_" + uuid.uuid4().hex, display_name="Client")
    session.add(client_user)
    await session.flush()
    personal = AgentIdentity(
        agent_type="personal", owner_user_id=client_user.id, display_name="Personal"
    )
    session.add(personal)
    await session.flush()
    inq, mandate = await grant_test_mandate(
        session,
        personal_agent=personal,
        recipients=[prof_agent],
        message_types=("service_query",),
        shareable=(),
        question="Do you handle contract disputes?",
    )
    thread = NetworkThread(
        initiator_agent_id=personal.id,
        recipient_agent_id=prof_agent.id,
        matter_id=inq.id,
    )
    session.add(thread)
    await session.flush()
    task = await task_service.create(
        session,
        owner_user_id=client_user.id,
        agent_id=personal.id,
        matter_id=inq.id,
        goal="Ask lawyer",
    )
    task.mandate_id = mandate.id
    payload = json.dumps({"question": "Do you handle contract disputes?", "facts": {}})
    payload_hash = hashlib.sha256(f"service_query\nservice query\n{payload}".encode()).hexdigest()
    msg = AgentMessage(
        thread_id=thread.id,
        task_id=task.id,
        mandate_id=mandate.id,
        sender_agent_id=personal.id,
        recipient_agent_id=prof_agent.id,
        message_type="service_query",
        purpose="service query",
        payload=payload,
        payload_hash=payload_hash,
        client_message_id="m_" + uuid.uuid4().hex,
    )
    session.add(msg)
    await session.commit()
    return client_user, personal, inq, mandate, thread, task, msg


# --- 1. Owner pause/resume + operator suspend/lift + handle availability ----


@requires_pg
async def test_owner_pause_resume_and_operator_suspend_lift(session, api_env):
    client, op_sub, _ = api_env
    lawyer, prof_agent, profile, config = await published_professional(
        session, action_modes={"service_query": "human_required"}, jurisdictions=("ng",)
    )
    handle = await handle_service.current(session, profile.id)
    assert handle is not None and handle.state == "active"
    profile_id = profile.id
    lawyer_id = lawyer.id
    lawyer_sub = lawyer.auth_subject
    agent_id = prof_agent.id
    handle_name = handle.handle
    await session.rollback()
    stranger_sub = "stranger_" + uuid.uuid4().hex

    # Stranger gets 404 on pause, resume, suspend, lift.
    for url, body in (
        (f"/v1/profiles/{profile_id}/pause", None),
        (f"/v1/profiles/{profile_id}/resume", None),
        (f"/v1/operator/profiles/{profile_id}/suspend", {"reason": "abuse"}),
        (f"/v1/operator/profiles/{profile_id}/lift", {"reason": "cleared"}),
    ):
        r = await client.post(url, headers=auth_headers(stranger_sub), json=body)
        assert r.status_code == 404

    # Owner pauses published profile -> unlisted, handle unavailable, config/handle intact.
    p_resp = await client.post(
        f"/v1/profiles/{profile_id}/pause", headers=auth_headers(lawyer_sub)
    )
    assert p_resp.status_code == 200, p_resp.text
    assert p_resp.json()["publication_state"] == "paused"
    assert p_resp.json()["paused_at"] is not None

    await session.refresh(profile)
    assert profile.paused_by_user_id == lawyer_id
    assert await professional_service.is_listed(session, profile) is False
    resolved = await handle_service.resolve(session, handle_name, team_profile_ids=set())
    assert resolved is not None and resolved.status == "unavailable"

    # Config & verification untouched by pause.
    await session.refresh(config)
    assert config.status == professional_service.PUBLISHED
    assert await professional_service.is_verified(session, profile_id) is True

    # New preview to paused agent is refused immediately.
    client_user = User(auth_subject="c_" + uuid.uuid4().hex, display_name="Client")
    session.add(client_user)
    await session.flush()
    personal = AgentIdentity(
        agent_type="personal", owner_user_id=client_user.id, display_name="P"
    )
    session.add(personal)
    await session.commit()
    with pytest.raises(mandate_service.PreviewError, match="paused"):
        await mandate_service._resolve_recipient(session, agent_id)
    await session.rollback()

    # Operator suspends a PAUSED profile -> saves state_before_suspension = "paused".
    s_resp = await client.post(
        f"/v1/operator/profiles/{profile_id}/suspend",
        headers=auth_headers(op_sub),
        json={"reason": "misleading claim"},
    )
    assert s_resp.status_code == 200, s_resp.text
    assert s_resp.json()["publication_state"] == "suspended"
    assert s_resp.json()["suspension_reason"] == "misleading claim"

    # Owner still sees profile and suspension reason in /profiles/mine.
    mine = await client.get("/v1/profiles/mine", headers=auth_headers(lawyer_sub))
    assert mine.status_code == 200
    assert mine.json()[0]["publication_state"] == "suspended"
    assert mine.json()[0]["suspension_reason"] == "misleading claim"

    # While suspended: owner cannot resume, pause, or publish a new configuration.
    assert (
        await client.post(
            f"/v1/profiles/{profile_id}/resume", headers=auth_headers(lawyer_sub)
        )
    ).status_code == 409
    assert (
        await client.post(
            f"/v1/profiles/{profile_id}/pause", headers=auth_headers(lawyer_sub)
        )
    ).status_code == 409

    draft_cfg = await professional_service.draft_configuration(
        session,
        profile_id=profile_id,
        owner_user_id=lawyer_id,
        agent_id=agent_id,
        draft=professional_service.ConfigDraft(
            display_name="Attempt",
            allowed_jurisdictions=["ng"],
            practice_areas=["contract"],
            approved_services="contracts",
        ),
    )
    with pytest.raises(professional_service.PublicationError, match="suspended"):
        await professional_service.publish_configuration(
            session, config_id=draft_cfg.id, owner_user_id=lawyer_id
        )
    await session.rollback()

    # Operator lifts suspension -> restores exact prior state ("paused", NOT "published"!).
    l_resp = await client.post(
        f"/v1/operator/profiles/{profile_id}/lift",
        headers=auth_headers(op_sub),
        json={"reason": "review completed"},
    )
    assert l_resp.status_code == 200, l_resp.text
    assert l_resp.json()["publication_state"] == "paused"
    assert l_resp.json()["suspension_reason"] is None

    # Owner can now resume back to published.
    r_resp = await client.post(
        f"/v1/profiles/{profile_id}/resume", headers=auth_headers(lawyer_sub)
    )
    assert r_resp.status_code == 200, r_resp.text
    assert r_resp.json()["publication_state"] == "published"
    await session.refresh(profile)
    assert profile.resumed_by_user_id == lawyer_id
    assert await professional_service.is_listed(session, profile) is True


# --- 2. Stopped agent answers nothing across all runtime paths --------------


@requires_pg
@pytest.mark.parametrize(
    "stop_mode,expected_phrase,expected_code",
    [
        ("paused", "paused", "agent_paused"),
        ("suspended", "suspended", "agent_suspended"),
        ("lapsed", "verification is not current", "verification_not_current"),
    ],
)
async def test_stopped_agent_answers_nothing_and_leaves_records_intact(
    session, stop_mode, expected_phrase, expected_code
):
    lawyer, prof_agent, profile, config = await published_professional(
        session, action_modes={"service_query": "human_required"}, jurisdictions=("ng",)
    )
    client_user, personal, inq, mandate, thread, task, inbound = (
        await _make_client_and_request(session, prof_agent)
    )

    # Prepare a reply AND open a waiting HumanReview BEFORE stopping the agent.
    prepared = await professional_agent.prepare_request(
        session,
        MockProvider(),
        inbound=inbound,
        jurisdiction="ng",
        category="contract",
    )
    assert prepared.draft is not None
    content_hash = hashlib.sha256(prepared.draft.encode()).hexdigest()
    review = HumanReview(
        task_id=task.id,
        thread_id=thread.id,
        originating_message_id=inbound.id,
        originating_payload_hash=inbound.payload_hash,
        configuration_id=config.id,
        configuration_hash=prepared.configuration_hash,
        input_hash=prepared.input_hash,
        scope_jurisdiction="ng",
        scope_category="contract",
        reviewer_agent_id=prof_agent.id,
        recipient_agent_id=personal.id,
        content_hash=content_hash,
        draft_content=prepared.draft,
        state="pending",
    )
    session.add(review)
    await session.commit()

    followup = SimpleNamespace(
        origin_message_id=inbound.id,
        kind="review_reminder",
        sequence=1,
        due_at=datetime.now(UTC) - timedelta(seconds=5),
        state="scheduled",
    )

    # Now stop the agent via pause, operator suspension, or lapsed verification.
    if stop_mode == "paused":
        await professional_service.pause_profile(
            session, profile_id=profile.id, actor_user_id=lawyer.id
        )
    elif stop_mode == "suspended":
        await professional_service.suspend_profile(
            session, profile_id=profile.id, operator_subject="op_1", reason="incident"
        )
    else:
        ver = (
            await session.execute(
                select(Verification).where(Verification.profile_id == profile.id)
            )
        ).scalar_one()
        ver.expires_at = "2020-01-01"
        await session.commit()

    # 1. Shared predicate denies with plain reason.
    status = await professional_service.agent_may_act_now(session, prof_agent.id)
    assert status.allowed is False
    assert status.code == expected_code
    assert expected_phrase in (status.reason or "").lower()

    # 2. Queued job prepare_request fails with plain reason.
    with pytest.raises(professional_agent.NoPublishedConfigError) as prep_exc:
        await professional_agent.prepare_request(
            session, MockProvider(), inbound=inbound, jurisdiction="ng", category="contract"
        )
    assert expected_phrase in str(prep_exc.value).lower()

    # 3. Running job validate_prepared refuses commit of already-prepared reply.
    with pytest.raises(task_service.TaskPermissionError) as val_exc:
        await professional_agent.validate_prepared(
            session, inbound, prepared, "ng", "contract"
        )
    assert expected_phrase in str(val_exc.value).lower()

    # 4. Waiting review stays open and refuses approval/release.
    gap = await review_service._approval_gap(session, review, prepared.draft)
    assert gap is not None and expected_phrase in gap.lower()
    await session.refresh(review)
    assert review.state == "pending"

    # 5. Delegation reminder stops cleanly.
    action, reason_code, _ = await delegation_followup.conditions(session, followup)
    assert action == "stop"
    assert reason_code == expected_code

    # 6. New outbound sends to paused/suspended agent are refused.
    if stop_mode in ("paused", "suspended"):
        with pytest.raises(inbox.MandateViolationError):
            await inbox._authorise_personal_request(
                session,
                personal.id,
                inbox.OutboundMessage(
                    thread_id=thread.id,
                    client_message_id="new_" + uuid.uuid4().hex,
                    recipient_agent_id=prof_agent.id,
                    message_type="service_query",
                    purpose="service query",
                    payload="Do you handle contract disputes?",
                    mandate_id=mandate.id,
                ),
            )

    # 7. Mandates, threads, and messages are completely untouched.
    await session.refresh(mandate)
    await session.refresh(thread)
    await session.refresh(inbound)
    assert mandate.state == "active"
    assert thread.id is not None
    assert inbound.payload_hash is not None

    # 8. Handle resolves as unavailable to outsiders.
    handle = await handle_service.current(session, profile.id)
    assert handle is not None
    resolved = await handle_service.resolve(session, handle.handle, team_profile_ids=set())
    assert resolved is not None and resolved.status == "unavailable"


@requires_pg
async def test_human_thread_reply_refused_while_agent_paused(session):
    lawyer, prof_agent, profile, config = await published_professional(
        session, action_modes={"service_query": "human_required"}, jurisdictions=("ng",)
    )
    _, _, _, _, thread, _, inbound = await _make_client_and_request(session, prof_agent)

    # Lawyer takes over thread while active, then pauses the agent.
    ex_hash = await thread_control.exchange_hash(session, thread.id)
    await thread_control.decide(
        session,
        None,
        lawyer.id,
        thread_control.ControlRequest(
            operation_id="tk_" + uuid.uuid4().hex,
            action="takeover",
            expected_revision=0,
            exchange_hash=ex_hash,
            originating_message_id=inbound.id,
        ),
        thread_id=thread.id,
    )
    await professional_service.pause_profile(
        session, profile_id=profile.id, actor_user_id=lawyer.id
    )

    # Attempting to send a human reply while paused is refused.
    ex_hash2 = await thread_control.exchange_hash(session, thread.id)
    with pytest.raises(thread_control.ControlConflict, match="paused"):
        await thread_control.decide(
            session,
            None,
            lawyer.id,
            thread_control.ControlRequest(
                operation_id="hr_" + uuid.uuid4().hex,
                action="human_reply",
                expected_revision=1,
                exchange_hash=ex_hash2,
                originating_message_id=inbound.id,
                text="Manual reply while paused",
                reply_scope="service_information",
            ),
            thread_id=thread.id,
        )
