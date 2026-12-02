"""Deterministic unit & API tests for EU/US/UK multi-jurisdiction legal retrieval
and Vertex AI / Gemini Google Search Grounding.

All external HTTP and Vertex/Gemini SDK calls are mocked — zero live network calls.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from google.genai import types
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.api import grounded_research as grounded_api
from app.core.auth import Principal, get_principal
from app.core.config import Settings, get_settings
from app.db.session import get_session
from app.main import create_app
from app.research.jurisdictions import (
    NON_BINDING_NOTICE,
    AuthorityHit,
    EUEurLexAdapter,
    GoogleGroundingAdapter,
    JurisdictionRegistry,
    UKLegislationAdapter,
    USCourtListenerAdapter,
    USECFRAdapter,
    build_registry,
    celex_to_eli_url,
    minimize_legal_query,
)
from app.services import inquiry_service


def _settings(**kw: Any) -> Settings:
    return Settings(_env_file=None, **kw)


# ---------------------------------------------------------------------------
# 1. PII & Narrative Minimization
# ---------------------------------------------------------------------------


def test_minimize_strips_pii_party_names_amounts_and_addresses() -> None:
    raw = (
        "My client John Smith (john.smith@acme-corp.com, +1 415-555-0199) "
        "paid $4,500 and £1,200 to Oakwood Properties LLC at 123 Main Street "
        "under Account #ACC-99887766 regarding California Civil Code security deposit return "
        "and landlord Maria Garcia refused refund."
    )
    res = minimize_legal_query(raw, jurisdiction="US-CA", private_terms=("Oakwood", "99887766"))
    lowered = res.query.lower()

    for forbidden in (
        "john",
        "smith",
        "john.smith@acme-corp.com",
        "415-555-0199",
        "4,500",
        "1,200",
        "oakwood",
        "123 main",
        "99887766",
        "maria",
        "garcia",
    ):
        assert forbidden not in lowered, f"Leaked private token {forbidden!r} in {res.query!r}"

    assert "california civil code" in lowered
    assert "security deposit" in lowered
    assert res.was_minimized is True
    assert "email" in res.redactions
    assert "currency_amount" in res.redactions
    assert "party_entity" in res.redactions
    assert "address" in res.redactions


def test_minimize_preserves_statutory_and_eu_us_legal_terms() -> None:
    res = minimize_legal_query(
        "GDPR Article 15 data subject access request and EU AI Act high-risk obligations",
        jurisdiction="EU",
    )
    assert "GDPR" in res.query
    assert "Article 15" in res.query
    assert "AI Act" in res.query


def test_minimize_truncates_long_matter_narrative() -> None:
    long_narrative = " ".join(
        [
            "In our residential lease dispute the tenant requested return of the security deposit",
            "after moving out on time and leaving the apartment clean with photos and receipts",
            "showing no wear and tear beyond ordinary use while the landlord withheld funds",
            "without providing an itemized statement or receipts within statutory deadlines",
            "under California Civil Code section 1950.5 and local municipal rent stabilization",
            "ordinances requiring interest payments and statutory bad faith damages.",
        ]
        * 3
    )
    res = minimize_legal_query(long_narrative, jurisdiction="US-CA")
    assert len(res.query) <= 180
    assert len(res.query.split()) <= 24
    assert "narrative_truncated" in res.redactions


def test_minimize_strips_urls_ibans_ssns_and_falls_back_to_topic() -> None:
    pii_only = "alice@example.org https://private.example/doc/1 DE89370400440532013000 123-45-6789"
    with pytest.raises(ValueError, match="no searchable legal issue"):
        minimize_legal_query(pii_only)

    with_topic = minimize_legal_query(pii_only, jurisdiction="EU", topic="GDPR data erasure")
    assert with_topic.query == "GDPR data erasure"
    assert "fallback_to_topic" in with_topic.redactions
    assert "email" in with_topic.redactions
    assert "url" in with_topic.redactions
    assert "iban" in with_topic.redactions


# ---------------------------------------------------------------------------
# 2. Provenance Separation & Fail-Closed Config Defaults
# ---------------------------------------------------------------------------


def test_authority_hit_enforces_strict_provenance_separation() -> None:
    for prov in ("public_api", "web_grounded"):
        with pytest.raises(ValidationError, match="open_alvary_official"):
            AuthorityHit(
                source_api="test",
                jurisdiction="EU",
                title="Test",
                citation="Cite",
                url="https://eur-lex.europa.eu/eli/reg/2016/679/oj",
                snippet="Snippet",
                provenance=prov,
                verified_official_corpus=True,
            )

    official = AuthorityHit(
        source_api="open_alvary",
        jurisdiction="EU",
        title="Official",
        citation="Reg 2016/679",
        url="https://eur-lex.europa.eu/eli/reg/2016/679/oj",
        snippet="Official verified text",
        provenance="open_alvary_official",
        verified_official_corpus=True,
    )
    assert official.verified_official_corpus is True

    with pytest.raises(ValidationError, match="http"):
        AuthorityHit(
            source_api="eurlex",
            jurisdiction="EU",
            title="Bad URL",
            citation="Cite",
            url="javascript:alert(1)",
            snippet="Snippet",
            provenance="public_api",
        )


def test_config_defaults_fail_closed_in_all_environments() -> None:
    for env in ("development", "staging", "production"):
        s = _settings(environment=env)
        assert s.web_grounding_enabled is False
        assert s.eu_us_legal_adapters_enabled is False


# ---------------------------------------------------------------------------
# 3. EU EUR-Lex Adapter
# ---------------------------------------------------------------------------


def test_celex_to_eli_url_resolution() -> None:
    assert celex_to_eli_url("32016R0679") == "https://eur-lex.europa.eu/eli/reg/2016/679/oj"
    assert celex_to_eli_url("32024R1689") == "https://eur-lex.europa.eu/eli/reg/2024/1689/oj"
    assert celex_to_eli_url("32011L0083") == "https://eur-lex.europa.eu/eli/dir/2011/83/oj"
    assert celex_to_eli_url("32004R0261") == "https://eur-lex.europa.eu/eli/reg/2004/261/oj"
    assert celex_to_eli_url("invalid") is None


async def test_eu_eurlex_sparql_search_minimizes_query_and_resolves_eli() -> None:
    captured_params: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_params.append(str(request.url))
        return httpx.Response(
            200,
            json={
                "results": {
                    "bindings": [
                        {
                            "celex": {"value": "32016R0679"},
                            "title": {
                                "value": (
                                    "Regulation (EU) 2016/679 General Data Protection Regulation"
                                )
                            },
                            "date": {"value": "2016-04-27"},
                        }
                    ]
                }
            },
        )

    adapter = EUEurLexAdapter(transport=httpx.MockTransport(handler), enabled=True)
    hits = await adapter.search(
        "My client Jane Doe (jane@private.eu) GDPR personal data erasure", limit=3
    )

    assert len(hits) == 1
    assert hits[0].provenance == "public_api"
    assert hits[0].verified_official_corpus is False
    assert hits[0].jurisdiction == "EU"
    assert hits[0].source_api == "eurlex"
    assert hits[0].eli_uri == "https://eur-lex.europa.eu/eli/reg/2016/679/oj"
    assert hits[0].url == "https://eur-lex.europa.eu/eli/reg/2016/679/oj"
    assert captured_params
    assert "jane" not in captured_params[0].lower()
    assert "private.eu" not in captured_params[0].lower()


async def test_eu_eurlex_empty_sparql_resolves_landmark_eli_and_errors_return_empty() -> None:
    empty_transport = httpx.MockTransport(
        lambda req: httpx.Response(200, json={"results": {"bindings": []}})
    )
    adapter = EUEurLexAdapter(transport=empty_transport, enabled=True)
    hits = await adapter.search("EU AI Act high-risk obligations and EU261 flight delay")
    uris = {h.eli_uri for h in hits}
    assert "https://eur-lex.europa.eu/eli/reg/2024/1689/oj" in uris
    assert "https://eur-lex.europa.eu/eli/reg/2004/261/oj" in uris
    assert all(h.provenance == "public_api" and not h.verified_official_corpus for h in hits)

    err_transport = httpx.MockTransport(lambda req: httpx.Response(503))
    err_adapter = EUEurLexAdapter(transport=err_transport, enabled=True)
    assert await err_adapter.search("GDPR") == []


# ---------------------------------------------------------------------------
# 4. US eCFR Adapter
# ---------------------------------------------------------------------------


async def test_us_ecfr_search_and_error_handling() -> None:
    seen_queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_queries.append(request.url.params.get("query", ""))
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "hierarchy": {"title": "29", "part": "541", "section": "541.100"},
                        "headings": {"section": "<b>General rule for executive employees</b>"},
                        "full_text_excerpt": "<p>Overtime salary basis threshold rules.</p>",
                        "starts_on": "2024-07-01",
                    }
                ]
            },
        )

    adapter = USECFRAdapter(transport=httpx.MockTransport(handler), enabled=True)
    hits = await adapter.search("John Smith earned $85,000 FLSA overtime exemption")
    assert len(hits) == 1
    assert hits[0].citation == "29 CFR § 541.100"
    assert hits[0].url == "https://www.ecfr.gov/current/title-29/part-541/section-541.100"
    assert hits[0].provenance == "public_api"
    assert hits[0].verified_official_corpus is False
    assert "<b>" not in hits[0].title and "<p>" not in hits[0].snippet
    assert "john" not in seen_queries[0].lower() and "85,000" not in seen_queries[0]

    fail_adapter = USECFRAdapter(
        transport=httpx.MockTransport(lambda req: httpx.Response(500)), enabled=True
    )
    assert await fail_adapter.search("overtime") == []


# ---------------------------------------------------------------------------
# 5. US CourtListener Adapter
# ---------------------------------------------------------------------------


async def test_us_courtlistener_unconfigured_and_configured_search() -> None:
    unconfigured = USCourtListenerAdapter(api_token="", transport=None, enabled=True)
    assert unconfigured.is_configured is False
    assert await unconfigured.search("Title VII retaliation") == []

    seen_headers: list[httpx.Headers] = []
    seen_q: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(request.headers)
        seen_q.append(request.url.params.get("q", ""))
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "caseName": "Burlington Northern v. White",
                        "citation": ["548 U.S. 53"],
                        "absolute_url": "/opinion/145636/burlington-northern/",
                        "snippet": "<em>Materially adverse</em> retaliation standard.",
                        "dateFiled": "2006-06-22",
                    }
                ]
            },
        )

    adapter = USCourtListenerAdapter(
        api_token="cl-test-token",  # noqa: S106 (test double token)
        transport=httpx.MockTransport(handler),
        enabled=True,
    )
    hits = await adapter.search("client Bob Jones Title VII retaliation")
    assert len(hits) == 1
    assert hits[0].title == "Burlington Northern v. White"
    assert hits[0].citation == "548 U.S. 53"
    assert hits[0].url == "https://www.courtlistener.com/opinion/145636/burlington-northern/"
    assert hits[0].provenance == "public_api"
    assert hits[0].verified_official_corpus is False
    assert seen_headers[0]["authorization"] == "Token cl-test-token"
    assert "bob" not in seen_q[0].lower() and "jones" not in seen_q[0].lower()


# ---------------------------------------------------------------------------
# 6. UK Legislation Adapter
# ---------------------------------------------------------------------------


async def test_uk_legislation_atom_parse_and_xxe_rejection() -> None:
    atom_xml = """<?xml version="1.0" encoding="utf-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom"
          xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata">
      <entry>
        <id>http://www.legislation.gov.uk/id/ukpga/2015/15</id>
        <title>Consumer Rights Act 2015</title>
        <link rel="alternate" type="text/html"
              href="http://www.legislation.gov.uk/ukpga/2015/15/contents"/>
        <summary>An Act to amend the law relating to the rights of consumers.</summary>
        <updated>2025-02-01T00:00:00Z</updated>
        <ukm:Year Value="2015"/>
        <ukm:Number Value="15"/>
      </entry>
    </feed>"""
    adapter = UKLegislationAdapter(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, text=atom_xml)),
        enabled=True,
    )
    hits = await adapter.search("UK consumer rights faulty goods refund")
    assert len(hits) == 1
    assert hits[0].citation == "UKPGA 2015/15"
    assert hits[0].url == "https://www.legislation.gov.uk/ukpga/2015/15/contents"
    assert hits[0].provenance == "public_api"
    assert hits[0].verified_official_corpus is False

    xxe_xml = '<!DOCTYPE foo [<!ENTITY xxe "bad">]><feed xmlns="http://www.w3.org/2005/Atom"/>'
    xxe_adapter = UKLegislationAdapter(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, text=xxe_xml)),
        enabled=True,
    )
    assert await xxe_adapter.search("consumer rights") == []


# ---------------------------------------------------------------------------
# 7. Vertex AI / Gemini Google Search Grounding Adapter
# ---------------------------------------------------------------------------


@dataclass
class _FakeGenAIModels:
    response: Any
    calls: list[dict[str, Any]] = field(default_factory=list)
    should_raise: Exception | None = None

    async def generate_content(
        self,
        *,
        model: str,
        contents: str,
        config: types.GenerateContentConfig,
    ) -> Any:
        self.calls.append({"model": model, "contents": contents, "config": config})
        if self.should_raise is not None:
            raise self.should_raise
        return self.response


def _fake_client(
    response: Any, *, should_raise: Exception | None = None
) -> tuple[Any, _FakeGenAIModels]:
    models = _FakeGenAIModels(response=response, should_raise=should_raise)
    client = SimpleNamespace(aio=SimpleNamespace(models=models))
    return client, models


async def test_google_grounding_fails_closed_when_disabled() -> None:
    called = False

    def factory() -> Any:
        nonlocal called
        called = True
        return SimpleNamespace()

    adapter = GoogleGroundingAdapter(enabled=False, client_factory=factory)
    hits = await adapter.search("California security deposit 21 days", jurisdiction="US-CA")
    assert hits == []
    assert called is False


async def test_google_grounding_extracts_verified_chunks_and_minimizes_prompt() -> None:
    fake_response = SimpleNamespace(
        text="California Civil Code section 1950.5 governs residential security deposits.",
        candidates=[
            SimpleNamespace(
                grounding_metadata=SimpleNamespace(
                    grounding_chunks=[
                        SimpleNamespace(
                            web=SimpleNamespace(
                                uri="https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=CIV&sectionNum=1950.5.",
                                title="California Civil Code § 1950.5",
                            )
                        ),
                        # Non-http URI must be ignored
                        SimpleNamespace(
                            web=SimpleNamespace(uri="ftp://invalid.example/x", title="Invalid")
                        ),
                    ],
                    grounding_supports=[
                        SimpleNamespace(
                            segment=SimpleNamespace(
                                text="Landlords must return security deposits within 21 days."
                            ),
                            grounding_chunk_indices=[0],
                        )
                    ],
                )
            )
        ],
    )
    client, models = _fake_client(fake_response)
    adapter = GoogleGroundingAdapter(
        enabled=True,
        model="gemini-2.5-flash",
        client_factory=lambda: client,
    )

    hits = await adapter.search(
        "My client Sarah Connor (sarah@example.com) paid $3,200 California security deposit",
        jurisdiction="US-CA",
    )

    assert len(hits) == 1
    assert hits[0].provenance == "web_grounded"
    assert hits[0].source_api == "google_search_grounding"
    assert hits[0].verified_official_corpus is False
    assert hits[0].jurisdiction == "US-CA"
    assert "21 days" in hits[0].snippet

    assert len(models.calls) == 1
    prompt_sent = models.calls[0]["contents"]
    assert "sarah" not in prompt_sent.lower()
    assert "3,200" not in prompt_sent
    config_sent = models.calls[0]["config"]
    assert config_sent.tools and config_sent.tools[0].google_search is not None


async def test_google_grounding_never_fabricates_when_no_chunks_returned() -> None:
    empty_response = SimpleNamespace(
        text="General text without grounding chunks",
        candidates=[SimpleNamespace(grounding_metadata=SimpleNamespace(grounding_chunks=[]))],
    )
    client, _ = _fake_client(empty_response)
    adapter = GoogleGroundingAdapter(enabled=True, client_factory=lambda: client)
    assert await adapter.search("New York lease security deposit", jurisdiction="US-NY") == []


# ---------------------------------------------------------------------------
# 8. Multi-Jurisdiction Registry Fan-Out, Detection & Fault Isolation
# ---------------------------------------------------------------------------


class _ExplodingAdapter:
    def __init__(self, code: str) -> None:
        self._meta = EUEurLexAdapter().metadata.model_copy(update={"jurisdiction_code": code})

    @property
    def metadata(self) -> Any:
        return self._meta

    async def search(
        self, query: str, *, limit: int = 4, topic: str | None = None
    ) -> list[AuthorityHit]:
        raise RuntimeError("simulated upstream crash")

    def detect_deadlines(self, text: str) -> list[Any]:
        return []


async def test_registry_fault_isolation_and_jurisdiction_detection() -> None:
    ecfr_transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200,
            json={
                "results": [
                    {
                        "hierarchy": {"title": "29", "part": "1601", "section": "1601.13"},
                        "headings": {"section": "Filing; deferrals to state agencies"},
                        "full_text_excerpt": "EEOC filing timeliness.",
                    }
                ]
            },
        )
    )
    uk_xml = """<?xml version="1.0" encoding="utf-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>https://www.legislation.gov.uk/id/uksi/2013/3134</id>
        <title>Consumer Contracts Regulations 2013</title>
        <link rel="alternate" type="text/html" href="https://www.legislation.gov.uk/uksi/2013/3134"/>
        <summary>Distance selling 14-day cancellation rights.</summary>
      </entry>
    </feed>"""

    registry = JurisdictionRegistry(
        public_api_enabled=True,
        web_grounding_enabled=False,
        adapters={
            "EU": _ExplodingAdapter("EU"),
            "US-FED": USECFRAdapter(transport=ecfr_transport, enabled=True),
            "UK": UKLegislationAdapter(
                transport=httpx.MockTransport(lambda req: httpx.Response(200, text=uk_xml)),
                enabled=True,
            ),
        },
    )

    result = await registry.search(
        "EEOC filing and UK consumer contracts cancellation",
        jurisdictions=["EU", "US-FED", "UK"],
        include_web_grounding=True,  # must stay fail-closed because web_grounding_enabled=False
    )

    assert result.status == "completed"
    assert result.adapter_statuses["EU"] == "error"
    assert result.adapter_statuses["US-FED"] == "ok"
    assert result.adapter_statuses["UK"] == "ok"
    assert result.adapter_statuses["google_search_grounding"] == "disabled"
    assert len(result.hits) == 2
    assert {h.jurisdiction for h in result.hits} == {"US-FED", "UK"}
    assert result.provenance_summary == {"public_api": 2, "web_grounded": 0}
    assert result.verified_official_corpus is False
    assert any(h.jurisdiction == "UK" and h.deadline_days == 14 for h in result.deadline_hints)


def test_registry_detects_all_five_jurisdictions_and_state_deadlines() -> None:
    registry = build_registry(_settings())
    assert set(registry.jurisdictions()) == {"EU", "US-FED", "US-CA", "US-NY", "UK"}
    assert "EU" in registry.detect_jurisdictions("GDPR Article 15 data subject request")
    assert "US-FED" in registry.detect_jurisdictions("EEOC Title VII discrimination charge")
    assert "US-CA" in registry.detect_jurisdictions("California Civil Code 1950.5 security deposit")
    assert "US-NY" in registry.detect_jurisdictions("New York NY Gen. Oblig. Law 7-108 deposit")
    assert "UK" in registry.detect_jurisdictions("United Kingdom Consumer Rights Act 2015")

    # Hardcoded US state deadlines must never be emitted without retrieved evidence.
    assert (
        registry.detect_deadlines("New York security deposit return", jurisdictions=["US-NY"])
        == []
    )
    assert (
        registry.detect_deadlines("California security deposit return", jurisdictions=["US-CA"])
        == []
    )
    assert registry.detect_deadlines("landlord kept my security deposit") == []


# ---------------------------------------------------------------------------
# 9. API Endpoints: /v1/research/jurisdictions, /v1/coverage, /v1/matters/{id}/research/grounded
# ---------------------------------------------------------------------------


async def test_get_research_jurisdictions_endpoint() -> None:
    app = create_app()
    s = _settings(eu_us_legal_adapters_enabled=True, web_grounding_enabled=False)
    app.dependency_overrides[get_settings] = lambda: s

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/v1/research/jurisdictions")

    assert resp.status_code == 200
    body = resp.json()
    assert set(body["jurisdictions"]) == {"EU", "US-FED", "US-CA", "US-NY", "UK"}
    assert body["eu_us_legal_adapters_enabled"] is True
    assert body["web_grounding_enabled"] is False
    assert body["public_api_jurisdictions"] == ["EU", "UK", "US-FED"]
    assert body["grounded_jurisdictions"] == []
    prov_codes = {p["code"] for p in body["provenance_classes"]}
    assert prov_codes == {"open_alvary_official", "public_api", "web_grounded"}
    assert body["non_binding_notice"] == NON_BINDING_NOTICE


async def test_coverage_exposes_external_jurisdictions_without_altering_official_key() -> None:
    app = create_app()
    s = _settings(
        live_legal_corpus_enabled=False,
        eu_us_legal_adapters_enabled=True,
        web_grounding_enabled=True,
    )
    app.dependency_overrides[get_settings] = lambda: s

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/v1/coverage")

    assert resp.status_code == 200
    body = resp.json()
    # Verified official corpus key remains strictly empty when live_legal_corpus_enabled=False.
    assert body["jurisdictions"] == []
    assert body["topics"] == []
    assert body["languages"] == ["en"]
    assert "note" in body
    assert body["public_api_jurisdictions"] == ["EU", "UK", "US-FED"]
    assert body["grounded_jurisdictions"] == ["EU", "UK", "US-CA", "US-FED", "US-NY"]


class _FakeFactResult:
    def __init__(self, rows: list[tuple[str, str]]) -> None:
        self._rows = rows

    def all(self) -> list[tuple[str, str]]:
        return self._rows


class _FakeSession:
    def __init__(self, fact_rows: list[tuple[str, str]] | None = None) -> None:
        self._fact_rows = fact_rows or []

    async def execute(self, _stmt: Any) -> _FakeFactResult:
        return _FakeFactResult(self._fact_rows)


async def test_grounded_research_endpoint_requires_auth() -> None:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: _settings()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(
            "/v1/matters/matter-1/research/grounded",
            json={"query": "GDPR Article 15"},
        )
    assert resp.status_code == 401


async def test_grounded_research_endpoint_enforces_ownership_minimization_and_provenance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner_principal = Principal(user_id="user-owner", auth_subject="sub-owner")
    other_principal = Principal(user_id="user-other", auth_subject="sub-other")
    matter_obj = SimpleNamespace(
        id="matter-123",
        owner_user_id="user-owner",
        jurisdiction="EU",
        topic="data protection",
    )

    async def fake_load_owned(_session: Any, matter_id: str, owner_user_id: str) -> Any:
        if matter_id == matter_obj.id and owner_user_id == matter_obj.owner_user_id:
            return matter_obj
        raise inquiry_service.OwnershipError("not owned")

    monkeypatch.setattr(inquiry_service, "_load_owned", fake_load_owned)

    eurlex_transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200,
            json={
                "results": {
                    "bindings": [
                        {
                            "celex": {"value": "32016R0679"},
                            "title": {"value": "General Data Protection Regulation"},
                            "date": {"value": "2016-04-27"},
                        }
                    ]
                }
            },
        )
    )
    fake_grounding_response = SimpleNamespace(
        text="GDPR Art. 15 grants data subjects right of access.",
        candidates=[
            SimpleNamespace(
                grounding_metadata=SimpleNamespace(
                    grounding_chunks=[
                        SimpleNamespace(
                            web=SimpleNamespace(
                                uri="https://edpb.europa.eu/our-work-tools/general-guidance/gdpr-guidelines",
                                title="EDPB GDPR Guidelines",
                            )
                        )
                    ],
                    grounding_supports=[],
                )
            )
        ],
    )
    gclient, _ = _fake_client(fake_grounding_response)

    s = _settings(eu_us_legal_adapters_enabled=True, web_grounding_enabled=True)
    registry = build_registry(
        s,
        eurlex_transport=eurlex_transport,
        grounding_client_factory=lambda: gclient,
    )

    fake_session = _FakeSession(
        fact_rows=[
            ("counterparty_name", "SecretVendor"),
            ("topic", "data protection"),
        ]
    )

    app = create_app()
    current_principal = {"value": owner_principal}
    app.dependency_overrides[get_settings] = lambda: s
    app.dependency_overrides[get_principal] = lambda: current_principal["value"]
    app.dependency_overrides[get_session] = lambda: fake_session
    app.dependency_overrides[grounded_api.get_jurisdiction_registry] = lambda: registry

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Owner succeeds, private facts + PII are stripped, both provenances tagged.
        resp = await client.post(
            "/v1/matters/matter-123/research/grounded",
            json={
                "query": (
                    "My client Jane Doe (jane@secret.eu) against SecretVendor "
                    "for €5,000 GDPR Article 15 data subject access"
                ),
                "jurisdictions": ["EU"],
                "include_web_grounding": True,
                "limit": 3,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["matter_id"] == "matter-123"
        assert body["status"] == "completed"
        assert body["verified_official_corpus"] is False
        assert body["non_binding_notice"] == NON_BINDING_NOTICE
        for leaked in ("jane", "doe", "secret.eu", "secretvendor", "5,000"):
            assert leaked not in body["minimized_query"].lower()
        assert body["provenance_summary"] == {"public_api": 1, "web_grounded": 1}
        assert {h["provenance"] for h in body["hits"]} == {"public_api", "web_grounded"}
        assert all(h["verified_official_corpus"] is False for h in body["hits"])

        # 2. Validation error never echoes sensitive query text.
        bad = await client.post(
            "/v1/matters/matter-123/research/grounded",
            json={"query": "secret-payload-never-echo", "unexpected_field": True},
        )
        assert bad.status_code == 422
        assert "secret-payload-never-echo" not in bad.text

        # 3. Another user gets 404 (indistinguishable from missing matter).
        current_principal["value"] = other_principal
        denied = await client.post(
            "/v1/matters/matter-123/research/grounded",
            json={"query": "GDPR Article 15"},
        )
        assert denied.status_code == 404


async def test_grounded_research_endpoint_fails_closed_when_flags_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = Principal(user_id="u1", auth_subject="s1")
    matter_obj = SimpleNamespace(id="m1", owner_user_id="u1", jurisdiction="EU", topic=None)

    async def fake_load_owned(_session: Any, _mid: str, _uid: str) -> Any:
        return matter_obj

    monkeypatch.setattr(inquiry_service, "_load_owned", fake_load_owned)

    app = create_app()
    s = _settings(eu_us_legal_adapters_enabled=False, web_grounding_enabled=False)
    app.dependency_overrides[get_settings] = lambda: s
    app.dependency_overrides[get_principal] = lambda: owner
    app.dependency_overrides[get_session] = lambda: _FakeSession()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(
            "/v1/matters/m1/research/grounded",
            json={
                "query": "GDPR Article 15 data subject request",
                "jurisdictions": ["EU"],
                "include_web_grounding": True,
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "disabled"
    assert body["hits"] == []
    assert body["eu_us_legal_adapters_enabled"] is False
    assert body["web_grounding_enabled"] is False
    assert body["adapter_statuses"]["EU"] == "disabled"
    assert body["adapter_statuses"]["google_search_grounding"] == "disabled"
