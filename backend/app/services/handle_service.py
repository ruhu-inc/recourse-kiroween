"""Claiming, renaming and resolving professional agent handles (docs/14).

Uniqueness is the database's job: a partial unique index on the skeleton of
every pending, active, previous or reserved handle. Each claim runs in a
savepoint so a lost race is a clean HandleTaken, never a server error, and the
rename cooldown is part of the same atomic update.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import ColumnElement, CursorResult, and_, exists, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import Organisation, User
from app.models.professional import (
    AgentHandle,
    LawyerProfile,
    Verification,
)
from app.services import handle_words, handles

PENDING_DAYS = 30
RENAME_COOLDOWN_DAYS = 30
MAX_PENDING_PER_ACCOUNT = 3


class HandleTaken(Exception):
    def __init__(self, handle: str, similar_to: str | None) -> None:
        super().__init__(handle)
        self.handle = handle
        self.similar_to = similar_to  # the existing handle it collides with


class FirmPrefixTaken(HandleTaken):
    """The handle starts with another firm's handle and a hyphen (Requirement 35)."""

    def __init__(self, handle: str, firm_handle: str, firm_name: str) -> None:
        super().__init__(handle, firm_handle)
        self.firm_handle = firm_handle
        self.firm_name = firm_name

    @property
    def message(self) -> str:
        return f"Handles that start with @{self.firm_handle}- belong to {self.firm_name}."


class RenameTooSoon(Exception):
    pass


class PendingLimit(Exception):
    pass


@dataclass
class CheckResult:
    handle: str
    available: bool
    reason: str | None = None
    message: str | None = None
    similar_to: str | None = None
    suggestions: list[str] = field(default_factory=list)


async def _now(session: AsyncSession) -> datetime:
    # SELECT now() always returns one row.
    return cast(datetime, await session.scalar(select(func.now())))


def _live_pending() -> ColumnElement[bool]:
    """A pending handle still held: not expired, or its profile's verification
    is under review (section 6)."""
    review_open = exists().where(
        Verification.profile_id == AgentHandle.profile_id, Verification.state == "pending"
    )
    return and_(
        AgentHandle.state == "pending",
        or_(AgentHandle.expires_at.is_(None), AgentHandle.expires_at > func.now(), review_open),
    )


def _holding() -> ColumnElement[bool]:
    return or_(AgentHandle.state.in_(("active", "previous", "reserved")), _live_pending())


async def _release_expired(session: AsyncSession, skeleton: str) -> None:
    await session.execute(
        update(AgentHandle)
        .where(AgentHandle.skeleton == skeleton, AgentHandle.state == "pending", ~_live_pending())
        .values(state="released", expires_at=None, revision=AgentHandle.revision + 1)
        .execution_options(synchronize_session=False)
    )


async def _holder(session: AsyncSession, skeleton: str) -> AgentHandle | None:
    return (
        await session.execute(
            select(AgentHandle).where(AgentHandle.skeleton == skeleton, _holding()).limit(1)
        )
    ).scalar_one_or_none()


async def _lock_prefixes(session: AsyncSession, skeletons: list[str]) -> None:
    """Serialise claims that could fall inside the same firm prefix with a
    firm claim of that prefix (Requirement 35.5). Released at commit."""
    for key in sorted(set(skeletons)):
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
            {"k": "handle-prefix:" + key},
        )


async def _prefix_firm(
    session: AsyncSession, handle: str, *, own_org: str | None
) -> tuple[AgentHandle, Organisation] | None:
    """The firm whose active or previous firm handle owns `handle`'s prefix,
    unless that firm is `own_org`."""
    prefixes = handles.prefix_skeletons(handle)
    if not prefixes:
        return None
    query = (
        select(AgentHandle, Organisation)
        .join(Organisation, Organisation.id == AgentHandle.organisation_id)
        .where(
            AgentHandle.skeleton.in_(prefixes),
            AgentHandle.state.in_(("active", "previous")),
        )
        .order_by(AgentHandle.state, AgentHandle.handle)
    )
    if own_org is not None:
        query = query.where(AgentHandle.organisation_id != own_org)
    found = (await session.execute(query.limit(1))).first()
    return (found[0], found[1]) if found else None


