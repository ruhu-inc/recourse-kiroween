"""Atomic sender-owned message quotas; no disclosure, execution or payment grant."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.core.auth import Principal
from app.core.budget import ResourceBudgetUnavailable
from app.core.config import get_settings
from app.models.identity import AgentIdentity, Organisation
from app.models.message_budget import (
    MessageAdmission,
    MessageAdmissionScope,
    MessageAllowance,
    MessageBudgetEpoch,
    MessageBudgetLegacyMessage,
    MessageBudgetPolicy,
    MessageBudgetVersion,
    MessageSenderGuard,
)
from app.models.network import AgentMessage
from app.services import budget_policy, task_service
from app.services.authority import PERM_MANAGE_BUDGET
from app.services.durable_step import hash_payload
from app.services.task_budget_wait import Observation, observe

EPOCH = "sender-v1"


class MessagePolicyConflict(RuntimeError):
    """Changed policy input, revision or evidence; inspect rather than overwrite."""


@dataclass(frozen=True)
class Context:
    sender_id: str
    owner_key: str
    user_id: str | None
    organisation_id: str | None
    capability_version: str
    revision: int
    period: date
    started_at: datetime
    scopes: tuple[tuple[str, int], ...]
    personal_task_id: str | None
    tasks: tuple[Observation, ...] = ()


class MessageBudgetUnavailable(ResourceBudgetUnavailable, task_service.TaskStateError):
    def __init__(self, reason: str, context: Context, *, kind: str = "blocked"):
        super().__init__(reason)
        self.context = context
        self.kind = kind


class MessageBudgetCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_operation_id: str = Field(min_length=1, max_length=128)
    expected_revision: int = Field(ge=0, strict=True)
    max_messages: int = Field(ge=0, le=1000000, strict=True)

    @field_validator("client_operation_id")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("a stable operation identity is required")
        return value.strip()


def ceiling(key: str) -> int:
    settings = get_settings()
    if key == "platform":
        return settings.message_platform_daily_max_messages
    if key.startswith("user:"):
        return settings.message_user_daily_max_messages
    if key.startswith("organisation:"):
        return settings.message_organisation_daily_max_messages
    raise MessagePolicyConflict("unsupported sender budget scope")


def version_payload(row: MessageBudgetVersion) -> dict[str, Any]:
    return {
        "schema": "sender-message-policy-v1",
        "scope_key": row.scope_key,
        "revision": row.revision,
        "actor_user_id": row.actor_user_id,
        "client_operation_id": row.client_operation_id,
        "max_messages": row.max_messages,
        "daily_timezone": "UTC",
        "grants_execution": False,
    }


def validate_version(row: MessageBudgetVersion) -> None:
    try:
        snapshot = json.loads(row.snapshot)
        authority = snapshot["authority"]
        own_user = row.scope_key == "user:" + row.actor_user_id
        if (
            hash_payload(snapshot) != row.snapshot_hash
            or snapshot.get("policy") != version_payload(row)
            or authority.get("scope_key") != row.scope_key
            or authority.get("actor_user_id") != row.actor_user_id
            or authority.get("decision") != "allow"
            or authority.get("grants_execution") is not False
            or authority.get("resource") != "messages"
            or row.revision < 1
            or not 0 <= row.max_messages <= 1000000
            or (own_user and authority.get("permission") != "self_budget")
            or (
                not own_user
                and (
                    not row.scope_key.startswith("organisation:")
                    or authority.get("permission") != PERM_MANAGE_BUDGET
                    or not isinstance(authority.get("membership_id"), str)
                )
            )
        ):
            raise ValueError("message policy evidence changed")
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise MessagePolicyConflict("message budget evidence requires investigation") from exc


async def current(session: AsyncSession, key: str) -> MessageBudgetVersion | None:
    row = await session.get(MessageBudgetPolicy, key, populate_existing=True)
    if row is None:
        return None
    version = await session.scalar(
        select(MessageBudgetVersion)
        .where(
            MessageBudgetVersion.scope_key == key,
            MessageBudgetVersion.revision == row.revision,
        )
        .execution_options(populate_existing=True)
    )
    if version is None:
        raise MessagePolicyConflict("message budget revision is missing")
    validate_version(version)
    return version


def metadata(row: MessageBudgetVersion) -> dict[str, Any]:
    return {
        **version_payload(row),
        "id": row.id,
        "snapshot_hash": row.snapshot_hash,
        "created_at": row.created_at,
    }


def clean(session: AsyncSession) -> None:
    if session.new or session.deleted or any(session.is_modified(row) for row in session.dirty):
        raise MessagePolicyConflict("budget operation cannot commit unrelated application edits")


async def save(
    session: AsyncSession,
    principal: Principal,
    command: MessageBudgetCommand,
    *,
    organisation_id: str | None = None,
) -> dict[str, Any]:
    try:
        with session.no_autoflush:
            clean(session)
            key, authority = await budget_policy.owner_authority(
                session, principal, organisation_id
            )
            await budget_policy.lock_scopes(session, [key], shared=False, resource="message")
            request_hash = hash_payload(command.model_dump())
            previous = await session.scalar(
                select(MessageBudgetVersion).where(
                    MessageBudgetVersion.scope_key == key,
                    MessageBudgetVersion.client_operation_id == command.client_operation_id,
                )
            )
            if previous is not None:
                validate_version(previous)
                if (
                    previous.request_hash != request_hash
                    or previous.actor_user_id != principal.user_id
                ):
                    raise MessagePolicyConflict("operation differs from the saved message limit")
                result = metadata(previous)
                await session.commit()
                return result
            previous = await current(session, key)
            revision = previous.revision if previous else 0
            if revision != command.expected_revision:
                raise MessagePolicyConflict("message budget revision changed; inspect again")
            if command.max_messages > ceiling(key):
                raise MessagePolicyConflict("message limit cannot exceed the platform ceiling")
            policy = await session.get(MessageBudgetPolicy, key)
            if policy is None:
                session.add(
                    MessageBudgetPolicy(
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
                        "UPDATE message_budget_policies SET revision=revision+1, "
                        "updated_at=clock_timestamp() "
                        "WHERE scope_key=:key AND revision=:revision RETURNING revision",
                    ),
                    {"key": key, "revision": revision},
                )
                if changed != revision + 1:
                    raise MessagePolicyConflict("message budget revision changed; inspect again")
                set_committed_value(policy, "revision", changed)
            authority.update(
                resource="messages",
                checked_at=(await task_service.database_time(session)).isoformat(),
            )
            version = MessageBudgetVersion(
                scope_key=key,
                revision=revision + 1,
                actor_user_id=principal.user_id,
                client_operation_id=command.client_operation_id,
                max_messages=command.max_messages,
                request_hash=request_hash,
                snapshot="",
                snapshot_hash="",
            )
            snapshot = {"policy": version_payload(version), "authority": authority}
            version.snapshot, version.snapshot_hash = (
                json.dumps(snapshot, sort_keys=True),
                hash_payload(snapshot),
            )
            session.add(version)
            await session.flush()
            result = metadata(version)
            await session.commit()
            return result
    except BaseException:
        await session.rollback()
        raise


async def counts(session: AsyncSession, ids: list[str]) -> dict[str, int]:
    rows = (
        await session.execute(
            select(MessageAdmissionScope.allowance_id, func.count())
            .where(
                MessageAdmissionScope.allowance_id.in_(ids),
            )
            .group_by(MessageAdmissionScope.allowance_id)
        )
    ).all()
    return {key: int(value) for key, value in rows}


async def inspect(
    session: AsyncSession,
    principal: Principal,
    *,
    organisation_id: str | None = None,
) -> dict[str, Any]:
    try:
        with session.no_autoflush:
            clean(session)
            key, _ = await budget_policy.owner_authority(session, principal, organisation_id)
            await budget_policy.lock_scopes(session, [key], shared=True, resource="message")
            policy = await current(session, key)
            now = (await task_service.database_time(session)).astimezone(UTC)
            row = await session.scalar(
                select(MessageAllowance)
                .where(
                    MessageAllowance.scope_key == key,
                    MessageAllowance.period_start == now.date(),
                )
                .with_for_update(read=True)
                .execution_options(populate_existing=True)
            )
            maximum = min(
                ceiling(key),
                row.max_messages if row else ceiling(key),
                policy.max_messages if policy else ceiling(key),
            )
            used = (await counts(session, [row.id])).get(row.id, 0) if row else 0
            epoch = await session.get(MessageBudgetEpoch, EPOCH)
            incomplete = bool(await unallocated_gap(session, key)) if epoch else False
            result: dict[str, Any] = {
                "scope_key": key,
                "revision": policy.revision if policy else 0,
                "policy": metadata(policy) if policy else None,
                "platform_ceiling": ceiling(key),
                "today": {
                    "period_start": now.date().isoformat(),
                    "max_messages": maximum,
                    "messages_admitted": used,
                    "messages_available": max(0, maximum - used),
                },
                "enforcement_started_at": epoch.started_at if epoch else None,
                "accounting_state": "incomplete"
                if incomplete
                else "current"
                if epoch
                else "not_started",
                "coverage": "recorded sender admissions; pre-enforcement ownership is not inferred",
                "grants_execution": False,
            }
            if incomplete:
                result["today"]["messages_available"] = None
        await session.rollback()
        return result
    except BaseException:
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
    try:
        with session.no_autoflush:
            clean(session)
            if after_revision < 0 or not 1 <= limit <= 100:
                raise ValueError("invalid message-budget cursor")
            key, _ = await budget_policy.owner_authority(session, principal, organisation_id)
            rows = (
                await session.execute(
                    select(MessageBudgetVersion)
                    .where(
                        MessageBudgetVersion.scope_key == key,
                        MessageBudgetVersion.revision > after_revision,
                    )
                    .order_by(MessageBudgetVersion.revision)
                    .limit(limit)
                )
            ).scalars()
            result = []
            for row in rows:
                validate_version(row)
                result.append(metadata(row))
        await session.rollback()
        return result
    except BaseException:
        await session.rollback()
        raise


async def guard(
    session: AsyncSession, context: Context, *, deadline: datetime | None = None
) -> datetime:
    start = datetime.combine(context.period, time.min, tzinfo=UTC)
    checked: datetime | None = await session.scalar(
        text(
            "WITH instant AS MATERIALIZED (SELECT clock_timestamp() AS checked_at) "
            "UPDATE message_sender_guards AS fence SET checked_at=instant.checked_at "
            "FROM agent_identities AS agent, instant "
            "WHERE fence.agent_id=agent.id AND "
            "agent.id=:id AND agent.status='active' AND agent.revision=:revision "
            "AND agent.capability_version=:version "
            "AND agent.owner_user_id IS NOT DISTINCT FROM CAST(:user AS varchar) "
            "AND agent.owner_org_id IS NOT DISTINCT FROM CAST(:org AS varchar) "
            "AND instant.checked_at>=:start AND instant.checked_at<:end "
            "AND (CAST(:deadline AS timestamptz) IS NULL OR :deadline>instant.checked_at) "
            "RETURNING instant.checked_at",
        ),
        {
            "id": context.sender_id,
            "revision": context.revision,
            "version": context.capability_version,
            "user": context.user_id,
            "org": context.organisation_id,
            "start": start,
            "end": start + timedelta(days=1),
            "deadline": deadline,
        },
    )
    if checked is None:
        raise MessageBudgetUnavailable(
            "message sender, deadline or UTC admission day changed", context
        )
    return checked


async def begin(session: AsyncSession, sender_id: str, personal_task_id: str | None) -> Context:
    chain = (await task_service.task_chain(session, personal_task_id, lock=True)
             if personal_task_id else [])
    sender = await session.scalar(
        select(AgentIdentity)
        .where(AgentIdentity.id == sender_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    if (
        sender is None
        or sender.status != "active"
        or bool(sender.owner_user_id) == bool(sender.owner_org_id)
    ):
        raise task_service.TaskPermissionError("message sender has no active accountable owner")
    if sender.owner_org_id:
        organisation = await session.scalar(
            select(Organisation)
            .where(Organisation.id == sender.owner_org_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if organisation is None or organisation.status != "active":
            raise task_service.TaskPermissionError("message sender organisation is inactive")
    key = (
        "user:" + sender.owner_user_id
        if sender.owner_user_id
        else "organisation:" + str(sender.owner_org_id)
    )
    now = (await task_service.database_time(session)).astimezone(UTC)
    context = Context(
        sender.id,
        key,
        sender.owner_user_id,
        sender.owner_org_id,
        sender.capability_version,
        sender.revision,
        now.date(),
        now,
        (("platform", ceiling("platform")), (key, ceiling(key))),
        personal_task_id,
        tuple(observe(task) for task in chain),
    )
    await session.execute(
        insert(MessageSenderGuard)
        .values(agent_id=sender.id, checked_at=now)
        .on_conflict_do_nothing(index_elements=["agent_id"])
    )
    await guard(session, context)
    return context


async def epoch(session: AsyncSession, started_at: datetime) -> datetime:
    inserted = await session.scalar(
        insert(MessageBudgetEpoch)
        .values(id=EPOCH, started_at=started_at)
        .on_conflict_do_nothing(index_elements=["id"])
        .returning(MessageBudgetEpoch.id)
    )
    if inserted is not None:
        await session.execute(
            insert(MessageBudgetLegacyMessage).from_select(
                ["message_id"], select(AgentMessage.id).where(AgentMessage.message_type != "cancel")
            )
        )
    row = await session.get(MessageBudgetEpoch, EPOCH, populate_existing=True)
    assert row is not None
    return row.started_at


async def lock_rows(session: AsyncSession, context: Context) -> list[MessageAllowance]:
    await budget_policy.lock_scopes(session, [context.owner_key], shared=True, resource="message")
    rows = []
    for key, maximum in sorted(context.scopes):
        await session.execute(
            insert(MessageAllowance)
            .values(scope_key=key, period_start=context.period, max_messages=maximum)
            .on_conflict_do_nothing(index_elements=["scope_key", "period_start"])
        )
        row = await session.scalar(
            select(MessageAllowance)
            .where(
                MessageAllowance.scope_key == key,
                MessageAllowance.period_start == context.period,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        assert row is not None
        row.max_messages = min(row.max_messages, maximum)
        rows.append(row)
    return rows


@dataclass(frozen=True)
class Allocation:
    checked_at: datetime
    scopes: list[tuple[MessageAllowance, int, MessageBudgetVersion | None]]
    context: Context


async def allocate(session: AsyncSession, context: Context) -> Allocation:
    await epoch(session, context.started_at)
    rows = await lock_rows(session, context)
    gap = await unallocated_gap(session, context.owner_key)
    if gap:
        raise MessageBudgetUnavailable(
            "earlier unallocated message delivery requires investigation", context
        )
    used = await counts(session, [row.id for row in rows])
    unbound = await unadmitted_today(session, context.period)
    for row in rows:
        if row.scope_key == "platform":
            used[row.id] = used.get(row.id, 0) + unbound
    scopes = []
    try:
        for row in rows:
            version = await current(session, row.scope_key) if row.scope_key != "platform" else None
            maximum = min(row.max_messages, version.max_messages if version else row.max_messages)
            if used.get(row.id, 0) >= maximum:
                reset = datetime.combine(context.period + timedelta(days=1), time.min, tzinfo=UTC)
                raise MessageBudgetUnavailable(
                    "Daily sender message allowance reached; "
                    f"retry after {reset:%Y-%m-%d %H:%M} UTC",
                    context,
                    kind="capacity",
                )
            scopes.append((row, maximum, version))
    except MessagePolicyConflict as exc:
        raise MessageBudgetUnavailable(str(exc), context) from exc
    deadline = None
    if context.personal_task_id:
        chain = await task_service.validate_task(
            session, context.personal_task_id, lock=True, permissions=True
        )
        deadlines = [row.expires_at for row in chain if row.expires_at is not None]
        deadline = min(deadlines) if deadlines else None
    checked = await guard(session, context, deadline=deadline)
    return Allocation(checked, scopes, context)


async def record(
    session: AsyncSession, message: AgentMessage, allocation: Allocation | None
) -> None:
    if allocation is None and (
        message.message_type != "cancel" or message.payload != "{}" or message.purpose != "cancel"
    ):
        raise MessagePolicyConflict("only minimal cancellation is quota exempt")
    snapshot = {
        "schema": "sender-message-admission-v1",
        "message_id": message.id,
        "sender_agent_id": message.sender_agent_id,
        "recipient_agent_id": message.recipient_agent_id,
        "thread_id": message.thread_id,
        "task_id": message.task_id,
        "client_message_id": message.client_message_id,
        "message_type": message.message_type,
        "payload_hash": message.payload_hash,
        "grants_execution": False,
        "sender": {
            "agent_id": allocation.context.sender_id,
            "owner_key": allocation.context.owner_key,
            "revision": allocation.context.revision,
            "capability_version": allocation.context.capability_version,
        }
        if allocation
        else None,
        "classification": "budgeted" if allocation else "cancellation_control",
        "checked_at": (
            allocation.checked_at if allocation else await task_service.database_time(session)
        )
        .astimezone(UTC)
        .isoformat(),
        "scopes": [
            {
                "allowance_id": row.id,
                "scope_key": row.scope_key,
                "period_start": row.period_start.isoformat(),
                "max_messages": maximum,
                "policy_version_id": version.id if version else None,
                "policy_hash": version.snapshot_hash if version else None,
            }
            for row, maximum, version in allocation.scopes
        ]
        if allocation
        else [],
    }
    session.add(
        MessageAdmission(
            message_id=message.id,
            snapshot=json.dumps(snapshot, sort_keys=True),
            snapshot_hash=hash_payload(snapshot),
        )
    )
    await session.flush()
    if allocation:
        session.add_all(
            MessageAdmissionScope(
                message_id=message.id,
                allowance_id=row.id,
                policy_version_id=version.id if version else None,
                max_messages=maximum,
            )
            for row, maximum, version in allocation.scopes
        )


async def latch_failure(session: AsyncSession, error: MessageBudgetUnavailable) -> None:
    """Negative-only resource bookkeeping after rollback; never commit failed message work."""
    await session.rollback()
    try:
        with session.no_autoflush:
            from app.services import task_budget_wait

            chain = await task_budget_wait.matching_chain(session, error.context)
            await epoch(session, error.context.started_at)
            rows = await lock_rows(session, error.context)
            stop_error = None
            try:
                async with session.begin_nested():
                    await task_budget_wait.stage_wait(session, error, chain, rows)
            except Exception as exc:
                stop_error = exc
            await session.commit()
            if stop_error is not None:
                raise stop_error
    except BaseException:
        await session.rollback()
        raise


async def unallocated_gap(session: AsyncSession, owner_key: str) -> str | None:
    """An unadmitted message sent by this owner's agents, if any.

    Membership in the committed bootstrap snapshot is authoritative. Host
    timestamps cannot classify an unguarded write as older history. The check is
    scoped to the owner being admitted (indexed on the sender), so one unadmitted
    message fails closed for its own sender's owner and never halts other users.
    This block is owner-wide on purpose: an unadmitted message can only come from
    a bypass bug (every supported path admits first), so it is not an ordinary
    operator action and there is no per-task chain to narrow it to.
    """
    kind, _, owner_id = owner_key.partition(":")
    owner_column = {"user": AgentIdentity.owner_user_id,
                    "organisation": AgentIdentity.owner_org_id}.get(kind)
    if owner_column is None or not owner_id:
        raise MessagePolicyConflict("unsupported sender budget scope")
    return await session.scalar(
        select(AgentMessage.id)
        .where(
            AgentMessage.sender_agent_id.in_(
                select(AgentIdentity.id).where(owner_column == owner_id)
            ),
            AgentMessage.message_type != "cancel",
            ~select(MessageAdmission.message_id)
            .where(MessageAdmission.message_id == AgentMessage.id)
            .exists(),
            ~select(MessageBudgetLegacyMessage.message_id)
            .where(MessageBudgetLegacyMessage.message_id == AgentMessage.id)
            .exists(),
        )
        .limit(1)
    )


async def unadmitted_today(session: AsyncSession, period: date) -> int:
    """Unadmitted messages created in this UTC day, by any sender.

    They are not on any allowance row, so they are counted as platform usage:
    unbound delivery cannot let the shared cap be exceeded, and it does not
    refuse unrelated senders while the cap still has room.
    """
    start = datetime.combine(period, time.min, tzinfo=UTC)
    return int(
        await session.scalar(
            select(func.count())
            .select_from(AgentMessage)
            .where(
                AgentMessage.created_at >= start,
                AgentMessage.message_type != "cancel",
                ~select(MessageAdmission.message_id)
                .where(MessageAdmission.message_id == AgentMessage.id)
                .exists(),
                ~select(MessageBudgetLegacyMessage.message_id)
                .where(MessageBudgetLegacyMessage.message_id == AgentMessage.id)
                .exists(),
            )
        )
        or 0
    )


async def verify_receipt(session: AsyncSession, message: AgentMessage) -> None:
    """Read a saved admission without charging it to a sender's later owner."""
    evidence = await session.get(MessageAdmission, message.id, populate_existing=True)
    if evidence is None:
        enforcement = await session.get(MessageBudgetEpoch, EPOCH)
        legacy = await session.get(MessageBudgetLegacyMessage, message.id)
        if enforcement is not None and legacy is None and message.message_type != "cancel":
            raise task_service.TaskPermissionError(
                "message admission evidence requires investigation"
            )
        return  # Legacy replay is not a new admission or an ownership assertion.
    try:
        snapshot = json.loads(evidence.snapshot)
        if (
            not isinstance(snapshot, dict)
            or hash_payload(snapshot) != evidence.snapshot_hash
            or snapshot.get("schema") != "sender-message-admission-v1"
            or snapshot.get("grants_execution") is not False
            or any(
                snapshot.get(key) != getattr(message, key)
                for key in (
                    "sender_agent_id",
                    "recipient_agent_id",
                    "thread_id",
                    "task_id",
                    "client_message_id",
                    "message_type",
                    "payload_hash",
                )
            )
            or snapshot.get("message_id") != message.id
            or message.payload_hash
            != hashlib.sha256(
                f"{message.message_type}\n{message.purpose}\n{message.payload}".encode()
            ).hexdigest()
        ):
            raise ValueError("saved message changed")
        links = (
            await session.execute(
                select(MessageAdmissionScope, MessageAllowance)
                .join(
                    MessageAllowance,
                    MessageAllowance.id == MessageAdmissionScope.allowance_id,
                )
                .where(MessageAdmissionScope.message_id == message.id)
                .order_by(MessageAllowance.scope_key)
            )
        ).all()
        scopes = []
        for link, allowance in links:
            version = (
                await session.get(MessageBudgetVersion, link.policy_version_id)
                if link.policy_version_id
                else None
            )
            if link.policy_version_id and version is None:
                raise ValueError("message policy missing")
            if version:
                validate_version(version)
                if (
                    version.scope_key != allowance.scope_key
                    or link.max_messages > version.max_messages
                ):
                    raise ValueError("message policy allocation changed")
            scopes.append(
                {
                    "allowance_id": allowance.id,
                    "scope_key": allowance.scope_key,
                    "period_start": allowance.period_start.isoformat(),
                    "max_messages": link.max_messages,
                    "policy_version_id": version.id if version else None,
                    "policy_hash": version.snapshot_hash if version else None,
                }
            )
        if snapshot.get("scopes") != scopes:
            raise ValueError("message allocation changed")
        if snapshot.get("classification") == "cancellation_control":
            if (
                scopes
                or message.message_type != "cancel"
                or message.payload != "{}"
                or message.purpose != "cancel"
            ):
                raise ValueError("not a minimal cancellation")
        elif snapshot.get("classification") != "budgeted" or len(scopes) != 2:
            raise ValueError("message quota allocation missing")
        else:
            sender = snapshot.get("sender")
            if (
                not isinstance(sender, dict)
                or sender.get("agent_id") != message.sender_agent_id
                or {row["scope_key"] for row in scopes} != {"platform", sender.get("owner_key")}
                or type(sender.get("revision")) is not int
                or sender["revision"] < 1
            ):
                raise ValueError("message sender allocation changed")
    except (ValueError, TypeError, KeyError, AttributeError, MessagePolicyConflict) as exc:
        raise task_service.TaskPermissionError(
            "message admission evidence requires investigation"
        ) from exc
