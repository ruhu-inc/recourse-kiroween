"""Durable in-app notification tests (operations Requirement 35, tasks 17.1-17.4, Property 15)."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.capabilities import NOT_VERIFIED, capability_report
from app.core.config import Settings
from app.db.session import get_session
from app.main import create_app
from app.models.identity import AgentIdentity, Membership, Organisation, User
from app.models.inquiry import Inquiry
from app.models.notification import (
    CONSULTATION_UPDATE,
    EXACT_CONSENT_REQUESTED,
    OBJ_DISCLOSURE_REQUEST,
    OBJ_MATTER,
    OBJ_SCREENING,
    SCREENING_REQUESTED,
    SCREENING_UPDATED,
    InAppNotification,
)
from app.models.professional import LawyerProfile, Verification
from app.services import notifications as svc
from app.services import screening as screening_svc
from app.services.authority import PERM_SCREEN
from tests.conftest import auth_headers, requires_pg


def test_notification_table_stores_only_safe_metadata_columns() -> None:
    """Requirement 35.2, 35.3: only metadata columns exist; no private content columns."""
    cols = {col.name for col in InAppNotification.__table__.columns}
    assert cols == {
        "id",
        "principal_id",
        "notification_type",
        "object_type",
        "object_id",
        "status_code",
        "dedup_key",
        "created_at",
        "read_at",
    }


def test_dedup_key_is_deterministic_and_bounded() -> None:
    k1 = svc.build_dedup_key(
        principal_id="u1",
        notification_type=SCREENING_REQUESTED,
        object_type=OBJ_SCREENING,
        object_id="scr_1",
        revision=2,
    )
    k2 = svc.build_dedup_key(
        principal_id="u1",
        notification_type=SCREENING_REQUESTED,
        object_type=OBJ_SCREENING,
        object_id="scr_1",
        revision=2,
    )
    assert k1 == k2
    assert len(k1) <= 128

    long_key = svc.build_dedup_key(
        principal_id="p" * 64,
        notification_type=EXACT_CONSENT_REQUESTED,
        object_type=OBJ_DISCLOSURE_REQUEST,
        object_id="o" * 64,
        revision=99999999,
    )
    assert len(long_key) == 64


@pytest.mark.asyncio
async def test_writer_rejects_unlisted_type_or_prose_status_code() -> None:
    """Requirement 35.2, 35.3: arbitrary prose / private text cannot enter status_code."""
    with pytest.raises(svc.NotificationError):
        svc._validate_fields(
            notification_type="custom_prose",
            object_type=OBJ_MATTER,
            object_id="m1",
            status_code="action_required",
            dedup_key="k1",
        )
    with pytest.raises(svc.NotificationError):
        svc._validate_fields(
            notification_type=CONSULTATION_UPDATE,
            object_type=OBJ_MATTER,
            object_id="m1",
            status_code="Alice Smith vs Acme Corp narrative",
            dedup_key="k1",
        )


def test_capability_report_reports_in_app_available_and_email_not_built() -> None:
    """Requirement 9.5, 35.8: in_app is available (not live-verified), email is not_built."""
    report = capability_report(Settings(environment="development"))
    caps = report["capabilities"]
    assert caps["notifications.in_app"]["state"] == "available"
    assert caps["notifications.in_app"]["live_access"] == NOT_VERIFIED
    assert caps["notifications.email"]["state"] == "not_built"
    assert "not_built" in caps["notifications.email"]["state"]
    assert "live" not in caps["notifications.email"]["state"]


def test_project_notification_uses_safe_labels_only() -> None:
    row = InAppNotification(
        id="n_1",
        principal_id="u_1",
        notification_type=SCREENING_UPDATED,
        object_type=OBJ_SCREENING,
        object_id="s_1",
        status_code="screening_cleared",
        dedup_key="screening_updated:screening:s_1:r2:u_1",
        created_at=datetime(2026, 11, 19, 0, 0, tzinfo=UTC),
        read_at=None,
    )
    projected = svc.project_notification(row, svc.AuthorisedObject(matter_id="m_1"))
    assert projected == {
        "id": "n_1",
        "type": SCREENING_UPDATED,
        "object_type": OBJ_SCREENING,
        "object_id": "s_1",
        "status_code": "screening_cleared",
        "display_label": "Conflict screening cleared",
        "created_at": "2026-11-19T00:00:00+00:00",
        "read_at": None,
        "deduplication_key": "screening_updated:screening:s_1:r2:u_1",
        "matter_id": "m_1",
        "task_id": None,
    }


@pytest.mark.asyncio
async def test_authorize_notification_object_enforces_withdrawal_and_ownership(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unit check of authorisation & withdrawal without requiring a live Postgres server."""
    from app.models.durable import DurableTask
    from app.models.network import AgentMandate, HumanReview
    from app.models.screening import (
        WITHDRAWN,
        ConflictScreening,
        DisclosureRequest,
        ScreeningConsent,
    )

    store: dict[tuple[type, str], object] = {}

    class _FakeSession:
        async def get(self, model, ident):
            return store.get((model, ident))

    s = _FakeSession()
    matter = Inquiry(id="m1", owner_user_id="u1", status="active")
    deleted_matter = Inquiry(id="m_del", owner_user_id="u1", status="deleted")
    store[(Inquiry, "m1")] = matter
    store[(Inquiry, "m_del")] = deleted_matter

    # Owned active matter -> authorised; other user or deleted -> None
    auth_m = await svc.authorize_notification_object(
        s, user_id="u1", object_type=OBJ_MATTER, object_id="m1"
    )
    assert auth_m == svc.AuthorisedObject(matter_id="m1")
    assert (
        await svc.authorize_notification_object(
            s, user_id="u2", object_type=OBJ_MATTER, object_id="m1"
        )
        is None
    )
    assert (
        await svc.authorize_notification_object(
            s, user_id="u1", object_type=OBJ_MATTER, object_id="m_del"
        )
        is None
    )

    # Screening withdrawn stops screener access immediately
    agent = AgentIdentity(id="a1", agent_type="lawyer", owner_user_id="u_scr", status="active")
    consent = ScreeningConsent(
        id="c1",
        screening_id="scr1",
        grantor_user_id="u1",
        recipient_agent_id="a1",
        package_hash="0" * 64,
        revoked_at=None,
    )
    screening = ConflictScreening(
        id="scr1",
        matter_id="m1",
        owner_user_id="u1",
        recipient_agent_id="a1",
        client_request_id="cr1",
        state="requested",
        package={},
        package_hash="0" * 64,
        consent_id="c1",
    )
    store[(AgentIdentity, "a1")] = agent
    store[(ScreeningConsent, "c1")] = consent
    store[(ConflictScreening, "scr1")] = screening

    async def _allow_agent(_session, uid, ag, _perm, *, lock=False):
        return uid == ag.owner_user_id

    monkeypatch.setattr(svc, "can_act_for_agent", _allow_agent)

    # Active screening: screener authorised (without matter_id)
    assert await svc.authorize_notification_object(
        s, user_id="u_scr", object_type=OBJ_SCREENING, object_id="scr1"
    ) == svc.AuthorisedObject(matter_id=None, task_id=None)

    # Withdrawn screening: screener immediately denied
    screening.state = WITHDRAWN
    assert (
        await svc.authorize_notification_object(
            s, user_id="u_scr", object_type=OBJ_SCREENING, object_id="scr1"
        )
        is None
    )

    # Disclosure request: revoked stops access
    dreq = DisclosureRequest(
        id="dr1",
        matter_id="m1",
        owner_user_id="u1",
        recipient_agent_id="a1",
        mandate_id="man1",
        thread_id="th1",
        client_message_id="cm1",
        package={},
        package_hash="0" * 64,
        revoked_at=None,
    )
    store[(DisclosureRequest, "dr1")] = dreq
    assert await svc.authorize_notification_object(
        s, user_id="u1", object_type=OBJ_DISCLOSURE_REQUEST, object_id="dr1"
    ) == svc.AuthorisedObject(matter_id="m1")
    dreq.revoked_at = datetime.now(UTC)
    assert (
        await svc.authorize_notification_object(
            s, user_id="u1", object_type=OBJ_DISCLOSURE_REQUEST, object_id="dr1"
        )
        is None
    )

    # Review: revoked mandate stops access
    mandate = AgentMandate(
        id="man1",
        grantor_user_id="u1",
        grantee_agent_id="a_pa",
        matter_id="m1",
        goal="g",
        state="active",
    )
    task = DurableTask(
        id="t1",
        owner_user_id="u1",
        agent_id="a_pa",
        matter_id="m1",
        mandate_id="man1",
        goal="g",
    )
    review = HumanReview(
        id="rev1",
        task_id="t1",
        reviewer_agent_id="a1",
        thread_id="th1",
        originating_message_id="msg1",
        originating_payload_hash="0" * 64,
        content_hash="0" * 64,
        draft_content="private draft",
        recipient_agent_id="a_pa",
        state="pending",
    )
    store[(AgentMandate, "man1")] = mandate
    store[(DurableTask, "t1")] = task
    store[(HumanReview, "rev1")] = review
    assert await svc.authorize_notification_object(
        s, user_id="u_scr", object_type="review", object_id="rev1"
    ) == svc.AuthorisedObject(task_id="t1")
    mandate.state = "revoked"
    assert (
        await svc.authorize_notification_object(
            s, user_id="u_scr", object_type="review", object_id="rev1"
        )
        is None
    )


