"""Research and assessment HTTP API: flow, idempotency, ownership, no private text in
URLs or errors, typed outcomes in the response and the matter timeline, and the
worker reconcile sweep that picks up gradual publication."""
import json

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db import session as db_session
from app.main import create_app
from app.models.durable import ProcessingJob
from app.models.research import ResearchPlan
from app.research import adapter
from app.workers import dispatch as dispatch_svc
from app.workers import processor
from tests.conftest import TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as _auth
from tests.research_helpers import QUESTION, FakeAlvary, ScriptedModel, unit

pytestmark = requires_pg
SECRET_QUESTION = QUESTION


class Recorder:
    mode = "recording"

    def __init__(self) -> None:
        self.wakes: list[dispatch_svc.Wake] = []

    async def dispatch(self, wake):
        self.wakes.append(wake)
        return "created"


@pytest_asyncio.fixture
async def env(session, monkeypatch):
    fake = FakeAlvary()
    monkeypatch.setattr(adapter, "get_handle", fake.handle)
    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override():
        async with maker() as s:
            yield s

    recorder = Recorder()
    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override
    app.dependency_overrides[dispatch_svc.get_dispatcher] = lambda: recorder
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield {"c": c, "fake": fake, "session": session, "maker": maker, "rec": recorder}
    await engine.dispose()


async def matter(c, sub, jurisdiction="ng"):
    r = await c.post("/v1/inquiries", headers=_auth(sub),
                     json={"topic": "t", "jurisdiction": jurisdiction})
    return r.json()["id"]


def body(**kw):
    base = {"client_request_id": "req-1", "question": SECRET_QUESTION, "current_law": True}
    base.update(kw)
    return base


async def work(env, model=None):
    return await processor.run_once(env["session"], model or ScriptedModel())


async def test_start_dispatches_runs_and_exposes_the_typed_outcome(env):
    c, sub = env["c"], "user-a"
    m = await matter(c, sub)
    r = await c.post(f"/v1/matters/{m}/research", headers=_auth(sub), json=body())
    assert r.status_code == 202, r.text
    view = r.json()
    assert view["state"] == "queued" and view["dispatch_state"] == "dispatched"
    assert view["jurisdiction"] == "ng" and view["budget"]["max_queries"] >= 1
    assert [w.job_id for w in env["rec"].wakes] == [view["run"]["job_id"]]
    assert SECRET_QUESTION not in r.text and "question" not in view
    # Idempotent retry: same plan, same job, no second wake.
    again = await c.post(f"/v1/matters/{m}/research", headers=_auth(sub), json=body())
    assert again.status_code == 200 and again.json()["id"] == view["id"]
    assert len(env["rec"].wakes) == 1
    clash = await c.post(f"/v1/matters/{m}/research", headers=_auth(sub),
                         json=body(question="Something else entirely"))
    assert clash.status_code == 409 and "Something else" not in clash.text
    assert await work(env) is not None
    status = await c.get(f"/v1/matters/{m}/research/{view['id']}", headers=_auth(sub))
    plan = status.json()
    assert plan["state"] == "completed" and plan["outcome"] == "evidence_gap"
    assert plan["reply"]["type"] == "legal_assessment_reply"
    assert plan["issues"][0]["completion_reason"] == "no_published_text"
    assert SECRET_QUESTION not in status.text
    listing = (await c.get(f"/v1/matters/{m}/assessments", headers=_auth(sub))).json()
    assert [i["outcome"] for i in listing["items"]] == ["evidence_gap"]
    one = await c.get(f"/v1/matters/{m}/assessments/{listing['items'][0]['id']}",
                      headers=_auth(sub))
    assert one.status_code == 200
    assert one.json()["assessment"]["schema_version"] == "legal-assessment-2"
    assert one.json()["assessment"]["outcome"] == "evidence_gap"
    # The typed reply is part of the persisted timeline.
    timeline = (await c.get(f"/v1/inquiries/{m}/timeline", headers=_auth(sub))).json()
    kinds = [t["kind"] for t in timeline["turns"]]
    assert "legal_assessment" in kinds
    # And the conversation request view carries it for the frontend.
    requests = (await c.get(f"/v1/inquiries/{m}/requests", headers=_auth(sub))).json()
    detail = (await c.get(f"/v1/inquiries/{m}/requests/{requests[0]['request_id']}",
                          headers=_auth(sub))).json()
    assert detail["reply"]["assessment"]["outcome"] == "evidence_gap"
    assert detail["reply"]["is_legal_authority"] is False


