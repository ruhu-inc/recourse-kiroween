"""Whole documents in whole clauses (research-quality Requirement 5): pure rules."""
import pytest

from app.research.document_index import (
    ANCHOR_PART_CHARS,
    FALLBACK_WINDOW_ANCHORS,
    IndexedAnchor,
    IssueNeed,
    clause_units,
    defined_terms,
    heading_level,
    is_absence_claim,
    select_units,
    windows,
)


def anchors(texts, pages=None):
    return [IndexedAnchor(anchor_id=f"a{n}", reading_id="r1", position=n,
                          page=(pages[n] if pages else None), block_ref=f"p{n}", text=t)
            for n, t in enumerate(texts)]


def contract(clauses=25, filler=3):
    """A contract with a definitions clause and `clauses` numbered clauses, each a
    heading, numbered sub-clauses and plain paragraphs. Clause 23 caps liability."""
    texts = ["SERVICES AGREEMENT", "This agreement is made between the parties named below.",
             "1. DEFINITIONS",
             '"Deposit" means the sum paid by the Customer on signing.',
             '"Services" means the services described in Schedule 1.',
             '"Fees" means the charges set out in Schedule 2.']
    for n in range(2, clauses + 1):
        if n == 23:
            texts += ["23. LIMITATION OF LIABILITY",
                      "23.1 The Supplier's total liability shall not exceed the Fees paid "
                      "in the twelve months before the claim.",
                      "23.2 Clause 23.1 does not apply to fraud or death or personal injury "
                      "caused by negligence."]
            continue
        texts.append(f"{n}. GENERAL TERMS {n}")
        texts += [f"{n}.{k} The parties shall cooperate in good faith on matter {n}-{k}."
                  for k in range(1, filler + 1)]
    return anchors(texts)


@pytest.mark.parametrize(("text", "level"), [
    ("12. TERMINATION", 1), ("12.3 Either party may end this", 2), ("Clause 7 Notices", 1),
    ("ARTICLE 5", 1), ("Schedule 2", 1), ("LIMITATION OF LIABILITY", 1),
    ("Governing Law", 1), ("The tenant shall pay rent monthly.", None),
    ("the parties agree as follows:", None), ("", None),
])
def test_heading_rules(text, level):
    assert heading_level(text) == level


def test_every_anchor_of_a_long_contract_is_in_exactly_one_unit():
    a = contract()
    assert len(a) > 100
    units = clause_units(a, reading_index=1)
    seen = [x.anchor_id for u in units for x in u.anchors]
    assert seen == [x.anchor_id for x in a]
    assert units[0].heading == "SERVICES AGREEMENT"


def test_a_clause_unit_keeps_its_carve_out():
    units = clause_units(contract(), reading_index=1)
    [cap] = [u for u in units if u.heading == "23. LIMITATION OF LIABILITY"]
    assert "does not apply to fraud" in cap.text
    assert "shall not exceed the Fees" in cap.text


def test_definitions_unit_and_terms():
    units = clause_units(contract(), reading_index=1)
    [defs] = [u for u in units if u.is_definitions]
    assert defs.heading == "1. DEFINITIONS"
    assert {"Deposit", "Services", "Fees"} <= defined_terms(units)


def test_no_headings_falls_back_to_fixed_windows():
    a = anchors([f"plain sentence number {n} about the lease." for n in range(20)])
    units = clause_units(a, reading_index=1)
    assert [len(u.anchors) for u in units] == [FALLBACK_WINDOW_ANCHORS, 8, 4]


def test_a_document_that_fits_is_sent_whole():
    units = clause_units(contract(clauses=4), reading_index=1)
    sel = select_units(units, [IssueNeed("i1", "Is the supplier's liability capped?")],
                       budget_chars=10**6)
    assert sel.sent == {u.ref for u in units}
    assert not sel.partly_sent


def test_a_large_document_sends_the_relevant_clause_whole_with_its_definitions():
    units = clause_units(contract(), reading_index=1)
    total = sum(u.chars for u in units)
    sel = select_units(units, [IssueNeed("i1", "Is the supplier's total liability capped?")],
                       budget_chars=total // 3)
    [cap] = [u for u in units if u.heading == "23. LIMITATION OF LIABILITY"]
    [defs] = [u for u in units if u.is_definitions]
    assert cap.ref in sel.sent
    assert defs.ref in sel.sent  # clause 23 uses "Fees", which is defined
    assert len(sel.sent) < len(units)
    sent_text = " ".join(str(d["text"]) for d in sel.descriptors)
    assert "does not apply to fraud" in sent_text
    # Document order, so the model reads clauses in sequence.
    positions = [int(str(d["anchor_id"])[1:]) for d in sel.descriptors]
    assert positions == sorted(positions)
    assert all(d["unit"] for d in sel.descriptors)


def test_planner_anchors_and_window_picks_come_first():
    units = clause_units(contract(), reading_index=1)
    by_heading = {u.heading: u for u in units}
    target = by_heading["7. GENERAL TERMS 7"]
    picked = by_heading["9. GENERAL TERMS 9"]
    sel = select_units(
        units, [IssueNeed("i1", "unrelated words entirely", (target.anchors[1].anchor_id,))],
        budget_chars=target.chars + picked.chars, window_picks={"i1": [picked.ref]})
    assert sel.sent == {target.ref, picked.ref}
    assert {d["issue_ids"][0] for d in sel.descriptors} == {"i1"}


def test_a_unit_that_does_not_fit_is_partly_sent_never_cut_mid_passage():
    units = clause_units(contract(), reading_index=1)
    [cap] = [u for u in units if u.heading == "23. LIMITATION OF LIABILITY"]
    budget = len(cap.anchors[0].text) + len(cap.anchors[1].text) + 5
    sel = select_units(units, [IssueNeed("i1", "", (cap.anchors[0].anchor_id,))],
                       budget_chars=budget)
    assert sel.partly_sent == {cap.ref}
    assert [d["text"] for d in sel.descriptors] == [a.text for a in cap.anchors[:2]]


def test_a_long_passage_is_sent_as_continuous_parts():
    long_text = "x" * (ANCHOR_PART_CHARS * 2 + 10)
    units = clause_units(anchors(["1. TERMS", long_text]), reading_index=1)
    sel = select_units(units, [], budget_chars=10**6)
    parts = [d for d in sel.descriptors if d["anchor_id"] == "a1"]
    assert [p["part"] for p in parts] == ["1/3", "2/3", "3/3"]
    assert "".join(str(p["text"]) for p in parts) == long_text


def test_windows_pack_consecutive_units():
    units = clause_units(contract(), reading_index=1)
    groups = windows(units, 600)
    assert [u.ref for g in groups for u in g] == [u.ref for u in units]
    assert all(sum(u.chars for u in g) <= 600 or len(g) == 1 for g in groups)


@pytest.mark.parametrize("statement", [
    "The contract does not contain a limitation of liability clause.",
    "There is no termination clause.",
    "The lease contains no break clause.",
    "The agreement is silent on governing law.",
    "There are no provisions on notice.",
    "The contract has no liability cap.",
    "The agreement makes no provision for refunds.",
])
def test_absence_claims_are_recognised(statement):
    assert is_absence_claim(statement)


@pytest.mark.parametrize("statement", [
    "The Supplier's liability is capped at the Fees paid in twelve months.",
    "Notice must be given no later than thirty days before the end.",
    "The tenant is liable for missing payments.",
    "Clause 23.1 does not apply to fraud.",
])
def test_ordinary_statements_are_not_absence_claims(statement):
    assert not is_absence_claim(statement)
