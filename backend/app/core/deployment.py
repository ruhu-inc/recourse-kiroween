"""Prerelease deployment checks, without network access or secret disclosure.

Passing checks establishes configuration only. It cannot establish provider
access, database grants, Cloud Run IAM, legal coverage or release approval.
"""
from __future__ import annotations

import argparse
import json
import os
import re
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import ValidationError

from app.core.config import Settings, get_settings

Component = Literal["api", "worker"]
_ROLE_ARN = re.compile(r"arn:aws:iam::\d{12}:role/[A-Za-z0-9+=,.@_/-]{1,512}")
_SERVICE_ACCOUNT = re.compile(r"[a-z][a-z0-9-]*@[a-z][a-z0-9-]*\.iam\.gserviceaccount\.com")
# Guest tokens are HS256: the secret must be long enough to resist guessing.
GUEST_SECRET_MIN_LENGTH = 32


def _https_url(value: str, *, origin: bool = False) -> bool:
    if not value or any(c.isspace() for c in value) or "*" in value or "\\" in value:
        return False
    try:
        parts = urlsplit(value)
        return bool(
            parts.scheme == "https" and parts.hostname and parts.port in (None, 443)
            and parts.username is None and parts.password is None
            and not parts.query and not parts.fragment
            and (not origin or not parts.path)
        )
    except ValueError:
        return False


