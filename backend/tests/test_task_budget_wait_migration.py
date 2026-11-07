"""Upgrade preserves old states; downgrade cannot discard recorded budget controls."""

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.durable import DurableTask
from app.models.message_budget import TaskBudgetResume, TaskBudgetWait
from tests.conftest import requires_pg
from tests.test_model_allocation_migration import seed_call
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def test_upgrade_preserves_older_waiting_states_without_inventing_budget_receipts(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        seed_call(session)
        task = session.scalar(select(DurableTask))
        task.state = "waiting_for_user"
        task_id = task.id
        session.commit()
    migrate("downgrade", "f5deb61940ac")
    migrate("upgrade", "head")
    with Session(engine) as session:
        task = session.get(DurableTask, task_id)
        assert task.state == "waiting_for_user" and task.budget_wait_id is None
        for model in (TaskBudgetWait, TaskBudgetResume):
            assert session.scalar(select(func.count()).select_from(model)) == 0


def test_downgrade_refuses_to_discard_budget_wait_and_resume_history(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        seed_call(session)
        task = session.scalar(select(DurableTask))
        wait = TaskBudgetWait(task_id=task.id, resource="messages", snapshot="{}",
                              snapshot_hash="h" * 64)
        session.add(wait)
        session.flush()
        session.add(TaskBudgetResume(wait_id=wait.id, actor_user_id=task.owner_user_id,
                                    snapshot="{}", snapshot_hash="r" * 64))
        session.commit()
        wait_id = wait.id
        head = session.scalar(text("SELECT version_num FROM alembic_version"))
    failed = migrate("downgrade", "f5deb61940ac", success=False)
    assert "cannot preserve task budget wait evidence" in failed.stderr
    with Session(engine) as session:
        assert session.get(TaskBudgetWait, wait_id).snapshot_hash == "h" * 64
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == head
