"""Comprehensive tests for P0 runtime, worker, outbox, notifications, API, and local-dev fixes.

Covers:
1. P0.1: `held_request_release` outbox handler in `process_outbox_request` + `/tasks/reconcile`,
   post-commit `dispatch_outbox` wake in `decide_screening` & `create_substantive_consent`,
   and owner-only `GET /v1/inquiries/{matter_id}/held-requests`.
2. P0.2: `OBJ_REFERRAL` & `OBJ_BILLING` notification object types, Alembic migration
   `d1e5b7c8a905 -> c9f3a6d4e204` upgrade/downgrade round-trip, referral notifications
   reaching professionals via `GET /v1/notifications`, and content-free billing notifications.
3. P0.3: Worker `GET /health`, `/tasks/reconcile` passes (`expire_overdue_unpaid_invoices`,
   `expire_overdue_quotes`, `reconcile_matter_deletion`), and `workers/run.py` outbox drain.
4. P1.2/P1.6: `AccountView.is_operator` on `GET /v1/account` and owner-only
   `GET /v1/inquiries/{matter_id}/mandates`.
5. Polish.1/2/3: `Referrer-Policy` & `X-Frame-Options` response headers,
   `(".env", ".env.local")` non-production loading, and dev-only idempotent
   `scripts/seed_local_dev.py`.
"""
from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session
from starlette.responses import JSONResponse

from app.core.config import Settings, get_settings
from app.core.response_headers import PrivateResponseHeaders
from app.db import session as db_session
from app.documents import jobs as document_jobs
from app.documents.settings import DocumentSettings
from app.llm.factory import get_provider
from app.llm.mock_provider import MockProvider
from app.main import create_app
from app.models.billing import (
    INVOICE_VOID,
    QUOTE_EXPIRED,
    Invoice,
    Quote,
    QuoteRevision,
)
from app.models.connection import ProfessionalConnection
from app.models.documents import PrivateDocument, PrivateDocumentVersion
from app.models.durable import OutboxEvent, ProcessingJob
from app.models.identity import AgentIdentity, User
from app.models.inquiry import Fact
from app.models.matter_lifecycle import MatterDeletionRequest
from app.models.network import AgentMessage, NetworkThread
from app.models.notification import (
    OBJ_BILLING,
    OBJ_REFERRAL,
    InAppNotification,
)
from app.models.screening import HeldRequest
from app.services import (
    billing as billing_svc,
)
from app.services import (
    consultations as consultations_svc,
)
from app.services import (
    held_requests as held_svc,
)
from app.services import (
    inquiry_service,
    matter_lifecycle,
    professional_service,
)
from app.services import (
    referrals as referrals_svc,
)
from app.services import (
    screening as screening_svc,
)
from app.workers import dispatch as dispatch_svc
from app.workers import run as worker_run
from app.workers.auth import InvokerVerifier, mint_dev_invoker_token
from app.workers.service import create_worker_app, get_invoker_verifier
from scripts.seed_local_dev import seed_local_dev
from tests.conftest import (
    auth_headers,
    clear_screening,
    grant_test_mandate,
    personal_agent,
    published_professional,
    requires_pg,
)
from tests.test_step_migration import migrated_schema as migrated_schema

AUDIENCE = "https://recourse-worker-p0.test"
TASKS_SA = "tasks-p0@proj.iam.gserviceaccount.com"
SCHEDULER_SA = "scheduler-p0@proj.iam.gserviceaccount.com"
WORKER_SECRET = "worker-dev-only-secret-p0-tests-0001"  # noqa: S105


class _RecordingDispatcher:
    mode = "recording"

    def __init__(self) -> None:
        self.wakes: list[dispatch_svc.Wake | dispatch_svc.OutboxWake] = []

    async def dispatch(self, wake: dispatch_svc.Wake | dispatch_svc.OutboxWake) -> str:
        self.wakes.append(wake)
        return "created"


class _MemoryStorage:
    backend = "local"

    def __init__(self, refs: dict[str, bytes] | None = None) -> None:
        self.blobs: dict[str, bytes] = dict(refs or {})
        self.deleted: list[str] = []

    async def put(self, key: str, data: bytes, *, content_type: str) -> str:
        self.blobs[key] = data
        return key

    async def get(self, key: str) -> bytes:
        return self.blobs[key]

    async def delete(self, key: str) -> None:
        self.deleted.append(key)
        self.blobs.pop(key, None)


def _worker_auth(**kw: Any) -> dict[str, str]:
    return {"Authorization": f"Bearer {mint_dev_invoker_token(get_settings(), **kw)}"}


def _configure_worker_env(monkeypatch: pytest.MonkeyPatch, **extra: str) -> None:
    base = {
        "WORKER_OIDC_AUDIENCE": AUDIENCE,
        "WORKER_SERVICE_URL": "http://worker.test",
        "WORKER_TASKS_SERVICE_ACCOUNT": TASKS_SA,
        "WORKER_INVOKER_SERVICE_ACCOUNTS": f"{TASKS_SA},{SCHEDULER_SA}",
        "WORKER_DEV_AUTH_SECRET": WORKER_SECRET,
        "AUTONOMOUS_RELEASE_ENABLED": "true",
    }
    base.update(extra)
    for k, v in base.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()


async def _make_clients(
    session: AsyncSession, dispatcher: _RecordingDispatcher
) -> tuple[FastAPI, FastAPI, async_sessionmaker[AsyncSession]]:
    maker = async_sessionmaker(session.bind, expire_on_commit=False, class_=AsyncSession)

    async def _session_dep():
        async with maker() as s:
            yield s

    api = create_app()
    api.dependency_overrides[db_session.get_session] = _session_dep
    api.dependency_overrides[get_provider] = lambda: MockProvider()
    api.dependency_overrides[dispatch_svc.get_dispatcher] = lambda: dispatcher

    worker = create_worker_app()
    worker.dependency_overrides[db_session.get_session] = _session_dep
    worker.dependency_overrides[get_provider] = lambda: MockProvider()
    worker.dependency_overrides[get_invoker_verifier] = lambda: InvokerVerifier(get_settings())
    worker.dependency_overrides[dispatch_svc.get_dispatcher] = lambda: dispatcher
    return api, worker, maker


