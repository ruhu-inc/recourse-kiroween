"""ContractSetVersion: selected readings forming the agreement under review (docs/11 s4).

- Members are CONFIRMED readings with a role (main, schedule, amendment, side letter).
  The order of upload decides nothing: the newest file never controls by itself.
- Execution, acceptance, amendment and precedence exist only as assertions the
  user confirmed, each with anchors in the member readings.
- What is unknown stays visible: a schedule the main document refers to but the
  set lacks is recorded as a gap (never filled in); several non-schedule members
  without a precedence assertion is an unresolved conflict.
- The set hash is canonical (hashing.py) and is what a LegalAssessment binds.

Services flush(); callers commit. Errors carry codes only, never content.
"""
from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.documents import invalidation, service
from app.documents.hashing import sha256_hex
from app.models.documents import (
    LIVE_STATES,
    ContractSetMember,
    ContractSetVersion,
    DocumentReadingVersion,
    ExtractionVersion,
    PrivateDocumentAnchor,
)

SCHEMA = "contract-set-1"
ROLES = ("main", "schedule", "amendment", "side_letter")
ASSERTION_KINDS = ("execution", "acceptance", "amendment", "precedence", "effective_date")
GAP_KINDS = ("schedule", "amendment", "side_letter", "other")
CONFLICT_KINDS = ("precedence", "acceptance", "execution", "date", "other")
MAX_MEMBERS = 20
MAX_ASSERTIONS = 50
MAX_STATEMENT = 1000
_REFERENCE = re.compile(
    r"\b(Schedule|Annex|Annexure|Appendix|Exhibit)\s+([A-Z0-9]{1,4})\b")
_LABEL = re.compile(r"\b(schedule|annex|annexure|appendix|exhibit)\s+([a-z0-9]{1,4})\b",
                    re.IGNORECASE)


def _bad(code: str) -> service.DocumentRejected:
    return service.DocumentRejected(code)


def _key(keyword: str, ident: str) -> str:
    return f"{keyword.lower()}:{ident.upper()}"


def _label_key(label: str | None) -> str | None:
    m = _LABEL.search(label or "")
    return _key(m.group(1), m.group(2)) if m else None


def detect_references(text: str) -> dict[str, str]:
    """Reference tokens like 'Schedule A' mentioned in text: key -> display token."""
    out: dict[str, str] = {}
    for m in _REFERENCE.finditer(text):
        out.setdefault(_key(m.group(1), m.group(2)), f"{m.group(1)} {m.group(2)}")
    return out


async def _load_confirmed_readings(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, ids: list[str],
) -> dict[str, DocumentReadingVersion]:
    rows = (await session.execute(
        select(DocumentReadingVersion).where(
            DocumentReadingVersion.id.in_(ids),
            DocumentReadingVersion.owner_user_id == owner_user_id,
            DocumentReadingVersion.matter_id == matter_id,
        ).with_for_update().execution_options(populate_existing=True))).scalars().all()
    found = {r.id: r for r in rows}
    if len(found) != len(set(ids)):
        raise service.DocumentNotFound("reading not accessible")
    if any(r.state != "confirmed" for r in found.values()):
        raise _bad("member_not_confirmed")
    return found


