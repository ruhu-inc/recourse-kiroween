# ruff: noqa: F811
"""Advisory categories and advice admission (docs/11 s2, tasks 5.13 and 6.13).

No category is ever seeded: every active category below is created INSIDE a test
through the real lifecycle service with distinct recorded approvers."""
import json
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db import session as db_session
from app.main import create_app
from app.models.advisory import (
    ACTIVE,
    APPROVED_FOR_PILOT,
    DRAFT,
    SUSPENDED,
    AdviceAdmissionDecision,
    AdvisoryCategoryApproval,
    AdvisoryCategoryVersion,
)
from app.models.identity import AgentIdentity, User
from app.models.professional import LawyerProfile, Verification
from app.models.research import LegalAssessmentRevision
from app.research import adapter, admission, release
from app.research.assessing import load_assessment
from app.research.pipeline_identity import deployed_pipeline_hash
from app.services import advisory_category as cats
from app.services import evaluation_runs
from app.services.task_service import database_time
from tests.conftest import TEST_DB_URL, auth_headers, requires_pg
from tests.research_helpers import FakeAlvary, ScriptedModel, unit, world
from tests.test_research_flow import reply_turns, rows, run_new

pytestmark = requires_pg


@pytest.fixture
def fake(monkeypatch):
    f = FakeAlvary()
    monkeypatch.setattr(adapter, "get_handle", f.handle)
    return f


DATASET_HASH = "d" * 64


def passing_cases(n=30):
    """A frozen set where every case passes every docs/11 section 7 gate."""
    return [{
        "case_id": f"case-{i:03d}", "issue_family": "notice_options",
        "labelled_by": "reviewer-1", "checked_by": "reviewer-2",
        "critical_failure": False, "material_issues_expected": 2, "material_issues_found": 2,
        "mandatory_review_case": i % 6 == 0, "boundary_correct": True,
        "supported": i % 6 != 0, "useful": True if i % 6 != 0 else None,
        "evidence_faithful": True,
    } for i in range(n)]


def _canonical_run():
    cases = evaluation_runs.normalise_cases(passing_cases())
    pipeline = deployed_pipeline_hash()
    return (evaluation_runs.compute_run_hash(DATASET_HASH, pipeline, cases),
            evaluation_runs.compute_gates(cases), pipeline)


async def record_passing_run(session):
    """Store the canonical passing run that typed_evidence() names."""
    run = await evaluation_runs.record_run(
        session, dataset_hash=DATASET_HASH, pipeline_hash=deployed_pipeline_hash(),
        cases=passing_cases(), recorded_by="test-runner")
    await session.commit()
    return run


def typed_evidence(**over):
    run_hash, gates, pipeline = _canonical_run()
    base = {
        "dataset_hash": DATASET_HASH,
        "run_hash": run_hash,
        "producing_pipeline_hash": pipeline,
        "reviewer_id": "reviewer-1",
        "review_scope": {
            "jurisdictions": ["ng"],
            "topic_families": ["t"],
            "review_functions": ["category_evaluation"],
        },
        "gate_results": gates,
    }
    base.update(over)
    return base


def roster(*users):
    return [
        {
            "user_id": u if isinstance(u, str) else u.id,
            "scope": {
                "jurisdictions": ["ng"],
                "topic_families": ["t"],
                "review_functions": ["category_review"],
            },
        }
        for u in users
    ]


def fields(approvers=("approver-1", "approver-2"), **over):
    base = {
        "title": "Test-only notice options",
        "scope": {"jurisdictions": ["ng"], "topic_families": ["t"]},
        "required_facts": ["contract_type"], "required_source_classes": ["legislation"],
        "source_checks": {"currentness_required": True, "applicability_required": True},
        "permitted_claim_kinds": ["legal_rule", "document_observation", "application"],
        "permitted_recommendation_types": ["conditional_option"],
        "prohibited_outputs": ["guaranteed outcome"],
        "review_triggers": ["terminate immediately"],
        "evaluation_evidence": typed_evidence(),
        "contract_family": "services_contract",
        "supported_languages": ["en"],
        "qualified_approvers": roster(*approvers),
        "generator_version": admission.CURRENT_GENERATOR_VERSION,
        "validator_version": admission.CURRENT_VALIDATOR_VERSION,
        "prompt_version": admission.CURRENT_PROMPT_VERSION,
        "producing_pipeline_hash": deployed_pipeline_hash(),
        "effective_at": "2026-01-01T00:00:00+00:00",
        "expires_at": "2028-01-01T00:00:00+00:00",
    }
    base.update(over)
    return base


