"""Pure interpretation of Open Alvary results (doc 10 section 2 handling table)
and exact-quote verification by UTF-8 byte range."""
from __future__ import annotations

from enum import StrEnum

from app.legal.open_alvary import errors
from app.legal.open_alvary.models import (
    Applicability,
    CheckItemResult,
    Currentness,
    EvidenceUnit,
)


class RequiredAction(StrEnum):
    CONTINUE_CHECKS = "continue_checks"  # identity ok; still judge currentness/applicability/claim
    REASSESS_REPLACEMENT_AND_INVALIDATE = "reassess_replacement_and_invalidate"
    REJECT_CITATION_REFETCH_REVALIDATE = "reject_citation_refetch_revalidate"
    REMOVE_EVIDENCE_AND_INVALIDATE_DEPENDANTS = "remove_evidence_and_invalidate_dependants"
    EXCLUDE_AS_OPERATIVE_RULE = "exclude_as_operative_rule"
    VERIFY_PROVISION_BASIS_APPLICABILITY_AUTHORITY = (
        "verify_provision_basis_applicability_authority")
    RESTRICT_CONCLUSION_AND_SEEK_EVIDENCE = "restrict_conclusion_and_seek_evidence"
    NOT_ESTABLISHED_GOVERNING_RULE = "not_established_governing_rule"
    OFFER_DOCUMENT_ONLY_OR_PROFESSIONAL_PATH = "offer_document_only_or_professional_path"
    BOUNDED_REFORMULATION_AND_SOURCE_DISCOVERY = "bounded_reformulation_and_source_discovery"
    RECORD_DEGRADED_COMPONENT_CHECK_ADEQUACY = "record_degraded_component_check_adequacy"
    FETCH_CONTEXT_OR_WITHHOLD_CONCLUSION = "fetch_context_or_withhold_conclusion"
    CREDENTIAL_OR_ACCESS_ACTION_REQUIRED = "credential_or_access_action_required"
    SCHEDULE_DURABLE_WAIT = "schedule_durable_wait"
    BLOCK_UNRECOGNISED_RESULT = "block_unrecognised_result"


A = RequiredAction


def _add(out: list[RequiredAction], action: RequiredAction) -> None:
    if action not in out:
        out.append(action)


def interpret_currentness(
    result: CheckItemResult | str | None = None,
    *,
    currentness: Currentness | None = None,
    applicability: Applicability | None = None,
    pack_status: str | None = None,
    coverage_degraded: bool = False,
    evidence_complete: bool | None = None,
) -> tuple[RequiredAction, ...]:
    """Return every required application action, in table order, de-duplicated.

    `result` is an oa-check-1 item (or just its result string). `currentness`
    and `applicability` default to those on the item; a unit from /retrieve may
    supply them directly. `pack_status` is the oa-evidence-1 / search status,
    which is never an oa-check-1 result. Absent input yields no action for that
    dimension: nothing is assumed."""
    out: list[RequiredAction] = []
    value: str | None
    if isinstance(result, CheckItemResult):
        value = result.result
        currentness = currentness or result.currentness
        applicability = applicability or result.applicability
    else:
        value = result

    if value is not None:
        if value == "unchanged":
            _add(out, A.CONTINUE_CHECKS)
        elif value == "newer_version":
            # same_words=true does not preserve legal applicability or approval.
            _add(out, A.REASSESS_REPLACEMENT_AND_INVALIDATE)
        elif value == "span_mismatch":
            _add(out, A.REJECT_CITATION_REFETCH_REVALIDATE)
            return tuple(out)  # carries no currentness/applicability to interpret
        elif value in ("unavailable", "withdrawn"):
            _add(out, A.REMOVE_EVIDENCE_AND_INVALIDATE_DEPENDANTS)
        else:
            _add(out, A.BLOCK_UNRECOGNISED_RESULT)

    if currentness is not None and currentness.state is not None:
        state = currentness.state
        if state == "not_in_force":
            _add(out, A.EXCLUDE_AS_OPERATIVE_RULE)
        elif state == "in_force":
            _add(out, A.VERIFY_PROVISION_BASIS_APPLICABILITY_AUTHORITY)
            if currentness.basis != "provision":
                _add(out, A.RESTRICT_CONCLUSION_AND_SEEK_EVIDENCE)  # record/none basis
        elif state in ("unknown", "contested", "partly_in_force"):
            _add(out, A.RESTRICT_CONCLUSION_AND_SEEK_EVIDENCE)
        else:
            _add(out, A.BLOCK_UNRECOGNISED_RESULT)

    if applicability is not None and applicability.binds in ("unknown", "not_bound"):
        _add(out, A.NOT_ESTABLISHED_GOVERNING_RULE)

    if pack_status is not None:
        if pack_status == "unsupported_scope":
            _add(out, A.OFFER_DOCUMENT_ONLY_OR_PROFESSIONAL_PATH)
        elif pack_status == "no_result":
            _add(out, A.BOUNDED_REFORMULATION_AND_SOURCE_DISCOVERY)
        elif pack_status == "degraded":
            _add(out, A.RECORD_DEGRADED_COMPONENT_CHECK_ADEQUACY)
        elif pack_status != "results":
            _add(out, A.BLOCK_UNRECOGNISED_RESULT)
    if coverage_degraded:
        _add(out, A.RECORD_DEGRADED_COMPONENT_CHECK_ADEQUACY)
    if evidence_complete is False:
        _add(out, A.FETCH_CONTEXT_OR_WITHHOLD_CONCLUSION)
    return tuple(out)