@pytest.mark.asyncio
async def test_notifications_http_routes_and_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    """HTTP contract test: GET /v1/notifications and POST /v1/notifications/{id}/read."""
    from app.core.auth import Principal, get_principal

    app = create_app()

    class _DummySession:
        async def commit(self) -> None:
            return None

    async def _override_session():
        yield _DummySession()

    async def _override_principal():
        return Principal(user_id="u_http", auth_subject="sub_http", is_operator=False)

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_principal] = _override_principal

    sample = {
        "id": "n_http_1",
        "type": CONSULTATION_UPDATE,
        "object_type": OBJ_MATTER,
        "object_id": "m_http_1",
        "status_code": "consultation_updated",
        "display_label": "Consultation state updated",
        "created_at": "2026-11-19T00:00:00+00:00",
        "read_at": None,
        "deduplication_key": "consultation_update:matter:m_http_1:r1:u_http",
        "matter_id": "m_http_1",
        "task_id": None,
    }

    async def _fake_list(_session, *, user_id, after_id=None, limit=50):
        assert user_id == "u_http"
        return [sample], 1

    async def _fake_mark_read(_session, *, user_id, notification_id):
        if notification_id == "n_http_1" and user_id == "u_http":
            return {**sample, "read_at": "2026-11-19T00:05:00+00:00"}, 0
        return None

    monkeypatch.setattr(svc, "list_notifications", _fake_list)
    monkeypatch.setattr(svc, "mark_read", _fake_mark_read)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/v1/notifications")
        assert res.status_code == 200
        assert "no-store" in res.headers.get("cache-control", "")
        assert res.headers.get("x-content-type-options") == "nosniff"
        assert res.json() == {"notifications": [sample], "unread_count": 1}

        ok = await client.post("/v1/notifications/n_http_1/read")
        assert ok.status_code == 200
        assert ok.json()["unread_count"] == 0
        assert ok.json()["notification"]["read_at"] is not None

        missing = await client.post("/v1/notifications/other_id/read")
        assert missing.status_code == 404


