"""Legal-research task group 6 (6.1-6.5, 6.7) tests:
- 6.1: Typed evaluation evidence record (rejects free-text strings/lists, validates gates)
- 6.2: Qualified category approvers (verified professional scope; operator alone refused)
- 6.3: Required category metadata fields in content hash and activation_blockers
- 6.4: `services_contract_notice_options_v1` draft template (no jurisdiction, never active)
- 6.5: Generator/validator/prompt version recording and version-drift admission refusal
- 6.7: Operational transition receipts, roadmap approval records, post-suspension reset,
       and operator/qualified-approver read visibility (404 for everyone else).
"""
from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db import session as db_session
from app.main import create_app
from app.models.advisory import (
    ACTIVE,
    APPROVED_FOR_PILOT,
    DRAFT,
    REVIEW_REQUIRED,
    SUSPENDED,
    AdviceAdmissionDecision,
)
from app.models.identity import AgentIdentity, User
from app.models.professional import LawyerProfile, Verification
from app.research import adapter, admission
from app.research.pipeline_identity import deployed_pipeline_hash
from app.services import advisory_category as cats
from tests.conftest import TEST_DB_URL, auth_headers, requires_pg
from tests.research_helpers import FakeAlvary, ScriptedModel, unit, world
from tests.test_advisory_admission import (
    activate,
    draft_with,
    fields,
    people,
    qualify,
    record_passing_run,
)
from tests.test_advisory_admission import typed_evidence as valid_evidence
from tests.test_research_flow import rows, run_new

pytestmark = requires_pg


@pytest_asyncio.fixture
async def api_env(session, monkeypatch):
    op_sub = "op_only_" + uuid.uuid4().hex
    q1_sub = "qual_1_" + uuid.uuid4().hex
    q2_sub = "qual_2_" + uuid.uuid4().hex
    wrong_scope_sub = "qual_wrong_" + uuid.uuid4().hex
    outsider_sub = "outsider_" + uuid.uuid4().hex

    q1 = User(auth_subject=q1_sub, display_name="Qualified 1")
    q2 = User(auth_subject=q2_sub, display_name="Qualified 2")
    wrong = User(auth_subject=wrong_scope_sub, display_name="Wrong Scope")
    session.add_all([q1, q2, wrong])
    await session.flush()
    await qualify(session, q1, jurisdictions="ng", practice_areas="t")
    await qualify(session, q2, jurisdictions="ng", practice_areas="t")
    await qualify(session, wrong, jurisdictions="za", practice_areas="employment")
    await session.commit()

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
        yield {
            "client": client,
            "op": auth_headers(op_sub),
            "q1": auth_headers(q1_sub),
            "q2": auth_headers(q2_sub),
            "wrong": auth_headers(wrong_scope_sub),
            "outsider": auth_headers(outsider_sub),
            "q1_user": q1,
            "q2_user": q2,
            "wrong_user": wrong,
        }
    await engine.dispose()
    get_settings.cache_clear()


# --- Task 6.1: Typed evaluation evidence record -----------------------------


async def test_typed_evaluation_evidence_rejects_free_text_and_failing_gates(session):
    creator, a1, a2 = await people(session)

    # Free-text list is rejected at draft creation.
    with pytest.raises(cats.CategoryInvalid, match="typed object"):
        await cats.create_draft(
            session,
            operator_user_id=creator.id,
            category_key="bad_ev_list",
            fields=fields(evaluation_evidence=["free-text-ref-1"]),
        )

    # Free-text string is rejected.
    with pytest.raises(cats.CategoryInvalid, match="typed object"):
        await cats.create_draft(
            session,
            operator_user_id=creator.id,
            category_key="bad_ev_str",
            fields=fields(evaluation_evidence="looks good"),
        )

    # Failing gate inside typed record blocks activation.
    failing = valid_evidence(
        gate_results={
            "notice_options": {"passed": True},
            "termination_clause": {"passed": False, "critical_omissions": 1},
        }
    )
    row = await cats.create_draft(
        session,
        operator_user_id=creator.id,
        category_key="failing_gate",
        fields=fields(evaluation_evidence=failing),
    )
    assert any("failing gates" in b for b in cats.activation_blockers(row))

    # Mismatched producing_pipeline_hash blocks activation.
    mismatched = valid_evidence(producing_pipeline_hash="9" * 64)
    row2 = await cats.create_draft(
        session,
        operator_user_id=creator.id,
        category_key="mismatched_pipe",
        fields=fields(evaluation_evidence=mismatched, producing_pipeline_hash="p" * 64),
    )
    assert any("producing_pipeline_hash" in b for b in cats.activation_blockers(row2))