async def _pending_count(session: AsyncSession, user_id: str) -> int:
    return (
        await session.scalar(
            select(func.count())
            .select_from(AgentHandle)
            .where(
                AgentHandle.owner_user_id == user_id,
                # Firm handles have their own limit of one per firm.
                AgentHandle.organisation_id.is_(None),
                _live_pending(),
            )
        )
        or 0
    )


async def current(session: AsyncSession, profile_id: str) -> AgentHandle | None:
    """The profile's active handle, else its pending one."""
    rows = (
        (
            await session.execute(
                select(AgentHandle).where(
                    AgentHandle.profile_id == profile_id,
                    AgentHandle.state.in_(("active", "pending")),
                )
            )
        )
        .scalars()
        .all()
    )
    return next((r for r in rows if r.state == "active"), None) or (rows[0] if rows else None)


async def _owned_by(row: AgentHandle, profile: LawyerProfile, session: AsyncSession) -> bool:
    """Whether a previous handle may be taken back by this profile's owner:
    the same profile, or another profile of the same firm or lawyer."""
    if row.profile_id == profile.id:
        return True
    other = await session.get(LawyerProfile, row.profile_id) if row.profile_id else None
    if other is None:
        return False
    if profile.organisation_id or other.organisation_id:
        return other.organisation_id == profile.organisation_id
    return other.owner_user_id == profile.owner_user_id


async def _available_among(
    session: AsyncSession, candidates: list[str], *, own_org: str | None = None
) -> list[str]:
    if not candidates:
        return []
    taken = set(
        (
            await session.execute(
                select(AgentHandle.skeleton).where(
                    AgentHandle.skeleton.in_([handles.skeleton(c) for c in candidates]), _holding()
                )
            )
        )
        .scalars()
        .all()
    )
    free = [c for c in candidates if handles.skeleton(c) not in taken]
    # Never suggest a handle inside another firm's prefix (Requirement 35.6).
    prefixes = {sk for c in free for sk in handles.prefix_skeletons(c)}
    if not prefixes:
        return free
    query = select(AgentHandle.skeleton).where(
        AgentHandle.skeleton.in_(prefixes),
        AgentHandle.organisation_id.is_not(None),
        AgentHandle.state.in_(("active", "previous")),
    )
    if own_org is not None:
        query = query.where(AgentHandle.organisation_id != own_org)
    owned = set((await session.execute(query)).scalars().all())
    return [c for c in free if not owned.intersection(handles.prefix_skeletons(c))]


async def suggest(
    session: AsyncSession,
    *,
    display_name: str,
    jurisdictions: list[str],
    practice_areas: list[str],
    around: str | None = None,
    limit: int = 4,
    own_org: str | None = None,
) -> list[str]:
    base = handles.suggestions(
        display_name, jurisdictions=jurisdictions, practice_areas=practice_areas
    )
    stems = ([around] if around else []) + base
    candidates: list[str] = []
    for stem in stems:
        candidates.append(stem)
        candidates.extend(handles.numbered(stem, n) for n in range(2, 6))
    seen: list[str] = []
    for c in candidates:
        try:
            c = handles.validate(c)
        except handles.HandleError:
            continue
        if c not in seen:
            seen.append(c)
    return (await _available_among(session, seen, own_org=own_org))[:limit]


