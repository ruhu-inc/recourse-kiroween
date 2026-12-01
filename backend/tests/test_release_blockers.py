"""Release blockers from the agent platform review (.kiro/drafts/agent-platform.md, section 2).

1. Capability and pipeline hashes come from deployed content, not labels.
2. Category evaluation evidence must name a stored, server-scored run.
4. Verification decisions follow a state machine with history and expiry.
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.models.advisory import ACTIVE, APPROVED_FOR_PILOT, EvaluationRun
from app.models.identity import AgentIdentity, User
from app.models.legal_agents import LegalAgentCapabilityVersion
from app.models.professional import LawyerProfile, Verification, VerificationDecision
from app.research import assessing, pipeline_identity
from app.services import advisory_category as cats
from app.services import evaluation_runs
from app.services import legal_agents as legal
from app.services import professional_service as prof
from tests.conftest import requires_pg
from tests.test_advisory_admission import (
    DATASET_HASH,
    fields,
    passing_cases,
    people,
    record_passing_run,
    typed_evidence,
)

# --------------------------------------------------------------- 1. pipeline identity


def test_editing_a_prompt_changes_the_pipeline_hash(monkeypatch):
    before = pipeline_identity.deployed_identity()
    assert all(pipeline_identity.is_content_digest(v) for v in before.components().values())
    pipeline_identity._identity_for.cache_clear()
    monkeypatch.setattr(assessing, "_SYSTEM", assessing._SYSTEM + " Be brief.")
    try:
        after = pipeline_identity.deployed_identity()
    finally:
        pipeline_identity._identity_for.cache_clear()
    assert after.prompts_version != before.prompts_version
    assert after.pipeline_hash != before.pipeline_hash
    assert after.validators_version == before.validators_version


def test_changing_the_model_changes_the_pipeline_hash():
    settings = pipeline_identity.get_settings()
    other = settings.model_copy(update={"primary_model": "vertex_ai/another-model"})
    assert (pipeline_identity.deployed_pipeline_hash(other)
            != pipeline_identity.deployed_pipeline_hash(settings))


@requires_pg
async def test_capabilities_are_registered_from_deployed_code_and_labels_are_refused(session):
    cap = await legal.register_capability_version(session, version_key="deployed-1")
    assert cap.component_hash == pipeline_identity.deployed_pipeline_hash()
    assert cap.prompts_version.startswith("sha256:")

    labelled = LegalAgentCapabilityVersion(
        version_key="labelled", supplier="platform", model_version="legal-model-v1",
        prompts_version="prompts-v1", validators_version="validators-v1",
        retrieval_version="retrieval-v1", extraction_version="extractor-v1",
        orchestration_version="orchestrator-v1",
        component_hash=legal.compute_capability_hash(
            model_version="legal-model-v1", prompts_version="prompts-v1",
            validators_version="validators-v1", retrieval_version="retrieval-v1",
            extraction_version="extractor-v1", orchestration_version="orchestrator-v1"),
        state="draft", evaluation_evidence_refs=[],
    )
    session.add(labelled)
    await legal.ensure_catalogue_seeded(session)
    await session.flush()
    with pytest.raises(legal.LegalAgentCapabilityError) as err:
        await legal.enable_task_type_scope(
            session, task_type="legal_research", capability_version_id=labelled.id,
            jurisdiction="uk", source_scope="official", operator_subject="op",
            evaluation_evidence_refs=["run-1"],
        )
    assert err.value.code == "capability_not_deployed"


# --------------------------------------------------------------- 2. evaluation runs


def test_gates_are_computed_from_the_cases():
    gates = evaluation_runs.compute_gates(evaluation_runs.normalise_cases(passing_cases()))
    assert all(g["passed"] for g in gates.values())
    assert gates["material_issue_recall:notice_options"]["value"] == 1.0

    cases = passing_cases()
    cases[3]["critical_failure"] = True
    for i in (4, 5, 7):  # 6 of 60 expected issues missed: 90% recall, under 95%
        cases[i]["material_issues_found"] = 0
    gates = evaluation_runs.compute_gates(evaluation_runs.normalise_cases(cases))
    assert gates["critical_failures"] == {"passed": False, "value": 1, "threshold": 0}
    assert gates["material_issue_recall:notice_options"]["passed"] is False

    few = evaluation_runs.compute_gates(evaluation_runs.normalise_cases(passing_cases(10)))
    assert few["minimum_cases"]["passed"] is False


def test_one_reviewer_cannot_label_and_check_the_same_case():
    cases = passing_cases()
    cases[0]["checked_by"] = cases[0]["labelled_by"]
    with pytest.raises(evaluation_runs.EvaluationRunError, match="different reviewers"):
        evaluation_runs.normalise_cases(cases)


def test_a_typed_pass_flag_is_not_a_case_field():
    cases = passing_cases()
    cases[0]["passed"] = True
    with pytest.raises(evaluation_runs.EvaluationRunError, match="unknown keys"):
        evaluation_runs.normalise_cases(cases)


@requires_pg
async def test_recording_a_run_is_idempotent_and_server_scored(session):
    first = await record_passing_run(session)
    again = await record_passing_run(session)
    assert first.id == again.id and first.passed
    assert first.run_hash == typed_evidence()["run_hash"]
    assert len((await session.execute(select(EvaluationRun))).scalars().all()) == 1


async def _approved_for_pilot(session, **over):
    creator, a1, a2 = await people(session)
    row = await cats.create_draft(session, operator_user_id=creator.id,
                                  category_key="k_" + uuid.uuid4().hex[:8],
                                  fields=fields(approvers=(a1, a2), **over))
    for u in (a1, a2):
        await cats.record_approval(session, approver_user_id=u.id, category_id=row.id,
                                   kind="pilot_entry")
    await cats.advance(session, category_id=row.id, target=APPROVED_FOR_PILOT,
                       operator_user_id=creator.id, roadmap_approval_record_ids=["rm-pilot"])
    for u in (a1, a2):
        await cats.record_approval(session, approver_user_id=u.id, category_id=row.id,
                                   kind="activation")
    return creator, a1, a2, row


async def _activate(session, row, operator_id):
    await cats.advance(session, category_id=row.id, target=ACTIVE,
                       operator_user_id=operator_id, roadmap_approval_record_ids=["rm-active"])


@requires_pg
async def test_activation_needs_a_recorded_run(session):
    creator, _, _, row = await _approved_for_pilot(session)
    with pytest.raises(cats.CategoryInvalid, match="does not name a recorded evaluation run"):
        await _activate(session, row, creator.id)
    await record_passing_run(session)
    await _activate(session, row, creator.id)
    assert row.state == ACTIVE


@requires_pg
async def test_typed_gate_results_must_match_the_recorded_run(session):
    await record_passing_run(session)
    claimed = typed_evidence()
    claimed["gate_results"] = {**claimed["gate_results"],
                               "critical_failures": {"passed": True, "value": 0,
                                                     "threshold": 0, "note": "trust me"}}
    creator, _, _, row = await _approved_for_pilot(session, evaluation_evidence=claimed)
    with pytest.raises(cats.CategoryInvalid, match="gate_results do not match"):
        await _activate(session, row, creator.id)


@requires_pg
async def test_a_failing_run_cannot_activate(session):
    cases = passing_cases()
    cases[0]["evidence_faithful"] = False
    run = await evaluation_runs.record_run(
        session, dataset_hash=DATASET_HASH,
        pipeline_hash=pipeline_identity.deployed_pipeline_hash(), cases=cases,
        recorded_by="test-runner")
    assert run.passed is False
    evidence = typed_evidence(run_hash=run.run_hash, gate_results=run.gate_results)
    creator, _, _, row = await _approved_for_pilot(session, evaluation_evidence=evidence)
    with pytest.raises(cats.CategoryInvalid, match="did not pass"):
        await _activate(session, row, creator.id)


@requires_pg
async def test_a_category_for_another_pipeline_cannot_activate(session):
    await record_passing_run(session)
    other = "e" * 64
    creator, _, _, row = await _approved_for_pilot(
        session, producing_pipeline_hash=other,
        evaluation_evidence=typed_evidence(producing_pipeline_hash=other))
    with pytest.raises(cats.CategoryInvalid, match="not the pipeline deployed now"):
        await _activate(session, row, creator.id)


@requires_pg
async def test_an_approver_cannot_also_be_the_operator_who_activates(session):
    await record_passing_run(session)
    _, a1, _, row = await _approved_for_pilot(session)
    with pytest.raises(cats.ApprovalError):
        await _activate(session, row, a1.id)


@requires_pg
async def test_a_revoked_approver_no_longer_counts(session):
    await record_passing_run(session)
    creator, a1, _, row = await _approved_for_pilot(session)
    [ver] = (await session.execute(
        select(Verification).join(LawyerProfile, LawyerProfile.id == Verification.profile_id)
        .where(LawyerProfile.owner_user_id == a1.id))).scalars().all()
    ver.state = "revoked"
    await session.commit()
    with pytest.raises(cats.ApprovalError):
        await _activate(session, row, creator.id)


# ----------------------------------------------------------- 4. verification state


async def _pending(session, owner: User | None = None):
    owner = owner or User(auth_subject="owner_" + uuid.uuid4().hex, display_name="Owner")
    session.add(owner)
    await session.flush()
    agent = AgentIdentity(agent_type="lawyer", owner_user_id=owner.id, display_name="L")
    session.add(agent)
    await session.flush()
    profile = LawyerProfile(owner_user_id=owner.id, agent_id=agent.id, display_name="L",
                            jurisdictions="ng", practice_areas="t")
    session.add(profile)
    await session.flush()
    record = Verification(profile_id=profile.id, check_type="bar_licence", reviewer="",
                          state="pending")
    session.add(record)
    await session.commit()
    return owner, record


@requires_pg
async def test_a_decision_is_final_recorded_and_expires_by_default(session):
    _, record = await _pending(session)
    decided = await prof.decide_verification(
        session, verification_id=record.id, operator_subject="op-1", approve=True,
        expires_at=None)
    assert decided.state == "verified"
    assert date.fromisoformat(decided.expires_at) > date.today() + timedelta(days=360)
    with pytest.raises(prof.VerificationStateError):
        await prof.decide_verification(
            session, verification_id=record.id, operator_subject="op-1", approve=False,
            expires_at=None, reason="changed my mind")
    await prof.revoke_verification(
        session, verification_id=record.id, operator_subject="op-2",
        reason="licence lapsed")
    history = await prof.verification_history(session, record.id)
    assert [(h.prior_state, h.resulting_state, h.decided_by_subject) for h in history] == [
        ("pending", "verified", "op-1"), ("verified", "revoked", "op-2")]
    assert history[1].reason == "licence lapsed"


@requires_pg
async def test_rejection_needs_a_reason_and_past_expiry_is_refused(session):
    _, record = await _pending(session)
    with pytest.raises(prof.VerificationStateError, match="reason"):
        await prof.decide_verification(
            session, verification_id=record.id, operator_subject="op", approve=False,
            expires_at=None)
    with pytest.raises(prof.VerificationStateError, match="after today"):
        await prof.decide_verification(
            session, verification_id=record.id, operator_subject="op", approve=True,
            expires_at="2020-01-01")
    assert (await session.execute(select(VerificationDecision))).scalars().all() == []


@requires_pg
async def test_an_operator_cannot_verify_their_own_profile(session):
    operator = User(auth_subject="op_" + uuid.uuid4().hex, display_name="Operator")
    _, record = await _pending(session, owner=operator)
    with pytest.raises(prof.VerificationConflictError):
        await prof.decide_verification(
            session, verification_id=record.id, operator_subject=operator.auth_subject,
            approve=True, expires_at=None, operator_user_id=operator.id)
