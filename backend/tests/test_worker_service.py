"""Task 1.4: Cloud Tasks wake dispatch + private worker service (D30, D35).

Runs through the real paths: the API send endpoint commits the message and job
and then dispatches a wake; the worker service ASGI app authenticates the
invoker and processes that job under a fenced lease. Test doubles are limited
to the dispatcher transport (a recorder or a failing dispatcher), the Google
certificate transport and a model provider that fails on purpose.
"""
from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.db import session as db_session
from app.llm.factory import get_provider
from app.llm.mock_provider import MockProvider
from app.main import create_app
from app.models.durable import DurableTask, ProcessingJob
from app.models.network import AgentMessage
from app.services.task_service import database_time
from app.workers import dispatch as dispatch_svc
from app.workers import processor
from app.workers.auth import (
    REDACTED_SIGNATURE,
    InvokerVerifier,
    mint_dev_invoker_token,
)
from app.workers.service import create_worker_app, get_invoker_verifier
from tests.conftest import TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as _auth
from tests.screening_helpers import api_clear_screening
from tests.test_api_network_e2e import _console_publish, _preview_and_grant

pytestmark = requires_pg

AUDIENCE = "https://recourse-worker.test"
TASKS_SA = "tasks-invoker@proj.iam.gserviceaccount.com"
SCHEDULER_SA = "scheduler@proj.iam.gserviceaccount.com"
WORKER_SECRET = "worker-dev-only-secret-not-for-deployment-0001"  # noqa: S105
QUESTION = "Do you handle contract reviews?"


class RecordingDispatcher:
    """Records wakes instead of calling Cloud Tasks (test double)."""

    mode = "recording"

    def __init__(self, fail: bool = False) -> None:
        self.wakes: list[dispatch_svc.Wake] = []
        self.fail = fail

    async def dispatch(self, wake):
        if self.fail:
            raise dispatch_svc.DispatchError("queue unavailable")
        self.wakes.append(wake)
        return "created"


class FailingProvider(MockProvider):
    """Model call fails transiently (fault injection)."""

    async def complete(self, *a, **k):
        raise ConnectionError("model endpoint unreachable")

    async def complete_structured(self, *a, **k):
        raise ConnectionError("model endpoint unreachable")


@pytest.fixture
def worker_env(monkeypatch):
    for key, value in {
        "OPERATOR_SUBJECTS": "operator_e2e",
        "AUTONOMOUS_RELEASE_ENABLED": "true",
        "WORKER_OIDC_AUDIENCE": AUDIENCE,
        "WORKER_SERVICE_URL": "http://worker.test",
        "WORKER_TASKS_SERVICE_ACCOUNT": TASKS_SA,
        "WORKER_INVOKER_SERVICE_ACCOUNTS": f"{TASKS_SA},{SCHEDULER_SA}",
        "WORKER_DEV_AUTH_SECRET": WORKER_SECRET,
    }.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest_asyncio.fixture
async def env(session, worker_env):
    """API client + worker client sharing one test database."""
    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _session():
        async with maker() as s:
            yield s

    state = {"provider": MockProvider(), "dispatcher": RecordingDispatcher()}
    worker = create_worker_app()
    worker.dependency_overrides[db_session.get_session] = _session
    worker.dependency_overrides[get_provider] = lambda: state["provider"]
    worker.dependency_overrides[get_invoker_verifier] = lambda: InvokerVerifier(get_settings())
    worker.dependency_overrides[dispatch_svc.get_dispatcher] = lambda: state["dispatcher"]
    api = create_app()
    api.dependency_overrides[db_session.get_session] = _session
    api.dependency_overrides[get_provider] = lambda: MockProvider()
    api.dependency_overrides[dispatch_svc.get_dispatcher] = lambda: state["dispatcher"]
    async with (
        AsyncClient(transport=ASGITransport(app=api), base_url="http://api.test") as api_c,
        AsyncClient(transport=ASGITransport(app=worker), base_url="http://worker.test") as w_c,
    ):
        yield {"api": api_c, "worker": w_c, "worker_app": worker, "maker": maker, **state,
               "state": state}
    await engine.dispose()


