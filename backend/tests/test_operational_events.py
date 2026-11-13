"""Operational events correlate failures without exporting private request data."""
import asyncio
import hashlib
import json
import logging
import traceback

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from starlette.responses import JSONResponse

from app.core.problem import Problem
from app.core.telemetry import (
    RequestEvents,
    ResponseInterrupted,
    correlation_id,
    log,
    record_failure,
)
from app.workers import dispatch

PRIVATE = "private-legal-facts-and-credential-value"


@pytest.fixture
def events(monkeypatch, caplog):
    monkeypatch.setattr(log, "handlers", [caplog.handler])
    monkeypatch.setattr(log, "propagate", False)
    caplog.set_level(logging.INFO, logger=log.name)
    yield lambda: [json.loads(record.message) for record in caplog.records
                   if record.name == log.name]


def app_with_events():
    app = FastAPI()
    app.add_middleware(RequestEvents, component="api")
    return app


async def test_success_logs_only_route_template_and_server_request_id(events):
    app = app_with_events()

    @app.post("/v1/matters/{matter_id}")
    async def route(request: Request):
        assert (await request.json())["message"] == PRIVATE
        return JSONResponse({"message": PRIVATE})

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/v1/matters/" + PRIVATE + "?query=" + PRIVATE,
                                     headers={"Authorization": PRIVATE, "X-Request-ID": PRIVATE},
                                     json={"message": PRIVATE})
    assert response.status_code == 200 and response.json() == {"message": PRIVATE}
    event, = events()
    assert PRIVATE not in json.dumps(event)
    assert event["correlation_id"] == response.headers["X-Request-ID"]
    assert len(event["correlation_id"]) == 32
    assert event["route"] == "/v1/matters/{matter_id}"
    assert event["outcome"] == "completed" and event["status"] == 200
    assert event["duration_ms"] >= 0 and correlation_id.get() is None


async def test_unmatched_route_never_logs_the_requested_path(events):
    app = app_with_events()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/" + PRIVATE)
    assert response.status_code == 404
    assert events()[0]["route"] == "unmatched"
    assert PRIVATE not in json.dumps(events())


async def test_problem_body_header_and_failure_event_share_the_same_id(events):
    app = app_with_events()

    @app.exception_handler(Problem)
    async def problem_handler(request, error):
        return JSONResponse(error.detail, status_code=error.status_code)

    @app.get("/protected")
    async def protected():
        raise Problem(401, "unauthorized", "Authentication required")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/protected")
    assert response.status_code == 401
    assert response.json()["correlation_id"] == response.headers["X-Request-ID"]
    assert events()[0]["correlation_id"] == response.json()["correlation_id"]


async def test_unhandled_error_returns_private_safe_response_without_traceback(events, caplog):
    app = app_with_events()

    @app.get("/broken")
    async def broken():
        raise RuntimeError(PRIVATE)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/broken")
    assert response.status_code == 500
    assert response.headers["Cache-Control"] == "no-store, private"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.json()["correlation_id"] == response.headers["X-Request-ID"]
    event, = events()
    assert event["error_type"] == "RuntimeError" and event["outcome"] == "failed"
    assert PRIVATE not in response.text + caplog.text
    assert all(record.exc_info is None for record in caplog.records)


async def test_concurrent_requests_keep_their_own_context(events):
    app = app_with_events()
    arrived = asyncio.Event()
    ids = []

    @app.get("/wait")
    async def wait():
        before = correlation_id.get()
        ids.append(before)
        if len(ids) == 2:
            arrived.set()
        await asyncio.wait_for(arrived.wait(), timeout=2)
        assert before == correlation_id.get()
        record_failure("worker_step", RuntimeError(PRIVATE), record_id=PRIVATE)
        return {"correlation_id": before}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        responses = await asyncio.gather(client.get("/wait"), client.get("/wait"))
    assert len(set(ids)) == 2
    assert {response.headers["X-Request-ID"] for response in responses} == set(ids)
    failures = [event for event in events() if event["event"] == "operation_failed"]
    assert {event["correlation_id"] for event in failures} == set(ids)
    assert all(event["record_sha256"] == hashlib.sha256(PRIVATE.encode()).hexdigest()
               for event in failures)
    assert PRIVATE not in json.dumps(events()) and correlation_id.get() is None


async def test_started_stream_failure_is_not_completed_or_logged_with_its_cause(events):
    async def streaming(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"first", "more_body": True})
        raise RuntimeError(PRIVATE)

    sent = []

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request", "body": b""}

    with pytest.raises(ResponseInterrupted) as caught:
        await RequestEvents(streaming, component="worker")(
            {"type": "http", "method": "GET", "path": "/" + PRIVATE}, receive, send,
        )
    assert PRIVATE not in "".join(traceback.format_exception(caught.value))
    assert len(sent) == 2 and sent[-1]["more_body"]
    assert events()[0]["outcome"] == "failed" and events()[0]["status"] == 200
    assert correlation_id.get() is None


async def test_request_cancellation_keeps_cancellation_semantics_and_resets_context(events):
    async def cancelled(scope, receive, send):
        raise asyncio.CancelledError()

    async def unused(*args):
        raise AssertionError("unused")

    with pytest.raises(asyncio.CancelledError):
        await RequestEvents(cancelled, component="worker")(
            {"type": "http", "method": "POST"}, unused, unused,
        )
    assert events()[0]["outcome"] == "interrupted" and events()[0]["status"] is None
    assert correlation_id.get() is None


