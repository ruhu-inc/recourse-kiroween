"""Reconstruct progress after application commit; never replay model/actions."""
import json
import logging

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.durable import (
    ApplicationStepCommit,
    AuthorityDecision,
    DurableTask,
    OutboxEvent,
    TaskProjection,
)
from app.models.network import HumanReview, NetworkThread, ThreadControlOperation
from app.services.durable_step import failure_receipt_valid, hash_payload

log = logging.getLogger("recourse.projection")


class ProjectionError(RuntimeError):
    """The authoritative snapshot is missing, corrupted or internally inconsistent."""


async def project(session: AsyncSession, commit_id: str) -> bool:
    step = await session.get(ApplicationStepCommit, commit_id)
    if step is None:
        raise ProjectionError("step does not exist")
    task = (await session.execute(select(DurableTask).where(
        DurableTask.id == step.task_id,
    ).with_for_update().execution_options(populate_existing=True))).scalar_one()
    if (step.output_snapshot is None or step.snapshot_hash is None
            or step.state_revision is None or step.authority_hash is None):
        raise ProjectionError("legacy or incomplete step cannot establish a progress projection")
    snapshot = json.loads(step.output_snapshot)
    decision = (await session.execute(select(AuthorityDecision).where(
        AuthorityDecision.step_commit_id == step.id,
    ))).scalar_one_or_none()
    authority = json.loads(decision.snapshot) if decision else None
    if (not isinstance(snapshot, dict) or hash_payload(snapshot) != step.snapshot_hash
            or snapshot.get("result_hash") != step.result_hash or decision is None
            or decision.snapshot_hash != step.authority_hash
            or hash_payload(json.loads(decision.snapshot)) != step.authority_hash
            or decision.task_id != task.id
            or decision.owner_user_id != task.owner_user_id):
        raise ProjectionError("step or authority snapshot failed its integrity check")
    if decision.action_type == "human_thread_control" and step.review_id is None:
        from app.services.thread_control import receipt_valid as control_receipt_valid

        operation = (await session.execute(select(ThreadControlOperation).where(
            ThreadControlOperation.task_id == step.task_id,
        ))).scalar_one_or_none()
        thread = await session.get(NetworkThread, operation.thread_id) if operation else None
        if (not control_receipt_valid(step, decision, snapshot, authority, operation, None, thread)
                or await session.scalar(select(OutboxEvent.id).where(
                    OutboxEvent.step_commit_id == step.id,
                ).limit(1)) is not None):
            raise ProjectionError("conversation control failed its exact progress binding")
    elif step.review_id is not None:
        review = await session.get(HumanReview, step.review_id, populate_existing=True)
        if decision.action_type == "human_thread_control":
            from app.services.thread_control import receipt_valid as control_receipt_valid

            operation = (await session.execute(select(ThreadControlOperation).where(
                ThreadControlOperation.task_id == step.task_id,
            ))).scalar_one_or_none()
            valid = control_receipt_valid(step, decision, snapshot, authority, operation, review)
        else:
            from app.services.review_receipts import receipt_valid

            valid = receipt_valid(step, decision, snapshot, authority, review)
        if (not valid
                or await session.scalar(select(OutboxEvent.id).where(
                    OutboxEvent.step_commit_id == step.id,
                ).limit(1)) is not None):
            raise ProjectionError("review decision failed its exact progress binding")
    elif decision.actor_agent_id != task.agent_id:
        raise ProjectionError("step actor does not match its task")
    elif decision.action_type == "private_extraction_commit":
        from app.services.conversation_checkpoint import validate
        from app.services.task_service import TaskPermissionError

        try:
            await validate(session, step, decision)
        except TaskPermissionError as exc:
            raise ProjectionError("private continuation failed its artifact binding") from exc
    elif snapshot.get("schema") == "worker-failure-commit-v1":
        if (not failure_receipt_valid(step, decision, snapshot, authority)
                or await session.scalar(select(OutboxEvent.id).where(
                    OutboxEvent.step_commit_id == step.id,
                ).limit(1)) is not None):
            raise ProjectionError("denied output cannot project an outward action")
    elif decision.decision != "allow" or decision.action_type == "worker_failure_record":
        raise ProjectionError("a denial cannot establish successful output progress")
    if (not isinstance(authority, dict) or authority.get("context_hash") != step.input_hash
            or authority.get("result_hash") != step.result_hash
            or authority.get("state_revision") != step.state_revision - 1
            or authority.get("fencing_token") != step.fencing_token):
        raise ProjectionError("authority decision does not bind the committed step revision")
    if task.state_revision > step.state_revision:
        step.projection_state = "obsolete"
        await session.commit()
        return False
    if task.state_revision != step.state_revision or task.state != step.state_after:
        raise ProjectionError("step is ahead of or inconsistent with authoritative task state")
    projection = {
        "schema": "application-progress-v1", "task_id": step.task_id,
        "step_commit_id": step.id, "state_revision": step.state_revision,
        "state": step.state_after, "output": snapshot,
    }
    digest = hash_payload(projection)
    existing = await session.get(TaskProjection, task.id, populate_existing=True)
    if existing and (existing.state_revision > step.state_revision
                     or hash_payload(json.loads(existing.snapshot)) != existing.snapshot_hash):
        raise ProjectionError("projection is ahead of task state or failed its integrity check")
    if existing and existing.state_revision == step.state_revision:
        if existing.step_commit_id != step.id or existing.snapshot_hash != digest:
            raise ProjectionError("equal projection revision has different content")
    await session.execute(insert(TaskProjection).values(
        task_id=task.id, step_commit_id=step.id, state_revision=step.state_revision,
        snapshot=json.dumps(projection, sort_keys=True), snapshot_hash=digest,
    ).on_conflict_do_update(index_elements=[TaskProjection.task_id], set_={
        "step_commit_id": step.id, "state_revision": step.state_revision,
        "snapshot": json.dumps(projection, sort_keys=True), "snapshot_hash": digest,
        "updated_at": func.clock_timestamp(),
    }, where=TaskProjection.state_revision < step.state_revision))
    task.checkpoint_id = step.id
    step.projection_state = "projected"
    await session.commit()
    return True


