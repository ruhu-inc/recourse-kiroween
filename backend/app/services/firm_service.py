"""Explicit team permissions; configuration access never grants matter access."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import Membership, Organisation, User
from app.services.authority import PERM_MANAGE_TEAM, has_permission
from app.services.professional_service import OwnershipError, PublicationError

PERMISSIONS = frozenset(
    {"edit", "publish", "review", "intake", "connect", "manage_budget", "manage_team",
     "conflict_screen"}
)
# The Admin role in Team. "intake" stays reserved and is never granted by default.
ADMIN_PERMISSIONS = PERMISSIONS - {"intake"}


async def member_access(
    session: AsyncSession,
    organisation_id: str,
    user_id: str,
    *,
    manage: bool = False,
) -> Membership:
    # All team writes and permission-sensitive reads serialize on the organisation.
    org = (
        await session.execute(
            select(Organisation)
            .where(
                Organisation.id == organisation_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    member = (
        await session.execute(
            select(Membership)
            .where(
                Membership.organisation_id == organisation_id,
                Membership.user_id == user_id,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if (
        org is None
        or org.status != "active"
        or member is None
        or member.status != "active"
        or (manage and not has_permission(member.permissions, PERM_MANAGE_TEAM))
    ):
        raise OwnershipError("firm not accessible")
    return member


async def create(session: AsyncSession, *, user_id: str, name: str) -> Organisation:
    org = Organisation(name=name, org_type="firm")
    session.add(org)
    await session.flush()
    # The person who sets up a practice is its first administrator and its first
    # reviewer: a one-person practice must be able to publish, review replies,
    # clear conflict checks (never their own requests; the screening service
    # refuses self-screening), refer matters and see its budget. They can hand
    # any of these to colleagues later in Team.
    session.add(
        Membership(
            user_id=user_id,
            organisation_id=org.id,
            role="founder",
            permissions=",".join(sorted(ADMIN_PERMISSIONS)),
            status="active",
        )
    )
    await session.commit()
    return org


async def set_member(
    session: AsyncSession,
    *,
    organisation_id: str,
    actor_id: str,
    user_id: str,
    permissions: list[str],
    active: bool,
    expected_revision: int,
) -> Membership:
    await member_access(session, organisation_id, actor_id, manage=True)
    if not set(permissions) <= PERMISSIONS or len(set(permissions)) != len(permissions):
        raise PublicationError("unknown or duplicate team permission")
    if await session.get(User, user_id) is None:
        raise PublicationError("the colleague must sign in and share their Recourse member ID")
    member = (
        await session.execute(
            select(Membership)
            .where(
                Membership.organisation_id == organisation_id,
                Membership.user_id == user_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if (member.revision if member else 0) != expected_revision:
        raise PublicationError("team membership changed; reload before saving")
    if member is not None and (not active or "manage_team" not in permissions):
        others = (
            (
                await session.execute(
                    select(Membership).where(
                        Membership.organisation_id == organisation_id,
                        Membership.user_id != user_id,
                        Membership.status == "active",
                    )
                )
            )
            .scalars()
            .all()
        )
        if not any(has_permission(m.permissions, PERM_MANAGE_TEAM) for m in others):
            raise PublicationError("keep at least one active team manager")
    if member is None:
        member = Membership(user_id=user_id, organisation_id=organisation_id, role="staff")
        session.add(member)
        member.revision = 1
    else:
        member.revision += 1
    member.permissions = ",".join(sorted(permissions))
    member.status = "active" if active else "inactive"
    await session.commit()
    return member
