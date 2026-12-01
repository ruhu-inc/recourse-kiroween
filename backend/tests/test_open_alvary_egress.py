from datetime import date

import pytest
from pydantic import ValidationError

from app.legal.open_alvary import ResearchQuery, errors
from app.legal.open_alvary.egress import check_identifier, check_text


def ok(**kw):
    kw.setdefault("q", "notice period termination services contract")
    kw.setdefault("as_of", date(2026, 11, 8))
    return ResearchQuery(**kw)


@pytest.mark.scenario("RDA08")
@pytest.mark.parametrize("text", [
    "ask jane.doe@example.com about the notice",
    "see https://client.example/contract.pdf termination",
    "see www.client-site.com termination",
    "call +46 70 123 45 67 about notice",
    "account 123456789012 termination",
    "pay to SE45 5000 0000 0583 9825 7466 termination",
    "GB82WEST12345698765432 contract",
    "ref 12345678",
    "x" * 501,
    "   ",
    "bad\x00control",
])
def test_confidential_or_malformed_queries_rejected(text):
    with pytest.raises(errors.EgressRejected) as ei:
        check_text(text)
    assert "jane" not in str(ei.value)


@pytest.mark.parametrize("text", [
    "Directive 2016/679 article 6(1) lawful basis",
    "Contracts Act 1915:218 section 36 unfair terms",
    "notice period for termination of a services contract",
])
def test_legal_issue_text_passes(text):
    assert check_text(text) == text


def test_identifier_rules():
    assert check_identifier("SE/Act 1990:409", field="citation") == "SE/Act 1990:409"
    for bad in ("", "a@b.co", "https://x.example/y", "x" * 513):
        with pytest.raises(errors.EgressRejected):
            check_identifier(bad, field="citation")


def test_as_of_must_be_explicit_or_recorded_omission():
    with pytest.raises(ValidationError):
        ResearchQuery(q="notice period")
    with pytest.raises(ValidationError):
        ResearchQuery(q="notice period", as_of=date(2026, 1, 1), as_of_omitted=True)
    omitted = ResearchQuery(q="notice period", as_of_omitted=True)
    assert omitted.limitations == ("as_of_omitted",)
    assert ok().limitations == ()


def test_scope_applicable_needs_exactly_one_jurisdiction():
    with pytest.raises(ValidationError):
        ok(scope="applicable")
    with pytest.raises(ValidationError):
        ok(scope="applicable", jurisdictions=("se", "fi"))
    assert ok(scope="applicable", jurisdictions=("se",)).scope == "applicable"


def test_other_limits_and_no_document_field():
    with pytest.raises(ValidationError):
        ok(jurisdictions=tuple(f"j{i}" for i in range(11)))
    with pytest.raises(ValidationError):
        ok(year_from=2020, year_to=2010)
    with pytest.raises(ValidationError):
        ok(max_units=26)
    with pytest.raises(ValidationError):
        ok(max_evidence_bytes=100)
    with pytest.raises(ValidationError):
        ok(source_id="https://x.example/y")
    with pytest.raises(ValidationError):
        ResearchQuery(q="x", as_of_omitted=True, document_bytes=b"abc")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        ok(q="mail me@x.com")