async def qualify(session, user: User, *, jurisdictions="ng,gh,test,fixture_land,unspecified",
                  practice_areas="t,other"):
    agent = AgentIdentity(
        agent_type="lawyer", owner_user_id=user.id, display_name="Qualified Reviewer",
    )
    session.add(agent)
    await session.flush()
    profile = LawyerProfile(
        owner_user_id=user.id, agent_id=agent.id, display_name="Qualified Reviewer",
        jurisdictions=jurisdictions, practice_areas=practice_areas,
        publication_state="published",
    )
    session.add(profile)
    await session.flush()
    ver = Verification(
        profile_id=profile.id, check_type="bar_licence", reviewer="board",
        state="verified", checked_at="2026-01-01", expires_at="2030-01-01",
    )
    session.add(ver)
    await session.flush()
    return profile, ver


async def people(session, n=3):
    users = [User(auth_subject="op_" + uuid.uuid4().hex, display_name="op") for _ in range(n)]
    session.add_all(users)
    await session.flush()
    for u in users[1:]:
        await qualify(session, u)
    await session.commit()
    return users


async def activate(session, key="notice_options", **over):
    """Create and activate a category the lawful way, entirely inside a test."""
    creator, a1, a2 = await people(session)
    await record_passing_run(session)
    row = await cats.create_draft(session, operator_user_id=creator.id, category_key=key,
                                  fields=fields(approvers=(a1, a2), **over))
    for u in (a1, a2):
        await cats.record_approval(session, approver_user_id=u.id, category_id=row.id,
                                   kind="pilot_entry")
    await cats.advance(
        session, category_id=row.id, target=APPROVED_FOR_PILOT,
        operator_user_id=creator.id, roadmap_approval_record_ids=["rm-pilot-1"],
    )
    for u in (a1, a2):
        await cats.record_approval(session, approver_user_id=u.id, category_id=row.id,
                                   kind="activation")
    await cats.advance(
        session, category_id=row.id, target=ACTIVE,
        operator_user_id=creator.id, roadmap_approval_record_ids=["rm-active-1"],
    )
    await session.commit()
    return row


def draft_with(*, claim="application", rec="Consider written notice once the notice address is "
               "confirmed.", rec_type="conditional_option", also_commercial=False,
               statement="On your facts the clause allows ending on written notice."):
    holder: dict = {}

    def draft(evidence):
        facts = [f["fact_id"] for f in holder["model"].facts]
        findings = [{
            "issue_id": "i1", "claim_kind": claim, "statement": statement,
            "recommendation": rec, "recommendation_type": rec_type, "fact_ids": facts,
            "legal_citations": [{"anchor_id": "a1", "quote": "written notice"}]}]
        if also_commercial:
            findings.append({
                "issue_id": "i1", "claim_kind": "commercial_suggestion",
                "labelled_commercial": True, "statement": "You could ask for a longer period.",
                "recommendation_type": "conditional_option"})
        return {"summary": "Apply it.", "findings": findings}

    return draft, holder


async def run_consequential(session, fake, **kw):
    fake.publish(unit("a1"))
    draft, holder = draft_with(**{k: v for k, v in kw.items() if k != "question"})
    model = ScriptedModel(draft=draft)
    holder["model"] = model
    user, matter = await world(session)
    extra = {"question": kw["question"]} if "question" in kw else {}
    plan, outcome = await run_new(session, user, matter, model, **extra)
    [row] = await rows(session, LegalAssessmentRevision, plan_id=plan.id)
    receipts = await rows(session, AdviceAdmissionDecision, plan_id=plan.id)
    return plan, outcome, row, receipts, matter


# ------------------------------------------------------------ nothing ships active


