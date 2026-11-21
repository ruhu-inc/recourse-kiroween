"""GCS and ClamAV adapters: real wire protocols, exercised against local test doubles."""
import asyncio
import struct

import httpx
import pytest

from app.documents.interfaces import StorageError, build_scanner, build_storage, storage_status
from app.documents.providers import ClamdScanner, GcsStorage, ScanUnavailable
from app.documents.settings import DocumentSettings

EICAR_REPLY = b"stream: Win.Test.EICAR_HDB-1 FOUND\0"


class _Creds:
    valid, token = True, "test-token"


def _gcs(handler):
    return GcsStorage("recourse-docs", credentials=_Creds(),
                      transport=httpx.MockTransport(handler))


async def test_gcs_put_is_create_only_and_never_overwrites():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(412 if len(seen) > 1 else 200, json={})

    store = _gcs(handler)
    await store.put("m/v1", b"data")
    with pytest.raises(StorageError, match="already exists"):
        await store.put("m/v1", b"other")
    first = seen[0]
    assert first.url.params["ifGenerationMatch"] == "0"
    assert first.url.params["name"] == "m/v1"
    assert first.headers["authorization"] == "Bearer test-token"
    assert "x-goog-hash" in first.headers and first.content == b"data"


async def test_gcs_get_and_missing_object():
    def handler(request):
        if request.url.raw_path.split(b"?")[0].endswith(b"/o/m%2Fmissing"):
            return httpx.Response(404)
        assert request.url.params["alt"] == "media"
        return httpx.Response(200, content=b"bytes")

    store = _gcs(handler)
    assert await store.get("m/v1") == b"bytes"
    with pytest.raises(StorageError, match="not found"):
        await store.get("m/missing")


async def test_gcs_errors_carry_no_content_and_refs_are_validated():
    store = _gcs(lambda r: httpx.Response(500, text="secret body"))
    with pytest.raises(StorageError) as caught:
        await store.get("m/v1")
    assert "secret" not in str(caught.value)
    for bad in ("", "../x", "/abs"):
        with pytest.raises(StorageError):
            await store.get(bad)


def test_gcs_needs_a_bucket_and_local_storage_stays_development_only():
    assert storage_status(DocumentSettings(storage_backend="gcs"), "production") == (
        "blocked", "gcs_bucket_not_configured")
    ok = DocumentSettings(storage_backend="gcs", gcs_bucket="b")
    assert storage_status(ok, "production") == ("configured", None)
    assert isinstance(build_storage(ok, "production"), GcsStorage)
    local = DocumentSettings(storage_backend="local", local_storage_dir="local-docs")
    assert build_storage(local, "production") is None


async def _clamd(reply: bytes, received: list[bytes]):
    async def serve(reader, writer):
        command = await reader.readuntil(b"\0")
        assert command == b"zINSTREAM\0"
        data = b""
        while True:
            size = struct.unpack("!L", await reader.readexactly(4))[0]
            if size == 0:
                break
            data += await reader.readexactly(size)
        received.append(data)
        writer.write(reply)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


@pytest.mark.parametrize("reply,verdict", [
    (b"stream: OK\0", "clean"), (EICAR_REPLY, "infected"),
])
async def test_clamd_instream_verdicts(reply, verdict):
    received: list[bytes] = []
    server, port = await _clamd(reply, received)
    async with server:
        scanner = ClamdScanner("127.0.0.1", port, chunk=3)
        result = await scanner.scan(b"0123456789")
        again = await scanner.scan(b"0123456789")
    assert result.verdict == verdict
    assert received == [b"0123456789", b"0123456789"]
    assert result.result_id == again.result_id  # redelivery is a no-op upstream
    assert len(result.result_id) <= 64  # must fit document_versions.scan_result_id (String(64))


async def test_clamd_error_or_size_limit_is_never_clean():
    server, port = await _clamd(b"INSTREAM size limit exceeded. ERROR\0", [])
    async with server:
        with pytest.raises(ScanUnavailable):
            await ClamdScanner("127.0.0.1", port).scan(b"x")


async def test_unreachable_scanner_raises_and_unconfigured_scanner_is_none():
    with pytest.raises(ScanUnavailable):
        await ClamdScanner("127.0.0.1", 1, timeout=2).scan(b"x")
    assert build_scanner(DocumentSettings()) is None
    assert isinstance(build_scanner(DocumentSettings(scanner_backend="clamd")), ClamdScanner)


async def test_gcs_delete_removes_every_generation_of_exactly_this_object():
    """The bucket keeps versions: a plain delete leaves the bytes behind as a
    noncurrent version. Each generation is deleted by number."""
    calls = []

    def handler(request):
        calls.append(request)
        if request.method == "GET":
            assert request.url.params["versions"] == "true"
            assert request.url.params["prefix"] == "m/v1"
            if "pageToken" not in request.url.params:
                return httpx.Response(200, json={"nextPageToken": "next", "items": [
                    {"name": "m/v1", "generation": "111"},
                    {"name": "m/v10", "generation": "999"},  # a neighbour, not ours
                ]})
            assert request.url.params["pageToken"] == "next"
            return httpx.Response(200, json={"items": [{"name": "m/v1", "generation": "222"}]})
        return httpx.Response(204)

    await _gcs(handler).delete("m/v1")
    deletes = [r for r in calls if r.method == "DELETE"]
    assert [r.url.params["generation"] for r in deletes] == ["111", "222"]
    assert all(r.url.raw_path.split(b"?")[0].endswith(b"/o/m%2Fv1") for r in deletes)


async def test_gcs_delete_of_an_absent_object_is_done_and_failures_are_reported():
    await _gcs(lambda r: httpx.Response(200, json={})).delete("m/gone")  # nothing stored

    with pytest.raises(StorageError, match="listing"):
        await _gcs(lambda r: httpx.Response(403, text="secret")).delete("m/v1")

    def refuses_delete(request):
        if request.method == "GET":
            return httpx.Response(200, json={"items": [{"name": "m/v1", "generation": "1"}]})
        return httpx.Response(500, text="secret")

    with pytest.raises(StorageError, match="delete") as caught:
        await _gcs(refuses_delete).delete("m/v1")
    assert "secret" not in str(caught.value)
    with pytest.raises(StorageError):
        await _gcs(lambda r: httpx.Response(200, json={})).delete("../x")