# --- Task 6.2: Qualified category approvers ---------------------------------


async def test_qualified_approver_check_refuses_operator_only_expired_and_wrong_scope(
    session,
):
    creator, q1, _ = await people(session)
    op_only = User(auth_subject="op_unqualified_" + uuid.uuid4().hex, display_name="Op")
    expired_u = User(auth_subject="expired_" + uuid.uuid4().hex, display_name="Expired")
    wrong_j = User(auth_subject="wrong_j_" + uuid.uuid4().hex, display_name="Wrong J")
    wrong_t = User(auth_subject="wrong_t_" + uuid.uuid4().hex, display_name="Wrong T")
    session.add_all([op_only, expired_u, wrong_j, wrong_t])
    await session.flush()

    # Expired verification
    agent = AgentIdentity(agent_type="lawyer", owner_user_id=expired_u.id, display_name="Exp")
    session.add(agent)
    await session.flush()
    prof = LawyerProfile(
        owner_user_id=expired_u.id,
        agent_id=agent.id,
        display_name="Exp",
        jurisdictions="ng",
        practice_areas="t",
        publication_state="published",
    )
    session.add(prof)
    await session.flush()
    session.add(
        Verification(
            profile_id=prof.id,
            check_type="bar_licence",
            reviewer="board",
            state="verified",
            checked_at="2020-01-01",
            expires_at="2021-01-01",
        )
    )
    await qualify(session, wrong_j, jurisdictions="gb", practice_areas="t")
    await qualify(session, wrong_t, jurisdictions="ng", practice_areas="employment")
    await session.commit()

    row = await cats.create_draft(
        session, operator_user_id=creator.id, category_key="qual_check",
        fields=fields(approvers=(q1, op_only, expired_u, wrong_j, wrong_t)),
    )

    # Operator status alone (no verified professional qualification) -> refused.
    with pytest.raises(cats.ApprovalError, match="verified professional qualification"):
        await cats.record_approval(
            session, approver_user_id=op_only.id, category_id=row.id, kind="pilot_entry"
        )

    # Expired verification -> refused.
    with pytest.raises(cats.ApprovalError, match="verified professional qualification"):
        await cats.record_approval(
            session, approver_user_id=expired_u.id, category_id=row.id, kind="pilot_entry"
        )

    # Wrong jurisdiction or wrong topic -> refused.
    with pytest.raises(cats.ApprovalError, match="scope does not cover"):
        await cats.record_approval(
            session, approver_user_id=wrong_j.id, category_id=row.id, kind="pilot_entry"
        )
    with pytest.raises(cats.ApprovalError, match="scope does not cover"):
        await cats.record_approval(
            session, approver_user_id=wrong_t.id, category_id=row.id, kind="pilot_entry"
        )

    # A qualified lawyer who is not on the category's roster -> refused.
    with pytest.raises(cats.ApprovalError, match="roster"):
        await cats.record_approval(
            session, approver_user_id=_.id, category_id=row.id, kind="pilot_entry"
        )

    # Qualified approver succeeds; verified_scope & exact hashes recorded; state unchanged.
    approval = await cats.record_approval(
        session, approver_user_id=q1.id, category_id=row.id, kind="pilot_entry"
    )
    assert row.state == DRAFT
    assert approval.content_hash == row.content_hash
    assert approval.evaluation_evidence_hash == row.evaluation_evidence_hash
    assert "ng" in approval.verified_scope["jurisdictions"]
    assert "t" in approval.verified_scope["topic_families"]
    assert approval.verified_scope["review_function"] == "category_pilot_entry"


# --- Task 6.3: Missing category fields in hash & activation_blockers --------


@pytest.mark.parametrize(
    "override,expected_blocker",
    [
        ({"contract_family": None}, "contract_family"),
        ({"supported_languages": []}, "supported_languages"),
        ({"qualified_approvers": []}, "qualified_approvers"),
        ({"generator_version": None}, "generator_version"),
        ({"validator_version": None}, "validator_version"),
        ({"prompt_version": None}, "prompt_version"),
        ({"producing_pipeline_hash": None}, "producing_pipeline_hash"),
        ({"effective_at": None}, "effective_at"),
        ({"expires_at": None}, "expires_at"),
    ],
)
async def test_missing_category_metadata_fields_block_activation_and_affect_hash(
    session, override, expected_blocker
):
    creator, *_ = await people(session, 1)
    full = await cats.create_draft(
        session, operator_user_id=creator.id, category_key="meta_full", fields=fields()
    )
    assert cats.activation_blockers(full) == []

    partial = await cats.create_draft(
        session,
        operator_user_id=creator.id,
        category_key="meta_partial",
        fields=fields(**override),
    )
    blockers = cats.activation_blockers(partial)
    assert any(expected_blocker in b for b in blockers), blockers
    assert partial.content_hash != full.content_hash