async def _matter(api) -> dict:
    firm = await _console_publish(api, "Firm A", '{"service_query": "automatic"}')
    user = "user_" + uuid.uuid4().hex
    me = (await api.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    inq = (await api.post("/v1/inquiries", headers=_auth(user), json={
        "topic": "contract", "jurisdiction": "lagos"})).json()
    for k, v in {"topic": "contract", "jurisdiction": "lagos"}.items():
        await api.post(f"/v1/inquiries/{inq['id']}/facts", headers=_auth(user),
                       json={"key": k, "value": v, "origin": "user_assertion"})
    mandate = await _preview_and_grant(api, user, me, [firm], inq["id"],
                                       ["topic", "jurisdiction"], question=QUESTION)
    await api_clear_screening(api, client_sub=user, matter_id=inq["id"],
                              firm_sub=firm["sub"], recipient_agent_id=firm["agent_id"])
    thread = (await api.post("/v1/agent-network/threads", headers=_auth(user), json={
        "initiator_agent_id": me, "recipient_agent_id": firm["agent_id"],
        "matter_id": inq["id"]})).json()["thread_id"]
    return {"user": user, "me": me, "firm": firm, "thread": thread, "mandate": mandate,
            "matter": inq["id"]}


async def _send(api, m, *, cid="q1", payload=QUESTION):
    sent = await api.post(f"/v1/agent-network/messages?acting_agent_id={m['me']}",
                          headers=_auth(m["user"]), json={
        "thread_id": m["thread"], "client_message_id": cid,
        "recipient_agent_id": m["firm"]["agent_id"], "message_type": "service_query",
        "purpose": "service query", "payload": payload, "mandate_id": m["mandate"],
        "disclosed_fact_keys": ["topic", "jurisdiction"]})
    if sent.status_code != 202 or sent.json()["state"] != "awaiting_disclosure":
        return sent
    held_id = sent.json()["disclosure_id"]
    packages = await api.get(f"/v1/inquiries/{m['matter']}/disclosures", headers=_auth(m["user"]))
    held = next(row for row in packages.json()["disclosures"] if row["id"] == held_id)
    return await api.post(f"/v1/disclosures/{held_id}/approve", headers=_auth(m["user"]), json={
        key: held[key] for key in ("package_hash", "screening_id", "screening_revision")
    })


def _worker_auth(**kw) -> dict[str, str]:
    return {"Authorization": f"Bearer {mint_dev_invoker_token(get_settings(), **kw)}"}


async def _job(maker, job_id) -> ProcessingJob:
    async with maker() as s:
        return await s.get(ProcessingJob, job_id)


async def _replies(maker) -> int:
    async with maker() as s:
        return (await s.execute(select(func.count()).select_from(AgentMessage)
                                .where(AgentMessage.message_type == "result"))).scalar()


# --- Dispatch (transactional outbox) -------------------------------------------------


async def test_send_commits_job_then_dispatches_once(env):
    m = await _matter(env["api"])
    r = await _send(env["api"], m)
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["state"] == "queued" and body["dispatch_state"] == "dispatched"
    wakes = env["dispatcher"].wakes
    assert [(w.job_id, w.seq) for w in wakes] == [(body["job_id"], 0)]
    assert wakes[0].name == f"job-{body['job_id']}-0"
    job = await _job(env["maker"], body["job_id"])
    assert job.dispatched_at is not None and job.dispatch_attempts == 1
    # An idempotent retry of the same send returns the same job, no second wake.
    again = await _send(env["api"], m)
    assert again.json()["job_id"] == body["job_id"]
    assert len(env["dispatcher"].wakes) == 1


async def test_rolled_back_send_dispatches_nothing(env):
    m = await _matter(env["api"])
    r = await _send(env["api"], m, payload="A different question the user never confirmed?")
    assert r.status_code == 403, r.text  # mandate violation -> transaction rolled back
    assert env["dispatcher"].wakes == []
    async with env["maker"]() as s:
        assert (await s.execute(select(func.count()).select_from(ProcessingJob))).scalar() == 0


async def test_dispatch_failure_keeps_request_and_reconcile_redispatches(env):
    env["state"]["dispatcher"] = failing = RecordingDispatcher(fail=True)
    m = await _matter(env["api"])
    r = await _send(env["api"], m)
    assert r.status_code == 202, r.text  # the committed request is not failed
    assert r.json()["dispatch_state"] == "pending_retry"
    job_id = r.json()["job_id"]
    job = await _job(env["maker"], job_id)
    assert job.state == "queued" and job.dispatched_at is None
    assert job.dispatch_attempts == 1 and "DispatchError" in job.dispatch_error
    assert failing.wakes == []
    # Cloud Scheduler's reconcile sweep re-dispatches under the SAME wake name.
    env["state"]["dispatcher"] = recorder = RecordingDispatcher()
    rec = await env["worker"].post("/tasks/reconcile", headers=_worker_auth(email=SCHEDULER_SA))
    assert rec.status_code == 200, rec.text
    assert rec.json()["dispatched"] == 1
    assert [w.name for w in recorder.wakes] == [f"job-{job_id}-0"]
    job = await _job(env["maker"], job_id)
    assert job.dispatched_at is not None and job.dispatch_error is None
    # A second sweep finds nothing to do.
    rec2 = await env["worker"].post("/tasks/reconcile", headers=_worker_auth(email=SCHEDULER_SA))
    assert rec2.json()["examined"] == 0


async def test_dispatch_not_configured_is_explicit(env):
    env["state"]["dispatcher"] = None
    m = await _matter(env["api"])
    r = await _send(env["api"], m)
    assert r.status_code == 202
    assert r.json()["dispatch_state"] == "not_configured"
    assert (await _job(env["maker"], r.json()["job_id"])).state == "queued"
    rec = await env["worker"].post("/tasks/reconcile", headers=_worker_auth())
    assert rec.status_code == 503
    assert rec.json()["code"] == "dispatch_not_configured"
    assert "worker dispatch is not configured" in rec.json()["message"]


async def test_reconcile_replaces_expired_lease_wake_with_new_name(env):
    m = await _matter(env["api"])
    job_id = (await _send(env["api"], m)).json()["job_id"]
    async with env["maker"]() as s:
        assert await processor.claim_job(s, job_id) is not None  # worker then dies
        # Wake dispatched 10 min ago, claimed, and the lease expired 1 min ago.
        now = await database_time(s)
        await s.execute(text("UPDATE processing_jobs SET dispatched_at = :d, "
                             "lease_expires_at = :t WHERE id = :id"),
                        {"d": now - timedelta(minutes=10), "t": now - timedelta(minutes=1),
                         "id": job_id})
        await s.commit()
    rec = await env["worker"].post("/tasks/reconcile", headers=_worker_auth())
    assert rec.json()["dispatched"] == 1
    assert [w.name for w in env["dispatcher"].wakes] == [f"job-{job_id}-0", f"job-{job_id}-1"]


async def test_reconcile_expires_task_before_any_redispatch(env):
    m = await _matter(env["api"])
    accepted = (await _send(env["api"], m)).json()
    async with env["maker"]() as s:
        task = await s.get(DurableTask, accepted["task_id"])
        task.expires_at = await database_time(s) - timedelta(seconds=1)
        await s.commit()
    # Task expiry remains effective even if the wake transport is unavailable.
    env["state"]["dispatcher"] = None
    rec = await env["worker"].post("/tasks/reconcile", headers=_worker_auth())
    assert rec.status_code == 503
    async with env["maker"]() as s:
        assert (await s.get(DurableTask, accepted["task_id"])).state == "expired"
        assert (await s.get(ProcessingJob, accepted["job_id"])).state == "cancelled"
    env["state"]["dispatcher"] = RecordingDispatcher()
    rec = await env["worker"].post("/tasks/reconcile", headers=_worker_auth())
    assert rec.json()["examined"] == 0 and rec.json()["expired_tasks"] == 0


async def test_reconcile_passes_are_isolated_and_ordered(env, monkeypatch):
    from app.services import delegation_followup, task_service
    m = await _matter(env["api"])
    await _send(env["api"], m)
    calls: list[str] = []

    async def boom_followup(*a, **k):
        calls.append("followup")
        raise RuntimeError("followup down")

    async def boom_expire(*a, **k):
        calls.append("expire")
        raise RuntimeError("expire down")

    monkeypatch.setattr(delegation_followup, "enqueue_due", boom_followup)
    monkeypatch.setattr(task_service, "expire_due_tasks", boom_expire)
    env["state"]["dispatcher"] = RecordingDispatcher()
    rec = await env["worker"].post("/tasks/reconcile", headers=_worker_auth())
    assert rec.status_code == 200, rec.text
    body = rec.json()
    assert calls == ["followup", "expire"]
    assert body["sweep_errors"] == {"delegation_followup": "RuntimeError",
                                    "expire_due_tasks": "RuntimeError"}
    assert body["research"]["error"] is None
    # The later passes and the dispatch sweep still ran (their fields are reported).
    assert body["expired_tasks"] is None and body["scheduled_jobs"] is None
    assert body["projected_steps"] is not None and body["examined"] >= 0


# --- Worker authentication -----------------------------------------------------------

async def _post_job(env, job_id, headers):
    return await env["worker"].post("/tasks/process-job", json={"job_id": job_id},
                                    headers=headers)


async def test_worker_rejects_missing_wrong_audience_and_unlisted_invoker(env):
    m = await _matter(env["api"])
    job_id = (await _send(env["api"], m)).json()["job_id"]
    assert (await _post_job(env, job_id, {})).status_code == 401
    wrong_aud = await _post_job(env, job_id, _worker_auth(audience="https://other.test"))
    assert wrong_aud.status_code == 401
    stranger = await _post_job(env, job_id,
                               _worker_auth(email="intruder@proj.iam.gserviceaccount.com"))
    assert stranger.status_code == 403
    # Nothing ran: the job is untouched.
    job = await _job(env["maker"], job_id)
    assert job.state == "queued" and job.attempts == 0


async def test_valid_wake_processes_job_end_to_end(env):
    m = await _matter(env["api"])
    job_id = (await _send(env["api"], m)).json()["job_id"]
    r = await _post_job(env, job_id, {**_worker_auth(),
                                      "X-CloudTasks-TaskName": f"job-{job_id}-0"})
    assert r.status_code == 200, r.text
    assert r.json()["result"] == "processed" and r.json()["outcome"] == "answered"
    status = (await env["api"].get(f"/v1/agent-network/jobs/{job_id}",
                                   headers=_auth(m["user"]))).json()
    assert status["state"] == "done" and status["reply_text"]
    assert status["provenance"] == "automated_under_policy"


async def test_wake_from_wrong_queue_or_for_other_job_is_refused(env, monkeypatch):
    monkeypatch.setenv("CLOUD_TASKS_QUEUE", "recourse-jobs")
    get_settings.cache_clear()
    m = await _matter(env["api"])
    job_id = (await _send(env["api"], m)).json()["job_id"]
    bad_queue = await _post_job(env, job_id, {**_worker_auth(),
                                              "X-CloudTasks-QueueName": "other-queue"})
    assert bad_queue.status_code == 403
    bad_name = await _post_job(env, job_id, {**_worker_auth(),
                                             "X-CloudTasks-TaskName": "job-someoneelse-0"})
    assert bad_name.status_code == 403
    assert (await _job(env["maker"], job_id)).attempts == 0


async def test_local_dispatcher_drives_worker_through_api_send(env):
    """Development dispatcher -> worker service, all through real endpoints."""
    env["state"]["dispatcher"] = dispatch_svc.LocalHttpDispatcher(
        get_settings(), transport=ASGITransport(app=env["worker_app"]))
    m = await _matter(env["api"])
    r = await _send(env["api"], m)
    assert r.json()["dispatch_state"] == "dispatched"
    assert (await _job(env["maker"], r.json()["job_id"])).state == "done"
    assert await _replies(env["maker"]) == 1


# --- Delivery semantics --------------------------------------------------------------

async def test_duplicate_delivery_yields_one_output(env):
    m = await _matter(env["api"])
    job_id = (await _send(env["api"], m)).json()["job_id"]
    first = await _post_job(env, job_id, _worker_auth())
    second = await _post_job(env, job_id, _worker_auth())
    assert first.status_code == 200 and second.status_code == 200
    assert second.json()["result"] == "already_completed"
    assert await _replies(env["maker"]) == 1


async def test_live_lease_is_a_noop_and_expired_lease_is_reclaimed(env):
    m = await _matter(env["api"])
    job_id = (await _send(env["api"], m)).json()["job_id"]
    async with env["maker"]() as s:
        held = await processor.claim_job(s, job_id)  # another worker is live
    busy = await _post_job(env, job_id, _worker_auth())
    assert busy.status_code == 200 and busy.json()["result"] == "leased_elsewhere"
    assert await _replies(env["maker"]) == 0
    async with env["maker"]() as s:  # that worker dies; its lease expires
        job = await s.get(ProcessingJob, job_id)
        origin = await s.get(AgentMessage, job.message_id)
        task = await s.get(DurableTask, origin.task_id)
        task.lease_expires_at = await database_time(s) - timedelta(seconds=1)
        await s.execute(text("UPDATE processing_jobs SET lease_expires_at = :t WHERE id = :id"),
                        {"t": await database_time(s) - timedelta(seconds=1), "id": job_id})
        await s.commit()
    reclaimed = await _post_job(env, job_id, _worker_auth())
    assert reclaimed.json()["result"] == "processed"
    assert await _replies(env["maker"]) == 1
    # The dead worker's late completion is fenced out and rolls back.
    async with env["maker"]() as s:
        with pytest.raises(processor.StaleJobLeaseError):
            await processor.process(s, MockProvider(), held)
    assert await _replies(env["maker"]) == 1


async def test_transient_failure_is_retryable_and_releases_the_lease(env, monkeypatch):
    m = await _matter(env["api"])
    job_id = (await _send(env["api"], m)).json()["job_id"]
    original = processor.process

    async def before_inference(*args, **kwargs):
        raise RuntimeError("synthetic pre-inference infrastructure failure")

    monkeypatch.setattr(processor, "process", before_inference)
    r = await _post_job(env, job_id, _worker_auth())
    assert r.status_code == 503 and r.json()["retryable"] is True
    job = await _job(env["maker"], job_id)
    assert job.state == "queued" and job.lease_expires_at is None and job.attempts == 1
    assert job.outcome is None and await _replies(env["maker"]) == 0
    # The Cloud Tasks retry (same wake) reclaims and completes it.
    monkeypatch.setattr(processor, "process", original)
    retry = await _post_job(env, job_id, _worker_auth())
    assert retry.json()["result"] == "processed"
    assert await _replies(env["maker"]) == 1


async def test_temporary_budget_busy_does_not_use_up_attempts(env, monkeypatch):
    from app.llm.base import ModelBudgetBusy

    m = await _matter(env["api"])
    job_id = (await _send(env["api"], m)).json()["job_id"]

    async def busy(*args, **kwargs):
        raise ModelBudgetBusy("other calls hold the capacity", retryable=True)

    monkeypatch.setattr(processor, "process", busy)
    codes = [(await _post_job(env, job_id, _worker_auth())).status_code
             for _ in range(processor.MAX_ATTEMPTS + 2)]
    assert codes == [503] * (processor.MAX_ATTEMPTS + 2)
    job = await _job(env["maker"], job_id)
    assert job.state == "queued" and job.attempts == 0 and job.outcome is None


async def test_exhausted_attempts_fail_terminally_with_2xx(env, monkeypatch):
    m = await _matter(env["api"])
    job_id = (await _send(env["api"], m)).json()["job_id"]
    async def before_inference(*args, **kwargs):
        raise RuntimeError("synthetic pre-inference infrastructure failure")

    monkeypatch.setattr(processor, "process", before_inference)
    codes = [(await _post_job(env, job_id, _worker_auth())).status_code
             for _ in range(processor.MAX_ATTEMPTS)]
    assert codes == [503] * (processor.MAX_ATTEMPTS - 1) + [200]
    job = await _job(env["maker"], job_id)
    assert job.state == "failed" and json.loads(job.outcome)["outcome"] == "failed"
    status = (await env["api"].get(f"/v1/agent-network/jobs/{job_id}",
                                   headers=_auth(m["user"]))).json()
    assert status["state"] == "failed" and status["reply_text"] is None


async def test_unknown_model_execution_is_not_repeated_by_a_delivery_retry(env):
    class Unknown(FailingProvider):
        calls = 0

        async def complete(self, *args, **kwargs):
            self.calls += 1
            return await super().complete(*args, **kwargs)

    provider = Unknown()
    env["state"]["provider"] = provider
    matter = await _matter(env["api"])
    job_id = (await _send(env["api"], matter)).json()["job_id"]
    assert (await _post_job(env, job_id, _worker_auth())).status_code == 503
    retry = await _post_job(env, job_id, _worker_auth())
    assert retry.status_code == 200 and retry.json()["state"] == "failed"
    assert provider.calls == 1 and await _replies(env["maker"]) == 0


# --- Production refusals and configuration ---------------------------------------------

def _prod(**kw) -> Settings:
    base = dict(environment="production", worker_dev_auth_secret=WORKER_SECRET,
                worker_oidc_audience=AUDIENCE, worker_invoker_service_accounts=TASKS_SA,
                worker_tasks_service_account=TASKS_SA, worker_service_url="http://w.test")
    return Settings(**{**base, **kw})


def test_production_refuses_development_dispatcher_and_tokens():
    s = _prod(worker_dispatch_mode="local_http")
    with pytest.raises(RuntimeError):
        dispatch_svc.build_dispatcher(s)
    with pytest.raises(RuntimeError):
        dispatch_svc.LocalHttpDispatcher(s)
    with pytest.raises(RuntimeError):
        mint_dev_invoker_token(s)
    assert dispatch_svc.dispatch_capability(s).state == "refused"


async def test_production_refuses_development_worker_token():
    dev = Settings(environment="development", worker_dev_auth_secret=WORKER_SECRET,
                   worker_oidc_audience=AUDIENCE, worker_invoker_service_accounts=TASKS_SA,
                   worker_tasks_service_account=TASKS_SA)
    token = mint_dev_invoker_token(dev)
    assert (await InvokerVerifier(dev).verify(f"Bearer {token}")).method == "development_secret"
    from app.workers.auth import InvokerAuthError
    with pytest.raises(InvokerAuthError) as exc:
        await InvokerVerifier(_prod()).verify(f"Bearer {token}")
    assert exc.value.status_code == 401


async def test_unconfigured_worker_auth_refuses_everything():
    from app.workers.auth import InvokerAuthError
    with pytest.raises(InvokerAuthError) as exc:
        await InvokerVerifier(Settings(worker_dev_auth_secret=WORKER_SECRET)).verify("Bearer x.y.z")
    assert exc.value.status_code == 401 and "not configured" in exc.value.reason


def test_dispatch_not_configured_by_default():
    cap = dispatch_svc.dispatch_capability(Settings())
    assert cap.state == "not_configured" and "worker dispatch is not configured" in cap.detail
    assert dispatch_svc.build_dispatcher(Settings()) is None
    partial = dispatch_svc.dispatch_capability(Settings(worker_dispatch_mode="cloud_tasks"))
    assert partial.state == "not_configured"
    assert "CLOUD_TASKS_QUEUE" in partial.missing


def test_worker_limits_are_validated():
    s = Settings()
    assert (s.worker_step_budget_seconds, s.worker_request_timeout_seconds,
            s.worker_lease_seconds, s.cloud_tasks_dispatch_deadline_seconds) == (240, 300, 300, 360)
    with pytest.raises(ValueError):
        Settings(worker_step_budget_seconds=320)
    with pytest.raises(ValueError):
        Settings(cloud_tasks_dispatch_deadline_seconds=2000)
    with pytest.raises(ValueError):
        Settings(environment="demo")


# --- Cloud Tasks request construction -----------------------------------------------

class _FakeTasksClient:
    """Records create_task calls (stands in for the Google client in tests)."""

    def __init__(self, error=None):
        self.calls = []
        self.error = error

    async def create_task(self, *, parent, task, timeout):
        self.calls.append((parent, task, timeout))
        if self.error:
            raise self.error
        return task


def _tasks_settings() -> Settings:
    return Settings(worker_dispatch_mode="cloud_tasks", gcp_project_id="proj-1",
                    cloud_tasks_queue="recourse-jobs", worker_service_url="https://w.run.app",
                    worker_oidc_audience=AUDIENCE, worker_tasks_service_account=TASKS_SA)


async def test_cloud_tasks_dispatcher_builds_authenticated_named_task():
    settings = _tasks_settings()
    assert dispatch_svc.dispatch_capability(settings).state == "configured"
    fake = _FakeTasksClient()
    d = dispatch_svc.CloudTasksDispatcher(settings, client=fake)
    when = datetime(2026, 11, 5, 9, 0, tzinfo=UTC)
    assert await d.dispatch(dispatch_svc.Wake("abc123", 2, schedule_time=when)) == "created"
    parent, task, timeout = fake.calls[0]
    assert parent == "projects/proj-1/locations/europe-west1/queues/recourse-jobs"
    assert task.name == parent + "/tasks/job-abc123-2"
    assert task.http_request.url == "https://w.run.app/tasks/process-job"
    assert json.loads(task.http_request.body) == {"job_id": "abc123"}
    assert task.http_request.oidc_token.service_account_email == TASKS_SA
    assert task.http_request.oidc_token.audience == AUDIENCE
    assert task.dispatch_deadline.total_seconds() == 360
    assert task.schedule_time == when
    assert timeout == settings.worker_dispatch_timeout_seconds


async def test_cloud_tasks_duplicate_name_is_dedupe_and_errors_raise():
    from google.api_core import exceptions as gexc
    settings = _tasks_settings()
    dup = dispatch_svc.CloudTasksDispatcher(
        settings, client=_FakeTasksClient(gexc.AlreadyExists("exists")))
    assert await dup.dispatch(dispatch_svc.Wake("abc", 0)) == "duplicate"
    down = dispatch_svc.CloudTasksDispatcher(
        settings, client=_FakeTasksClient(gexc.ServiceUnavailable("down")))
    with pytest.raises(dispatch_svc.DispatchError):
        await down.dispatch(dispatch_svc.Wake("abc", 0))


# --- Google-signed tokens (real google-auth verification) -----------------------------

def _rsa_cert():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test-google-signer")])
    now = datetime.now(UTC)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(1)
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=1))
            .sign(key, hashes.SHA256()))
    return key, cert.public_bytes(serialization.Encoding.PEM).decode()


