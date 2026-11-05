"""Authenticate every request to the private worker service (D30, D35).

Cloud Tasks (process-job wakes) and Cloud Scheduler (reconcile) call the worker
with a Google-signed OIDC ID token minted for a configured service account and
audience. Every request must carry one; there is no unauthenticated path.

Three verification paths, chosen by the token itself:

1. Intact Google signature (RS256): verified with the official google-auth
   library against Google's published certificates, including audience, issuer
   and expiry.
2. Signature redacted by Cloud Run: a private Cloud Run service with the
   invoker IAM check enabled verifies the Google signature and the
   roles/run.invoker binding at its front end, then forwards the token to the
   container with the signature replaced by ``SIGNATURE_REMOVED_BY_GOOGLE``.
   The container cannot re-verify that signature. This path is accepted ONLY
   when ``worker_trust_cloud_run_iam`` is explicitly enabled for such a
   deployment; the audience, issuer, expiry and email allowlist are still
   checked on the forwarded claims.
3. Development/automated tests: HS256 tokens signed with
   ``worker_dev_auth_secret``. Refused in production even if the secret is set.

After any path, the token's verified email must be in the configured invoker
allowlist (403 otherwise). Missing configuration refuses every request with an
explicit "not configured" error.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Literal

import jwt

from app.core.config import Settings

REDACTED_SIGNATURE = "SIGNATURE_REMOVED_BY_GOOGLE"
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")
DEV_ISSUER = "recourse-dev-worker-dispatch"
_CLOCK_SKEW_SECONDS = 10

InvokerMethod = Literal["google_signature", "cloud_run_iam", "development_secret"]


@dataclass(frozen=True)
class Invoker:
    email: str
    method: InvokerMethod


class InvokerAuthError(Exception):
    def __init__(self, status_code: int, reason: str) -> None:
        super().__init__(reason)
        self.status_code = status_code
        self.reason = reason


class InvokerAuthUnavailableError(Exception):
    """Verification could not run (e.g. Google certificates unreachable).
    Retryable: the caller should answer 503 so Cloud Tasks retries."""


def dev_auth_enabled(settings: Settings) -> bool:
    return bool(settings.worker_dev_auth_secret) and settings.environment != "production"


def worker_auth_missing(settings: Settings) -> list[str]:
    missing = []
    if not settings.effective_worker_audience:
        missing.append("WORKER_OIDC_AUDIENCE or WORKER_SERVICE_URL")
    if not settings.worker_invokers:
        missing.append("WORKER_INVOKER_SERVICE_ACCOUNTS")
    return missing


def mint_dev_invoker_token(
    settings: Settings,
    *,
    email: str | None = None,
    audience: str | None = None,
    ttl_seconds: int = 300,
) -> str:
    """HS256 worker token for local development and automated tests ONLY."""
    if not dev_auth_enabled(settings):
        raise RuntimeError(
            "development worker tokens are refused in production or when "
            "WORKER_DEV_AUTH_SECRET is not set"
        )
    now = int(time.time())
    claims = {
        "iss": DEV_ISSUER,
        "aud": audience if audience is not None else settings.effective_worker_audience,
        "email": email if email is not None else settings.worker_tasks_service_account,
        "email_verified": True,
        "iat": now,
        "exp": now + ttl_seconds,
    }
    return jwt.encode(claims, settings.worker_dev_auth_secret, algorithm="HS256")


class InvokerVerifier:
    """Verifies worker invocation tokens. ``google_request`` is the google-auth
    HTTP transport used to fetch Google's certificates; tests may inject a
    transport serving a locally generated certificate."""

    def __init__(self, settings: Settings, *, google_request: Any = None) -> None:
        self._settings = settings
        self._google_request = google_request

    def _transport(self) -> Any:
        if self._google_request is None:
            from google.auth.transport.requests import Request

            self._google_request = Request()
        return self._google_request

    async def verify(self, authorization: str | None) -> Invoker:
        settings = self._settings
        missing = worker_auth_missing(settings)
        if missing:
            raise InvokerAuthError(
                401, "worker invocation auth is not configured: " + ", ".join(missing)
            )
        if not authorization or not authorization.lower().startswith("bearer "):
            raise InvokerAuthError(401, "missing bearer token")
        token = authorization.split(" ", 1)[1].strip()
        parts = token.split(".")
        if len(parts) != 3:
            raise InvokerAuthError(401, "malformed token")
        try:
            alg = jwt.get_unverified_header(token).get("alg", "")
        except jwt.PyJWTError as exc:
            raise InvokerAuthError(401, "malformed token") from exc
        audience = settings.effective_worker_audience

        method: InvokerMethod
        if alg == "HS256":
            if not dev_auth_enabled(settings):
                raise InvokerAuthError(401, "unsupported token")
            claims = self._decode_dev(token, audience)
            method = "development_secret"
        elif alg == "RS256" and parts[2] == REDACTED_SIGNATURE:
            if not settings.worker_trust_cloud_run_iam:
                raise InvokerAuthError(
                    401,
                    "token signature was redacted by Cloud Run but Cloud Run IAM trust "
                    "is not enabled for this service",
                )
            claims = self._decode_redacted(token, audience)
            method = "cloud_run_iam"
        elif alg == "RS256":
            claims = await self._verify_google(token, audience)
            method = "google_signature"
        else:
            raise InvokerAuthError(401, "unsupported token")

        email = str(claims.get("email", "")).strip().lower()
        if not email or claims.get("email_verified") is not True:
            raise InvokerAuthError(401, "token has no verified email")
        if email not in settings.worker_invokers:
            raise InvokerAuthError(403, "invoker is not allowed to call the worker")
        return Invoker(email=email, method=method)

    def _decode_dev(self, token: str, audience: str) -> dict[str, Any]:
        try:
            return jwt.decode(
                token, self._settings.worker_dev_auth_secret, algorithms=["HS256"],
                audience=audience, issuer=DEV_ISSUER, leeway=_CLOCK_SKEW_SECONDS,
                options={"require": ["exp", "iat", "aud", "iss", "email"]},
            )
        except jwt.PyJWTError as exc:
            raise InvokerAuthError(401, f"invalid token: {exc.__class__.__name__}") from exc

    def _decode_redacted(self, token: str, audience: str) -> dict[str, Any]:
        # The signature was verified by Cloud Run's IAM front end; the claims
        # are still checked here (audience, issuer, expiry).
        try:
            claims = jwt.decode(
                token, algorithms=["RS256"], audience=audience, leeway=_CLOCK_SKEW_SECONDS,
                options={
                    "verify_signature": False, "verify_aud": True, "verify_exp": True,
                    "verify_iat": True, "require": ["exp", "iat", "aud", "iss", "email"],
                },
            )
        except jwt.PyJWTError as exc:
            raise InvokerAuthError(401, f"invalid token: {exc.__class__.__name__}") from exc
        if claims.get("iss") not in GOOGLE_ISSUERS:
            raise InvokerAuthError(401, "token was not issued by Google")
        return claims

    async def _verify_google(self, token: str, audience: str) -> dict[str, Any]:
        from google.auth import exceptions as gexc
        from google.oauth2 import id_token

        try:
            # google-auth fetches certificates over blocking HTTP: keep it off
            # the event loop. Audience is always passed (never None).
            return await asyncio.to_thread(
                id_token.verify_oauth2_token, token, self._transport(), audience,
                _CLOCK_SKEW_SECONDS,
            )
        except gexc.TransportError as exc:
            raise InvokerAuthUnavailableError("could not fetch Google certificates") from exc
        except (ValueError, gexc.GoogleAuthError, jwt.PyJWTError) as exc:
            raise InvokerAuthError(401, f"invalid token: {exc.__class__.__name__}") from exc
