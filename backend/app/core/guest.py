"""Guest tokens and the guest endpoint allowlist (.kiro/drafts/guest-chat.md).

A guest token is minted by the API itself (POST /v1/guest/sessions): HS256,
signed with GUEST_TOKEN_SECRET, JWT header `kid: "guest"`, subject
`guest:<uuid>`, lasting GUEST_RETENTION_HOURS. The `kid` keeps it apart from
the HS256 test-token path, so a guest token is never read as a test token and
the reverse. Guest tokens are refused whenever guest chat is off or the secret
is empty.

Guests are deny-by-default: `get_principal` admits a guest token only on the
(method, route template) pairs below and answers everything else with
`403 sign_in_required` / `account_needed`.
"""
from __future__ import annotations

import hashlib
import hmac
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from fastapi import Request

from app.core.config import Settings

GUEST_KID = "guest"
GUEST_SUBJECT_PREFIX = "guest:"
# Tombstone subjects. A claim gives the signed-in account's own empty row a
# merged subject; the retention sweep gives an expired guest a retired one.
MERGED_SUBJECT_PREFIX = "merged:"
RETIRED_SUBJECT_PREFIX = "retired-guest:"
RESERVED_SUBJECT_PREFIXES = (GUEST_SUBJECT_PREFIX, MERGED_SUBJECT_PREFIX, RETIRED_SUBJECT_PREFIX)
_ISSUER = "recourse-guest"
_LEEWAY_SECONDS = 5

# Exactly the chat endpoints a guest may use: (method, route path template).
GUEST_ALLOWED_ROUTES: frozenset[tuple[str, str]] = frozenset({
    ("GET", "/v1/account"),
    ("GET", "/v1/my-agent"),
    ("GET", "/v1/coverage"),
    ("GET", "/v1/guest/status"),
    ("POST", "/v1/inquiries"),
    ("GET", "/v1/inquiries"),
    ("PATCH", "/v1/inquiries/{inquiry_id}"),
    ("GET", "/v1/inquiries/{inquiry_id}/summary"),
    ("GET", "/v1/inquiries/{inquiry_id}/timeline"),
    ("GET", "/v1/inquiries/{inquiry_id}/requests"),
    ("GET", "/v1/inquiries/{inquiry_id}/requests/{request_id}"),
    ("POST", "/v1/inquiries/{inquiry_id}/messages"),
    ("POST", "/v1/facts/{fact_id}/confirm"),
    ("POST", "/v1/facts/{fact_id}/reject"),
    ("PATCH", "/v1/facts/{fact_id}"),
})


class GuestTokenExpired(Exception):
    """The guest token's signature is valid but it has expired."""


class GuestTokenInvalid(Exception):
    """Not a valid guest token (bad signature, wrong shape, guest chat off)."""


def guest_secret(settings: Settings) -> str:
    return settings.guest_token_secret.get_secret_value()


def guest_chat_active(settings: Settings) -> bool:
    return settings.guest_chat_enabled and bool(guest_secret(settings).strip())


def is_guest_token(token: str) -> bool:
    try:
        return jwt.get_unverified_header(token).get("kid") == GUEST_KID
    except jwt.PyJWTError:
        return False


def new_guest_subject() -> str:
    return GUEST_SUBJECT_PREFIX + uuid.uuid4().hex


def guest_expiry(settings: Settings, now: datetime | None = None) -> datetime:
    return (now or datetime.now(UTC)) + timedelta(hours=settings.guest_retention_hours)


def mint_guest_token(subject: str, expires_at: datetime, settings: Settings,
                     *, issued_at: datetime | None = None) -> str:
    if not guest_chat_active(settings):
        raise GuestTokenInvalid("guest chat is not enabled")
    iat = issued_at or datetime.now(UTC)
    return jwt.encode(
        {"sub": subject, "iat": int(iat.timestamp()), "exp": int(expires_at.timestamp()),
         "iss": _ISSUER},
        guest_secret(settings), algorithm="HS256", headers={"kid": GUEST_KID},
    )


def verify_guest_token(token: str, settings: Settings) -> dict[str, Any]:
    """Return the verified guest claims, or raise GuestTokenExpired / GuestTokenInvalid."""
    if not guest_chat_active(settings):
        raise GuestTokenInvalid("guest chat is not enabled")
    if not is_guest_token(token):
        raise GuestTokenInvalid("not a guest token")
    try:
        claims: dict[str, Any] = jwt.decode(
            token, guest_secret(settings), algorithms=["HS256"], issuer=_ISSUER,
            leeway=_LEEWAY_SECONDS, options={"require": ["sub", "exp", "iat", "iss"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise GuestTokenExpired("guest token expired") from exc
    except jwt.PyJWTError as exc:
        raise GuestTokenInvalid(exc.__class__.__name__) from exc
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject.startswith(GUEST_SUBJECT_PREFIX):
        raise GuestTokenInvalid("not a guest subject")
    return claims


def guest_route_allowed(request: Request) -> bool:
    """Match the request's method and resolved route template against the allowlist."""
    route = request.scope.get("route")
    template = getattr(route, "path", None)
    return bool(template) and (request.method.upper(), template) in GUEST_ALLOWED_ROUTES


def client_network(request: Request) -> str:
    """The client address: the first X-Forwarded-For entry (Firebase Hosting and
    Cloud Run put the original client first), else the socket peer."""
    forwarded = request.headers.get("x-forwarded-for", "")
    first = forwarded.split(",", 1)[0].strip()
    if first:
        return first[:64]
    return request.client.host if request.client else "unknown"


def network_hash(address: str, settings: Settings) -> str:
    """Keyed hash of the network address; the address itself is never stored."""
    return hmac.new(guest_secret(settings).encode(), b"guest-network:" + address.encode(),
                    hashlib.sha256).hexdigest()
