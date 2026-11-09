# ruff: noqa: S105, S106
import json
from datetime import date

import httpx
import pytest

from app.legal.open_alvary import errors
from app.legal.open_alvary.client import _assert_no_credential_params, path_route
from app.legal.open_alvary.models import CheckItem
from tests.open_alvary_helpers import BASE, Recorder, make, q


async def test_coverage_route_and_auth_header_only():
    rec = Recorder(httpx.Response(200, json={"catalogued_sources": 3, "jurisdictions": {"se": 2}}))
    async with make(rec) as c:
        cov = await c.coverage()
    assert cov.jurisdictions == {"se": 2} and cov.notice is None
    req = rec.requests[0]
    assert req.method == "GET" and str(req.url) == f"{BASE}/coverage"
    assert req.headers["authorization"] == "Bearer secret-key"
    assert "secret-key" not in str(req.url)


async def test_retrieve_params_repeat_keys_and_encoding():
    pack = {"schema_version": "oa-evidence-1", "status": "no_result", "evidence": [],
            "revisions": {"a": 1}}
    rec = Recorder(httpx.Response(200, json=pack))
    query = q(jurisdictions=("se", "fi"), types=("act", "regulation"), statuses=("current",),
              language="en", year_from=2000, year_to=2020, max_units=5,
              max_evidence_bytes=8192, include=("context", "ranking"), source_id="s 1")
    async with make(rec) as c:
        out = await c.retrieve_evidence(query)
    assert out.status == "no_result" and out.revisions == {"a": 1}
    qp = rec.requests[0].url.params
    assert qp.get_list("jurisdiction") == ["se", "fi"]
    assert qp.get_list("type") == ["act", "regulation"]
    assert qp.get_list("include") == ["context", "ranking"]
    assert qp["as_of"] == "2026-11-08" and qp["max_units"] == "5" and qp["source_id"] == "s 1"
    assert rec.requests[0].url.path.endswith("/retrieve")


async def test_scope_applicable_sent_with_single_jurisdiction():
    rec = Recorder(httpx.Response(200, json={"status": "results", "items": []}))
    async with make(rec) as c:
        await c.search_text(q(jurisdictions=("se",), scope="applicable"), limit=10, cursor="abc")
    p = rec.requests[0].url.params
    assert p["scope"] == "applicable" and p["limit"] == "10" and p["cursor"] == "abc"
    assert rec.requests[0].url.path.endswith("/search/text")


async def test_search_text_does_not_silently_drop_filters():
    rec = Recorder(httpx.Response(200, json={}))
    async with make(rec) as c:
        with pytest.raises(errors.InvalidRequest):
            await c.search_text(q(max_units=3))
        with pytest.raises(errors.InvalidRequest):
            await c.search_text(q(jurisdictions=("se", "fi")))
    assert rec.requests == []


async def test_catalogue_search_params():
    rec = Recorder(httpx.Response(200, json={"items": []}))
    async with make(rec) as c:
        await c.catalogue_search("services contract", jurisdiction="se", access="open",
                                 limit=5, offset=10)
        with pytest.raises(errors.EgressRejected):
            await c.catalogue_search("x" * 201)
        with pytest.raises(errors.InvalidRequest):
            await c.catalogue_search("ok", limit=101)
    p = rec.requests[0].url.params
    assert (p["q"], p["access"], p["limit"], p["offset"], p["jurisdiction"]) == (
        "services contract", "open", "5", "10", "se")
    assert rec.requests[0].url.path.endswith("/search")


async def test_path_routes():
    rec = Recorder(httpx.Response(200, json={"status": "unresolved", "matches": []}))
    async with make(rec) as c:
        out = await c.resolve_citation("SE/Act 1990:409 s 3", as_of=date(2026, 1, 1), language="en")
        assert out.status == "unresolved" and out.provision is None
        await c.get_anchor("a/b")
        await c.get_source("src 1")
        await c.versions("src1", as_of=date(2026, 1, 1), language="sv", expression_id="e1")
        await c.structure("v1", limit=500, cursor="c")
        await c.relationships("src1", kinds=("amends", "repeals"), locator="s3", limit=3)
    urls = [r.url for r in rec.requests]
    assert urls[0].raw_path.startswith(b"/api/v1/citations/SE/Act%201990%3A409%20s%203")
    assert urls[0].params["as_of"] == "2026-01-01"
    assert urls[1].raw_path == b"/api/v1/anchors/a%2Fb"
    assert urls[2].raw_path == b"/api/v1/sources/src%201"
    assert urls[3].path == "/api/v1/sources/src1/versions"
    assert urls[3].params["expression_id"] == "e1"
    assert urls[4].path == "/api/v1/versions/v1/structure" and urls[4].params["limit"] == "500"
    assert urls[5].path == "/api/v1/sources/src1/relationships"
    assert urls[5].params.get_list("kind") == ["amends", "repeals"]


