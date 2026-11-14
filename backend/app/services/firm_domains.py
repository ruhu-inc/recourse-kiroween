"""Domains a firm has shown it controls (professional-presence Requirement 37).

A firm adds a domain and publishes a DNS TXT record `_recourse.<domain>` with
the value `recourse-domain=<token>`. A check that finds that exact value marks
the domain verified; a unique index lets only one firm hold a verified domain.
The worker rechecks verified domains every 7 days and lapses one after three
failed checks in a row, a day apart.

The DNS lookup never runs while the firm's row lock is held: the caller checks
access, reads what to look up, commits, looks it up, then locks again and
applies the answer to the row as it is then.
"""

from __future__ import annotations

import ipaddress
import re
import secrets
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import cast
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import Organisation
from app.models.professional import FirmDomain

RECORD_PREFIX = "_recourse"
VALUE_PREFIX = "recourse-domain="
MAX_DOMAINS_PER_FIRM = 3
RECHECK_DAYS = 7
RETRY_DAYS = 1
MAX_FAILED_CHECKS = 3
LOOKUP_SECONDS = 5.0
_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")

# Result codes kept in `last_result`; the app turns them into words.
MATCHED = "matched"
NO_RECORD = "no_record"
WRONG_VALUE = "wrong_value"
DNS_UNREACHABLE = "dns_unreachable"
TAKEN = "taken"


class DomainError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class DomainLimit(Exception):
    pass


class DomainExists(Exception):
    pass


class DomainTaken(Exception):
    """Another firm holds this domain verified."""


class LookupFailed(Exception):
    """DNS could not be reached or did not answer in time."""


Lookup = Callable[[str], Awaitable[list[str]]]


def normalize_domain(raw: str) -> str:
    """A domain in canonical ASCII form, or DomainError(invalid_domain).

    Accepts what people paste: a leading @, a scheme, a path or a trailing dot.
    """
    value = raw.strip().lower()
    if value.startswith("@"):
        value = value[1:]
    if "://" in value:
        value = urlsplit(value).hostname or ""
    value = value.split("/")[0].split("?")[0]
    if value.endswith("."):
        value = value[:-1]
    try:
        ipaddress.ip_address(value.strip("[]"))
    except ValueError:
        pass
    else:
        raise DomainError("invalid_domain", "Use a domain name, not an IP address.")
    try:
        value = value.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise DomainError("invalid_domain", "This isn't a domain name.") from exc
    labels = value.split(".")
    if len(labels) < 2:
        raise DomainError("invalid_domain", "Use a full domain such as okafor.law.")
    if len(value) > 253 or not all(_LABEL.fullmatch(label) for label in labels):
        raise DomainError("invalid_domain", "This isn't a domain name.")
    if labels[-1].isdigit():
        raise DomainError("invalid_domain", "This isn't a domain name.")
    return value


def record_name(domain: str) -> str:
    return f"{RECORD_PREFIX}.{domain}"


def record_value(token: str) -> str:
    return VALUE_PREFIX + token


async def lookup_txt(name: str) -> list[str]:
    """The TXT values at `name`; [] when there are none. LookupFailed when DNS
    cannot answer in time. Tests replace this function."""
    import dns.asyncresolver
    import dns.exception
    import dns.resolver

    resolver = dns.asyncresolver.Resolver()
    resolver.lifetime = LOOKUP_SECONDS
    try:
        answer = await resolver.resolve(name, "TXT")
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return []
    except (dns.exception.Timeout, dns.resolver.NoNameservers) as exc:
        raise LookupFailed(str(exc)) from exc
    except dns.exception.DNSException as exc:
        raise LookupFailed(str(exc)) from exc
    values = []
    for record in answer:
        strings = cast(tuple[bytes, ...], getattr(record, "strings", ()))
        values.append(b"".join(strings).decode("utf-8", "replace"))
    return values


async def _outcome(domain: str, token: str, lookup: Lookup) -> str:
    try:
        values = await lookup(record_name(domain))
    except LookupFailed:
        return DNS_UNREACHABLE
    if not values:
        return NO_RECORD
    if record_value(token) in (v.strip() for v in values):
        return MATCHED
    return WRONG_VALUE


async def _now(session: AsyncSession) -> datetime:
    return cast(datetime, await session.scalar(select(func.now())))


async def listing(session: AsyncSession, organisation_id: str) -> list[FirmDomain]:
    return list(
        (
            await session.execute(
                select(FirmDomain)
                .where(FirmDomain.organisation_id == organisation_id, FirmDomain.state != "removed")
                .order_by(FirmDomain.created_at, FirmDomain.id)
            )
        )
        .scalars()
        .all()
    )


async def add(
    session: AsyncSession, organisation: Organisation, raw: str, *, user_id: str
) -> FirmDomain:
    """Add a pending domain. The caller holds the firm's lock (member_access)."""
    domain = normalize_domain(raw)
    current = await listing(session, organisation.id)
    if any(d.domain == domain for d in current):
        raise DomainExists()
    if len(current) >= MAX_DOMAINS_PER_FIRM:
        raise DomainLimit()
    row = FirmDomain(
        organisation_id=organisation.id,
        domain=domain,
        token=secrets.token_hex(16),
        state="pending",
        failed_checks=0,
        created_by_user_id=user_id,
    )
    session.add(row)
    await session.flush()
    return row