async def check(
    session: AsyncSession,
    raw: str,
    *,
    user_id: str,
    profile: LawyerProfile | None = None,
    organisation: Organisation | None = None,
    account: bool = False,
) -> CheckResult:
    """Whether `raw` can be claimed: for a profile, for a firm (organisation),
    for the caller's own person handle (`account`, D54) or, with none of
    these, for a new agent of this account."""
    handle = handles.normalize(raw)
    own_org = organisation.id if organisation else (profile.organisation_id if profile else None)
    names: dict[str, Any] = dict(
        display_name=(
            profile.display_name if profile else organisation.name if organisation else handle
        ),
        jurisdictions=[j for j in (profile.jurisdictions.split(",") if profile else []) if j],
        practice_areas=[a for a in (profile.practice_areas.split(",") if profile else []) if a],
        own_org=own_org,
    )
    try:
        handle = handles.validate(raw)
    except handles.HandleError as exc:
        around = handles.slugify(handle) if exc.code == "invalid_format" else None
        return CheckResult(
            handle,
            False,
            exc.code,
            str(exc),
            suggestions=await suggest(session, around=around or None, **names),
        )
    holder = await _holder(session, handles.skeleton(handle))
    mine = holder is not None and (
        (profile is not None and holder.profile_id == profile.id)
        or (organisation is not None and holder.organisation_id == organisation.id)
        or (account and holder.account_user_id == user_id)
    )
    if holder is not None and not mine:
        if holder.state == "previous" and profile and await _owned_by(holder, profile, session):
            return CheckResult(handle, True)
        reason = "taken" if holder.handle == handle else "too_similar"
        message = (
            f"@{handle} is taken." if reason == "taken" else f"Too similar to @{holder.handle}."
        )
        if holder.state == "reserved":
            reason, message = "reserved", "This handle is reserved."
        return CheckResult(
            handle,
            False,
            reason,
            message,
            similar_to=holder.handle if reason != "reserved" else None,
            suggestions=await suggest(session, around=handle, **names),
        )
    firm = await _prefix_firm(session, handle, own_org=own_org)
    if firm is not None:
        refused = FirmPrefixTaken(handle, firm[0].handle, firm[1].name)
        return CheckResult(
            handle,
            False,
            "firm_prefix",
            refused.message,
            similar_to=firm[0].handle,
            suggestions=await suggest(session, **names),
        )
    if organisation is not None or account:
        return CheckResult(handle, True)
    owns_pending = profile is not None and any(
        r.state == "pending" for r in [await current(session, profile.id)] if r
    )
    published = profile is not None and profile.publication_state == "published"
    if (
        not published
        and not owns_pending
        and await _pending_count(session, user_id) >= MAX_PENDING_PER_ACCOUNT
    ):
        return CheckResult(
            handle,
            False,
            "limit_reached",
            f"You can hold {MAX_PENDING_PER_ACCOUNT} handles for unpublished agents at a time.",
        )
    return CheckResult(handle, True)


async def _put(
    session: AsyncSession,
    *,
    handle: str,
    profile: LawyerProfile,
    user_id: str,
    state: str,
    expires_at: datetime | None,
) -> AgentHandle:
    """Point `handle` at `profile` in `state`, reusing a released (or the
    owner's own previous) row with the same text. Raises IntegrityError when
    the skeleton is held by someone else."""
    row = await session.get(AgentHandle, handle, populate_existing=True)
    if row is None:
        row = AgentHandle(
            handle=handle,
            skeleton=handles.skeleton(handle),
            profile_id=profile.id,
            owner_user_id=user_id,
            state=state,
            expires_at=expires_at,
        )
        session.add(row)
    elif row.state == "released" or (
        row.state == "previous" and await _owned_by(row, profile, session)
    ):
        row.profile_id, row.organisation_id, row.owner_user_id = profile.id, None, user_id
        row.state, row.expires_at = state, expires_at
        row.revision += 1
    else:
        raise HandleTaken(handle, row.handle)
    await session.flush()
    return row


async def claim(
    session: AsyncSession, profile: LawyerProfile, raw: str, *, user_id: str
) -> AgentHandle:
    """Claim (draft agent) or rename (published agent). The caller has already
    checked the person's permission on the profile and locked it."""
    handle = handles.validate(raw)
    mine = await current(session, profile.id)
    if mine is not None and mine.handle == handle:
        return mine
    skeleton = handles.skeleton(handle)
    await _lock_prefixes(session, handles.prefix_skeletons(handle))
    firm = await _prefix_firm(session, handle, own_org=profile.organisation_id)
    if firm is not None:
        raise FirmPrefixTaken(handle, firm[0].handle, firm[1].name)
    await _release_expired(session, skeleton)
    try:
        async with session.begin_nested():
            if mine is not None and mine.state == "active":
                renamed = await session.execute(
                    update(LawyerProfile)
                    .where(
                        LawyerProfile.id == profile.id,
                        or_(
                            LawyerProfile.handle_renamed_at.is_(None),
                            LawyerProfile.handle_renamed_at
                            < func.now() - timedelta(days=RENAME_COOLDOWN_DAYS),
                        ),
                    )
                    .values(handle_renamed_at=func.now())
                    .execution_options(synchronize_session=False)
                )
                if cast(CursorResult[Any], renamed).rowcount != 1:
                    raise RenameTooSoon()
                mine.state = "previous"
                mine.revision += 1
                await session.flush()
                row = await _put(
                    session,
                    handle=handle,
                    profile=profile,
                    user_id=user_id,
                    state="active",
                    expires_at=None,
                )
            else:
                if (
                    mine is None
                    and await _pending_count(session, user_id) >= MAX_PENDING_PER_ACCOUNT
                ):
                    raise PendingLimit()
                if mine is not None:
                    # A draft's pending handle is given up at once (section 6).
                    mine.state, mine.expires_at = "released", None
                    mine.revision += 1
                    await session.flush()
                row = await _put(
                    session,
                    handle=handle,
                    profile=profile,
                    user_id=user_id,
                    state="pending",
                    expires_at=await _now(session) + timedelta(days=PENDING_DAYS),
                )
    except IntegrityError:
        holder = await _holder(session, skeleton)
        raise HandleTaken(handle, holder.handle if holder else None) from None
    return row


