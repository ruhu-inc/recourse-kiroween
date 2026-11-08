from datetime import UTC, date, datetime

import httpx

from app.legal.open_alvary import OpenAlvaryClient, ResearchQuery

BASE = "https://api.open.alvary.ai/api/v1"
NOW = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)


class Recorder:
    def __init__(self, *responses):
        self.requests: list[httpx.Request] = []
        self._responses = list(responses)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        r = self._responses.pop(0) if len(self._responses) > 1 else self._responses[0]
        return r(request) if callable(r) else r


def problem(status, code, headers=None, **extra):
    body = {"type": "x", "title": "t", "status": status, "code": code,
            "retryable": status in (429, 503), "request_id": "req-1", **extra}
    return httpx.Response(status, json=body, headers={"content-type": "application/problem+json",
                                                      **(headers or {})})


def make(rec, **kw):
    sleeps: list[float] = []

    async def sleeper(s):
        sleeps.append(s)

    client = OpenAlvaryClient(
        base_url=BASE, api_key="secret-key", transport=httpx.MockTransport(rec),
        sleeper=sleeper, clock=lambda: NOW, rng=lambda: 0.0, **kw,
    )
    client.sleeps = sleeps  # type: ignore[attr-defined]
    return client


def q(**kw):
    kw.setdefault("q", "notice period for terminating services contract")
    kw.setdefault("as_of", date(2026, 11, 8))
    return ResearchQuery(**kw)