class _CertsTransport:
    """google-auth transport serving a locally generated signing certificate."""

    def __init__(self, certs: dict[str, str]) -> None:
        self.certs = certs

    def __call__(self, url, method="GET", **kwargs):
        body = json.dumps(self.certs).encode()

        class _Resp:
            status = 200
            data = body
            headers: dict = {}

        return _Resp()


def _google_token(key, *, aud=AUDIENCE, email=TASKS_SA, iss="https://accounts.google.com"):
    now = int(time.time())
    return jwt.encode({"iss": iss, "aud": aud, "email": email, "email_verified": True,
                       "sub": "1234", "iat": now, "exp": now + 300},
                      key, algorithm="RS256", headers={"kid": "k1"})


def _gsettings(**kw) -> Settings:
    return Settings(environment="production", worker_oidc_audience=AUDIENCE,
                    worker_invoker_service_accounts=TASKS_SA, **kw)


async def test_google_signed_token_is_verified_with_google_auth():
    from app.workers.auth import InvokerAuthError
    key, pem = _rsa_cert()
    verifier = InvokerVerifier(_gsettings(), google_request=_CertsTransport({"k1": pem}))
    ok = await verifier.verify(f"Bearer {_google_token(key)}")
    assert ok.method == "google_signature" and ok.email == TASKS_SA
    with pytest.raises(InvokerAuthError) as wrong_aud:
        await verifier.verify(f"Bearer {_google_token(key, aud='https://other.test')}")
    assert wrong_aud.value.status_code == 401
    other_key, _ = _rsa_cert()  # signed by a key Google did not publish
    with pytest.raises(InvokerAuthError):
        await verifier.verify(f"Bearer {_google_token(other_key)}")
    with pytest.raises(InvokerAuthError) as unlisted:
        await verifier.verify(f"Bearer {_google_token(key, email=SCHEDULER_SA)}")
    assert unlisted.value.status_code == 403