# --- Polish.1: Security response headers ------------------------------------


@pytest.mark.asyncio
async def test_response_headers_include_referrer_policy_and_frame_options() -> None:
    app = FastAPI()
    app.add_middleware(PrivateResponseHeaders)

    @app.get("/v1/private")
    async def private_route():
        return JSONResponse({"ok": True})

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/v1/private")
    assert res.status_code == 200
    assert res.headers["Cache-Control"] == "no-store, private"
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["Referrer-Policy"] == "no-referrer"
    assert res.headers["X-Frame-Options"] == "DENY"


# --- Polish.2: Non-production (.env, .env.local) config loading -------------


def test_settings_load_env_local_in_non_production_and_ignore_in_production(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".env").write_text(
        "LOG_LEVEL=WARNING\n"
        "PUBLIC_APP_URL=https://from-dotenv.local\n"
        "DOCUMENTS_MAX_PAGES_PER_FILE=42\n",
        encoding="utf-8",
    )
    (tmp_path / ".env.local").write_text(
        "PUBLIC_APP_URL=https://from-dotenv-local.local\n"
        "DOCUMENTS_MAX_PAGES_PER_FILE=77\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("RECOURSE_DISABLE_ENV_FILE", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.delenv("PUBLIC_APP_URL", raising=False)
    monkeypatch.delenv("DOCUMENTS_MAX_PAGES_PER_FILE", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "development")

    dev_settings = Settings()
    assert dev_settings.log_level == "WARNING"
    assert dev_settings.public_app_url == "https://from-dotenv-local.local"
    assert DocumentSettings().max_pages_per_file == 77

    # Explicit OS env var still beats `.env.local`.
    monkeypatch.setenv("PUBLIC_APP_URL", "https://from-os-env.local")
    assert Settings().public_app_url == "https://from-os-env.local"
    monkeypatch.delenv("PUBLIC_APP_URL", raising=False)

    # In production, neither `.env` nor `.env.local` is loaded.
    monkeypatch.setenv("ENVIRONMENT", "production")
    prod_settings = Settings()
    assert prod_settings.public_app_url == ""
    assert prod_settings.log_level == "INFO"
    assert DocumentSettings().max_pages_per_file == 100


# --- Alembic chain & migration round-trip -----------------------------------


def test_alembic_single_head_is_e8b1d4f2c703_on_b7d3e5f1a204() -> None:
    backend_dir = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "app/db/migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert script.get_heads() == ["e8b1d4f2c703"]
    history = script.get_revision("e8b1d4f2c703")
    assert history is not None and history.down_revision == "c3f8a1d6e472"
    decisions = script.get_revision("c3f8a1d6e472")
    assert decisions is not None and decisions.down_revision == "a6c4e2f8b915"
    titles = script.get_revision("a6c4e2f8b915")
    assert titles is not None and titles.down_revision == "d4e2a7c9b513"
    document_work = script.get_revision("d4e2a7c9b513")
    assert document_work is not None and document_work.down_revision == "e5b9a3c4d812"
    person_handles = script.get_revision("e5b9a3c4d812")
    assert person_handles is not None
    assert person_handles.down_revision == "b7d3e5f1a204"
    outputs = script.get_revision("b7d3e5f1a204")
    assert outputs is not None
    assert outputs.down_revision == "c2e7b4a91f38"
    las = script.get_revision("c2e7b4a91f38")
    assert las is not None
    assert las.down_revision == "8a4c6e1f2d90"
    rq = script.get_revision("8a4c6e1f2d90")
    assert rq is not None
    assert rq.down_revision == "f3b9d2a6c815"
    runs = script.get_revision("f3b9d2a6c815")
    assert runs is not None
    assert runs.down_revision == "5d1f0c3a9b27"
    coverage = script.get_revision("5d1f0c3a9b27")
    assert coverage is not None
    assert coverage.down_revision == "7eb1c93c7802"
    translations = script.get_revision("7eb1c93c7802")
    assert translations is not None
    assert translations.down_revision == "c4e8b2f71a90"
    versions = script.get_revision("c4e8b2f71a90")
    assert versions is not None
    assert versions.down_revision == "a9d3e61c27f5"
    erase = script.get_revision("a9d3e61c27f5")
    assert erase is not None
    assert erase.down_revision == "f2c7a9e4b318"
    shape = script.get_revision("f2c7a9e4b318")
    assert shape is not None
    assert shape.down_revision == "d4aa23691200"
    guest = script.get_revision("d4aa23691200")
    assert guest is not None
    assert guest.down_revision == "b4f1c8e2a7d3"
    rev = script.get_revision("b4f1c8e2a7d3")
    assert rev is not None
    assert rev.down_revision == "e7a2c9d41f30"
    appearance = script.get_revision("e7a2c9d41f30")
    assert appearance is not None
    assert appearance.down_revision == "d1e5b7c8a905"
    notifications = script.get_revision("d1e5b7c8a905")
    assert notifications is not None
    assert notifications.down_revision == "c9f3a6d4e204"


@requires_pg
def test_alembic_notification_types_migration_roundtrip(request: pytest.FixtureRequest) -> None:
    engine, migrate = request.getfixturevalue("migrated_schema")
    migrate("upgrade", "head")

    with Session(engine) as s:
        uid = "u_mig_" + uuid.uuid4().hex[:8]
        s.execute(
            text(
                "INSERT INTO users (id, auth_subject, display_name, preferred_language) "
                "VALUES (:id, :sub, 'Mig User', 'en')"
            ),
            {"id": uid, "sub": uid},
        )
        s.execute(
            text(
                "INSERT INTO in_app_notifications "
                "(id, principal_id, notification_type, object_type, object_id, "
                "status_code, dedup_key) "
                "VALUES (:id, :pid, 'consultation_update', 'referral', 'ref_1', "
                "'referral_accepted', :dk)"
            ),
            {"id": "n_ref_" + uuid.uuid4().hex[:8], "pid": uid, "dk": "dk_ref_" + uuid.uuid4().hex},
        )
        s.execute(
            text(
                "INSERT INTO in_app_notifications "
                "(id, principal_id, notification_type, object_type, object_id, "
                "status_code, dedup_key) "
                "VALUES (:id, :pid, 'consultation_update', 'billing', 'bill_1', "
                "'quote_sent', :dk)"
            ),
            {"id": "n_bil_" + uuid.uuid4().hex[:8], "pid": uid, "dk": "dk_bil_" + uuid.uuid4().hex},
        )
        s.commit()

    migrate("downgrade", "c9f3a6d4e204")
    with Session(engine) as s:
        with pytest.raises(IntegrityError):
            s.execute(
                text(
                    "INSERT INTO in_app_notifications "
                    "(id, principal_id, notification_type, object_type, object_id, "
                    "status_code, dedup_key) "
                    "VALUES (:id, :pid, 'consultation_update', 'referral', 'ref_2', "
                    "'referral_accepted', :dk)"
                ),
                {
                    "id": "n_bad_" + uuid.uuid4().hex[:8],
                    "pid": uid,
                    "dk": "dk_bad_" + uuid.uuid4().hex,
                },
            )
            s.commit()
        s.rollback()

    migrate("upgrade", "head")


# --- P0.1: held_request_release outbox handler + post-commit wake + listing -


@requires_pg
@pytest.mark.asyncio
async def test_p01_held_request_release_wake_outbox_and_reconcile(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_worker_env(monkeypatch)
    dispatcher = _RecordingDispatcher()
    api, worker, maker = await _make_clients(session, dispatcher)

    pa = await personal_agent(session)
    client_user = await session.get(User, pa.owner_user_id)
    assert client_user is not None
    stranger = User(auth_subject="stranger_" + uuid.uuid4().hex, display_name="Stranger")
    session.add(stranger)
    await session.flush()

    lawyer, prof_agent, _profile, _cfg = await published_professional(
        session,
        action_modes={"service_query": "automatic"},
        jurisdictions=("england_and_wales",),
    )
    matter, mandate = await grant_test_mandate(
        session,
        personal_agent=pa,
        recipients=[prof_agent],
        message_types=("service_query",),
        shareable=("jurisdiction", "claim_summary"),
        facts={"jurisdiction": "england_and_wales", "claim_summary": "Unpaid invoice"},
        question="Can you review this claim?",
        screened=False,
    )
    matter.jurisdiction = "england_and_wales"
    matter.topic = "contract"
    thread = NetworkThread(
        initiator_agent_id=pa.id, recipient_agent_id=prof_agent.id, matter_id=matter.id
    )
    session.add(thread)
    await session.flush()

    held1, created1 = await held_svc.quarantine_held_request(
        session,
        owner_user_id=client_user.id,
        sender_agent_id=pa.id,
        recipient_agent_id=prof_agent.id,
        matter_id=matter.id,
        thread_id=thread.id,
        client_message_id="cid-held-1",
        mandate_id=mandate.id,
        message_type="service_query",
        purpose="case_review",
        payload={"question": "Can you review?", "facts": {"claim_summary": "Unpaid invoice"}},
        fact_keys=["claim_summary"],
    )
    await session.commit()
    assert created1 is True

    async with (
        AsyncClient(transport=ASGITransport(app=api), base_url="http://api.test") as api_c,
        AsyncClient(transport=ASGITransport(app=worker), base_url="http://worker.test") as w_c,
    ):
        # Owner-only GET /v1/inquiries/{matter_id}/held-requests
        list_ok = await api_c.get(
            f"/v1/inquiries/{matter.id}/held-requests",
            headers=auth_headers(client_user.auth_subject),
        )
        assert list_ok.status_code == 200, list_ok.text
        items = list_ok.json()["held_requests"]
        assert len(items) == 1
        assert items[0]["id"] == held1.id
        assert items[0]["state"] == "held"
        assert items[0]["purpose"] == "case_review"

        list_stranger = await api_c.get(
            f"/v1/inquiries/{matter.id}/held-requests",
            headers=auth_headers(stranger.auth_subject),
        )
        assert list_stranger.status_code == 404

        # Request screening, clear via decide_screening, then grant substantive consent.
        parties = [
            {"name": "Client Person", "role": "client"},
            {"name": "Counterparty Ltd", "role": "counterparty"},
        ]
        prev = await api_c.post(
            f"/v1/inquiries/{matter.id}/conflict-screenings/preview",
            headers=auth_headers(client_user.auth_subject),
            json={"recipient_agent_id": prof_agent.id, "parties": parties},
        )
        assert prev.status_code == 200, prev.text
        req_scr = await api_c.post(
            f"/v1/inquiries/{matter.id}/conflict-screenings",
            headers=auth_headers(client_user.auth_subject),
            json={
                "recipient_agent_id": prof_agent.id,
                "parties": parties,
                "client_request_id": "scr-p01-1",
                "package_hash": prev.json()["package_hash"],
            },
        )
        assert req_scr.status_code == 201, req_scr.text
        scr_id = req_scr.json()["id"]
        scr_rev = req_scr.json()["revision"]

        start_dec = await api_c.post(
            f"/v1/conflict-screenings/{scr_id}/decisions",
            headers=auth_headers(lawyer.auth_subject),
            json={
                "operation_id": "op-start-1",
                "expected_revision": scr_rev,
                "decision": "start_review",
            },
        )
        assert start_dec.status_code == 200, start_dec.text
        in_review_rev = start_dec.json()["revision"]

        dec = await api_c.post(
            f"/v1/conflict-screenings/{scr_id}/decisions",
            headers=auth_headers(lawyer.auth_subject),
            json={
                "operation_id": "op-clear-1",
                "expected_revision": in_review_rev,
                "decision": "clear",
                "reason_code": "no_conflict_found",
                "valid_days": 30,
            },
        )
        assert dec.status_code == 200, dec.text
        cleared_rev = dec.json()["revision"]

        c_prev = await api_c.post(
            f"/v1/inquiries/{matter.id}/substantive-consents/preview",
            headers=auth_headers(client_user.auth_subject),
            json={
                "recipient_agent_id": prof_agent.id,
                "purpose": "case_review",
                "fact_keys": ["claim_summary"],
            },
        )
        assert c_prev.status_code == 200, c_prev.text
        c_create = await api_c.post(
            f"/v1/inquiries/{matter.id}/substantive-consents",
            headers=auth_headers(client_user.auth_subject),
            json={
                "recipient_agent_id": prof_agent.id,
                "screening_id": scr_id,
                "screening_revision": cleared_rev,
                "purpose": "case_review",
                "fact_keys": ["claim_summary"],
                "package_hash": c_prev.json()["package_hash"],
            },
        )
        assert c_create.status_code == 201, c_create.text

        # Post-commit wake must have been dispatched for the queued held_request_release outbox row.
        outbox_wakes = [w for w in dispatcher.wakes if isinstance(w, dispatch_svc.OutboxWake)]
        assert len(outbox_wakes) == 1
        outbox_event_id = outbox_wakes[0].event_id

        # Worker processes the held_request_release outbox event and wakes the new ProcessingJob.
        dispatcher.wakes.clear()
        proc_res = await w_c.post(
            "/tasks/process-outbox",
            headers=_worker_auth(),
            json={"event_id": outbox_event_id},
        )
        assert proc_res.status_code == 200, proc_res.text
        proc_body = proc_res.json()
        assert proc_body["result"] == "released"
        assert proc_body["held_request_id"] == held1.id
        assert proc_body["job_id"] is not None
        assert proc_body["dispatch_outcome"] == "dispatched"

        job_wakes = [w for w in dispatcher.wakes if isinstance(w, dispatch_svc.Wake)]
        assert len(job_wakes) == 1
        assert job_wakes[0].job_id == proc_body["job_id"]

        async with maker() as check_s:
            ev = await check_s.get(OutboxEvent, outbox_event_id)
            hr = await check_s.get(HeldRequest, held1.id)
            assert ev is not None and ev.status == "delivered"
            assert hr is not None and hr.state == "released" and hr.released_message_id is not None

        # Second held request released via `/tasks/reconcile` sweep (no API wake).
        async with maker() as s2:
            held2, _ = await held_svc.quarantine_held_request(
                s2,
                owner_user_id=client_user.id,
                sender_agent_id=pa.id,
                recipient_agent_id=prof_agent.id,
                matter_id=matter.id,
                thread_id=thread.id,
                client_message_id="cid-held-2",
                mandate_id=mandate.id,
                message_type="service_query",
                purpose="case_review",
                payload={
                    "question": "Second question",
                    "facts": {"claim_summary": "Unpaid invoice"},
                },
                fact_keys=["claim_summary"],
            )
            await s2.commit()

        dispatcher.wakes.clear()
        rec_res = await w_c.post(
            "/tasks/reconcile", headers=_worker_auth(email=SCHEDULER_SA)
        )
        assert rec_res.status_code == 200, rec_res.text
        rec_body = rec_res.json()
        assert rec_body["held_requests"]["intents_emitted"] >= 1
        assert rec_body["held_request_releases"]["released"] == 1
        assert rec_body["held_request_releases"]["jobs_dispatched"] == 1

        async with maker() as check_s2:
            hr2 = await check_s2.get(HeldRequest, held2.id)
            assert hr2 is not None and hr2.state == "released"
            assert hr2.release_outbox_id is not None
            ev2 = await check_s2.get(OutboxEvent, hr2.release_outbox_id)
            assert ev2 is not None and ev2.status == "delivered"

    get_settings.cache_clear()


# --- P0.2: Referral & Billing in-app notifications --------------------------


@requires_pg
@pytest.mark.asyncio
async def test_p02_referral_and_billing_notifications_end_to_end(
    session: AsyncSession,
) -> None:
    dispatcher = _RecordingDispatcher()
    api, _worker, _maker = await _make_clients(session, dispatcher)

    client_user = User(
        auth_subject="p02_client_" + uuid.uuid4().hex, display_name="Secret Client Ada"
    )
    stranger = User(auth_subject="p02_stranger_" + uuid.uuid4().hex, display_name="Nosy Outsider")
    session.add_all([client_user, stranger])
    await session.flush()

    matter = await inquiry_service.create_inquiry(
        session, owner_user_id=client_user.id, topic="Confidential Dismissal", jurisdiction="uk"
    )
    session.add(
        Fact(
            inquiry_id=matter.id,
            key="salary",
            value="GBP 185,000 Secret Salary",
            origin="user_assertion",
            confirmation_state="confirmed",
        )
    )

    lawyer_a, agent_a, profile_a, _ = await published_professional(
        session, action_modes={"service_query": "human_required"}
    )
    lawyer_b, agent_b, profile_b, _ = await published_professional(
        session, action_modes={"service_query": "human_required"}
    )

    # Establish authorised matter link for A and accepted connection A <-> B.
    pa_client = AgentIdentity(
        agent_type="personal", owner_user_id=client_user.id, display_name="Client PA"
    )
    session.add(pa_client)
    await session.flush()
    session.add(
        NetworkThread(
            initiator_agent_id=pa_client.id, recipient_agent_id=agent_a.id, matter_id=matter.id
        )
    )
    pair = sorted((profile_a.id, profile_b.id))
    session.add(
        ProfessionalConnection(
            profile_a_id=pair[0],
            profile_b_id=pair[1],
            requested_by_profile_id=profile_a.id,
            state="accepted",
        )
    )
    await billing_svc.upsert_billing_settings(
        session,
        agent_id=agent_a.id,
        user_id=lawyer_a.id,
        enabled=True,
        payment_instructions="Pay directly by bank transfer.",
        terms_version="v1",
        default_terms="Fixed fee terms.",
        default_cancellation_terms="Cancel before start.",
        default_due_days=14,
    )
    await session.commit()

    # 1. Referral lifecycle -> verify OBJ_REFERRAL notifications for client, A, and B.
    ref = await referrals_svc.create_referral(
        session,
        user_id=lawyer_a.id,
        referring_profile_id=profile_a.id,
        receiving_profile_id=profile_b.id,
        matter_id=matter.id,
        fact_keys=["salary"],
        summary="Confidential summary of dismissal",
        reason="specialist_conflict_cover",
        idempotency_key="ref-p02-1",
    )
    await session.commit()

    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://api.test") as http:
        # Before client approval: client sees referral_pending_client; B sees ZERO!
        c_n1 = (
            await http.get("/v1/notifications", headers=auth_headers(client_user.auth_subject))
        ).json()
        assert any(
            n["object_type"] == OBJ_REFERRAL
            and n["object_id"] == ref["id"]
            and n["status_code"] == "referral_pending_client"
            and n["matter_id"] == matter.id
            for n in c_n1["notifications"]
        )
        b_n0 = (
            await http.get("/v1/notifications", headers=auth_headers(lawyer_b.auth_subject))
        ).json()
        assert b_n0["notifications"] == []

        # Client approves -> B NOW receives referral_awaiting_lawyer in GET /v1/notifications!
        await referrals_svc.client_approve(
            session,
            user_id=client_user.id,
            referral_id=ref["id"],
            package_hash=ref["package_hash"],
            expected_revision=1,
            operation_id="op-approve-ref-1",
        )
        await session.commit()

        b_n1 = (
            await http.get("/v1/notifications", headers=auth_headers(lawyer_b.auth_subject))
        ).json()
        assert any(
            n["object_type"] == OBJ_REFERRAL
            and n["object_id"] == ref["id"]
            and n["status_code"] == "referral_awaiting_lawyer"
            and n["matter_id"] is None
            for n in b_n1["notifications"]
        )

        # B accepts -> both client and referring lawyer A see referral_accepted!
        await referrals_svc.decide_referral(
            session,
            user_id=lawyer_b.id,
            referral_id=ref["id"],
            decision="accept",
            expected_revision=2,
            expected_hash=ref["package_hash"],
            reason_code="available_to_assist",
            operation_id="op-accept-ref-1",
        )
        await session.commit()

        a_n1 = (
            await http.get("/v1/notifications", headers=auth_headers(lawyer_a.auth_subject))
        ).json()
        assert any(
            n["object_type"] == OBJ_REFERRAL
            and n["object_id"] == ref["id"]
            and n["status_code"] == "referral_accepted"
            and n["matter_id"] is None
            for n in a_n1["notifications"]
        )
        c_n2 = (
            await http.get("/v1/notifications", headers=auth_headers(client_user.auth_subject))
        ).json()
        assert any(
            n["object_type"] == OBJ_REFERRAL
            and n["object_id"] == ref["id"]
            and n["status_code"] == "referral_accepted"
            and n["matter_id"] == matter.id
            for n in c_n2["notifications"]
        )

        # 2. Billing lifecycle -> quote sent, declined, accepted/issued, paid, disputed.
        expires = datetime.now(UTC) + timedelta(days=7)
        q_decline, _ = await billing_svc.create_quote(
            session,
            matter_id=matter.id,
            payee_agent_id=agent_a.id,
            user_id=lawyer_a.id,
            quoted_work_title="Fixed Fee Initial Assessment",
            quoted_work_description="Written review of core terms.",
            inclusions=["Written summary"],
            exclusions=["Litigation"],
            total_minor=45000,
            currency="GBP",
            tax_lines=[],
            terms="Standard fixed fee.",
            terms_version="v1",
            cancellation_terms="Cancel before work starts.",
            payment_due_days=14,
            expires_at=expires,
            operation_id="op-qd-create",
        )
        await billing_svc.approve_quote(
            session,
            quote_id=q_decline.id,
            user_id=lawyer_a.id,
            expected_revision=1,
            expected_quote_hash=q_decline.current_hash,
            operation_id="op-qd-approve",
            send_immediately=False,
        )
        await billing_svc.send_quote(
            session, quote_id=q_decline.id, user_id=lawyer_a.id, operation_id="op-qd-send"
        )
        await billing_svc.decline_quote(
            session,
            quote_id=q_decline.id,
            user_id=client_user.id,
            expected_revision=1,
            expected_quote_hash=q_decline.current_hash,
            operation_id="op-qd-decline",
        )

        q_accept, _ = await billing_svc.create_quote(
            session,
            matter_id=matter.id,
            payee_agent_id=agent_a.id,
            user_id=lawyer_a.id,
            quoted_work_title="Fixed Fee Contract Review",
            quoted_work_description="Full review of agreement.",
            inclusions=["Redline markup"],
            exclusions=["Court representation"],
            total_minor=125000,
            currency="GBP",
            tax_lines=[],
            terms="Standard fixed fee.",
            terms_version="v1",
            cancellation_terms="Cancel before work starts.",
            payment_due_days=14,
            expires_at=expires,
            operation_id="op-qa-create",
        )
        await billing_svc.approve_quote(
            session,
            quote_id=q_accept.id,
            user_id=lawyer_a.id,
            expected_revision=1,
            expected_quote_hash=q_accept.current_hash,
            operation_id="op-qa-approve",
            send_immediately=True,
        )
        _, _, invoice = await billing_svc.accept_quote(
            session,
            quote_id=q_accept.id,
            user_id=client_user.id,
            expected_revision=1,
            expected_quote_hash=q_accept.current_hash,
            operation_id="op-qa-accept",
        )
        await billing_svc.confirm_payment(
            session,
            invoice_id=invoice.id,
            user_id=lawyer_a.id,
            amount_minor=125000,
            currency="GBP",
            payment_reference="BANK-REF-001",
            operation_id="op-pay-1",
        )
        await billing_svc.open_dispute(
            session,
            invoice_id=invoice.id,
            user_id=client_user.id,
            reason="Question on scope item",
            operation_id="op-disp-1",
        )
        await session.commit()

        c_billing = (
            await http.get("/v1/notifications", headers=auth_headers(client_user.auth_subject))
        ).json()
        a_billing = (
            await http.get("/v1/notifications", headers=auth_headers(lawyer_a.auth_subject))
        ).json()
        stranger_n = (
            await http.get("/v1/notifications", headers=auth_headers(stranger.auth_subject))
        ).json()

        c_codes = {
            n["status_code"]
            for n in c_billing["notifications"]
            if n["object_type"] == OBJ_BILLING
        }
        a_codes = {
            n["status_code"]
            for n in a_billing["notifications"]
            if n["object_type"] == OBJ_BILLING
        }
        assert {"quote_sent", "invoice_issued", "invoice_paid"} <= c_codes
        assert {"quote_accepted", "quote_declined", "invoice_disputed"} <= a_codes
        assert stranger_n["notifications"] == []

        # Strict content-free check across DB rows and HTTP projections:
        # zero amounts, zero client names, zero work titles, zero matter facts.
        all_rows = list((await session.execute(select(InAppNotification))).scalars())
        dump = json.dumps(
            [
                {
                    "type": r.notification_type,
                    "object_type": r.object_type,
                    "object_id": r.object_id,
                    "status_code": r.status_code,
                    "dedup_key": r.dedup_key,
                }
                for r in all_rows
            ]
            + [c_billing, a_billing, b_n1]
        )
        for forbidden in (
            "125000",
            "45000",
            "GBP",
            "Secret Client Ada",
            "185,000",
            "Confidential Dismissal",
            "Fixed Fee Contract Review",
            "BANK-REF-001",
        ):
            assert forbidden not in dump


# --- P0.3: Worker /health, /tasks/reconcile sweeps & run.py outbox drain ---


@requires_pg
@pytest.mark.asyncio
async def test_p03_worker_health_reconcile_sweeps_and_oneshot_outbox_drain(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure_worker_env(monkeypatch)
    dispatcher = _RecordingDispatcher()
    _api, worker, maker = await _make_clients(session, dispatcher)

    # 1. Worker /health returns 200 {"status": "ok"} without auth.
    async with AsyncClient(
        transport=ASGITransport(app=worker), base_url="http://worker.test"
    ) as w_c:
        hz = await w_c.get("/health")
        assert hz.status_code == 200
        assert hz.json() == {"status": "ok"}

    # 2. Seed overdue quote, overdue unpaid invoice, and pending MatterDeletionRequest.
    client_user = User(auth_subject="p03_client_" + uuid.uuid4().hex, display_name="Client P03")
    session.add(client_user)
    await session.flush()

    matter_bill = await inquiry_service.create_inquiry(
        session, owner_user_id=client_user.id, topic="contract", jurisdiction="uk"
    )
    matter_del = await inquiry_service.create_inquiry(
        session, owner_user_id=client_user.id, topic="delete_me", jurisdiction="uk"
    )
    lawyer, prof_agent, _profile, _cfg = await published_professional(
        session, action_modes={"service_query": "automatic"}
    )
    await billing_svc.upsert_billing_settings(
        session,
        agent_id=prof_agent.id,
        user_id=lawyer.id,
        enabled=True,
        payment_instructions="Bank transfer.",
        terms_version="v1",
        default_terms="Fixed fee.",
        default_cancellation_terms="Cancel anytime.",
        default_due_days=14,
    )
    # Create an open quote that we backdate to expired, and an issued invoice past due_at.
    future = datetime.now(UTC) + timedelta(days=5)
    q_exp, _ = await billing_svc.create_quote(
        session,
        matter_id=matter_bill.id,
        payee_agent_id=prof_agent.id,
        user_id=lawyer.id,
        quoted_work_title="Expiring Quote",
        quoted_work_description="Will expire in sweep.",
        inclusions=["Summary"],
        exclusions=[],
        total_minor=20000,
        currency="GBP",
        tax_lines=[],
        terms="Terms",
        terms_version="v1",
        cancellation_terms="Cancel",
        payment_due_days=7,
        expires_at=future,
        operation_id="op-p03-qexp",
    )
    await billing_svc.approve_quote(
        session,
        quote_id=q_exp.id,
        user_id=lawyer.id,
        expected_revision=1,
        expected_quote_hash=q_exp.current_hash,
        operation_id="op-p03-qexp-app",
        send_immediately=True,
    )

    q_inv, _ = await billing_svc.create_quote(
        session,
        matter_id=matter_bill.id,
        payee_agent_id=prof_agent.id,
        user_id=lawyer.id,
        quoted_work_title="Overdue Invoice Quote",
        quoted_work_description="Invoice will go overdue.",
        inclusions=["Memo"],
        exclusions=[],
        total_minor=30000,
        currency="GBP",
        tax_lines=[],
        terms="Terms",
        terms_version="v1",
        cancellation_terms="Cancel",
        payment_due_days=7,
        expires_at=future,
        operation_id="op-p03-qinv",
    )
    await billing_svc.approve_quote(
        session,
        quote_id=q_inv.id,
        user_id=lawyer.id,
        expected_revision=1,
        expected_quote_hash=q_inv.current_hash,
        operation_id="op-p03-qinv-app",
        send_immediately=True,
    )
    _, _, overdue_inv = await billing_svc.accept_quote(
        session,
        quote_id=q_inv.id,
        user_id=client_user.id,
        expected_revision=1,
        expected_quote_hash=q_inv.current_hash,
        operation_id="op-p03-qinv-acc",
    )
    # Backdate both deadlines into the past.
    past = datetime.now(UTC) - timedelta(hours=2)
    q_exp_rev = await session.scalar(
        select(QuoteRevision).where(QuoteRevision.quote_id == q_exp.id)
    )
    assert q_exp_rev is not None
    q_exp_rev.expires_at = past
    overdue_inv.due_at = past

    # Create a document on matter_del so delete_matter creates a pending MatterDeletionRequest.
    doc = PrivateDocument(
        owner_user_id=client_user.id,
        matter_id=matter_del.id,
        state="active",
        revision=1,
    )
    session.add(doc)
    await session.flush()
    storage_ref = f"local/doc-{uuid.uuid4().hex}"
    session.add(
        PrivateDocumentVersion(
            document_id=doc.id,
            owner_user_id=client_user.id,
            matter_id=matter_del.id,
            detected_type="pdf",
            size_bytes=12,
            sha256="a" * 64,
            storage_ref=storage_ref,
            state="ready",
            retention_state="retained",
        )
    )
    await session.commit()

    del_req = await matter_lifecycle.delete_matter(
        session, inquiry_id=matter_del.id, owner_user_id=client_user.id
    )
    assert del_req.state == "pending"

    mem_storage = _MemoryStorage({storage_ref: b"%PDF-1.4\n..."})
    monkeypatch.setattr(
        document_jobs,
        "build_providers",
        lambda: document_jobs.Providers(
            settings=DocumentSettings(),
            storage=mem_storage,
            scanner=None,
            ocr=None,
        ),
    )

    async with AsyncClient(
        transport=ASGITransport(app=worker), base_url="http://worker.test"
    ) as w_c:
        rec = await w_c.post("/tasks/reconcile", headers=_worker_auth(email=SCHEDULER_SA))
        assert rec.status_code == 200, rec.text
        body = rec.json()
        assert body["sweep_errors"] == {}
        assert body["expired_invoices"] == 1
        assert body["expired_quotes"] == 1
        assert body["matter_deletions"]["completed"] == 1

    async with maker() as check_s:
        q_row = await check_s.get(Quote, q_exp.id)
        inv_row = await check_s.get(Invoice, overdue_inv.id)
        del_row = await check_s.get(MatterDeletionRequest, del_req.id)
        assert q_row is not None and q_row.status == QUOTE_EXPIRED
        assert inv_row is not None and inv_row.status == INVOICE_VOID
        assert del_row is not None and del_row.state == "completed"
        assert storage_ref in mem_storage.deleted

    # 3. One-shot runner `workers.run.drain_pending_outbox` drains both
    # `consultation.deliver` and `held_request_release` outbox rows cleanly.
    async with maker() as s3:
        pa = await personal_agent(s3)
        owner3 = await s3.get(User, pa.owner_user_id)
        assert owner3 is not None
        matter3, mandate3 = await grant_test_mandate(
            s3,
            personal_agent=pa,
            recipients=[prof_agent],
            message_types=("service_query",),
            shareable=("jurisdiction",),
            facts={"jurisdiction": "uk"},
            question="Need review",
            screened=False,
        )
        matter3.jurisdiction = "uk"
        matter3.topic = "contract"
        thread3 = NetworkThread(
            initiator_agent_id=pa.id, recipient_agent_id=prof_agent.id, matter_id=matter3.id
        )
        s3.add(thread3)
        await s3.flush()

        held3, _ = await held_svc.quarantine_held_request(
            s3,
            owner_user_id=owner3.id,
            sender_agent_id=pa.id,
            recipient_agent_id=prof_agent.id,
            matter_id=matter3.id,
            thread_id=thread3.id,
            client_message_id="cid-run-drain-1",
            mandate_id=mandate3.id,
            message_type="service_query",
            purpose="case_review",
            payload={"question": "Need review", "facts": {"jurisdiction": "uk"}},
            fact_keys=["jurisdiction"],
        )
        scr3 = await clear_screening(
            s3,
            matter_id=matter3.id,
            owner_user_id=owner3.id,
            recipient_agent_id=prof_agent.id,
            decided_by_user_id=lawyer.id,
        )
        c_prev3 = await screening_svc.preview_substantive_consent(
            s3,
            user_id=owner3.id,
            matter_id=matter3.id,
            recipient_agent_id=prof_agent.id,
            purpose="case_review",
            fact_keys=["jurisdiction"],
        )
        await screening_svc.create_substantive_consent(
            s3,
            user_id=owner3.id,
            matter_id=matter3.id,
            recipient_agent_id=prof_agent.id,
            screening_id=scr3.id,
            screening_revision=scr3.revision,
            purpose="case_review",
            package_hash=c_prev3["package_hash"],
            fact_keys=["jurisdiction"],
        )

        # Also approve a consultation package so a `consultation.deliver` outbox row is pending.
        c_prev_consult = await screening_svc.preview_substantive_consent(
            s3,
            user_id=owner3.id,
            matter_id=matter3.id,
            recipient_agent_id=prof_agent.id,
            purpose="consultation_request",
            fact_keys=["jurisdiction"],
        )
        await screening_svc.create_substantive_consent(
            s3,
            user_id=owner3.id,
            matter_id=matter3.id,
            recipient_agent_id=prof_agent.id,
            screening_id=scr3.id,
            screening_revision=scr3.revision,
            purpose="consultation_request",
            package_hash=c_prev_consult["package_hash"],
            fact_keys=["jurisdiction"],
        )
        pkg = await consultations_svc.create_package(
            s3,
            user_id=owner3.id,
            matter_id=matter3.id,
            recipient_agent_id=prof_agent.id,
            purpose="consultation_request",
            fact_keys=["jurisdiction"],
            summary="Consultation summary",
        )
        _, consult_outbox = await consultations_svc.approve_package(
            s3,
            user_id=owner3.id,
            package_id=pkg.id,
            expected_package_hash=pkg.package_hash,
            operation_id="op-consult-drain-1",
        )
        await s3.commit()

        drained = await worker_run.drain_pending_outbox(s3, limit=20)
        assert drained >= 2

        ev_c = await s3.get(OutboxEvent, consult_outbox.id, populate_existing=True)
        hr3 = await s3.get(HeldRequest, held3.id, populate_existing=True)
        assert ev_c is not None and ev_c.status == "delivered"
        assert hr3 is not None and hr3.state == "released"
        msg3 = await s3.get(AgentMessage, hr3.released_message_id)
        assert msg3 is not None
        job3 = await s3.scalar(select(ProcessingJob).where(ProcessingJob.message_id == msg3.id))
        assert job3 is not None

    get_settings.cache_clear()


# --- P1.2/P1.6: AccountView.is_operator & GET /v1/inquiries/{matter_id}/mandates ---


@requires_pg
@pytest.mark.asyncio
async def test_p1_account_is_operator_and_matter_mandates_listing(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    op_sub = "op_p1_" + uuid.uuid4().hex
    monkeypatch.setenv("OPERATOR_SUBJECTS", op_sub)
    get_settings.cache_clear()

    dispatcher = _RecordingDispatcher()
    api, _worker, _maker = await _make_clients(session, dispatcher)

    pa = await personal_agent(session)
    owner = await session.get(User, pa.owner_user_id)
    assert owner is not None
    stranger = User(auth_subject="stranger_p1_" + uuid.uuid4().hex, display_name="Stranger")
    session.add(stranger)
    await session.flush()

    _lawyer, prof_agent, _profile, _cfg = await published_professional(
        session, action_modes={"service_query": "human_required"}
    )
    matter, mandate = await grant_test_mandate(
        session,
        personal_agent=pa,
        recipients=[prof_agent],
        message_types=("service_query",),
        shareable=("jurisdiction",),
        facts={"jurisdiction": "uk"},
        question="Do you handle employment matters?",
    )

    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://api.test") as http:
        op_acc = await http.get("/v1/account", headers=auth_headers(op_sub))
        assert op_acc.status_code == 200
        assert op_acc.json()["is_operator"] is True

        op_role = await http.put(
            "/v1/account/role",
            headers=auth_headers(op_sub),
            json={"account_role": "personal"},
        )
        assert op_role.status_code == 200
        assert op_role.json()["is_operator"] is True

        user_acc = await http.get("/v1/account", headers=auth_headers(owner.auth_subject))
        assert user_acc.status_code == 200
        assert user_acc.json()["is_operator"] is False

        # Owner-only GET /v1/inquiries/{matter_id}/mandates
        m_ok = await http.get(
            f"/v1/inquiries/{matter.id}/mandates", headers=auth_headers(owner.auth_subject)
        )
        assert m_ok.status_code == 200, m_ok.text
        mandates = m_ok.json()["mandates"]
        assert len(mandates) == 1
        assert mandates[0]["id"] == mandate.id
        assert mandates[0]["state"] == "active"

        m_stranger = await http.get(
            f"/v1/inquiries/{matter.id}/mandates", headers=auth_headers(stranger.auth_subject)
        )
        assert m_stranger.status_code == 404

    get_settings.cache_clear()


# --- Polish.3: Dev-only idempotent seed script ------------------------------


@requires_pg
@pytest.mark.asyncio
async def test_polish3_seed_local_dev_refuses_non_dev_and_is_idempotent(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Strictly refuses production and staging.
    with pytest.raises(RuntimeError, match="development only"):
        await seed_local_dev(session, settings=Settings(_env_file=None, environment="production"))
    with pytest.raises(RuntimeError, match="development only"):
        await seed_local_dev(session, settings=Settings(_env_file=None, environment="staging"))

    monkeypatch.setenv("ENVIRONMENT", "development")
    dev_settings = Settings(_env_file=None, environment="development")

    first = await seed_local_dev(session, settings=dev_settings)
    second = await seed_local_dev(session, settings=dev_settings)
    assert first == second
    assert first["listed"] is True
    assert first["advisory_category_state"] == "draft"

    # Confirm the seeded lawyer profile is actually listed in discovery logic.
    from app.models.professional import LawyerProfile

    profile = await session.get(LawyerProfile, first["profile_id"])
    agent = await session.get(AgentIdentity, first["agent_id"])
    assert profile is not None and agent is not None
    assert await professional_service.is_listed(session, profile, agent) is True
