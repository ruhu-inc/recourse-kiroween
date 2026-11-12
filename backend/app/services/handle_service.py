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

from sqlalchemy import ColumnElement, CursorResult, and_, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.professional import (
    AgentHandle,
    LawyerProfile,
    Verification,
)
from app.services import handles

PENDING_DAYS = 30
RENAME_COOLDOWN_DAYS = 30
MAX_PENDING_PER_ACCOUNT = 3


class HandleTaken(Exception):
    def __init__(self, handle: str, similar_to: str | None) -> None:
        super().__init__(handle)
        self.handle = handle
        self.similar_to = similar_to  # the existing handle it collides with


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


async def _pending_count(session: AsyncSession, user_id: str) -> int:
    return (
        await session.scalar(
            select(func.count())
            .select_from(AgentHandle)
            .where(AgentHandle.owner_user_id == user_id, _live_pending())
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


async def _available_among(session: AsyncSession, candidates: list[str]) -> list[str]:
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
    return [c for c in candidates if handles.skeleton(c) not in taken]


async def suggest(
    session: AsyncSession,
    *,
    display_name: str,
    jurisdictions: list[str],
    practice_areas: list[str],
    around: str | None = None,
    limit: int = 4,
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
    return (await _available_among(session, seen))[:limit]


async def check(
    session: AsyncSession, raw: str, *, user_id: str, profile: LawyerProfile | None = None
) -> CheckResult:
    handle = handles.normalize(raw)
    names: dict[str, Any] = dict(
        display_name=profile.display_name if profile else handle,
        jurisdictions=[j for j in (profile.jurisdictions.split(",") if profile else []) if j],
        practice_areas=[a for a in (profile.practice_areas.split(",") if profile else []) if a],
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
    if holder is not None and not (profile and holder.profile_id == profile.id):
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
        row.profile_id, row.owner_user_id = profile.id, user_id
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
    transaction as the publication."""
    mine = await current(session, profile.id)
    if mine is None:
        raise HandleRequired()
    if mine.state == "pending":
        mine.state, mine.expires_at = "active", None
        mine.revision += 1
        await session.flush()
    return mine


@dataclass
class Resolution:
    handle: str
    status: str  # active | moved | unavailable
    profile: LawyerProfile | None = None
    moved_to: str | None = None


async def resolve(
    session: AsyncSession, raw: str, *, team_profile_ids: set[str]
) -> Resolution | None:
    """What a handle names now, for a signed-in person. None means "no such
    handle" (released, reserved, unknown, or someone else's draft)."""
    handle = handles.normalize(raw)
    row = await session.get(AgentHandle, handle)
    if row is None or row.profile_id is None or row.state in ("released", "reserved"):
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

    listed = profile.publication_state == "published" and await prof_svc.is_verified(
        session, profile.id
    )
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