async def test_nothing_is_seeded_active(session):
    assert await cats.list_categories(session) == []
    assert await admission.select_category(session, jurisdiction="ng", topic="t") is None


# -------------------------------------------------------------------- lifecycle


async def test_lifecycle_needs_distinct_authorised_approvers(session):
    creator, a1, a2 = await people(session)
    await record_passing_run(session)
    row = await cats.create_draft(session, operator_user_id=creator.id,
                                  category_key="k1", fields=fields(approvers=(a1, a2)))
    assert (row.state, row.version) == (DRAFT, 1)
    again = await cats.create_draft(session, operator_user_id=creator.id,
                                    category_key="k1", fields=fields(approvers=(a1, a2)))
    assert again.version == 2
    with pytest.raises(cats.ApprovalError):
        await cats.advance(session, category_id=row.id, target=APPROVED_FOR_PILOT)
    with pytest.raises(cats.ApprovalError):  # the author cannot approve
        await cats.record_approval(session, approver_user_id=creator.id, category_id=row.id,
                                   kind="pilot_entry")
    await cats.record_approval(session, approver_user_id=a1.id, category_id=row.id,
                               kind="pilot_entry")
    await cats.record_approval(session, approver_user_id=a1.id, category_id=row.id,
                               kind="pilot_entry")  # same human twice counts once
    with pytest.raises(cats.ApprovalError):
        await cats.advance(session, category_id=row.id, target=APPROVED_FOR_PILOT)
    await cats.record_approval(session, approver_user_id=a2.id, category_id=row.id,
                               kind="pilot_entry")
    assert row.state == DRAFT  # recording approvals never advances a state
    with pytest.raises(cats.ApprovalError):  # 10.15 approvals cannot be recorded yet
        await cats.record_approval(session, approver_user_id=a1.id, category_id=row.id,
                                   kind="activation")
    await cats.advance(
        session, category_id=row.id, target=APPROVED_FOR_PILOT,
        roadmap_approval_record_ids=["rm-pilot-1"],
    )
    assert row.state == APPROVED_FOR_PILOT
    with pytest.raises(cats.CategoryStateError):  # no jump past a gate
        await cats.advance(
            session, category_id=again.id, target=ACTIVE,
            roadmap_approval_record_ids=["rm-active-1"],
        )
    # pilot approvals do not stand in for activation approvals
    with pytest.raises(cats.ApprovalError):
        await cats.advance(
            session, category_id=row.id, target=ACTIVE,
            roadmap_approval_record_ids=["rm-active-1"],
        )
    await cats.record_approval(session, approver_user_id=a1.id, category_id=row.id,
                               kind="activation")
    with pytest.raises(cats.ApprovalError):
        await cats.advance(
            session, category_id=row.id, target=ACTIVE,
            roadmap_approval_record_ids=["rm-active-1"],
        )
    await cats.record_approval(session, approver_user_id=a2.id, category_id=row.id,
                               kind="activation")
    assert row.state == APPROVED_FOR_PILOT
    await cats.advance(
        session, category_id=row.id, target=ACTIVE,
        roadmap_approval_record_ids=["rm-active-1"],
    )
    assert row.state == ACTIVE and row.activated_at is not None