async def reserve_suggested(
    session: AsyncSession, profile: LawyerProfile, *, user_id: str
) -> AgentHandle | None:
    """Give a new profile a pending suggested handle, which the owner can change
    freely until publishing. None when the account holds too many already."""
    if await _pending_count(session, user_id) >= MAX_PENDING_PER_ACCOUNT:
        return None
    candidates = await suggest(
        session,
        display_name=profile.display_name,
        limit=8,
        jurisdictions=[j for j in profile.jurisdictions.split(",") if j],
        practice_areas=[a for a in profile.practice_areas.split(",") if a],
        own_org=profile.organisation_id,
    )
    for candidate in candidates or ["agent-" + profile.id[:8].lower()]:
        try:
            return await claim(session, profile, candidate, user_id=user_id)
        except (HandleTaken, handles.HandleError):
            continue
    return None


class HandleRequired(Exception):
    pass


async def activate_for_publish(session: AsyncSession, profile: LawyerProfile) -> AgentHandle:
    """Publishing needs a handle; a pending one becomes active in the same
    transaction as the publication. The firm's pending handle becomes active
    with its first published agent (Requirement 34.5)."""
    mine = await current(session, profile.id)
    if mine is None:
        raise HandleRequired()
    if mine.state == "pending":
        mine.state, mine.expires_at = "active", None
        mine.revision += 1
        await session.flush()
    if profile.organisation_id:
        await _activate_firm(session, profile.organisation_id)
    return mine


# ---------------------------------------------------------------- firm handles


async def firm_current(session: AsyncSession, organisation_id: str) -> AgentHandle | None:
    """The firm's active handle, else its pending one if still held."""
    rows = (
        (
            await session.execute(
                select(AgentHandle).where(
                    AgentHandle.organisation_id == organisation_id,
                    or_(AgentHandle.state == "active", _live_pending()),
                )
            )
        )
        .scalars()
        .all()
    )
    return next((r for r in rows if r.state == "active"), None) or (rows[0] if rows else None)


async def firm_listed_agents(session: AsyncSession, organisation_id: str) -> list[LawyerProfile]:
    """The firm's Listed agents, by name (Requirement 11)."""
    from app.services import professional_service as prof_svc

    profiles = (
        (
            await session.execute(
                select(LawyerProfile)
                .where(
                    LawyerProfile.organisation_id == organisation_id,
                    LawyerProfile.publication_state == "published",
                )
                .order_by(LawyerProfile.display_name, LawyerProfile.id)
            )
        )
        .scalars()
        .all()
    )
    return [p for p in profiles if await prof_svc.is_listed(session, p)]


async def _put_firm(
    session: AsyncSession,
    *,
    handle: str,
    organisation: Organisation,
    user_id: str,
    state: str,
    expires_at: datetime | None,
) -> AgentHandle:
    row = await session.get(AgentHandle, handle, populate_existing=True)
    if row is None:
        row = AgentHandle(
            handle=handle,
            skeleton=handles.skeleton(handle),
            organisation_id=organisation.id,
            owner_user_id=user_id,
            state=state,
            expires_at=expires_at,
        )
        session.add(row)
    elif row.state == "released" or (
        row.state == "previous" and row.organisation_id == organisation.id
    ):
        row.profile_id, row.organisation_id, row.owner_user_id = None, organisation.id, user_id
        row.state, row.expires_at = state, expires_at
        row.revision += 1
    else:
        raise HandleTaken(handle, row.handle)
    await session.flush()
    return row


