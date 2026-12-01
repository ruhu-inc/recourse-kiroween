import httpx
import pytest

from app.legal.open_alvary import OpenAlvaryClient, errors
from tests.open_alvary_helpers import BASE, NOW, Recorder, make, problem, q


@pytest.mark.parametrize(("status", "code", "exc"), [
    (400, "invalid_input", errors.InvalidRequest),
    (400, "credential_not_accepted", errors.CredentialNotAccepted),
    (400, "unsupported_filter", errors.UnsupportedFilter),
    (401, "credential_required", errors.CredentialRequired),
    (401, "invalid_credentials", errors.InvalidCredentials),
    (403, "insufficient_scope", errors.InsufficientScope),
    (403, "entitlement_required", errors.EntitlementRequired),
    (403, "entitlement_lapsed", errors.EntitlementLapsed),
    (403, "jurisdiction_not_included", errors.JurisdictionNotIncluded),
    (403, "account_inactive", errors.AccountInactive),
    (403, "organisation_suspended", errors.OrganisationSuspended),
    (403, "something_new", errors.AccessDenied),
    (404, "unavailable", errors.NotFound),
    (404, "not_found_route", errors.NotFound),
    (410, "withdrawn", errors.Withdrawn),
    (413, "result_too_large", errors.ResultTooLarge),
])
async def test_non_retryable_errors_do_not_retry(status, code, exc):
    rec = Recorder(problem(status, code))
    async with make(rec) as c:
        with pytest.raises(exc) as ei:
            await c.coverage()
    assert type(ei.value) is exc and ei.value.code == code
    assert ei.value.status == status and ei.value.request_id == "req-1"
    assert len(rec.requests) == 1


async def test_429_honours_retry_after_then_succeeds():
    rec = Recorder(problem(429, "rate_limited", {"Retry-After": "7"}),
                   httpx.Response(200, json={}))
    c = make(rec)
    async with c:
        await c.coverage()
    assert c.sleeps == [7.0] and len(rec.requests) == 2  # type: ignore[attr-defined]


@pytest.mark.scenario("RDA09")
async def test_429_long_retry_after_raises_retry_later_without_sleeping():
    rec = Recorder(problem(429, "rate_limited", {"Retry-After": "600"}))
    c = make(rec)
    async with c:
        with pytest.raises(errors.RetryLater) as ei:
            await c.coverage()
    assert (ei.value.until - NOW).total_seconds() == 600
    assert ei.value.code == "rate_limited" and c.sleeps == []  # type: ignore[attr-defined]
    assert len(rec.requests) == 1


async def test_503_without_retry_after_backs_off_exponentially_and_bounded():
    rec = Recorder(problem(503, "temporarily_unavailable"))
    c = make(rec)
    async with c:
        with pytest.raises(errors.TemporarilyUnavailable):
            await c.coverage()
    assert len(rec.requests) == 3
    assert c.sleeps == [0.5, 1.0]  # type: ignore[attr-defined]


@pytest.mark.scenario("RDA09")
async def test_503_with_retry_after_3600_is_durable_wait():
    rec = Recorder(problem(503, "temporarily_unavailable", {"Retry-After": "3600"}))
    async with make(rec) as c:
        with pytest.raises(errors.RetryLater):
            await c.changes()


async def test_jitter_added():
    rec = Recorder(problem(503, "capacity_exhausted"), httpx.Response(200, json={}))
    sleeps = []

    async def sl(s):
        sleeps.append(s)
    c = OpenAlvaryClient(base_url=BASE, api_key="k", transport=httpx.MockTransport(rec),
                         sleeper=sl, rng=lambda: 0.5)
    async with c:
        await c.coverage()
    assert sleeps == [0.75]


async def test_409_publication_changed_retried_then_typed():
    rec = Recorder(problem(409, "publication_changed"), httpx.Response(200, json={}))
    async with make(rec) as c:
        await c.coverage()
    assert len(rec.requests) == 2
    rec = Recorder(problem(409, "publication_changed"))
    async with make(rec) as c:
        with pytest.raises(errors.PublicationChanged):
            await c.coverage()
    assert len(rec.requests) == 3


