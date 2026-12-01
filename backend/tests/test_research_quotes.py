"""Tolerant quote location (research-quality Requirement 4.1 to 4.3).

A model's quote is found through a normalised copy of the passage, and the
passage's own exact text at that span is what gets stored and validated.
"""
from app.research.quotes import MIN_PART_CHARS, locate

PASSAGE = (
    "Section 12. The landlord’s notice must be given in writing\n"
    "  at least thirty days before the tenancy ends — unless the tenant agrees otherwise."
)


def exact(span):
    """The passage bytes at the span, decoded: what the validator will compare."""
    return PASSAGE.encode("utf-8")[span.byte_start:span.byte_end].decode("utf-8")


def test_exact_quote_is_found_at_its_byte_range():
    quote = "notice must be given in writing"
    span = locate(PASSAGE, quote)
    assert span is not None
    assert span.text == quote
    assert exact(span) == quote


def test_curly_apostrophe_matches_a_straight_one_and_stores_the_curly_original():
    span = locate(PASSAGE, "The landlord's notice must be given")
    assert span is not None
    assert span.text == "The landlord’s notice must be given"
    assert exact(span) == span.text


def test_line_breaks_and_runs_of_spaces_match_one_space():
    span = locate(PASSAGE, "given in writing at least thirty days")
    assert span is not None
    assert span.text == "given in writing\n  at least thirty days"
    assert exact(span) == span.text


def test_em_dash_matches_a_hyphen():
    span = locate(PASSAGE, "before the tenancy ends - unless the tenant agrees")
    assert span is not None
    assert "—" in span.text
    assert exact(span) == span.text


def test_non_breaking_space_and_en_dash():
    passage = "Payment is due within 30 days of the invoice, pages 3–5 apply."
    span = locate(passage, "due within 30 days of the invoice, pages 3-5")
    assert span is not None
    assert span.text == "due within 30 days of the invoice, pages 3–5"


def test_unicode_normal_forms_match():
    passage = "The café owner shall keep records for the inspector."  # decomposed é
    span = locate(passage, "The café owner shall keep records")  # composed é
    assert span is not None
    assert span.text == "The café owner shall keep records"


def test_ellipsis_joins_two_exact_parts_in_order():
    span = locate(
        PASSAGE, "notice must be given in writing … unless the tenant agrees otherwise")
    assert span is not None
    assert span.text.startswith("notice must be given in writing")
    assert span.text.endswith("unless the tenant agrees otherwise")
    assert exact(span) == span.text
    three_dots = locate(
        PASSAGE, "notice must be given in writing ... unless the tenant agrees otherwise")
    assert three_dots == span


def test_ellipsis_parts_out_of_order_are_not_found():
    assert locate(
        PASSAGE, "unless the tenant agrees otherwise … notice must be given in writing") is None


def test_an_ellipsis_part_shorter_than_the_minimum_is_refused():
    assert MIN_PART_CHARS == 20
    assert locate(PASSAGE, "notice must be given in writing … otherwise") is None
    assert locate(PASSAGE, "The landlord … agrees otherwise") is None


def test_a_short_quote_without_an_ellipsis_has_no_minimum():
    span = locate(PASSAGE, "thirty days")
    assert span is not None and span.text == "thirty days"
    whole = locate("Thirty days.", "Thirty days.")
    assert whole is not None
    assert (whole.byte_start, whole.byte_end) == (0, len("Thirty days."))


def test_no_match_returns_none_never_a_whole_range():
    assert locate(PASSAGE, "a sixty day cooling-off period applies") is None
    assert locate(None, "notice must be given in writing") is None
    assert locate("", "notice must be given in writing") is None
    assert locate(PASSAGE, "") is None
    assert locate(PASSAGE, "   ") is None


def test_case_and_words_are_not_folded():
    assert locate(PASSAGE, "NOTICE MUST BE GIVEN IN WRITING") is None
    assert locate(PASSAGE, "notice may be given in writing at least") is None


def test_byte_offsets_are_utf8_bytes():
    passage = "Zoë’s tenancy: the landlord’s notice must be in writing."
    span = locate(passage, "the landlord's notice must be in writing")
    assert span is not None
    raw = passage.encode("utf-8")
    assert raw[span.byte_start:span.byte_end].decode("utf-8") == span.text
    assert span.byte_start != passage.index("the landlord")  # characters differ from bytes


def test_zero_width_characters_are_ignored():
    passage = "The tenant​ shall pay the rent on the first day."
    span = locate(passage, "The tenant shall pay the rent")
    assert span is not None
    assert span.text == "The tenant​ shall pay the rent"
