"""Owner-controlled aggregate model limits, separate from task/payment authority."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.core.auth import Principal
from app.core.config import get_settings
from app.models.durable import (
    ModelAllowance,
    ModelBudgetPolicy,
    ModelBudgetPolicyVersion,
    ModelCallBudgetPolicy,
)
from app.models.identity import User
from app.services import allowance_estimate
from app.services.authority import (
    PERM_MANAGE_BUDGET,
    active_org_membership,
    format_org_principal,
)
from app.services.durable_step import hash_payload
from app.services.task_service import database_time


class BudgetPolicyAccessError(RuntimeError):
    """No authority for this owner scope; do not enumerate another owner's limits."""


class BudgetPolicyConflict(RuntimeError):
    """The expected revision, operation identity or saved evidence is inconsistent."""


class BudgetCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_operation_id: str = Field(min_length=1, max_length=128)
    expected_revision: int = Field(ge=0, strict=True)
    max_tokens: int = Field(ge=0, le=1000000000000, strict=True)
    max_cost_usd_nanos: int = Field(ge=0, le=1000000000000, strict=True)
    max_model_calls: int | None = Field(default=None, ge=0, le=1000000, strict=True)

    @field_validator("client_operation_id")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("a stable operation identity is required")
        return value.strip()


@dataclass(frozen=True)
class EffectiveLimit:
    max_tokens: int
    max_cost_usd_nanos: int
    version_id: str | None = None
    revision: int | None = None
    policy_hash: str | None = None
    max_model_calls: int | None = None


async def lock_scopes(
    session: AsyncSession, keys: list[str], *, shared: bool,
    resource: str = "model",
) -> None:
    """Serialize absent-policy creation with admission; no locks cross a provider call."""
    function = "pg_advisory_xact_lock_shared" if shared else "pg_advisory_xact_lock"
    if resource not in ("model", "message"):
        raise ValueError("unsupported budget resource")
    for key in sorted(set(keys) - {"platform"}):
        identity = int.from_bytes(
            hashlib.sha256(
                (f"recourse.{resource}-budget:" + key).encode(),
            ).digest()[:8],
            "big",
            signed=True,
        )
        await session.execute(text(f"SELECT {function}(:key)"), {"key": identity})  # noqa: S608


def platform_limit(key: str) -> EffectiveLimit:
    settings = get_settings()
    if key.startswith("user:"):
        return EffectiveLimit(
            settings.model_user_daily_max_tokens,
            settings.model_user_daily_max_cost_usd_nanos,
            max_model_calls=settings.model_user_daily_max_calls,
        )
    if key.startswith("organisation:"):
        return EffectiveLimit(
            settings.model_organisation_daily_max_tokens,
            settings.model_organisation_daily_max_cost_usd_nanos,
            max_model_calls=settings.model_organisation_daily_max_calls,
        )
    raise BudgetPolicyConflict("unsupported owner budget scope")


def payload(record: ModelBudgetPolicyVersion) -> dict[str, Any]:
    result = {
        "schema": "owner-model-budget-v1",
        "scope_key": record.scope_key,
        "revision": record.revision,
        "actor_user_id": record.actor_user_id,
        "client_operation_id": record.client_operation_id,
        "max_tokens": record.max_tokens,
        "max_cost_usd_nanos": record.max_cost_usd_nanos,
        "daily_timezone": "UTC",
        "grants_execution": False,
    }
    if record.max_model_calls is not None:
        result.update(schema="owner-model-budget-v2", max_model_calls=record.max_model_calls)
    return result


def validate(record: ModelBudgetPolicyVersion) -> None:
    try:
        policy, authority = (
            json.loads(record.policy_snapshot),
            json.loads(record.authority_snapshot),
        )
    except ValueError as exc:
        raise BudgetPolicyConflict("owner budget evidence requires investigation") from exc
    if (
        policy != payload(record)
        or hash_payload(policy) != record.policy_hash
        or not isinstance(authority, dict)
        or hash_payload(authority) != record.authority_hash
        or authority.get("scope_key") != record.scope_key
        or authority.get("actor_user_id") != record.actor_user_id
        or authority.get("decision") != "allow"
        or authority.get("grants_execution") is not False
        or record.revision < 1
        or min(record.max_tokens, record.max_cost_usd_nanos) < 0
        or (record.max_model_calls is not None and record.max_model_calls < 0)
    ):
        raise BudgetPolicyConflict("owner budget evidence requires investigation")
    if record.scope_key.startswith("user:"):
        if (
            record.scope_key != "user:" + record.actor_user_id
            or authority.get("permission") != "self_budget"
        ):
            raise BudgetPolicyConflict("user budget authority does not match its owner")
    elif (
        not record.scope_key.startswith("organisation:")
        or authority.get("permission") != PERM_MANAGE_BUDGET
        or not isinstance(authority.get("membership_id"), str)
    ):
        raise BudgetPolicyConflict("organisation budget authority is missing")