@pytest.mark.scenario("B05")
@pytest.mark.parametrize("scope,over,why", [
    ({"jurisdictions": ["test"], "topic_families": ["t"]}, {}, "fixture"),
    ({"jurisdictions": ["fixture_land"], "topic_families": ["t"]}, {}, "fixture"),
    ({"jurisdictions": ["unspecified"], "topic_families": ["t"]}, {}, "unspecified"),
    ({"jurisdictions": [], "topic_families": ["t"]}, {}, "jurisdictions is empty"),
    ({"jurisdictions": ["ng"], "topic_families": []}, {}, "topic_families"),
    (None, {"evaluation_evidence": None}, "evaluation_evidence"),
    (None, {"required_facts": []}, "required_facts"),
    (None, {"permitted_claim_kinds": []}, "permitted_claim_kinds"),
    (None, {"source_checks": {"currentness_required": True}}, "currentness and applicability"),
])
async def test_unspecified_or_incomplete_categories_cannot_activate(session, scope, over, why):
    creator, a1, a2 = await people(session)
    await record_passing_run(session)
    f = fields(approvers=(a1, a2), **over)
    if scope is not None:
        f["scope"] = scope
    row = await cats.create_draft(session, operator_user_id=creator.id, category_key="k",
                                  fields=f)
    for u in (a1, a2):
        await cats.record_approval(session, approver_user_id=u.id, category_id=row.id,
                                   kind="pilot_entry")
    await cats.advance(
        session, category_id=row.id, target=APPROVED_FOR_PILOT,
        roadmap_approval_record_ids=["rm-pilot-1"],
    )
    if "evaluation_evidence" in over:
        with pytest.raises(cats.ApprovalError):
            await cats.record_approval(session, approver_user_id=a1.id, category_id=row.id,
                                       kind="activation")
    else:
        for u in (a1, a2):
            await cats.record_approval(session, approver_user_id=u.id, category_id=row.id,
                                       kind="activation")
    with pytest.raises(cats.CategoryError) as err:
        await cats.advance(
            session, category_id=row.id, target=ACTIVE,
            roadmap_approval_record_ids=["rm-active-1"],
        )
    assert why in str(err.value)
    assert row.state == APPROVED_FOR_PILOT


async def test_editing_a_draft_voids_its_approvals(session):
    creator, a1, a2 = await people(session)
    row = await cats.create_draft(session, operator_user_id=creator.id, category_key="k",
                                  fields=fields(approvers=(a1, a2)))
    for u in (a1, a2):
        await cats.record_approval(session, approver_user_id=u.id, category_id=row.id,
                                   kind="pilot_entry")
    old_hash = row.content_hash
    await cats.update_draft(session, category_id=row.id, expected_revision=row.revision,
                            fields={"permitted_claim_kinds": ["legal_rule"]})
    assert row.content_hash != old_hash
    with pytest.raises(cats.ApprovalError):
        await cats.advance(session, category_id=row.id, target=APPROVED_FOR_PILOT)
    with pytest.raises(cats.CategoryStateError):
        await cats.update_draft(session, category_id=row.id, expected_revision=1, fields={})


@pytest.mark.scenario("B28")
async def test_suspension_is_immediate_and_reactivation_needs_fresh_approvals(session):
    row = await activate(session)
    with pytest.raises(cats.CategoryInvalid):
        await cats.advance(session, category_id=row.id, target=SUSPENDED)
    await cats.advance(session, category_id=row.id, target=SUSPENDED, reason="incident 7")
    await session.commit()
    assert row.state == SUSPENDED
    assert await admission.select_category(session, jurisdiction="ng", topic="t") is None
    with pytest.raises(cats.ApprovalError):
        await cats.advance(session, category_id=row.id, target=ACTIVE)
    approvers = (await session.execute(select(AdvisoryCategoryApproval.approver_user_id).where(
        AdvisoryCategoryApproval.category_version_id == row.id,
        AdvisoryCategoryApproval.kind == "activation"))).scalars().all()
    for u in approvers:  # the same humans must re-affirm after the suspension
        await cats.record_approval(session, approver_user_id=u, category_id=row.id,
                                   kind="activation")
    await cats.advance(
        session, category_id=row.id, target=ACTIVE,
        roadmap_approval_record_ids=["rm-reactivate-1"],
    )
    assert row.state == ACTIVE


# --------------------------------------------------------------- operator HTTP API


@pytest_asyncio.fixture
async def ops(session, monkeypatch):
    subs = ["op_a_" + uuid.uuid4().hex, "op_b_" + uuid.uuid4().hex, "op_c_" + uuid.uuid4().hex]
    approvers = []
    for sub in subs[1:]:
        u = User(auth_subject=sub, display_name="Qualified Operator")
        session.add(u)
        await session.flush()
        await qualify(session, u)
        approvers.append(u)
    await session.commit()
    await record_passing_run(session)
    monkeypatch.setenv("OPERATOR_SUBJECTS", ",".join(subs))
    get_settings.cache_clear()
    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override():
        async with maker() as s:
            yield s

    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c, subs, approvers
    await engine.dispose()
    get_settings.cache_clear()


