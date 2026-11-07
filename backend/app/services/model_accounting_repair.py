"""Evidence-bound restoration of proven bindings and minimum ledger balances.

Repairs can add missing balances but cannot refund higher counters, guess an
original scope, clear a usage dispute, restart work or release an answer.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Select, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.core.auth import Principal
from app.models.durable import (
    DurableTask,
    ModelAccountingRepair,
    ModelAllowance,
    ModelCall,
    ModelCallAllowance,
    ProcessingJob,
)
from app.services import model_allocation as allocation
from app.services import model_allowance as allowances
from app.services import model_reconciliation as usage
from app.services import task_service as tasks

BALANCES = ("tokens_reserved", "cost_reserved_usd_nanos", "tokens_used", "cost_accounted_usd_nanos")
_SCOPE = re.compile(r"^(platform|(?:user|organisation):[0-9a-f]{32})$")


class ScopeCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    original_scopes: list[str] = Field(min_length=2, max_length=3)

    @field_validator("original_scopes")
    @classmethod
    def exact_scopes(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value) or any(not _SCOPE.fullmatch(key) for key in value):
            raise ValueError("provide distinct original platform/user/organisation scopes")
        return sorted(value)


class RepairCommand(ScopeCommand):
    client_operation_id: str = Field(min_length=1, max_length=128)
    expected_snapshot: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_reference: str = Field(min_length=1, max_length=256)
    evidence_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("client_operation_id", "evidence_reference")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("an operation identity and restricted evidence reference are required")
        return value.strip()


def _balance(row: DurableTask | ModelAllowance) -> dict[str, int]:
    return {name: getattr(row, name) for name in BALANCES}


def _minimum(before: dict[str, int], floor: dict[str, int]) -> dict[str, int]:
    return {name: max(before[name], floor[name], 0) for name in BALANCES}


async def _floor(
    session: AsyncSession,
    query: Select[ModelCall],
    *,
    target: ModelCall,
) -> tuple[dict[str, int], str, int]:
    """Stream operational metadata; never load cached model answers or prompts."""
    stream = await session.stream(
        query.options(
            defer(ModelCall.result_text),
            defer(ModelCall.result_hash),
        )
        .order_by(ModelCall.id)
        .execution_options(yield_per=100, populate_existing=True)
    )
    totals = dict.fromkeys(BALANCES, 0)
    digest = hashlib.sha256()
    count = 0
    async for receipt in stream.scalars():
        bindings = await allocation._bindings(session, receipt.id)
        if receipt.id != target.id:
            proof = [(binding[1], binding[2]) for binding in bindings]
            if (
                receipt.allowance_scope_hash is None
                or not bindings
                or receipt.allowance_scope_hash
                != hashlib.sha256(
                    json.dumps(
                        sorted(proof),
                    ).encode()
                ).hexdigest()
            ):
                raise usage.UsageStateError("another ledger allocation requires investigation")
        amounts = allocation._charges(receipt, allow_disputed=True)
        for name, amount in zip(BALANCES, amounts, strict=True):
            totals[name] += amount
            if totals[name] > 9223372036854775807:
                raise usage.UsageStateError("ledger totals exceed the accounting storage range")
        digest.update(usage._hash([usage.metadata(receipt), bindings]).encode())
        count += 1
    return totals, digest.hexdigest(), count


def _task_calls(task_id: str) -> Select[ModelCall]:
    subtree = select(DurableTask.id).where(DurableTask.id == task_id).cte(recursive=True)
    subtree = subtree.union_all(
        select(DurableTask.id).where(
            DurableTask.parent_task_id == subtree.c.id,
        )
    )
    return select(ModelCall).where(ModelCall.task_id.in_(select(subtree.c.id)))


def _quota_calls(allowance_id: str, receipt_id: str) -> Select[ModelCall]:
    return select(ModelCall).where(
        or_(
            ModelCall.id == receipt_id,
            exists().where(
                ModelCallAllowance.call_id == ModelCall.id,
                ModelCallAllowance.allowance_id == allowance_id,
            ),
        )
    )


async def assert_balances(
    session: AsyncSession,
    chain: list[DurableTask],
    shared: list[ModelAllowance],
    receipt: ModelCall,
) -> None:
    """Caller holds ancestry/receipt/scope locks before releasing any capacity."""
    for task in chain:
        floor, _, _ = await _floor(session, _task_calls(task.id), target=receipt)
        if any(getattr(task, name) < floor[name] for name in BALANCES):
            raise usage.UsageStateError(
                "task counters need investigation before capacity is released"
            )
    for row in shared:
        floor, _, _ = await _floor(session, _quota_calls(row.id, receipt.id), target=receipt)
        if any(getattr(row, name) < floor[name] for name in BALANCES):
            raise usage.UsageStateError(
                "shared counters need investigation before capacity is released"
            )


async def _prepare(
    session: AsyncSession,
    call_id: str,
    original_scopes: list[str],
) -> tuple[dict[str, Any], list[DurableTask], ProcessingJob, ModelCall, list[ModelAllowance]]:
    chain, job, receipt = await usage._locked(session, call_id)
    now = await tasks.database_time(session)
    if job.state in ("running", "closing") and (
        job.lease_expires_at is None or job.lease_expires_at > now
    ):
        raise usage.UsageStateError("a worker still holds this model attempt")
    if (
        receipt.created_at.tzinfo is None
        or receipt.created_at > now
        or receipt.allowance_scope_hash is None
        or receipt.allowance_status not in ("bound", "unassigned", "disputed")
    ):
        raise usage.UsageStateError(
            "original allocation proof is missing; use historical investigation"
        )
    if not {"platform", f"user:{chain[0].owner_user_id}"}.issubset(original_scopes):
        raise usage.UsageStateError(
            "original scopes must include platform and the recorded task owner"
        )
    period = receipt.created_at.astimezone(UTC).date()
    rows = list(
        (
            await session.execute(
                select(ModelAllowance)
                .where(
                    ModelAllowance.period_start == period,
                    ModelAllowance.scope_key.in_(original_scopes),
                )
                .order_by(ModelAllowance.scope_key)
                .with_for_update()
                .execution_options(
                    populate_existing=True,
                )
            )
        ).scalars()
    )
    if (
        len(rows) != len(original_scopes)
        or allowances.scope_hash(rows) != receipt.allowance_scope_hash
    ):
        raise usage.UsageStateError("provided scopes do not prove the original stored allocation")
    current = await allocation._bindings(session, call_id)
    wanted = [[row.id, row.scope_key, row.period_start.isoformat()] for row in rows]
    if any(binding not in wanted for binding in current):
        raise usage.UsageStateError("unexpected allocation links need a separate investigation")
    task_plans = []
    for task in chain:
        floor, fingerprint, count = await _floor(session, _task_calls(task.id), target=receipt)
        before = _balance(task)
        task_plans.append(
            {
                "id": task.id,
                "state": task.state,
                "state_revision": task.state_revision,
                "before": before,
                "ledger_floor": floor,
                "after": _minimum(before, floor),
                "ledger_hash": fingerprint,
                "receipt_count": count,
            }
        )
    quota_plans = []
    for row in rows:
        floor, fingerprint, count = await _floor(
            session, _quota_calls(row.id, receipt.id), target=receipt
        )
        before = _balance(row)
        quota_plans.append(
            {
                "id": row.id,
                "scope_key": row.scope_key,
                "period_start": row.period_start.isoformat(),
                "max_tokens": row.max_tokens,
                "max_cost_usd_nanos": row.max_cost_usd_nanos,
                "before": before,
                "ledger_floor": floor,
                "after": _minimum(before, floor),
                "ledger_hash": fingerprint,
                "receipt_count": count,
            }
        )
    snapshot = {
        "schema": "model-accounting-repair-preview-v1",
        "source": await allocation._snapshot(session, receipt, job),
        "original_scope_hash": receipt.allowance_scope_hash,
        "bindings_after": wanted,
        "tasks": task_plans,
        "allowances": quota_plans,
        "grants_execution": False,
    }
    return snapshot, chain, job, receipt, rows


def _clean(session: AsyncSession) -> None:
    if session.new or session.deleted or any(session.is_modified(row) for row in session.dirty):
        raise usage.UsageStateError("accounting repair cannot include unrelated application edits")


async def preview(
    session: AsyncSession,
    call_id: str,
    principal: Principal,
    command: ScopeCommand,
) -> dict[str, Any]:
    usage._operator(principal)
    try:
        with session.no_autoflush:
            _clean(session)
            snapshot, _, _, _, _ = await _prepare(session, call_id, command.original_scopes)
            result = {**snapshot, "snapshot": usage._hash(snapshot)}
        await session.rollback()
        return result
    except Exception:
        await session.rollback()
        raise


def metadata(record: ModelAccountingRepair) -> dict[str, Any]:
    return {
        name: getattr(record, name)
        for name in (
            "id",
            "call_id",
            "client_operation_id",
            "actor_user_id",
            "created_at",
            "evidence_reference",
            "evidence_sha256",
            "before_snapshot",
            "before_hash",
            "result_snapshot",
            "result_hash",
        )
    }


async def _replay(
    session: AsyncSession,
    record: ModelAccountingRepair,
    principal: Principal,
    command: RepairCommand,
    receipt: ModelCall,
    chain: list[DurableTask],
) -> ModelAccountingRepair:
    try:
        before, result = json.loads(record.before_snapshot), json.loads(record.result_snapshot)
    except ValueError as exc:
        raise usage.UsageStateError("repair evidence requires investigation") from exc
    if (
        not isinstance(before, dict)
        or not isinstance(result, dict)
        or before.get("schema") != "model-accounting-repair-preview-v1"
        or result.get("schema") != "model-accounting-repair-v1"
        or before.get("grants_execution") is not False
        or result.get("grants_execution") is not False
        or record.actor_user_id != principal.user_id
        or record.request_hash != usage._hash(command.model_dump())
        or record.evidence_reference != command.evidence_reference
        or record.evidence_sha256 != command.evidence_sha256
        or usage._hash(before) != record.before_hash
        or record.before_hash != command.expected_snapshot
        or usage._hash(result) != record.result_hash
        or result.get("call_id") != receipt.id
        or result.get("bindings") != await allocation._bindings(session, receipt.id)
        or result.get("original_scope_hash") != receipt.allowance_scope_hash
        or receipt.allowance_status not in ("bound", "disputed")
    ):
        raise usage.UsageStateError("repair decision differs or requires investigation")
    try:
        shared = await allowances.lock_original(session, receipt)
    except allowances.AllowanceBindingError as exc:
        raise usage.UsageStateError(str(exc)) from exc
    await assert_balances(session, chain, shared, receipt)
    await session.commit()
    return record


async def repair(
    session: AsyncSession,
    call_id: str,
    principal: Principal,
    command: RepairCommand,
) -> ModelAccountingRepair:
    usage._operator(principal)
    try:
        with session.no_autoflush:
            _clean(session)
            chain, _, receipt = await usage._locked(session, call_id)
            existing = await session.scalar(
                select(ModelAccountingRepair).where(
                    ModelAccountingRepair.call_id == call_id,
                    ModelAccountingRepair.client_operation_id == command.client_operation_id,
                )
            )
            if existing is not None:
                return await _replay(session, existing, principal, command, receipt, chain)
            snapshot, chain, job, receipt, rows = await _prepare(
                session,
                call_id,
                command.original_scopes,
            )
            if usage._hash(snapshot) != command.expected_snapshot:
                raise usage.UsageStateError("accounting changed since preview; inspect it again")
            existing_ids = {binding[0] for binding in snapshot["source"]["bindings"]}
            for row in rows:
                if row.id not in existing_ids:
                    session.add(ModelCallAllowance(call_id=receipt.id, allowance_id=row.id))
            for task, plan in zip(chain, snapshot["tasks"], strict=True):
                for name in BALANCES:
                    setattr(task, name, plan["after"][name])
            for allowance, plan in zip(rows, snapshot["allowances"], strict=True):
                for name in BALANCES:
                    setattr(allowance, name, plan["after"][name])
            if job.state in ("queued", "running", "closing", "paused"):
                job.state = "failed"
                job.error = "model accounting repaired; no answer released"
                job.lease_token += 1
                job.lease_expires_at = None
            unresolved = receipt.state in ("reserved", "uncertain", "usage_disputed")
            receipt.allowance_status = "disputed" if unresolved else "bound"
            exceeded = (
                receipt.actual_input_tokens is not None
                and receipt.actual_output_tokens is not None
                and (
                    receipt.actual_input_tokens > receipt.counted_input_tokens
                    or receipt.actual_output_tokens > receipt.max_output_tokens
                )
            ) or any(
                row.tokens_used + row.tokens_reserved > row.max_tokens
                or row.cost_accounted_usd_nanos + row.cost_reserved_usd_nanos
                > row.max_cost_usd_nanos
                for row in chain
            )
            # Expiry reloads task rows. Preserve these staged balance updates
            # before that reload while keeping every write in this transaction.
            await session.flush()
            if exceeded:
                await tasks.expire_tree(
                    session, chain[0], "Repaired model accounting exceeded its allowance"
                )
            await session.flush()
            result = {
                "schema": "model-accounting-repair-v1",
                "call_id": receipt.id,
                "original_scope_hash": receipt.allowance_scope_hash,
                "bindings": await allocation._bindings(session, receipt.id),
                "tasks": [{"id": row.id, "balance": _balance(row)} for row in chain],
                "allowances": [{"id": row.id, "balance": _balance(row)} for row in rows],
                "allocation_state": receipt.allowance_status,
                "job_state": job.state,
                "grants_execution": False,
            }
            record = ModelAccountingRepair(
                call_id=receipt.id,
                client_operation_id=command.client_operation_id,
                actor_user_id=principal.user_id,
                request_hash=usage._hash(command.model_dump()),
                evidence_reference=command.evidence_reference,
                evidence_sha256=command.evidence_sha256,
                before_snapshot=json.dumps(snapshot, sort_keys=True, default=str),
                before_hash=command.expected_snapshot,
                result_snapshot=json.dumps(result, sort_keys=True),
                result_hash=usage._hash(result),
            )
            session.add(record)
            await session.commit()
            return record
    except Exception:
        await session.rollback()
        raise


async def history(
    session: AsyncSession,
    call_id: str,
    principal: Principal,
    *,
    after_id: str | None = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    usage._operator(principal)
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    if await session.scalar(select(ModelCall.id).where(ModelCall.id == call_id)) is None:
        raise usage.UsageAccessError("usage record not accessible")
    query = select(ModelAccountingRepair).where(ModelAccountingRepair.call_id == call_id)
    if after_id:
        query = query.where(ModelAccountingRepair.id > after_id)
    records = (
        await session.execute(query.order_by(ModelAccountingRepair.id).limit(limit))
    ).scalars()
    return [metadata(record) for record in records]