def _app_with_session(session: AsyncSession):
    app = create_app()

    async def _override():
        yield session

    app.dependency_overrides[get_session] = _override
    return app


@requires_pg
@pytest.mark.asyncio
async def test_property_15_deduplication_and_rollback(session: AsyncSession) -> None:
    """Property 15: retried event creates one row; rolled-back event leaves none."""
    user = User(auth_subject="notif-prop15-u1", display_name="Private Client Name")
    session.add(user)
    await session.flush()
    matter = Inquiry(
        owner_user_id=user.id,
        topic="Sensitive Employment Dispute",
        desired_outcome="Confidential settlement narrative",
    )
    session.add(matter)
    await session.commit()

    # Retried event with same (type, object, revision, principal) creates at most one row.
    first = await svc.create_notification(
        session,
        principal_id=user.id,
        notification_type=CONSULTATION_UPDATE,
        object_type=OBJ_MATTER,
        object_id=matter.id,
        status_code="consultation_updated",
        revision=1,
    )
    second = await svc.create_notification(
        session,
        principal_id=user.id,
        notification_type=CONSULTATION_UPDATE,
        object_type=OBJ_MATTER,
        object_id=matter.id,
        status_code="consultation_updated",
        revision=1,
    )
    await session.commit()
    assert first.id == second.id
    count = await session.scalar(select(func.count()).select_from(InAppNotification))
    assert count == 1

    # Rolled-back transaction leaves no notification row.
    await svc.create_notification(
        session,
        principal_id=user.id,
        notification_type=CONSULTATION_UPDATE,
        object_type=OBJ_MATTER,
        object_id=matter.id,
        status_code="consultation_updated",
        revision=2,
    )
    await session.rollback()
    count_after_rollback = await session.scalar(
        select(func.count()).select_from(InAppNotification)
    )
    assert count_after_rollback == 1


