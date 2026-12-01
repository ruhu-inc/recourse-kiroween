from datetime import UTC, datetime

import pytest

from app.legal.open_alvary import (
    RequiredAction as A,
)
from app.legal.open_alvary import (
    action_for_error,
    find_quote_byte_range,
    interpret_currentness,
    verify_quote,
)
from app.legal.open_alvary import errors as e
from app.legal.open_alvary.models import (
    Applicability,
    CheckItemResult,
    Currentness,
    EvidenceUnit,
)


def item(result, **kw):
    return CheckItemResult(index=0, result=result, **kw)


def cur(state, basis="provision"):
    return Currentness(state=state, basis=basis)


def test_result_table():
    assert interpret_currentness(item("unchanged")) == (A.CONTINUE_CHECKS,)
    assert interpret_currentness(item("newer_version", same_words=True)) == (
        A.REASSESS_REPLACEMENT_AND_INVALIDATE,)
    assert interpret_currentness(item("span_mismatch")) == (A.REJECT_CITATION_REFETCH_REVALIDATE,)
    for r in ("unavailable", "withdrawn"):
        assert interpret_currentness(item(r)) == (A.REMOVE_EVIDENCE_AND_INVALIDATE_DEPENDANTS,)
    assert interpret_currentness("surprise") == (A.BLOCK_UNRECOGNISED_RESULT,)
    assert interpret_currentness() == ()


def test_span_mismatch_ignores_any_currentness():
    out = interpret_currentness(item("span_mismatch"), currentness=cur("in_force"))
    assert out == (A.REJECT_CITATION_REFETCH_REVALIDATE,)


@pytest.mark.scenario("RDA05")
def test_currentness_states():
    assert interpret_currentness(item("unchanged", currentness=cur("not_in_force"))) == (
        A.CONTINUE_CHECKS, A.EXCLUDE_AS_OPERATIVE_RULE)
    assert interpret_currentness(item("unchanged", currentness=cur("in_force"))) == (
        A.CONTINUE_CHECKS, A.VERIFY_PROVISION_BASIS_APPLICABILITY_AUTHORITY)
    for s in ("unknown", "contested", "partly_in_force"):
        assert A.RESTRICT_CONCLUSION_AND_SEEK_EVIDENCE in interpret_currentness(
            currentness=cur(s))
    record_only = interpret_currentness(currentness=cur("in_force", "record"))
    assert record_only == (A.VERIFY_PROVISION_BASIS_APPLICABILITY_AUTHORITY,
                           A.RESTRICT_CONCLUSION_AND_SEEK_EVIDENCE)
    none_basis = interpret_currentness(currentness=Currentness(state="in_force", basis="none"))
    assert none_basis == record_only


def test_applicability_binds():
    for b in ("unknown", "not_bound"):
        out = interpret_currentness(item("unchanged", applicability=Applicability(binds=b)))
        assert A.NOT_ESTABLISHED_GOVERNING_RULE in out
    out = interpret_currentness(item("unchanged", applicability=Applicability(binds="bound")))
    assert A.NOT_ESTABLISHED_GOVERNING_RULE not in out
    assert interpret_currentness(applicability=Applicability()) == ()


def test_pack_statuses_are_not_check_results():
    assert interpret_currentness(pack_status="unsupported_scope") == (
        A.OFFER_DOCUMENT_ONLY_OR_PROFESSIONAL_PATH,)
    assert interpret_currentness(pack_status="no_result") == (
        A.BOUNDED_REFORMULATION_AND_SOURCE_DISCOVERY,)
    assert interpret_currentness(pack_status="degraded") == (
        A.RECORD_DEGRADED_COMPONENT_CHECK_ADEQUACY,)
    assert interpret_currentness(pack_status="results") == ()
    assert interpret_currentness(pack_status="weird") == (A.BLOCK_UNRECOGNISED_RESULT,)
    assert interpret_currentness(pack_status="results", coverage_degraded=True) == (
        A.RECORD_DEGRADED_COMPONENT_CHECK_ADEQUACY,)
    assert interpret_currentness("unsupported_scope") == (A.BLOCK_UNRECOGNISED_RESULT,)


def test_incomplete_evidence_and_dedupe():
    assert interpret_currentness(evidence_complete=False) == (
        A.FETCH_CONTEXT_OR_WITHHOLD_CONCLUSION,)
    assert interpret_currentness(evidence_complete=True) == ()
    out = interpret_currentness(pack_status="degraded", coverage_degraded=True)
    assert out == (A.RECORD_DEGRADED_COMPONENT_CHECK_ADEQUACY,)


@pytest.mark.parametrize(("exc", "action"), [
    (e.RateLimited(), A.SCHEDULE_DURABLE_WAIT),
    (e.RequestTimeout(), A.SCHEDULE_DURABLE_WAIT),
    (e.TemporarilyUnavailable(), A.SCHEDULE_DURABLE_WAIT),
    (e.ProviderServerError(), A.SCHEDULE_DURABLE_WAIT),
    (e.PublicationChanged(), A.SCHEDULE_DURABLE_WAIT),
    (e.RetryLater(datetime.now(UTC)), A.SCHEDULE_DURABLE_WAIT),
    (e.InvalidCredentials(), A.CREDENTIAL_OR_ACCESS_ACTION_REQUIRED),
    (e.EntitlementLapsed(), A.CREDENTIAL_OR_ACCESS_ACTION_REQUIRED),
    (e.Withdrawn(), A.REMOVE_EVIDENCE_AND_INVALIDATE_DEPENDANTS),
    (e.NotFound(), A.REMOVE_EVIDENCE_AND_INVALIDATE_DEPENDANTS),
    (e.ResultTooLarge(), A.BLOCK_UNRECOGNISED_RESULT),
])
def test_action_for_error(exc, action):
    assert action_for_error(exc) == action


def unit(text="Ärliga avtal: ten days' notice", start=100):
    n = len(text.encode())
    return EvidenceUnit(text=text, text_start_byte=start, text_end_byte=start + n,
                        span_hash="H", start_byte=start, end_byte=start + n + 50)


def test_quote_verification_by_utf8_byte_range():
    u = unit()
    quote = "ten days' notice"
    rng = find_quote_byte_range(u, quote)
    assert rng is not None
    assert rng[0] == 100 + len("Ärliga avtal: ".encode())
    assert rng[0] - 100 != u.text.index(quote)  # type: ignore[union-attr]
    assert verify_quote(u, quote, *rng)
    assert not verify_quote(u, quote, rng[0] + 1, rng[1] + 1)
    assert not verify_quote(u, "ten days", *rng)
    assert not verify_quote(u, quote, 50, 60)
    assert not verify_quote(u, quote, rng[1], rng[0])
    assert find_quote_byte_range(u, "absent") is None
    assert find_quote_byte_range(u, "") is None


def test_quote_unverifiable_when_offsets_inconsistent_or_missing():
    bad = EvidenceUnit(text="abc", text_start_byte=0, text_end_byte=99)
    assert find_quote_byte_range(bad, "abc") is None and not verify_quote(bad, "abc", 0, 3)
    none = EvidenceUnit(text="abc")
    assert find_quote_byte_range(none, "abc") is None and not verify_quote(none, "abc", 0, 3)