async def test_cloud_run_redacted_signature_requires_explicit_iam_trust():
    from app.workers.auth import InvokerAuthError
    key, _ = _rsa_cert()
    head, payload, _sig = _google_token(key).split(".")
    redacted = f"Bearer {head}.{payload}.{REDACTED_SIGNATURE}"
    with pytest.raises(InvokerAuthError) as untrusted:
        await InvokerVerifier(_gsettings()).verify(redacted)
    assert untrusted.value.status_code == 401
    trusted = InvokerVerifier(_gsettings(worker_trust_cloud_run_iam=True))
    assert (await trusted.verify(redacted)).method == "cloud_run_iam"
    head, payload, _sig = _google_token(key, aud="https://other.test").split(".")
    with pytest.raises(InvokerAuthError):
        await trusted.verify(f"Bearer {head}.{payload}.{REDACTED_SIGNATURE}")
    head, payload, _sig = _google_token(key, iss="https://evil.test").split(".")
    with pytest.raises(InvokerAuthError):
        await trusted.verify(f"Bearer {head}.{payload}.{REDACTED_SIGNATURE}")


# --- Capability report ----------------------------------------------------------------

def test_capability_report_states_configuration_not_live_access(monkeypatch):
    from app.core.capabilities import capability_report

    # Exercise missing configuration independently of developer login settings.
    for field in Settings.model_fields:
        monkeypatch.delenv(field.upper(), raising=False)
    secret = "clerk-or-test-secret-value-xyz"  # noqa: S105
    report = capability_report(Settings(
        _env_file=None, test_auth_secret=secret, worker_dev_auth_secret=secret,
    ))
    caps = report["capabilities"]
    assert caps["worker.dispatch"]["state"] == "not_configured"
    assert "worker dispatch is not configured" in caps["worker.dispatch"]["detail"]
    assert caps["auth.clerk"]["state"] == "not_configured"
    assert caps["worker.oidc"]["state"] == "not_configured"
    primary = caps["models"]["primary"]
    assert primary["model_id"] == "vertex_ai/gemini-3.8-flash"
    assert primary["region"] == "europe-west1" and primary["live_access"] == "not_verified"
    assert caps["models"]["bulk"]["region"] == "eu-north-1"
    assert secret not in json.dumps(report)