async def test_ask_user_response_when_jurisdiction_is_missing(env):
    c, sub = env["c"], "user-a"
    m = (await c.post("/v1/inquiries", headers=_auth(sub), json={"topic": "t"})).json()["id"]
    r = await c.post(f"/v1/matters/{m}/research", headers=_auth(sub), json=body())
    assert r.status_code == 202
    view = r.json()
    assert view["state"] == "ask_user" and view["pending_inputs"] == ["jurisdiction"]
    assert view["reply"]["outcome"] == "ask_user" and view["run"] is None
    assert env["rec"].wakes == [] and env["fake"].requests == []


async def test_invalid_body_never_echoes_the_question(env):
    c, sub = env["c"], "user-a"
    m = await matter(c, sub)
    r = await c.post(f"/v1/matters/{m}/research", headers=_auth(sub),
                     json=body(unexpected_field=SECRET_QUESTION))
    assert r.status_code == 422 and SECRET_QUESTION not in r.text


@pytest.mark.scenario("RDA17")
async def test_ownership_everything_is_404_for_another_user(env):
    c = env["c"]
    m = await matter(c, "user-a")
    plan = (await c.post(f"/v1/matters/{m}/research", headers=_auth("user-a"),
                         json=body())).json()
    await work(env)
    listing = (await c.get(f"/v1/matters/{m}/assessments", headers=_auth("user-a"))).json()
    aid = listing["items"][0]["id"]
    other = _auth("user-b")
    other_matter = await matter(c, "user-b")
    for method, url, kw in (
        ("post", f"/v1/matters/{m}/research", {"json": body(client_request_id="x")}),
        ("get", f"/v1/matters/{m}/research/{plan['id']}", {}),
        ("post", f"/v1/matters/{m}/research/{plan['id']}/recheck", {}),
        ("get", f"/v1/matters/{m}/assessments", {}),
        ("get", f"/v1/matters/{m}/assessments/{aid}", {}),
        ("post", f"/v1/matters/{m}/assessments/{aid}/recheck", {}),
        # Cross-matter: the owner's own other matter does not expose the plan either.
        ("get", f"/v1/matters/{other_matter}/research/{plan['id']}", {}),
        ("get", f"/v1/matters/{other_matter}/assessments/{aid}", {}),
    ):
        r = await getattr(c, method)(url, headers=other, **kw)
        assert r.status_code == 404, (method, url, r.status_code)
        assert SECRET_QUESTION not in r.text
    # A user's own second matter cannot read the first matter's plan either.
    own_other = await matter(c, "user-a")
    for url in (f"/v1/matters/{own_other}/research/{plan['id']}",
                f"/v1/matters/{own_other}/assessments/{aid}"):
        assert (await c.get(url, headers=_auth("user-a"))).status_code == 404
    assert (await c.get(f"/v1/matters/{m}/research/{plan['id']}",
                        headers=_auth("user-a"))).status_code == 200
    unauth = await c.get(f"/v1/matters/{m}/assessments")
    assert unauth.status_code in (401, 403)


@pytest.mark.scenario("RDA07")
async def test_answer_recheck_endpoint_catches_withdrawal(env):
    c, sub, fake = env["c"], "user-a", env["fake"]
    fake.publish(unit("a1"))
    m = await matter(c, sub)
    await c.post(f"/v1/matters/{m}/research", headers=_auth(sub), json=body())
    await work(env)
    aid = (await c.get(f"/v1/matters/{m}/assessments", headers=_auth(sub))).json()["items"][0]
    assert aid["outcome"] == "answer"
    fake.check_results = {"a1": "withdrawn"}
    r = await c.post(f"/v1/matters/{m}/assessments/{aid['id']}/recheck", headers=_auth(sub))
    assert r.status_code == 200 and r.json()["outcome"] == "evidence_gap"
    assert r.json()["assessment"]["assessment"]["outcome"] == "evidence_gap"