@requires_pg
@pytest.mark.asyncio
async def test_notifications_api_principal_scope_paging_mark_read_and_omission(
    session: AsyncSession,
) -> None:
    """Requirement 35.4, 35.5: principal-scoped list, newest-first, paging, mark-read, omission."""
    u1 = User(auth_subject="notif-api-u1", display_name="Secret Alice")
    u2 = User(auth_subject="notif-api-u2", display_name="Secret Bob")
    session.add_all([u1, u2])
    await session.flush()

    m1 = Inquiry(owner_user_id=u1.id, topic="Private Matter One")
    m2 = Inquiry(owner_user_id=u2.id, topic="Private Matter Two")
    session.add_all([m1, m2])
    await session.flush()

    t0 = datetime.now(UTC) - timedelta(minutes=5)
    n_older = InAppNotification(
        principal_id=u1.id,
        notification_type=CONSULTATION_UPDATE,
        object_type=OBJ_MATTER,
        object_id=m1.id,
        status_code="consultation_updated",
        dedup_key=svc.build_dedup_key(
            principal_id=u1.id,
            notification_type=CONSULTATION_UPDATE,
            object_type=OBJ_MATTER,
            object_id=m1.id,
            revision=1,
        ),
        created_at=t0,
    )
    n_newer = InAppNotification(
        principal_id=u1.id,
        notification_type=EXACT_CONSENT_REQUESTED,
        object_type=OBJ_MATTER,
        object_id=m1.id,
        status_code="consent_required",
        dedup_key=svc.build_dedup_key(
            principal_id=u1.id,
            notification_type=EXACT_CONSENT_REQUESTED,
            object_type=OBJ_MATTER,
            object_id=m1.id,
            revision=2,
        ),
        created_at=t0 + timedelta(minutes=2),
    )
    # A notice erroneously pointing to u2's matter for u1 must be omitted at read time.
    n_unauth_object = InAppNotification(
        principal_id=u1.id,
        notification_type=CONSULTATION_UPDATE,
        object_type=OBJ_MATTER,
        object_id=m2.id,
        status_code="consultation_updated",
        dedup_key=svc.build_dedup_key(
            principal_id=u1.id,
            notification_type=CONSULTATION_UPDATE,
            object_type=OBJ_MATTER,
            object_id=m2.id,
            revision=1,
        ),
        created_at=t0 + timedelta(minutes=3),
    )
    n_other_user = InAppNotification(
        principal_id=u2.id,
        notification_type=CONSULTATION_UPDATE,
        object_type=OBJ_MATTER,
        object_id=m2.id,
        status_code="consultation_updated",
        dedup_key=svc.build_dedup_key(
            principal_id=u2.id,
            notification_type=CONSULTATION_UPDATE,
            object_type=OBJ_MATTER,
            object_id=m2.id,
            revision=1,
        ),
        created_at=t0 + timedelta(minutes=4),
    )
    session.add_all([n_older, n_newer, n_unauth_object, n_other_user])
    await session.commit()

    app = _app_with_session(session)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # u1 sees only its 2 authorised notices, newest first; unauthorised m2 notice is omitted.
        res = await client.get("/v1/notifications", headers=auth_headers("notif-api-u1"))
        assert res.status_code == 200
        body = res.json()
        assert body["unread_count"] == 2
        assert [item["id"] for item in body["notifications"]] == [n_newer.id, n_older.id]
        raw_text = json.dumps(body)
        assert "Secret Alice" not in raw_text
        assert "Secret Bob" not in raw_text
        assert "Private Matter One" not in raw_text
        assert "Private Matter Two" not in raw_text
        assert m2.id not in raw_text

        # Cursor pagination with limit=1 and after_id.
        page1 = await client.get(
            "/v1/notifications?limit=1", headers=auth_headers("notif-api-u1")
        )
        assert [item["id"] for item in page1.json()["notifications"]] == [n_newer.id]
        page2 = await client.get(
            f"/v1/notifications?limit=1&after_id={n_newer.id}",
            headers=auth_headers("notif-api-u1"),
        )
        assert [item["id"] for item in page2.json()["notifications"]] == [n_older.id]

        # Mark read updates read_at and unread_count.
        read_res = await client.post(
            f"/v1/notifications/{n_newer.id}/read", headers=auth_headers("notif-api-u1")
        )
        assert read_res.status_code == 200
        assert read_res.json()["notification"]["read_at"] is not None
        assert read_res.json()["unread_count"] == 1

        # Cross-principal mark-read and unauthorised-object mark-read both return 404.
        other_read = await client.post(
            f"/v1/notifications/{n_other_user.id}/read", headers=auth_headers("notif-api-u1")
        )
        assert other_read.status_code == 404
        unauth_read = await client.post(
            f"/v1/notifications/{n_unauth_object.id}/read", headers=auth_headers("notif-api-u1")
        )
        assert unauth_read.status_code == 404


