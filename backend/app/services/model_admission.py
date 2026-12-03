"""Conditional model admission and immutable evidence, independent of graph progress."""

from __future__ import annotations

import json
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.base import ModelBudgetUnavailable
from app.models.durable import (
    DurableTask,
    ModelAdmission,
    ModelAllowance,
    ModelBudgetPolicyVersion,
    ModelCall,
    ModelCallAllowance,
    ModelCallBudgetPolicy,
    ProcessingJob,
)
from app.services import budget_policy
from app.services.durable_step import hash_payload
from app.services.task_service import EXECUTABLE, task_chain


class AdmissionGuardError(RuntimeError):
    """No conditional admission succeeded; do not reserve or execute the model."""


class AdmissionEvidenceError(ModelBudgetUnavailable):
    """Accounting can continue, but the model artifact has no verified admission."""


def clean(session: AsyncSession) -> None:
    if session.new or session.deleted or any(session.is_modified(row) for row in session.dirty):
        raise ModelBudgetUnavailable("model accounting cannot commit unrelated application edits")


async def guard(
    session: AsyncSession,
    chain: list[DurableTask],
    *,
    job_id: str,
    lease_token: int,
    period_time: datetime | None = None,
    rate_expires_at: datetime | None = None,
) -> datetime:
    """Caller holds ancestry and job locks. Do not advance workflow revision or lease."""
    task = chain[-1]
    deadlines = [row.expires_at for row in chain if row.expires_at is not None]
    start = (
        datetime.combine(period_time.astimezone(UTC).date(), time.min, tzinfo=UTC)
        if period_time is not None
        else None
    )
    checked: datetime | None = await session.scalar(
        text(
            "WITH instant AS MATERIALIZED (SELECT clock_timestamp() AS checked_at) "
            "UPDATE durable_tasks AS task SET updated_at=instant.checked_at "
            "FROM processing_jobs AS job, instant "
            "WHERE task.id=:task AND job.id=:job AND job.state='running' "
            "AND job.lease_token=:job_token AND job.lease_expires_at>instant.checked_at "
            "AND job.task_fencing_token=:token AND job.task_state_revision=:revision "
            "AND task.lease_fencing_token=:token AND task.state_revision=:revision "
            "AND task.state=ANY(:states) AND task.cancel_requested=false "
            "AND task.budget_wait_id IS NULL "
            "AND task.lease_expires_at>instant.checked_at "
            "AND (task.expires_at IS NULL OR task.expires_at>instant.checked_at) "
            "AND (CAST(:deadline AS timestamptz) IS NULL OR :deadline>instant.checked_at) "
            "AND (CAST(:rate AS timestamptz) IS NULL OR :rate>instant.checked_at) "
            "AND (CAST(:start AS timestamptz) IS NULL OR instant.checked_at>=:start) "
            "AND (CAST(:end AS timestamptz) IS NULL OR instant.checked_at<:end) "
            "RETURNING instant.checked_at",
        ),
        {
            "task": task.id,
            "job": job_id,
            "job_token": lease_token,
            "token": task.lease_fencing_token,
            "revision": task.state_revision,
            "states": sorted(EXECUTABLE),
            "deadline": min(deadlines) if deadlines else None,
            "rate": rate_expires_at,
            "start": start,
            "end": start + timedelta(days=1) if start else None,
        },
    )
    if checked is None:
        raise AdmissionGuardError(
            "model admission lease, revision, lifetime, rate or UTC day changed"
        )
    return checked


def origin_id(job: ProcessingJob) -> str | None:
    """The request a job serves, as recorded at admission."""
    return (job.conversation_request_id or job.message_id or job.builder_generation_id
            or job.translation_id or job.document_work_id)


def origin_matches(recorded: object, job: ProcessingJob) -> bool:
    # A translation is a cache deleted with its matter (Requirement 11.8). Its job
    # keeps the accounting with the link cleared, so only that link may be gone.
    if job.kind == "translation" and job.translation_id is None:
        return isinstance(recorded, str) and bool(recorded)
    # Document work is deleted with its matter or document, the same way.
    if job.kind == "document_work" and job.document_work_id is None:
        return isinstance(recorded, str) and bool(recorded)
    return recorded == origin_id(job)