# --- Task 6.4: Notice and options draft template ----------------------------


@pytest.mark.scenario("B05")
async def test_notice_options_template_creates_inactive_draft_without_jurisdiction(api_env):
    client = api_env["client"]
    path = "/v1/operator/advisory-categories/templates/services_contract_notice_options_v1"

    # Outsider and non-operator qualified approver cannot create template drafts.
    assert (await client.post(path, headers=api_env["outsider"])).status_code == 404
    assert (await client.post(path, headers=api_env["q1"])).status_code == 404

    resp = await client.post(path, headers=api_env["op"])
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["category_key"] == "services_contract_notice_options_v1"
    assert body["state"] == DRAFT
    assert body["scope"]["jurisdictions"] == []
    assert body["contract_family"] == "services_contract"
    assert body["evaluation_evidence"] is None
    assert "scope.jurisdictions is empty" in body["activation_blockers"]


# --- Task 6.5: Version drift refuses automatic admission --------------------


@pytest.mark.scenario("B19")
async def test_version_change_refuses_automatic_admission_and_records_versions(
    session, monkeypatch
):
    fake = FakeAlvary()
    monkeypatch.setattr(adapter, "get_handle", fake.handle)
    monkeypatch.setenv("AUTONOMOUS_RELEASE_ENABLED", "true")
    get_settings.cache_clear()
    try:
        await activate(session)
        fake.publish(unit("a1"))
        draft, holder = draft_with()
        model = ScriptedModel(draft=draft)
        holder["model"] = model
        user, matter = await world(session)
        plan, outcome = await run_new(session, user, matter, model)
        assert outcome["release_outcome"] == "answer"
        [initial_receipt] = await rows(session, AdviceAdmissionDecision, plan_id=plan.id)
        assert initial_receipt.generator_version == admission.CURRENT_GENERATOR_VERSION
        assert initial_receipt.validator_version == admission.CURRENT_VALIDATOR_VERSION
        assert initial_receipt.prompt_version == admission.CURRENT_PROMPT_VERSION

        # Now evaluate again under a changed prompt_version -> automatic admission refused!
        from app.models.inquiry import Fact
        from app.models.research import (
            EvidenceSnapshot,
            LegalAssessmentRevision,
            ResearchIssue,
        )
        from app.research.assessing import load_assessment

        [stored] = await rows(session, LegalAssessmentRevision, plan_id=plan.id)
        facts = await rows(session, Fact, inquiry_id=matter.id)
        issues = await rows(session, ResearchIssue, plan_id=plan.id)
        snaps = await rows(session, EvidenceSnapshot, plan_id=plan.id)
        ev = await admission.evaluate(
            session,
            plan=plan,
            issues=issues,
            snapshots=snaps,
            facts=facts,
            assessment=load_assessment(stored.payload),
            consequential_kinds=frozenset({"application"}),
            labels={"f1": "conditional_option"},
            settings=get_settings(),
            prompt_version="research-prompt-2-untested",
        )
        assert ev is not None
        assert ev.decision == REVIEW_REQUIRED
        version_pred = next(p for p in ev.predicates if p["id"] == "pipeline_versions_match")
        assert version_pred["result"] == "false"
        assert version_pred["reason"] == "approved_version_mismatch"
        assert "prompt_version" in version_pred["refs"]["mismatched"]
        recheck_row = await session.get(AdviceAdmissionDecision, ev.receipt_id)
        assert recheck_row is not None
        assert recheck_row.prompt_version == "research-prompt-2-untested"
    finally:
        get_settings.cache_clear()


# --- Task 6.7: Operational transition receipts & Req 19.10 visibility -------


