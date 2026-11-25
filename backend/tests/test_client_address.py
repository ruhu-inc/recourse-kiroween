"""Which X-Forwarded-For entry is the visitor, and what the diagnostic logs."""
import pytest
from starlette.requests import Request

from app.core.client_address import client_address, forwarded_shape


def request(forwarded: str | None, peer: str = "169.254.1.1") -> Request:
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded is not None else []
    return Request({"type": "http", "headers": headers, "client": (peer, 1234)})


@pytest.mark.parametrize("forwarded,hops,expected", [
    # A forged first entry is ignored once the trusted hops are set.
    ("203.0.113.9, 62.182.98.157, 74.125.210.198", 2, "62.182.98.157"),
    ("203.0.113.9, 62.182.98.157", 1, "62.182.98.157"),
    ("62.182.98.157,74.125.210.198", 2, "62.182.98.157"),
    # Fewer entries than trusted hops: the header cannot be trusted at all.
    ("62.182.98.157", 2, "169.254.1.1"),
    (None, 1, "169.254.1.1"),
    # Not yet measured: the first entry, as before.
    ("203.0.113.9, 62.182.98.157", 0, "203.0.113.9"),
    (None, 0, "169.254.1.1"),
])
def test_the_visitor_is_counted_from_the_trusted_end(forwarded, hops, expected):
    assert client_address(request(forwarded), hops) == expected


def test_the_diagnostic_never_logs_whole_addresses():
    shape = forwarded_shape(request("203.0.113.9, 2001:db8:1:2::5, nonsense"))
    assert shape == ["203.0.113.x", "2001:0db8:0001:x", "not-an-address"]


def test_guest_session_start_logs_the_shape_only_when_asked(monkeypatch):
    import json
    import logging

    from fastapi.testclient import TestClient

    from app.core import telemetry
    from app.core.config import get_settings
    from app.main import create_app

    lines: list[str] = []

    class Keep(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(record.getMessage())

    keep = Keep()
    telemetry.log.addHandler(keep)
    telemetry.log.setLevel(logging.INFO)
    try:
        app = create_app()
        for flag in (False, True):
            settings = get_settings().model_copy(update={"log_forwarded_shape": flag})
            app.dependency_overrides[get_settings] = lambda s=settings: s
            TestClient(app).post("/v1/guest/sessions",
                                 headers={"X-Forwarded-For": "203.0.113.9, 62.182.98.157"})
    finally:
        telemetry.log.removeHandler(keep)
    shapes = [json.loads(line) for line in lines if "guest_session_forwarded_shape" in line]
    assert len(shapes) == 1
    assert shapes[0]["forwarded_shape"] == ["203.0.113.x", "62.182.98.x"]
