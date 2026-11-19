"""Tests for screening-and-consultation groups 4 & 5:
- Task 4.1: Clearance intake scope enforcement (Consent may narrow, never widen)
- Task 4.2: Refusal of self-decision by requesting client
- Task 4.3: Fresh screening allowed after terminal state
- Task 4.4: Audit log of Screener reads (ids only, no party names)
- Task 4.5: Durable content-free in-app notifications for screening/held/consultation events
- Tasks 5.1-5.9: Consultation packages, private brief, outbox delivery, recipient inbox &
  decisions, terminal states, exception branches, capability report, HTTP contract.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.auth import Principal, get_principal
from app.core.capabilities import NOT_VERIFIED, capability_report
from app.core.config import Settings
from app.db.session import get_session
from app.main import app
from app.models.consultation import (
    CONSULTATION_TRANSITIONS,
    PKG_ACCEPTED,
    PKG_APPROVED,
    PKG_DECLINED,
    PKG_DELIVERED,
    PKG_DRAFT,
    PKG_EXPIRED,
    PKG_INFO_REQUESTED,
    PKG_INVALIDATED,
    TERMINAL_CONSULTATION_STATES,
    ConsultationInboxItem,
    ConsultationPackage,
)
from app.models.durable import OutboxEvent
from app.models.notification import OBJ_CONSULTATION
from app.models.screening import (
    CLEARED,
    CONFLICT,
    EXPIRED,
    REQUESTED,
    TRANSITIONS,
    WITHDRAWN,
    ScreeningRead,
    SubstantiveConsent,
)
from app.services import consultations, notifications, reply_scope, screening


class _ScalarResult:
    def __init__(self, items: list):
        self._items = items

    def scalars(self):
        return self

    def all(self):
        return list(self._items)

    def __iter__(self):
        return iter(self._items)

    def scalar_one_or_none(self):
        return self._items[0] if self._items else None

    def scalar_one(self):
        assert self._items
        return self._items[0]


class _FakeSession:
    """Minimal async session double for DB-independent unit tests."""

    def __init__(self, *, gets: dict | None = None, execute_results: list | None = None):
        self._gets = gets or {}
        self._execute_results = list(execute_results or [])
        self.added: list = []
        self.flushed = 0
        self.committed = 0
        self.rolled_back = 0

    def add(self, obj):
        if getattr(obj, "id", None) is None:
            obj.id = f"gen_{len(self.added) + 1}"
        self.added.append(obj)

    async def flush(self):
        self.flushed += 1

    async def commit(self):
        self.committed += 1

    async def rollback(self):
        self.rolled_back += 1

    async def get(self, model, key, **kwargs):
        return self._gets.get((model, key))

    async def execute(self, stmt, *args, **kwargs):
        if self._execute_results:
            return self._execute_results.pop(0)
        return _ScalarResult([])


# ------------------------------------------------------------------ Group 4


@pytest.mark.asyncio
async def test_task_4_1_clearance_scope_narrows_and_never_widens():
    now = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)
    clearance = SimpleNamespace(
        id="scr_1",
        matter_id="m_1",
        recipient_agent_id="ag_1",
        revision=2,
        state=CLEARED,
        expires_at=now + timedelta(days=30),
        permitted_purpose="consultation_request",
        permitted_roles=["client", "counterparty"],
        permitted_field_classes=["facts", "summary"],
        files_allowed=False,
    )
    consent = SubstantiveConsent(
        id="con_1",
        matter_id="m_1",
        owner_user_id="u_client",
        recipient_agent_id="ag_1",
        screening_id="scr_1",
        screening_revision=2,
        purpose="consultation_request",
        permitted_fields=["facts", "summary"],
        fact_keys=["f1"],
        file_ids=["doc_1"],
        excerpt_ids=[],
        package_revision=1,
        package_hash="a" * 64,
        expires_at=now + timedelta(days=30),
        revoked_at=None,
    )
    session = _FakeSession(execute_results=[_ScalarResult([consent])])

    with (
        patch("app.services.screening.task_service.database_time", new=AsyncMock(return_value=now)),
        patch(
            "app.services.screening._evaluate_screening",
            new=AsyncMock(return_value=(True, clearance, ())),
        ),
    ):
        # Attempt requesting a file when clearance has files_allowed=False -> REFUSED.
        decision_files = await screening.evaluate_gate(
            session,
            screening.AttemptedAccess(
                matter_id="m_1",
                recipient_agent_id="ag_1",
                purpose="consultation_request",
                fields=frozenset({"facts"}),
                file_ids=frozenset({"doc_1"}),
                require_purpose=True,
            ),
        )
        assert not decision_files.allowed
        assert "clearance_files_disallowed" in decision_files.reasons

    # Attempt requesting disallowed field class -> REFUSED.
    session2 = _FakeSession(execute_results=[_ScalarResult([consent])])
    with (
        patch("app.services.screening.task_service.database_time", new=AsyncMock(return_value=now)),
        patch(
            "app.services.screening._evaluate_screening",
            new=AsyncMock(return_value=(True, clearance, ())),
        ),
    ):
        decision_field = await screening.evaluate_gate(
            session2,
            screening.AttemptedAccess(
                matter_id="m_1",
                recipient_agent_id="ag_1",
                purpose="consultation_request",
                fields=frozenset({"facts", "privileged_notes"}),
                require_purpose=True,
            ),
        )
        assert not decision_field.allowed
        assert "clearance_field_class_exceeded" in decision_field.reasons

    # Narrowed attempt inside clearance scope -> ALLOWED.
    session3 = _FakeSession(execute_results=[_ScalarResult([consent])])
    with (
        patch("app.services.screening.task_service.database_time", new=AsyncMock(return_value=now)),
        patch(
            "app.services.screening._evaluate_screening",
            new=AsyncMock(return_value=(True, clearance, ())),
        ),
    ):
        decision_ok = await screening.evaluate_gate(
            session3,
            screening.AttemptedAccess(
                matter_id="m_1",
                recipient_agent_id="ag_1",
                purpose="consultation_request",
                fields=frozenset({"facts"}),
                fact_keys=frozenset({"f1"}),
                require_purpose=True,
            ),
        )
        assert decision_ok.allowed
        assert decision_ok.screening_ok
        assert decision_ok.consent_ok


@pytest.mark.asyncio
async def test_task_4_2_refuses_client_self_decision():
    s = SimpleNamespace(
        id="scr_self",
        owner_user_id="u_same",
        matter_id="m_1",
        recipient_agent_id="ag_1",
        state=REQUESTED,
        revision=1,
    )
    session = _FakeSession()
    with patch("app.services.screening._screener_screening", new=AsyncMock(return_value=s)):
        with pytest.raises(screening.ScreeningAccessError):
            await screening.decide(
                session,
                user_id="u_same",
                screening_id="scr_self",
                decision="clear",
                operation_id="op_self",
                expected_revision=1,
                reason_code="no_conflict_found",
                valid_days=30,
            )


def test_task_4_3_terminal_states_allow_no_further_transitions_requiring_fresh_screening():
    for terminal in (CONFLICT, WITHDRAWN, EXPIRED):
        assert TRANSITIONS[terminal] == frozenset()


@pytest.mark.asyncio
async def test_task_4_4_screener_view_writes_content_free_audit_row():
    now = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)
    s = SimpleNamespace(
        id="scr_audit",
        recipient_agent_id="ag_1",
        state=REQUESTED,
        revision=1,
        package={"parties": [{"name": "Secret Client LLC", "role": "client"}]},
        package_hash="b" * 64,
        expires_at=now + timedelta(days=10),
        reason_code=None,
        permitted_purpose=None,
        permitted_roles=None,
        permitted_field_classes=None,
        files_allowed=None,
    )
    session = _FakeSession()
    with (
        patch("app.services.screening._screener_screening", new=AsyncMock(return_value=s)),
        patch("app.services.screening.task_service.database_time", new=AsyncMock(return_value=now)),
    ):
        view = await screening.screener_view(
            session, user_id="u_screener", screening_id="scr_audit"
        )
    assert view["id"] == "scr_audit"
    reads = [obj for obj in session.added if isinstance(obj, ScreeningRead)]
    assert len(reads) == 1
    assert reads[0].screening_id == "scr_audit"
    assert reads[0].reader_user_id == "u_screener"
    assert reads[0].recipient_agent_id == "ag_1"
    assert reads[0].screening_revision == 1
    # Verify no party name is stored anywhere on the audit row.
    assert "Secret Client LLC" not in repr(reads[0].__dict__)


@pytest.mark.asyncio
async def test_task_4_5_safe_notification_codes_and_consultation_authorization():
    required_codes = {
        "screening_requested",
        "screening_decided",
        "consent_needed",
        "held_request_waiting",
        "held_request_released",
        "held_request_expired",
        "consultation_delivered",
        "consultation_decided",
    }
    assert required_codes <= notifications.SAFE_STATUS_CODES

    pkg = SimpleNamespace(
        id="pkg_1",
        matter_id="m_1",
        owner_user_id="u_owner",
        recipient_agent_id="ag_1",
    )
    matter = SimpleNamespace(id="m_1", owner_user_id="u_owner", status="open")
    agent = SimpleNamespace(id="ag_1", status="active")
    session = _FakeSession(
        gets={
            (ConsultationPackage, "pkg_1"): pkg,
            (notifications.Inquiry, "m_1"): matter,
            (notifications.AgentIdentity, "ag_1"): agent,
        }
    )
    # Owner is authorized.
    auth_owner = await notifications.authorize_notification_object(
        session, user_id="u_owner", object_type=OBJ_CONSULTATION, object_id="pkg_1"
    )
    assert auth_owner is not None
    assert auth_owner.matter_id == "m_1"

    # Authorized professional reviewer is authorized.
    with patch("app.services.notifications.can_act_for_agent", new=AsyncMock(return_value=True)):
        auth_pro = await notifications.authorize_notification_object(
            session, user_id="u_pro", object_type=OBJ_CONSULTATION, object_id="pkg_1"
        )
        assert auth_pro is not None

    # Unauthorized stranger is denied.
    with patch("app.services.notifications.can_act_for_agent", new=AsyncMock(return_value=False)):
        auth_other = await notifications.authorize_notification_object(
            session, user_id="u_stranger", object_type=OBJ_CONSULTATION, object_id="pkg_1"
        )
        assert auth_other is None


# ------------------------------------------------------------------ Group 5


def test_task_5_1_consultation_state_machine_and_stale_copy_cleaned():
    assert PKG_APPROVED in CONSULTATION_TRANSITIONS[PKG_DRAFT]
    assert PKG_DELIVERED in CONSULTATION_TRANSITIONS[PKG_APPROVED]
    assert {PKG_ACCEPTED, PKG_DECLINED, PKG_INFO_REQUESTED} <= CONSULTATION_TRANSITIONS[
        PKG_DELIVERED
    ]
    for terminal in TERMINAL_CONSULTATION_STATES:
        assert CONSULTATION_TRANSITIONS[terminal] == frozenset()
    assert "task 8.10" not in reply_scope.SUBSTANTIVE_BLOCKED


@pytest.mark.asyncio
async def test_task_5_2_prepare_private_brief_uses_confirmed_facts_only():
    matter = SimpleNamespace(
        id="m_1",
        owner_user_id="u_1",
        status="open",
        jurisdiction="England & Wales",
        topic="housing",
    )
    confirmed_fact = SimpleNamespace(key="deposit_amount", value="1500 GBP")
    session = _FakeSession(execute_results=[_ScalarResult([matter])])
    mock_facts = AsyncMock(return_value=[confirmed_fact])
    with patch("app.services.consultations.inquiry_svc.current_facts", new=mock_facts):
        brief = await consultations.prepare_private_brief(
            session,
            user_id="u_1",
            matter_id="m_1",
            open_questions=["Can I recover my deposit?"],
            summary="Tenancy deposit dispute",
        )
    mock_facts.assert_awaited_once_with(
        session, inquiry_id="m_1", owner_user_id="u_1", confirmed_only=True
    )
    assert brief["facts"] == [{"key": "deposit_amount", "value": "1500 GBP"}]
    assert brief["confirmed_facts_only"] is True
    assert brief["private_to_client"] is True
    # Nothing persisted to any recipient table.
    assert session.added == []


@pytest.mark.asyncio
async def test_task_5_3_approve_enforces_gate_and_commits_content_free_outbox():
    now = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)
    brief = {
        "facts": [{"key": "deposit_amount", "value": "1500 GBP"}],
        "fact_keys": ["deposit_amount"],
        "open_questions": ["Next steps?"],
        "summary": "Summary",
        "file_ids": [],
        "excerpt_ids": [],
    }
    pkg_hash = consultations.compute_package_hash(
        matter_id="m_1",
        recipient_agent_id="ag_1",
        purpose="consultation_request",
        facts=brief["facts"],
        open_questions=brief["open_questions"],
        file_ids=[],
        excerpt_ids=[],
        summary=brief["summary"],
    )
    pkg = ConsultationPackage(
        id="pkg_1",
        owner_user_id="u_1",
        matter_id="m_1",
        recipient_agent_id="ag_1",
        client_request_id="req_1",
        purpose="consultation_request",
        fields=["facts"],
        brief=brief,
        package_hash=pkg_hash,
        state=PKG_DRAFT,
        revision=1,
        created_at=now - timedelta(hours=1),
    )
    matter = SimpleNamespace(
        id="m_1",
        owner_user_id="u_1",
        status="open",
        jurisdiction="England & Wales",
        topic="housing",
    )
    session = _FakeSession(
        gets={(ConsultationPackage, "pkg_1"): pkg},
        execute_results=[
            _ScalarResult([matter]),  # _owned_matter lock
            _ScalarResult([pkg]),  # package FOR UPDATE
            _ScalarResult([]),  # _replayed_event
        ],
    )
    gate_open = screening.GateDecision(
        allowed=True,
        screening_ok=True,
        consent_ok=True,
        screening_id="scr_1",
        screening_revision=2,
        consent_id="con_1",
    )
    with (
        patch(
            "app.services.consultations.task_service.database_time",
            new=AsyncMock(return_value=now),
        ),
        patch(
            "app.services.consultations.prepare_private_brief",
            new=AsyncMock(return_value=brief),
        ),
        patch(
            "app.services.consultations.screening.evaluate_gate",
            new=AsyncMock(return_value=gate_open),
        ),
    ):
        approved_pkg, outbox = await consultations.approve_package(
            session,
            user_id="u_1",
            package_id="pkg_1",
            expected_package_hash=pkg_hash,
            operation_id="op_approve_1",
        )
    assert approved_pkg.state == PKG_APPROVED
    assert outbox.type == consultations.OUTBOX_TYPE_CONSULTATION_DELIVER
    assert outbox.status == "pending"
    # Outbox payload is content-free (no facts/summary).
    assert "1500 GBP" not in outbox.payload
    assert "Summary" not in outbox.payload


@pytest.mark.asyncio
async def test_task_5_4_outbox_delivery_revalidates_gate_and_creates_no_booking():
    now = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)
    brief = {
        "facts": [{"key": "deposit_amount", "value": "1500 GBP"}],
        "fact_keys": ["deposit_amount"],
        "open_questions": [],
        "summary": "Summary",
        "file_ids": [],
        "excerpt_ids": [],
    }
    pkg_hash = consultations.compute_package_hash(
        matter_id="m_1",
        recipient_agent_id="ag_1",
        purpose="consultation_request",
        facts=brief["facts"],
        open_questions=[],
        file_ids=[],
        excerpt_ids=[],
        summary="Summary",
    )
    pkg = ConsultationPackage(
        id="pkg_1",
        owner_user_id="u_1",
        matter_id="m_1",
        recipient_agent_id="ag_1",
        client_request_id="req_1",
        purpose="consultation_request",
        fields=["facts"],
        brief=brief,
        package_hash=pkg_hash,
        state=PKG_APPROVED,
        revision=2,
        created_at=now - timedelta(hours=1),
    )
    outbox = OutboxEvent(
        id="ob_1",
        task_id=None,
        type=consultations.OUTBOX_TYPE_CONSULTATION_DELIVER,
        payload=json.dumps({"package_id": "pkg_1", "package_hash": pkg_hash, "revision": 2}),
        idempotency_key="consultation_deliver:pkg_1:r2",
        payload_hash="c" * 64,
        status="pending",
        attempts=0,
    )
    agent = SimpleNamespace(id="ag_1", status="active")

    # 1. Closed gate cancels delivery and creates no inbox item.
    session_blocked = _FakeSession(
        gets={(notifications.AgentIdentity, "ag_1"): agent},
        execute_results=[_ScalarResult([outbox]), _ScalarResult([pkg])],
    )
    with (
        patch(
            "app.services.consultations.task_service.database_time",
            new=AsyncMock(return_value=now),
        ),
        patch(
            "app.services.consultations.prepare_private_brief",
            new=AsyncMock(return_value=brief),
        ),
        patch(
            "app.services.consultations.screening.evaluate_gate",
            new=AsyncMock(
                return_value=screening.GateDecision(
                    allowed=False, screening_ok=False, consent_ok=False, reasons=("expired",)
                )
            ),
        ),
    ):
        res_blocked = await consultations.deliver_consultation_via_outbox(
            session_blocked, outbox_event_id="ob_1"
        )
    assert res_blocked["outcome"] == "cancelled"
    assert res_blocked["reason"] == "gate_closed_at_delivery"
    assert not any(isinstance(o, ConsultationInboxItem) for o in session_blocked.added)

    # 2. Open gate delivers once, records receipt, notifies, creates zero booking/engagement.
    outbox.status = "pending"
    session_ok = _FakeSession(
        gets={(notifications.AgentIdentity, "ag_1"): agent},
        execute_results=[
            _ScalarResult([outbox]),
            _ScalarResult([pkg]),
            _ScalarResult([]),  # existing ConsultationInboxItem check
        ],
    )
    notify_agent = AsyncMock(return_value=[])
    notify_client = AsyncMock()
    with (
        patch(
            "app.services.consultations.task_service.database_time",
            new=AsyncMock(return_value=now),
        ),
        patch(
            "app.services.consultations.prepare_private_brief",
            new=AsyncMock(return_value=brief),
        ),
        patch(
            "app.services.consultations.screening.evaluate_gate",
            new=AsyncMock(
                return_value=screening.GateDecision(
                    allowed=True, screening_ok=True, consent_ok=True
                )
            ),
        ),
        patch("app.services.consultations.notifications.notify_agent_principals", new=notify_agent),
        patch("app.services.consultations.notifications.create_notification", new=notify_client),
    ):
        res_ok = await consultations.deliver_consultation_via_outbox(
            session_ok, outbox_event_id="ob_1"
        )
    assert res_ok["outcome"] == "delivered"
    assert res_ok["receipt"]["is_booking"] is False
    assert res_ok["receipt"]["is_engagement"] is False
    assert outbox.status == "delivered"
    assert pkg.state == PKG_DELIVERED
    notify_agent.assert_awaited_once()
    notify_client.assert_awaited_once()


@pytest.mark.asyncio
async def test_task_5_5_decide_consultation_enforces_perm_review_and_emits_notification():
    now = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)
    pkg_hash = "d" * 64
    item = ConsultationInboxItem(
        id="inb_1",
        package_id="pkg_1",
        recipient_agent_id="ag_1",
        matter_id="m_1",
        package_hash=pkg_hash,
        package_revision=2,
        approved_payload={"facts": []},
        state="pending",
        delivered_at=now - timedelta(minutes=5),
        delivery_receipt_hash="e" * 64,
    )
    pkg = ConsultationPackage(
        id="pkg_1",
        owner_user_id="u_client",
        matter_id="m_1",
        recipient_agent_id="ag_1",
        client_request_id="req_1",
        purpose="consultation_request",
        fields=[],
        brief={"facts": []},
        package_hash=pkg_hash,
        state=PKG_DELIVERED,
        revision=3,
    )
    agent = SimpleNamespace(id="ag_1", status="active", display_name="Harbour Law")
    owner = SimpleNamespace(id="u_client")
    matter = SimpleNamespace(id="m_1", status="open")

    # Unauthorized caller -> 404 (ConsultationAccessError).
    session_unauth = _FakeSession(
        gets={(notifications.AgentIdentity, "ag_1"): agent},
        execute_results=[_ScalarResult([item])],
    )
    with patch("app.services.consultations.can_act_for_agent", new=AsyncMock(return_value=False)):
        with pytest.raises(consultations.ConsultationAccessError):
            await consultations.decide_consultation(
                session_unauth,
                user_id="u_stranger",
                inbox_id="inb_1",
                decision="accept",
                operation_id="op_1",
                expected_hash=pkg_hash,
                expected_revision=2,
            )

    # Authorized professional accepts request -> accepted_request, not booking/engagement.
    session_ok = _FakeSession(
        gets={
            (notifications.AgentIdentity, "ag_1"): agent,
            (consultations.User, "u_client"): owner,
            (consultations.Inquiry, "m_1"): matter,
        },
        execute_results=[
            _ScalarResult([item]),
            _ScalarResult([pkg]),
            _ScalarResult([]),  # _replayed_event
            _ScalarResult([]),  # _safe_recipient_name config query
        ],
    )
    add_turn = AsyncMock()
    notify_client = AsyncMock()
    with (
        patch("app.services.consultations.can_act_for_agent", new=AsyncMock(return_value=True)),
        patch(
            "app.services.consultations.task_service.database_time",
            new=AsyncMock(return_value=now),
        ),
        patch("app.services.consultations.inquiry_svc.add_turn", new=add_turn),
        patch("app.services.consultations.notifications.create_notification", new=notify_client),
    ):
        res = await consultations.decide_consultation(
            session_ok,
            user_id="u_pro",
            inbox_id="inb_1",
            decision="accept",
            operation_id="op_accept_1",
            expected_hash=pkg_hash,
            expected_revision=2,
            reason_code="available_for_consultation",
        )
    assert res["state"] == PKG_ACCEPTED
    assert res["is_booking"] is False
    assert res["is_engagement"] is False
    add_turn.assert_awaited_once()
    notify_client.assert_awaited_once()


@pytest.mark.asyncio
async def test_task_5_7_invalidation_and_expiry_never_approve_or_deliver():
    now = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)
    outbox = OutboxEvent(
        id="ob_2",
        task_id=None,
        type=consultations.OUTBOX_TYPE_CONSULTATION_DELIVER,
        payload="{}",
        idempotency_key="k2",
        payload_hash="f" * 64,
        status="pending",
    )
    pkg = ConsultationPackage(
        id="pkg_2",
        owner_user_id="u_1",
        matter_id="m_1",
        recipient_agent_id="ag_1",
        client_request_id="req_2",
        purpose="consultation_request",
        fields=[],
        brief={"facts": []},
        package_hash="1" * 64,
        state=PKG_APPROVED,
        revision=2,
        outbox_event_id="ob_2",
        created_at=now - timedelta(days=20),
    )
    session = _FakeSession(
        gets={(OutboxEvent, "ob_2"): outbox},
        execute_results=[_ScalarResult([pkg])],
    )
    count = await consultations.invalidate_for_matter_change(session, matter_id="m_1")
    assert count == 1
    assert pkg.state == PKG_INVALIDATED
    assert outbox.status == "cancelled"

    pkg_old = ConsultationPackage(
        id="pkg_3",
        owner_user_id="u_1",
        matter_id="m_1",
        recipient_agent_id="ag_1",
        client_request_id="req_3",
        purpose="consultation_request",
        fields=[],
        brief={"facts": []},
        package_hash="2" * 64,
        state=PKG_DRAFT,
        revision=1,
        created_at=now - timedelta(days=30),
    )
    session_exp = _FakeSession(execute_results=[_ScalarResult([pkg_old])])
    with patch(
        "app.services.consultations.task_service.database_time",
        new=AsyncMock(return_value=now),
    ):
        expired = await consultations.expire_due_consultations(session_exp)
    assert expired == 1
    assert pkg_old.state == PKG_EXPIRED


def test_task_5_8_capability_report_consultations_entry():
    s_blocked = Settings(worker_dispatch_mode="none")
    rep_blocked = capability_report(s_blocked)["capabilities"]["consultations"]
    assert rep_blocked["state"] == "blocked"
    assert rep_blocked["live_access"] == NOT_VERIFIED
    assert rep_blocked["calendar_booking"] == "deferred"
    assert rep_blocked["email_notices"] == "not_built"

    s_conf = Settings(
        worker_dispatch_mode="cloud_tasks",
        gcp_project_id="proj-1",
        cloud_tasks_location="europe-west1",
        cloud_tasks_queue="q-1",
        worker_service_url="https://worker.example.invalid",
        worker_tasks_service_account="tasks@proj-1.iam.gserviceaccount.com",
    )
    rep_conf = capability_report(s_conf)["capabilities"]["consultations"]
    assert rep_conf["state"] == "configured"
    assert rep_conf["live_access"] == NOT_VERIFIED


def test_task_5_9_http_validation_error_never_echoes_private_text():
    fake_session = _FakeSession()

    async def _override_session():
        yield fake_session

    app.dependency_overrides[get_principal] = lambda: Principal(
        user_id="u_1", auth_subject="sub_1"
    )
    app.dependency_overrides[get_session] = _override_session
    try:
        client = TestClient(app)
        resp = client.post(
            "/v1/inquiries/m_1/consultation-packages/preview",
            json={"unexpected_field": "TOP_SECRET_CLIENT_FACT"},
        )
        assert resp.status_code == 422
        assert "TOP_SECRET_CLIENT_FACT" not in resp.text
    finally:
        app.dependency_overrides.clear()