async def current(session: AsyncSession, key: str) -> ModelBudgetPolicyVersion | None:
    policy = await session.get(ModelBudgetPolicy, key, populate_existing=True)
    if policy is None:
        return None
    version = await session.scalar(
        select(ModelBudgetPolicyVersion)
        .where(
            ModelBudgetPolicyVersion.scope_key == key,
            ModelBudgetPolicyVersion.revision == policy.revision,
        )
        .execution_options(populate_existing=True)
    )
    if version is None:
        raise BudgetPolicyConflict("owner budget revision is missing")
    validate(version)
    return version


async def effective_limits(
    session: AsyncSession,
    rows: list[ModelAllowance],
) -> dict[str, EffectiveLimit]:
    """Admission already holds shared scope locks, then frozen platform quota rows."""
    limits = {}
    for row in rows:
        if row.scope_key == "platform":
            continue
        record = await current(session, row.scope_key)
        if record is not None:
            limits[row.scope_key] = EffectiveLimit(
                min(row.max_tokens, record.max_tokens),
                min(row.max_cost_usd_nanos, record.max_cost_usd_nanos),
                record.id,
                record.revision,
                record.policy_hash,
                min(row.max_model_calls, record.max_model_calls)
                if row.max_model_calls is not None and record.max_model_calls is not None
                else None,
            )
    return limits


async def bind_call(
    session: AsyncSession,
    call_id: str,
    limits: dict[str, EffectiveLimit],
) -> None:
    for key, limit in sorted(limits.items()):
        assert limit.version_id is not None
        snapshot = {
            "schema": "owner-budget-admission-v1",
            "call_id": call_id,
            "scope_key": key,
            "policy_version_id": limit.version_id,
            "revision": limit.revision,
            "policy_hash": limit.policy_hash,
            "max_tokens": limit.max_tokens,
            "max_cost_usd_nanos": limit.max_cost_usd_nanos,
            "grants_execution": False,
        }
        if limit.max_model_calls is not None:
            snapshot.update(
                schema="owner-budget-admission-v2", max_model_calls=limit.max_model_calls
            )
        session.add(
            ModelCallBudgetPolicy(
                call_id=call_id,
                scope_key=key,
                policy_version_id=limit.version_id,
                max_tokens=limit.max_tokens,
                max_cost_usd_nanos=limit.max_cost_usd_nanos,
                max_model_calls=limit.max_model_calls,
                snapshot=json.dumps(snapshot, sort_keys=True),
                snapshot_hash=hash_payload(snapshot),
            )
        )


async def owner_authority(
    session: AsyncSession,
    principal: Principal,
    organisation_id: str | None,
) -> tuple[str, dict[str, Any]]:
    user = await session.scalar(
        select(User).where(User.id == principal.user_id).with_for_update(read=True)
    )
    if user is None:
        raise BudgetPolicyAccessError("owner budget not accessible")
    if organisation_id is None:
        key = "user:" + principal.user_id
        return key, {
            "schema": "owner-budget-authority-v1",
            "scope_key": key,
            "actor_user_id": principal.user_id,
            "permission": "self_budget",
            "decision": "allow",
            "grants_execution": False,
        }
    matched = await active_org_membership(
        session,
        principal.user_id,
        organisation_id,
        required_permissions=(PERM_MANAGE_BUDGET,),
        lock=True,
    )
    if matched is None:
        raise BudgetPolicyAccessError("owner budget not accessible")
    _organisation, membership = matched
    key = format_org_principal(organisation_id)
    return key, {
        "schema": "owner-budget-authority-v1",
        "scope_key": key,
        "actor_user_id": principal.user_id,
        "membership_id": membership.id,
        "permissions_hash": hash_payload(membership.permissions),
        "permission": PERM_MANAGE_BUDGET,
        "decision": "allow",
        "grants_execution": False,
    }