def call_payload(receipt: ModelCall) -> dict[str, Any]:
    """Only admission-time fields; settlement must not rewrite this evidence."""
    return {
        "call_id": receipt.id,
        "task_id": receipt.task_id,
        "job_id": receipt.job_id,
        "lease_token": receipt.lease_token,
        "call_key": receipt.call_key,
        "input_hash": receipt.input_hash,
        "model": receipt.model,
        "location": receipt.location,
        "count_source": receipt.count_source,
        "counted_input_tokens": receipt.counted_input_tokens,
        "max_output_tokens": receipt.max_output_tokens,
        "input_rate_usd_nanos": receipt.input_rate_usd_nanos,
        "output_rate_usd_nanos": receipt.output_rate_usd_nanos,
        "rate_source": receipt.rate_source,
        "rate_expires_at": receipt.rate_expires_at.astimezone(UTC).isoformat(),
        "reserved_tokens": receipt.reserved_tokens,
        "reserved_cost_usd_nanos": receipt.reserved_cost_usd_nanos,
        "allowance_scope_hash": receipt.allowance_scope_hash,
        "admitted_at": receipt.created_at.astimezone(UTC).isoformat(),
    }


async def _bindings(session: AsyncSession, receipt: ModelCall) -> dict[str, Any]:
    scopes = list(
        (
            await session.execute(
                select(ModelAllowance)
                .join(
                    ModelCallAllowance,
                    ModelCallAllowance.allowance_id == ModelAllowance.id,
                )
                .where(ModelCallAllowance.call_id == receipt.id)
                .order_by(
                    ModelAllowance.scope_key,
                    ModelAllowance.period_start,
                )
            )
        ).scalars()
    )
    policies = list(
        (
            await session.execute(
                select(ModelCallBudgetPolicy)
                .where(
                    ModelCallBudgetPolicy.call_id == receipt.id,
                )
                .order_by(ModelCallBudgetPolicy.scope_key)
            )
        ).scalars()
    )
    for row in policies:
        version = await session.get(ModelBudgetPolicyVersion, row.policy_version_id)
        if version is None:
            raise AdmissionEvidenceError("model admission owner policy is missing")
        try:
            budget_policy.validate(version)
            snapshot = json.loads(row.snapshot)
            expected = {
                "schema": "owner-budget-admission-v1",
                "call_id": receipt.id,
                "scope_key": row.scope_key,
                "policy_version_id": version.id,
                "revision": version.revision,
                "policy_hash": version.policy_hash,
                "max_tokens": row.max_tokens,
                "max_cost_usd_nanos": row.max_cost_usd_nanos,
                "grants_execution": False,
            }
            if row.max_model_calls is not None:
                expected.update(schema="owner-budget-admission-v2",
                                max_model_calls=row.max_model_calls)
            if (
                snapshot != expected
                or hash_payload(snapshot) != row.snapshot_hash
                or row.scope_key != version.scope_key
                or row.scope_key not in {scope.scope_key for scope in scopes}
                or not 0 <= row.max_tokens <= version.max_tokens
                or not 0 <= row.max_cost_usd_nanos <= version.max_cost_usd_nanos
                or ((row.max_model_calls is None) != (version.max_model_calls is None))
                or (row.max_model_calls is not None and version.max_model_calls is not None
                    and not 0 <= row.max_model_calls <= version.max_model_calls)
            ):
                raise ValueError("owner policy admission changed")
        except (ValueError, budget_policy.BudgetPolicyConflict) as exc:
            raise AdmissionEvidenceError(
                "model admission owner policy requires reconciliation"
            ) from exc
    return {
        "scopes": [
            {"id": row.id, "scope_key": row.scope_key, "period_start": row.period_start.isoformat()}
            for row in scopes
        ],
        "owner_policies": [
            {
                "scope_key": row.scope_key,
                "version_id": row.policy_version_id,
                "snapshot_hash": row.snapshot_hash,
            }
            for row in policies
        ],
    }