async def test_held_outcomes_do_not_expose_conclusions_through_the_api(env):
    c, sub, fake = env["c"], "user-a", env["fake"]
    fake.publish(unit("a1"))
    m = await matter(c, sub)
    model = ScriptedModel()

    def draft(evidence):
        return {"summary": "s", "findings": [{
            "issue_id": "i1", "claim_kind": "application", "statement": "TOP-SECRET-CONCLUSION",
            "fact_ids": [f["fact_id"] for f in model.facts], "recommendation": "do it",
            "legal_citations": [{"anchor_id": "a1", "quote": "written notice"}]}]}

    model.draft = draft
    added = await c.post(f"/v1/inquiries/{m}/facts", headers=_auth(sub),
                         json={"key": "contract_type", "value": "services"})
    assert added.status_code == 201
    await c.post(f"/v1/matters/{m}/research", headers=_auth(sub), json=body())
    await work(env, model)
    item = (await c.get(f"/v1/matters/{m}/assessments", headers=_auth(sub))).json()["items"][0]
    assert item["outcome"] == "lawyer_review"
    full = await c.get(f"/v1/matters/{m}/assessments/{item['id']}", headers=_auth(sub))
    assert "TOP-SECRET-CONCLUSION" not in full.text
    timeline = await c.get(f"/v1/inquiries/{m}/timeline", headers=_auth(sub))
    assert "TOP-SECRET-CONCLUSION" not in timeline.text


async def test_reconcile_sweep_resumes_waits_and_picks_up_published_text(env, monkeypatch):
    """The same POST /tasks/reconcile Cloud Scheduler already calls does the work."""

    from app.workers.service import research_reconcile

    session, fake = env["session"], env["fake"]
    c, sub = env["c"], "user-a"
    m = await matter(c, sub)
    await c.post(f"/v1/matters/{m}/research", headers=_auth(sub), json=body())
    await work(env)  # today: degraded, no text
    plan_id = (await session.execute(select(ResearchPlan.id))).scalar_one()
    report = await research_reconcile(session, get_settings(), limit=10)
    assert report["rechecked"] == 0 and report["error"] is None
    assert report["changes"]["bootstrapped"] is True
    fake.publish(unit("a1"))
    report = await research_reconcile(session, get_settings(), limit=10)
    assert report["rechecked"] == 1 and report["error"] is None
    assert await work(env) is not None
    plan = await session.get(ResearchPlan, plan_id, populate_existing=True)
    assert plan.outcome == "answer" and plan.run_number == 2
    queued = await session.scalar(select(func.count()).select_from(ProcessingJob).where(
        ProcessingJob.state == "queued"))
    assert queued == 0


async def test_reconcile_failure_is_isolated(env, monkeypatch):
    from app.research import changes
    from app.workers.service import research_reconcile

    async def boom(*a, **k):
        raise RuntimeError("feed down")

    monkeypatch.setattr(changes, "consume_changes", boom)
    report = await research_reconcile(env["session"], get_settings(), limit=5)
    assert report["error"] == "RuntimeError"  # the sweep returned instead of raising
    assert json.dumps(report)


async def test_a_blocked_run_stays_listed_with_its_reason(env, monkeypatch):
    """Manual test 2 December 2026, D5: a run that the research service blocks has
    no assessment, but the matter still lists it with why it stopped."""
    c, sub = env["c"], "user-a"
    m = await matter(c, sub)
    monkeypatch.setattr(adapter, "get_handle",
                        lambda: adapter.AdapterHandle("not_configured", client=None))
    plan = (await c.post(f"/v1/matters/{m}/research", headers=_auth(sub),
                         json=body())).json()
    await work(env)
    listed = await c.get(f"/v1/matters/{m}/research", headers=_auth(sub))
    assert listed.status_code == 200 and SECRET_QUESTION not in listed.text
    plans = listed.json()["plans"]
    assert [p["id"] for p in plans] == [plan["id"]]
    assert plans[0]["state"] == "blocked" and plans[0]["outcome"] == "blocked"
    assert plans[0]["outcome_reason"] == "not_configured"
    assert (await c.get(f"/v1/matters/{m}/research", headers=_auth("user-b"))).status_code == 404
