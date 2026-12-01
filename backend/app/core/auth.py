"""Authentication: derive the principal from a VERIFIED bearer token, server-side.

The API never trusts a client-supplied user id. Every token's signature is
verified; there is no unsigned or "development" token path.

- Production and any deployed environment: Clerk session tokens (RS256),
  verified against Clerk's JWKS with issuer, expiry, not-before and (when
  configured) authorised-party checks.
- Automated tests only: HS256 tokens signed with TEST_AUTH_SECRET. This path is
  refused in production even if the secret is set, and is disabled whenever the
  secret is empty — so a running dev server without Clerk fails closed.

If neither verifier is configured, every request is rejected with an explicit
"authentication is not configured" error.

- Guest chat: HS256 guest tokens minted by the API (`kid: "guest"`, see
  app.core.guest). They are routed on the `kid` header before the test-token
  path so the two never mix, refused when guest chat is off or its secret is
  empty, never create a user row, and are admitted only on the guest endpoint
  allowlist; everything else answers `403 sign_in_required`.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

import jwt
from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import guest
from app.core.config import Settings, get_settings
from app.core.problem import Problem, unauthorized
from app.db.session import get_session
from app.models.identity import User

_LEEWAY_SECONDS = 5


@dataclass(frozen=True)
class Principal:
    """The authenticated actor. Resolved server-side; never from the request body."""
    user_id: str
    auth_subject: str
    is_operator: bool = False
    # The sign-in provider's verified email for this account, lower-cased, or
    # None when the token carries none or it is not verified. Used only to
    # match firm invitations addressed to that email.
    verified_email: str | None = None
    # A signed-out visitor using guest chat. Guests reach only the guest
    # endpoint allowlist (app.core.guest); everything else is refused.
    is_guest: bool = False


@lru_cache(maxsize=4)
def _jwks_client(url: str) -> jwt.PyJWKClient:
    # One client per JWKS URL so signing keys are cached across requests.
    return jwt.PyJWKClient(url, cache_keys=True, lifespan=3600)


def clerk_configured(settings: Settings) -> bool:
    return bool(settings.clerk_jwks_url and settings.clerk_issuer)


def test_auth_enabled(settings: Settings) -> bool:
    return bool(settings.test_auth_secret) and settings.environment != "production"


async def _verify_clerk(token: str, settings: Settings) -> dict[str, Any]:
    try:
        client = _jwks_client(settings.clerk_jwks_url)
        # PyJWKClient fetches over the network; keep it off the event loop.
        signing_key = await asyncio.to_thread(client.get_signing_key_from_jwt, token)
        claims = jwt.decode(
            token, signing_key.key, algorithms=["RS256"], issuer=settings.clerk_issuer,
            leeway=_LEEWAY_SECONDS, options={"require": ["sub", "exp", "iat", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise unauthorized(f"invalid token: {exc.__class__.__name__}") from exc
    parties = {p.strip() for p in settings.clerk_authorized_parties.split(",") if p.strip()}
    azp = claims.get("azp")
    # Native apps' tokens carry no azp; they pass only when explicitly allowed.
    native = azp is None and settings.clerk_allow_native_sessions
    if parties and azp not in parties and not native:
        raise unauthorized("token was issued for an unauthorised party")
    return claims


def _verify_test_token(token: str, settings: Settings) -> dict[str, Any]:
    try:
        claims = jwt.decode(
            token, settings.test_auth_secret, algorithms=["HS256"],
            options={"require": ["sub", "exp"]},
        )
    except jwt.PyJWTError as exc:
        raise unauthorized(f"invalid token: {exc.__class__.__name__}") from exc
    return claims


async def verify_token(token: str, settings: Settings) -> str:
    """Return the verified subject (sub), or raise unauthorized."""
    return str((await verify_claims(token, settings))["sub"])


def verified_email(claims: dict[str, Any]) -> str | None:
    """The email the sign-in provider verified, from custom session claims.

    Clerk adds these when the session token is customised with
    `"email": "{{user.primary_email_address}}"` and
    `"email_verified": "{{user.email_verified}}"`. Anything else (missing,
    not a string, not explicitly verified) is treated as no email.
    """
    email = claims.get("email")
    if claims.get("email_verified") is not True or not isinstance(email, str):
        return None
    email = email.strip().lower()
    return email if "@" in email and len(email) <= 320 else None


async def verify_claims(token: str, settings: Settings) -> dict[str, Any]:
    """Return the verified token claims, or raise unauthorized."""
    header_alg = ""
    try:
        header_alg = jwt.get_unverified_header(token).get("alg", "")
    except jwt.PyJWTError as exc:
        raise unauthorized("malformed token") from exc

    # Guest tokens are resolved only by get_principal, never as a sign-in.
    if guest.is_guest_token(token):
        raise unauthorized("unsupported token")
    if header_alg == "RS256" and clerk_configured(settings):
        return await _verify_clerk(token, settings)
    if header_alg == "HS256" and test_auth_enabled(settings):
        return _verify_test_token(token, settings)
    if not clerk_configured(settings) and not test_auth_enabled(settings):
        raise unauthorized("authentication is not configured")
    raise unauthorized("unsupported token")


def sign_in_required(reason: str, message: str) -> Problem:
    return Problem(403, "sign_in_required", message, reason=reason)


async def _guest_principal(
    token: str, request: Request, settings: Settings, session: AsyncSession,
) -> Principal:
    try:
        claims = guest.verify_guest_token(token, settings)
    except guest.GuestTokenExpired as exc:
        raise Problem(401, "unauthorized", "Guest session has ended",
                      reason="guest_expired") from exc
    except guest.GuestTokenInvalid as exc:
        raise unauthorized("unsupported token") from exc
    # Deny by default: only the explicit guest chat endpoints.
    if not guest.guest_route_allowed(request):
        raise sign_in_required("account_needed", "Sign in to do this")
    subject = str(claims["sub"])
    user = (
        await session.execute(select(User).where(
            User.auth_subject == subject, User.is_guest.is_(True)))
    ).scalar_one_or_none()
    # A guest row is never created here: it comes only from POST /v1/guest/sessions.
    # A claimed or retired guest no longer has this subject.
    now = datetime.now(UTC)
    if user is None or user.guest_expires_at is None or user.guest_expires_at <= now:
        raise Problem(401, "unauthorized", "Guest session has ended", reason="guest_expired")
    return Principal(user_id=user.id, auth_subject=subject, is_guest=True)


async def get_principal(
    request: Request,
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_session),
) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise unauthorized("missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    if guest.is_guest_token(token):
        return await _guest_principal(token, request, settings, session)
    claims = await verify_claims(token, settings)
    subject = str(claims["sub"])
    # Guest and retired-account subjects are reserved: a sign-in token can never
    # act as a guest row or as a tombstone left by a claim or retention sweep.
    if subject.startswith(guest.RESERVED_SUBJECT_PREFIXES):
        raise unauthorized("unsupported subject")

    user = (
        await session.execute(select(User).where(User.auth_subject == subject))
    ).scalar_one_or_none()
    if user is not None and user.is_guest:
        raise unauthorized("unsupported subject")
    if user is None:
        await session.execute(
            # The subject is an account id, not a name: never store it as one.
            insert(User).values(auth_subject=subject, display_name="")
            .on_conflict_do_nothing(index_elements=[User.auth_subject])
        )
        await session.commit()
        user = (
            await session.execute(select(User).where(User.auth_subject == subject))
        ).scalar_one()
    operators = {s.strip() for s in settings.operator_subjects.split(",") if s.strip()}
    return Principal(user_id=user.id, auth_subject=subject, is_operator=subject in operators,
                     verified_email=verified_email(claims))