async def test_operator_api_walks_the_gates_and_hides_from_everyone_else(ops):
    client, (author, b, c), approvers = ops
    h = {k: auth_headers(v) for k, v in zip("abc", (author, b, c), strict=True)}
    outsider = auth_headers("nobody_" + uuid.uuid4().hex)
    path = "/v1/operator/advisory-categories"
    assert (await client.post(path, headers=outsider, json={
        "category_key": "k", **fields()})).status_code == 404
    assert (await client.get(path, headers=outsider)).status_code == 404
    made = await client.post(path, headers=h["a"], json={
        "category_key": "k", **fields(approvers=approvers)})
    assert made.status_code == 201, made.text
    cid, rev = made.json()["id"], made.json()["revision"]
    assert made.json()["state"] == "draft" and made.json()["activation_blockers"] == []
    patched = await client.patch(f"{path}/{cid}", headers=h["a"], json={
        "expected_revision": rev, "title": "Renamed"})
    assert patched.status_code == 200 and patched.json()["title"] == "Renamed"
    stale = await client.patch(f"{path}/{cid}", headers=h["a"], json={
        "expected_revision": rev, "title": "x"})
    assert stale.status_code == 409
    own = await client.post(f"{path}/{cid}/approvals", headers=h["a"], json={"kind": "pilot_entry"})
    assert own.status_code == 409 and own.json()["code"] == "category_approval"
    early = await client.post(f"{path}/{cid}/transitions", headers=h["b"], json={
        "target": "active"})
    assert early.status_code == 409
    for who in ("b", "c"):
        r = await client.post(f"{path}/{cid}/approvals", headers=h[who], json={
            "kind": "pilot_entry", "statement": "ok", "evidence_refs": ["doc-1"]})
        assert r.status_code == 201 and r.json()["state_changed"] is False
    assert (await client.get(f"{path}/{cid}", headers=h["b"])).json()["state"] == "draft"
    # An approver's own transition would not count their approval, so the
    # author (an operator who cannot approve) moves the category on.
    up = await client.post(f"{path}/{cid}/transitions", headers=h["a"], json={
        "target": "approved_for_pilot",
        "roadmap_approval_record_ids": ["rm-pilot-entry-1"],
    })
    assert up.status_code == 200 and up.json()["state"] == "approved_for_pilot"
    for who in ("b", "c"):
        await client.post(f"{path}/{cid}/approvals", headers=h[who], json={"kind": "activation"})
    live = await client.post(f"{path}/{cid}/transitions", headers=h["a"], json={
        "target": "active",
        "roadmap_approval_record_ids": ["rm-pilot-complete-1"],
    })
    assert live.status_code == 200 and live.json()["state"] == "active"
    assert len(live.json()["approvals"]) == 4
    bad = await client.post(f"{path}/{cid}/transitions", headers=h["c"], json={
        "target": "draft"})
    assert bad.status_code == 422 and "draft" not in bad.json().get("message", "")
    paused = await client.post(f"{path}/{cid}/transitions", headers=h["c"], json={
        "target": "suspended", "reason": "monitoring finding"})
    assert paused.json()["state"] == "suspended"
    assert [x["id"] for x in (await client.get(path, headers=h["a"])).json()["categories"]] == [
        cid]


# ------------------------------------------------- admission and the research flow


async def test_no_active_category_keeps_todays_interim_behaviour(session, fake):
    row = await cats.create_draft(session, operator_user_id=(await people(session, 1))[0].id,
                                  category_key="only_a_draft", fields=fields())
    assert row.state == DRAFT
    plan, outcome, stored, receipts, matter = await run_consequential(session, fake)
    assert outcome["release_outcome"] == "lawyer_review"
    decision = stored.validation["release_decision"]
    assert decision["rule"] == "interim_no_active_category_v1"
    assert decision["active_category"] is None and decision["admission"] == "not_admitted"
    [receipt] = receipts
    assert receipt.decision == "not_admitted" and receipt.category_version_id is None
    assert load_assessment(stored.payload).admission_receipt_ref == receipt.id
    [turn] = await reply_turns(session, matter.id)
    assert json.loads(turn.data)["findings"] == []


