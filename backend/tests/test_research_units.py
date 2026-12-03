"""Pure research logic (query minimisation, rights, guard) and the guarded chat."""
import json
from datetime import date

import pytest

from app.research import ledger, legal_guard, queries
from app.research.changes import classify
from app.research.retrieval import match_jurisdiction
from tests.conftest import personal_agent, requires_pg

AS_OF = date(2026, 11, 9)
NARRATIVE = "My supplier Acme Ltd says I owe 5000 euros for the delivery in March"


def mini(phrasing, facts=None, narrative=NARRATIVE, **kw):
    return queries.minimise(
        phrasing, narrative=narrative, facts=facts or {}, jurisdiction="ng", as_of=AS_OF,
        as_of_omitted=False, **kw)


@pytest.mark.parametrize("phrasing,code", [
    ("", "empty"),
    ("termination of the agreement with Acme", "possible_name"),
    ("dispute about 5000 euros", "amount"),
    ("pay $40 on time", "amount"),
    ("see https://example.org/x for the notice rule", "egress_policy"),
    ("contact me at a@b.co about notice", "egress_policy"),
    ("account 123456789 notice", "egress_policy"),
    ("my supplier acme ltd says i owe", "narrative_copy"),
    ("x " * 30, "narrative_length"),
])
def test_unsafe_phrasings_are_refused_with_a_code_only(phrasing, code):
    result = mini(phrasing)
    assert isinstance(result, queries.Rejected) and result.code == code
    assert phrasing.strip() not in repr(result) or not phrasing.strip()


def test_private_fact_values_are_refused_but_generic_ones_allowed():
    facts = {"counterparty": "Globex", "contract_type": "services contract"}
    assert mini("notice under globex arrangement", facts).code == "private_fact_value"
    ok = mini("notice for ending a services contract", facts)
    assert not isinstance(ok, queries.Rejected)
    accepted, query = ok
    assert accepted.q == query.q
    assert query.scope == "applicable" and query.jurisdictions == ("ng",)
    assert query.as_of == AS_OF and query.max_units is None


def test_acronyms_and_a_leading_capital_are_allowed():
    assert not isinstance(mini("Termination notice under VAT rules"), queries.Rejected)


def test_partition_dedupes_and_collects_codes():
    accepted, codes = queries.partition(
        ["termination by notice", "termination by notice", "Acme Ltd breach"],
        narrative=NARRATIVE, facts={}, jurisdiction="ng", as_of=AS_OF, as_of_omitted=False)
    assert accepted == ["termination by notice"] and codes == ["possible_name"]


@pytest.mark.scenario("RDA04")
def test_as_of_omission_is_recorded_not_hidden():
    result = queries.minimise(
        "termination by notice", narrative="", facts={}, jurisdiction="ng", as_of=None,
        as_of_omitted=True)
    assert not isinstance(result, queries.Rejected)
    assert result[1].limitations == ("as_of_omitted",)


@pytest.mark.parametrize("licence,expected", [
    (None, (False, False)), ({}, (False, False)), ("", (False, False)),
    ({"name": "x"}, (True, False)), ("CC-BY", (True, False)),
    ({"quotation_allowed": False}, (False, False)),
    ({"name": "x", "export_allowed": True}, (True, True)),
])
def test_unknown_rights_are_not_permission(licence, expected):
    assert ledger.derive_rights(licence) == expected


def test_change_event_classification_is_conservative():
    assert classify({"type": "source_withdrawn", "source_id": "s"}) == ("withdrawn", {"s"})
    assert classify({"kind": "feed_reset"})[0] == "reset"
    kind, refs = classify({"event_type": "something_new", "version": {"version_id": "v9"}})
    assert kind == "changed" and refs == {"v9"}
    assert classify({})[0] == "changed"


@pytest.mark.parametrize("text", [
    "The law says you must give thirty days notice.",
    "Under the Consumer Rights Act you can cancel within 14 days.",
    "Section 12 of the Contracts Act requires written notice.",
    "That clause is probably unenforceable.",
    "You are legally entitled to a refund.",
])
def test_guard_replaces_unsourced_legal_statements(text):
    shown, guarded = legal_guard.guard(text)
    assert guarded and shown == legal_guard.GUARDED_TEXT
    assert "research check" in shown and "button" in shown
    # Leads with help, without internal words.
    assert shown.startswith("Here is what we can do now")
    assert "corpus" not in shown and "sourced legal evidence" not in shown


@pytest.mark.parametrize("text", [
    "Thanks. Could you tell me which country this concerns?",
    "A scoped preparation response.",
    "Please upload the signed contract and note the dates you remember.",
])
def test_guard_leaves_preparation_help_alone(text):
    assert legal_guard.guard(text) == (text, False)


@requires_pg
async def test_chat_reply_that_states_law_is_replaced_and_marked(session):
    from app.llm.base import ModelRole
    from app.llm.mock_provider import MockProvider
    from app.models.conversation import ConversationTurn
    from app.services import conversation_work as work
    from app.services import inquiry_service as inquiries
    from app.workers import processor

    class Provider(MockProvider):
        async def complete(self, messages, *, role=ModelRole.PRIMARY, **kwargs):
            out = json.dumps({"facts": []}) if role == ModelRole.BULK else (
                "The law says your landlord must return the deposit within 30 days.")
            return self.result(messages, out, role=role)

    personal = await personal_agent(session)
    matter = await inquiries.create_inquiry(session, owner_user_id=personal.owner_user_id)
    request, job = await work.enqueue(
        session, inquiry_id=matter.id, owner_user_id=personal.owner_user_id,
        client_request_id="c1", message="Can my landlord keep my deposit?")
    matter_id = matter.id
    claim = await processor.claim_job(session, job.id)
    await processor.process(session, Provider(), claim)
    turns = await inquiries.timeline(
        session, inquiry_id=matter_id, owner_user_id=personal.owner_user_id)
    reply = next(t for t in turns if t.role == "agent")
    assert isinstance(reply, ConversationTurn)
    assert reply.text == legal_guard.GUARDED_TEXT
    data = json.loads(reply.data)
    assert data["guarded"] is True and data["is_legal_authority"] is False
    assert "landlord" not in reply.text


# ------------------------------------------- matching a matter to the corpus


CATALOGUE = [{"id": "ng", "name": "Nigeria", "country_code": "NG"},
             {"id": "rw", "name": "Rwanda", "country_code": "RW"},
             {"id": "ne", "name": "Niger", "country_code": "NE"}]


@pytest.mark.parametrize("written,expected", [
    ("ng", "ng"), ("NG", "ng"), ("Nigeria", "ng"), ("  nigeria ", "ng"),
    ("Lagos, Nigeria", "ng"), ("Kigali (Rwanda)", "rw"), ("Federal Republic of Nigeria", "ng"),
    ("Niger", "ne"), ("Niger State, Nigeria", None),
    ("Nigerian", None), ("Ghana", None), ("Nigeria and Rwanda", None), ("", None),
])
def test_a_matter_jurisdiction_matches_one_corpus_id_or_none(written, expected):
    assert match_jurisdiction(written, ["ng", "rw", "ne"], CATALOGUE) == expected


def test_only_covered_jurisdictions_match():
    assert match_jurisdiction("Niger", ["ng", "rw"], CATALOGUE) is None
    assert match_jurisdiction("Nigeria", ["ng"], []) is None
