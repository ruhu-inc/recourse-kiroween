"""Bounded operational metadata, separate from private records and audit evidence."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
import traceback
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

correlation_id: ContextVar[str | None] = ContextVar("request_correlation_id", default=None)
log = logging.getLogger("recourse.operations")
Operation = Literal[
    "dispatch_lookup",
    "dispatch_send",
    "dispatch_record",
    "dispatch_rollback",
    "worker_step",
    "worker_release",
    "outbox_dispatch_lookup",
    "outbox_dispatch_send",
    "outbox_dispatch_record",
    "outbox_dispatch_rollback",
    "outbox_send_uncertain",
    "outbox_reconcile_lookup",
    "outbox_dispatch_timeout",
    "outbox_conflict",
]
_LIBRARY_LOGGERS = (
    "LiteLLM", "LiteLLM Router", "LiteLLM Proxy", "httpx", "httpcore", "urllib3",
    "boto3", "botocore", "google", "vertexai", "sqlalchemy.engine", "sqlalchemy.pool",
)


def quiet_library_logs() -> None:
    # Library failures surface through bounded application events. Debug logs
    # from these namespaces may include payloads even when request logging is off.
    for name in _LIBRARY_LOGGERS:
        logging.getLogger(name)
    for name, logger in list(logging.Logger.manager.loggerDict.items()):
        if isinstance(logger, logging.Logger) and any(
            name == prefix or name.startswith(prefix + ".") for prefix in _LIBRARY_LOGGERS
        ):
            logger.disabled = True
            logger.setLevel(logging.CRITICAL + 1)
            logger.handlers = [logging.NullHandler()]
            logger.propagate = False


def configure_events(level: str) -> None:
    quiet_library_logs()
    if not any(handler.name == "recourse_operations" for handler in log.handlers):
        handler = logging.StreamHandler()
        handler.name = "recourse_operations"
        handler.setFormatter(logging.Formatter("%(message)s"))
        log.addHandler(handler)
    log.setLevel({"DEBUG": logging.DEBUG, "INFO": logging.INFO,
                  "WARNING": logging.WARNING, "ERROR": logging.ERROR,
                  "CRITICAL": logging.CRITICAL}.get(level.upper(), logging.INFO))
    log.propagate = False


def exception_name(error: Exception) -> str:
    name = type(error).__name__
    return name if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", name) else "Exception"


_APP_ROOT = Path(__file__).resolve().parent.parent
_MAX_FRAMES = 30
_MAX_CAUSES = 3
_ERROR_EVENT_TYPE = (
    "type.googleapis.com/google.devtools.clouderrorreporting.v1beta1.ReportedErrorEvent"
)
_IDENTIFIER = re.compile(r"[A-Za-z_<][A-Za-z0-9_<>.]{0,127}")


def _relative_path(filename: str) -> str:
    # Only a path inside the app package or an installed package is kept; never a
    # home directory or deployment path.
    path = Path(filename)
    try:
        return "app/" + path.resolve().relative_to(_APP_ROOT).as_posix()
    except (ValueError, OSError):
        pass
    parts = path.parts
    if "site-packages" in parts:
        return "/".join(parts[parts.index("site-packages") + 1:])[:200]
    return path.name[:100]


def scrubbed_frames(error: BaseException, limit: int = _MAX_FRAMES) -> list[dict[str, Any]]:
    """Path (relative), function name and line number only, for the error and up to
    three chained causes. Never reads source text, locals, or the message/arguments
    (FrameSummary.line and str(error) are not touched); they can hold client narrative.
    """
    frames: list[dict[str, Any]] = []
    seen: set[int] = set()
    current: BaseException | None = error
    chain = 0
    while current is not None and id(current) not in seen and chain <= _MAX_CAUSES:
        seen.add(id(current))
        cls = exception_name(current) if isinstance(current, Exception) else "BaseException"
        for frame in traceback.extract_tb(current.__traceback__):
            if len(frames) >= limit:
                return frames
            name = frame.name if _IDENTIFIER.fullmatch(frame.name) else "unknown"
            frames.append({"path": _relative_path(frame.filename), "function": name,
                           "line": int(frame.lineno or 0), "error_type": cls})
        current = current.__cause__ or current.__context__
        chain += 1
    return frames


def error_fingerprint(error: BaseException, frames: list[dict[str, Any]]) -> str:
    cls = exception_name(error) if isinstance(error, Exception) else "BaseException"
    return hashlib.sha256(json.dumps([cls, frames], sort_keys=True).encode()).hexdigest()


def error_report_fields(error: BaseException) -> dict[str, Any]:
    """Fields for a log entry that Cloud Error Reporting can group.

    Format: a JSON log entry with ``@type`` ReportedErrorEvent, ``serviceContext`` and a
    ``message`` holding a Python-style stack trace
    (https://cloud.google.com/error-reporting/docs/formatting-error-messages). The
    stack is built from scrubbed frames and the last line is the exception class only,
    so no message, argument, local or source text reaches the log.
    """
    frames = scrubbed_frames(error)
    cls = exception_name(error) if isinstance(error, Exception) else "BaseException"
    lines = ["Traceback (most recent call last):"]
    lines += [f'  File "{f["path"]}", line {f["line"]}, in {f["function"]}' for f in frames]
    lines.append(cls)
    return {
        "@type": _ERROR_EVENT_TYPE,
        "message": "\n".join(lines),
        "serviceContext": {"service": os.environ.get("K_SERVICE") or "recourse",
                           "version": os.environ.get("K_REVISION") or "unknown"},
        "error_fingerprint": error_fingerprint(error, frames),
        "error_frames": frames,
    }


def _event(level: int, fields: dict[str, Any]) -> None:
    log.log(level, json.dumps({
        "timestamp": datetime.now(UTC).isoformat(), "severity": logging.getLevelName(level),
        **fields,
    }, separators=(",", ":")))


def record_diagnostic(event: str, **fields: Any) -> None:
    """A one-line operational fact, written as an INFO event with the request's
    correlation id. Callers pass bounded, non-private values only."""
    _event(logging.INFO, {"event": event, "correlation_id": correlation_id.get(), **fields})


def record_error(event: str, **fields: Any) -> None:
    """A one-line ERROR event with a stable `event` name that monitoring alerts
    on (for example `database_schema_out_of_date`). Callers pass bounded,
    non-private values only."""
    _event(logging.ERROR, {"event": event, "correlation_id": correlation_id.get(), **fields})


def record_failure(operation: Operation, error: Exception, *, record_id: str) -> None:
    _event(logging.WARNING, {
        "event": "operation_failed", "operation": operation,
        "correlation_id": correlation_id.get(), "error_type": exception_name(error),
        **error_report_fields(error),
        "record_sha256": hashlib.sha256(record_id.encode()).hexdigest(),
    })


class ResponseInterrupted(RuntimeError):
    """A started response cannot be replaced; close it without exposing its cause."""


class RequestEvents:
    def __init__(self, app: ASGIApp, *, component: str, level: str = "INFO") -> None:
        self.app = app
        self.component = component
        configure_events(level)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid.uuid4().hex
        token = correlation_id.set(request_id)
        started = time.monotonic()
        status: int | None = None
        error_type: str | None = None
        failure: dict[str, Any] = {}
        completed = False

        async def send_response(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_response)
            completed = True
        except Exception as error:  # noqa: BLE001 -- no exception contents enter general logs
            error_type = exception_name(error)
            failure = error_report_fields(error)
            if status is not None:
                raise ResponseInterrupted(
                    "Response interrupted; correlation_id=" + request_id,
                ) from None
            response = JSONResponse(status_code=500, content={
                "code": "internal_error", "message": "Unable to process the request",
                "retryable": False, "correlation_id": request_id,
            }, headers={"Cache-Control": "no-store, private", "X-Content-Type-Options": "nosniff"})
            await response(scope, receive, send_response)
        finally:
            method = scope.get("method", "")
            if method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE"}:
                method = "OTHER"
            route = getattr(scope.get("route"), "path", None)
            event = {
                "event": "http_request", "component": self.component,
                "correlation_id": request_id, "method": method,
                "route": route if isinstance(route, str) and len(route) <= 256 else "unmatched",
                "status": status, "duration_ms": max(0, int((time.monotonic() - started) * 1000)),
                "outcome": "failed" if error_type else "completed" if completed else "interrupted",
            }
            if error_type:
                event["error_type"] = error_type
                event.update(failure)
            try:
                _event(logging.ERROR if error_type or (status and status >= 500) else logging.INFO,
                       event)
            finally:
                correlation_id.reset(token)
