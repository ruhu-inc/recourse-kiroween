"""Guest chat: sessions, the free-reply allowance, claiming and retention.

See .kiro/drafts/guest-chat.md. A guest is an ordinary `users` row flagged
`is_guest`, so every matter, turn and fact a guest makes is owned exactly as
an account's would be. Claiming never moves rows table by table (over a hundred
foreign keys point at users.id): a new account *adopts* the guest row instead.
In one transaction the signed-in account's own empty row gets a tombstone
subject and the guest row takes the account's sign-in subject, so the guest's
data belongs to the account without touching any other table.

An account "has data", and so cannot adopt a guest, when it owns any matter
(including deleted ones, whose deletion records stay with it), any professional
profile, any organisation membership, any agent other than its personal agent,
or any remembered item. Anything else on the empty row (its unused personal
agent, budget or usage counters) stays with the tombstone.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import guest
from app.core.auth import Principal, sign_in_required
from app.core.config import Settings
from app.core.problem import Problem
from app.models.conversation import (
    ConversationExtraction,
    ConversationRequest,
    ConversationTurn,
    MatterSummary,
)
from app.models.durable import ApplicationStepCommit, DurableTask, ModelCall, TaskProjection
from app.models.identity import AgentIdentity, Membership, User
from app.models.inquiry import Fact, Inquiry
from app.models.memory import AgentMemoryItem
from app.models.professional import LawyerProfile

_SESSION_LOCK_KEY = "guest-chat:sessions"
# The retention sweep leaves a guest alone until this long after expiry.
SWEEP_GRACE = timedelta(minutes=10)


@dataclass(frozen=True)
class GuestSession:
    token: str
    expires_at: datetime
    free_replies: int


@dataclass(frozen=True)
class GuestStatus:
    free_replies: int
    replies_used: int
    expires_at: datetime


@dataclass(frozen=True)
class ClaimResult:
    outcome: str
    matter_ids: list[str]


def guest_chat_off() -> Problem:
    return Problem(404, "not_found", "Resource not accessible")


def guest_expired() -> Problem:
    return Problem(410, "guest_expired", "This guest chat has ended", reason="guest_expired")


async def create_session(
    session: AsyncSession, settings: Settings, *, network: str,
) -> GuestSession:
    """Start a guest session, within the per-network and overall daily caps."""
    if not guest.guest_chat_active(settings):
        raise guest_chat_off()
    network_hash = guest.network_hash(network, settings)
    # Serialise cap checks so concurrent starts cannot overshoot either cap.
    await session.execute(select(func.pg_advisory_xact_lock(
        func.hashtextextended(_SESSION_LOCK_KEY, 0))))
    since = (await session.execute(select(func.now()))).scalar_one() - timedelta(days=1)
    per_network = (await session.execute(select(func.count()).select_from(User).where(
        User.guest_network_hash == network_hash, User.created_at >= since,
    ))).scalar_one()
    overall = (await session.execute(select(func.count()).select_from(User).where(
        User.guest_subject.is_not(None), User.created_at >= since,
    ))).scalar_one()
    if (per_network >= settings.guest_sessions_per_ip_per_day
            or overall >= settings.guest_sessions_per_day):
        await session.rollback()
        raise Problem(429, "guest_limit_reached",
                      "Guest chat is busy right now. Sign in to keep going.",
                      reason="guest_limit_reached")
    subject = guest.new_guest_subject()
    now = datetime.now(UTC)
    expires_at = guest.guest_expiry(settings, now)
    session.add(User(
        auth_subject=subject, guest_subject=subject, display_name="",
        # Guests use Recourse for their own matter: the role question is skipped.
        account_role="personal", is_guest=True, guest_expires_at=expires_at,
        guest_network_hash=network_hash,
    ))
    await session.commit()
    token = guest.mint_guest_token(subject, expires_at, settings, issued_at=now)
    return GuestSession(token=token, expires_at=expires_at,
                        free_replies=settings.guest_free_replies)


# A reply that never arrived (failed, cancelled or expired) doesn't use up one
# of the guest's free replies.
_NO_REPLY_STATES = ("failed", "cancelled", "expired")


async def _replies_used(session: AsyncSession, user_id: str) -> int:
    return (await session.execute(
        select(func.count()).select_from(ConversationRequest)
        .join(DurableTask, DurableTask.id == ConversationRequest.task_id)
        .where(ConversationRequest.owner_user_id == user_id,
               DurableTask.state.not_in(_NO_REPLY_STATES)))).scalar_one()


async def status(session: AsyncSession, settings: Settings, principal: Principal) -> GuestStatus:
    user = await session.get(User, principal.user_id)
    if not principal.is_guest or user is None or user.guest_expires_at is None:
        raise sign_in_required("account_needed", "This is for guest chats")
    return GuestStatus(free_replies=settings.guest_free_replies,
                       replies_used=await _replies_used(session, user.id),
                       expires_at=user.guest_expires_at)


async def enforce_free_replies(
    session: AsyncSession, settings: Settings, principal: Principal, *,
    inquiry_id: str, client_request_id: str,
) -> None:
    """Refuse a guest's message beyond the free allowance, before anything is created.

    A retry of a message already accepted (same matter and client request id)
    is not a new reply and passes. The guest row stays locked until the caller
    commits the new request, so concurrent sends cannot both take the last reply.
    """
    if not principal.is_guest:
        return
    await session.execute(select(User.id).where(User.id == principal.user_id).with_for_update())
    retry = (await session.execute(select(ConversationRequest.id).where(
        ConversationRequest.inquiry_id == inquiry_id,
        ConversationRequest.client_request_id == client_request_id,
        ConversationRequest.owner_user_id == principal.user_id,
    ))).first()
    if retry is not None:
        return
    if await _replies_used(session, principal.user_id) >= settings.guest_free_replies:
        await session.rollback()
        raise sign_in_required("free_replies_used", "Sign in to keep chatting")


async def enforce_rerun(session: AsyncSession, settings: Settings, principal: Principal) -> None:
    """A failed reply run again uses one of a guest's free replies, like a new
    message (a failed one did not count). Holds the guest row like a send."""
    if not principal.is_guest:
        return
    await session.execute(select(User.id).where(User.id == principal.user_id).with_for_update())
    if await _replies_used(session, principal.user_id) >= settings.guest_free_replies:
        await session.rollback()
        raise sign_in_required("free_replies_used", "Sign in to keep chatting")


async def account_has_data(session: AsyncSession, user_id: str) -> bool:
    checks = (
        exists().where(Inquiry.owner_user_id == user_id),
        exists().where(LawyerProfile.owner_user_id == user_id),
        exists().where(Membership.user_id == user_id),
        exists().where(AgentIdentity.owner_user_id == user_id,
                       AgentIdentity.agent_type != "personal"),
        exists().where(AgentMemoryItem.owner_user_id == user_id),
    )
    return bool((await session.execute(select(or_(*checks)))).scalar_one())


async def _matter_ids(session: AsyncSession, user_id: str) -> list[str]:
    return list((await session.execute(select(Inquiry.id).where(
        Inquiry.owner_user_id == user_id, Inquiry.deletion_generation == 0,
    ).order_by(Inquiry.created_at.desc(), Inquiry.id))).scalars())


async def claim(
    session: AsyncSession, settings: Settings, principal: Principal, *, token: str,
) -> ClaimResult:
    """Move a guest chat into the signed-in account by adopting the guest row."""
    if principal.is_guest:
        raise sign_in_required("account_needed", "Sign in to save this chat")
    try:
        claims = guest.verify_guest_token(token, settings)
    except (guest.GuestTokenExpired, guest.GuestTokenInvalid) as exc:
        raise guest_expired() from exc
    guest_subject = str(claims["sub"])
    guest_id = (await session.execute(select(User.id).where(
        User.guest_subject == guest_subject))).scalar_one_or_none()
    if guest_id is None:
        raise guest_expired()
    # Lock both rows in a fixed order so concurrent claims cannot deadlock.
    rows = {
        u.id: u for u in (await session.execute(
            select(User).where(User.id.in_((guest_id, principal.user_id)))
            .order_by(User.id).with_for_update().execution_options(populate_existing=True)
        )).scalars()
    }
    guest_row, account = rows.get(guest_id), rows.get(principal.user_id)
    if guest_row is None or account is None:
        raise guest_expired()
    # Claiming again into the same account: the same answer, nothing changes.
    if guest_row.auth_subject == principal.auth_subject and not guest_row.is_guest:
        await session.commit()
        return ClaimResult("adopted", await _matter_ids(session, guest_row.id))
    now = datetime.now(UTC)
    if (not guest_row.is_guest or guest_row.auth_subject != guest_subject
            or guest_row.guest_expires_at is None or guest_row.guest_expires_at <= now):
        # Claimed by another account, retired by the sweep, or past expiry.
        await session.rollback()
        raise guest_expired()
    if await account_has_data(session, account.id):
        await session.rollback()
        raise Problem(409, "guest_not_claimable",
                      "This account already has chats, so the guest chat was not moved",
                      reason="account_has_data")
    # Adopt. The tombstone must release the subject before the guest takes it
    # (users.auth_subject is unique and checked per statement).
    account_subject = account.auth_subject
    keep = (account.display_name, account.preferred_language, account.account_role)
    account.auth_subject = guest.MERGED_SUBJECT_PREFIX + uuid.uuid4().hex
    await session.flush()
    guest_row.auth_subject = account_subject
    guest_row.is_guest = False
    guest_row.guest_expires_at = None
    guest_row.guest_network_hash = None
    display_name, language, role = keep
    if display_name:
        guest_row.display_name = display_name
    if language:
        guest_row.preferred_language = language
    if role:
        guest_row.account_role = role
    await session.flush()
    matter_ids = await _matter_ids(session, guest_row.id)
    await session.commit()
    return ClaimResult("adopted", matter_ids)


async def erase_guest_content(session: AsyncSession, guest_id: str) -> None:
    """Empty everything the guest wrote and everything written back to them.

    Deleting a matter only hides it; for a guest who never made an account the
    words themselves go too, so the privacy policy's "deleted after 24 hours"
    is true of the database, not just the app. Rows stay (other records point
    at them) with their text emptied. Does not commit."""
    matters = select(Inquiry.id).where(Inquiry.owner_user_id == guest_id)
    tasks = select(DurableTask.id).where(DurableTask.owner_user_id == guest_id)
    requests = select(ConversationRequest.id).where(ConversationRequest.inquiry_id.in_(matters))
    for statement in (
        update(ConversationTurn).where(ConversationTurn.inquiry_id.in_(matters))
        .values(text="", data="{}"),
        update(MatterSummary).where(MatterSummary.inquiry_id.in_(matters)).values(text=""),
        update(ConversationExtraction).where(ConversationExtraction.request_id.in_(requests))
        .values(candidates="[]"),
        update(Fact).where(Fact.inquiry_id.in_(matters)).values(value="", source_quote=None),
        update(Inquiry).where(Inquiry.owner_user_id == guest_id).values(desired_outcome=None),
        update(AgentMemoryItem).where(AgentMemoryItem.owner_user_id == guest_id)
        .values(value=None, payload="{}", source_quote=None),
        update(DurableTask).where(DurableTask.owner_user_id == guest_id)
        .values(goal="", stop_reason=None),
        update(ModelCall).where(ModelCall.task_id.in_(tasks)).values(result_text=None),
        update(ApplicationStepCommit).where(ApplicationStepCommit.task_id.in_(tasks))
        .values(output_snapshot=None),
        update(TaskProjection).where(TaskProjection.task_id.in_(tasks)).values(snapshot="{}"),
    ):
        await session.execute(statement.execution_options(synchronize_session=False))


async def reconcile_expired_guests(
    session: AsyncSession, *, limit: int,
) -> dict[str, int]:
    """Delete unclaimed guests past expiry: their matters through the matter
    deletion flow, then empty their content and retire the guest row with a
    tombstone subject.

    Bounded: at most `limit` guests and `limit` matter deletions per run; a
    guest with matters left over is finished on a later run. Only guests past
    expiry by a grace period are swept, so a claim that started just before
    expiry is never raced (a claim is refused once the token has expired).
    """
    from app.services import matter_lifecycle

    cutoff = datetime.now(UTC) - SWEEP_GRACE
    expired = (User.is_guest.is_(True), User.guest_expires_at <= cutoff,
               User.auth_subject.startswith(guest.GUEST_SUBJECT_PREFIX))
    guest_ids = list((await session.execute(
        select(User.id).where(*expired).order_by(User.guest_expires_at, User.id).limit(limit)
    )).scalars())
    matters_deleted = retired = 0
    for guest_id in guest_ids:
        budget = limit - matters_deleted
        remaining = list((await session.execute(select(Inquiry.id).where(
            Inquiry.owner_user_id == guest_id, Inquiry.deletion_generation == 0,
        ).order_by(Inquiry.id).limit(budget + 1))).scalars())
        await session.commit()
        for matter_id in remaining[:budget]:
            # Commits on its own. Guests cannot attach documents, so this
            # normally completes at once; anything left pending is finished by
            # the matter deletion pass of the same sweep.
            await matter_lifecycle.delete_matter(
                session, inquiry_id=matter_id, owner_user_id=guest_id)
            matters_deleted += 1
        if len(remaining) > budget:
            break  # this guest still has matters; the next run finishes it
        # Retire the row only while it is still an unclaimed, expired guest,
        # emptying its content in the same transaction.
        still_guest = (await session.execute(
            select(User.id).where(User.id == guest_id, *expired).with_for_update()
        )).scalar_one_or_none()
        if still_guest is None:
            await session.commit()
            continue
        await erase_guest_content(session, guest_id)
        result = await session.execute(
            update(User).where(User.id == guest_id, *expired)
            .values(auth_subject=guest.RETIRED_SUBJECT_PREFIX + uuid.uuid4().hex,
                    guest_network_hash=None)
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        retired += getattr(result, "rowcount", 0) or 0
    await session.commit()
    return {"examined": len(guest_ids), "matters_deleted": matters_deleted, "retired": retired}