def action_for_error(exc: errors.OpenAlvaryError) -> RequiredAction:
    """Failure handling: access failures are never confused with absent law, and
    retryable failures become durable waits, never an unchecked-cache answer."""
    if isinstance(exc, errors.RetryLater | errors.RateLimited | errors.RequestTimeout
                  | errors.TemporarilyUnavailable | errors.ProviderServerError
                  | errors.PublicationChanged | errors.TransportFailure):
        return A.SCHEDULE_DURABLE_WAIT
    if isinstance(exc, errors.AuthenticationError | errors.AccessDenied):
        return A.CREDENTIAL_OR_ACCESS_ACTION_REQUIRED
    if isinstance(exc, errors.Withdrawn):
        return A.REMOVE_EVIDENCE_AND_INVALIDATE_DEPENDANTS
    if isinstance(exc, errors.NotFound):
        return A.REMOVE_EVIDENCE_AND_INVALIDATE_DEPENDANTS
    return A.BLOCK_UNRECOGNISED_RESULT


def find_quote_byte_range(unit: EvidenceUnit, quote: str) -> tuple[int, int] | None:
    """Locate `quote` exactly in the returned text; the range is in the
    canonical text's UTF-8 byte offsets (text_start_byte based). None if the
    unit's text/offsets are missing, inconsistent, or the quote is absent.
    Uses no hash: span_hash covers the full span, not the excerpt."""
    raw = _unit_bytes(unit)
    if raw is None or not quote:
        return None
    idx = raw.find(quote.encode("utf-8"))
    if idx < 0:
        return None
    base = unit.text_start_byte or 0
    return base + idx, base + idx + len(quote.encode("utf-8"))


def verify_quote(unit: EvidenceUnit, quote: str, start_byte: int, end_byte: int) -> bool:
    """True only if `quote` equals the unit's returned text at exactly the
    canonical UTF-8 byte range [start_byte, end_byte)."""
    raw = _unit_bytes(unit)
    if raw is None or not quote or unit.text_start_byte is None or unit.text_end_byte is None:
        return False
    if start_byte < unit.text_start_byte or end_byte > unit.text_end_byte or end_byte <= start_byte:
        return False
    lo = start_byte - unit.text_start_byte
    hi = end_byte - unit.text_start_byte
    return raw[lo:hi] == quote.encode("utf-8")


def _unit_bytes(unit: EvidenceUnit) -> bytes | None:
    if unit.text is None or unit.text_start_byte is None or unit.text_end_byte is None:
        return None
    raw = unit.text.encode("utf-8")
    if unit.text_end_byte - unit.text_start_byte != len(raw):
        return None  # offsets do not describe this text: cannot verify
    return raw
