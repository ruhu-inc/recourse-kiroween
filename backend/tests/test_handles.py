"""Handle rules (docs/14 sections 3-5): one definition, used everywhere."""

import pytest

from app.services import handles as h


@pytest.mark.parametrize(
    "raw,canonical",
    [
        ("hale-okafor", "hale-okafor"),
        ("  @Hale-Okafor ", "hale-okafor"),
        ("abc", "abc"),
        ("a" * 30, "a" * 30),
        ("h-1", "h-1"),
    ],
)
def test_valid_handles_come_back_canonical(raw, canonical):
    assert h.validate(raw) == canonical


@pytest.mark.parametrize(
    "raw",
    [
        "ab",
        "a" * 31,
        "-hale",
        "hale-",
        "hale--okafor",
        "1hale",
        "hale_okafor",
        "hale okafor",
        "hälé",
        "hale.okafor",
        "",
        "@",
    ],
)
def test_bad_formats_are_refused(raw):
    with pytest.raises(h.HandleError) as err:
        h.validate(raw)
    assert err.value.code == "invalid_format"


@pytest.mark.parametrize(
    "raw",
    [
        "admin",
        "adm1n",
        "login",
        "settings",
        "support",
        "court",
        "judge",
        "nba",
        "sra",
        "recourse-law",
        "official-firm",
        "hale-verified",
        "unofficial",
        "operator-desk",
    ],
)
def test_reserved_words_and_their_look_alikes_are_refused(raw):
    with pytest.raises(h.HandleError) as err:
        h.validate(raw)
    assert err.value.code == "reserved"


def test_look_alikes_share_a_skeleton():
    same = {"hale-okafor", "ha1e-okafor", "hale0kafor", "haleokafor", "haIe-okafor".lower()}
    assert len({h.skeleton(x) for x in same}) == 1
    assert h.skeleton("modern") == h.skeleton("rnodern")
    assert h.skeleton("hale-okafor") != h.skeleton("hale-okafar")


def test_the_pattern_matches_the_database_check():
    # The migration and model use this exact pattern in their CHECK constraint.
    from app.models.professional import AgentHandle

    checks = [
        c.sqltext.text
        for c in AgentHandle.__table__.constraints
        if getattr(c, "name", "") == "ck_agent_handles_format"
    ]
    assert checks and h.PATTERN.strip("^$") in checks[0]


def test_suggestions_are_valid_whole_words_and_never_claim_status():
    out = h.suggestions(
        "Hale & Okafor LLP — Official",
        jurisdictions=["Lagos, Nigeria"],
        practice_areas=["contracts"],
    )
    assert out and all(h.validate(s) == s for s in out)
    assert not any("official" in s or "verified" in s for s in out)
    long = h.suggestions(
        "Acceptance Test Firm Eighth November Synthetic Only", practice_areas=["contracts"]
    )
    assert all(len(s) <= 30 for s in long)
    assert all(not s.endswith(("-contr", "-synth")) for s in long)


def test_numbered_stays_within_the_limit():
    assert h.numbered("a" * 30, 12) == "a" * 27 + "-12"
    assert h.validate(h.numbered("hale-okafor", 2)) == "hale-okafor-2"
