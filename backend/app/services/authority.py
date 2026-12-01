"""Who may act for an agent, organisation, or principal (R16/R17, Finding 11).

An individual lawyer agent is controlled by its owning user. A firm agent or
organisation principal is controlled by active members of an ACTIVE
organisation who hold the required permission; membership alone grants nothing,
and an inactive or suspended organisation is always refused.

Also provides the single canonical parser and formatter for principal keys
(`user:<id>`, `organisation:<id>`, and legacy short alias `org:<id>`) and
comma-separated membership permission strings.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import AgentIdentity, Membership, Organisation

PROFESSIONAL_TYPES = ("lawyer", "firm")
PERM_REVIEW = "review"
PERM_PUBLISH = "publish"
PERM_EDIT = "edit"
PERM_CONNECT = "connect"
PERM_MANAGE_BUDGET = "manage_budget"
PERM_MANAGE_TEAM = "manage_team"
PERM_SCREEN = "conflict_screen"

PRINCIPAL_USER: Literal["user"] = "user"
PRINCIPAL_ORGANISATION: Literal["organisation"] = "organisation"


@dataclass(frozen=True)
class ParsedPrincipal:
    """Normalized principal reference parsed from `user:`, `organisation:`, or `org:`."""

    kind: Literal["user", "organisation"]
    id: str

    def format(self, *, short_org: bool = False) -> str:
        if self.kind == PRINCIPAL_USER:
            return format_user_principal(self.id)
        return format_org_principal(self.id, short=short_org)


def parse_permissions(raw: str | None) -> frozenset[str]:
    """Parse a comma-separated membership permissions string into a normalized frozenset."""
    if not raw:
        return frozenset()
    return frozenset(p.strip() for p in raw.split(",") if p.strip())


def has_permission(raw: str | None, permission: str) -> bool:
    """True if `permission` is present in `raw`."""
    return permission in parse_permissions(raw)


def has_any_permission(raw: str | None, permissions: Iterable[str]) -> bool:
    """True if any permission in `permissions` is present in `raw`."""
    return bool(parse_permissions(raw).intersection(permissions))


def format_user_principal(user_id: str) -> str:
    """Format a user principal key (`user:<id>`)."""
    return f"user:{user_id}"


def format_org_principal(organisation_id: str, *, short: bool = False) -> str:
    """Format an organisation principal key (`organisation:<id>`, or `org:<id>` when short=True)."""
    prefix = "org" if short else "organisation"
    return f"{prefix}:{organisation_id}"


def parse_principal_key(key: str | None) -> ParsedPrincipal | None:
    """Parse `user:<id>`, `organisation:<id>`, or `org:<id>` into a `ParsedPrincipal`."""
    if not key or not isinstance(key, str):
        return None
    cleaned = key.strip()
    if ":" not in cleaned:
        return None
    prefix, raw_id = cleaned.split(":", 1)
    ident = raw_id.strip()
    if not ident:
        return None
    if prefix == "user":
        return ParsedPrincipal(kind=PRINCIPAL_USER, id=ident)
    if prefix in ("organisation", "org"):
        return ParsedPrincipal(kind=PRINCIPAL_ORGANISATION, id=ident)
    return None


def normalize_principal_key(
    key: str | None,
    *,
    org_prefix: Literal["organisation", "org"] = "organisation",
) -> str | None:
    """Normalize any valid principal key to canonical `user:<id>` or `<org_prefix>:<id>`."""
    parsed = parse_principal_key(key)
    if parsed is None:
        return None
    return parsed.format(short_org=(org_prefix == "org"))


def principal_keys_match(first: str | None, second: str | None) -> bool:
    """True if two principal keys name the same user or org (`org:` and `organisation:` match)."""
    p1 = parse_principal_key(first)
    p2 = parse_principal_key(second)
    return p1 is not None and p1 == p2


async def active_org_membership(
    session: AsyncSession,
    user_id: str,
    organisation_id: str,
    *,
    required_permissions: Iterable[str] | None = None,
    lock: bool = False,
) -> tuple[Organisation, Membership] | None:
    """Return `(Organisation, Membership)` iff the org is active, the user is an active member,
    and (when `required_permissions` is provided) the member holds at least one of them.
    """
    organisation_query = select(Organisation).where(Organisation.id == organisation_id)
    if lock:
        organisation_query = organisation_query.with_for_update(read=True)
    organisation = (
        await session.execute(organisation_query.execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if organisation is None or organisation.status != "active":
        return None

    query_membership = select(Membership).where(
        Membership.user_id == user_id,
        Membership.organisation_id == organisation_id,
        Membership.status == "active",
    )
    if lock:
        query_membership = query_membership.with_for_update(read=True)
    membership = (
        await session.execute(query_membership.execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if membership is None:
        return None

    if required_permissions is not None and not has_any_permission(
        membership.permissions, required_permissions
    ):
        return None
    return organisation, membership


async def can_act_for_org(
    session: AsyncSession,
    user_id: str,
    organisation_id: str,
    permissions: str | Iterable[str] | None = None,
    *,
    lock: bool = False,
) -> bool:
    """True iff `user_id` is an active member of active `organisation_id` with required perms."""
    required = (permissions,) if isinstance(permissions, str) else permissions
    return (
        await active_org_membership(
            session,
            user_id,
            organisation_id,
            required_permissions=required,
            lock=lock,
        )
    ) is not None


async def can_act_for_principal(
    session: AsyncSession,
    user_id: str,
    principal_key: str,
    *,
    permissions: Iterable[str] = (PERM_REVIEW, PERM_EDIT, PERM_PUBLISH),
    lock: bool = False,
) -> bool:
    """True iff `user_id` may act for `principal_key` (`user:`, `organisation:`, or `org:`).

    For organisation principals, requires BOTH an active organisation AND an
    active membership holding at least one of `permissions`.
    """
    parsed = parse_principal_key(principal_key)
    if parsed is None:
        return False
    if parsed.kind == PRINCIPAL_USER:
        return parsed.id == user_id
    return await can_act_for_org(
        session,
        user_id,
        parsed.id,
        permissions,
        lock=lock,
    )


async def can_act_for_agent(
    session: AsyncSession,
    user_id: str,
    agent: AgentIdentity,
    permission: str,
    *,
    lock: bool = False,
) -> bool:
    if lock:
        query = select(AgentIdentity).where(AgentIdentity.id == agent.id).with_for_update(read=True)
        current = (
            await session.execute(query.execution_options(populate_existing=True))
        ).scalar_one_or_none()
        if current is None:
            return False
        agent = current
    if agent.status != "active" or agent.agent_type not in PROFESSIONAL_TYPES:
        return False
    if agent.owner_user_id is not None:
        return agent.owner_user_id == user_id
    if agent.owner_org_id is None:
        return False
    return await can_act_for_org(
        session,
        user_id,
        agent.owner_org_id,
        permission,
        lock=lock,
    )


async def agents_user_can_act_for(
    session: AsyncSession, user_id: str, permission: str
) -> list[str]:
    """Professional agent ids this user may act for with `permission`."""
    own = (
        await session.execute(
            select(AgentIdentity.id).where(
                AgentIdentity.owner_user_id == user_id,
                AgentIdentity.agent_type.in_(PROFESSIONAL_TYPES),
                AgentIdentity.status == "active",
            )
        )
    ).scalars().all()
    memberships = (
        await session.execute(
            select(Membership).where(
                Membership.user_id == user_id, Membership.status == "active"
            )
        )
    ).scalars().all()
    org_ids = [
        m.organisation_id for m in memberships
        if has_permission(m.permissions, permission)
    ]
    org_agents: list[str] = []
    if org_ids:
        org_agents = list((
            await session.execute(
                select(AgentIdentity.id).join(
                    Organisation, Organisation.id == AgentIdentity.owner_org_id,
                ).where(
                    Organisation.status == "active",
                    AgentIdentity.owner_org_id.in_(org_ids),
                    AgentIdentity.agent_type.in_(PROFESSIONAL_TYPES),
                    AgentIdentity.status == "active",
                )
            )
        ).scalars().all())
    return list(own) + org_agents
