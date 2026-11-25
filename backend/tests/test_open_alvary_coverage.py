import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from app.api import coverage as coverage_module
from app.core.config import Settings, get_settings
from app.core.deployment import deployment_errors
from app.legal.open_alvary import build_adapter
from app.legal.open_alvary.models import Currentness, EvidenceUnit
from app.main import create_app


def settings(**kw):
    return Settings(_env_file=None, **kw)


def test_defaults_and_secret_not_leaked():
    s = settings(open_alvary_api_key=SecretStr("topsecret"))
    assert s.open_alvary_base_url == "https://api.open.alvary.ai/api/v1"
    assert s.open_alvary_max_attempts == 3 and s.open_alvary_requests_per_minute == 60
    assert s.open_alvary_timeout_seconds > 0
    assert "topsecret" not in repr(s) and "topsecret" not in str(s.model_dump())
    assert settings().open_alvary_api_key.get_secret_value() == ""
    with pytest.raises(ValueError):
        settings(open_alvary_max_attempts=4)


def test_factory_blocked_states_never_canned_success():
    off = build_adapter(settings())
    assert (off.state, off.client, off.ready) == ("disabled_by_flag", None, False)
    nokey = build_adapter(settings(live_legal_corpus_enabled=True))
    assert (nokey.state, nokey.client, nokey.ready) == ("not_configured", None, False)
    bad = build_adapter(settings(live_legal_corpus_enabled=True,
                                 open_alvary_api_key=SecretStr("k"),
                                 open_alvary_base_url="ftp://x"))
    assert bad.state == "not_configured"
    ok = build_adapter(settings(live_legal_corpus_enabled=True,
                                open_alvary_api_key=SecretStr("k")))
    assert ok.ready and ok.client is not None


def test_deployment_requires_https_base_and_a_key_when_live():
    s = settings(open_alvary_base_url="http://insecure.example/api")
    assert any("OPEN_ALVARY_BASE_URL" in m for m in deployment_errors(s, "api"))
    # Open Alvary publishes only reviewed texts: live research needs its key,
    # not a release lock.
    s = settings(live_legal_corpus_enabled=True)
    assert any("OPEN_ALVARY_API_KEY" in m for m in deployment_errors(s, "api"))
    s = settings(live_legal_corpus_enabled=True, open_alvary_api_key=SecretStr("k"))
    assert not any("OPEN_ALVARY" in m or "LIVE_LEGAL" in m for m in deployment_errors(s, "api"))
    assert not any("OPEN_ALVARY" in m for m in deployment_errors(settings(), "api"))


def app_with(settings_obj, transport=None, monkeypatch=None):
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings_obj
    if transport is not None:
        real = coverage_module.build_adapter
        monkeypatch.setattr(coverage_module, "build_adapter",
                            lambda s: real(s, transport=transport))
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_coverage_flag_off_unchanged():
    async with app_with(settings()) as c:
        r = await c.get("/v1/coverage")
    assert r.status_code == 200
    assert r.json() == {
        "jurisdictions": [], "topics": [], "languages": ["en"],
        "note": ("No legal jurisdiction or topic is activated yet. You can prepare "
                 "your facts or browse professionals; legal answers are not available "
                 "until a reviewed corpus is approved."),
    }


async def test_coverage_flag_on_without_key_is_blocked():
    async with app_with(settings(live_legal_corpus_enabled=True)) as c:
        r = await c.get("/v1/coverage")
    body = r.json()
    assert r.status_code == 200 and body["status"] == "blocked"
    assert body["code"] == "not_configured"
    assert body["jurisdictions"] == [] and "configured_jurisdiction" not in r.text


async def test_coverage_reports_real_jurisdictions(monkeypatch):
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        return httpx.Response(200, json={
            "catalogued_sources": 10, "open_full_text_sources": 4, "metadata_only_sources": 6,
            "published_versions": 5, "jurisdictions": {"se": 3, "fi": 1}, "notice": "live notice"})
    s = settings(live_legal_corpus_enabled=True, open_alvary_api_key=SecretStr("k"))
    async with app_with(s, httpx.MockTransport(handler), monkeypatch) as c:
        r = await c.get("/v1/coverage")
    body = r.json()
    assert r.status_code == 200 and body["status"] == "available"
    assert body["jurisdictions"] == ["fi", "se"] and body["topics"] == []
    assert body["jurisdiction_document_counts"] == {"se": 3, "fi": 1}
    assert body["counts"]["published_versions"] == 5 and body["note"] == "live notice"
    assert "configured_jurisdiction" not in r.text
    assert seen[0].headers["authorization"] == "Bearer k"


@pytest.mark.parametrize(("response", "status", "code"), [
    (httpx.Response(403, json={"code": "entitlement_lapsed", "request_id": "r1"}), 502,
     "entitlement_lapsed"),
    (httpx.Response(401, json={"code": "invalid_credentials"}), 502, "invalid_credentials"),
    (httpx.Response(429, json={"code": "rate_limited"}, headers={"Retry-After": "900"}), 503,
     "rate_limited"),
])
async def test_coverage_upstream_failure_is_honest(monkeypatch, response, status, code):
    s = settings(live_legal_corpus_enabled=True, open_alvary_api_key=SecretStr("k"))
    async with app_with(s, httpx.MockTransport(lambda r: response), monkeypatch) as c:
        r = await c.get("/v1/coverage")
    assert r.status_code == status
    assert r.json()["detail"]["code"] == code
    assert "configured_jurisdiction" not in r.text


def test_unknown_unit_fields_rejected_missing_stay_none():
    with pytest.raises(ValueError):
        EvidenceUnit.model_validate({"surprise": 1})
    unit = EvidenceUnit.model_validate({"anchor_id": "a"})
    assert unit.span_hash is None and unit.currentness is None
    assert Currentness().state is None
