"""Guarded task-step commits and immutable action identities (R22).

This transaction owns its staged application writes. Failed guards and exact
replays roll them back; only a new guarded step may commit them. Private and
professional results record authority and recoverable progress. Runtime-wide authority,
graph continuations and external dispatch remain task 3.8 work.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.core.budget import ResourceBudgetUnavailable
from app.models.durable import (
    TASK_STATES,
    ApplicationStepCommit,
    AuthorityDecision,
    DurableTask,
    OutboxEvent,
    ProcessingJob,
)
from app.models.network import HumanReview, NetworkThread, ThreadControlOperation
from app.services import task_service
from app.services.task_service import EXECUTABLE, TERMINAL


def hash_payload(obj: object) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, allow_nan=False).encode()).hexdigest()


class StaleLeaseError(RuntimeError):
    """The task, lease or expected revision no longer permits this step."""


class StepConflictError(RuntimeError):
    """A step/action identity was reused with changed intent or missing provenance."""


class StepAuthorityError(StaleLeaseError):
    """Current authority denies a new output; this is not a worker takeover."""


class BudgetExhaustedError(RuntimeError):
    """A budget dimension is exhausted; its stop survives rollback of the action."""


@dataclass(frozen=True)
class StepRequest:
    task_id: str
    step_id: str
    fencing_token: int
    expected_state_revision: int
    input_hash: str
    next_state: str
    outbox_type: str | None = None
    outbox_payload: dict[str, Any] | None = None
    outbox_idempotency_key: str | None = None
    message_cost: int = 0
    job_id: str | None = None
    job_lease_token: int | None = None
    result_hash: str | None = None
    review_id: str | None = None
    review_actor_user_id: str | None = None
    review_state: str | None = None
    control_operation_id: str | None = None


@dataclass(frozen=True)
class AuthorityProof:
    action_type: str
    decision: Literal["allow", "deny"]
    reason_codes: tuple[str, ...]
    snapshot: dict[str, Any]


@dataclass(frozen=True)
class StepResult:
    commit_id: str
    replayed: bool
    snapshot: dict[str, Any] | None
    outbox_event_id: str | None = None


def step_commit_id(task_id: str, step_id: str) -> str:
    return hash_payload((task_id, step_id))[:32]


def failure_receipt_valid(
    step: ApplicationStepCommit, decision: AuthorityDecision,
    snapshot: dict[str, Any], authority: Any,
) -> bool:
    outcome = snapshot.get("outcome")
    return (
        step.job_id is not None and step.step_id == "worker.failure:" + step.job_id
        and step.state_after in ("failed", "waiting_for_user")
        and decision.action_type == "worker_failure_record" and decision.decision == "deny"
        and isinstance(authority, dict)
        and authority.get("schema") == "worker-failure-authority-v1"
        and authority.get("permitted_effects") == ["record_failure"]
        and authority.get("next_state") == step.state_after
        and set(snapshot) == {"schema", "result_hash", "outcome"}
        and snapshot["schema"] == "worker-failure-commit-v1"
        and isinstance(outcome, dict)
        and set(outcome) == {"outcome", "reason", "step_commit_id"}
        and outcome["outcome"] == "failed" and outcome["step_commit_id"] == step.id
        and isinstance(outcome["reason"], str) and 1 <= len(outcome["reason"]) <= 512
        and authority.get("reason_hash") == hash_payload(outcome["reason"])
    )


def _request_hash(req: StepRequest) -> str:
    if (not req.task_id or not 1 <= len(req.step_id) <= 128
            or not 1 <= len(req.input_hash) <= 64 or req.next_state not in TASK_STATES
            or type(req.message_cost) is not int or req.message_cost < 0
            or type(req.fencing_token) is not int or req.fencing_token < 1
            or type(req.expected_state_revision) is not int or req.expected_state_revision < 0):
        raise ValueError("invalid step identity, state or budget")
    if req.next_state in ("paused", "cancelled"):
        raise ValueError("pause and cancellation require the owner control service")
    if req.outbox_type:
        if (len(req.outbox_type) > 64 or not req.outbox_idempotency_key
                or len(req.outbox_idempotency_key) > 128
                or not isinstance(req.outbox_payload, dict) or req.next_state in TERMINAL):
            raise ValueError("an outward intent needs a key, JSON object and non-terminal task")
    elif req.outbox_payload is not None or req.outbox_idempotency_key is not None:
        raise ValueError("outbox intent fields must be supplied together")
    if req.job_id is not None:
        if (not req.job_id or type(req.job_lease_token) is not int or req.job_lease_token < 1
                or req.result_hash is None or len(req.result_hash) != 64):
            raise ValueError("worker steps require a job lease and exact result hash")
    elif req.job_lease_token is not None or (req.result_hash is not None
            and req.review_id is None and req.control_operation_id is None):
        raise ValueError("worker result fields require a job binding")
    if req.review_id is not None:
        control = req.review_state in ("takeover", "human_reply", "resume")
        if (not req.review_id or not req.review_actor_user_id or req.job_id is not None
                or req.control_operation_id is not None
                or req.review_state not in ("approved", "rejected", "invalidated",
                                            "takeover", "human_reply", "resume")
                or req.result_hash is None or len(req.result_hash) != 64
                or req.next_state != ("succeeded" if control else "waiting_for_user")
                or req.outbox_type is not None
                or req.message_cost != 0):
            raise ValueError("invalid human review decision binding")
    elif req.control_operation_id is not None:
        if (not req.control_operation_id or not req.review_actor_user_id
                or req.review_state not in ("takeover", "human_reply", "resume")
                or req.next_state != "succeeded" or req.job_id is not None
                or req.result_hash is None or len(req.result_hash) != 64
                or req.outbox_type is not None or req.message_cost != 0):
            raise ValueError("invalid conversation control binding")
    elif req.review_actor_user_id is not None or req.review_state is not None:
        raise ValueError("human decision fields require a review")
    # A replacement lease may recover an already committed logical step. It
    # cannot change the inputs, result state, budget or outward action.
    intent: dict[str, Any] = {
        "task_id": req.task_id, "step_id": req.step_id, "input_hash": req.input_hash,
        "next_state": req.next_state, "message_cost": req.message_cost,
        "outbox_type": req.outbox_type, "outbox_payload": req.outbox_payload,
        "outbox_idempotency_key": req.outbox_idempotency_key,
    }
    if req.job_id is not None:
        intent.update(job_id=req.job_id, result_hash=req.result_hash)
    if req.review_id is not None:
        intent.update(review_id=req.review_id, review_actor_user_id=req.review_actor_user_id,
                      review_state=req.review_state, result_hash=req.result_hash)
    if req.control_operation_id is not None:
        intent.update(control_operation_id=req.control_operation_id,
                      control_actor_user_id=req.review_actor_user_id,
                      control_action=req.review_state, result_hash=req.result_hash)
    return hash_payload(intent)


def _matches(event: OutboxEvent, req: StepRequest, commit_id: str) -> bool:
    return (event.task_id == req.task_id and event.step_commit_id == commit_id
            and event.type == req.outbox_type
            and event.idempotency_key == req.outbox_idempotency_key
            and event.payload_hash == hash_payload(req.outbox_payload)
            and event.payload == json.dumps(req.outbox_payload, sort_keys=True, allow_nan=False))


async def commit_step(
    session: AsyncSession, req: StepRequest, *,
    authorize: Callable[[], Awaitable[AuthorityProof]] | None = None,
    apply: Callable[[], Awaitable[dict[str, Any]]] | None = None,
) -> StepResult:
    """Commit one new guarded step, or discard this transaction on any rejection."""
    return await _execute(session, req, authorize=authorize, apply=apply)


async def commit_failure(
    session: AsyncSession, req: StepRequest, *, reason: str,
) -> StepResult:
    """Record a stop without output authority or caller-supplied application writes."""
    if (req.job_id is None or req.step_id != "worker.failure:" + req.job_id
            or req.message_cost != 0 or req.outbox_type is not None
            or req.next_state not in ("failed", "waiting_for_user")
            or not isinstance(reason, str) or not 1 <= len(reason) <= 512):
        await session.rollback()
        raise ValueError("failure recording permits only bounded diagnostic bookkeeping")
    return await _execute(session, req, authorize=None, apply=None, failure=reason)


async def _execute(
    session: AsyncSession, req: StepRequest, *,
    authorize: Callable[[], Awaitable[AuthorityProof]] | None,
    apply: Callable[[], Awaitable[dict[str, Any]]] | None,
    failure: str | None = None,
) -> StepResult:
    try:
        with session.no_autoflush:
            return await _commit(session, req, authorize=authorize, apply=apply, failure=failure)
    except task_service.TaskLimitError as exc:
        await session.rollback()
        await task_service.stop_for_limit(session, exc)
        raise BudgetExhaustedError(str(exc)) from exc
    except ResourceBudgetUnavailable:
        await session.rollback()
        raise
    except task_service.TaskPermissionError as exc:
        await session.rollback()
        raise StepAuthorityError(str(exc)) from exc
    except (task_service.TaskStateError, task_service.TaskOwnershipError) as exc:
        await session.rollback()
        raise StaleLeaseError(str(exc)) from exc
    except BaseException:
        await session.rollback()
        raise


async def _commit(
    session: AsyncSession, req: StepRequest, *,
    authorize: Callable[[], Awaitable[AuthorityProof]] | None,
    apply: Callable[[], Awaitable[dict[str, Any]]] | None,
    failure: str | None,
) -> StepResult:
    request_hash = _request_hash(req)
    if any(isinstance(row, DurableTask) and session.is_modified(row) for row in session.dirty):
        raise ValueError("task bookkeeping must be changed through its guarded step or controls")
    chain = await task_service.task_chain(session, req.task_id, lock=True)
    existing = (await session.execute(select(ApplicationStepCommit).where(
        ApplicationStepCommit.task_id == req.task_id, ApplicationStepCommit.step_id == req.step_id,
    ))).scalar_one_or_none()
    if existing is not None:
        if existing.request_hash is None or existing.request_hash != request_hash:
            raise StepConflictError("step replay differs or lacks a complete intent record")
        events = (await session.execute(select(OutboxEvent).where(
            OutboxEvent.step_commit_id == existing.id,
        ))).scalars().all()
        if ((not req.outbox_type and events) or (req.outbox_type and (
            len(events) != 1 or not _matches(events[0], req, existing.id)
        ))):
            raise StepConflictError("recorded action requires reconciliation")
        snapshot = None
        if (req.job_id is not None or req.review_id is not None
                or req.control_operation_id is not None):
            if (existing.job_id != req.job_id or existing.review_id != req.review_id
                    or existing.result_hash != req.result_hash
                    or existing.output_snapshot is None or existing.snapshot_hash is None):
                raise StepConflictError("recorded worker step has no complete result snapshot")
            snapshot = json.loads(existing.output_snapshot)
            if not isinstance(snapshot, dict) or hash_payload(snapshot) != existing.snapshot_hash:
                raise StepConflictError("recorded result snapshot failed its integrity check")
            decision = (await session.execute(select(AuthorityDecision).where(
                AuthorityDecision.step_commit_id == existing.id,
            ))).scalar_one_or_none()
            expected = ("deny" if failure is not None or req.review_state in
                        ("rejected", "invalidated") else "allow")
            if (decision is None or decision.decision != expected
                    or decision.task_id != req.task_id or decision.snapshot_hash is None
                    or decision.snapshot_hash != existing.authority_hash
                    or hash_payload(json.loads(decision.snapshot)) != existing.authority_hash):
                raise StepConflictError("recorded authority snapshot failed its integrity check")
            if failure is not None and not failure_receipt_valid(
                existing, decision, snapshot, json.loads(decision.snapshot),
            ):
                raise StepConflictError("recorded denial is not a restricted failure receipt")
            if req.review_id is not None:
                review = await session.get(HumanReview, req.review_id)
                if req.review_state in ("takeover", "human_reply", "resume"):
                    from app.services.thread_control import receipt_valid as control_receipt_valid

                    operation = (await session.execute(select(ThreadControlOperation).where(
                        ThreadControlOperation.task_id == req.task_id,
                    ))).scalar_one_or_none()
                    valid = control_receipt_valid(existing, decision, snapshot,
                                                  json.loads(decision.snapshot), operation, review)
                else:
                    from app.services.review_receipts import receipt_valid

                    valid = receipt_valid(existing, decision, snapshot,
                                          json.loads(decision.snapshot), review)
                if not valid:
                    raise StepConflictError("recorded human decision does not bind this review")
            if req.control_operation_id is not None:
                from app.services.thread_control import receipt_valid as control_receipt_valid

                operation = await session.get(ThreadControlOperation, req.control_operation_id)
                thread = (await session.get(NetworkThread, operation.thread_id)
                          if operation else None)
                if not control_receipt_valid(existing, decision, snapshot,
                        json.loads(decision.snapshot), operation, None, thread):
                    raise StepConflictError("recorded control does not bind this conversation")
        outbox_id = events[0].id if req.outbox_type and events else None
        result = StepResult(existing.id, True, snapshot, outbox_event_id=outbox_id)
        await session.rollback()  # A replay cannot commit newly staged application output.
        return result
    chain = await task_service.validate_task(
        session, req.task_id, lock=True,
        permissions=(failure is None and req.review_state not in (
            "rejected", "invalidated", "takeover", "human_reply", "resume")
                     and (chain[0].mandate_id is not None or req.job_id is not None
                          or req.review_id is not None)),
    )
    proof = None
    if req.job_id is not None:
        if failure is not None:
            from app.services import worker_failure

            async def authorize() -> AuthorityProof:
                return await worker_failure.authorize(session, req, chain, failure)

            async def apply() -> dict[str, Any]:
                return await worker_failure.apply(session, req, chain[-1], failure)

        if authorize is None or apply is None:
            raise ValueError("worker output requires current authority and a guarded writer")
        if session.new or session.deleted or any(session.is_modified(r) for r in session.dirty):
            raise ValueError("worker application writes must occur after the step guard")
        job = (await session.execute(select(ProcessingJob).where(
            ProcessingJob.id == req.job_id,
        ).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
        allowed_states = ("running", "closing") if failure is not None else ("running",)
        if (
            job is None
            or job.kind
            not in (
                "personal_conversation",
                "inbound_request",
                "professional_builder",
                "delegation_followup",
                "translation",
                "document_work",
            )
            or job.state not in allowed_states
            or job.lease_token != req.job_lease_token
            or job.lease_expires_at is None
            or job.lease_expires_at <= await task_service.database_time(session)
            or job.task_fencing_token != req.fencing_token
            or job.task_state_revision != req.expected_state_revision
        ):
            raise StaleLeaseError("worker job no longer owns this task step")
        proof = await authorize()
        if failure is None and job.kind in ("professional_builder", "delegation_followup"):
            origin_key = ("generation_id" if job.kind == "professional_builder" else "followup_id")
            origin_id = (job.builder_generation_id if job.kind == "professional_builder"
                         else job.delegation_followup_id)
            prefix = ("builder.propose:" if job.kind == "professional_builder"
                      else "delegation.followup:")
            step_matches = (req.step_id == prefix + str(origin_id)
                            if job.kind == "professional_builder"
                            else req.step_id.startswith(prefix + str(origin_id) + ":"))
            if (proof.snapshot.get(origin_key) != origin_id
                    or not step_matches
                    or req.outbox_type is not None or req.message_cost != 0):
                raise StaleLeaseError("private worker output is not bound to its exact origin")
        if failure is None and job.kind == "translation":
            if (job.translation_id is None
                    or proof.snapshot.get("translation_id") != job.translation_id
                    or req.step_id != "translation.result:" + job.translation_id
                    or req.next_state != "succeeded"
                    or req.outbox_type is not None or req.message_cost != 0):
                raise StaleLeaseError("translation output is not bound to its exact origin")
        if failure is None and job.kind == "document_work":
            if (job.document_work_id is None
                    or proof.snapshot.get("document_work_id") != job.document_work_id
                    or req.step_id != "document_work.result:" + job.document_work_id
                    or req.next_state != "succeeded"
                    or req.outbox_type is not None or req.message_cost != 0):
                raise StaleLeaseError("document work output is not bound to its exact origin")
        action = ("worker_failure_record" if failure is not None else
                  "private_extraction_commit" if (
                      job.kind == "personal_conversation"
                      and req.step_id == "conversation.extract:" + str(job.conversation_request_id)
                      and req.next_state == "running" and req.outbox_type is None
                      and req.message_cost == 0
                  ) else
                  "delegation_followup_commit" if job.kind == "delegation_followup" else
                  "private_builder_commit" if job.kind == "professional_builder" else
                  "private_translation_commit" if job.kind == "translation" else
                  "private_document_commit" if job.kind == "document_work" else
                  "private_preparation_commit" if job.kind == "personal_conversation"
                  else "professional_result_commit")
        expected = "deny" if failure is not None else "allow"
        if (proof.decision != expected or proof.action_type != action
                or proof.snapshot.get("context_hash") != req.input_hash
                or proof.snapshot.get("result_hash") != req.result_hash
                or proof.snapshot.get("task_id") != chain[-1].id
                or proof.snapshot.get("actor_agent_id") != chain[-1].agent_id
                or proof.snapshot.get("owner_user_id") != chain[-1].owner_user_id):
            raise StaleLeaseError("current authority did not allow this output")
    elif req.review_id is not None:
        if authorize is None or apply is None:
            raise ValueError("review decisions require current authority and a guarded writer")
        if session.new or session.deleted or any(session.is_modified(r) for r in session.dirty):
            raise ValueError("review application writes must occur after the step guard")
        review = (await session.execute(select(HumanReview).where(
            HumanReview.id == req.review_id,
        ).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
        control = req.review_state in ("takeover", "human_reply", "resume")
        operation = (await session.execute(select(ThreadControlOperation).where(
            ThreadControlOperation.task_id == req.task_id,
        ).with_for_update())).scalar_one_or_none() if control else None
        if control:
            if (review is None or operation is None or operation.review_id != review.id
                    or operation.actor_user_id != req.review_actor_user_id
                    or operation.action != req.review_state
                    or req.step_id != "human.control:" + operation.id):
                raise StaleLeaseError("control operation is not bound to this human request")
        elif review is None or review.task_id != req.task_id or review.state != "pending":
            raise StaleLeaseError("review no longer permits this decision")
        assert review is not None
        proof = await authorize()
        expected = "allow" if control or req.review_state == "approved" else "deny"
        action = "human_thread_control" if control else "human_review_decision"
        if (proof.action_type != action or proof.decision != expected
                or proof.snapshot.get("task_id") != req.task_id
                or proof.snapshot.get("owner_user_id") != chain[-1].owner_user_id
                or proof.snapshot.get("actor_agent_id") != review.reviewer_agent_id
                or proof.snapshot.get("actor_user_id") != req.review_actor_user_id
                or proof.snapshot.get("review_id") != review.id
                or proof.snapshot.get("review_state") != req.review_state
                or proof.snapshot.get("context_hash") != req.input_hash
                or proof.snapshot.get("result_hash") != req.result_hash):
            raise StepAuthorityError("current human authority did not permit this review decision")
    elif req.control_operation_id is not None:
        if authorize is None or apply is None:
            raise ValueError("conversation control requires authority and a guarded writer")
        if session.new or session.deleted or any(session.is_modified(r) for r in session.dirty):
            raise ValueError("control application writes must occur after the step guard")
        operation = (await session.execute(select(ThreadControlOperation).where(
            ThreadControlOperation.id == req.control_operation_id,
        ).with_for_update())).scalar_one_or_none()
        if (operation is None or operation.task_id != req.task_id
                or operation.review_id is not None
                or operation.actor_user_id != req.review_actor_user_id
                or operation.action != req.review_state
                or req.step_id != "human.control:" + operation.id):
            raise StaleLeaseError("control operation is not bound to this human request")
        thread = await session.get(NetworkThread, operation.thread_id, populate_existing=True)
        proof = await authorize()
        if (thread is None or proof.action_type != "human_thread_control"
                or proof.decision != "allow"
                or proof.snapshot.get("task_id") != req.task_id
                or proof.snapshot.get("owner_user_id") != chain[-1].owner_user_id
                or proof.snapshot.get("actor_agent_id") != thread.recipient_agent_id
                or proof.snapshot.get("actor_user_id") != req.review_actor_user_id
                or proof.snapshot.get("operation_id") != operation.id
                or proof.snapshot.get("review_id") is not None
                or proof.snapshot.get("review_state") != req.review_state
                or proof.snapshot.get("thread_id") != thread.id
                or proof.snapshot.get("context_hash") != req.input_hash
                or proof.snapshot.get("result_hash") != req.result_hash):
            raise StepAuthorityError("current human authority did not permit conversation control")
    elif authorize is not None or apply is not None:
        raise ValueError("guarded application callbacks require a worker binding")
    deadlines = [row.expires_at for row in chain if row.expires_at is not None]
    # UPDATE RETURNING succeeds before any budget, ledger or outward-intent write.
    guarded = (await session.execute(text(
        "UPDATE durable_tasks SET state = :state, state_revision = state_revision + 1, "
        " lease_expires_at = CASE WHEN :keep_lease THEN lease_expires_at ELSE NULL END "
        "WHERE id = :id AND lease_fencing_token = :token AND state_revision = :revision "
        " AND cancel_requested = false AND state = ANY(:executable) "
        " AND budget_wait_id IS NULL "
        " AND lease_expires_at > clock_timestamp() "
        " AND (expires_at IS NULL OR expires_at > clock_timestamp()) "
        " AND LEAST(:deadline, lease_expires_at) > clock_timestamp() "
        "RETURNING state_revision, lease_expires_at",
    ), {"id": req.task_id, "token": req.fencing_token, "revision": req.expected_state_revision,
        "state": req.next_state, "executable": sorted(EXECUTABLE),
        "deadline": min(deadlines) if deadlines else None,
        "keep_lease": req.next_state in ("queued", "running")})).first()
    if guarded is None:
        raise StaleLeaseError("task lease expired, was replaced or its revision changed")
    if failure is None and req.review_state not in ("rejected", "invalidated"):
        for row in chain:
            if row.messages_used + req.message_cost > row.max_messages:
                raise task_service.TaskLimitError(
                    row.id, "Task message budget exhausted", message_cost=req.message_cost,
                )
        for row in chain:
            row.messages_used += req.message_cost
    task = chain[-1]
    set_committed_value(task, "state", req.next_state)
    set_committed_value(task, "state_revision", guarded[0])
    set_committed_value(task, "lease_expires_at", guarded[1])
    commit_id = step_commit_id(req.task_id, req.step_id)
    authority_hash = hash_payload(proof.snapshot) if proof else None
    await session.execute(insert(ApplicationStepCommit).values(
        id=commit_id, task_id=req.task_id, step_id=req.step_id,
        fencing_token=req.fencing_token, input_hash=req.input_hash, request_hash=request_hash,
        state_after=req.next_state,
        result_hash=req.result_hash, job_id=req.job_id, state_revision=guarded[0],
        review_id=req.review_id,
        authority_hash=authority_hash,
    ))
    if proof:
        await session.execute(insert(AuthorityDecision).values(
            id=hash_payload((commit_id, "authority"))[:32], step_commit_id=commit_id,
            task_id=task.id, owner_user_id=task.owner_user_id,
            actor_agent_id=(proof.snapshot["actor_agent_id"]
                            if req.review_id or req.control_operation_id else task.agent_id),
            action_type=proof.action_type, decision=proof.decision,
            reason_codes=json.dumps(proof.reason_codes),
            snapshot=json.dumps(proof.snapshot, sort_keys=True, allow_nan=False),
            snapshot_hash=authority_hash,
        ))
    # The guarded ledger now exists for the action's FK. Staged application
    # objects remain unflushed in this transaction until final commit.
    outbox_event_id: str | None = None
    if req.outbox_type:
        assert req.outbox_idempotency_key is not None
        outbox_event_id = hashlib.sha256(req.outbox_idempotency_key.encode()).hexdigest()[:32]
        inserted = (await session.execute(text(
            "INSERT INTO outbox_events (id, task_id, step_commit_id, type, payload, "
            "idempotency_key, payload_hash, status, attempts, created_at, updated_at) "
            "VALUES (:id, :task, :step, :type, :payload, :key, :hash, 'pending', 0, now(), now()) "
            "ON CONFLICT (idempotency_key) DO NOTHING RETURNING id",
        ), {"id": outbox_event_id,
            "task": req.task_id, "step": commit_id, "type": req.outbox_type,
            "payload": json.dumps(req.outbox_payload, sort_keys=True, allow_nan=False),
            "key": req.outbox_idempotency_key, "hash": hash_payload(req.outbox_payload)})).first()
        if inserted is None:
            raise StepConflictError("action identity already belongs to a committed step")
    snapshot = None
    if apply:
        if "guarded_authority" in session.info:
            raise StepConflictError("nested application writers are not permitted")
        session.info["guarded_authority"] = proof
        try:
            snapshot = await apply()
        finally:
            session.info.pop("guarded_authority", None)
        if not isinstance(snapshot, dict) or snapshot.get("result_hash") != req.result_hash:
            raise StepConflictError("application result differs from the guarded result")
        await session.execute(text(
            "UPDATE application_step_commits SET output_snapshot = :snapshot, "
            " snapshot_hash = :hash, projection_state = 'pending' WHERE id = :id",
        ), {"id": commit_id, "snapshot": json.dumps(snapshot, sort_keys=True, allow_nan=False),
            "hash": hash_payload(snapshot)})
    await session.commit()
    return StepResult(commit_id, False, snapshot, outbox_event_id=outbox_event_id)
