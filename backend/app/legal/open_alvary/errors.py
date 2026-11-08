"""Typed Open Alvary failures. Messages never carry query or evidence text."""
from __future__ import annotations

from datetime import datetime


class OpenAlvaryError(Exception):
    """Base error. `code` is the provider problem code (or a local code)."""

    default_code = "open_alvary_error"

    def __init__(
        self,
        message: str = "",
        *,
        status: int | None = None,
        code: str | None = None,
        request_id: str | None = None,
        retryable: bool = False,
        retry_after_seconds: int | None = None,
    ) -> None:
        self.code = code or self.default_code
        self.status = status
        self.request_id = request_id
        self.retryable = retryable
        self.retry_after_seconds = retry_after_seconds
        super().__init__(message or self.code)


class EgressRejected(OpenAlvaryError):
    default_code = "egress_rejected"


class InvalidRequest(OpenAlvaryError):
    """Locally or remotely (400) invalid input."""

    default_code = "invalid_input"


class CredentialNotAccepted(InvalidRequest):
    default_code = "credential_not_accepted"


class UnsupportedFilter(InvalidRequest):
    default_code = "unsupported_filter"


class AuthenticationError(OpenAlvaryError):
    default_code = "invalid_credentials"


class CredentialRequired(AuthenticationError):
    default_code = "credential_required"


class InvalidCredentials(AuthenticationError):
    default_code = "invalid_credentials"


class AccessDenied(OpenAlvaryError):
    """403 with an unrecognised code."""

    default_code = "forbidden"


class InsufficientScope(AccessDenied):
    default_code = "insufficient_scope"


class EntitlementRequired(AccessDenied):
    default_code = "entitlement_required"


class EntitlementLapsed(AccessDenied):
    default_code = "entitlement_lapsed"


class JurisdictionNotIncluded(AccessDenied):
    default_code = "jurisdiction_not_included"


class AccountInactive(AccessDenied):
    default_code = "account_inactive"


class OrganisationSuspended(AccessDenied):
    default_code = "organisation_suspended"


class NotFound(OpenAlvaryError):
    default_code = "unavailable"


class Withdrawn(OpenAlvaryError):
    default_code = "withdrawn"


class ResultTooLarge(OpenAlvaryError):
    default_code = "result_too_large"


class RateLimited(OpenAlvaryError):
    default_code = "rate_limited"


class TemporarilyUnavailable(OpenAlvaryError):
    default_code = "temporarily_unavailable"


class PublicationChanged(OpenAlvaryError):
    """409 emission retry: publication changed while the response was built."""

    default_code = "publication_changed"


class RequestTimeout(OpenAlvaryError):
    default_code = "timeout"


class TransportFailure(OpenAlvaryError):
    default_code = "transport_error"


class ProviderServerError(OpenAlvaryError):
    default_code = "server_error"


class UnexpectedResponse(OpenAlvaryError):
    """The response did not match the contract; nothing is filled in."""

    default_code = "unexpected_response"


class RetryLater(OpenAlvaryError):
    """The delay exceeds the in-process cap: the caller schedules a durable
    wait until `until` instead of sleeping."""

    default_code = "retry_later"

    def __init__(self, until: datetime, cause: OpenAlvaryError | None = None) -> None:
        self.until = until
        self.cause = cause
        super().__init__(
            "retry later",
            status=cause.status if cause else None,
            code=cause.code if cause else None,
            request_id=cause.request_id if cause else None,
            retryable=True,
        )


_FORBIDDEN_BY_CODE: dict[str, type[AccessDenied]] = {
    "insufficient_scope": InsufficientScope,
    "entitlement_required": EntitlementRequired,
    "entitlement_lapsed": EntitlementLapsed,
    "jurisdiction_not_included": JurisdictionNotIncluded,
    "account_inactive": AccountInactive,
    "organisation_suspended": OrganisationSuspended,
}


def error_for_status(
    status: int,
    code: str | None,
    request_id: str | None,
    retry_after: int | None,
    retryable: bool | None,
) -> OpenAlvaryError:
    """Map an HTTP status and problem+json code to a typed exception."""
    def mk(cls: type[OpenAlvaryError], *, retry: bool = False) -> OpenAlvaryError:
        return cls(status=status, code=code, request_id=request_id,
                   retry_after_seconds=retry_after, retryable=retry)

    if status == 400:
        if code == "credential_not_accepted":
            return mk(CredentialNotAccepted)
        if code == "unsupported_filter":
            return mk(UnsupportedFilter)
        return mk(InvalidRequest)
    if status == 401:
        return mk(CredentialRequired if code == "credential_required" else InvalidCredentials)
    if status == 403:
        return mk(_FORBIDDEN_BY_CODE.get(code or "", AccessDenied))
    if status == 404:
        return mk(NotFound)
    if status == 409:
        return mk(PublicationChanged, retry=True)
    if status == 410:
        return mk(Withdrawn)
    if status == 413:
        return mk(ResultTooLarge)
    if status == 429:
        return mk(RateLimited, retry=True)
    if status == 503:
        return mk(TemporarilyUnavailable, retry=True)
    if status >= 500:
        return mk(ProviderServerError, retry=bool(retryable) or status in (502, 504))
    return mk(UnexpectedResponse)
