"""Budget migrations preserve owner instructions without inventing past approval."""

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.durable import ModelBudgetPolicy, ModelBudgetPolicyVersion, ModelCallBudgetPolicy
from tests.conftest import requires_pg
from tests.test_model_allocation_migration import seed_call
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def test_upgrade_does_not_invent_owner_policies_or_retroactive_admission(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        seed_call(session)
    migrate("downgrade", "b19ad27506c8")
    migrate("upgrade", "head")
    with Session(engine) as session:
        for model in (ModelBudgetPolicy, ModelBudgetPolicyVersion, ModelCallBudgetPolicy):
            assert session.scalar(select(func.count()).select_from(model)) == 0


def test_downgrade_preserves_owner_instruction_and_admission_evidence(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        call_id, owner_id = seed_call(session)
        scope = "user:" + owner_id
        session.add(ModelBudgetPolicy(scope_key=scope, owner_user_id=owner_id, revision=1))
        session.flush()
        version = ModelBudgetPolicyVersion(
            scope_key=scope,
            revision=1,
            actor_user_id=owner_id,
            client_operation_id="fixture-owner-instruction",
            request_hash="r" * 64,
            max_tokens=100,
            max_cost_usd_nanos=5000,
            authority_snapshot="{}",
            authority_hash="a" * 64,
            policy_snapshot="{}",
            policy_hash="p" * 64,
        )
        session.add(version)
        session.flush()
        version_id = version.id
        session.add(
            ModelCallBudgetPolicy(
                call_id=call_id,
                scope_key=scope,
                policy_version_id=version_id,
                max_tokens=100,
                max_cost_usd_nanos=5000,
                snapshot="{}",
                snapshot_hash="s" * 64,
            )
        )
        session.commit()
        head = session.scalar(text("SELECT version_num FROM alembic_version"))
    failure = migrate("downgrade", "b19ad27506c8", success=False)
    assert "cannot preserve owner budget evidence" in failure.stderr
    with Session(engine) as session:
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == head
        assert session.get(ModelBudgetPolicyVersion, version_id).max_tokens == 100
        assert session.get(ModelCallBudgetPolicy, (call_id, scope)).policy_version_id == version_id