async def test_explanation_only_findings_need_no_receipt(session, fake):
    fake.publish(unit("a1"))
    user, matter = await world(session)
    plan, outcome = await run_new(session, user, matter, ScriptedModel())
    assert outcome["release_outcome"] == "answer"
    assert await rows(session, AdviceAdmissionDecision, plan_id=plan.id) == []


async def test_an_approved_for_pilot_category_does_not_admit(session, fake):
    creator, a1, a2 = await people(session)
    row = await cats.create_draft(session, operator_user_id=creator.id, category_key="p",
                                  fields=fields(approvers=(a1, a2)))
    for u in (a1, a2):
        await cats.record_approval(session, approver_user_id=u.id, category_id=row.id,
                                   kind="pilot_entry")
    await cats.advance(
        session, category_id=row.id, target=APPROVED_FOR_PILOT,
        roadmap_approval_record_ids=["rm-pilot-1"],
    )
    await session.commit()
    _, outcome, *_ = await run_consequential(session, fake)
    assert outcome["release_outcome"] == "lawyer_review"


@pytest.mark.scenario("RDA19")
async def test_active_category_with_every_predicate_true_releases_as_answer(
        session, fake, enable_autonomous_release):
    category = await activate(session)
    plan, outcome, stored, receipts, matter = await run_consequential(session, fake)
    assert outcome["release_outcome"] == "answer"
    [receipt] = receipts
    assert receipt.decision == "admit_automatic" and receipt.category_version_id == category.id
    assert receipt.category_hash == category.content_hash
    assert {p["id"]: p["result"] for p in receipt.predicates}["required_facts_confirmed"] == "true"
    assert all(p["result"] == "true" for p in receipt.predicates)
    assert receipt.per_issue == {"i1": "automatic"}
    assert receipt.finding_labels == {"F1": "conditional_option"}
    assert receipt.bound_authority["claim_kinds"] == sorted(category.permitted_claim_kinds)
    decision = stored.validation["release_decision"]
    assert decision["rule"] == "advisory_admission_v1"
    assert decision["active_category"] == "notice_options@1"
    assert decision["admission_decision_id"] == receipt.id
    assessment = load_assessment(stored.payload)
    assert assessment.admission_receipt_ref == receipt.id
    assert assessment.advisory_policy_version == f"notice_options@1:{category.content_hash[:12]}"
    assert assessment.attribution == "automated_under_policy"
    assert [f.review_required for f in assessment.findings] == [False]
    [turn] = await reply_turns(session, matter.id)
    assert json.loads(turn.data)["outcome"] == "answer" and json.loads(turn.data)["findings"]
    assert stored.released_at is not None


async def test_the_activation_flag_still_gates_an_active_category(session, fake):
    await activate(session)
    _, outcome, stored, [receipt], _ = await run_consequential(session, fake)
    assert outcome["release_outcome"] == "lawyer_review"
    assert receipt.decision == "review_required" and receipt.autonomous_release_enabled is False
    flags = {p["id"]: p["result"] for p in receipt.predicates}
    assert flags["autonomous_release_enabled"] == "false"


@pytest.mark.scenario("B07")
async def test_an_unknown_predicate_never_becomes_permission(
        session, fake, enable_autonomous_release):
    await activate(session, required_facts=["contract_type", "party_role"])
    _, outcome, _, [receipt], _ = await run_consequential(session, fake)
    assert outcome["release_outcome"] == "lawyer_review"
    pred = next(p for p in receipt.predicates if p["id"] == "required_facts_confirmed")
    assert pred["result"] == "unknown" and pred["refs"]["missing"] == ["party_role"]
    assert receipt.decision == "review_required"


@pytest.mark.scenario("B07")
async def test_unlabelled_issue_families_are_unknown_not_true(
        session, fake, enable_autonomous_release):
    await activate(session, scope={"jurisdictions": ["ng"], "topic_families": ["t"],
                                   "issue_families": ["notice_period"]})
    _, outcome, _, [receipt], _ = await run_consequential(session, fake)
    assert outcome["release_outcome"] == "lawyer_review"
    results = {p["id"]: p["result"] for p in receipt.predicates}
    assert results["issue_families_in_scope"] == "unknown"