def deployment_errors(settings: Settings, component: Component) -> list[str]:
    """Safe messages contain setting names and requirements, never their values."""
    checks = [
        (settings.environment in ("staging", "production"),
         "ENVIRONMENT must be staging or production"),
        (bool(re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", settings.gcp_project_id)),
         "GCP_PROJECT_ID must identify the confirmed Recourse project"),
        (settings.database_connection_mode == "cloud_sql_iam",
         "DATABASE_CONNECTION_MODE must be cloud_sql_iam"),
        (settings.gcp_region == settings.cloud_tasks_location == "europe-west1",
         "GCP and Cloud Tasks regions must be europe-west1"),
        # D39 & Requirement 5.2: primary Vertex model calls require the global endpoint.
        (settings.vertex_location == "global",
         "VERTEX_LOCATION must be global for Vertex model calls (D39)"),
        (not settings.aws_role_arn
         or bool(_ROLE_ARN.fullmatch(settings.aws_role_arn)),
         "AWS_ROLE_ARN must be an IAM role ARN"),
        (settings.aws_region == "eu-north-1", "AWS_REGION must be eu-north-1"),
        (not settings.test_auth_secret and not settings.worker_dev_auth_secret,
         "TEST_AUTH_SECRET and WORKER_DEV_AUTH_SECRET must be unset"),
        (settings.llm_provider == "litellm", "LLM_PROVIDER must be litellm"),
        (settings.worker_dispatch_mode == "cloud_tasks",
         "WORKER_DISPATCH_MODE must be cloud_tasks"),
        (bool(settings.effective_cloud_tasks_project and settings.cloud_tasks_queue.strip()),
         "Cloud Tasks project and CLOUD_TASKS_QUEUE must be configured"),
        (_https_url(settings.worker_service_url, origin=True),
         "WORKER_SERVICE_URL must be an HTTPS origin"),
        (_https_url(settings.effective_worker_audience, origin=True),
         "WORKER_OIDC_AUDIENCE must be an HTTPS origin"),
        (bool(_SERVICE_ACCOUNT.fullmatch(settings.worker_tasks_service_account)),
         "WORKER_TASKS_SERVICE_ACCOUNT must identify a Google service account"),
        (_https_url(settings.open_alvary_base_url),
         "OPEN_ALVARY_BASE_URL must be an HTTPS URL without credentials or query"),
        # Open Alvary publishes only reviewed texts, so live research needs no
        # release lock here, only its key. Handoff and autonomous release stay
        # off: they release work without a lawyer, not read public law.
        (not settings.live_legal_corpus_enabled
         or bool(settings.open_alvary_api_key.get_secret_value().strip()),
         "LIVE_LEGAL_CORPUS_ENABLED requires OPEN_ALVARY_API_KEY"),
        (not (settings.alvary_handoff_enabled or settings.autonomous_release_enabled),
         "Prerelease deployment requires handoff and autonomous release flags off"),
        # Web grounding calls Gemini from the request, outside the model
        # budget ledger (no reservation, allowance or ModelCall). It stays off
        # in deployments until it runs as a metered, task-bound job.
        (not settings.web_grounding_enabled,
         "WEB_GROUNDING_ENABLED must be off until grounding is metered by the budget ledger"),
        (not settings.guest_chat_enabled
         or len(settings.guest_token_secret.get_secret_value().strip()) >= GUEST_SECRET_MIN_LENGTH,
         f"GUEST_TOKEN_SECRET must be at least {GUEST_SECRET_MIN_LENGTH} characters "
         "when GUEST_CHAT_ENABLED is true"),
    ]
    now = datetime.now(UTC)
    # Bulk and fallback may run on Vertex as well as Bedrock: on 2026-11-26 AWS
    # could not count tokens for Claude Haiku 5.5 or Sonnet 5.5 in eu-north-1
    # and had not enabled Claude for the account, so the owner moved them to
    # Gemini. The primary stays on Vertex.
    routes = {"vertex_ai/": settings.vertex_location, "bedrock/": settings.aws_region}
    for role, model_id, prefixes in (
        ("PRIMARY", settings.primary_model, ("vertex_ai/",)),
        ("BULK", settings.bulk_model, ("vertex_ai/", "bedrock/")),
        ("FALLBACK", settings.fallback_model, ("vertex_ai/", "bedrock/")),
    ):
        prefix = next((p for p in prefixes if model_id.startswith(p)), None)
        checks.append((prefix is not None and bool(model_id.removeprefix(prefix)),
                       f"{role}_MODEL must use the selected provider route"))
        region = routes[prefix] if prefix else None
        rate = settings.model_budget_rates.get(model_id)
        checks.append((bool(rate and rate.valid_until > now and rate.location == region),
                       f"MODEL_BUDGET_RATES requires current regional rates for {role}_MODEL"))
    if component == "api":
        parties = [p.strip() for p in settings.clerk_authorized_parties.split(",")]
        checks.extend([
            (not settings.aws_role_arn,
             "AWS_ROLE_ARN must not be configured on the API component"),
            (_https_url(settings.clerk_jwks_url) and _https_url(settings.clerk_issuer),
             "CLERK_JWKS_URL and CLERK_ISSUER must be HTTPS URLs"),
            (bool(parties) and all(_https_url(p, origin=True) for p in parties),
             "CLERK_AUTHORIZED_PARTIES must contain exact HTTPS frontend origins"),
            (bool(settings.operator_subjects.strip()), "OPERATOR_SUBJECTS must be configured"),
        ])
    else:
        invokers = settings.worker_invokers
        checks.extend([
            (bool(invokers) and all(_SERVICE_ACCOUNT.fullmatch(s) for s in invokers),
             "WORKER_INVOKER_SERVICE_ACCOUNTS must contain Google service accounts"),
            (settings.worker_tasks_service_account in invokers,
             "The Cloud Tasks service account must be in the worker invoker allowlist"),
            (settings.worker_trust_cloud_run_iam,
             "Private Cloud Run worker requires WORKER_TRUST_CLOUD_RUN_IAM"),
        ])
    return [detail for passed, detail in checks if not passed]


def require_deployment_settings(settings: Settings, component: Component) -> None:
    if settings.environment == "development":
        # Fail closed: Cloud Run sets K_SERVICE (services) and K_REVISION; a
        # deployed container must never run as development (Requirement 2.2).
        if os.environ.get("K_SERVICE") or os.environ.get("K_REVISION"):
            raise RuntimeError(
                "Deployment configuration refused: ENVIRONMENT must be staging or production "
                "on Cloud Run")
        return
    issues = deployment_errors(settings, component)
    if issues:
        raise RuntimeError("Deployment configuration refused: " + "; ".join(issues))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--component", choices=("api", "worker"), required=True)
    args = parser.parse_args()
    try:
        issues = deployment_errors(get_settings(), args.component)
    except ValidationError as exc:
        fields = sorted({".".join(map(str, error["loc"])) or "settings"
                         for error in exc.errors(include_input=False, include_context=False)})
        issues = ["Invalid settings: " + ", ".join(fields)]
    print(json.dumps({
        "component": args.component,
        "state": "blocked" if issues else "configuration_accepted",
        "issues": issues, "live_access": "not_verified", "release_approved": False,
    }))
    raise SystemExit(1 if issues else 0)


if __name__ == "__main__":
    main()
