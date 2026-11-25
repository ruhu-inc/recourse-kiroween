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
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import jwt
from fastapi import Depends, Header
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.problem import unauthorized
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
    if parties and claims.get("azp") not in parties:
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

    if header_alg == "RS256" and clerk_configured(settings):
        return await _verify_clerk(token, settings)
    if header_alg == "HS256" and test_auth_enabled(settings):
        return _verify_test_token(token, settings)
    if not clerk_configured(settings) and not test_auth_enabled(settings):
        raise unauthorized("authentication is not configured")
    raise unauthorized("unsupported token")


async def get_principal(
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_session),
) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise unauthorized("missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    claims = await verify_claims(token, settings)
    subject = str(claims["sub"])

    user = (
        await session.execute(select(User).where(User.auth_subject == subject))
    ).scalar_one_or_none()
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
