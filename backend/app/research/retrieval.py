"""Bounded, durable Open Alvary retrieval for research issues (docs/10 s2, s4).

Every call is budgeted against the plan, recorded as a ResearchQueryRecord
(minimised query text only) and interpreted through `interpret_currentness` /
`action_for_error`. A retryable failure raises `WaitRequired` so the caller
persists the wait and ENDS the request: nothing here sleeps or loops without a
bound.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.legal.open_alvary import (
    OpenAlvaryClient,
    RequiredAction,
    action_for_error,
    interpret_currentness,
)
from app.legal.open_alvary import errors as oa_errors
from app.legal.open_alvary.egress import ResearchQuery
from app.legal.open_alvary.models import CheckItem, Coverage, EvidencePack
from app.models.research import (
    EvidenceSnapshot,
    ResearchIssue,
    ResearchPlan,
    ResearchQueryRecord,
)
from app.research import ledger
from app.research.queries import Rejected, minimise

A = RequiredAction


class WaitRequired(Exception):
    """A retryable dependency failure: persist the wait, end the request."""

    def __init__(self, until: datetime, code: str) -> None:
        self.until = until
        self.code = code
        super().__init__(code)


class AccessBlocked(Exception):
    """Credential/entitlement/contract failure: never confused with absent law."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


# Issue completion reasons (stable codes, shown to the user in plain words).
GAP_REASONS = frozenset({
    "jurisdiction_not_in_corpus", "no_published_text", "unsupported_scope", "no_result",
    "degraded_no_evidence", "no_usable_text", "no_safe_query", "budget_exhausted",
    "deadline_exceeded", "phrasings_exhausted", "evidence_withdrawn", "newer_version_available",
})
# Reasons that gradual publication can resolve without any code change.
RECHECKABLE = frozenset({
    "jurisdiction_not_in_corpus", "no_published_text", "unsupported_scope", "no_result",
    "degraded_no_evidence", "phrasings_exhausted", "newer_version_available",
})


@dataclass(frozen=True)
class CoverageResult:
    jurisdiction_key: str | None
    fingerprint: dict[str, Any]

    @property
    def present(self) -> bool:
        return self.jurisdiction_key is not None


