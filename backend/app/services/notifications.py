"""Durable in-app notification writer, deduplication, and authorised projection
(operations Requirement 35, tasks 17.2 and 17.3).

Rules:
- Notifications are created inside the producer's existing transaction (flush only;
  the caller commits, so a rolled-back event leaves no notification).
- Takes no row locks that alter durable-runtime lock ordering.
- Deduplication key is derived from event kind, protected object id, revision and
  recipient principal; retries create at most one row via ON CONFLICT DO NOTHING.
- Only safe closed-vocabulary types and status codes are accepted. No party name,
  client name, matter narrative, fact value, document name, quote, draft or
  package content is ever stored or projected.
- Every list and mark-read call re-verifies current authorisation for the
  protected object at read time; unauthorised or authority-withdrawn objects are
  omitted without revealing that they exist, leaving only the content-free row.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.billing import Invoice, Quote
from app.models.consultation import ConsultationPackage
from app.models.durable import DurableTask
from app.models.identity import AgentIdentity, Membership, Organisation
from app.models.inquiry import Inquiry
from app.models.network import AgentMandate, HumanReview, NetworkThread
from app.models.notification import (
    CONSULTATION_UPDATE,
    EXACT_CONSENT_REQUESTED,
    NOTIFICATION_TYPES,
    OBJ_BILLING,
    OBJ_CONSULTATION,
    OBJ_DISCLOSURE_REQUEST,
    OBJ_MATTER,
    OBJ_REFERRAL,
    OBJ_REVIEW,
    OBJ_SCREENING,
    OBJ_TASK,
    OBJ_THREAD,
    OBJ_VERIFICATION,
    OBJECT_TYPES,
    REQUEST_HELD,
    REVIEW_NEEDED,
    SCREENING_REQUESTED,
    SCREENING_UPDATED,
    VERIFICATION_DECIDED,
    InAppNotification,
)
from app.models.professional import LawyerProfile, Verification
from app.models.referrals import REF_DRAFT, MatterReferral
from app.models.screening import (
    EXPIRED,
    WITHDRAWN,
    ConflictScreening,
    DisclosureRequest,
    ScreeningConsent,
)
from app.services.authority import (
    PERM_CONNECT,
    PERM_EDIT,
    PERM_MANAGE_TEAM,
    PERM_PUBLISH,
    PERM_REVIEW,
    PERM_SCREEN,
    PROFESSIONAL_TYPES,
    can_act_for_agent,
)

_BILLING_READ_PERMS: tuple[str, ...] = (
    "bill_approve",
    "bill_confirm",
    PERM_EDIT,
    PERM_REVIEW,
    PERM_PUBLISH,
)

_SAFE_CODE_RE = re.compile(r"^[a-z0-9_]{1,48}$")
_SAFE_DEDUP_RE = re.compile(r"^[a-zA-Z0-9:_.-]{1,128}$")

SAFE_STATUS_LABELS: dict[str, str] = {
    "action_required": "Action required",
    "screening_requested": "Conflict screening requested",
    "screening_in_review": "Conflict screening in review",
    "screening_cleared": "Conflict screening cleared",
    "screening_conflict": "Conflict screening update: unavailable",
    "screening_unavailable": "Conflict screening update: unavailable",
    "screening_needs_information": "Conflict screening needs more information",
    "screening_withdrawn": "Conflict screening withdrawn",
    "screening_expired": "Conflict screening expired",
    "screening_decided": "Conflict screening decided",
    "consent_required": "Exact disclosure consent required",
    "consent_needed": "Exact disclosure consent required",
    "request_held": "Request held pending screening or consent",
    "held_request_waiting": "Request held pending screening or consent",
    "held_request_released": "Held request released",
    "held_request_expired": "Held request expired",
    "review_pending": "Draft awaiting human review",
    "review_approved": "Draft review completed",
    "review_rejected": "Draft review rejected",
    "consultation_updated": "Consultation state updated",
    "consultation_delivered": "Consultation request delivered",
    "consultation_decided": "Consultation decision recorded",
    "referral_pending_client": "Referral awaiting client approval",
    "referral_awaiting_lawyer": "Referral awaiting receiving lawyer",
    "referral_accepted": "Referral accepted",
    "referral_declined": "Referral declined",
    "referral_withdrawn": "Referral withdrawn",
    "quote_sent": "Quote sent for review",
    "quote_accepted": "Quote accepted",
    "quote_declined": "Quote declined",
    "invoice_issued": "Invoice issued",
    "invoice_paid": "Invoice payment confirmed",
    "invoice_disputed": "Billing dispute opened",
    "task_waiting": "Task waiting for your decision",
    "task_updated": "Task state updated",
    "verification_approved": "Your practice is verified",
    "verification_rejected": "Verification not approved: send new evidence",
}

SAFE_STATUS_CODES: frozenset[str] = frozenset(SAFE_STATUS_LABELS.keys())

SAFE_TYPE_LABELS: dict[str, str] = {
    SCREENING_REQUESTED: "Conflict screening",
    SCREENING_UPDATED: "Conflict screening update",
    EXACT_CONSENT_REQUESTED: "Disclosure consent",
    REQUEST_HELD: "Held request",
    REVIEW_NEEDED: "Human review",
    CONSULTATION_UPDATE: "Consultation update",
    VERIFICATION_DECIDED: "Practice verification",
}


class NotificationError(ValueError):
    """Invalid notification payload (always raised with a safe, content-free message)."""


@dataclass(frozen=True)
class AuthorisedObject:
    """Resolved current authorisation and opaque navigation handles for an object."""

    matter_id: str | None = None
    task_id: str | None = None


def build_dedup_key(
    *,
    principal_id: str,
    notification_type: str,
    object_type: str,
    object_id: str,
    revision: int | str,
) -> str:
    """Stable, content-free deduplication key for (event, object, revision, principal)."""
    raw = f"{notification_type}:{object_type}:{object_id}:r{revision}:{principal_id}"
    if len(raw) <= 128 and _SAFE_DEDUP_RE.match(raw):
        return raw
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _validate_fields(
    *,
    notification_type: str,
    object_type: str,
    object_id: str,
    status_code: str,
    dedup_key: str,
) -> None:
    if notification_type not in NOTIFICATION_TYPES:
        raise NotificationError("invalid notification type")
    if object_type not in OBJECT_TYPES:
        raise NotificationError("invalid protected object type")
    if not object_id or len(object_id) > 32 or not re.match(r"^[a-zA-Z0-9_-]+$", object_id):
        raise NotificationError("invalid protected object id")
    if status_code not in SAFE_STATUS_CODES or not _SAFE_CODE_RE.match(status_code):
        raise NotificationError("invalid notification status code")
    if not _SAFE_DEDUP_RE.match(dedup_key):
        raise NotificationError("invalid deduplication key")


async def create_notification(
    session: AsyncSession,
    *,
    principal_id: str,
    notification_type: str,
    object_type: str,
    object_id: str,
    status_code: str,
    revision: int | str = 1,
    dedup_key: str | None = None,
) -> InAppNotification:
    """Create at most one durable notification inside the caller's transaction.

    Uses ON CONFLICT (dedup_key) DO NOTHING so retries produce no duplicate row
    and no extra row locks are taken. Does not commit; rollback leaves no row.
    """
    key = dedup_key or build_dedup_key(
        principal_id=principal_id,
        notification_type=notification_type,
        object_type=object_type,
        object_id=object_id,
        revision=revision,
    )
    _validate_fields(
        notification_type=notification_type,
        object_type=object_type,
        object_id=object_id,
        status_code=status_code,
        dedup_key=key,
    )
    stmt = (
        insert(InAppNotification)
        .values(
            principal_id=principal_id,
            notification_type=notification_type,
            object_type=object_type,
            object_id=object_id,
            status_code=status_code,
            dedup_key=key,
        )
        .on_conflict_do_nothing(index_elements=["dedup_key"])
    )
    await session.execute(stmt)
    await session.flush()
    row = await session.scalar(
        select(InAppNotification).where(InAppNotification.dedup_key == key)
    )
    assert row is not None
    return row


async def _principals_for_agent(
    session: AsyncSession, agent_id: str, permission: str
) -> list[str]:
    """Return user IDs currently authorised to act for `agent_id` with `permission`."""
    return await _principals_for_agent_any(session, agent_id, (permission,))


async def _principals_for_agent_any(
    session: AsyncSession, agent_id: str, permissions: tuple[str, ...]
) -> list[str]:
    """Return user IDs currently authorised to act for `agent_id` with any of `permissions`."""
    agent = await session.get(AgentIdentity, agent_id)
    if agent is None or agent.status != "active" or agent.agent_type not in PROFESSIONAL_TYPES:
        return []
    if agent.owner_user_id is not None:
        return [agent.owner_user_id]
    if agent.owner_org_id is None:
        return []
    org = await session.get(Organisation, agent.owner_org_id)
    if org is None or org.status != "active":
        return []
    memberships = (
        await session.execute(
            select(Membership).where(
                Membership.organisation_id == agent.owner_org_id,
                Membership.status == "active",
            )
        )
    ).scalars().all()
    from app.services.authority import has_any_permission

    wanted = set(permissions)
    recipients: list[str] = []
    for m in memberships:
        if has_any_permission(m.permissions, wanted):
            recipients.append(m.user_id)
    return sorted(set(recipients))


async def notify_agent_principals(
    session: AsyncSession,
    *,
    agent_id: str,
    permission: str,
    notification_type: str,
    object_type: str,
    object_id: str,
    status_code: str,
    revision: int | str = 1,
) -> list[InAppNotification]:
    """Emit one deduplicated notification per authorised principal of an agent."""
    return await notify_agent_principals_any(
        session,
        agent_id=agent_id,
        permissions=(permission,),
        notification_type=notification_type,
        object_type=object_type,
        object_id=object_id,
        status_code=status_code,
        revision=revision,
    )


async def notify_agent_principals_any(
    session: AsyncSession,
    *,
    agent_id: str,
    permissions: tuple[str, ...],
    notification_type: str,
    object_type: str,
    object_id: str,
    status_code: str,
    revision: int | str = 1,
) -> list[InAppNotification]:
    """Emit one deduplicated notification per principal holding any of `permissions`."""
    principals = await _principals_for_agent_any(session, agent_id, permissions)
    created: list[InAppNotification] = []
    for pid in principals:
        created.append(
            await create_notification(
                session,
                principal_id=pid,
                notification_type=notification_type,
                object_type=object_type,
                object_id=object_id,
                status_code=status_code,
                revision=revision,
            )
        )
    return created


async def _matter_owned_and_active(
    session: AsyncSession, matter_id: str, user_id: str
) -> bool:
    matter = await session.get(Inquiry, matter_id)
    return bool(
        matter is not None
        and matter.owner_user_id == user_id
        and matter.status != "deleted"
    )


async def authorize_notification_object(
    session: AsyncSession,
    *,
    user_id: str,
    object_type: str,
    object_id: str,
) -> AuthorisedObject | None:
    """Re-verify current access to the protected object at read time.

    Returns an AuthorisedObject with opaque navigation handles when authorised,
    or None when the object is missing, unauthorised, or authority was withdrawn.
    """
    if object_type == OBJ_MATTER:
        if await _matter_owned_and_active(session, object_id, user_id):
            return AuthorisedObject(matter_id=object_id)
        return None

    if object_type == OBJ_TASK:
        task = await session.get(DurableTask, object_id)
        if task is None or task.owner_user_id != user_id:
            return None
        if task.matter_id is not None and not await _matter_owned_and_active(
            session, task.matter_id, user_id
        ):
            return None
        return AuthorisedObject(matter_id=task.matter_id, task_id=task.id)

    if object_type == OBJ_SCREENING:
        screening = await session.get(ConflictScreening, object_id)
        if screening is None:
            return None
        if screening.owner_user_id == user_id:
            if not await _matter_owned_and_active(session, screening.matter_id, user_id):
                return None
            return AuthorisedObject(matter_id=screening.matter_id)
        # Screener access stops immediately when withdrawn, expired, consent revoked,
        # or screening permission is removed.
        if screening.state in (WITHDRAWN, EXPIRED):
            return None
        if screening.consent_id:
            consent = await session.get(ScreeningConsent, screening.consent_id)
            if consent is None or consent.revoked_at is not None:
                return None
        agent = await session.get(AgentIdentity, screening.recipient_agent_id)
        if agent is None:
            return None
        if await can_act_for_agent(session, user_id, agent, PERM_SCREEN, lock=False):
            return AuthorisedObject()
        return None

    if object_type == OBJ_DISCLOSURE_REQUEST:
        req = await session.get(DisclosureRequest, object_id)
        if req is None or req.owner_user_id != user_id or req.revoked_at is not None:
            return None
        if not await _matter_owned_and_active(session, req.matter_id, user_id):
            return None
        return AuthorisedObject(matter_id=req.matter_id)

    if object_type == OBJ_REVIEW:
        review = await session.get(HumanReview, object_id)
        if review is None:
            return None
        agent = await session.get(AgentIdentity, review.reviewer_agent_id)
        if agent is None or not await can_act_for_agent(
            session, user_id, agent, PERM_REVIEW, lock=False
        ):
            return None
        if review.task_id is not None:
            task = await session.get(DurableTask, review.task_id)
            if task is not None and task.mandate_id is not None:
                mandate = await session.get(AgentMandate, task.mandate_id)
                if mandate is not None and mandate.state == "revoked":
                    return None
        return AuthorisedObject(task_id=review.task_id)

    if object_type == OBJ_THREAD:
        thread = await session.get(NetworkThread, object_id)
        if thread is None:
            return None
        if thread.matter_id is not None and await _matter_owned_and_active(
            session, thread.matter_id, user_id
        ):
            return AuthorisedObject(matter_id=thread.matter_id)
        for aid in (thread.recipient_agent_id, thread.initiator_agent_id):
            agent = await session.get(AgentIdentity, aid)
            if agent is not None and await can_act_for_agent(
                session, user_id, agent, PERM_REVIEW, lock=False
            ):
                return AuthorisedObject()
        return None

    if object_type == OBJ_CONSULTATION:
        pkg = await session.get(ConsultationPackage, object_id)
        if pkg is None:
            return None
        if pkg.owner_user_id == user_id:
            if not await _matter_owned_and_active(session, pkg.matter_id, user_id):
                return None
            return AuthorisedObject(matter_id=pkg.matter_id)
        agent = await session.get(AgentIdentity, pkg.recipient_agent_id)
        if agent is not None and await can_act_for_agent(
            session, user_id, agent, PERM_REVIEW, lock=False
        ):
            return AuthorisedObject()
        return None

    if object_type == OBJ_REFERRAL:
        referral = await session.get(MatterReferral, object_id)
        if referral is None:
            return None
        if referral.client_user_id == user_id:
            if referral.state == REF_DRAFT:
                return None
            if not await _matter_owned_and_active(session, referral.matter_id, user_id):
                return None
            return AuthorisedObject(matter_id=referral.matter_id)
        ref_profile = await session.get(LawyerProfile, referral.referring_profile_id)
        if ref_profile is not None:
            ref_agent = await session.get(AgentIdentity, ref_profile.agent_id)
            if ref_agent is not None and await can_act_for_agent(
                session, user_id, ref_agent, PERM_CONNECT, lock=False
            ):
                return AuthorisedObject()
        if referral.client_approved_at is not None:
            recv_profile = await session.get(LawyerProfile, referral.receiving_profile_id)
            if recv_profile is not None:
                recv_agent = await session.get(AgentIdentity, recv_profile.agent_id)
                if recv_agent is not None and await can_act_for_agent(
                    session, user_id, recv_agent, PERM_REVIEW, lock=False
                ):
                    return AuthorisedObject()
        return None

    if object_type == OBJ_VERIFICATION:
        # Whoever can still publish the practice's agent or manage its team.
        record = await session.get(Verification, object_id)
        profile = await session.get(LawyerProfile, record.profile_id) if record else None
        agent = await session.get(AgentIdentity, profile.agent_id) if profile else None
        if agent is None:
            return None
        for perm in (PERM_PUBLISH, PERM_MANAGE_TEAM):
            if await can_act_for_agent(session, user_id, agent, perm, lock=False):
                return AuthorisedObject()
        return None

    if object_type == OBJ_BILLING:
        quote = await session.get(Quote, object_id)
        if quote is not None:
            if quote.client_user_id == user_id:
                if quote.sent_at is None:
                    return None
                if not await _matter_owned_and_active(session, quote.matter_id, user_id):
                    return None
                return AuthorisedObject(matter_id=quote.matter_id)
            payee_agent = await session.get(AgentIdentity, quote.payee_agent_id)
            if payee_agent is not None:
                for perm in _BILLING_READ_PERMS:
                    if await can_act_for_agent(session, user_id, payee_agent, perm, lock=False):
                        return AuthorisedObject()
            return None
        invoice = await session.get(Invoice, object_id)
        if invoice is not None:
            if invoice.payer_user_id == user_id:
                if not await _matter_owned_and_active(session, invoice.matter_id, user_id):
                    return None
                return AuthorisedObject(matter_id=invoice.matter_id)
            payee_agent = await session.get(AgentIdentity, invoice.payee_agent_id)
            if payee_agent is not None:
                for perm in _BILLING_READ_PERMS:
                    if await can_act_for_agent(session, user_id, payee_agent, perm, lock=False):
                        return AuthorisedObject()
            return None
        return None

    return None


def project_notification(
    row: InAppNotification,
    auth: AuthorisedObject,
) -> dict[str, Any]:
    """Return a safe, content-free notification view resolved from current records."""
    return {
        "id": row.id,
        "type": row.notification_type,
        "object_type": row.object_type,
        "object_id": row.object_id,
        "status_code": row.status_code,
        "display_label": SAFE_STATUS_LABELS.get(row.status_code, "State update available"),
        "created_at": row.created_at.isoformat(),
        "read_at": row.read_at.isoformat() if row.read_at else None,
        "deduplication_key": row.dedup_key,
        "matter_id": auth.matter_id,
        "task_id": auth.task_id,
    }


async def count_authorised_unread(session: AsyncSession, *, user_id: str) -> int:
    """Count unread notifications whose protected objects are currently authorised."""
    rows = (
        await session.execute(
            select(InAppNotification).where(
                InAppNotification.principal_id == user_id,
                InAppNotification.read_at.is_(None),
            )
        )
    ).scalars().all()
    count = 0
    for row in rows:
        if (
            await authorize_notification_object(
                session,
                user_id=user_id,
                object_type=row.object_type,
                object_id=row.object_id,
            )
            is not None
        ):
            count += 1
    return count


async def list_notifications(
    session: AsyncSession,
    *,
    user_id: str,
    after_id: str | None = None,
    limit: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    """Return newest-first authorised notifications for `user_id` and unread count.

    Unauthorised notices are silently omitted without revealing existence.
    """
    stmt = select(InAppNotification).where(InAppNotification.principal_id == user_id)
    if after_id is not None:
        cursor = await session.scalar(
            select(InAppNotification).where(
                InAppNotification.id == after_id,
                InAppNotification.principal_id == user_id,
            )
        )
        if cursor is None:
            return [], await count_authorised_unread(session, user_id=user_id)
        stmt = stmt.where(
            or_(
                InAppNotification.created_at < cursor.created_at,
                and_(
                    InAppNotification.created_at == cursor.created_at,
                    InAppNotification.id < cursor.id,
                ),
            )
        )
    stmt = stmt.order_by(InAppNotification.created_at.desc(), InAppNotification.id.desc())
    rows = (await session.execute(stmt)).scalars().all()

    items: list[dict[str, Any]] = []
    for row in rows:
        if len(items) >= limit:
            break
        auth = await authorize_notification_object(
            session,
            user_id=user_id,
            object_type=row.object_type,
            object_id=row.object_id,
        )
        if auth is None:
            continue
        items.append(project_notification(row, auth))

    unread_count = await count_authorised_unread(session, user_id=user_id)
    return items, unread_count


async def mark_read(
    session: AsyncSession,
    *,
    user_id: str,
    notification_id: str,
) -> tuple[dict[str, Any], int] | None:
    """Mark one authorised notification read. Returns None if missing or unauthorised."""
    row = await session.scalar(
        select(InAppNotification).where(
            InAppNotification.id == notification_id,
            InAppNotification.principal_id == user_id,
        )
    )
    if row is None:
        return None
    auth = await authorize_notification_object(
        session,
        user_id=user_id,
        object_type=row.object_type,
        object_id=row.object_id,
    )
    if auth is None:
        return None
    if row.read_at is None:
        row.read_at = datetime.now(UTC)
        await session.flush()
    unread_count = await count_authorised_unread(session, user_id=user_id)
    return project_notification(row, auth), unread_count