@requires_pg
@pytest.mark.asyncio
async def test_screening_end_to_end_smoke_and_authority_withdrawal(
    session: AsyncSession,
) -> None:
    """Requirement 25.9, 35.1-35.7: five smoke observations + authority withdrawal."""
    client_user = User(auth_subject="smoke-client", display_name="Client Confidential Name")
    screener_user = User(auth_subject="smoke-screener", display_name="Screener Name")
    outsider_user = User(auth_subject="smoke-outsider", display_name="Outsider Name")
    session.add_all([client_user, screener_user, outsider_user])
    await session.flush()

    org = Organisation(
        name="Smoke Law LLP", org_type="law_firm", jurisdiction="GB-EAW", status="active",
    )
    session.add(org)
    await session.flush()
    membership = Membership(
        user_id=screener_user.id,
        organisation_id=org.id,
        role="partner",
        permissions=PERM_SCREEN,
        status="active",
    )
    session.add(membership)
    firm_agent = AgentIdentity(
        agent_type="firm",
        owner_org_id=org.id,
        display_name="Smoke Firm Agent",
        status="active",
    )
    session.add(firm_agent)
    await session.flush()
    profile = LawyerProfile(
        owner_user_id=screener_user.id,
        organisation_id=org.id,
        agent_id=firm_agent.id,
        display_name="Smoke Law LLP",
        jurisdictions="GB-EAW",
        practice_areas="employment",
        publication_state="published",
    )
    session.add(profile)
    await session.flush()
    from app.models.professional import AgentConfiguration

    session.add(
        AgentConfiguration(
            profile_id=profile.id,
            agent_id=firm_agent.id,
            version=1,
            status="published",
            display_name="Smoke Law LLP",
            allowed_jurisdictions="GB-EAW",
            practice_areas="employment",
            approved_services="Employment law",
            action_modes='{"service_query": "human_required"}',
        )
    )
    session.add(
        Verification(
            profile_id=profile.id,
            check_type="bar_membership",
            reviewer="ops",
            state="verified",
            checked_at="2026-10-31",
            expires_at="2099-01-01",
        )
    )
    matter = Inquiry(owner_user_id=client_user.id, topic="Confidential Severance")
    session.add(matter)
    await session.commit()

    parties = [
        {"name": "Ultra Secret Counterparty Corp", "role": "counterparty"},
        {"name": "Client Confidential Name", "role": "client"},
    ]
    preview = await screening_svc.preview(
        session,
        user_id=client_user.id,
        matter_id=matter.id,
        recipient_agent_id=firm_agent.id,
        parties=parties,
    )

    # 1. Event commit + 2. Deduplicated notice creation (request + replay)
    s1, replayed1 = await screening_svc.request_screening(
        session,
        user_id=client_user.id,
        matter_id=matter.id,
        recipient_agent_id=firm_agent.id,
        client_request_id="req-smoke-1",
        package_hash=preview["package_hash"],
        parties=parties,
    )
    await session.commit()
    assert replayed1 is False

    s2, replayed2 = await screening_svc.request_screening(
        session,
        user_id=client_user.id,
        matter_id=matter.id,
        recipient_agent_id=firm_agent.id,
        client_request_id="req-smoke-1",
        package_hash=preview["package_hash"],
        parties=parties,
    )
    await session.commit()
    assert replayed2 is True
    assert s1.id == s2.id

    app = _app_with_session(session)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 3. Authorised listing for screener
        screener_list = await client.get(
            "/v1/notifications", headers=auth_headers("smoke-screener")
        )
        assert screener_list.status_code == 200
        screener_body = screener_list.json()
        assert len(screener_body["notifications"]) == 1
        assert screener_body["notifications"][0]["type"] == SCREENING_REQUESTED
        assert screener_body["notifications"][0]["object_id"] == s1.id
        # Screener never receives client's matter_id.
        assert screener_body["notifications"][0]["matter_id"] is None

        # 4. Unauthorised omission for outsider
        outsider_list = await client.get(
            "/v1/notifications", headers=auth_headers("smoke-outsider")
        )
        assert outsider_list.status_code == 200
        assert outsider_list.json() == {"notifications": [], "unread_count": 0}

        # 5. No private content in notification response or DB row
        serialized = json.dumps(screener_body)
        for secret in (
            "Ultra Secret Counterparty Corp",
            "Client Confidential Name",
            "Confidential Severance",
        ):
            assert secret not in serialized

        # Authority withdrawal: client withdraws screening -> screener immediately loses access,
        # while the content-free audit row remains in DB.
        await screening_svc.withdraw(
            session, user_id=client_user.id, screening_id=s1.id, operation_id="op-withdraw-1"
        )
        await session.commit()

        after_withdraw = await client.get(
            "/v1/notifications", headers=auth_headers("smoke-screener")
        )
        assert after_withdraw.status_code == 200
        assert after_withdraw.json() == {"notifications": [], "unread_count": 0}

        # Content-free audit row still exists in DB.
        audit_rows = (
            await session.execute(
                select(InAppNotification).where(InAppNotification.object_id == s1.id)
            )
        ).scalars().all()
        assert len(audit_rows) == 1
        assert audit_rows[0].status_code == "screening_requested"
        assert audit_rows[0].notification_type == SCREENING_REQUESTED

        # Screener cannot mark-read after authority withdrawal.
        read_after_withdraw = await client.post(
            f"/v1/notifications/{audit_rows[0].id}/read",
            headers=auth_headers("smoke-screener"),
        )
        assert read_after_withdraw.status_code == 404