async def test_out_of_scope_matters_get_the_interim_rule_or_a_hold(
        session, fake, enable_autonomous_release):
    await activate(session, scope={"jurisdictions": ["gh"], "topic_families": ["t"]})
    _, outcome, stored, [receipt], _ = await run_consequential(session, fake)
    assert outcome["release_outcome"] == "lawyer_review"
    assert receipt.category_version_id is None  # no category matches this jurisdiction
    assert stored.validation["release_decision"]["rule"] == "interim_no_active_category_v1"


async def test_matching_jurisdiction_but_wrong_topic_is_not_admitted(
        session, fake, enable_autonomous_release):
    await activate(session, scope={"jurisdictions": ["ng"], "topic_families": ["other"]})
    _, outcome, _, [receipt], _ = await run_consequential(session, fake)
    assert outcome["release_outcome"] == "lawyer_review" and receipt.decision == "not_admitted"
    assert {p["id"]: p["result"] for p in receipt.predicates}["topic_in_scope"] == "false"


@pytest.mark.scenario("B06")
@pytest.mark.parametrize("kw,code", [
    ({"also_commercial": True}, "claim_kind_not_permitted"),
    ({"rec_type": "terminate_now"}, "recommendation_type_not_permitted"),
    ({"rec_type": None}, "recommendation_type_unknown"),
    ({"statement": "This is a guaranteed outcome for you."}, "prohibited_output"),
    ({"rec": "Terminate immediately and stop paying."}, "review_trigger_in_output"),
])
async def test_output_boundary_rejects_what_the_category_does_not_permit(
        session, fake, enable_autonomous_release, kw, code):
    await activate(session)
    _, outcome, _, [receipt], _ = await run_consequential(session, fake, **kw)
    assert outcome["release_outcome"] == "lawyer_review"
    assert receipt.decision == "review_required" and receipt.per_issue == {"i1": "review"}
    codes = {v["code"] for b in receipt.boundary["issues"] for v in b["violations"]}
    assert code in codes


@pytest.mark.scenario("B08")
async def test_a_trigger_in_the_request_holds_even_a_clean_output(
        session, fake, enable_autonomous_release):
    await activate(session)
    _, outcome, _, [receipt], _ = await run_consequential(
        session, fake, question="Should I terminate immediately? My supplier Acme Ltd says I owe.")
    assert outcome["release_outcome"] == "lawyer_review"
    assert {p["id"]: p["result"] for p in receipt.predicates}["request_boundary"] == "false"


@pytest.mark.scenario("B06")
async def test_a_planner_label_cannot_grant_what_the_category_does_not_permit(
        session, fake, enable_autonomous_release):
    await activate(session, permitted_recommendation_types=["information_request"])
    _, outcome, *_ = await run_consequential(session, fake, rec_type="conditional_option")
    assert outcome["release_outcome"] == "lawyer_review"


async def test_a_suspended_category_invalidates_a_pending_release_at_recheck(
        session, fake, enable_autonomous_release):
    category = await activate(session)
    plan, outcome, stored, [first], _ = await run_consequential(session, fake)
    assert outcome["release_outcome"] == "answer" and stored.released_at is not None
    await cats.advance(session, category_id=category.id, target=SUSPENDED, reason="incident")
    await session.commit()
    async with fake.handle().client as client:
        result = await release.recheck_assessment(
            session, client, stored, settings=get_settings(), now=await database_time(session))
    assert result["outcome"] == "lawyer_review" and result["changed"] is True
    stored = await session.get(LegalAssessmentRevision, stored.id, populate_existing=True)
    assert stored.released_at is None
    receipts = await rows(session, AdviceAdmissionDecision, plan_id=plan.id)
    second = next(r for r in receipts if r.id != first.id)
    assert second.kind == "release_recheck" and second.bound_decision_id == first.id
    assert second.decision == "not_admitted" and second.category_hash == first.category_hash
    assert second.note == "category_not_active"
    assert load_assessment(stored.payload).admission_receipt_ref == second.id


