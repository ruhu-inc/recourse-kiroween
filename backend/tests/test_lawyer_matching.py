"""Suggesting lawyers from what the person has told the app about their matter."""
from app.services.lawyer_matching import Candidate, rank, tokens


def _c(name, places, areas):
    return Candidate(agent_id=name, display_name=name, owner_display_name=name,
                     jurisdictions=list(places), practice_areas=list(areas))


HOUSING = _c("Hale Housing Desk", ["England & Wales"], ["housing", "landlord_and_tenant"])
CONTRACTS = _c("Lagos Contracts", ["Lagos"], ["contracts"])
SCOTS = _c("Glasgow Consumer", ["Scotland"], ["consumer"])


def test_words_meet_across_forms():
    assert tokens("tenancy deposit") & tokens("landlord_and_tenant")
    assert tokens("our contract") & tokens("contracts")


def test_the_matter_jurisdiction_and_its_words_rank_and_explain():
    out = rank([CONTRACTS, SCOTS, HOUSING], jurisdiction="England & Wales",
               context="My tenancy deposit was not returned by the landlord", query="")
    assert [m.candidate.display_name for m in out] == ["Hale Housing Desk"]
    assert out[0].reasons[0] == "Acts in England & Wales"
    assert any(r.startswith("Handles") for r in out[0].reasons)


def test_a_search_alone_finds_by_area_place_or_name():
    assert [m.candidate.display_name for m in rank([HOUSING, CONTRACTS, SCOTS], jurisdiction=None,
            context="", query="contract dispute in Lagos")] == ["Lagos Contracts"]
    assert [m.candidate.display_name for m in rank([HOUSING, CONTRACTS], jurisdiction=None,
            context="", query="Hale")] == ["Hale Housing Desk"]


def test_with_nothing_to_go_on_everyone_is_listed_by_name():
    out = rank([SCOTS, HOUSING, CONTRACTS], jurisdiction=None, context="", query="")
    assert [m.candidate.display_name for m in out] == [
        "Glasgow Consumer", "Hale Housing Desk", "Lagos Contracts"]
    assert all(m.reasons == [] for m in out)
