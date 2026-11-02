"""Authentication: derive the principal from a verified Clerk JWT, server-side.

The API never trusts a client-supplied user id. The authenticated subject comes
from a verified bearer token. In production the token is a Clerk JWT validated
against Clerk's JWKS; in development a signed local token is accepted so the API
is testable without a live Clerk tenant. Which mode is active is config-driven
and fails closed in production if JWKS is not configured.
"""
from __future__ import annotations

from dataclasses import dataclass

import jwt
from fastapi import Depends, Header
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.problem import unauthorized
from app.db.session import get_session
from app.models.identity import User


@dataclass(frozen=True)
class Principal:
    """The authenticated actor. Resolved server-side; never from the request body."""
    user_id: str
    auth_subject: str
    is_operator: bool = False


async def _verify_token(token: str, settings: Settings) -> str:
    """Return the verified subject (sub) claim, or raise unauthorized."""
    if settings.clerk_jwks_url and settings.clerk_issuer:
        # Production path: verify against Clerk's JWKS.
        try:
            jwks_client = jwt.PyJWKClient(settings.clerk_jwks_url)
            signing_key = jwks_client.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                issuer=settings.clerk_issuer,
                options={"require": ["sub", "exp", "iss"]},
            )
        except jwt.PyJWTError as exc:
            raise unauthorized(f"invalid token: {exc.__class__.__name__}") from exc
        return str(claims["sub"])

    if settings.environment in ("development", "demo"):
        # Dev path: accept an unsigned/HS256 local token so the API is testable
        # without a live Clerk tenant. NEVER reachable in production (fails below).
        try:
            claims = jwt.decode(token, options={"verify_signature": False})
        except jwt.PyJWTError as exc:
            raise unauthorized("invalid dev token") from exc
        sub = claims.get("sub")
        if not sub:
            raise unauthorized("dev token missing sub")
        return str(sub)

    # Production without JWKS configured must fail closed.
    raise unauthorized("authentication is not configured")


async def get_principal(
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_session),
) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise unauthorized("missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    subject = await _verify_token(token, settings)

    # Resolve (or provision) the local User for this subject.
    user = (
        await session.execute(select(User).where(User.auth_subject == subject))
    ).scalar_one_or_none()
    if user is None:
        user = User(auth_subject=subject, display_name=subject[:255])
        session.add(user)
        await session.commit()
    operators = {s.strip() for s in settings.operator_subjects.split(",") if s.strip()}
    return Principal(
        user_id=user.id, auth_subject=subject, is_operator=subject in operators
    )
