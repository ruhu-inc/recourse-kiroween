"""Restricted operational usage accounting; no client-content browsing or release.

An operator attests to evidence held outside the ordinary application record.
The attestation is not an automated provider verification or an invoice. Original
scope bindings are required; historical owners are never inferred here.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.core.auth import Principal
from app.models.durable import (
    DurableTask,
    ModelAllowance,
    ModelCall,
    ModelUsageObservation,
    ModelUsageResolution,
    ProcessingJob,
)
from app.services import model_allowance as allowances
from app.services import task_service as tasks


class UsageAccessError(RuntimeError):
    """No operational access; do not enumerate receipts for ordinary users."""


class UsageStateError(RuntimeError):
    """The evidence snapshot or accounting state cannot support this decision."""


class ResolutionCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_snapshot: str = Field(pattern=r"^[0-9a-f]{64}$")
    outcome: Literal["reported_usage", "no_execution", "retain_ceiling"]
    evidence_reference: str = Field(min_length=1, max_length=256)
    evidence_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    input_tokens: int | None = Field(default=None, ge=1, le=1000000000, strict=True)
    output_tokens: int | None = Field(default=None, ge=0, le=1000000000, strict=True)

    @model_validator(mode="after")
    def valid_evidence(self) -> ResolutionCommand:
        self.evidence_reference = self.evidence_reference.strip()
        if not self.evidence_reference:
            raise ValueError("an external evidence reference is required")
        has_usage = self.input_tokens is not None and self.output_tokens is not None
        if self.outcome == "reported_usage" and not has_usage:
            raise ValueError("reported usage requires both token counts")
        if self.outcome != "reported_usage" and (
            self.input_tokens is not None or self.output_tokens is not None
        ):
            raise ValueError("token counts belong only to a reported-usage decision")
        return self


def _operator(principal: Principal) -> None:
    if not principal.is_operator:
        raise UsageAccessError("usage record not accessible")


def _hash(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def metadata(receipt: ModelCall) -> dict[str, Any]:
    # This allowlist deliberately excludes result_text and result_hash, inputs,
    # prompts, private documents and conversation content.
    fields = (
        "id", "task_id", "job_id", "lease_token", "model", "location", "state",
        "created_at", "updated_at", "count_source", "counted_input_tokens", "max_output_tokens",
        "reserved_tokens", "reserved_cost_usd_nanos", "actual_input_tokens", "actual_output_tokens",
        "accounted_tokens", "accounted_cost_usd_nanos", "usage_source", "error_code",
        "input_rate_usd_nanos", "output_rate_usd_nanos", "rate_source", "rate_expires_at",
        "allowance_status", "allowance_scope_hash",
    )
    return {field: getattr(receipt, field) for field in fields}


async def inspect(
    session: AsyncSession, call_id: str, principal: Principal,
) -> dict[str, Any]:
    _operator(principal)
    receipt = await session.get(ModelCall, call_id, options=[
        defer(ModelCall.result_text), defer(ModelCall.result_hash),
    ])
    if receipt is None:
        raise UsageAccessError("usage record not accessible")
    result = metadata(receipt)
    result["snapshot"] = _hash(result)
    job = await session.get(ProcessingJob, receipt.job_id)
    result["worker"] = None if job is None else {
        "state": job.state, "lease_token": job.lease_token,
        "lease_expires_at": job.lease_expires_at,
    }
    resolution = (await session.execute(select(ModelUsageResolution).where(
        ModelUsageResolution.call_id == call_id,
    ))).scalar_one_or_none()
    result["resolution"] = resolution_metadata(resolution) if resolution else None
    return result


async def pending(
    session: AsyncSession, principal: Principal, *, limit: int = 50,
    after_id: str | None = None,
) -> list[dict[str, Any]]:
    _operator(principal)
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    query = select(ModelCall).options(
        defer(ModelCall.result_text), defer(ModelCall.result_hash),
    ).where(or_(
        ModelCall.state.in_(("reserved", "uncertain", "usage_disputed")),
        ModelCall.allowance_status != "bound",
    ))
    if after_id is not None:
        query = query.where(ModelCall.id > after_id)
    receipts = (await session.execute(query.order_by(ModelCall.id).limit(limit))).scalars().all()
    return [dict(metadata(row), snapshot=_hash(metadata(row))) for row in receipts]


def resolution_metadata(resolution: ModelUsageResolution) -> dict[str, Any]:
    return {name: getattr(resolution, name) for name in (
        "id", "call_id", "resolved_by_user_id", "created_at", "outcome", "receipt_snapshot_hash",
        "evidence_reference", "evidence_sha256", "reported_input_tokens", "reported_output_tokens",
        "tokens_accounted", "cost_accounted_usd_nanos",
    )}


async def observations(
    session: AsyncSession, call_id: str, principal: Principal, *, limit: int = 50,
    after_id: str | None = None,
) -> list[dict[str, Any]]:
    _operator(principal)
    exists = await session.scalar(select(ModelCall.id).where(ModelCall.id == call_id))
    if exists is None:
        raise UsageAccessError("usage record not accessible")
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    query = select(ModelUsageObservation).where(ModelUsageObservation.call_id == call_id)
    if after_id is not None:
        query = query.where(ModelUsageObservation.id > after_id)
    rows = (await session.execute(query.order_by(ModelUsageObservation.id).limit(limit))).scalars()
    return [{name: getattr(row, name) for name in (
        "id", "call_id", "created_at", "observation_hash", "input_tokens", "output_tokens",
        "usage_source", "tokens_added", "cost_added_usd_nanos",
    )} for row in rows]


async def _locked(
    session: AsyncSession, call_id: str,
) -> tuple[list[DurableTask], ProcessingJob, ModelCall]:
    receipt = await session.get(ModelCall, call_id, options=[
        defer(ModelCall.result_text), defer(ModelCall.result_hash),
    ])
    if receipt is None:
        raise UsageAccessError("usage record not accessible")
    # Accounting remains possible after cancellation, expiry or revocation.
    chain = await tasks.task_chain(session, receipt.task_id, lock=True)
    job = (await session.execute(select(ProcessingJob).where(
        ProcessingJob.id == receipt.job_id,
    ).with_for_update().execution_options(populate_existing=True))).scalar_one()
    receipt = (await session.execute(select(ModelCall).options(
        defer(ModelCall.result_text), defer(ModelCall.result_hash),
    ).where(
        ModelCall.id == call_id,
    ).with_for_update().execution_options(populate_existing=True))).scalar_one()
    return chain, job, receipt


async def resolve(
    session: AsyncSession, call_id: str, principal: Principal, command: ResolutionCommand,
) -> ModelUsageResolution:
    _operator(principal)
    chain, job, receipt = await _locked(session, call_id)
    request_hash = _hash(command.model_dump())
    existing = (await session.execute(select(ModelUsageResolution).where(
        ModelUsageResolution.call_id == call_id,
    ))).scalar_one_or_none()
    if existing is not None:
        if (existing.request_hash != request_hash
                or existing.resolved_by_user_id != principal.user_id):
            raise UsageStateError("usage decision is immutable; investigate the existing record")
        await session.commit()
        return existing
    if _hash(metadata(receipt)) != command.expected_snapshot:
        raise UsageStateError("usage changed since inspection; inspect it again")
    now = await tasks.database_time(session)
    if job.state == "running" and (job.lease_expires_at is None or job.lease_expires_at > now):
        raise UsageStateError("a worker still holds this model attempt")
    if receipt.state not in ("reserved", "uncertain"):
        raise UsageStateError("only unresolved usage can be reconciled")
    if receipt.allowance_status not in ("bound", "disputed"):
        raise UsageStateError("original usage allocation must be established before reconciliation")
    try:
        shared = await allowances.lock_original(session, receipt)
    except allowances.AllowanceBindingError as exc:
        raise UsageStateError(str(exc)) from exc
    if not shared:
        raise UsageStateError("original usage allocation is missing")
    reported_input, reported_output = command.input_tokens, command.output_tokens
    if command.outcome == "no_execution":
        reported_input, reported_output = 0, 0
    known = (receipt.actual_input_tokens, receipt.actual_output_tokens)
    if any(recorded is not None and recorded != reported for recorded, reported in zip(
        known, (reported_input, reported_output), strict=True,
    )):
        raise UsageStateError("the decision contradicts recorded provider usage")
    if command.outcome == "retain_ceiling":
        tokens, cost = receipt.reserved_tokens, receipt.reserved_cost_usd_nanos
    else:
        assert reported_input is not None and reported_output is not None
        tokens = reported_input + reported_output
        cost = (reported_input * receipt.input_rate_usd_nanos
                + reported_output * receipt.output_rate_usd_nanos)
    accounting: list[DurableTask | ModelAllowance] = [*chain, *shared]
    from app.services.model_accounting_repair import assert_balances

    await assert_balances(session, chain, shared, receipt)
    for row in accounting:
        if (row.tokens_reserved < receipt.reserved_tokens
                or row.cost_reserved_usd_nanos < receipt.reserved_cost_usd_nanos):
            raise UsageStateError("reservation counters need investigation; no capacity released")
    for row in accounting:
        row.tokens_reserved -= receipt.reserved_tokens
        row.cost_reserved_usd_nanos -= receipt.reserved_cost_usd_nanos
        row.tokens_used += tokens
        row.cost_accounted_usd_nanos += cost
    receipt.state = "reconciled"
    # Restoring an allocation can retain a dispute hold on unresolved usage.
    # This separate evidence-bound decision closes only that uncertainty.
    receipt.allowance_status = "bound"
    receipt.actual_input_tokens, receipt.actual_output_tokens = reported_input, reported_output
    receipt.accounted_tokens, receipt.accounted_cost_usd_nanos = tokens, cost
    receipt.usage_source = "operator_attestation"
    receipt.error_code = "operator_reconciled"
    # Closing an accounting uncertainty is not approval to replay or release a draft.
    receipt.result_text = receipt.result_hash = None
    if job.state in ("queued", "running", "paused"):
        job.state = "failed"
        job.error = "model usage reconciled; no answer released"
        job.lease_token += 1
        job.lease_expires_at = None
    exceeded = (reported_input is not None and reported_output is not None
                and (reported_input > receipt.counted_input_tokens
                     or reported_output > receipt.max_output_tokens))
    if exceeded:
        await tasks.expire_tree(
            session, chain[0], "Reconciled model usage exceeded its reservation",
        )
    resolution = ModelUsageResolution(
        call_id=call_id, resolved_by_user_id=principal.user_id, request_hash=request_hash,
        receipt_snapshot_hash=command.expected_snapshot,
        evidence_reference=command.evidence_reference, evidence_sha256=command.evidence_sha256,
        outcome=command.outcome, reported_input_tokens=reported_input,
        reported_output_tokens=reported_output, tokens_accounted=tokens,
        cost_accounted_usd_nanos=cost,
    )
    session.add(resolution)
    await session.commit()
    return resolution


async def record_late_usage(
    session: AsyncSession, receipt: ModelCall, chain: list[DurableTask], *,
    input_tokens: int | None, output_tokens: int | None, usage_source: str | None,
) -> None:
    """Never refund an attestation or release a late answer; charge extra usage once."""
    resolution = (await session.execute(select(ModelUsageResolution).where(
        ModelUsageResolution.call_id == receipt.id,
    ))).scalar_one_or_none()
    if resolution is None or receipt.accounted_tokens is None:
        raise UsageStateError("reconciled usage record is incomplete")
    shared = await allowances.lock_original(session, receipt)
    from app.services.model_usage_dispute import baseline

    invalid_review = False
    try:
        reviewed = await baseline(session, receipt.id, resolution.id, receipt.allowance_scope_hash)
    except UsageStateError:
        # A damaged review cannot erase new paid usage or establish permission
        # to proceed. Retain the charge and reopen the restrictive hold below.
        reviewed, invalid_review = None, True
    known = input_tokens is not None and output_tokens is not None
    if input_tokens is not None and output_tokens is not None:
        tokens = input_tokens + output_tokens
        cost = (input_tokens * receipt.input_rate_usd_nanos
                + output_tokens * receipt.output_rate_usd_nanos)
    else:
        tokens, cost = receipt.reserved_tokens, receipt.reserved_cost_usd_nanos
    extra_tokens = max(0, tokens - receipt.accounted_tokens)
    extra_cost = max(0, cost - (receipt.accounted_cost_usd_nanos or 0))
    observation_hash = _hash((input_tokens, output_tokens, usage_source))
    existing = await session.scalar(select(ModelUsageObservation.id).where(
        ModelUsageObservation.call_id == receipt.id,
        ModelUsageObservation.observation_hash == observation_hash,
    ))
    if existing is None:
        session.add(ModelUsageObservation(
            call_id=receipt.id, observation_hash=observation_hash, input_tokens=input_tokens,
            output_tokens=output_tokens, usage_source=usage_source, tokens_added=extra_tokens,
            cost_added_usd_nanos=extra_cost,
        ))
    accounting: list[DurableTask | ModelAllowance] = [*chain, *shared]
    for row in accounting:
        row.tokens_used += extra_tokens
        row.cost_accounted_usd_nanos += extra_cost
    receipt.accounted_tokens += extra_tokens
    receipt.accounted_cost_usd_nanos = (receipt.accounted_cost_usd_nanos or 0) + extra_cost
    disagrees = (resolution.outcome != "retain_ceiling"
                 and (input_tokens, output_tokens) != (
                     resolution.reported_input_tokens, resolution.reported_output_tokens))
    exceeded = (input_tokens is not None and output_tokens is not None
                and (input_tokens > receipt.counted_input_tokens
                     or output_tokens > receipt.max_output_tokens))
    review_exceeded = exceeded
    if reviewed is not None:
        disagrees = (reviewed.outcome != "retain_ceiling" and (input_tokens, output_tokens) != (
            reviewed.input_tokens, reviewed.output_tokens,
        ))
        review_exceeded = (tokens > reviewed.tokens_covered
                           or cost > reviewed.cost_covered_usd_nanos)
    if disagrees or review_exceeded or invalid_review:
        receipt.state = "usage_disputed"
        receipt.allowance_status = "disputed"
        receipt.error_code = ("usage_dispute_decision_invalid" if invalid_review else
                              "late_usage_conflicts_with_resolution" if known
                              else "late_usage_unavailable")
    if known:
        receipt.actual_input_tokens, receipt.actual_output_tokens = input_tokens, output_tokens
        receipt.usage_source = usage_source
    if exceeded:
        await tasks.expire_tree(session, chain[0], "Late model usage exceeded its reservation")
    await session.commit()
