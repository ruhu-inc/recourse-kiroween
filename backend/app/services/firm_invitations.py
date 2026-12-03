"""Inviting colleagues to a firm by email.

A team manager invites an email address with explicit permissions. Only an
account whose sign-in provider verified that same email can accept, so the
invitation's id (which the emailed link carries) grants nothing by itself.
Accepting creates or reactivates the Membership with exactly the invited
permissions. Nothing here grants access to anyone's matters.
"""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal
from app.core.config import Settings
from app.models.identity import FirmInvitation, Membership, Organisation, User
from app.services import invite_mail
from app.services.firm_service import PERMISSIONS, member_access
from app.services.professional_service import OwnershipError, PublicationError

_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]+$")
# Resending sooner than this is refused, so a double click sends one email.
RESEND_AFTER = timedelta(seconds=60)

ROLES = {
    "review": "Reviewer",
    "edit": "Builder",
    "conflict_screen,connect,edit,manage_budget,manage_team,publish,review": "Admin",
    # Bundles saved earlier keep their role name: Reviewer briefly included
    # "Clear conflict checks", and Admin once lacked it.
    "conflict_screen,review": "Reviewer",
    "connect,edit,manage_budget,manage_team,publish,review": "Admin",
}


class InvitationNotFound(Exception):
    """Unknown, not addressed to this account, expired or no longer pending (404)."""


class InvalidInvitation(ValueError):
    """The email or permissions can't be used (422)."""


def _now() -> datetime:
    return datetime.now(UTC)


def normalise_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 320 or not _EMAIL.match(email):
        raise InvalidInvitation("enter a valid email address")
    return email


def role_label(permissions: str) -> str:
    return ROLES.get(permissions, "Custom role")


def _expired(inv: FirmInvitation, now: datetime) -> bool:
    return inv.expires_at <= now


async def _send(session: AsyncSession, settings: Settings, inv: FirmInvitation,
                firm_name: str, inviter_name: str) -> None:
    link = invite_mail.invitation_link(settings, inv.id)
    error = await invite_mail.send_invitation(settings, invite_mail.InviteEmail(
        to=inv.email, firm_name=firm_name, inviter_name=inviter_name,
        role_label=role_label(inv.permissions), link=link or "",
    )) if link else "email_not_configured"
    inv.last_send_error = error
    if error is None:
        inv.sent_at = _now()
        inv.send_count += 1
    await session.commit()


async def _inviter_name(session: AsyncSession, user_id: str) -> str:
    user = await session.get(User, user_id)
    return (user.display_name or "").strip() if user else ""


async def create(session: AsyncSession, settings: Settings, *, organisation_id: str,
                 actor_id: str, email: str, permissions: list[str]) -> FirmInvitation:
    await member_access(session, organisation_id, actor_id, manage=True)
    address = normalise_email(email)
    unique = set(permissions)
    if not permissions or not unique <= PERMISSIONS or len(unique) != len(permissions):
        raise InvalidInvitation("choose a role or at least one known permission")
    pending = (await session.execute(select(FirmInvitation).where(
        FirmInvitation.organisation_id == organisation_id, FirmInvitation.email == address,
        FirmInvitation.state == "pending",
    ).with_for_update())).scalar_one_or_none()
    if pending is not None:
        if not _expired(pending, _now()):
            raise PublicationError("this email already has a pending invitation; resend it instead")
        # An expired invitation makes way for the new one.
        pending.state = "revoked"
        pending.revision += 1
        await session.flush()
    inv = FirmInvitation(
        organisation_id=organisation_id, email=address,
        permissions=",".join(sorted(permissions)), state="pending",
        invited_by_user_id=actor_id,
        expires_at=_now() + timedelta(days=settings.firm_invitation_days),
    )
    session.add(inv)
    await session.commit()
    org = await session.get(Organisation, organisation_id)
    await _send(session, settings, inv, org.name if org else "your firm",
                await _inviter_name(session, actor_id))
    return inv


async def list_pending(
    session: AsyncSession, *, organisation_id: str, actor_id: str,
) -> list[FirmInvitation]:
    await member_access(session, organisation_id, actor_id, manage=True)
    return list((await session.execute(select(FirmInvitation).where(
        FirmInvitation.organisation_id == organisation_id, FirmInvitation.state == "pending",
    ).order_by(FirmInvitation.created_at.desc()))).scalars().all())