async def recover_control(session: AsyncSession, operation_id: str) -> int:
    operation = await session.get(ThreadControlOperation, operation_id)
    commit_id = operation.step_commit_id if operation else None
    await session.commit()
    return await _recover(session, [commit_id]) if commit_id else 0


async def recover_job(session: AsyncSession, job_id: str) -> int:
    ids = list((await session.execute(select(ApplicationStepCommit.id).where(
        ApplicationStepCommit.job_id == job_id,
        ApplicationStepCommit.projection_state == "pending",
    ).order_by(ApplicationStepCommit.state_revision))).scalars())
    await session.commit()
    return await _recover(session, ids)


async def recover_review(session: AsyncSession, review_id: str) -> int:
    ids = list((await session.execute(select(ApplicationStepCommit.id).where(
        ApplicationStepCommit.review_id == review_id,
        ApplicationStepCommit.projection_state == "pending",
    ).order_by(ApplicationStepCommit.state_revision))).scalars())
    await session.commit()
    return await _recover(session, ids)


async def reconcile(session: AsyncSession, *, limit: int = 50) -> int:
    ids = list((await session.execute(select(ApplicationStepCommit.id).where(
        ApplicationStepCommit.projection_state == "pending",
    ).order_by(ApplicationStepCommit.created_at, ApplicationStepCommit.id).limit(limit))).scalars())
    await session.commit()
    return await _recover(session, ids)


async def _recover(session: AsyncSession, ids: list[str]) -> int:
    recovered = 0
    for commit_id in ids:
        try:
            recovered += await project(session, commit_id)
        except (ProjectionError, json.JSONDecodeError) as exc:
            await session.rollback()
            await session.execute(update(ApplicationStepCommit).where(
                ApplicationStepCommit.id == commit_id,
                ApplicationStepCommit.projection_state == "pending",
            ).values(projection_state="reconciliation_required"))
            await session.commit()
            log.warning("step %s projection requires reconciliation: %s", commit_id,
                        type(exc).__name__)
        except Exception as exc:  # noqa: BLE001 -- retain the step for explicit recovery
            await session.rollback()
            log.warning("step %s projection remains pending: %s", commit_id, type(exc).__name__)
    return recovered
