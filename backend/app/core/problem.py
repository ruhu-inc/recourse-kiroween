"""RFC-9457-style problem responses (docs/04 section 5).

Every error carries a stable code, a safe message, a retryability flag and a
correlation id. Sensitive detail never appears in the body or logs.
"""
from __future__ import annotations

import uuid

from fastapi import HTTPException

from app.core.telemetry import correlation_id as request_correlation_id


class Problem(HTTPException):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        correlation_id: str | None = None,
        reason: str | None = None,
        params: dict[str, str | int] | None = None,
    ) -> None:
        self.code = code
        self.retryable = retryable
        # An optional stable sub-code that says why, for clients that act on it
        # (for example sign_in_required: account_needed or free_replies_used).
        self.reason = reason
        # Optional structured parameters for localised client error rendering
        # (.kiro/drafts/multilingual, Requirement 4.8).
        self.params = params
        self.correlation_id = correlation_id or request_correlation_id.get() or uuid.uuid4().hex
        detail: dict[str, object] = {
            "code": code,
            "message": message,
            "retryable": retryable,
            "correlation_id": self.correlation_id,
        }
        if reason is not None:
            detail["reason"] = reason
        if params is not None:
            detail["params"] = params
        super().__init__(status_code=status_code, detail=detail)


def not_found(code: str = "not_found", message: str = "Resource not accessible") -> Problem:
    # Do not distinguish "missing" from "forbidden" — avoid enumeration (R02.4).
    return Problem(404, code, message)


def conflict(code: str, message: str) -> Problem:
    return Problem(409, code, message, retryable=False)


def unauthorized(message: str = "Authentication required") -> Problem:
    return Problem(401, "unauthorized", message)