async def test_transition_receipts_and_qualified_approver_visibility(api_env, session):
    client = api_env["client"]
    base = "/v1/operator/advisory-categories"

    # Operator creates draft.
    await record_passing_run(session)
    created = await client.post(
        base, headers=api_env["op"], json={
            "category_key": "receipt_cat",
            **fields(approvers=(api_env["q1_user"], api_env["q2_user"], api_env["wrong_user"])),
        },
    )
    assert created.status_code == 201, created.text
    cid = created.json()["id"]

    # Operator-only user CANNOT approve (lacks verified professional qualification).
    op_approve = await client.post(
        f"{base}/{cid}/approvals", headers=api_env["op"], json={"kind": "pilot_entry"}
    )
    assert op_approve.status_code == 409

    # Wrong-scope professional CANNOT approve.
    wrong_approve = await client.post(
        f"{base}/{cid}/approvals", headers=api_env["wrong"], json={"kind": "pilot_entry"}
    )
    assert wrong_approve.status_code == 409

    # Qualified approvers (non-operators!) CAN view category and record approvals.
    assert (await client.get(f"{base}/{cid}", headers=api_env["q1"])).status_code == 200
    assert (await client.get(base, headers=api_env["q1"])).status_code == 200
    # Outsider gets 404 on every read.
    assert (await client.get(base, headers=api_env["outsider"])).status_code == 404
    assert (await client.get(f"{base}/{cid}", headers=api_env["outsider"])).status_code == 404

    for who in ("q1", "q2"):
        r = await client.post(
            f"{base}/{cid}/approvals", headers=api_env[who], json={"kind": "pilot_entry"}
        )
        assert r.status_code == 201, r.text
        assert r.json()["state_changed"] is False
        assert r.json()["verified_scope"]["jurisdictions"] == ["ng"]

    # Transition to approved_for_pilot FAILS without roadmap_approval_record_ids.
    no_rm = await client.post(
        f"{base}/{cid}/transitions",
        headers=api_env["op"],
        json={"target": APPROVED_FOR_PILOT},
    )
    assert no_rm.status_code == 409

    # Non-operator qualified approver CANNOT execute state transitions (operator-only).
    assert (
        await client.post(
            f"{base}/{cid}/transitions",
            headers=api_env["q1"],
            json={
                "target": APPROVED_FOR_PILOT,
                "roadmap_approval_record_ids": ["rm-pilot-entry-99"],
            },
        )
    ).status_code == 404

    # Operator transitions to approved_for_pilot -> writes immutable receipt.
    to_pilot = await client.post(
        f"{base}/{cid}/transitions",
        headers=api_env["op"],
        json={
            "target": APPROVED_FOR_PILOT,
            "roadmap_approval_record_ids": ["rm-pilot-entry-99"],
        },
    )
    assert to_pilot.status_code == 200, to_pilot.text
    pilot_receipts = to_pilot.json()["transition_receipts"]
    assert len(pilot_receipts) == 1
    r0 = pilot_receipts[0]
    assert r0["prior_state"] == DRAFT
    assert r0["resulting_state"] == APPROVED_FOR_PILOT
    assert r0["roadmap_approval_record_ids"] == ["rm-pilot-entry-99"]
    assert len(r0["qualified_approvers"]) == 2
    assert r0["category_hash"] == created.json()["content_hash"]
    assert r0["evaluation_hash"] == created.json()["evaluation_evidence_hash"]
    assert r0["producing_pipeline_hash"] == deployed_pipeline_hash()
    assert r0["receipt_hash"]

    # Qualified approvers record activation approvals; operator transitions to active.
    for who in ("q1", "q2"):
        r = await client.post(
            f"{base}/{cid}/approvals", headers=api_env[who], json={"kind": "activation"}
        )
        assert r.status_code == 201, r.text
    to_active = await client.post(
        f"{base}/{cid}/transitions",
        headers=api_env["op"],
        json={
            "target": ACTIVE,
            "roadmap_approval_record_ids": ["rm-pilot-complete-42"],
        },
    )
    assert to_active.status_code == 200, to_active.text
    assert len(to_active.json()["transition_receipts"]) == 2
    active_receipt = to_active.json()["transition_receipts"][1]
    assert active_receipt["prior_state"] == APPROVED_FOR_PILOT
    assert active_receipt["resulting_state"] == ACTIVE
    assert active_receipt["roadmap_approval_record_ids"] == ["rm-pilot-complete-42"]

    # Receipts visible to operator and qualified approver; 404 to outsider.
    rec_url = f"/v1/operator/advisory-category-receipts/{active_receipt['id']}"
    assert (await client.get(rec_url, headers=api_env["op"])).status_code == 200
    assert (await client.get(rec_url, headers=api_env["q1"])).status_code == 200
    assert (await client.get(rec_url, headers=api_env["outsider"])).status_code == 404

    # Immediate suspension on one operator's action writes a receipt too.
    susp = await client.post(
        f"{base}/{cid}/transitions",
        headers=api_env["op"],
        json={"target": SUSPENDED, "reason": "critical incident 12"},
    )
    assert susp.status_code == 200
    assert susp.json()["state"] == SUSPENDED
    assert len(susp.json()["transition_receipts"]) == 3
