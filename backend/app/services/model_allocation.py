"""Audited reconstruction of previously unallocated shared model usage.

Historical professional owners require an explicit evidence-backed attestation.
Current agent ownership is not historical evidence. This flow only adds quota
charges/bindings and fences pending work; it never refunds, calls a model or
releases an answer.
"""

from __future__ import annotations

import json
from datetime import UTC
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.core.auth import Principal
from app.core.config import get_settings
from app.models.conversation import ConversationRequest
from app.models.durable import (
    DurableTask,
    ModelAllocationReconstruction,
    ModelAllowance,
    ModelCall,
    ModelCallAllowance,
    ProcessingJob,
)
from app.models.identity import Organisation, User
from app.models.network import AgentMessage
from app.services import model_allowance as allowances
from app.services import model_reconciliation as usage
from app.services import task_service as tasks


class AllocationCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_snapshot: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_reference: str = Field(min_length=1, max_length=256)
    evidence_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    historical_professional_scope: str | None = Field(
        default=None,
        pattern=r"^(user|organisation):[0-9a-f]{32}$",
    )

    @field_validator("evidence_reference")
    @classmethod
    def nonblank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("an external historical allocation evidence reference is required")
        return value


def reconstruction_metadata(record: ModelAllocationReconstruction) -> dict[str, Any]:
    return {
        name: getattr(record, name)
        for name in (
            "id",
            "call_id",
            "resolved_by_user_id",
            "created_at",
            "receipt_snapshot_hash",
            "evidence_reference",
            "evidence_sha256",
            "scope_snapshot",
            "scope_snapshot_hash",
            "tokens_reserved",
            "cost_reserved_usd_nanos",
            "tokens_accounted",
            "cost_accounted_usd_nanos",
        )
    }


async def _bindings(session: AsyncSession, call_id: str) -> list[list[str]]:
    rows = (
        await session.execute(
            select(
                ModelAllowance.id,
                ModelAllowance.scope_key,
                ModelAllowance.period_start,
            )
            .join(ModelCallAllowance, ModelCallAllowance.allowance_id == ModelAllowance.id)
            .where(
                ModelCallAllowance.call_id == call_id,
            )
            .order_by(ModelAllowance.scope_key, ModelAllowance.period_start)
        )
    ).all()
    return [[row.id, row.scope_key, row.period_start.isoformat()] for row in rows]


async def _snapshot(
    session: AsyncSession,
    receipt: ModelCall,
    job: ProcessingJob,
) -> dict[str, Any]:
    return {
        "receipt": usage.metadata(receipt),
        "bindings": await _bindings(session, receipt.id),
        "worker": {
            "id": job.id,
            "kind": job.kind,
            "state": job.state,
            "lease_token": job.lease_token,
            "lease_expires_at": job.lease_expires_at,
        },
    }


async def inspect(
    session: AsyncSession,
    call_id: str,
    principal: Principal,
) -> dict[str, Any]:
    usage._operator(principal)
    receipt = await session.get(
        ModelCall,
        call_id,
        options=[
            defer(ModelCall.result_text),
            defer(ModelCall.result_hash),
        ],
        populate_existing=True,
    )
    if receipt is None:
        raise usage.UsageAccessError("usage record not accessible")
    job = await session.get(ProcessingJob, receipt.job_id, populate_existing=True)
    if job is None:
        raise usage.UsageStateError("original processing job is missing")
    snapshot = await _snapshot(session, receipt, job)
    record = await session.scalar(
        select(ModelAllocationReconstruction).where(
            ModelAllocationReconstruction.call_id == call_id,
        )
    )
    return {
        **snapshot,
        "snapshot": usage._hash(snapshot),
        "reconstruction": reconstruction_metadata(record) if record else None,
    }


