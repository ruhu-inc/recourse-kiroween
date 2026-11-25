"""Async Open Alvary REST v1 client (server-side, credential in header only)."""
from __future__ import annotations

import asyncio
import logging
import random
import re
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any, TypeVar
from urllib.parse import quote, urlsplit

import httpx
from pydantic import BaseModel, ValidationError

from app.legal.open_alvary import egress
from app.legal.open_alvary.egress import ResearchQuery
from app.legal.open_alvary.errors import (
    CredentialNotAccepted,
    EgressRejected,
    InvalidRequest,
    OpenAlvaryError,
    RequestTimeout,
    RetryLater,
    TransportFailure,
    UnexpectedResponse,
    error_for_status,
)
from app.legal.open_alvary.models import (
    Anchor,
    ChangesResponse,
    CheckItem,
    CheckResponse,
    CitationResolution,
    Coverage,
    EvidencePack,
    Relationships,
    Source,
    Structure,
    TextSearchResult,
    Versions,
)

log = logging.getLogger("app.legal.open_alvary")

Params = list[tuple[str, str | int | float | bool | None]]
Sleeper = Callable[[float], Awaitable[None]]
Clock = Callable[[], datetime]
T = TypeVar("T", bound=BaseModel)

MAX_CHECK_BATCH = 100
_CREDENTIAL_PARAM = re.compile(r"(?i)(key|token)$")
_EXEMPT_PARAMS = frozenset({"resume_token"})


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _assert_no_credential_params(params: Params) -> None:
    for name, _ in params:
        if _CREDENTIAL_PARAM.search(name) and name not in _EXEMPT_PARAMS:
            raise CredentialNotAccepted(
                "credentials may only be sent in the Authorization header", status=400
            )


def _seg(value: str, *, field: str, safe: str = "") -> str:
    if not value or not value.strip():
        raise InvalidRequest(f"{field} is required")
    return quote(value, safe=safe)