def _norm_date(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise _bad("bad_assertion") from None


async def create_contract_set(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, client_request_id: str,
    members: list[dict[str, Any]], assertions: list[dict[str, Any]] | None = None,
    declared_gaps: list[dict[str, Any]] | None = None,
    unresolved_conflicts: list[dict[str, Any]] | None = None,
) -> tuple[ContractSetVersion, bool]:
    """Record a selection of readings (unconfirmed). Returns (set, created)."""
    await service.load_matter(session, matter_id, owner_user_id)
    assertions = assertions or []
    declared_gaps = declared_gaps or []
    unresolved_conflicts = unresolved_conflicts or []
    request_hash = sha256_hex({
        "members": sorted((dict(m) for m in members), key=sha256_hex),
        "assertions": sorted((_plain(a) for a in assertions), key=sha256_hex),
        "gaps": sorted((dict(g) for g in declared_gaps), key=sha256_hex),
        "conflicts": sorted((_plain(c) for c in unresolved_conflicts), key=sha256_hex),
    })
    replay = (await session.execute(
        select(ContractSetVersion).where(
            ContractSetVersion.owner_user_id == owner_user_id,
            ContractSetVersion.client_request_id == client_request_id,
        ))).scalar_one_or_none()
    if replay is not None:
        if replay.request_hash != request_hash or replay.matter_id != matter_id:
            raise _bad("idempotency_conflict")
        return replay, False

    if not members or len(members) > MAX_MEMBERS:
        raise _bad("bad_members")
    if len(assertions) > MAX_ASSERTIONS or len(declared_gaps) > MAX_MEMBERS \
            or len(unresolved_conflicts) > MAX_MEMBERS:
        raise _bad("too_many_items")
    ids = [m["reading_version_id"] for m in members]
    if len(set(ids)) != len(ids):
        raise _bad("duplicate_member")
    if any(m["role"] not in ROLES for m in members):
        raise _bad("bad_role")
    if sum(1 for m in members if m["role"] == "main") != 1:
        raise _bad("one_main_required")

    readings = await _load_confirmed_readings(
        session, owner_user_id=owner_user_id, matter_id=matter_id, ids=ids)
    if len({r.document_id for r in readings.values()}) != len(readings):
        raise _bad("duplicate_document")
    ext_ids = {r.extraction_version_id for r in readings.values()}
    anchor_rows = (await session.execute(
        select(PrivateDocumentAnchor).where(
            PrivateDocumentAnchor.extraction_version_id.in_(ext_ids),
            PrivateDocumentAnchor.owner_user_id == owner_user_id,
            PrivateDocumentAnchor.matter_id == matter_id,
            PrivateDocumentAnchor.valid.is_(True),
        ))).scalars().all()
    anchors = {a.id: a for a in anchor_rows}
    ext_of = {r.id: r.extraction_version_id for r in readings.values()}

    clean_assertions: list[dict[str, Any]] = []
    hashed_assertions: list[dict[str, Any]] = []
    for a in assertions:
        if a.get("kind") not in ASSERTION_KINDS:
            raise _bad("bad_assertion")
        statement = (a.get("statement") or "").strip()
        if not statement or len(statement) > MAX_STATEMENT:
            raise _bad("bad_assertion")
        if a.get("confirmed_by_user") is not True:
            raise _bad("assertion_not_confirmed")
        refs = sorted(set(a.get("member_reading_ids") or []))
        if not refs or any(r not in readings for r in refs):
            raise _bad("bad_assertion")
        anchor_ids = sorted(set(a.get("anchor_ids") or []))
        valid_exts = {ext_of[r] for r in refs}
        if not anchor_ids:
            raise _bad("assertion_anchor_required")
        for anchor_id in anchor_ids:
            anchor = anchors.get(anchor_id)
            if anchor is None or anchor.extraction_version_id not in valid_exts:
                raise service.DocumentNotFound("anchor not accessible")
        when = _norm_date(a.get("date"))
        clean_assertions.append({
            "kind": a["kind"], "statement": statement, "member_reading_ids": refs,
            "anchor_ids": anchor_ids, "date": when, "confirmed_by_user": True})
        hashed_assertions.append({
            "kind": a["kind"], "statement": statement,
            "members": sorted(readings[r].reading_hash for r in refs),
            "anchors": sorted(sha256_hex({
                "reading_hash": next(readings[r].reading_hash for r in refs
                                     if ext_of[r] == anchors[x].extraction_version_id),
                "block_ref": anchors[x].block_ref, "byte_start": anchors[x].byte_start,
                "byte_end": anchors[x].byte_end, "quote_hash": anchors[x].quote_hash,
            }) for x in anchor_ids),
            "date": when,
        })

    gaps = await _gaps(session, members, readings, declared_gaps)
    conflicts = _conflicts(members, readings, clean_assertions, unresolved_conflicts)

    member_rows = [{
        "reading_version_id": m["reading_version_id"], "role": m["role"],
        "label": (m.get("label") or None),
        "reading_hash": readings[m["reading_version_id"]].reading_hash,
    } for m in members]
    set_hash = sha256_hex({
        "schema": SCHEMA,
        "members": sorted(({"role": m["role"], "label": m["label"],
                            "reading_hash": m["reading_hash"]} for m in member_rows),
                          key=sha256_hex),
        "assertions": sorted(hashed_assertions, key=sha256_hex),
        "gaps": sorted(({k: g[k] for k in ("kind", "label", "source")} for g in gaps),
                       key=sha256_hex),
        "unresolved_conflicts": sorted(({
            "kind": c["kind"], "statement": c["statement"], "source": c["source"],
            "members": sorted(readings[r].reading_hash for r in c["member_reading_ids"]),
        } for c in conflicts), key=sha256_hex),
    })

    live = (await session.execute(
        select(ContractSetVersion).where(
            ContractSetVersion.matter_id == matter_id,
            ContractSetVersion.owner_user_id == owner_user_id,
            ContractSetVersion.state.in_(LIVE_STATES),
        ).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if live is not None and live.set_hash == set_hash:
        return live, False
    if live is not None:
        await invalidation.retire_sets(
            session, [live.id], state="superseded", reason="newer_selection")
    cs = ContractSetVersion(
        owner_user_id=owner_user_id, matter_id=matter_id, client_request_id=client_request_id,
        request_hash=request_hash, assertions=clean_assertions, gaps=gaps,
        unresolved_conflicts=conflicts, set_hash=set_hash, state="unconfirmed",
        supersedes_id=live.id if live is not None else None)
    session.add(cs)
    await session.flush()
    for pos, m in enumerate(member_rows):
        session.add(ContractSetMember(
            contract_set_id=cs.id, reading_version_id=m["reading_version_id"],
            reading_hash=m["reading_hash"], role=m["role"], label=m["label"], position=pos))
    await session.flush()
    return cs, True


def _plain(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items()}


async def _gaps(
    session: AsyncSession, members: list[dict[str, Any]],
    readings: dict[str, DocumentReadingVersion], declared: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    gaps: dict[tuple[str, str], dict[str, Any]] = {}
    for g in declared:
        if g.get("kind") not in GAP_KINDS:
            raise _bad("bad_gap")
        label = (g.get("label") or "").strip()
        if not label or len(label) > 100:
            raise _bad("bad_gap")
        gaps[(g["kind"], label.lower())] = {
            "kind": f"missing_{g['kind']}", "label": label, "source": "declared"}
    covered = {_label_key(m.get("label")) for m in members if m["role"] == "schedule"}
    main = next(m for m in members if m["role"] == "main")
    ext = await session.get(ExtractionVersion, readings[main["reading_version_id"]]
                            .extraction_version_id)
    text = ext.text_content if ext is not None and ext.text_content else ""
    for key, token in detect_references(text).items():
        if key in covered:
            continue
        # A schedule the main document refers to: record the gap, never fill it in.
        gaps.setdefault(("schedule", token.lower()), {
            "kind": "missing_schedule", "label": token, "source": "detected"})
    return sorted(gaps.values(), key=lambda g: (g["kind"], g["label"].lower()))


def _conflicts(
    members: list[dict[str, Any]], readings: dict[str, DocumentReadingVersion],
    assertions: list[dict[str, Any]], declared: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for c in declared:
        if c.get("kind") not in CONFLICT_KINDS:
            raise _bad("bad_conflict")
        statement = (c.get("statement") or "").strip()
        refs = sorted(set(c.get("member_reading_ids") or []))
        if not statement or len(statement) > MAX_STATEMENT or any(r not in readings for r in refs):
            raise _bad("bad_conflict")
        out.append({"kind": c["kind"], "statement": statement, "member_reading_ids": refs,
                    "source": "declared"})
    operative = [m for m in members if m["role"] != "schedule"]
    if len(operative) > 1 and not any(a["kind"] == "precedence" for a in assertions):
        out.append({
            "kind": "precedence", "statement": "precedence_unasserted",
            "member_reading_ids": sorted(m["reading_version_id"] for m in operative),
            "source": "detected"})
    return out


async def load_contract_set(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, set_id: str,
    lock: bool = False,
) -> ContractSetVersion:
    stmt = select(ContractSetVersion).where(
        ContractSetVersion.id == set_id,
        ContractSetVersion.owner_user_id == owner_user_id,
        ContractSetVersion.matter_id == matter_id,
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise service.DocumentNotFound("contract set not accessible")
    return row


async def list_contract_sets(
    session: AsyncSession, *, owner_user_id: str, matter_id: str,
) -> list[ContractSetVersion]:
    await service.load_matter(session, matter_id, owner_user_id)
    return list((await session.execute(
        select(ContractSetVersion).where(
            ContractSetVersion.owner_user_id == owner_user_id,
            ContractSetVersion.matter_id == matter_id,
        ).order_by(ContractSetVersion.created_at, ContractSetVersion.id))).scalars())


async def members_of(session: AsyncSession, set_id: str) -> list[ContractSetMember]:
    return list((await session.execute(
        select(ContractSetMember).where(ContractSetMember.contract_set_id == set_id)
        .order_by(ContractSetMember.position))).scalars())


async def confirm_contract_set(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, set_id: str,
    expected_revision: int,
) -> ContractSetVersion:
    await service.load_matter(session, matter_id, owner_user_id)
    cs = await load_contract_set(
        session, owner_user_id=owner_user_id, matter_id=matter_id, set_id=set_id, lock=True)
    if cs.state == "confirmed":
        return cs
    if cs.state != "unconfirmed":
        raise _bad("set_not_current")
    if cs.revision != expected_revision:
        raise _bad("revision_conflict")
    members = await members_of(session, cs.id)
    rows = (await session.execute(
        select(DocumentReadingVersion).where(
            DocumentReadingVersion.id.in_([m.reading_version_id for m in members]))
        .with_for_update().execution_options(populate_existing=True))).scalars().all()
    by_id = {r.id: r for r in rows}
    if any(by_id[m.reading_version_id].state != "confirmed"
           or by_id[m.reading_version_id].reading_hash != m.reading_hash for m in members):
        raise _bad("set_not_current")
    cs.state = "confirmed"
    cs.state_reason = None
    cs.confirmed_by_user_id = owner_user_id
    cs.confirmed_at = datetime.now(UTC)
    cs.revision += 1
    await session.flush()
    return cs


def contract_set_json(cs: ContractSetVersion, members: list[ContractSetMember]) -> dict[str, Any]:
    gaps = list(cs.gaps)
    conflicts = list(cs.unresolved_conflicts)
    return {
        "id": cs.id, "matter_id": cs.matter_id, "state": cs.state,
        "state_reason": cs.state_reason, "revision": cs.revision, "set_hash": cs.set_hash,
        "members": [{
            "reading_version_id": m.reading_version_id, "role": m.role, "label": m.label,
            "reading_hash": m.reading_hash} for m in members],
        "assertions": list(cs.assertions), "gaps": gaps, "unresolved_conflicts": conflicts,
        "confirmed": cs.state == "confirmed",
        "confirmed_by_user_id": cs.confirmed_by_user_id,
        "confirmed_at": cs.confirmed_at.isoformat() if cs.confirmed_at else None,
        "supersedes_id": cs.supersedes_id,
        # Gaps and conflicts block advice that depends on the missing/disputed material.
        "ready_for_advice": cs.state == "confirmed" and not gaps and not conflicts,
        "contract_set_ref": {"id": cs.id, "hash": cs.set_hash},
    }