async def test_an_unchanged_active_category_stays_admitted_at_recheck(
        session, fake, enable_autonomous_release):
    await activate(session)
    plan, outcome, stored, [first], _ = await run_consequential(session, fake)
    async with fake.handle().client as client:
        result = await release.recheck_assessment(
            session, client, stored, settings=get_settings(), now=await database_time(session))
    assert result["outcome"] == "answer" and result["changed"] is False
    receipts = await rows(session, AdviceAdmissionDecision, plan_id=plan.id)
    assert len(receipts) == 2 and {r.decision for r in receipts} == {"admit_automatic"}


async def test_expanding_a_category_cannot_widen_a_running_task(
        session, fake, enable_autonomous_release):
    v1 = await activate(session)
    plan, _, stored, [first], _ = await run_consequential(session, fake)
    wider = await activate(session, permitted_claim_kinds=[
        "legal_rule", "document_observation", "application", "commercial_suggestion"],
        permitted_recommendation_types=["conditional_option", "negotiation_option"],
        review_triggers=[], prohibited_outputs=[])
    assert wider.version == 2 and wider.category_key == v1.category_key
    async with fake.handle().client as client:
        await release.recheck_assessment(
            session, client, stored, settings=get_settings(), now=await database_time(session))
    receipts = await rows(session, AdviceAdmissionDecision, plan_id=plan.id)
    second = next(r for r in receipts if r.id != first.id)
    assert "commercial_suggestion" not in second.effective_authority["claim_kinds"]
    assert second.effective_authority["claim_kinds"] == sorted(v1.permitted_claim_kinds)
    assert second.effective_authority["recommendation_types"] == ["conditional_option"]
    # restrictions of either version still apply
    assert second.effective_authority["review_triggers"] == ["terminate immediately"]
    assert second.bound_authority == first.bound_authority


def test_narrower_intersects_permissions_and_accumulates_restrictions():
    a = admission.Authority(
        frozenset({"ng"}), frozenset({"t"}), frozenset(), frozenset(),
        frozenset({"legal_rule", "application"}), frozenset({"x"}), frozenset({"p1"}),
        frozenset({"r1"}), frozenset({"f1"}), frozenset({"s1"}), True, False)
    b = admission.Authority(
        frozenset({"ng", "gh"}), frozenset(), frozenset({"fam"}), frozenset({"owner"}),
        frozenset({"application", "commercial_suggestion"}), frozenset({"x", "y"}),
        frozenset({"p2"}), frozenset(), frozenset({"f2"}), frozenset(), False, True)
    n = admission.narrower(a, b)
    assert n.claim_kinds == {"application"} and n.recommendation_types == {"x"}
    assert n.jurisdictions == {"ng"} and n.topic_families == {"t"}
    assert n.party_roles == {"owner"} and n.issue_families == {"fam"}
    assert n.prohibited_outputs == {"p1", "p2"} and n.review_triggers == {"r1"}
    assert n.required_facts == {"f1", "f2"} and n.required_source_classes == {"s1"}
    assert n.currentness_required and n.applicability_required
    assert admission.Authority.from_json(n.to_json()) == n


async def test_admission_receipt_is_operator_readable(
        ops, session, fake, enable_autonomous_release):
    client, (op, *_rest), _approvers = ops
    category = await activate(session)
    _, _, _, [receipt], _ = await run_consequential(session, fake)
    url = f"/v1/operator/advice-admissions/{receipt.id}"
    r = await client.get(url, headers=auth_headers(op))
    assert r.status_code == 200 and r.json()["decision"] == "admit_automatic"
    assert (await client.get(
        url, headers=auth_headers("x_" + uuid.uuid4().hex))).status_code == 404

    # A verified lawyer who is not on this category's roster cannot read
    # another person's admission decision.
    stranger = User(auth_subject="lawyer_" + uuid.uuid4().hex, display_name="Stranger")
    session.add(stranger)
    await session.flush()
    await qualify(session, stranger)
    await session.commit()
    assert (await client.get(url, headers=auth_headers(stranger.auth_subject))).status_code == 404

    # A currently qualified approver named on the category's roster can.
    approver = await session.get(User, category.qualified_approvers[0]["user_id"])
    assert (await client.get(url, headers=auth_headers(approver.auth_subject))).status_code == 200
    assert (await session.get(AdvisoryCategoryVersion, receipt.category_version_id)) is not None
