"""Real provider adapters for document storage and malware scanning (D38).

- GcsStorage: Google Cloud Storage JSON API over httpx, authorised with the
  service identity from google-auth (no extra SDK). Object names are opaque
  references; client filenames never reach the bucket, URLs or logs.
- ClamdScanner: the clamd INSTREAM protocol over TCP. In Cloud Run the scanner
  runs as a ClamAV sidecar container on localhost, so document bytes never
  leave the worker instance.

Neither adapter reports success it did not observe: transport failures raise
and the pipeline keeps the version blocked.
"""
from __future__ import annotations

import asyncio
import hashlib
import struct
from typing import Any
from urllib.parse import quote

import httpx

from app.documents.interfaces import ScanResult, StorageError

_GCS_SCOPE = "https://www.googleapis.com/auth/devstorage.read_write"
_GCS_API = "https://storage.googleapis.com"


class GcsStorage:
    """Private GCS bucket. The bucket must use uniform access and block public access."""

    def __init__(
        self, bucket: str, *, credentials: Any = None,
        transport: httpx.AsyncBaseTransport | None = None, timeout: float = 30.0,
    ) -> None:
        if not bucket or "/" in bucket:
            raise StorageError("invalid bucket")
        self._bucket = bucket
        self._credentials = credentials
        self._transport = transport
        self._timeout = timeout

    async def _token(self) -> str:
        if self._credentials is None:
            import google.auth

            self._credentials, _ = await asyncio.to_thread(
                google.auth.default, scopes=[_GCS_SCOPE])
        creds = self._credentials
        if not getattr(creds, "valid", False):
            from google.auth.transport.requests import Request

            await asyncio.to_thread(creds.refresh, Request())
        return str(creds.token)

    @staticmethod
    def _name(ref: str) -> str:
        if not ref or ".." in ref or ref.startswith("/"):
            raise StorageError("invalid storage reference")
        return quote(ref, safe="")

    async def _call(self, method: str, url: str, **kw: Any) -> httpx.Response:
        headers = {"Authorization": f"Bearer {await self._token()}", **kw.pop("headers", {})}
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=self._timeout, follow_redirects=False,
            ) as client:
                return await client.request(method, url, headers=headers, **kw)
        except httpx.HTTPError as exc:
            raise StorageError("object storage unavailable") from exc

    async def put(self, ref: str, data: bytes) -> None:
        # ifGenerationMatch=0: an existing object is never overwritten (immutable originals).
        url = (f"{_GCS_API}/upload/storage/v1/b/{self._bucket}/o"
               f"?uploadType=media&ifGenerationMatch=0&name={self._name(ref)}")
        md5 = hashlib.md5(data, usedforsecurity=False).digest()
        import base64

        r = await self._call("POST", url, content=data, headers={
            "Content-Type": "application/octet-stream",
            "x-goog-hash": "md5=" + base64.b64encode(md5).decode(),
        })
        if r.status_code == 412:
            raise StorageError("object already exists")
        if r.status_code >= 300:
            raise StorageError(f"object storage refused the write ({r.status_code})")

    async def get(self, ref: str) -> bytes:
        url = f"{_GCS_API}/storage/v1/b/{self._bucket}/o/{self._name(ref)}?alt=media"
        r = await self._call("GET", url)
        if r.status_code == 404:
            raise StorageError("object not found")
        if r.status_code >= 300:
            raise StorageError(f"object storage refused the read ({r.status_code})")
        return r.content

    async def delete(self, ref: str) -> None:
        """Remove every stored generation of the object.

        The bucket keeps object versions, so a plain delete only makes the live
        object noncurrent and the bytes stay readable indefinitely. Naming each
        generation deletes it. What remains is the bucket's own soft-delete
        window, which the platform operator controls and which expires by itself.
        """
        name = self._name(ref)
        base = f"{_GCS_API}/storage/v1/b/{self._bucket}/o"
        generations: list[str] = []
        page: str | None = None
        while True:
            listing = await self._call("GET", base, params={
                "prefix": ref, "versions": "true",
                "fields": "items(name,generation),nextPageToken",
                **({"pageToken": page} if page else {}),
            })
            if listing.status_code >= 300:
                raise StorageError(f"object storage refused the listing ({listing.status_code})")
            try:
                body = listing.json()
                # A prefix also matches longer names; only this object is ours.
                generations += [str(item["generation"]) for item in body.get("items", [])
                                if item.get("name") == ref]
                page = body.get("nextPageToken")
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise StorageError("object storage returned an unreadable listing") from exc
            if not page:
                break
        for generation in generations:
            r = await self._call("DELETE", f"{base}/{name}", params={"generation": generation})
            if r.status_code not in (204, 404) and r.status_code >= 300:
                raise StorageError(f"object storage refused the delete ({r.status_code})")


class ScanUnavailable(RuntimeError):
    """The scanner could not give a verdict; the version stays quarantined."""


class ClamdScanner:
    """clamd INSTREAM client. Verdicts: clean | infected. Anything else raises."""

    def __init__(
        self, host: str, port: int, *, timeout: float = 60.0, chunk: int = 64 * 1024,
        engine_version: str = "clamd",
    ) -> None:
        self._host, self._port = host, port
        self._timeout, self._chunk = timeout, chunk
        self._engine = engine_version

    async def scan(self, data: bytes) -> ScanResult:
        try:
            reply = await asyncio.wait_for(self._instream(data), timeout=self._timeout)
        except (TimeoutError, OSError) as exc:
            raise ScanUnavailable("scanner unreachable") from exc
        text = reply.rstrip(b"\0\n").decode("utf-8", "replace")
        digest = hashlib.sha256(data).hexdigest()
        # Same bytes + same engine -> same result id, bounded to fit scan_result_id (String(64)).
        prefix = f"{self._engine}:"[:24]
        result_id = f"{prefix}{digest[:64 - len(prefix)]}"
        if text.endswith("OK") and "FOUND" not in text:
            return ScanResult(result_id=result_id, verdict="clean")
        if text.endswith("FOUND"):
            return ScanResult(result_id=result_id, verdict="infected")
        # "INSTREAM size limit exceeded" and errors never become clean.
        raise ScanUnavailable("scanner returned no verdict")

    async def _instream(self, data: bytes) -> bytes:
        reader, writer = await asyncio.open_connection(self._host, self._port)
        try:
            writer.write(b"zINSTREAM\0")
            for i in range(0, len(data), self._chunk):
                part = data[i:i + self._chunk]
                writer.write(struct.pack("!L", len(part)) + part)
                await writer.drain()
            writer.write(struct.pack("!L", 0))
            await writer.drain()
            return await reader.read(4096)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