async def _scopes(
    session: AsyncSession,
    chain: list[DurableTask],
    job: ProcessingJob,
    receipt: ModelCall,
    command: AllocationCommand,
) -> list[allowances.ScopeLimit]:
    root = chain[0]
    if job.kind == "personal_conversation":
        request = (
            await session.get(ConversationRequest, job.conversation_request_id)
            if job.conversation_request_id
            else None
        )
        if (
            request is None
            or request.task_id != receipt.task_id
            or request.task_id != root.id
            or request.owner_user_id != root.owner_user_id
            or command.historical_professional_scope is not None
        ):
            raise usage.UsageStateError("private allocation must match its recorded owner request")
    elif job.kind in ("translation", "document_work"):
        # A translation is a cache that is retried under a new task or deleted with
        # its matter, so the receipt's own private task is the owner evidence.
        if receipt.task_id != root.id or command.historical_professional_scope is not None:
            raise usage.UsageStateError("private allocation must match its recorded owner request")
    elif job.kind == "inbound_request":
        message = await session.get(AgentMessage, job.message_id) if job.message_id else None
        scope = command.historical_professional_scope
        if message is None or message.task_id != receipt.task_id or scope is None:
            raise usage.UsageStateError("historical professional allocation evidence is required")
        kind, identity = scope.split(":", 1)
        exists = (
            await session.get(User, identity)
            if kind == "user"
            else await session.get(Organisation, identity)
        )
        if exists is None:
            raise usage.UsageStateError("historical accountable principal does not exist")
    else:
        raise usage.UsageStateError("processing job kind has no model allocation contract")
    keys = {"platform", f"user:{root.owner_user_id}"}
    if command.historical_professional_scope:
        keys.add(command.historical_professional_scope)
    settings = get_settings()
    limits = {
        "platform": (
            settings.model_platform_daily_max_tokens,
            settings.model_platform_daily_max_cost_usd_nanos,
        ),
        "user": (
            settings.model_user_daily_max_tokens,
            settings.model_user_daily_max_cost_usd_nanos,
        ),
        "organisation": (
            settings.model_organisation_daily_max_tokens,
            settings.model_organisation_daily_max_cost_usd_nanos,
        ),
    }
    return [allowances.ScopeLimit(key, *limits[key.split(":", 1)[0]]) for key in sorted(keys)]


