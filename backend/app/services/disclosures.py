"""Owner-private requests awaiting a recipient's clearance and the client's approval."""

from __future__ import annotations

import json
from datetime import UTC, date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.inquiry import Fact
from app.models.network import AgentMandate, AgentMessage
from app.models.screening import ConflictScreening, DisclosureRequest
from app.services import screening, task_service
from app.services.durable_step import hash_payload

# Only fixed, non-personal service enquiries can cross without a disclosure package.
PUBLIC_QUESTIONS = {
    "Do you handle this?",
    "Do you review contracts?",
    "What does a consultation involve?",
    "Do you handle contract reviews?",
    "Do you handle contract disputes?",
    "Do you handle this kind of matter, and what does a consultation involve?",
}
PUBLIC_PURPOSES = {
    "service_query",
    "service query",
    "capability_query",
    "Contact",
    "Collect options",
    "Ask whether they handle this and what a consultation involves",
}


def protected(message_type: str, purpose: str, payload: str) -> bool:
    if message_type not in {"capability_query", "service_query"} or purpose not in PUBLIC_PURPOSES:
        return True
    try:
        body = json.loads(payload)
    except (ValueError, TypeError):
        return True
    return not (
        isinstance(body, dict)
        and set(body) <= {"facts", "question"}
        and not body.get("facts")
        and isinstance(body.get("question"), str)
        and body["question"] in PUBLIC_QUESTIONS
    )


class ApprovalNeeded(Exception):
    def __init__(self, request: DisclosureRequest) -> None:
        self.request = request


async def latest(session: AsyncSession, matter_id: str, recipient: str) -> ConflictScreening | None:
    return await session.scalar(
        select(ConflictScreening)
        .where(
            ConflictScreening.matter_id == matter_id,
            ConflictScreening.recipient_agent_id == recipient,
        )
        .order_by(ConflictScreening.created_at.desc(), ConflictScreening.id.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )


async def fact_versions(session: AsyncSession, matter_id: str, keys: list[str]) -> list[list[Any]]:
    if not keys:
        return []
    rows = await session.execute(
        select(Fact.key, Fact.id, Fact.version)
        .where(
            Fact.inquiry_id == matter_id,
            Fact.key.in_(keys),
            Fact.confirmation_state == "confirmed",
        )
        .order_by(Fact.key, Fact.id)
    )
    return [list(row) for row in rows]


def _mandate_unexpired(expires_at: str | None, today: date) -> bool:
    if expires_at is None:
        return True
    try:
        parsed = date.fromisoformat(expires_at)
    except (TypeError, ValueError):
        return False
    return parsed.isoformat() == expires_at and parsed >= today


async def current(session: AsyncSession, row: DisclosureRequest) -> bool:
    if not row.approved_at or row.revoked_at:
        return False
    if row.package.get("fact_versions") != await fact_versions(
        session,
        row.matter_id,
        row.package["fact_keys"],
    ):
        return False
    clear = await latest(session, row.matter_id, row.recipient_agent_id)
    now = await task_service.database_time(session)
    today = now.astimezone(UTC).date()
    mandate = await session.get(AgentMandate, row.mandate_id, populate_existing=True)
    return bool(
        clear
        and clear.id == row.screening_id
        and clear.revision == row.screening_revision
        and mandate
        and mandate.state == "active"
        and not mandate.needs_reconsent
        and _mandate_unexpired(mandate.expires_at, today)
        and await screening._screening_ok(session, row.matter_id, row.recipient_agent_id, now)
    )


async def find(
    session: AsyncSession, thread_id: str, client_message_id: str
) -> DisclosureRequest | None:
    return await session.scalar(
        select(DisclosureRequest)
        .where(
            DisclosureRequest.thread_id == thread_id,
            DisclosureRequest.client_message_id == client_message_id,
        )
        .execution_options(populate_existing=True)
    )


async def stage(
    session: AsyncSession,
    mandate: AgentMandate,
    thread_id: str,
    client_message_id: str,
    recipient: str,
    package: dict[str, Any],
) -> None:
    from app.services.inbox import DuplicateConflictError

    assert mandate.matter_id is not None
    package["fact_versions"] = await fact_versions(session, mandate.matter_id, package["fact_keys"])
    digest = hash_payload(package)
    row = await find(session, thread_id, client_message_id)
    if row is None:
        row = DisclosureRequest(
            owner_user_id=mandate.grantor_user_id,
            matter_id=mandate.matter_id,
            mandate_id=mandate.id,
            thread_id=thread_id,
            client_message_id=client_message_id,
            recipient_agent_id=recipient,
            package=package,
            package_hash=digest,
        )
        session.add(row)
        await session.flush()
        from app.models.notification import EXACT_CONSENT_REQUESTED, OBJ_DISCLOSURE_REQUEST
        from app.services import notifications

        await notifications.create_notification(
            session,
            principal_id=mandate.grantor_user_id,
            notification_type=EXACT_CONSENT_REQUESTED,
            object_type=OBJ_DISCLOSURE_REQUEST,
            object_id=row.id,
            status_code="consent_required",
            revision=1,
        )
    elif (
        row.mandate_id != mandate.id
        or row.package_hash != digest
        or row.recipient_agent_id != recipient
    ):
        raise DuplicateConflictError("The disclosure package changed. Review a new request.")
    if not await current(session, row):
        raise ApprovalNeeded(row)


async def permits(session: AsyncSession, origin: AgentMessage, scope: str | None = None) -> bool:
    row = await find(session, origin.thread_id, origin.client_message_id)
    if row is None:
        return False
    try:
        payload = json.loads(origin.payload)
    except (TypeError, ValueError):
        return False
    return bool(
        row.mandate_id == origin.mandate_id
        and row.recipient_agent_id == origin.recipient_agent_id
        and row.package["content"] == payload
        and row.package["purpose"] == origin.purpose
        and row.package["message_type"] == origin.message_type
        and (scope is None or row.reply_scope == scope)
        and await current(session, row)
    )


async def approved_reply_scope(session: AsyncSession, origin: AgentMessage | None) -> str | None:
    if origin is None:
        return None
    row = await find(session, origin.thread_id, origin.client_message_id)
    if row and row.reply_scope and await permits(session, origin, row.reply_scope):
        return row.reply_scope
    return None