@requires_pg
@pytest.mark.asyncio
async def test_screening_decision_notifies_client_with_neutral_conflict_status(
    session: AsyncSession,
) -> None:
    """Requirement 35.1, 35.4: screener decision emits client notice with matter_id."""
    client_user = User(auth_subject="dec-client", display_name="Client")
    lawyer_user = User(auth_subject="dec-lawyer", display_name="Lawyer")
    session.add_all([client_user, lawyer_user])
    await session.flush()

    lawyer_agent = AgentIdentity(
        agent_type="lawyer",
        owner_user_id=lawyer_user.id,
        display_name="Lawyer Agent",
        status="active",
    )
    session.add(lawyer_agent)
    await session.flush()
    profile = LawyerProfile(
        owner_user_id=lawyer_user.id,
        agent_id=lawyer_agent.id,
        display_name="Lawyer",
        jurisdictions="GB-EAW",
        practice_areas="employment",
        publication_state="published",
    )
    session.add(profile)
    await session.flush()
    from app.models.professional import AgentConfiguration

    session.add(
        AgentConfiguration(
            profile_id=profile.id,
            agent_id=lawyer_agent.id,
            version=1,
            status="published",
            display_name="Lawyer",
            allowed_jurisdictions="GB-EAW",
            practice_areas="employment",
            approved_services="Employment law",
            action_modes='{"service_query": "human_required"}',
        )
    )
    session.add(
        Verification(
            profile_id=profile.id,
            check_type="bar_membership",
            reviewer="ops",
            state="verified",
            checked_at="2026-10-31",
            expires_at="2099-01-01",
        )
    )
    matter = Inquiry(owner_user_id=client_user.id, topic="Contract Claim")
    session.add(matter)
    await session.commit()

    parties = [{"name": "Counterparty Ltd", "role": "counterparty"}]
    preview = await screening_svc.preview(
        session,
        user_id=client_user.id,
        matter_id=matter.id,
        recipient_agent_id=lawyer_agent.id,
        parties=parties,
    )
    s, _ = await screening_svc.request_screening(
        session,
        user_id=client_user.id,
        matter_id=matter.id,
        recipient_agent_id=lawyer_agent.id,
        client_request_id="req-dec-1",
        package_hash=preview["package_hash"],
        parties=parties,
    )
    await session.commit()

    await screening_svc.decide(
        session,
        user_id=lawyer_user.id,
        screening_id=s.id,
        decision="start_review",
        operation_id="op-start-1",
        expected_revision=s.revision,
    )
    await screening_svc.decide(
        session,
        user_id=lawyer_user.id,
        screening_id=s.id,
        decision="clear",
        operation_id="op-clear-1",
        expected_revision=s.revision,
        reason_code="no_conflict_found",
        valid_days=30,
    )
    await session.commit()

    app = _app_with_session(session)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/v1/notifications", headers=auth_headers("dec-client"))
        assert res.status_code == 200
        items = res.json()["notifications"]
        assert len(items) == 1
        assert items[0]["type"] == SCREENING_UPDATED
        assert items[0]["status_code"] == "screening_cleared"
        assert items[0]["matter_id"] == matter.id