async def get(session: AsyncSession, organisation_id: str, domain_id: str) -> FirmDomain | None:
    row = await session.get(FirmDomain, domain_id, populate_existing=True)
    if row is None or row.organisation_id != organisation_id or row.state == "removed":
        return None
    return row


async def look_up(domain: str, token: str, lookup: Lookup | None = None) -> str:
    """Run the DNS check and return its result code. Call it with no
    transaction open, so no lock is held while DNS answers."""
    return await _outcome(domain, token, lookup or lookup_txt)


async def apply_check(session: AsyncSession, row: FirmDomain, outcome: str) -> FirmDomain:
    """Record a member's check on the row as it is now (locked by the caller).
    A match verifies a pending or lapsed domain; DomainTaken when another firm
    holds it verified. A failed check on a verified domain counts toward a
    lapse, as a recheck would."""
    now = await _now(session)
    row.checked_at = now
    row.revision += 1
    await session.flush()
    if outcome == MATCHED:
        if row.state != "verified":
            before = row.state
            try:
                async with session.begin_nested():
                    row.state = "verified"
                    row.verified_at = now
                    row.failed_checks = 0
                    row.next_check_at = now + timedelta(days=RECHECK_DAYS)
                    row.last_result = MATCHED
                    await session.flush()
            except IntegrityError:
                # The savepoint rolled the row back; read it again before writing.
                await session.refresh(row)
                row.state = before
                row.last_result = TAKEN
                await session.flush()
                raise DomainTaken() from None
        else:
            row.failed_checks = 0
            row.next_check_at = now + timedelta(days=RECHECK_DAYS)
            row.last_result = MATCHED
    elif row.state == "verified":
        _record_failure(row, outcome, now)
    else:
        row.last_result = outcome
    await session.flush()
    return row


def _record_failure(row: FirmDomain, outcome: str, now: datetime) -> None:
    row.failed_checks += 1
    row.last_result = outcome
    if row.failed_checks >= MAX_FAILED_CHECKS:
        row.state = "lapsed"
        row.next_check_at = None
    else:
        row.next_check_at = now + timedelta(days=RETRY_DAYS)


async def remove(session: AsyncSession, row: FirmDomain) -> None:
    row.state = "removed"
    row.next_check_at = None
    row.revision += 1
    await session.flush()


async def recheck_due(
    session: AsyncSession, *, limit: int, lookup: Lookup | None = None
) -> dict[str, int]:
    """The worker's `domain_recheck` pass. Takes due verified domains, oldest
    first, without waiting on rows another worker holds, then looks each one up
    after committing, so no lock is held during DNS."""
    due = (
        await session.execute(
            select(FirmDomain.id)
            .where(FirmDomain.state == "verified", FirmDomain.next_check_at <= func.now())
            .order_by(FirmDomain.next_check_at, FirmDomain.id)
            .limit(limit)
        )
    ).scalars().all()
    await session.commit()
    report = {"checked": 0, "passed": 0, "failed": 0, "lapsed": 0}
    for domain_id in due:
        snapshot = await session.get(FirmDomain, domain_id, populate_existing=True)
        if snapshot is None:
            await session.rollback()
            continue
        domain, token = snapshot.domain, snapshot.token
        await session.rollback()
        outcome = await _outcome(domain, token, lookup or lookup_txt)
        row = (
            await session.execute(
                select(FirmDomain)
                .where(
                    FirmDomain.id == domain_id,
                    FirmDomain.state == "verified",
                    FirmDomain.next_check_at <= func.now(),
                )
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if row is None:
            await session.rollback()
            continue
        now = await _now(session)
        row.checked_at = now
        row.revision += 1
        report["checked"] += 1
        if outcome == MATCHED:
            row.failed_checks = 0
            row.next_check_at = now + timedelta(days=RECHECK_DAYS)
            row.last_result = MATCHED
            report["passed"] += 1
        else:
            _record_failure(row, outcome, now)
            report["failed"] += 1
            if row.state == "lapsed":
                report["lapsed"] += 1
        await session.commit()
    return report


async def firm_for_domain(session: AsyncSession, raw: str) -> Organisation | None:
    """The active firm that holds `raw` verified, else None."""
    try:
        domain = normalize_domain(raw)
    except DomainError:
        return None
    org_id = await session.scalar(
        select(FirmDomain.organisation_id).where(
            FirmDomain.domain == domain, FirmDomain.state == "verified"
        )
    )
    if org_id is None:
        return None
    organisation = await session.get(Organisation, org_id)
    return organisation if organisation is not None and organisation.status == "active" else None


async def verified_domains(
    session: AsyncSession, organisation_ids: list[str]
) -> dict[str, list[str]]:
    """organisation_id -> its verified domains, in the order they were added."""
    ids = {i for i in organisation_ids if i}
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(FirmDomain.organisation_id, FirmDomain.domain)
            .where(FirmDomain.organisation_id.in_(ids), FirmDomain.state == "verified")
            .order_by(FirmDomain.created_at, FirmDomain.id)
        )
    ).all()
    out: dict[str, list[str]] = {}
    for org_id, domain in rows:
        out.setdefault(org_id, []).append(domain)
    return out