def _charges(receipt: ModelCall, *, allow_disputed: bool = False) -> tuple[int, int, int, int]:
    dimensions = (
        receipt.counted_input_tokens,
        receipt.max_output_tokens,
        receipt.input_rate_usd_nanos,
        receipt.output_rate_usd_nanos,
    )
    if (
        any(type(value) is not int or value < 0 for value in dimensions)
        or min(receipt.counted_input_tokens, receipt.max_output_tokens) < 1
        or receipt.reserved_tokens != receipt.counted_input_tokens + receipt.max_output_tokens
        or receipt.reserved_cost_usd_nanos
        != (
            receipt.counted_input_tokens * receipt.input_rate_usd_nanos
            + receipt.max_output_tokens * receipt.output_rate_usd_nanos
        )
    ):
        raise usage.UsageStateError("original reservation amounts require investigation")
    if (
        type(receipt.reserved_tokens) is not int
        or receipt.reserved_tokens <= 0
        or type(receipt.reserved_cost_usd_nanos) is not int
        or receipt.reserved_cost_usd_nanos < 0
    ):
        raise usage.UsageStateError("original reservation amounts require investigation")
    if receipt.state in ("reserved", "uncertain"):
        if receipt.accounted_tokens not in (None, 0) or receipt.accounted_cost_usd_nanos not in (
            None,
            0,
        ):
            raise usage.UsageStateError(
                "unresolved usage already has conflicting accounted amounts"
            )
        return receipt.reserved_tokens, receipt.reserved_cost_usd_nanos, 0, 0
    if receipt.state == "no_execution":
        # Released because the provider rejected the call before running it: the
        # hold went back to every counter and nothing was used. It still appears
        # in every ledger it was admitted to, where it must add nothing rather
        # than stop the reconciliation of the calls around it.
        if receipt.accounted_tokens != 0 or receipt.accounted_cost_usd_nanos != 0:
            raise usage.UsageStateError("released usage has conflicting accounted amounts")
        return 0, 0, 0, 0
    accounted_states = ("settled", "exceeded", "reconciled")
    if receipt.state in accounted_states or (allow_disputed and receipt.state == "usage_disputed"):
        if (
            type(receipt.accounted_tokens) is not int
            or receipt.accounted_tokens < 0
            or type(receipt.accounted_cost_usd_nanos) is not int
            or receipt.accounted_cost_usd_nanos < 0
        ):
            raise usage.UsageStateError("recorded model usage amounts require investigation")
        known = (receipt.actual_input_tokens, receipt.actual_output_tokens)
        if all(type(value) is int and value >= 0 for value in known):
            assert (
                receipt.actual_input_tokens is not None and receipt.actual_output_tokens is not None
            )
            floor_tokens = receipt.actual_input_tokens + receipt.actual_output_tokens
            floor_cost = (
                receipt.actual_input_tokens * receipt.input_rate_usd_nanos
                + receipt.actual_output_tokens * receipt.output_rate_usd_nanos
            )
            if (
                receipt.state not in ("reconciled", "usage_disputed")
                and receipt.actual_input_tokens < 1
            ):
                raise usage.UsageStateError("recorded model usage amounts require investigation")
        elif receipt.state in ("reconciled", "usage_disputed") and known == (None, None):
            floor_tokens, floor_cost = receipt.reserved_tokens, receipt.reserved_cost_usd_nanos
        else:
            raise usage.UsageStateError("recorded model usage amounts require investigation")
        if receipt.accounted_tokens < floor_tokens or receipt.accounted_cost_usd_nanos < floor_cost:
            raise usage.UsageStateError("recorded model usage undercounts known provider usage")
        return 0, 0, receipt.accounted_tokens, receipt.accounted_cost_usd_nanos
    raise usage.UsageStateError("disputed or unknown usage requires a separate investigation")


async def reconstruct(
    session: AsyncSession,
    call_id: str,
    principal: Principal,
    command: AllocationCommand,
) -> ModelAllocationReconstruction:
    usage._operator(principal)
    try:
        with session.no_autoflush:
            if session.new or session.deleted or any(session.is_modified(r) for r in session.dirty):
                raise usage.UsageStateError("allocation cannot commit unrelated application edits")
            return await _reconstruct(session, call_id, principal, command)
    except Exception:
        await session.rollback()
        raise


