"""Bounded operational metadata, separate from private records and audit evidence."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, Literal

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

correlation_id: ContextVar[str | None] = ContextVar("request_correlation_id", default=None)
log = logging.getLogger("recourse.operations")
Operation = Literal["dispatch_lookup", "dispatch_send", "dispatch_record", "dispatch_rollback",
                    "worker_step", "worker_release"]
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


def _event(level: int, fields: dict[str, Any]) -> None:
    log.log(level, json.dumps({
        "timestamp": datetime.now(UTC).isoformat(), "severity": logging.getLevelName(level),
        **fields,
    }, separators=(",", ":")))


def record_failure(operation: Operation, error: Exception, *, record_id: str) -> None:
    _event(logging.WARNING, {
        "event": "operation_failed", "operation": operation,
        "correlation_id": correlation_id.get(), "error_type": exception_name(error),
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
            try:
                _event(logging.ERROR if error_type or (status and status >= 500) else logging.INFO,
                       event)
            finally:
                correlation_id.reset(token)
