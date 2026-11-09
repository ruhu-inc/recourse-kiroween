"""Cascade invalidation for readings, contract sets and review scopes.

Models only (no service imports) so `service` can call it without a cycle. A
reading dies when its file is replaced or tombstoned, its extraction is
invalidated, or a newer selection supersedes it. Everything built on a dead
reading dies with it; invalidated rows are never revived, so a stale job that
finishes late cannot resurrect them.
"""
from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import or_, select, update
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.models.documents import (
    LIVE_STATES,
    ContractSetMember,
    ContractSetVersion,
    DocumentReadingVersion,
    ReviewScope,
)


async def _invalidate_scopes(session: AsyncSession, scope_ids: set[str]) -> None:
    if scope_ids:
        await session.execute(
            update(ReviewScope).where(ReviewScope.id.in_(scope_ids))
            .values(state="invalidated").execution_options(synchronize_session=False))


async def retire_sets(
    session: AsyncSession, set_ids: Iterable[str], *, state: str, reason: str,
) -> set[str]:
    """Move live contract sets to `superseded` or `invalidated`, and invalidate the
    review scopes that selected them. Returns the ids actually retired."""
    ids = set(set_ids)
    if not ids:
        return set()
    retired = set((await session.execute(
        select(ContractSetVersion.id).where(
            ContractSetVersion.id.in_(ids), ContractSetVersion.state.in_(LIVE_STATES),
        ))).scalars())
    if retired:
        await session.execute(
            update(ContractSetVersion).where(ContractSetVersion.id.in_(retired))
            .values(state=state, state_reason=reason,
                    revision=ContractSetVersion.revision + 1)
            .execution_options(synchronize_session=False))
        await _invalidate_scopes(session, set((await session.execute(
            select(ReviewScope.id).where(
                ReviewScope.state == "active",
                ReviewScope.contract_set_version_id.in_(retired),
            ))).scalars()))
    return retired


async def cascade_from_readings(
    session: AsyncSession, reading_ids: Iterable[str], *, reason: str,
) -> None:
    """Invalidate live contract sets that contain these readings, and every active
    review scope that selected the readings or those sets."""
    ids = set(reading_ids)
    if not ids:
        return
    set_ids = set((await session.execute(
        select(ContractSetMember.contract_set_id).where(
            ContractSetMember.reading_version_id.in_(ids))
    )).scalars())
    await retire_sets(session, set_ids, state="invalidated", reason=reason)
    await _invalidate_scopes(session, set((await session.execute(
        select(ReviewScope.id).where(
            ReviewScope.state == "active",
            ReviewScope.reading_version_ids.has_any(array(sorted(ids))),
        ))).scalars()))


async def invalidate_readings(
    session: AsyncSession, *, document_version_ids: Iterable[str] | None = None,
    extraction_version_ids: Iterable[str] | None = None, document_id: str | None = None,
    reason: str,
) -> list[str]:
    """Invalidate live readings matching any given selector; returns their ids."""
    stmt = select(DocumentReadingVersion.id).where(
        DocumentReadingVersion.state.in_(LIVE_STATES))
    clauses: list[ColumnElement[bool]] = []
    if document_version_ids is not None:
        clauses.append(DocumentReadingVersion.document_version_id.in_(list(document_version_ids)))
    if extraction_version_ids is not None:
        clauses.append(
            DocumentReadingVersion.extraction_version_id.in_(list(extraction_version_ids)))
    if document_id is not None:
        clauses.append(DocumentReadingVersion.document_id == document_id)
    if not clauses:
        return []
    ids = list((await session.execute(stmt.where(or_(*clauses)))).scalars())
    if ids:
        await session.execute(
            update(DocumentReadingVersion).where(DocumentReadingVersion.id.in_(ids))
            .values(state="invalidated", state_reason=reason,
                    revision=DocumentReadingVersion.revision + 1)
            .execution_options(synchronize_session=False))
        await cascade_from_readings(session, ids, reason=reason)
    return ids