async def claim_firm(
    session: AsyncSession, organisation: Organisation, raw: str, *, user_id: str
) -> AgentHandle:
    """Claim or rename a firm's own handle (Requirement 34). The caller has
    checked `manage_team` and locked the organisation."""
    handle = handles.validate(raw)
    mine = await firm_current(session, organisation.id)
    if mine is not None and mine.handle == handle:
        return mine
    skeleton = handles.skeleton(handle)
    await _lock_prefixes(session, [skeleton, *handles.prefix_skeletons(handle)])
    firm = await _prefix_firm(session, handle, own_org=organisation.id)
    if firm is not None:
        raise FirmPrefixTaken(handle, firm[0].handle, firm[1].name)
    await _release_expired(session, skeleton)
    await session.execute(
        update(AgentHandle)
        .where(
            AgentHandle.organisation_id == organisation.id,
            AgentHandle.state == "pending",
            ~_live_pending(),
        )
        .values(state="released", expires_at=None, revision=AgentHandle.revision + 1)
    )
    listed = bool(await firm_listed_agents(session, organisation.id))
    try:
        async with session.begin_nested():
            if mine is not None and mine.state == "active":
                renamed = await session.execute(
                    update(Organisation)
                    .where(
                        Organisation.id == organisation.id,
                        or_(
                            Organisation.handle_renamed_at.is_(None),
                            Organisation.handle_renamed_at
                            < func.now() - timedelta(days=RENAME_COOLDOWN_DAYS),
                        ),
                    )
                    .values(handle_renamed_at=func.now())
                    .execution_options(synchronize_session=False)
                )
                if cast(CursorResult[Any], renamed).rowcount != 1:
                    raise RenameTooSoon()
                mine.state = "previous"
                mine.revision += 1
                await session.flush()
                row = await _put_firm(
                    session, handle=handle, organisation=organisation, user_id=user_id,
                    state="active", expires_at=None,
                )
            else:
                if mine is not None:
                    # An unpublished firm's pending handle is given up at once.
                    mine.state, mine.expires_at = "released", None
                    mine.revision += 1
                    await session.flush()
                expires = None if listed else await _now(session) + timedelta(days=PENDING_DAYS)
                row = await _put_firm(
                    session, handle=handle, organisation=organisation, user_id=user_id,
                    state="active" if listed else "pending", expires_at=expires,
                )
    except IntegrityError:
        holder = await _holder(session, skeleton)
        raise HandleTaken(handle, holder.handle if holder else None) from None
    organisation.handle_revision += 1
    await session.flush()
    return row