async def test_capability_endpoint_is_operator_only(env):
    api = env["api"]
    assert (await api.get("/v1/operator/capabilities",
                          headers=_auth("user_" + uuid.uuid4().hex))).status_code == 404
    r = await api.get("/v1/operator/capabilities", headers=_auth("operator_e2e"))
    assert r.status_code == 200
    assert r.json()["capabilities"]["worker.oidc"]["state"] == "configured"


async def test_a_wake_that_loses_the_task_lease_is_retried_not_dropped(env):
    """Requests to two professionals under one permission share a task, so the
    second wake arrives while the first job holds the lease. It must come back."""
    api = env["api"]
    firms = [await _console_publish(api, name, '{"service_query": "automatic"}')
             for name in ("Firm A", "Firm B")]
    user = "user_" + uuid.uuid4().hex
    me = (await api.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    inq = (await api.post("/v1/inquiries", headers=_auth(user), json={
        "topic": "contract", "jurisdiction": "lagos"})).json()
    for k, v in {"topic": "contract", "jurisdiction": "lagos"}.items():
        await api.post(f"/v1/inquiries/{inq['id']}/facts", headers=_auth(user),
                       json={"key": k, "value": v, "origin": "user_assertion"})
    mandate = await _preview_and_grant(api, user, me, firms, inq["id"],
                                       ["topic", "jurisdiction"], question=QUESTION)
    jobs = []
    for firm in firms:
        await api_clear_screening(api, client_sub=user, matter_id=inq["id"],
                                  firm_sub=firm["sub"], recipient_agent_id=firm["agent_id"])
        thread = (await api.post("/v1/agent-network/threads", headers=_auth(user), json={
            "initiator_agent_id": me, "recipient_agent_id": firm["agent_id"],
            "matter_id": inq["id"]})).json()["thread_id"]
        sent = await _send(api, {"me": me, "user": user, "firm": firm, "thread": thread,
                                 "mandate": mandate, "matter": inq["id"]})
        assert sent.status_code == 202, sent.text
        jobs.append(sent.json()["job_id"])
    first, second = jobs
    async with env["maker"]() as s:
        tasks = {(await s.get(AgentMessage, (await s.get(ProcessingJob, j)).message_id)).task_id
                 for j in jobs}
        assert len(tasks) == 1  # one task, so one lease
        held = await processor.claim_job(s, first)  # the first job is being processed
    waiting = await _post_job(env, second, _worker_auth())
    assert waiting.status_code == 409, waiting.text
    assert waiting.json() == {"result": "task_busy", "job_id": second, "state": "queued",
                              "retryable": True}
    job = await _job(env["maker"], second)
    assert job.state == "queued" and job.attempts == 0  # waiting is not a failed attempt
    async with env["maker"]() as s:
        await processor.process(s, MockProvider(), held)
    retried = await _post_job(env, second, _worker_auth())
    assert retried.status_code == 200 and retried.json()["result"] == "processed"
    assert await _replies(env["maker"]) == 2