def metadata(record: ModelBudgetPolicyVersion) -> dict[str, Any]:
    return {
        **payload(record),
        "id": record.id,
        "created_at": record.created_at,
        "policy_hash": record.policy_hash,
        "authority_hash": record.authority_hash,
    }


def _clean(session: AsyncSession) -> None:
    if session.new or session.deleted or any(session.is_modified(row) for row in session.dirty):
        raise BudgetPolicyConflict("budget operation cannot include unrelated application edits")


async def _today(
    session: AsyncSession, key: str, guard: EffectiveLimit,
    record: ModelBudgetPolicyVersion | None, row: ModelAllowance | None, now: datetime,
) -> dict[str, Any]:
    """Today's limits, use and what is left for one owner scope."""
    tokens = min(
        guard.max_tokens,
        row.max_tokens if row else guard.max_tokens,
        record.max_tokens if record else guard.max_tokens,
    )
    cost = min(
        guard.max_cost_usd_nanos,
        row.max_cost_usd_nanos if row else guard.max_cost_usd_nanos,
        record.max_cost_usd_nanos if record else guard.max_cost_usd_nanos,
    )
    assert guard.max_model_calls is not None
    calls = min(
        guard.max_model_calls,
        row.max_model_calls
        if row and row.max_model_calls is not None
        else guard.max_model_calls,
        record.max_model_calls
        if record and record.max_model_calls is not None
        else guard.max_model_calls,
    )
    from app.services.model_call_limits import daily_counts

    admitted = (await daily_counts(session, [row.id])).get(row.id, 0) if row else 0
    used, reserved = (row.tokens_used, row.tokens_reserved) if row else (0, 0)
    accounted, held = (
        (row.cost_accounted_usd_nanos, row.cost_reserved_usd_nanos) if row else (0, 0)
    )
    return {
        "period_start": now.date().isoformat(),
        "resets_at": datetime.combine(
            now.date() + timedelta(days=1), time.min, tzinfo=UTC
        ).isoformat(),
        "max_tokens": tokens,
        "max_cost_usd_nanos": cost,
        "max_model_calls": calls,
        "model_calls_admitted": admitted,
        "model_calls_available": max(0, calls - admitted),
        "tokens_used": used,
        "tokens_reserved": reserved,
        "cost_accounted_usd_nanos": accounted,
        "cost_reserved_usd_nanos": held,
        "tokens_available": max(0, tokens - used - reserved),
        "cost_available_usd_nanos": max(0, cost - accounted - held),
    }


async def remaining_today(session: AsyncSession, user_id: str) -> dict[str, Any]:
    """A person's own allowance left today, read without locks.

    For estimates only (manual test D7: whether to read key facts on upload).
    Admission still decides every model call under its own locks."""
    key = "user:" + user_id
    now = (await database_time(session)).astimezone(UTC)
    row = await session.scalar(
        select(ModelAllowance).where(
            ModelAllowance.scope_key == key,
            ModelAllowance.period_start == now.date(),
        )
    )
    return await _today(session, key, platform_limit(key), await current(session, key), row, now)


async def inspect(
    session: AsyncSession,
    principal: Principal,
    *,
    organisation_id: str | None = None,
) -> dict[str, Any]:
    try:
        with session.no_autoflush:
            _clean(session)
            key, _ = await owner_authority(session, principal, organisation_id)
            await lock_scopes(session, [key], shared=True)
            record = await current(session, key)
            guard = platform_limit(key)
            now = (await database_time(session)).astimezone(UTC)
            row = await session.scalar(
                select(ModelAllowance)
                .where(
                    ModelAllowance.scope_key == key,
                    ModelAllowance.period_start == now.date(),
                )
                .with_for_update(read=True)
                .execution_options(populate_existing=True)
            )
            today = await _today(session, key, guard, record, row, now)
            # About how many chat replies are left (manual test A5): today's
            # remaining allowance over the most one reply may reserve, floored.
            today["replies_available"] = allowance_estimate.replies_left(today)
            result = {
                "scope_key": key,
                "revision": record.revision if record else 0,
                "policy": metadata(record) if record else None,
                "platform_ceiling": {
                    "max_tokens": guard.max_tokens,
                    "max_cost_usd_nanos": guard.max_cost_usd_nanos,
                    "max_model_calls": guard.max_model_calls,
                },
                "today": today,
                "cost_basis": "approved upper rates; not an invoice",
                "model_call_basis": "admission attempts, including uncertain/no-execution calls",
                "reply_basis": "remaining allowance over the most one chat reply may reserve",
                "grants_execution": False,
            }
        await session.rollback()
        return result
    except Exception:
        await session.rollback()
        raise