async def test_get_text_plain():
    rec = Recorder(httpx.Response(200, text="plain text", headers={"content-type": "text/plain"}))
    async with make(rec) as c:
        assert await c.get_text("v1") == "plain text"
    assert rec.requests[0].url.path == "/api/v1/versions/v1/text"


async def test_changes_params_and_resume_token_exempt():
    rec = Recorder(httpx.Response(200, json={"events": [{"x": 1}], "has_more": False,
                                             "resume_token": "rt", "feed_epoch": 3}))
    async with make(rec) as c:
        out = await c.changes(jurisdiction="se", type_="act", class_="amend", resume_token="rt0",
                              start="now", limit=50)
        with pytest.raises(errors.InvalidRequest):
            await c.changes(start="later")
    p = rec.requests[0].url.params
    assert p["type"] == "act" and p["class"] == "amend" and p["resume_token"] == "rt0"
    assert out.resume_token == "rt" and out.events[0].model_extra == {"x": 1}


def test_credential_params_refused():
    for name in ("api_key", "key", "access_token", "token", "API_KEY"):
        with pytest.raises(errors.CredentialNotAccepted):
            _assert_no_credential_params([(name, "v")])
    _assert_no_credential_params([("resume_token", "v"), ("q", "x")])


async def test_check_currentness_chunks_and_reindexes():
    def handler(request: httpx.Request):
        items = json.loads(request.content)["items"]
        assert len(items) <= 100
        return httpx.Response(200, json={"dataset": "d", "results": [
            {"index": i, "result": "unchanged", "anchor_id": it["anchor_id"]}
            for i, it in enumerate(items)]})
    rec = Recorder(handler)
    items = [CheckItem(anchor_id=f"a{i}", span_hash="h", as_of="2026-11-08", jurisdiction="se")
             for i in range(250)]
    async with make(rec) as c:
        out = await c.check_currentness(items)
    assert [len(json.loads(r.content)["items"]) for r in rec.requests] == [100, 100, 50]
    assert [r.index for r in out.results] == list(range(250))
    assert out.results[249].anchor_id == "a249"
    assert all(r.method == "POST" and r.url.path == "/api/v1/currentness" for r in rec.requests)
    first = json.loads(rec.requests[0].content)["items"][0]
    assert first == {"anchor_id": "a0", "span_hash": "h", "as_of": "2026-11-08",
                     "jurisdiction": "se"}


async def test_check_currentness_item_validation_and_mismatch():
    async with make(Recorder(httpx.Response(200, json={"results": []}))) as c:
        with pytest.raises(errors.InvalidRequest):
            await c.check_currentness([])
        with pytest.raises(errors.InvalidRequest):
            await c.check_currentness([CheckItem(anchor_id="a", version_id="v", locator="l")])
        with pytest.raises(errors.InvalidRequest):
            await c.check_currentness([CheckItem(version_id="v")])
        with pytest.raises(errors.UnexpectedResponse):
            await c.check_currentness([CheckItem(version_id="v", locator="l")])


def test_path_route_hides_ids():
    assert path_route("/citations/SE/Act 1/s 3") == "/citations/{citation}"
    assert path_route("/sources/abc/versions") == "/sources/{id}/versions"
    assert path_route("/coverage") == "/coverage"


def test_live_pack_shape_with_byte_accounting_object_parses():
    """Observed on the live service 2026-11-09: `bytes` is an accounting object."""
    from app.legal.open_alvary.models import EvidencePack

    pack = EvidencePack.model_validate({
        "schema_version": "oa-evidence-1", "status": "degraded", "evidence": [],
        "bytes": {"unique": 0, "transmitted": 0, "budget": 49152},
        "coverage": {"records_in_scope": 5, "records_with_text": 0, "texts_searched": 0,
                     "degraded": ["dense:not_configured"], "unsupported": [],
                     "incomplete_evidence": False, "omitted_units": 0, "notices": []},
        "catalogue": [], "next_steps": [], "query": {}, "revisions": {},
    })
    assert pack.status == "degraded" and pack.bytes.budget == 49152
    assert pack.bytes.transmitted == 0