async def test_lifespan_does_not_become_an_http_event(events):
    scopes = []

    async def lifespan(scope, receive, send):
        scopes.append(scope)

    async def unused(*args):
        raise AssertionError("unused")

    await RequestEvents(lifespan, component="api")({"type": "lifespan"}, unused, unused)
    assert scopes == [{"type": "lifespan"}] and events() == []


async def test_dispatch_lookup_does_not_log_exception_body_or_raw_record_id(events, caplog):
    class FailedSession:
        async def execute(self, *args):
            raise RuntimeError(PRIVATE)

    outcome = await dispatch.dispatch_job(FailedSession(), object(), PRIVATE)
    assert outcome == "failed"
    assert events()[0]["operation"] == "dispatch_lookup"
    assert PRIVATE not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


async def test_dispatch_error_records_only_exception_class(events):
    recorded = []

    class FailedSession:
        async def execute(self, query, params):
            recorded.append(params)
            raise RuntimeError(PRIVATE)

        async def rollback(self):
            pass

    await dispatch._record_dispatch(FailedSession(), dispatch.Wake(job_id=PRIVATE, seq=0),
                                    error="RuntimeError")
    assert recorded[0]["err"] == "RuntimeError"
    assert events()[0]["operation"] == "dispatch_record"
    assert PRIVATE not in json.dumps(events())


def test_failure_class_names_cannot_inject_content_into_logs(events):
    error = type(PRIVATE + "\n" + PRIVATE, (Exception,), {})(PRIVATE)
    record_failure("worker_release", error, record_id=PRIVATE)
    assert events()[0]["error_type"] == "Exception"
    assert PRIVATE not in json.dumps(events())


async def test_dispatch_record_rollback_failure_keeps_the_committed_request_recoverable(events):
    class FailedSession:
        async def execute(self, *args):
            raise RuntimeError(PRIVATE)

        async def rollback(self):
            raise ConnectionError(PRIVATE)

    await dispatch._record_dispatch(FailedSession(), dispatch.Wake(job_id=PRIVATE, seq=0),
                                    error=None)
    assert [event["operation"] for event in events()] == ["dispatch_record", "dispatch_rollback"]
    assert PRIVATE not in json.dumps(events())


SECRET = "sk-live-0123456789abcdefSECRETKEY"  # noqa: S105 -- sentinel
NARRATIVE = "my landlord Jane Doe evicted me on 3 May after the deposit dispute"


def _raise_with_private_values():
    narrative = NARRATIVE  # noqa: F841 -- a local that must never be logged
    raise ValueError(f"token={SECRET} {NARRATIVE}", SECRET, NARRATIVE)


def _fail_once():
    try:
        _raise_with_private_values()
    except ValueError as exc:
        return exc


def test_scrubbed_traceback_holds_frames_and_no_private_value(events, caplog, monkeypatch):
    monkeypatch.setenv("K_SERVICE", "recourse-worker")
    monkeypatch.setenv("K_REVISION", "recourse-worker-00007")
    error = _fail_once()
    record_failure("worker_step", error, record_id="job-1")
    event, = events()
    raw = caplog.text + json.dumps(event)
    assert SECRET not in raw and NARRATIVE not in raw and "Jane Doe" not in raw
    assert "raise ValueError" not in raw  # no source text
    assert event["error_type"] == "ValueError"
    assert event["@type"].endswith("ReportedErrorEvent")
    assert event["serviceContext"] == {"service": "recourse-worker",
                                       "version": "recourse-worker-00007"}
    functions = [f["function"] for f in event["error_frames"]]
    assert functions[-2:] == ["_fail_once", "_raise_with_private_values"]
    assert set(event["error_frames"][0]) == {"path", "function", "line", "error_type"}
    assert event["error_frames"][0]["path"] == "tests/test_operational_events.py" or \
        not event["error_frames"][0]["path"].startswith("/")
    assert event["message"].splitlines()[-1] == "ValueError"
    assert len(event["error_fingerprint"]) == 64


def test_equal_failures_share_a_fingerprint_and_different_ones_do_not(events):
    record_failure("worker_step", _fail_once(), record_id="a")
    record_failure("worker_step", _fail_once(), record_id="b")
    first, second = events()
    assert first["error_fingerprint"] == second["error_fingerprint"]
    try:
        raise KeyError(SECRET)
    except KeyError as exc:
        record_failure("worker_step", exc, record_id="c")
    assert events()[-1]["error_fingerprint"] != first["error_fingerprint"]


def test_frames_are_bounded_to_30_and_three_chained_causes():
    def recurse(n):
        if n:
            return recurse(n - 1)
        raise RuntimeError(SECRET)
    try:
        recurse(60)
    except RuntimeError as exc:
        from app.core.telemetry import scrubbed_frames
        assert len(scrubbed_frames(exc)) == 30
    err = None
    for i in range(6):
        try:
            raise OSError(f"{i}") from err
        except OSError as exc:
            err = exc
    from app.core.telemetry import scrubbed_frames
    assert len({f["line"] for f in scrubbed_frames(err)}) >= 1
    assert len(scrubbed_frames(err)) <= 4  # error plus three causes, one frame each


async def test_request_failure_event_is_reportable_and_scrubbed(events, caplog):
    app = app_with_events()

    @app.get("/broken")
    async def broken():
        _raise_with_private_values()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/broken")
    event, = events()
    assert SECRET not in response.text + caplog.text + json.dumps(event)
    assert NARRATIVE not in response.text + caplog.text + json.dumps(event)
    assert event["@type"].endswith("ReportedErrorEvent") and event["error_frames"]
    assert event["error_frames"][-1]["function"] == "_raise_with_private_values"