async def _managed(session: AsyncSession, organisation_id: str, actor_id: str,
                   invitation_id: str) -> FirmInvitation:
    await member_access(session, organisation_id, actor_id, manage=True)
    inv = (await session.execute(select(FirmInvitation).where(
        FirmInvitation.id == invitation_id, FirmInvitation.organisation_id == organisation_id,
    ).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if inv is None or inv.state != "pending":
        raise InvitationNotFound()
    return inv


async def resend(session: AsyncSession, settings: Settings, *, organisation_id: str,
                 actor_id: str, invitation_id: str) -> FirmInvitation:
    inv = await _managed(session, organisation_id, actor_id, invitation_id)
    now = _now()
    if inv.sent_at is not None and now - inv.sent_at < RESEND_AFTER:
        raise PublicationError("this invitation was just sent; wait a minute before resending")
    # Resending renews an invitation that ran out.
    inv.expires_at = max(inv.expires_at, now + timedelta(days=settings.firm_invitation_days))
    inv.revision += 1
    await session.commit()
    org = await session.get(Organisation, organisation_id)
    await _send(session, settings, inv, org.name if org else "your firm",
                await _inviter_name(session, actor_id))
    return inv


async def revoke(session: AsyncSession, *, organisation_id: str, actor_id: str,
                 invitation_id: str) -> FirmInvitation:
    inv = await _managed(session, organisation_id, actor_id, invitation_id)
    inv.state = "revoked"
    inv.revision += 1
    await session.commit()
    return inv


async def mine(session: AsyncSession, principal: Principal) -> list[dict[str, Any]]:
    """Pending invitations addressed to this account's verified email."""
    if not principal.verified_email:
        return []
    rows = (await session.execute(
        select(FirmInvitation, Organisation.name, User.display_name)
        .join(Organisation, Organisation.id == FirmInvitation.organisation_id)
        .join(User, User.id == FirmInvitation.invited_by_user_id)
        .where(FirmInvitation.email == principal.verified_email,
               FirmInvitation.state == "pending",
               FirmInvitation.expires_at > _now(),
               Organisation.status == "active")
        .order_by(FirmInvitation.created_at)
    )).all()
    return [{
        "id": inv.id, "firm_name": firm, "invited_by": (inviter or "").strip() or None,
        "permissions": inv.permissions.split(","), "role": role_label(inv.permissions),
        "expires_at": inv.expires_at.isoformat(),
    } for inv, firm, inviter in rows]


async def accept(
    session: AsyncSession, principal: Principal, invitation_id: str,
) -> tuple[FirmInvitation, bool]:
    """Join the firm. Returns the invitation and whether the account was already a member."""
    inv = (await session.execute(select(FirmInvitation).where(
        FirmInvitation.id == invitation_id,
    ).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if (inv is None or inv.state != "pending" or _expired(inv, _now())
            or not principal.verified_email or inv.email != principal.verified_email):
        raise InvitationNotFound()
    org = (await session.execute(select(Organisation).where(
        Organisation.id == inv.organisation_id).with_for_update())).scalar_one_or_none()
    if org is None or org.status != "active":
        raise InvitationNotFound()
    member = (await session.execute(select(Membership).where(
        Membership.organisation_id == inv.organisation_id, Membership.user_id == principal.user_id,
    ).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    already = member is not None and member.status == "active"
    if member is None:
        member = Membership(user_id=principal.user_id, organisation_id=inv.organisation_id,
                            role="staff", permissions=inv.permissions, status="active")
        member.revision = 1
        session.add(member)
    elif not already:
        # A former member comes back with exactly the invited permissions.
        member.permissions = inv.permissions
        member.status = "active"
        member.revision += 1
    # An active member keeps the permissions they have; managers change those
    # in the team list, not through an invitation.
    inv.state = "accepted"
    inv.accepted_by_user_id = principal.user_id
    inv.accepted_at = _now()
    inv.revision += 1
    await session.commit()
    return inv, already


def invitation_json(inv: FirmInvitation, settings: Settings) -> dict[str, Any]:
    now = _now()
    return {
        "id": inv.id, "email": inv.email, "permissions": inv.permissions.split(","),
        "role": role_label(inv.permissions), "state": inv.state,
        "created_at": inv.created_at.isoformat() if inv.created_at else None,
        "expires_at": inv.expires_at.isoformat(), "expired": _expired(inv, now),
        "sent_at": inv.sent_at.isoformat() if inv.sent_at else None,
        "send_count": inv.send_count,
        # "sent", or why it wasn't: email_not_configured | email_refused | email_failed
        "email_status": ("sent" if inv.last_send_error is None and inv.sent_at
                         else inv.last_send_error or "not_sent"),
        # Safe to copy and share: it works only for the invited, verified email.
        "link": invite_mail.invitation_link(settings, inv.id),
        "revision": inv.revision,
    }


__all__ = [
    "InvalidInvitation", "InvitationNotFound", "OwnershipError", "accept", "create",
    "invitation_json", "list_pending", "mine", "resend", "revoke",
]
