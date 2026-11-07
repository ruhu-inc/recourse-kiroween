"""Append-only operational review of conflicting late usage, never answer release."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal
from app.models.durable import (
    DurableTask,
    ModelAllowance,
    ModelCall,
    ModelUsageDisputeDecision,
    ModelUsageObservation,
    ModelUsageResolution,
    ProcessingJob,
)
from app.services import model_accounting_repair as repair
from app.services import model_allocation as allocation
from app.services import model_allowance as allowances
from app.services import model_reconciliation as usage
from app.services import task_service as tasks


class DisputeCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_operation_id: str = Field(min_length=1, max_length=128)
    expected_snapshot: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_reference: str = Field(min_length=1, max_length=256)
    evidence_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    outcome: Literal["reported_usage", "retain_ceiling"]
    input_tokens: int | None = Field(default=None, ge=1, le=1000000000, strict=True)
    output_tokens: int | None = Field(default=None, ge=0, le=1000000000, strict=True)

    @field_validator("client_operation_id", "evidence_reference")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("an operation identity and restricted evidence reference are required")
        return value.strip()

    @model_validator(mode="after")
    def usage_shape(self) -> DisputeCommand:
        if self.outcome == "reported_usage":
            if self.input_tokens is None or self.output_tokens is None:
                raise ValueError("reported usage requires both token counts")
        elif self.input_tokens is not None or self.output_tokens is not None:
            raise ValueError("retaining a ceiling does not assert actual usage")
        return self


@dataclass(frozen=True)
class ReviewedBaseline:
    outcome: str
    input_tokens: int | None
    output_tokens: int | None
    tokens_covered: int
    cost_covered_usd_nanos: int


def _core(record: ModelUsageDisputeDecision) -> dict[str, Any]:
    return {
        "schema": "model-usage-dispute-decision-v1",
        "call_id": record.call_id,
        "resolution_id": record.resolution_id,
        "revision": record.revision,
        "actor_user_id": record.actor_user_id,
        "request_hash": record.request_hash,
        "outcome": record.outcome,
        "input_tokens": record.reported_input_tokens,
        "output_tokens": record.reported_output_tokens,
        "tokens_covered": record.tokens_covered,
        "cost_covered_usd_nanos": record.cost_covered_usd_nanos,
        "evidence_reference": record.evidence_reference,
        "evidence_sha256": record.evidence_sha256,
        "grants_execution": False,
    }


def _validate(record: ModelUsageDisputeDecision) -> None:
    try:
        before, result = json.loads(record.before_snapshot), json.loads(record.result_snapshot)
    except ValueError as exc:
        raise usage.UsageStateError("usage dispute evidence requires investigation") from exc
    if (
        not isinstance(before, dict)
        or not isinstance(result, dict)
        or before.get("schema") != "model-usage-dispute-review-v1"
        or before.get("grants_execution") is not False
        or usage._hash(before) != record.before_hash
        or usage._hash(result) != record.result_hash
        or result != _core(record)
        or record.revision < 1
        or record.outcome not in ("reported_usage", "retain_ceiling")
        or record.tokens_covered < 0
        or record.cost_covered_usd_nanos < 0
    ):
        raise usage.UsageStateError("usage dispute evidence requires investigation")
    source, original, previous = (
        before.get("source"),
        before.get("resolution"),
        before.get("previous"),
    )
    basis = source.get("receipt") if isinstance(source, dict) else None
    if (
        not isinstance(basis, dict)
        or not isinstance(original, dict)
        or basis.get("id") != record.call_id
        or original.get("id") != record.resolution_id
        or not isinstance(basis.get("allowance_scope_hash"), str)
        or len(basis["allowance_scope_hash"]) != 64
        or basis.get("state") != "usage_disputed"
        or basis.get("allowance_status") != "disputed"
        or (record.revision == 1 and previous is not None)
        or (
            record.revision > 1
            and (not isinstance(previous, dict) or previous.get("revision") != record.revision - 1)
        )
    ):
        raise usage.UsageStateError(
            "dispute evidence does not bind its call and preceding decision"
        )
    amounts = (
        "accounted_tokens",
        "accounted_cost_usd_nanos",
        "reserved_tokens",
        "reserved_cost_usd_nanos",
        "input_rate_usd_nanos",
        "output_rate_usd_nanos",
    )
    if (
        any(type(basis.get(name)) is not int or basis[name] < 0 for name in amounts)
        or record.tokens_covered < basis["accounted_tokens"]
        or record.cost_covered_usd_nanos < basis["accounted_cost_usd_nanos"]
    ):
        raise usage.UsageStateError("reviewed coverage cannot reduce its recorded usage")
    if record.outcome == "reported_usage":
        if (
            type(record.reported_input_tokens) is not int
            or record.reported_input_tokens < 1
            or type(record.reported_output_tokens) is not int
            or record.reported_output_tokens < 0
            or record.tokens_covered < record.reported_input_tokens + record.reported_output_tokens
        ):
            raise usage.UsageStateError("reviewed usage amounts require investigation")
        if record.cost_covered_usd_nanos < (
            record.reported_input_tokens * basis["input_rate_usd_nanos"]
            + record.reported_output_tokens * basis["output_rate_usd_nanos"]
        ):
            raise usage.UsageStateError("reviewed cost coverage is incomplete")
    elif record.reported_input_tokens is not None or record.reported_output_tokens is not None:
        raise usage.UsageStateError("a ceiling decision cannot establish actual token counts")
    elif (
        record.tokens_covered < basis["reserved_tokens"]
        or record.cost_covered_usd_nanos < basis["reserved_cost_usd_nanos"]
    ):
        raise usage.UsageStateError("reviewed ceiling coverage is incomplete")


async def latest(
    session: AsyncSession,
    call_id: str,
    resolution_id: str,
) -> ModelUsageDisputeDecision | None:
    record = await session.scalar(
        select(ModelUsageDisputeDecision)
        .where(
            ModelUsageDisputeDecision.call_id == call_id,
        )
        .order_by(ModelUsageDisputeDecision.revision.desc())
        .limit(1)
    )
    if record is not None:
        _validate(record)
        if record.resolution_id != resolution_id:
            raise usage.UsageStateError("dispute review is not bound to the original decision")
    return record


async def baseline(
    session: AsyncSession,
    call_id: str,
    resolution_id: str,
    scope_hash: str | None,
) -> ReviewedBaseline | None:
    record = await latest(session, call_id, resolution_id)
    if record is None:
        return None
    before = json.loads(record.before_snapshot)
    if before["source"]["receipt"].get("allowance_scope_hash") != scope_hash:
        raise usage.UsageStateError("reviewed allocation no longer matches the receipt")
    return ReviewedBaseline(
        record.outcome,
        record.reported_input_tokens,
        record.reported_output_tokens,
        record.tokens_covered,
        record.cost_covered_usd_nanos,
    )


def metadata(record: ModelUsageDisputeDecision) -> dict[str, Any]:
    return {
        name: getattr(record, name)
        for name in (
            "id",
            "call_id",
            "resolution_id",
            "revision",
            "client_operation_id",
            "actor_user_id",
            "created_at",
            "outcome",
            "reported_input_tokens",
            "reported_output_tokens",
            "tokens_covered",
            "cost_covered_usd_nanos",
            "evidence_reference",
            "evidence_sha256",
            "before_snapshot",
            "before_hash",
            "result_snapshot",
            "result_hash",
        )
    }


async def _observations(session: AsyncSession, call_id: str) -> dict[str, Any]:
    digest, count = hashlib.sha256(), 0
    stream = await session.stream(
        select(ModelUsageObservation)
        .where(
            ModelUsageObservation.call_id == call_id,
        )
        .order_by(ModelUsageObservation.id)
        .execution_options(yield_per=100)
    )
    async for row in stream.scalars():
        digest.update(
            usage._hash(
                {
                    name: getattr(row, name)
                    for name in (
                        "id",
                        "call_id",
                        "created_at",
                        "observation_hash",
                        "input_tokens",
                        "output_tokens",
                        "usage_source",
                        "tokens_added",
                        "cost_added_usd_nanos",
                    )
                }
            ).encode()
        )
        count += 1
    return {"count": count, "hash": digest.hexdigest()}


async def _state(
    session: AsyncSession,
    call_id: str,
) -> tuple[
    dict[str, Any],
    list[DurableTask],
    ProcessingJob,
    ModelCall,
    list[ModelAllowance],
    ModelUsageResolution,
    ModelUsageDisputeDecision | None,
]:
    chain, job, receipt = await usage._locked(session, call_id)
    resolution = await session.scalar(
        select(ModelUsageResolution).where(
            ModelUsageResolution.call_id == call_id,
        )
    )
    if resolution is None or receipt.state not in ("reconciled", "usage_disputed"):
        raise usage.UsageStateError("there is no reconciled usage dispute to review")
    try:
        shared = await allowances.lock_original(session, receipt)
    except allowances.AllowanceBindingError as exc:
        raise usage.UsageStateError(str(exc)) from exc
    if not shared:
        raise usage.UsageStateError("original allocation is missing")
    previous = await latest(session, call_id, resolution.id)
    observation = await _observations(session, call_id)
    if observation["count"] == 0:
        raise usage.UsageStateError("the disputed late-usage record is missing")
    snapshot = {
        "schema": "model-usage-dispute-review-v1",
        "source": await allocation._snapshot(session, receipt, job),
        "resolution": usage.resolution_metadata(resolution),
        "observations": observation,
        "previous": {
            "id": previous.id,
            "revision": previous.revision,
            "result_hash": previous.result_hash,
        }
        if previous
        else None,
        "tasks": [
            {"id": row.id, "state": row.state, "balance": repair._balance(row)} for row in chain
        ],
        "allowances": [{"id": row.id, "balance": repair._balance(row)} for row in shared],
        "grants_execution": False,
    }
    return snapshot, chain, job, receipt, shared, resolution, previous


async def inspect(session: AsyncSession, call_id: str, principal: Principal) -> dict[str, Any]:
    usage._operator(principal)
    try:
        with session.no_autoflush:
            repair._clean(session)
            snapshot, _, _, _, _, _, _ = await _state(session, call_id)
            result = {**snapshot, "snapshot": usage._hash(snapshot)}
        await session.rollback()
        return result
    except Exception:
        await session.rollback()
        raise


async def review(
    session: AsyncSession,
    call_id: str,
    principal: Principal,
    command: DisputeCommand,
) -> ModelUsageDisputeDecision:
    usage._operator(principal)
    try:
        with session.no_autoflush:
            repair._clean(session)
            chain, _, receipt = await usage._locked(session, call_id)
            existing = await session.scalar(
                select(ModelUsageDisputeDecision).where(
                    ModelUsageDisputeDecision.call_id == call_id,
                    ModelUsageDisputeDecision.client_operation_id == command.client_operation_id,
                )
            )
            if existing is not None:
                _validate(existing)
                if (
                    existing.actor_user_id != principal.user_id
                    or existing.request_hash != usage._hash(command.model_dump())
                    or existing.before_hash != command.expected_snapshot
                ):
                    raise usage.UsageStateError(
                        "dispute operation differs from its recorded decision"
                    )
                shared = await allowances.lock_original(session, receipt)
                await repair.assert_balances(session, chain, shared, receipt)
                await session.commit()
                return existing
            snapshot, chain, job, receipt, shared, resolution, previous = await _state(
                session, call_id
            )
            if receipt.state != "usage_disputed" or receipt.allowance_status != "disputed":
                raise usage.UsageStateError("there is no current disputed usage to close")
            if usage._hash(snapshot) != command.expected_snapshot:
                raise usage.UsageStateError(
                    "usage changed since dispute inspection; inspect it again"
                )
            now = await tasks.database_time(session)
            if job.state in ("running", "closing") and (
                job.lease_expires_at is None or job.lease_expires_at > now
            ):
                raise usage.UsageStateError("a worker still holds this model attempt")
            await repair.assert_balances(session, chain, shared, receipt)
            if receipt.accounted_tokens is None or receipt.accounted_cost_usd_nanos is None:
                raise usage.UsageStateError("disputed accounting amounts require investigation")
            if command.outcome == "reported_usage":
                assert command.input_tokens is not None and command.output_tokens is not None
                tokens = command.input_tokens + command.output_tokens
                cost = (
                    command.input_tokens * receipt.input_rate_usd_nanos
                    + command.output_tokens * receipt.output_rate_usd_nanos
                )
            else:
                tokens, cost = receipt.reserved_tokens, receipt.reserved_cost_usd_nanos
            tokens, cost = (
                max(tokens, receipt.accounted_tokens),
                max(cost, receipt.accounted_cost_usd_nanos),
            )
            extra_tokens = tokens - receipt.accounted_tokens
            extra_cost = cost - receipt.accounted_cost_usd_nanos
            accounting: list[DurableTask | ModelAllowance] = [*chain, *shared]
            for row in accounting:
                row.tokens_used += extra_tokens
                row.cost_accounted_usd_nanos += extra_cost
            receipt.accounted_tokens, receipt.accounted_cost_usd_nanos = tokens, cost
            receipt.state, receipt.allowance_status = "reconciled", "bound"
            receipt.error_code = "usage_dispute_reviewed"
            receipt.result_text = receipt.result_hash = None
            if command.outcome == "reported_usage":
                receipt.actual_input_tokens, receipt.actual_output_tokens = (
                    command.input_tokens,
                    command.output_tokens,
                )
                receipt.usage_source = "operator_attestation"
            else:
                # Earlier counts remain in the original decision/observations.
                # A conservative closure does not establish actual usage.
                receipt.actual_input_tokens = receipt.actual_output_tokens = None
                receipt.usage_source = "operator_attestation"
            if job.state in ("queued", "running", "closing", "paused"):
                job.state, job.error = "failed", "usage dispute reviewed; no answer released"
                job.lease_token += 1
                job.lease_expires_at = None
            exceeded = (
                command.input_tokens is not None
                and command.output_tokens is not None
                and (
                    command.input_tokens > receipt.counted_input_tokens
                    or command.output_tokens > receipt.max_output_tokens
                )
            )
            await session.flush()
            if exceeded:
                await tasks.expire_tree(
                    session, chain[0], "Reviewed model usage exceeded its reservation"
                )
            record = ModelUsageDisputeDecision(
                call_id=call_id,
                resolution_id=resolution.id,
                revision=previous.revision + 1 if previous else 1,
                client_operation_id=command.client_operation_id,
                actor_user_id=principal.user_id,
                request_hash=usage._hash(command.model_dump()),
                outcome=command.outcome,
                reported_input_tokens=command.input_tokens,
                reported_output_tokens=command.output_tokens,
                tokens_covered=tokens,
                cost_covered_usd_nanos=cost,
                evidence_reference=command.evidence_reference,
                evidence_sha256=command.evidence_sha256,
                before_snapshot=json.dumps(snapshot, sort_keys=True, default=str),
                before_hash=command.expected_snapshot,
                result_snapshot="",
                result_hash="",
            )
            result = _core(record)
            record.result_snapshot, record.result_hash = (
                json.dumps(result, sort_keys=True),
                usage._hash(result),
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
    after_revision: int = 0,
    limit: int = 25,
) -> list[dict[str, Any]]:
    usage._operator(principal)
    if after_revision < 0 or not 1 <= limit <= 100:
        raise ValueError("invalid dispute history cursor or limit")
    if await session.scalar(select(ModelCall.id).where(ModelCall.id == call_id)) is None:
        raise usage.UsageAccessError("usage record not accessible")
    records = (
        await session.execute(
            select(ModelUsageDisputeDecision)
            .where(
                ModelUsageDisputeDecision.call_id == call_id,
                ModelUsageDisputeDecision.revision > after_revision,
            )
            .order_by(ModelUsageDisputeDecision.revision)
            .limit(limit)
        )
    ).scalars()
    return [metadata(record) for record in records]