async def _reconstruct(
    session: AsyncSession,
    call_id: str,
    principal: Principal,
    command: AllocationCommand,
) -> ModelAllocationReconstruction:
    chain, job, receipt = await usage._locked(session, call_id)
    request_hash = usage._hash(command.model_dump())
    existing = await session.scalar(
        select(ModelAllocationReconstruction).where(
            ModelAllocationReconstruction.call_id == call_id,
        )
    )
    if existing:
        bindings = await _bindings(session, call_id)
        try:
            saved_scopes = json.loads(existing.scope_snapshot)
        except ValueError as exc:
            raise usage.UsageStateError("allocation evidence requires investigation") from exc
        if (
            existing.request_hash != request_hash
            or existing.resolved_by_user_id != principal.user_id
            or usage._hash(saved_scopes) != existing.scope_snapshot_hash
            or saved_scopes != bindings
            or receipt.allowance_status != "bound"
        ):
            raise usage.UsageStateError("allocation decision differs or requires investigation")
        try:
            await allowances.lock_original(session, receipt)
        except allowances.AllowanceBindingError as exc:
            raise usage.UsageStateError(str(exc)) from exc
        await session.commit()
        return existing
    snapshot = await _snapshot(session, receipt, job)
    if usage._hash(snapshot) != command.expected_snapshot:
        raise usage.UsageStateError("usage allocation changed since inspection; inspect it again")
    if (
        receipt.allowance_status != "unassigned"
        or receipt.allowance_scope_hash is not None
        or snapshot["bindings"]
        or receipt.error_code == "allowance_binding_invalid"
    ):
        raise usage.UsageStateError("only previously unallocated receipts can be reconstructed")
    now = await tasks.database_time(session)
    if receipt.created_at.tzinfo is None or receipt.created_at > now:
        raise usage.UsageStateError("original admission time requires investigation")
    if job.state == "running" and (job.lease_expires_at is None or job.lease_expires_at > now):
        raise usage.UsageStateError("a worker still holds this model attempt")
    reserved, reserved_cost, accounted, accounted_cost = _charges(receipt)
    if any(
        row.tokens_reserved < reserved
        or row.cost_reserved_usd_nanos < reserved_cost
        or row.tokens_used < accounted
        or row.cost_accounted_usd_nanos < accounted_cost
        for row in chain
    ):
        raise usage.UsageStateError("task counters require investigation; no allocation changed")
    rows = []
    period = receipt.created_at.astimezone(UTC).date()
    for limit in await _scopes(session, chain, job, receipt, command):
        await session.execute(
            insert(ModelAllowance)
            .values(
                scope_key=limit.key,
                period_start=period,
                max_tokens=limit.tokens,
                max_cost_usd_nanos=limit.cost_usd_nanos,
            )
            .on_conflict_do_nothing(index_elements=["scope_key", "period_start"])
        )
        row = (
            await session.execute(
                select(ModelAllowance)
                .where(
                    ModelAllowance.scope_key == limit.key,
                    ModelAllowance.period_start == period,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        if (
            min(
                row.tokens_reserved,
                row.cost_reserved_usd_nanos,
                row.tokens_used,
                row.cost_accounted_usd_nanos,
            )
            < 0
        ):
            raise usage.UsageStateError(
                "shared counters require investigation; no allocation changed"
            )
        row.max_tokens = min(row.max_tokens, limit.tokens)
        row.max_cost_usd_nanos = min(row.max_cost_usd_nanos, limit.cost_usd_nanos)
        row.tokens_reserved += reserved
        row.cost_reserved_usd_nanos += reserved_cost
        row.tokens_used += accounted
        row.cost_accounted_usd_nanos += accounted_cost
        session.add(ModelCallAllowance(call_id=receipt.id, allowance_id=row.id))
        rows.append(row)
    # Even a successful repair is not permission to release a cached answer.
    if job.state in ("queued", "running", "paused"):
        job.state = "failed"
        job.error = "historical model allocation reconstructed; no answer released"
        job.lease_token += 1
        job.lease_expires_at = None
    receipt.allowance_status = "bound"
    receipt.allowance_scope_hash = allowances.scope_hash(rows)
    exceeded = receipt.state == "exceeded" or (
        receipt.actual_input_tokens is not None
        and receipt.actual_output_tokens is not None
        and (
            receipt.actual_input_tokens > receipt.counted_input_tokens
            or receipt.actual_output_tokens > receipt.max_output_tokens
        )
    )
    if exceeded:
        await tasks.expire_tree(
            session, chain[0], "Historical model usage exceeded its reservation"
        )
    await session.flush()
    scopes = await _bindings(session, call_id)
    record = ModelAllocationReconstruction(
        call_id=receipt.id,
        resolved_by_user_id=principal.user_id,
        request_hash=request_hash,
        receipt_snapshot_hash=command.expected_snapshot,
        evidence_reference=command.evidence_reference,
        evidence_sha256=command.evidence_sha256,
        scope_snapshot=json.dumps(scopes),
        scope_snapshot_hash=usage._hash(scopes),
        tokens_reserved=reserved,
        cost_reserved_usd_nanos=reserved_cost,
        tokens_accounted=accounted,
        cost_accounted_usd_nanos=accounted_cost,
    )
    session.add(record)
    await session.commit()
    return record