def _hash(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def match_jurisdiction(
    value: str, keys: Iterable[str], catalogue: Iterable[Mapping[str, Any]] = (),
) -> str | None:
    """The corpus id for a matter's jurisdiction as people write it: the id
    itself, the country code, the name, or a place that names exactly one
    covered jurisdiction ("Lagos, Nigeria" is `ng`). Nothing is guessed when
    two jurisdictions could match."""
    wanted = " ".join(value.casefold().split())
    covered = list(keys)
    direct = next((k for k in covered if k.casefold() == wanted), None)
    if direct is not None:
        return direct
    by_id = {k.casefold(): k for k in covered}
    named: list[tuple[str, str]] = []
    for item in catalogue:
        key = by_id.get(str(item.get("id") or "").casefold())
        if key is None:
            continue
        code = str(item.get("country_code") or "").casefold()
        name = " ".join(str(item.get("name") or "").casefold().split())
        if wanted in {code, name} - {""}:
            return key
        if len(name) >= 4:
            named.append((key, name))
    found = {key for key, name in named
             if re.search(rf"(?<![^\W\d_]){re.escape(name)}(?![^\W\d_])", wanted)}
    return found.pop() if len(found) == 1 else None


def coverage_fingerprint(
    cov: Coverage, jurisdiction: str, catalogue: Iterable[Mapping[str, Any]] = (),
) -> tuple[str | None, dict[str, Any]]:
    key = match_jurisdiction(jurisdiction, cov.jurisdictions or {}, catalogue)
    return key, {
        "jurisdiction": key or jurisdiction,
        "records": (cov.jurisdictions or {}).get(key) if key else None,
        "open_full_text_sources": cov.open_full_text_sources,
        "published_versions": cov.published_versions,
        "catalogued_sources": cov.catalogued_sources,
    }


def fingerprint_changed(old: dict[str, Any] | None, new: dict[str, Any]) -> bool:
    if old is None:
        return True
    keys = ("records", "open_full_text_sources", "published_versions", "records_with_text")
    return any(old.get(k) != new.get(k) for k in keys if k in new)


def _usage(plan: ResearchPlan) -> dict[str, int]:
    base = {"queries": 0, "retrieved_bytes": 0, "expansions": 0, "reformulations": 0}
    base.update({k: int(v) for k, v in (plan.usage or {}).items() if k in base})
    return base


def bump(plan: ResearchPlan, **delta: int) -> dict[str, int]:
    usage = _usage(plan)
    for key, value in delta.items():
        usage[key] = usage.get(key, 0) + value
    plan.usage = usage
    return usage


def budget_left(plan: ResearchPlan, field: str, limit_key: str) -> int:
    return int((plan.budget or {}).get(limit_key, 0)) - _usage(plan)[field]


def wait_until(exc: oa_errors.OpenAlvaryError, now: datetime, settings: Settings) -> datetime:
    if isinstance(exc, oa_errors.RetryLater):
        return max(exc.until, now + timedelta(seconds=60))
    seconds = exc.retry_after_seconds or settings.research_default_wait_seconds
    return now + timedelta(seconds=max(seconds, 60))


def handle_error(
    exc: oa_errors.OpenAlvaryError, *, now: datetime, settings: Settings,
) -> RequiredAction:
    """Raise WaitRequired/AccessBlocked, or return the action for the caller."""
    action = action_for_error(exc)
    if action == A.SCHEDULE_DURABLE_WAIT:
        raise WaitRequired(wait_until(exc, now, settings), exc.code)
    if action == A.CREDENTIAL_OR_ACCESS_ACTION_REQUIRED:
        raise AccessBlocked(exc.code)
    if isinstance(exc, oa_errors.UnexpectedResponse | oa_errors.InvalidRequest):
        raise AccessBlocked(exc.code)
    return action


async def _record(
    session: AsyncSession, *, plan: ResearchPlan, issue: ResearchIssue | None, run_number: int,
    kind: str, q: str | None, filters: dict[str, Any], now: datetime, **fields: Any,
) -> ResearchQueryRecord:
    digest = _hash({"q": q, "filters": filters, "kind": kind})
    existing = (await session.execute(select(ResearchQueryRecord).where(
        ResearchQueryRecord.plan_id == plan.id, ResearchQueryRecord.run_number == run_number,
        ResearchQueryRecord.kind == kind, ResearchQueryRecord.query_hash == digest,
        ResearchQueryRecord.issue_id == (issue.id if issue else None),
    ))).scalar_one_or_none()
    if existing is not None:
        for name, value in fields.items():
            setattr(existing, name, value)
        existing.retrieved_at = now
        await session.flush()
        return existing
    row = ResearchQueryRecord(
        plan_id=plan.id, issue_id=issue.id if issue else None, run_number=run_number,
        kind=kind, query_hash=digest, q=q, filters=filters, retrieved_at=now, **fields)
    session.add(row)
    await session.flush()
    return row


async def check_coverage(
    session: AsyncSession, client: OpenAlvaryClient, plan: ResearchPlan, *,
    run_number: int, now: datetime, settings: Settings,
) -> CoverageResult:
    assert plan.jurisdiction is not None
    filters = {"jurisdiction": plan.jurisdiction}
    try:
        cov = await client.coverage()
    except oa_errors.OpenAlvaryError as exc:
        await _record(session, plan=plan, issue=None, run_number=run_number, kind="coverage",
                      q=None, filters=filters, now=now, error_code=exc.code,
                      retry_until=(wait_until(exc, now, settings)
                                   if action_for_error(exc) == A.SCHEDULE_DURABLE_WAIT
                                   else None))
        handle_error(exc, now=now, settings=settings)
        raise AccessBlocked(exc.code) from exc
    catalogue: list[dict[str, Any]] = []
    if match_jurisdiction(plan.jurisdiction, cov.jurisdictions or {}) is None:
        catalogue = await jurisdiction_catalogue(client)
    key, fingerprint = coverage_fingerprint(cov, plan.jurisdiction, catalogue)
    await _record(
        session, plan=plan, issue=None, run_number=run_number, kind="coverage", q=None,
        filters=filters, now=now, pack_status="results" if key else "unsupported_scope",
        coverage=fingerprint)
    return CoverageResult(key, fingerprint)


async def jurisdiction_catalogue(client: OpenAlvaryClient) -> list[dict[str, Any]]:
    """Names and codes for matching; without them only an exact id matches."""
    try:
        return await client.jurisdictions()
    except oa_errors.OpenAlvaryError:
        return []


def _pack_coverage(pack: EvidencePack) -> dict[str, Any]:
    cov = pack.coverage
    return cov if isinstance(cov, dict) else {}


def _degraded(pack: EvidencePack) -> list[str]:
    raw = _pack_coverage(pack).get("degraded")
    return [str(x) for x in raw] if isinstance(raw, list) else []


def _transmitted(pack: EvidencePack) -> int:
    if pack.bytes is not None and pack.bytes.transmitted is not None:
        return pack.bytes.transmitted
    return sum(len((u.text or "").encode("utf-8")) for u in pack.evidence or [])


AS_OF_FALLBACK = "as_of_fallback"


def _corpus_cannot_date(
    plan: ResearchPlan, query: ResearchQuery, pack: EvidencePack, coverage: CoverageResult,
) -> bool:
    """A current-law query that found records in scope but no text at all,
    while the corpus does publish full text: the corpus holds text it cannot
    place on a date, not an absence of law. A past date is never relaxed:
    that stays an honest evidence gap."""
    if query.as_of is None or plan.as_of is None or plan.created_at is None:
        return False
    if not coverage.fingerprint.get("open_full_text_sources"):
        return False
    if plan.as_of < plan.created_at.date():
        return False
    cov = _pack_coverage(pack)
    in_scope, with_text = cov.get("records_in_scope"), cov.get("records_with_text")
    return (not pack.evidence and isinstance(in_scope, int) and in_scope > 0
            and with_text == 0)


def finish_issue(issue: ResearchIssue, state: str, reason: str) -> None:
    issue.state = state
    issue.completion_reason = reason


async def retrieve_issue(
    session: AsyncSession, client: OpenAlvaryClient, plan: ResearchPlan, issue: ResearchIssue, *,
    run_number: int, now: datetime, settings: Settings, coverage: CoverageResult,
    facts: Mapping[str, str],
) -> dict[str, Any]:
    """Run one issue to a completion reason within the plan budget.

    Returns pack-level facts for the plan fingerprint. Raises WaitRequired /
    AccessBlocked; never loops past `phrasings` and the reformulation budget."""
    assert plan.jurisdiction is not None
    summary: dict[str, Any] = {"records_with_text": None}
    if not coverage.present:
        finish_issue(issue, "evidence_gap", "jurisdiction_not_in_corpus")
        return summary
    max_reform = int((plan.budget or {}).get("max_reformulations", 0))
    while True:
        if plan.deadline_at is not None and now >= plan.deadline_at:
            finish_issue(issue, "evidence_gap", "deadline_exceeded")
            return summary
        if budget_left(plan, "queries", "max_queries") <= 0 or budget_left(
                plan, "retrieved_bytes", "max_retrieved_bytes") <= 0:
            finish_issue(issue, "evidence_gap", "budget_exhausted")
            return summary
        if issue.phrasing_cursor >= len(issue.phrasings):
            finish_issue(issue, "evidence_gap",
                         "no_safe_query" if not issue.phrasings else "phrasings_exhausted")
            return summary
        phrasing = issue.phrasings[issue.phrasing_cursor]
        checked = minimise(
            phrasing, narrative=plan.question, facts=facts, jurisdiction=coverage.jurisdiction_key
            or plan.jurisdiction, as_of=plan.as_of, as_of_omitted=plan.as_of_omitted,
            max_units=min(int((plan.budget or {}).get("max_units", 10)), 25),
            max_evidence_bytes=int((plan.budget or {}).get("max_evidence_bytes", 49152)),
            include=("context",))
        if isinstance(checked, Rejected):
            issue.rejected_codes = [*issue.rejected_codes, checked.code]
            issue.phrasing_cursor += 1
            continue
        query = checked[1]
        filters = {"jurisdiction": query.jurisdictions[0], "scope": query.scope,
                   "as_of": query.as_of.isoformat() if query.as_of else None,
                   "as_of_omitted": query.as_of_omitted,
                   "max_units": query.max_units, "max_evidence_bytes": query.max_evidence_bytes,
                   "include": list(query.include)}
        try:
            pack = await client.retrieve_evidence(query)
            if _corpus_cannot_date(plan, query, pack, coverage):
                # Keep the dated attempt on record, then ask for the current
                # version once; currentness is checked per unit and again
                # before release, and the assessment states the limit.
                await _record(
                    session, plan=plan, issue=issue, run_number=run_number, kind="retrieve",
                    q=query.q, filters=filters, now=now, pack_status=pack.status,
                    schema_version=pack.schema_version, coverage=_pack_coverage(pack) or None,
                    degraded=_degraded(pack), units_returned=len(pack.evidence or []),
                    bytes_transmitted=_transmitted(pack))
                bump(plan, queries=1, retrieved_bytes=_transmitted(pack))
                issue.queries_used += 1
                query = query.model_copy(update={"as_of": None, "as_of_omitted": True})
                filters = {**filters, "as_of": None, "as_of_omitted": True,
                           AS_OF_FALLBACK: "corpus_cannot_date"}
                pack = await client.retrieve_evidence(query)
        except oa_errors.OpenAlvaryError as exc:
            action = action_for_error(exc)
            await _record(session, plan=plan, issue=issue, run_number=run_number,
                          kind="retrieve", q=query.q, filters=filters, now=now,
                          error_code=exc.code,
                          retry_until=(wait_until(exc, now, settings)
                                       if action == A.SCHEDULE_DURABLE_WAIT else None))
            handle_error(exc, now=now, settings=settings)
            # Remaining actions (withdrawn/not found): this phrasing yields nothing.
            issue.phrasing_cursor += 1
            continue
        degraded = _degraded(pack)
        pack_cov = _pack_coverage(pack)
        units = list(pack.evidence or [])
        record = await _record(
            session, plan=plan, issue=issue, run_number=run_number, kind="retrieve",
            q=query.q, filters=filters, now=now, pack_status=pack.status,
            schema_version=pack.schema_version, coverage=pack_cov or None, degraded=degraded,
            revisions=pack.revisions if isinstance(pack.revisions, dict) else None,
            applicability=pack.applicability, units_returned=len(units),
            bytes_transmitted=_transmitted(pack))
        bump(plan, queries=1, retrieved_bytes=_transmitted(pack))
        issue.queries_used += 1
        issue.phrasing_cursor += 1
        summary["records_with_text"] = pack_cov.get("records_with_text")
        summary["revisions_hash"] = _hash(pack.revisions) if pack.revisions else None

        actions = interpret_currentness(
            pack_status=pack.status, coverage_degraded=bool(degraded),
            evidence_complete=(False if pack_cov.get("incomplete_evidence") is True else None))
        if A.BLOCK_UNRECOGNISED_RESULT in actions:
            raise AccessBlocked("unrecognised_result")
        stored: list[EvidenceSnapshot] = []
        for unit in units:
            snap = await ledger.preserve_unit(
                session, plan_id=plan.id, issue_id=issue.id, query_id=record.id,
                owner_user_id=plan.owner_user_id, matter_id=plan.matter_id, unit=unit)
            if snap is not None:
                stored.append(snap)
        if A.FETCH_CONTEXT_OR_WITHHOLD_CONCLUSION in actions or any(
                s.complete is not True and s.state == "active" for s in stored):
            await expand_context(session, client, plan, issue, stored, now=now,
                                 settings=settings)
        usable = [s for s in stored if s.state == "active" and s.text]
        if usable:
            finish_issue(issue, "retrieved", "evidence_retrieved")
            return summary
        # No usable text: decide from the required actions, never from "no law exists".
        if A.OFFER_DOCUMENT_ONLY_OR_PROFESSIONAL_PATH in actions:
            finish_issue(issue, "evidence_gap", "unsupported_scope")
            return summary
        if pack_cov.get("records_with_text") == 0:
            finish_issue(issue, "evidence_gap", "no_published_text")
            return summary
        if A.BOUNDED_REFORMULATION_AND_SOURCE_DISCOVERY in actions:
            if (issue.reformulations_used >= max_reform
                    or issue.phrasing_cursor >= len(issue.phrasings)):
                finish_issue(issue, "evidence_gap", "no_result")
                return summary
            issue.reformulations_used += 1
            bump(plan, reformulations=1)
            continue
        if A.RECORD_DEGRADED_COMPONENT_CHECK_ADEQUACY in actions:
            finish_issue(issue, "evidence_gap", "degraded_no_evidence")
            return summary
        finish_issue(issue, "evidence_gap", "no_usable_text")
        return summary


async def expand_context(
    session: AsyncSession, client: OpenAlvaryClient, plan: ResearchPlan, issue: ResearchIssue,
    snapshots: list[EvidenceSnapshot], *, now: datetime, settings: Settings,
) -> None:
    """Fetch the full anchor for incomplete units, within the expansion budget.

    A unit stays incomplete (and its conclusions are withheld by the validators)
    unless the fetched anchor proves it is the same span."""
    for snap in snapshots:
        if snap.state != "active" or snap.complete is True:
            continue
        if budget_left(plan, "expansions", "max_expansions") <= 0:
            return
        bump(plan, expansions=1)
        issue.expansions_used += 1
        try:
            anchor = await client.get_anchor(snap.anchor_id)
        except oa_errors.OpenAlvaryError as exc:
            handle_error(exc, now=now, settings=settings)
            continue
        if anchor.text and anchor.span_hash is not None and anchor.span_hash == snap.span_hash:
            snap.text = anchor.text
            snap.complete = True
            bump(plan, retrieved_bytes=len(anchor.text.encode("utf-8")))
    await session.flush()


# ----------------------------------------------------------------- currentness

CURRENT_ACTIONS_REMOVE = {A.REMOVE_EVIDENCE_AND_INVALIDATE_DEPENDANTS}


async def check_snapshots(
    session: AsyncSession, client: OpenAlvaryClient, plan: ResearchPlan,
    snapshots: list[EvidenceSnapshot], *, run_number: int, now: datetime, settings: Settings,
    issues: dict[str, ResearchIssue] | None = None,
) -> dict[str, list[RequiredAction]]:
    """POST /currentness for the given units and map every result onto its snapshot.

    Returns anchor_id -> required actions. A retryable failure raises WaitRequired
    (no new current advice from unchecked evidence)."""
    targets = [s for s in snapshots if s.state == "active"]
    if not targets:
        return {}
    items = [CheckItem(
        anchor_id=s.anchor_id, span_hash=s.span_hash,
        as_of=plan.as_of.isoformat() if plan.as_of else None,
        jurisdiction=s.jurisdiction or plan.jurisdiction) for s in targets]
    filters = {"items": len(items), "as_of": plan.as_of.isoformat() if plan.as_of else None}
    try:
        response = await client.check_currentness(items)
    except oa_errors.OpenAlvaryError as exc:
        action = action_for_error(exc)
        await _record(session, plan=plan, issue=None, run_number=run_number,
                      kind="currentness", q=None, filters=filters, now=now,
                      error_code=exc.code,
                      retry_until=(wait_until(exc, now, settings)
                                   if action == A.SCHEDULE_DURABLE_WAIT else None))
        handle_error(exc, now=now, settings=settings)
        raise AccessBlocked(exc.code) from exc
    await _record(session, plan=plan, issue=None, run_number=run_number, kind="currentness",
                  q=None, filters=filters, now=now, pack_status="results",
                  units_returned=len(response.results))
    out: dict[str, list[RequiredAction]] = {}
    for result in response.results:
        if not 0 <= result.index < len(targets):
            raise AccessBlocked("unexpected_response")
        snap = targets[result.index]
        actions = list(interpret_currentness(result))
        out[snap.anchor_id] = actions
        snap.check_result = str(result.result)
        snap.checked_at = now
        if A.BLOCK_UNRECOGNISED_RESULT in actions:
            ledger.withdraw(snap, "unrecognised_check_result", state="unusable")
        elif A.REMOVE_EVIDENCE_AND_INVALIDATE_DEPENDANTS in actions:
            ledger.withdraw(snap, str(result.result))
        elif A.REJECT_CITATION_REFETCH_REVALIDATE in actions:
            ledger.withdraw(snap, "span_mismatch", state="mismatch")
            snap.check_result = "span_mismatch"
        elif A.REASSESS_REPLACEMENT_AND_INVALIDATE in actions:
            # Identical words never preserve applicability or approval.
            snap.state = "stale"
            snap.state_reason = "newer_version"
            snap.newer_version_id = result.newer_version_id
        else:
            if result.currentness is not None:
                snap.currentness = result.currentness.model_dump(mode="json")
            if result.applicability is not None:
                snap.applicability = result.applicability.model_dump(mode="json")
        if issues is not None and snap.state != "active":
            for owner in sorted(ledger.issue_ids_of(snap)):
                if owner not in issues:
                    continue
                issue = issues[owner]
                if snap.state == "stale":
                    issue.completion_reason = "newer_version_available"
                elif issue.completion_reason == "evidence_retrieved":
                    issue.completion_reason = "evidence_withdrawn"
    await session.flush()
    return out