class OpenAlvaryClient:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_seconds: float = 20.0,
        max_attempts: int = 3,
        requests_per_minute: int = 60,
        max_inline_delay_seconds: float = 30.0,
        backoff_base_seconds: float = 0.5,
        transport: httpx.AsyncBaseTransport | None = None,
        sleeper: Sleeper | None = None,
        clock: Clock | None = None,
        rng: Callable[[], float] | None = None,
    ) -> None:
        parts = urlsplit(base_url)
        if (
            parts.scheme not in ("https", "http") or not parts.hostname or parts.query
            or parts.fragment or parts.username is not None or parts.password is not None
        ):
            raise ValueError("base_url must be an http(s) URL without credentials or query")
        if not api_key:
            raise ValueError("api_key is required")
        if not 1 <= max_attempts <= 3:
            raise ValueError("max_attempts must be between 1 and 3")
        self._base = base_url.rstrip("/")
        self._max_attempts = max_attempts
        self._cap = max_inline_delay_seconds
        self._backoff = backoff_base_seconds
        self._sleep: Sleeper = sleeper or asyncio.sleep
        self._clock: Clock = clock or _utcnow
        self._rng = rng or random.random
        self._rpm = requests_per_minute
        self._sent: deque[datetime] = deque()
        self._http = httpx.AsyncClient(
            timeout=timeout_seconds,
            transport=transport,
            follow_redirects=False,  # a credential must never follow a redirect
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> OpenAlvaryClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    def __repr__(self) -> str:
        return f"OpenAlvaryClient(base={self._base!r})"

    # ------------------------------------------------------------------ core
    async def _throttle(self) -> None:
        now = self._clock()
        window = now - timedelta(seconds=60)
        while self._sent and self._sent[0] <= window:
            self._sent.popleft()
        if len(self._sent) >= self._rpm:
            wait = (self._sent[0] + timedelta(seconds=60) - now).total_seconds()
            if wait > self._cap:
                raise RetryLater(now + timedelta(seconds=wait))
            await self._sleep(max(wait, 0.0))
        self._sent.append(self._clock())

    def _delay(self, attempt: int, err: OpenAlvaryError) -> float:
        if err.retry_after_seconds is not None:
            return float(err.retry_after_seconds)
        return float(self._backoff * (2 ** (attempt - 1)) * (1 + self._rng()))

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Params | None = None,
        json_body: Any = None,
        expect_text: bool = False,
    ) -> Any:
        params = params or []
        _assert_no_credential_params(params)
        url = self._base + path
        attempt = 0
        while True:
            attempt += 1
            await self._throttle()
            err: OpenAlvaryError
            try:
                resp = await self._http.request(
                    method, url, params=httpx.QueryParams(params) if params else None,
                    json=json_body)
            except httpx.TimeoutException:
                err = RequestTimeout(retryable=True)
            except httpx.HTTPError:
                err = TransportFailure(retryable=True)
            else:
                if resp.status_code < 400:
                    log.info("open_alvary route=%s status=%s request_id=%s", path_route(path),
                             resp.status_code, resp.headers.get("x-request-id"))
                    return self._decode(resp, expect_text)
                err = self._problem(resp)
            log.warning("open_alvary route=%s status=%s request_id=%s code=%s",
                        path_route(path), err.status, err.request_id, err.code)
            if not err.retryable:
                raise err
            delay = self._delay(attempt, err)
            if delay > self._cap:
                raise RetryLater(self._clock() + timedelta(seconds=delay), err)
            if attempt >= self._max_attempts:
                raise err
            await self._sleep(delay)

    @staticmethod
    def _problem(resp: httpx.Response) -> OpenAlvaryError:
        code = request_id = None
        retry_after: int | None = None
        retryable: bool | None = None
        try:
            body = resp.json()
        except ValueError:
            body = None
        if isinstance(body, dict):
            code = body.get("code") if isinstance(body.get("code"), str) else None
            request_id = body.get("request_id") if isinstance(body.get("request_id"), str) else None
            r = body.get("retry_after_seconds")
            retry_after = r if isinstance(r, int) and r >= 0 else None
            retryable = body.get("retryable") if isinstance(body.get("retryable"), bool) else None
        header = resp.headers.get("retry-after")
        if header is not None and header.strip().isdigit():
            retry_after = int(header.strip())
        request_id = request_id or resp.headers.get("x-request-id")
        return error_for_status(resp.status_code, code, request_id, retry_after, retryable)

    @staticmethod
    def _decode(resp: httpx.Response, expect_text: bool) -> Any:
        if expect_text:
            return resp.text
        try:
            return resp.json()
        except ValueError:
            raise UnexpectedResponse("response was not JSON", status=resp.status_code) from None

    @staticmethod
    def _model(model: type[T], data: Any) -> T:
        try:
            return model.model_validate(data)
        except ValidationError:
            # Never echo the payload: it may contain evidence text.
            raise UnexpectedResponse("response did not match the contract") from None

    # ----------------------------------------------------------------- params
    @staticmethod
    def _query_params(query: ResearchQuery, *, retrieve: bool) -> Params:
        p: Params = [("q", query.q)]
        for j in query.jurisdictions:
            p.append(("jurisdiction", j))
        if query.scope:
            p.append(("scope", query.scope))
        if query.as_of:
            p.append(("as_of", query.as_of.isoformat()))
        if query.language:
            p.append(("language", query.language))
        for t in query.types:
            p.append(("type", t))
        for s in query.statuses:
            p.append(("status", s))
        if query.year_from is not None:
            p.append(("year_from", str(query.year_from)))
        if query.year_to is not None:
            p.append(("year_to", str(query.year_to)))
        if query.source_id:
            p.append(("source_id", query.source_id))
        if query.version_id:
            p.append(("version_id", query.version_id))
        retrieve_only = (query.max_units, query.max_evidence_bytes, query.include)
        if retrieve:
            if query.max_units is not None:
                p.append(("max_units", str(query.max_units)))
            if query.max_evidence_bytes is not None:
                p.append(("max_evidence_bytes", str(query.max_evidence_bytes)))
            for i in query.include:
                p.append(("include", i))
        elif any(v not in (None, ()) for v in retrieve_only):
            raise InvalidRequest(
                "max_units, max_evidence_bytes and include are /retrieve-only; "
                "they are not silently dropped for /search/text"
            )
        if not retrieve and len(query.jurisdictions) > 1:
            raise InvalidRequest("/search/text accepts one jurisdiction; not silently dropped")
        return p

    # ---------------------------------------------------------------- methods
    async def coverage(self) -> Coverage:
        return self._model(Coverage, await self._request("GET", "/coverage"))

    async def jurisdictions(self) -> list[dict[str, Any]]:
        """GET /jurisdictions: ids with their names and country codes."""
        data = await self._request("GET", "/jurisdictions")
        if not isinstance(data, list) or not all(isinstance(j, dict) for j in data):
            raise UnexpectedResponse("response did not match the contract")
        return data

    async def catalogue_search(
        self, q: str, *, jurisdiction: str | None = None,
        access: str = "all", limit: int = 25, offset: int = 0,
    ) -> dict[str, Any]:
        egress.check_text(q, max_chars=200)
        if access not in ("all", "open", "metadata"):
            raise InvalidRequest("access must be all, open or metadata")
        if not 1 <= limit <= 100 or offset < 0:
            raise InvalidRequest("limit must be 1-100 and offset >= 0")
        p: Params = [("q", q), ("access", access), ("limit", str(limit)), ("offset", str(offset))]
        if jurisdiction:
            p.append(("jurisdiction", jurisdiction))
        return self._dict(await self._request("GET", "/search", params=p))

    async def search_text(
        self, query: ResearchQuery, *, limit: int = 25, cursor: str | None = None,
    ) -> TextSearchResult:
        if not 1 <= limit <= 100:
            raise InvalidRequest("limit must be 1-100")
        p = self._query_params(query, retrieve=False)
        p.append(("limit", str(limit)))
        if cursor:
            p.append(("cursor", cursor))
        return self._model(TextSearchResult, await self._request("GET", "/search/text", params=p))

    async def retrieve_evidence(self, query: ResearchQuery) -> EvidencePack:
        p = self._query_params(query, retrieve=True)
        return self._model(EvidencePack, await self._request("GET", "/retrieve", params=p))

    async def resolve_citation(
        self, citation: str, *, as_of: date | None = None, language: str | None = None,
    ) -> CitationResolution:
        egress.check_identifier(citation, field="citation")
        p: Params = []
        if as_of:
            p.append(("as_of", as_of.isoformat()))
        if language:
            p.append(("language", language))
        path = "/citations/" + _seg(citation, field="citation", safe="/")
        return self._model(CitationResolution, await self._request("GET", path, params=p))

    async def get_anchor(self, anchor_id: str) -> Anchor:
        path = "/anchors/" + _seg(anchor_id, field="anchor_id")
        return self._model(Anchor, await self._request("GET", path))

    async def get_source(self, source_id: str) -> Source:
        path = "/sources/" + _seg(source_id, field="source_id")
        return self._model(Source, await self._request("GET", path))

    async def versions(
        self, source_id: str, *, as_of: date | None = None,
        language: str | None = None, expression_id: str | None = None,
    ) -> Versions:
        p: Params = []
        if as_of:
            p.append(("as_of", as_of.isoformat()))
        if language:
            p.append(("language", language))
        if expression_id:
            p.append(("expression_id", expression_id))
        path = "/sources/" + _seg(source_id, field="source_id") + "/versions"
        return self._model(Versions, await self._request("GET", path, params=p))

    async def get_text(self, version_id: str) -> str:
        path = "/versions/" + _seg(version_id, field="version_id") + "/text"
        return str(await self._request("GET", path, expect_text=True))

    async def structure(
        self, version_id: str, *, limit: int = 100, cursor: str | None = None,
    ) -> Structure:
        if not 1 <= limit <= 500:
            raise InvalidRequest("limit must be 1-500")
        p: Params = [("limit", str(limit))]
        if cursor:
            p.append(("cursor", cursor))
        path = "/versions/" + _seg(version_id, field="version_id") + "/structure"
        return self._model(Structure, await self._request("GET", path, params=p))

    async def relationships(
        self, source_id: str, *, kinds: Sequence[str] = (), locator: str | None = None,
        limit: int = 25, cursor: str | None = None,
    ) -> Relationships:
        if not 1 <= limit <= 100:
            raise InvalidRequest("limit must be 1-100")
        p: Params = [("limit", str(limit))]
        p.extend(("kind", k) for k in kinds)
        if locator:
            p.append(("locator", locator))
        if cursor:
            p.append(("cursor", cursor))
        path = "/sources/" + _seg(source_id, field="source_id") + "/relationships"
        return self._model(Relationships, await self._request("GET", path, params=p))

    async def check_currentness(self, items: Sequence[CheckItem]) -> CheckResponse:
        """POST /currentness, auto-chunked at 100 items. Result indexes are
        rewritten to the caller's overall item order."""
        if not items:
            raise InvalidRequest("at least one item is required")
        for it in items:
            has_anchor = bool(it.anchor_id)
            has_pair = bool(it.version_id and it.locator)
            if has_anchor == has_pair:
                raise InvalidRequest("each item needs anchor_id or version_id+locator")
        merged: CheckResponse | None = None
        for offset in range(0, len(items), MAX_CHECK_BATCH):
            chunk = items[offset:offset + MAX_CHECK_BATCH]
            body = {"items": [i.model_dump(exclude_none=True) for i in chunk]}
            part = self._model(CheckResponse, await self._request("POST", "/currentness",
                                                                   json_body=body))
            if len(part.results) != len(chunk):
                raise UnexpectedResponse("currentness result count differs from request")
            for r in part.results:
                r.index = offset + r.index
            if merged is None:
                merged = part
            else:
                merged.results.extend(part.results)
        assert merged is not None
        return merged

    async def changes(
        self, *, jurisdiction: str | None = None, work: str | None = None,
        type_: str | None = None, class_: str | None = None, language: str | None = None,
        q: str | None = None, limit: int = 25, cursor: str | None = None,
        resume_token: str | None = None, start: str | None = None,
    ) -> ChangesResponse:
        if not 1 <= limit <= 100:
            raise InvalidRequest("limit must be 1-100")
        if start not in (None, "now"):
            raise InvalidRequest("start must be 'now'")
        if q is not None:
            egress.check_text(q)
        p: Params = [("limit", str(limit))]
        for name, val in (("jurisdiction", jurisdiction), ("work", work), ("type", type_),
                          ("class", class_), ("language", language), ("q", q),
                          ("cursor", cursor), ("resume_token", resume_token), ("start", start)):
            if val:
                p.append((name, val))
        return self._model(ChangesResponse, await self._request("GET", "/changes", params=p))

    @staticmethod
    def _dict(data: Any) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise UnexpectedResponse("response did not match the contract")
        return data


def path_route(path: str) -> str:
    """Route template for logs: ids and citations are dropped."""
    segs = [s for s in path.split("/") if s]
    if not segs:
        return "/"
    if len(segs) == 1:
        return "/" + segs[0]
    if segs[0] == "citations":
        return "/citations/{citation}"
    tail = f"/{segs[2]}" if len(segs) > 2 else ""
    return f"/{segs[0]}/{{id}}{tail}"


__all__ = ["EgressRejected", "OpenAlvaryClient", "path_route"]