async def save(
    session: AsyncSession,
    principal: Principal,
    command: BudgetCommand,
    *,
    organisation_id: str | None = None,
) -> ModelBudgetPolicyVersion:
    try:
        with session.no_autoflush:
            if (
                session.new
                or session.deleted
                or any(session.is_modified(row) for row in session.dirty)
            ):
                raise BudgetPolicyConflict(
                    "budget change cannot commit unrelated application edits"
                )
            key, authority = await owner_authority(session, principal, organisation_id)
            await lock_scopes(session, [key], shared=False)
            authority["checked_at"] = (await database_time(session)).isoformat()
            previous = await session.scalar(
                select(ModelBudgetPolicyVersion).where(
                    ModelBudgetPolicyVersion.scope_key == key,
                    ModelBudgetPolicyVersion.client_operation_id == command.client_operation_id,
                )
            )
            request_hash = hash_payload(command.model_dump(exclude_none=True))
            if previous is not None:
                validate(previous)
                if (
                    previous.request_hash != request_hash
                    or previous.actor_user_id != principal.user_id
                ):
                    raise BudgetPolicyConflict(
                        "budget operation differs from its recorded instruction"
                    )
                await session.commit()
                return previous
            existing = await current(session, key)
            revision = existing.revision if existing else 0
            if revision != command.expected_revision:
                raise BudgetPolicyConflict("budget revision changed; inspect it again")
            guard = platform_limit(key)
            if (
                command.max_tokens > guard.max_tokens
                or command.max_cost_usd_nanos > guard.max_cost_usd_nanos
                or (
                    command.max_model_calls is not None
                    and guard.max_model_calls is not None
                    and command.max_model_calls > guard.max_model_calls
                )
            ):
                raise BudgetPolicyConflict("owner limits cannot exceed the platform ceiling")
            policy = await session.get(ModelBudgetPolicy, key)
            if policy is None:
                session.add(
                    ModelBudgetPolicy(
                        scope_key=key,
                        revision=1,
                        owner_user_id=principal.user_id if organisation_id is None else None,
                        owner_org_id=organisation_id,
                    )
                )
                await session.flush()
            else:
                changed = await session.scalar(
                    text(
                        "UPDATE model_budget_policies SET revision=revision+1, "
                        "updated_at=clock_timestamp() "
                        "WHERE scope_key=:key AND revision=:revision RETURNING revision",
                    ),
                    {"key": key, "revision": revision},
                )
                if changed != revision + 1:
                    raise BudgetPolicyConflict("budget revision changed; inspect it again")
                set_committed_value(policy, "revision", changed)
            record = ModelBudgetPolicyVersion(
                scope_key=key,
                revision=revision + 1,
                actor_user_id=principal.user_id,
                client_operation_id=command.client_operation_id,
                request_hash=request_hash,
                max_tokens=command.max_tokens,
                max_cost_usd_nanos=command.max_cost_usd_nanos,
                max_model_calls=command.max_model_calls,
                authority_snapshot=json.dumps(authority, sort_keys=True),
                authority_hash=hash_payload(authority),
                policy_snapshot="",
                policy_hash="",
            )
            data = payload(record)
            record.policy_snapshot, record.policy_hash = (
                json.dumps(data, sort_keys=True),
                hash_payload(data),
            )
            session.add(record)
            await session.commit()
            return record
    except Exception:
        await session.rollback()
        raise


async def history(
    session: AsyncSession,
    principal: Principal,
    *,
    organisation_id: str | None = None,
    after_revision: int = 0,
    limit: int = 25,
) -> list[dict[str, Any]]:
    if after_revision < 0 or not 1 <= limit <= 100:
        raise ValueError("invalid budget version cursor or limit")
    try:
        with session.no_autoflush:
            _clean(session)
            key, _ = await owner_authority(session, principal, organisation_id)
            records = (
                await session.execute(
                    select(ModelBudgetPolicyVersion)
                    .where(
                        ModelBudgetPolicyVersion.scope_key == key,
                        ModelBudgetPolicyVersion.revision > after_revision,
                    )
                    .order_by(ModelBudgetPolicyVersion.revision)
                    .limit(limit)
                )
            ).scalars()
            result = []
            for record in records:
                validate(record)
                result.append(metadata(record))
        await session.rollback()
        return result
    except Exception:
        await session.rollback()
        raise