async def _activate_firm(session: AsyncSession, organisation_id: str) -> None:
    organisation = await session.get(Organisation, organisation_id, with_for_update=True,
                                     populate_existing=True)
    if organisation is None:
        return
    row = (
        await session.execute(
            select(AgentHandle).where(
                AgentHandle.organisation_id == organisation_id, _live_pending()
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return
    await _lock_prefixes(session, [row.skeleton])
    organisation.handle_revision += 1
    row.state, row.expires_at = "active", None
    row.revision += 1
    await session.flush()


async def firm_handles(session: AsyncSession, organisation_ids: list[str]) -> dict[str, str]:
    """organisation_id -> active firm handle."""
    if not organisation_ids:
        return {}
    rows = (
        await session.execute(
            select(AgentHandle.organisation_id, AgentHandle.handle).where(
                AgentHandle.organisation_id.in_(set(organisation_ids)),
                AgentHandle.state == "active",
            )
        )
    ).all()
    return {org_id: handle for org_id, handle in rows if org_id}


# --------------------------------------------------------------- person handles
#
# Every account has a private handle of its own (D54, identity-and-organisations
# Requirement 22). It is a row naming `account_user_id`, active or previous,
# never pending, in the same skeleton index as agent and firm handles.
# `resolve` returns nothing for such a row, so nobody can look it up.

AUTOMATIC_TRIES = 12


async def taken_message(session: AsyncSession, handle: str, similar_to: str | None) -> str:
    """What to say when `handle` is held. Names the look-alike only when it is
    a public agent or firm handle, never a person's private one."""
    if similar_to in (None, handle):
        return f"@{handle} is taken."
    holder = await session.get(AgentHandle, similar_to)
    if holder is None or holder.account_user_id is not None:
        return "Too similar to a handle that is taken."
    return f"Too similar to @{similar_to}."


async def hide_private_holder(session: AsyncSession, result: CheckResult) -> CheckResult:
    """Drop `similar_to` from a check result when it is a person's handle."""
    if result.similar_to is None or result.reason not in ("taken", "too_similar"):
        return result
    holder = await session.get(AgentHandle, result.similar_to)
    if holder is not None and holder.account_user_id is not None:
        result.similar_to = None
        result.message = (
            "That handle is taken." if result.reason == "taken"
            else "Too similar to a handle that is taken."
        )
    return result


async def person_current(session: AsyncSession, user_id: str) -> AgentHandle | None:
    """The person's own active handle."""
    return (
        await session.execute(
            select(AgentHandle).where(
                AgentHandle.account_user_id == user_id, AgentHandle.state == "active"
            )
        )
    ).scalar_one_or_none()


async def _lock_user(session: AsyncSession, user_id: str) -> None:
    """Serialise handle writes for one account. Released at commit."""
    await session.execute(select(User.id).where(User.id == user_id).with_for_update())


async def _put_person(session: AsyncSession, *, handle: str, user_id: str) -> AgentHandle:
    """Make `handle` the person's active handle, reusing a released row or one
    of their own previous ones. Raises IntegrityError when the skeleton is held
    by someone else."""
    row = await session.get(AgentHandle, handle, populate_existing=True)
    if row is None:
        row = AgentHandle(
            handle=handle,
            skeleton=handles.skeleton(handle),
            account_user_id=user_id,
            owner_user_id=user_id,
            state="active",
            expires_at=None,
        )
        session.add(row)
    elif row.state == "released" or (row.state == "previous" and row.account_user_id == user_id):
        row.profile_id, row.organisation_id = None, None
        row.account_user_id, row.owner_user_id = user_id, user_id
        row.state, row.expires_at = "active", None
        row.revision += 1
    else:
        raise HandleTaken(handle, row.handle)
    await session.flush()
    return row


async def ensure_person_handle(session: AsyncSession, user: User) -> AgentHandle | None:
    """The person's handle, giving them an automatic one on first use: two
    plain words and a number, never their name. None for a guest."""
    if user.is_guest:
        return None
    mine = await person_current(session, user.id)
    if mine is not None:
        return mine
    await _lock_user(session, user.id)
    mine = await person_current(session, user.id)
    if mine is not None:
        return mine
    for _ in range(AUTOMATIC_TRIES):
        try:
            handle = handles.validate(handle_words.candidate())
        except handles.HandleError:
            continue
        await _lock_prefixes(session, handles.prefix_skeletons(handle))
        if await _prefix_firm(session, handle, own_org=None) is not None:
            continue
        await _release_expired(session, handles.skeleton(handle))
        try:
            async with session.begin_nested():
                return await _put_person(session, handle=handle, user_id=user.id)
        except (IntegrityError, HandleTaken):
            continue
    raise RuntimeError("no free automatic handle after several tries")


async def claim_person(session: AsyncSession, user: User, raw: str) -> AgentHandle:
    """Change the person's own handle. Takes effect at once; the old one stays
    theirs as `previous`. The first change is free, then once every 30 days."""
    handle = handles.validate(raw)
    await _lock_user(session, user.id)
    mine = await person_current(session, user.id)
    if mine is not None and mine.handle == handle:
        return mine
    skeleton = handles.skeleton(handle)
    await _lock_prefixes(session, handles.prefix_skeletons(handle))
    firm = await _prefix_firm(session, handle, own_org=None)
    if firm is not None:
        raise FirmPrefixTaken(handle, firm[0].handle, firm[1].name)
    await _release_expired(session, skeleton)
    try:
        async with session.begin_nested():
            if mine is not None:
                renamed = await session.execute(
                    update(User)
                    .where(
                        User.id == user.id,
                        or_(
                            User.handle_renamed_at.is_(None),
                            User.handle_renamed_at
                            < func.now() - timedelta(days=RENAME_COOLDOWN_DAYS),
                        ),
                    )
                    .values(handle_renamed_at=func.now())
                    .execution_options(synchronize_session=False)
                )
                if cast(CursorResult[Any], renamed).rowcount != 1:
                    raise RenameTooSoon()
                mine.state = "previous"
                mine.revision += 1
                await session.flush()
            row = await _put_person(session, handle=handle, user_id=user.id)
    except IntegrityError:
        holder = await _holder(session, skeleton)
        raise HandleTaken(handle, holder.handle if holder else None) from None
    return row


# ------------------------------------------------------------------ resolution


@dataclass
class Resolution:
    handle: str
    status: str  # active | moved | unavailable
    profile: LawyerProfile | None = None
    moved_to: str | None = None
    # "agent", or "firm" for a firm handle or a verified domain.
    kind: str = "agent"
    organisation: Organisation | None = None
    firm_handle: str | None = None
    agents: list[LawyerProfile] = field(default_factory=list)


async def _resolve_firm(
    session: AsyncSession, handle: str, organisation: Organisation, *, moved: bool
) -> Resolution | None:
    """A firm resolves only while it is active and has a Listed agent, so a
    firm handle never names a firm that has nothing live."""
    if organisation.status != "active":
        return None
    agents = await firm_listed_agents(session, organisation.id)
    if not agents:
        return None
    live = await firm_current(session, organisation.id)
    now_handle = live.handle if live and live.state == "active" else None
    return Resolution(
        handle,
        "moved" if moved else "active",
        moved_to=now_handle if moved else None,
        kind="firm",
        organisation=organisation,
        firm_handle=now_handle,
        agents=agents,
    )


async def resolve(
    session: AsyncSession, raw: str, *, team_profile_ids: set[str]
) -> Resolution | None:
    """What a handle names now, for a signed-in person or a public page. None
    means "no such handle": released, reserved, unknown, someone else's
    draft, a pending firm handle or a domain that is not verified."""
    from app.services import firm_domains

    handle = handles.normalize(raw)
    if "." in handle:
        organisation = await firm_domains.firm_for_domain(session, handle)
        if organisation is None:
            return None
        return await _resolve_firm(session, handle, organisation, moved=False)
    row = await session.get(AgentHandle, handle)
    if row is None or row.state in ("released", "reserved"):
        return None
    if row.organisation_id is not None:
        if row.state not in ("active", "previous"):
            return None
        organisation = await session.get(Organisation, row.organisation_id)
        if organisation is None:
            return None
        return await _resolve_firm(session, handle, organisation, moved=row.state == "previous")
    if row.profile_id is None:
        # A person's own handle (D54) never resolves, even for its owner.
        return None
    profile = await session.get(LawyerProfile, row.profile_id)
    if profile is None:
        return None
    if row.state == "pending":
        return Resolution(handle, "active", profile) if profile.id in team_profile_ids else None
    now_handle: str | None = handle
    if row.state == "previous":
        live = await current(session, profile.id)
        now_handle = live.handle if live and live.state == "active" else None
    from app.services import professional_service as prof_svc

    listed = await prof_svc.is_listed(session, profile)
    if not listed and profile.id not in team_profile_ids:
        return Resolution(handle, "unavailable")
    if row.state == "previous":
        return Resolution(handle, "moved", profile, moved_to=now_handle)
    return Resolution(handle, "active", profile)


async def active_by_agent(session: AsyncSession, agent_ids: list[str]) -> dict[str, str]:
    """agent_id -> active handle, for showing beside display names."""
    if not agent_ids:
        return {}
    rows = (
        await session.execute(
            select(LawyerProfile.agent_id, AgentHandle.handle)
            .join(AgentHandle, AgentHandle.profile_id == LawyerProfile.id)
            .where(LawyerProfile.agent_id.in_(set(agent_ids)), AgentHandle.state == "active")
        )
    ).all()
    return {agent_id: handle for agent_id, handle in rows}
