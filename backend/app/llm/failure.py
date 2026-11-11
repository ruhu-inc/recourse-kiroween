"""Classify provider failures as definitive pre-execution rejections or unknown.

A rejection returned before any inference (bad credentials, malformed request,
unknown model, quota or rate refusal, context too large) or a connection that was
never established means the provider did no work, so its reservation can be
released. Everything else (timeouts, disconnects after send, 5xx, cancellation)
may have executed and stays `uncertain` until reconciled.
"""
from __future__ import annotations

import sys
from collections.abc import Iterator

# Raised before the request body is sent: connect failures, not read/write ones.
_NOT_SENT = frozenset({"ConnectError", "ConnectionRefusedError", "EndpointConnectionError"})
_DEFINITIVE = (
    ("AuthenticationError", "provider_authentication_rejected"),
    ("PermissionDeniedError", "provider_permission_rejected"),
    ("NotFoundError", "provider_model_not_found"),
    ("RateLimitError", "provider_rate_limited"),
    ("BadRequestError", "provider_request_rejected"),  # includes ContextWindowExceededError
)


# A provider that is throttling, overloaded or briefly unreachable.
_TRANSIENT_STATUS = frozenset({408, 429, 500, 502, 503, 504})
_TRANSIENT_NAMES = (
    "Timeout", "RateLimitError", "ServiceUnavailableError", "InternalServerError",
    "BadGatewayError", "APIConnectionError", "ConnectError", "ConnectionError",
)


def transient_status(status_code: int | None) -> bool:
    return status_code in _TRANSIENT_STATUS


def transient(exc: BaseException) -> bool:
    """True when a failed provider call is worth repeating later.

    Used only for calls that do no billable work (token counting), where a retry
    cannot repeat an execution. Rejections that a retry cannot fix (credentials,
    permissions, unknown model, malformed request) and anything unrecognised are
    not transient."""
    for item in _chain(exc):
        if transient_status(getattr(item, "status_code", None)):
            return True
        names = {cls.__name__ for cls in type(item).__mro__}
        if any(marker in name for name in names for marker in _TRANSIENT_NAMES):
            return True
    return False


def _chain(exc: BaseException) -> Iterator[BaseException]:
    seen: list[BaseException] = []
    pending: list[BaseException | None] = [exc]
    while pending and len(seen) < 8:
        current = pending.pop()
        if current is None or any(current is item for item in seen):
            continue
        seen.append(current)
        pending += [current.__cause__, current.__context__,
                    getattr(current, "original_exception", None)]
    yield from seen


def no_execution_code(exc: BaseException) -> str | None:
    """Return an error code when the provider provably did no work, else None."""
    # An SDK exception can only exist if the SDK is already loaded; importing it here
    # would load its environment for no reason.
    sdk = sys.modules.get("litellm.exceptions")
    for name, code in _DEFINITIVE if sdk is not None else ():
        if isinstance(exc, getattr(sdk, name)):
            return code
    names = {cls.__name__ for item in _chain(exc) for cls in type(item).__mro__}
    if any("Timeout" in name for name in names):
        return None
    if names & _NOT_SENT:
        return "provider_connection_not_established"
    return None