async def test_timeout_retried_then_typed():
    def boom(request):
        raise httpx.ReadTimeout("slow", request=request)
    rec = Recorder(boom)
    async with make(rec) as c:
        with pytest.raises(errors.RequestTimeout):
            await c.coverage()
    assert len(rec.requests) == 3


async def test_transport_error_and_max_attempts_config():
    def boom(request):
        raise httpx.ConnectError("no", request=request)
    rec = Recorder(boom)
    async with make(rec, max_attempts=2) as c:
        with pytest.raises(errors.TransportFailure):
            await c.coverage()
    assert len(rec.requests) == 2
    with pytest.raises(ValueError, match="max_attempts"):
        OpenAlvaryClient(base_url=BASE, api_key="k", max_attempts=4)


async def test_500_not_retried_502_retried():
    rec = Recorder(httpx.Response(500, json={"code": "boom", "retryable": False}))
    async with make(rec) as c:
        with pytest.raises(errors.ProviderServerError):
            await c.coverage()
    assert len(rec.requests) == 1
    rec2 = Recorder(httpx.Response(502, text="bad gateway"), httpx.Response(200, json={}))
    async with make(rec2) as c:
        await c.coverage()
    assert len(rec2.requests) == 2


async def test_unexpected_response_does_not_echo_payload():
    rec = Recorder(httpx.Response(200, json={"jurisdictions": {"se": "SECRET-TEXT"}}))
    async with make(rec) as c:
        with pytest.raises(errors.UnexpectedResponse) as ei:
            await c.coverage()
    assert "SECRET-TEXT" not in str(ei.value)
    rec = Recorder(httpx.Response(200, text="not json"))
    async with make(rec) as c:
        with pytest.raises(errors.UnexpectedResponse):
            await c.coverage()


async def test_client_side_rate_limit_waits_then_defers():
    rec = Recorder(httpx.Response(200, json={}))
    sleeps = []

    async def sl(s):
        sleeps.append(s)
    c = OpenAlvaryClient(base_url=BASE, api_key="k", transport=httpx.MockTransport(rec),
                         sleeper=sl, clock=lambda: NOW, requests_per_minute=1)
    async with c:
        await c.coverage()
        with pytest.raises(errors.RetryLater):
            await c.coverage()
    assert sleeps == [] and len(rec.requests) == 1
    c2 = OpenAlvaryClient(base_url=BASE, api_key="k", transport=httpx.MockTransport(rec),
                          sleeper=sl, clock=lambda: NOW, requests_per_minute=1,
                          max_inline_delay_seconds=120)
    async with c2:
        await c2.coverage()
        await c2.coverage()
    assert sleeps == [60.0]


async def test_redirects_not_followed_and_logs_exclude_query_text(caplog):
    rec = Recorder(httpx.Response(302, headers={"location": "https://evil.example/"}))
    caplog.set_level("INFO", logger="app.legal.open_alvary")
    async with make(rec) as c:
        with pytest.raises(errors.OpenAlvaryError):
            await c.retrieve_evidence(q(q="distinctive-query-phrase termination"))
    assert len(rec.requests) == 1
    assert "distinctive-query-phrase" not in caplog.text and "secret-key" not in caplog.text


async def test_success_log_has_route_status_request_id_only(caplog):
    rec = Recorder(httpx.Response(200, json={}, headers={"x-request-id": "rid9"}))
    caplog.set_level("INFO", logger="app.legal.open_alvary")
    async with make(rec) as c:
        await c.get_anchor("secret-anchor-id")
    assert "rid9" in caplog.text and "route=/anchors/{id}" in caplog.text
    assert "secret-anchor-id" not in caplog.text


def test_repr_hides_key_and_base_url_validation():
    assert "top-secret" not in repr(OpenAlvaryClient(base_url=BASE, api_key="top-secret"))
    for bad in ("https://user:pw@x.example/api", "https://x.example/api?key=1", "ftp://x"):
        with pytest.raises(ValueError):
            OpenAlvaryClient(base_url=bad, api_key="k")
