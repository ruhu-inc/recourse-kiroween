"""P1 fix 9/9: persistent conversations, deliberate fact extraction, guarded
correction. Everything runs through the real HTTP API (+ the durable worker where
relevant); the only test double is the LLM provider (mock, tests only).
"""
import asyncio
import uuid
from datetime import datetime

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db import session as db_session
from app.llm.base import ModelRole
from app.llm.factory import get_provider
from app.llm.mock_provider import MockProvider
from app.main import create_app
from app.models.inquiry import Fact
from app.models.network import AgentMandate, HumanReview, MandatePreview
from app.services.extraction import ExtractedFact, ExtractedFacts
from app.workers import processor
from tests.conftest import SCOPE, TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as _auth
from tests.screening_helpers import api_clear_screening
from tests.test_api_network_e2e import _console_publish, _preview_and_grant

pytestmark = requires_pg


class ExtractingProvider(MockProvider):
    """Test double: the model 'proposes' these discrete facts (structured output).
    Production uses the real provider; this exists only in automated tests."""

    def __init__(self, facts: list[ExtractedFact]) -> None:
        super().__init__()
        self._facts = facts

    async def complete_structured(self, messages, schema, **kwargs):
        if schema is ExtractedFacts:
            return ExtractedFacts(facts=self._facts)
        return await super().complete_structured(messages, schema, **kwargs)

    async def complete(self, messages, *, role=ModelRole.PRIMARY, **kwargs):
        if role == ModelRole.BULK:
            output = ExtractedFacts(facts=self._facts).model_dump_json()
            return self.result(messages, output, role=role)
        return await super().complete(messages, role=role, **kwargs)


PROPOSED = [
    ExtractedFact(key="counterparty", value="Acme Ltd",
                  quote="my contractor Acme Ltd"),
    ExtractedFact(key="amount", value="500000", quote="owes me 500000"),
    ExtractedFact(key="mood", value="annoyed", quote="I am annoyed"),
]
MESSAGE = "my contractor Acme Ltd owes me 500000 and I am annoyed"


@pytest_asyncio.fixture
async def client(session, monkeypatch):
    monkeypatch.setenv("OPERATOR_SUBJECTS", "operator_e2e")
    monkeypatch.setenv("AUTONOMOUS_RELEASE_ENABLED", "true")
    get_settings.cache_clear()
    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override():
        async with maker() as s:
            yield s

    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override
    app.dependency_overrides[get_provider] = lambda: ExtractingProvider(PROPOSED)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        c.maker = maker  # type: ignore[attr-defined]
        yield c
    await engine.dispose()
    get_settings.cache_clear()


async def _matter(client, user, **kw):
    body = {"topic": "contract", "jurisdiction": "lagos", **kw}
    return (await client.post("/v1/inquiries", headers=_auth(user), json=body)).json()


async def _ask(client, user, inq_id, text=MESSAGE):
    r = await client.post(f"/v1/inquiries/{inq_id}/messages", headers=_auth(user),
                          json={"message": text, "client_request_id": uuid.uuid4().hex})
    assert r.status_code == 202, r.text
    accepted = r.json()
    async with client.maker() as worker:
        claim = await processor.claim_job(worker, accepted["job_id"])
        result = await processor.process(worker, ExtractingProvider(PROPOSED), claim)
        assert result["outcome"] == "answered", result
    status = await client.get(f"/v1/inquiries/{inq_id}/requests/{accepted['request_id']}",
                              headers=_auth(user))
    assert status.status_code == 200, status.text
    return status.json()["reply"]


async def _confirm(client, user, fact_id):
    r = await client.post(f"/v1/facts/{fact_id}/confirm", headers=_auth(user))
    assert r.status_code == 200, r.text
    return r.json()


# --- persistence -------------------------------------------------------------
async def test_timeline_persists_and_matters_are_listed(client):
    user = "user_" + uuid.uuid4().hex
    inq = await _matter(client, user)
    await _ask(client, user, inq["id"])
    # "Reload": a fresh request lists the matter and replays its timeline.
    matters = (await client.get("/v1/inquiries", headers=_auth(user))).json()["matters"]
    assert [m["id"] for m in matters] == [inq["id"]]
    turns = (await client.get(f"/v1/inquiries/{inq['id']}/timeline",
                              headers=_auth(user))).json()["turns"]
    assert [t["role"] for t in turns] == ["user", "agent"]
    assert turns[0]["text"] == MESSAGE
    assert turns[1]["text"]
    assert [t["seq"] for t in turns] == sorted(t["seq"] for t in turns)
    # Each turn carries its time, so the conversation can show when it was said.
    assert all(datetime.fromisoformat(t["created_at"]) for t in turns)


