"""Contract-check fixtures never establish live account access or legal coverage."""

import copy
import json
import runpy
import urllib.error
import urllib.request
from pathlib import Path

import pytest

api = runpy.run_path(
    str(Path(__file__).resolve().parents[2] / "scripts/check_open_alvary_contract.py")
)
BASE = api["BASE_URL"]
SECRET = "test-only-downstream-credential-not-for-deployment"  # noqa: S105 - synthetic fixture.


def schema():
    return {
        "info": {"version": "1.0.0"},
        "servers": [{"url": BASE}],
        "components": {"securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}}},
        "paths": {
            path: {method: {"security": [{"bearer": []}]}}
            for path, method in api["REQUIRED"].items()
        },
    }


def fixture_fetch(*, damaged=None):
    responses = {
        "/openapi.json": schema(),
        "/quota-policy": {
            "enforcement": "organisation",
            "algorithm": "fixture",
            "grouping": {},
            "bytes": {},
        },
        "/key": {
            "id": "key_private",
            "kind": "service",
            "name": "Private key name",
            "created_at": "2026-11-05T00:00:00+00:00",
            "expires_at": None,
            "replaced": False,
            "organisation_id": "private-organisation",
            "entitlement": {"tier": {}, "scope": {}, "ends_at": None},
        },
        "/coverage": {**dict.fromkeys(api["COUNTS"], 1), "jurisdictions": {"fixture": 1}},
    }
    if damaged:
        damaged(responses)
    calls = []

    def fetch(url, token):
        path = url.removeprefix(BASE)
        calls.append((path, token))
        # No fixture research/text route exists: these are metadata checks only.
        value = responses[path]
        if isinstance(value, int):
            return {"url": url, "status": value}, None
        return {"url": url, "status": 200}, copy.deepcopy(value)

    return fetch, calls


def test_public_metadata_mode_never_uses_a_credential_or_claims_live_research():
    fetch, calls = fixture_fetch()
    report = api["verify"](metadata_only=True, token=SECRET, fetch=fetch)
    assert report["public_contract_verified"] and report["state"] == "public_metadata_only"
    assert calls == [("/openapi.json", None), ("/quota-policy", None)]
    assert not any(
        report[name]
        for name in (
            "authenticated_metadata_verified",
            "live_research_verified",
            "legal_quality_validated",
            "release_authorized",
        )
    )


def test_authenticated_metadata_is_redacted_and_does_not_approve_legal_use():
    fetch, calls = fixture_fetch()
    report = api["verify"](token=SECRET, fetch=fetch)
    assert report["authenticated_metadata_verified"]
    assert calls[-2:] == [("/key", SECRET), ("/coverage", SECRET)]
    rendered = json.dumps(report)
    assert all(
        value not in rendered for value in (SECRET, "Private key name", "private-organisation")
    )
    assert report["coverage_metadata"]["reported_counts"]["catalogued_sources"] == 1
    assert not report["live_research_verified"] and not report["release_authorized"]


@pytest.mark.parametrize("value", [None, "", "x\nInjected-Header: value"])
def test_missing_or_unsafe_credential_does_not_fall_back_to_anonymous_access(value):
    fetch, calls = fixture_fetch()
    report = api["verify"](token=value, fetch=fetch)
    assert report["state"] == "credential_missing_or_invalid" and not calls


@pytest.mark.parametrize("problem", ["anonymous", "scheme", "redirected_server"])
def test_changed_public_contract_prevents_credentialed_calls(problem):
    def damage(responses):
        document = responses["/openapi.json"]
        if problem == "anonymous":
            document["paths"]["/key"]["get"]["security"].append({})
        elif problem == "scheme":
            document["components"]["securitySchemes"] = {}
        else:
            document["servers"] = [{"url": "https://different.example/api/v1"}]

    fetch, calls = fixture_fetch(damaged=damage)
    report = api["verify"](token=SECRET, fetch=fetch)
    assert report["state"] == "public_contract_unverified"
    assert all(token is None for _, token in calls)


@pytest.mark.parametrize("problem", ["unauthorised", "invalid_key", "invalid_coverage"])
def test_failed_authenticated_checks_remain_unverified_without_fallback(problem):
    def damage(responses):
        if problem == "unauthorised":
            responses["/key"] = 401
        elif problem == "invalid_key":
            del responses["/key"]["expires_at"]
        else:
            responses["/coverage"]["published_versions"] = True

    fetch, calls = fixture_fetch(damaged=damage)
    report = api["verify"](token=SECRET, fetch=fetch)
    assert report["state"] == "authenticated_metadata_unverified"
    assert not report["authenticated_metadata_verified"] and not report["release_authorized"]
    assert all(token == SECRET for path, token in calls if path in ("/key", "/coverage"))


def test_redirects_are_not_followed_with_a_bearer_credential():
    request = urllib.request.Request(
        "https://api.open.alvary.ai/api/v1/key", headers={"Authorization": "Bearer " + SECRET},
    )
    assert (
        api["NoRedirect"]().redirect_request(
            request, None, 302, "Found", {}, "https://different.example/key"
        )
        is None
    )


def test_transport_failure_does_not_echo_credentials(monkeypatch):
    class Unavailable:
        def open(self, *args, **kwargs):
            raise urllib.error.URLError(SECRET)

    monkeypatch.setattr(urllib.request, "build_opener", lambda *args: Unavailable())
    exchange, data = api["fetch_json"](BASE + "/key", SECRET)
    assert data is None and exchange["transport_error"] == "URLError"
    assert SECRET not in json.dumps(exchange)


def test_problem_json_is_parsed_as_an_expected_http_denial(monkeypatch):
    class Denied:
        status = 401
        headers = {"Content-Type": "application/problem+json; charset=utf-8"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, maximum):
            return b'{"code":"unauthorised"}'

    class Transport:
        def open(self, *args, **kwargs):
            return Denied()

    monkeypatch.setattr(urllib.request, "build_opener", lambda *args: Transport())
    exchange, data = api["fetch_json"](BASE + "/key", None)
    assert exchange["status"] == 401 and "error" not in exchange
    assert data == {"code": "unauthorised"}


@pytest.mark.parametrize(
    "url",
    [
        "http://api.open.alvary.ai/api/v1",
        "https://user:password@example.test/api/v1",
        "https://api.open.alvary.ai/api/v1?token=private",
    ],
)
def test_unsafe_api_base_is_rejected_before_network_access(url):
    fetch, calls = fixture_fetch()
    with pytest.raises(ValueError):
        api["verify"](url, token=SECRET, fetch=fetch)
    assert not calls