async def record(
    session: AsyncSession,
    receipt: ModelCall,
    chain: list[DurableTask],
    *,
    checked_at: datetime,
) -> None:
    """After both conditional guards, alongside the reservation in the same transaction."""
    job = await session.get(ProcessingJob, receipt.job_id)
    assert job is not None
    snapshot = {
        "schema": "model-admission-v1",
        "decision": "allow",
        "permitted_effects": ["reserve_model_usage", "execute_reserved_model_call"],
        "grants_legal_release": False,
        "call": call_payload(receipt),
        "owner_user_id": chain[0].owner_user_id,
        "actor_agent_id": chain[0].agent_id,
        "job_kind": job.kind,
        "origin_id": origin_id(job),
        "checked_at": checked_at.isoformat(),
        "job_lease_expires_at": job.lease_expires_at.isoformat() if job.lease_expires_at else None,
        "chain": [
            {
                "id": row.id,
                "fencing_token": row.lease_fencing_token,
                "state_revision": row.state_revision,
                "expires_at": row.expires_at.isoformat() if row.expires_at else None,
                "max_tokens": row.max_tokens,
                "max_cost_usd_nanos": row.max_cost_usd_nanos,
                "max_model_calls": row.max_model_calls,
            }
            for row in chain
        ],
        "task_lease_expires_at": chain[-1].lease_expires_at.isoformat()
        if chain[-1].lease_expires_at
        else None,
        **await _bindings(session, receipt),
    }
    session.add(
        ModelAdmission(
            call_id=receipt.id,
            snapshot=json.dumps(snapshot, sort_keys=True),
            snapshot_hash=hash_payload(snapshot),
        )
    )


async def validate(session: AsyncSession, receipt: ModelCall) -> None:
    record = await session.get(ModelAdmission, receipt.id, populate_existing=True)
    try:
        snapshot = json.loads(record.snapshot) if record else None
        if (
            not isinstance(snapshot, dict)
            or record is None
            or snapshot.get("schema") != "model-admission-v1"
            or hash_payload(snapshot) != record.snapshot_hash
            or snapshot.get("call") != call_payload(receipt)
            or snapshot.get("decision") != "allow"
            or snapshot.get("permitted_effects")
            != ["reserve_model_usage", "execute_reserved_model_call"]
            or snapshot.get("grants_legal_release") is not False
        ):
            raise ValueError("missing or inconsistent admission")
        checked = datetime.fromisoformat(snapshot["checked_at"])
        chain = snapshot["chain"]
        if (
            not isinstance(chain, list)
            or not chain
            or chain[-1]["id"] != receipt.task_id
            or type(chain[-1]["fencing_token"]) is not int
            or chain[-1]["fencing_token"] < 1
            or type(chain[-1]["state_revision"]) is not int
            or chain[-1]["state_revision"] < 0
            or checked.tzinfo is None
            or checked != receipt.created_at
            or checked >= receipt.rate_expires_at
            or any(
                row["expires_at"] is not None
                and checked >= datetime.fromisoformat(row["expires_at"])
                for row in chain
            )
            or checked >= datetime.fromisoformat(snapshot["job_lease_expires_at"])
            or checked >= datetime.fromisoformat(snapshot["task_lease_expires_at"])
        ):
            raise ValueError("invalid admission guard")
        bindings = await _bindings(session, receipt)
        current_chain = await task_chain(session, receipt.task_id)
        job = await session.get(ProcessingJob, receipt.job_id)
        if (
            snapshot.get("scopes") != bindings["scopes"]
            or snapshot.get("owner_policies") != bindings["owner_policies"]
            or not bindings["scopes"]
            or receipt.allowance_status != "bound"
            or hash_payload(
                sorted((row["scope_key"], row["period_start"]) for row in bindings["scopes"])
            )
            != receipt.allowance_scope_hash
            or any(
                row["period_start"] != checked.astimezone(UTC).date().isoformat()
                for row in bindings["scopes"]
            )
            or [row["id"] for row in chain] != [row.id for row in current_chain]
            or snapshot.get("owner_user_id") != current_chain[0].owner_user_id
            or snapshot.get("actor_agent_id") != current_chain[0].agent_id
            or job is None
            or snapshot.get("job_kind") != job.kind
            or not origin_matches(snapshot.get("origin_id"), job)
        ):
            raise ValueError("admission allocation changed")
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        raise AdmissionEvidenceError("model admission evidence requires reconciliation") from exc