async def test_other_user_gets_404_and_sees_no_matters(client):
    owner = "user_" + uuid.uuid4().hex
    attacker = "user_" + uuid.uuid4().hex
    inq = await _matter(client, owner)
    await _ask(client, owner, inq["id"])
    r = await client.get(f"/v1/inquiries/{inq['id']}/timeline", headers=_auth(attacker))
    assert r.status_code == 404
    assert (await client.get("/v1/inquiries", headers=_auth(attacker))
            ).json()["matters"] == []
    # Attacker cannot post into the owner's matter either.
    r = await client.post(f"/v1/inquiries/{inq['id']}/messages", headers=_auth(attacker),
                          json={"message": "hi", "client_request_id": uuid.uuid4().hex})
    assert r.status_code == 404


async def test_network_events_are_persisted_on_the_timeline(client):
    firm_a = await _console_publish(client, "Firm A", '{"service_query": "automatic"}')
    firm_b = await _console_publish(client, "Firm B", '{"service_query": "human_required"}')
    user = "user_" + uuid.uuid4().hex
    me = (await client.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    inq = await _matter(client, user)
    q = "Do you handle contract disputes?"
    mandate = await _preview_and_grant(client, user, me, [firm_a, firm_b], inq["id"], [],
                                       question=q)
    for firm in (firm_a, firm_b):
        thread = (await client.post("/v1/agent-network/threads", headers=_auth(user), json={
            "initiator_agent_id": me, "recipient_agent_id": firm["agent_id"],
            "matter_id": inq["id"]})).json()["thread_id"]
        r = await client.post(f"/v1/agent-network/messages?acting_agent_id={me}",
                              headers=_auth(user), json={
            "thread_id": thread, "client_message_id": "a_" + uuid.uuid4().hex,
            "recipient_agent_id": firm["agent_id"], "message_type": "service_query",
            "purpose": "service query", "payload": q,
            "mandate_id": mandate, "disclosed_fact_keys": []})
        assert r.status_code == 202, r.text
    async with client.maker() as s:
        while await processor.run_once(s, MockProvider()) is not None:
            pass
    turns = (await client.get(f"/v1/inquiries/{inq['id']}/timeline",
                              headers=_auth(user))).json()["turns"]
    kinds = [t["kind"] for t in turns if t["role"] == "event"]
    assert kinds.count("mandate_granted") == 1
    assert kinds.count("request_sent") == 2
    assert "reply" in kinds and "waiting" in kinds
    reply = next(t for t in turns if t["kind"] == "reply")
    assert reply["data"]["reply_text"]                        # real text, not canned
    assert reply["data"]["provenance"] == "automated_under_policy"
    assert reply["data"]["recipient_display_name"] == "Firm A assistant"
    assert reply["data"]["responding_owner_display_name"]
    waiting = next(t for t in turns if t["kind"] == "waiting")
    assert waiting["data"]["recipient_display_name"] == "Firm B assistant"
    assert "reply_text" not in waiting["data"]
    # Another user cannot read these events.
    other = "user_" + uuid.uuid4().hex
    assert (await client.get(f"/v1/inquiries/{inq['id']}/timeline",
                             headers=_auth(other))).status_code == 404


# --- deliberate extraction ---------------------------------------------------
async def test_extraction_yields_discrete_candidates_with_provenance(client):
    user = "user_" + uuid.uuid4().hex
    inq = await _matter(client, user)
    reply = await _ask(client, user, inq["id"])
    assert reply["confirmed_facts"] == []          # nothing auto-confirmed
    cands = {f["key"]: f for f in reply["candidate_facts"]}
    assert set(cands) == {"counterparty", "amount", "mood"}  # discrete, not one "note"
    assert "note" not in cands
    turns = (await client.get(f"/v1/inquiries/{inq['id']}/timeline",
                              headers=_auth(user))).json()["turns"]
    user_turn = next(t for t in turns if t["role"] == "user")
    for f in cands.values():
        assert f["confirmation_state"] == "candidate"
        assert f["origin"] == "extracted"
        assert f["source_turn_id"] == user_turn["id"]       # provenance to the turn
        assert f["source_quote"] and f["source_quote"] in MESSAGE
    assert cands["amount"]["controlled_key"] is True
    assert cands["mood"]["controlled_key"] is False         # unknown key is flagged


async def test_candidate_fact_cannot_be_disclosed_until_confirmed(client):
    firm = await _console_publish(client, "Firm X", '{"service_query": "human_required"}')
    user = "user_" + uuid.uuid4().hex
    me = (await client.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    inq = await _matter(client, user)
    reply = await _ask(client, user, inq["id"])
    amount = next(f for f in reply["candidate_facts"] if f["key"] == "amount")

    def preview():
        return client.post("/v1/mandates/preview", headers=_auth(user), json={
            "grantee_agent_id": me, "goal": "g", "question": "Q?", "matter_id": inq["id"],
            "recipient_agent_ids": [firm["agent_id"]], "message_types": ["service_query"],
            "requested_fact_keys": ["amount"]})

    assert (await preview()).status_code == 422          # candidate: refused
    await _confirm(client, user, amount["id"])
    ok = await preview()
    assert ok.status_code == 200, ok.text                 # confirmed: now shareable
    assert ok.json()["shared_facts"][0]["value"] == "500000"


async def test_rejected_candidate_is_gone_and_never_shareable(client):
    user = "user_" + uuid.uuid4().hex
    inq = await _matter(client, user)
    reply = await _ask(client, user, inq["id"])
    mood = next(f for f in reply["candidate_facts"] if f["key"] == "mood")
    r = await client.post(f"/v1/facts/{mood['id']}/reject", headers=_auth(user))
    assert r.status_code == 200
    summary = (await client.get(f"/v1/inquiries/{inq['id']}/summary",
                                headers=_auth(user))).json()
    assert "mood" not in {f["key"] for f in summary["open_questions"] + summary["confirmed_facts"]}
    # Another user cannot confirm/reject the owner's facts.
    other = "user_" + uuid.uuid4().hex
    amt = next(f for f in reply["candidate_facts"] if f["key"] == "amount")
    assert (await client.post(f"/v1/facts/{amt['id']}/confirm",
                              headers=_auth(other))).status_code == 404


# --- If-Match ----------------------------------------------------------------
async def test_patch_requires_if_match_and_supersedes(client):
    user = "user_" + uuid.uuid4().hex
    inq = await _matter(client, user)
    amount = next(f for f in (await _ask(client, user, inq["id"]))["candidate_facts"]
                  if f["key"] == "amount")
    await _confirm(client, user, amount["id"])
    url = f"/v1/facts/{amount['id']}"
    missing = await client.patch(url, headers=_auth(user), json={"new_value": "750000"})
    assert missing.status_code == 428
    stale = await client.patch(url, headers={**_auth(user), "If-Match": "7"},
                               json={"new_value": "750000"})
    assert stale.status_code == 412
    ok = await client.patch(url, headers={**_auth(user), "If-Match": str(amount["version"])},
                            json={"new_value": "750000"})
    assert ok.status_code == 200, ok.text
    new = ok.json()
    assert new["version"] == amount["version"] + 1 and new["value"] == "750000"
    assert new["confirmation_state"] == "confirmed"
    async with client.maker() as s:
        old = await s.get(Fact, amount["id"])
        assert old.confirmation_state == "superseded"
        assert (await s.get(Fact, new["id"])).supersedes_id == old.id
    summary = (await client.get(f"/v1/inquiries/{inq['id']}/summary",
                                headers=_auth(user))).json()
    assert [f["value"] for f in summary["confirmed_facts"] if f["key"] == "amount"] == ["750000"]
    # The old version can no longer be corrected (its version is stale).
    again = await client.patch(url, headers={**_auth(user), "If-Match": "1"},
                               json={"new_value": "1"})
    assert again.status_code == 412
    # Another user gets 404 even with a valid If-Match.
    other = await client.patch(f"/v1/facts/{new['id']}",
                               headers={**_auth("user_" + uuid.uuid4().hex), "If-Match": "2"},
                               json={"new_value": "x"})
    assert other.status_code == 404


# --- atomic invalidation -----------------------------------------------------
async def _dependents(client):
    """A matter with a confirmed 'amount', an OPEN preview, a GRANTED unused
    mandate and a PENDING review whose request disclosed 'amount'."""
    firm = await _console_publish(client, "Firm D", '{"service_query": "human_required"}')
    user = "user_" + uuid.uuid4().hex
    me = (await client.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    inq = await _matter(client, user)
    amount = next(f for f in (await _ask(client, user, inq["id"]))["candidate_facts"]
                  if f["key"] == "amount")
    await _confirm(client, user, amount["id"])
    q = "Do you handle this?"
    # 1. A mandate used once -> a pending review that disclosed 'amount'.
    used = await _preview_and_grant(client, user, me, [firm], inq["id"], ["amount"], question=q)
    await api_clear_screening(client, client_sub=user, matter_id=inq["id"],
                              firm_sub=firm["sub"], recipient_agent_id=firm["agent_id"])
    thread = (await client.post("/v1/agent-network/threads", headers=_auth(user), json={
        "initiator_agent_id": me, "recipient_agent_id": firm["agent_id"],
        "matter_id": inq["id"]})).json()["thread_id"]
    r = await client.post(f"/v1/agent-network/messages?acting_agent_id={me}",
                          headers=_auth(user), json={
        "thread_id": thread, "client_message_id": "a_" + uuid.uuid4().hex,
        "recipient_agent_id": firm["agent_id"], "message_type": "service_query",
        "purpose": "p", "payload": q, "mandate_id": used,
        "disclosed_fact_keys": ["amount"]})
    assert r.status_code == 202 and r.json()["state"] == "awaiting_disclosure"
    held = (await client.get(f"/v1/inquiries/{inq['id']}/disclosures", headers=_auth(user))).json()
    row = held["disclosures"][0]
    approval = {key: row[key] for key in ("screening_id", "screening_revision", "package_hash")}
    sent = await client.post(f"/v1/disclosures/{row['id']}/approve", headers=_auth(user),
                             json=approval)
    assert sent.status_code == 202 and sent.json()["job_id"]
    async with client.maker() as s:
        while await processor.run_once(s, MockProvider()) is not None:
            pass
    inbox = (await client.get("/v1/reviews/inbox", headers=_auth(firm["sub"]))).json()
    review = inbox["reviews"][0]
    # 2. A second, granted-but-unused mandate sharing 'amount'.
    unused = await _preview_and_grant(client, user, me, [firm], inq["id"], ["amount"],
                                      question="Second question?")
    # 3. An open (ungranted) preview sharing 'amount'.
    pv = (await client.post("/v1/mandates/preview", headers=_auth(user), json={
        "grantee_agent_id": me, "goal": "g", "question": "Third?", "matter_id": inq["id"],
        "recipient_agent_ids": [firm["agent_id"]],
        "message_types": ["service_query"], "requested_fact_keys": ["amount"]})).json()
    return dict(client=client, user=user, me=me, inq=inq, amount=amount, firm=firm,
                review=review, used=used, unused=unused, preview_hash=pv["preview_hash"],
                thread=thread)


def _correct(d, value="750000"):
    return d["client"].patch(
        f"/v1/facts/{d['amount']['id']}",
        headers={**_auth(d["user"]), "If-Match": str(d["amount"]["version"])},
        json={"new_value": value})


async def test_correction_invalidates_every_dependent(client):
    d = await _dependents(client)
    ok = await _correct(d)
    assert ok.status_code == 200, ok.text
    # Dependent open preview is stale: the grant is refused with 409.
    grant = await client.post("/v1/mandates", headers=_auth(d["user"]),
                              json={"preview_hash": d["preview_hash"]})
    assert grant.status_code == 409
    # Dependent pending review is invalidated: approval is refused.
    approve = await client.post(f"/v1/reviews/{d['review']['review_id']}/approve",
                                headers=_auth(d["firm"]["sub"]),
                                json={"reply_scope": SCOPE,
                                      "approved_content": d["review"]["draft_content"]})
    assert approve.status_code == 409
    async with client.maker() as s:
        review = await s.get(HumanReview, d["review"]["review_id"])
        assert review.state == "invalidated" and review.sent_message_id is None
        previews = (await s.execute(select(MandatePreview).where(
            MandatePreview.preview_hash == d["preview_hash"]))).scalars().all()
        assert [p.state for p in previews] == ["stale"]
        # Granted-but-unused mandate needs re-consent (stricter option).
        unused = await s.get(AgentMandate, d["unused"])
        assert unused.needs_reconsent is True and unused.state == "active"
        # A PARTLY used mandate (1 of max_messages sent) still has budget, so a
        # later send would disclose the corrected, never-previewed value: flagged.
        used = await s.get(AgentMandate, d["used"])
        assert 0 < used.messages_used < used.max_messages
        assert used.needs_reconsent is True
    # The unused mandate cannot be used to send until the user re-consents.
    thread = d["thread"]
    sent = await client.post(f"/v1/agent-network/messages?acting_agent_id={d['me']}",
                             headers=_auth(d["user"]), json={
        "thread_id": thread, "client_message_id": "a_" + uuid.uuid4().hex,
        "recipient_agent_id": d["firm"]["agent_id"], "message_type": "service_query",
        "purpose": "p", "payload": "Second question?", "mandate_id": d["unused"],
        "disclosed_fact_keys": ["amount"]})
    assert sent.status_code == 403 and "re-consent" in sent.json()["message"]


async def test_fully_used_mandate_is_not_flagged(client):
    d = await _dependents(client)
    async with client.maker() as s:
        m = await s.get(AgentMandate, d["used"])
        m.messages_used = m.max_messages          # budget exhausted: cannot send again
        await s.commit()
    assert (await _correct(d)).status_code == 200
    async with client.maker() as s:
        assert (await s.get(AgentMandate, d["used"])).needs_reconsent is False
        assert (await s.get(AgentMandate, d["unused"])).needs_reconsent is True


async def test_correction_does_not_touch_other_matters_reviews(client):
    a = await _dependents(client)
    b = await _dependents(client)               # another user, another matter
    assert a["inq"]["id"] != b["inq"]["id"]
    assert (await _correct(a)).status_code == 200
    async with client.maker() as s:
        assert (await s.get(HumanReview, a["review"]["review_id"])).state == "invalidated"
        assert (await s.get(HumanReview, b["review"]["review_id"])).state == "pending"
        assert (await s.get(AgentMandate, b["used"])).needs_reconsent is False
        assert (await s.get(AgentMandate, b["unused"])).needs_reconsent is False
    approve = await client.post(f"/v1/reviews/{b['review']['review_id']}/approve",
                                headers=_auth(b["firm"]["sub"]),
                                json={"reply_scope": SCOPE,
                                      "approved_content": b["review"]["draft_content"]})
    assert approve.status_code == 200, approve.text


async def test_concurrent_corrections_with_same_if_match_one_wins(client):
    user = "user_" + uuid.uuid4().hex
    inq = await _matter(client, user)
    amount = next(f for f in (await _ask(client, user, inq["id"]))["candidate_facts"]
                  if f["key"] == "amount")
    await _confirm(client, user, amount["id"])
    headers = {**_auth(user), "If-Match": str(amount["version"])}

    async def _patch(value):
        return await client.patch(f"/v1/facts/{amount['id']}", headers=headers,
                                  json={"new_value": value})
    results = await asyncio.gather(_patch("111"), _patch("222"))
    assert sorted(r.status_code for r in results) == [200, 412], [r.text for r in results]
    async with client.maker() as s:
        facts = (await s.execute(select(Fact).where(
            Fact.inquiry_id == inq["id"], Fact.key == "amount"))).scalars().all()
        current = [f for f in facts if f.confirmation_state != "superseded"]
        assert len(current) == 1 and current[0].version == 2
        assert len(facts) == 2


async def test_legacy_mandate_without_question_cannot_send(client):
    d = await _dependents(client)
    async with client.maker() as s:
        m = await s.get(AgentMandate, d["unused"])
        m.question = ""                          # legacy row from before question binding
        await s.commit()
    sent = await client.post(f"/v1/agent-network/messages?acting_agent_id={d['me']}",
                             headers=_auth(d["user"]), json={
        "thread_id": d["thread"], "client_message_id": "a_" + uuid.uuid4().hex,
        "recipient_agent_id": d["firm"]["agent_id"], "message_type": "service_query",
        "purpose": "p", "payload": "Any question at all?", "mandate_id": d["unused"],
        "disclosed_fact_keys": ["amount"]})
    assert sent.status_code == 403 and "re-consent required" in sent.json()["message"]


async def test_failed_invalidation_rolls_back_the_whole_correction(client, monkeypatch):
    d = await _dependents(client)
    from app.services import inquiry_service as svc
    real = svc._invalidate_dependents

    async def _partial_then_fail(session, **kw):
        await real(session, **kw)          # mutates previews/mandates/reviews...
        raise svc.InvalidationError("injected failure after partial invalidation")

    with monkeypatch.context() as m:
        m.setattr(svc, "_invalidate_dependents", _partial_then_fail)
        r = await _correct(d)
    assert r.status_code == 500 and r.json()["code"] == "correction_rolled_back"
    async with client.maker() as s:
        facts = (await s.execute(select(Fact).where(
            Fact.inquiry_id == d["inq"]["id"], Fact.key == "amount"))).scalars().all()
        assert [(f.version, f.confirmation_state, f.value) for f in facts] == [
            (1, "confirmed", "500000")]                      # no new version, no supersede
        assert (await s.get(HumanReview, d["review"]["review_id"])).state == "pending"
        assert (await s.get(AgentMandate, d["unused"])).needs_reconsent is False
        previews = (await s.execute(select(MandatePreview).where(
            MandatePreview.preview_hash == d["preview_hash"]))).scalars().all()
        assert [p.state for p in previews] == ["open"]
    # Everything still works afterwards: the preview is grantable, review approvable.
    assert (await client.post("/v1/mandates", headers=_auth(d["user"]),
                              json={"preview_hash": d["preview_hash"]})).status_code == 201


async def test_thread_cannot_attach_another_users_matter(client):
    owner = "user_" + uuid.uuid4().hex
    attacker = "user_" + uuid.uuid4().hex
    firm = await _console_publish(client, "Firm T", '{"service_query": "human_required"}')
    inq = await _matter(client, owner)
    me = (await client.get("/v1/my-agent", headers=_auth(attacker))).json()["agent_id"]
    r = await client.post("/v1/agent-network/threads", headers=_auth(attacker), json={
        "initiator_agent_id": me, "recipient_agent_id": firm["agent_id"],
        "matter_id": inq["id"]})
    assert r.status_code == 404


async def test_changing_matter_topic_or_jurisdiction_invalidates_consent_and_reviews(client):
    d = await _dependents(client)
    inq = d["inq"]
    changed = await d["client"].patch(
        f"/v1/inquiries/{inq['id']}", headers=_auth(d["user"]),
        json={"jurisdiction": "Abuja", "topic": "employment"})
    assert changed.status_code == 200, changed.text
    grant = await client.post("/v1/mandates", headers=_auth(d["user"]),
                              json={"preview_hash": d["preview_hash"]})
    assert grant.status_code == 409
    async with client.maker() as s:
        assert (await s.get(HumanReview, d["review"]["review_id"])).state == "invalidated"
        assert (await s.get(AgentMandate, d["unused"])).needs_reconsent is True
        assert (await s.get(AgentMandate, d["used"])).needs_reconsent is True


async def test_unchanged_matter_fields_do_not_invalidate(client):
    d = await _dependents(client)
    async with client.maker() as s:
        from app.models.inquiry import Inquiry

        current = await s.get(Inquiry, d["inq"]["id"])
        topic, jurisdiction = current.topic, current.jurisdiction
    same = await d["client"].patch(
        f"/v1/inquiries/{d['inq']['id']}", headers=_auth(d["user"]),
        json={"jurisdiction": jurisdiction, "topic": topic, "desired_outcome": "new outcome"})
    assert same.status_code == 200, same.text
    async with client.maker() as s:
        assert (await s.get(HumanReview, d["review"]["review_id"])).state == "pending"
        assert (await s.get(AgentMandate, d["unused"])).needs_reconsent is False


async def test_non_numeric_if_match_on_matter_update_is_a_client_error(client):
    d = await _dependents(client)
    bad = await d["client"].patch(
        f"/v1/inquiries/{d['inq']['id']}", headers={**_auth(d["user"]), "If-Match": "abc"},
        json={"desired_outcome": "x"})
    assert bad.status_code == 400
