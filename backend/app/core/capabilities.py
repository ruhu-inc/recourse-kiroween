"""Configuration capability report (task 1.4).

States what is CONFIGURED in this process, never what is live. A configured
model ID and region is not evidence that the model exists in that region or
that the account can call it; those are credentialed smoke tests recorded under
task 10.11 (see backend/README.md, "Credentialed checks"). Secrets and secret
values never appear in the report.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from app.core.config import Settings

log = logging.getLogger("recourse.capabilities")

NOT_VERIFIED = "not_verified"  # live access is established only by 10.11 evidence


def _model(model_id: str, settings: Settings) -> dict[str, Any]:
    if not model_id:
        return {"state": "not_configured", "detail": "no model ID configured"}
    if model_id.startswith("vertex_ai/"):
        project = settings.effective_vertex_project
        out: dict[str, Any] = {
            "state": "configured" if project else "not_configured",
            "provider": "vertex_ai", "model_id": model_id,
            "region": settings.vertex_location, "project_configured": bool(project),
        }
        if not project:
            out["detail"] = "missing VERTEX_PROJECT or GCP_PROJECT_ID"
    elif model_id.startswith("bedrock/"):
        out = {"state": "configured", "provider": "bedrock", "model_id": model_id,
               "region": settings.aws_region}
    else:
        out = {"state": "configured", "provider": model_id.split("/", 1)[0],
               "model_id": model_id}
    out["live_access"] = NOT_VERIFIED
    return out


def substantive_responses() -> dict[str, Any]:
    """Fixed state, not a setting. Substantive replies exist only behind the per-matter
    gate of task 8.10 (current cleared screening plus separate client consent)."""
    from app.services import reply_scope
    return {
        "state": "gated", "task": "8.10", "detail": reply_scope.SUBSTANTIVE_BLOCKED,
        "allowed_reply_scopes": sorted(reply_scope.ALLOWED_SCOPES),
        "gated_reply_scopes": sorted(reply_scope.SUBSTANTIVE_SCOPES),
        "requires": ["cleared_conflict_screening", "client_disclosure_consent"],
    }


def document_capability(settings: Settings) -> dict[str, Any]:
    """Private document ingestion: each provider is reported blocked until configured."""
    from app.documents.interfaces import build_ocr, build_scanner, storage_status
    from app.documents.settings import get_document_settings

    ds = get_document_settings()
    storage_state, storage_reason = storage_status(ds, settings.environment)
    scanner_ok = build_scanner(ds) is not None
    ocr_ok = build_ocr() is not None
    return {
        "state": "blocked" if storage_state != "configured" or not scanner_ok else "configured",
        "storage": {"state": storage_state, "reason": storage_reason},
        "malware_scanner": {
            "state": "configured" if scanner_ok else "blocked",
            "detail": None if scanner_ok else "none configured: versions stay quarantined",
        },
        "ocr": {
            "state": "configured" if ocr_ok else "blocked",
            "detail": None if ocr_ok else "none configured: image pages are reported as partial",
        },
        "docx_parser": {"state": "configured", "parser": "stdlib"},
        "pdf_parser": {
            "state": "available",
            "detail": "text-layer PDFs only; pages without text need OCR (not configured)"},
        "limits": ds.limits(),
        "live_access": NOT_VERIFIED,
    }


def capability_report(settings: Settings) -> dict[str, Any]:
    from app.core.auth import clerk_configured, test_auth_enabled
    from app.workers.auth import dev_auth_enabled, worker_auth_missing
    from app.workers.dispatch import dispatch_capability

    clerk_missing = [name for name, value in (
        ("CLERK_JWKS_URL", settings.clerk_jwks_url), ("CLERK_ISSUER", settings.clerk_issuer),
    ) if not value]
    clerk: dict[str, Any] = {
        "state": "configured" if clerk_configured(settings) else "not_configured",
        "authorized_parties_checked": bool(settings.clerk_authorized_parties.strip()),
        "native_sessions_allowed": settings.clerk_allow_native_sessions,
        "test_token_path_enabled": test_auth_enabled(settings),
        "live_access": NOT_VERIFIED,
    }
    if clerk_missing:
        clerk["missing"] = clerk_missing

    provider = settings.llm_provider.lower()
    models: dict[str, Any] = {
        "provider": provider,
        "primary": _model(settings.primary_model, settings),
        "bulk": _model(settings.bulk_model, settings),
        "fallback": _model(settings.fallback_model, settings),
    }
    if provider == "mock":
        models["detail"] = ("mock test double selected; refused in production and not a "
                            "real model route")
    now = datetime.now(UTC)
    missing_rates = [role for role, model_id in (
        ("primary", settings.primary_model), ("bulk", settings.bulk_model),
        ("fallback", settings.fallback_model),
    ) if model_id not in settings.model_budget_rates
        or settings.model_budget_rates[model_id].valid_until <= now
        or settings.model_budget_rates[model_id].location != (
            settings.vertex_location if model_id.startswith("vertex_ai/") else settings.aws_region)]
    models["task_budget"] = {
        "state": "not_configured" if missing_rates else "configured",
        "missing_rate_roles": missing_rates,
        "counting": "exact provider count required; estimates are refused",
        "cost_accounting": "approved upper rates; not provider invoices",
        "live_access": NOT_VERIFIED,
    }

    dispatch = dispatch_capability(settings)
    worker_dispatch: dict[str, Any] = {
        "state": dispatch.state, "mode": dispatch.mode, "detail": dispatch.detail,
    }
    if dispatch.missing:
        worker_dispatch["missing"] = list(dispatch.missing)
    if settings.worker_dispatch_mode == "cloud_tasks":
        worker_dispatch.update(
            location=settings.cloud_tasks_location, queue=settings.cloud_tasks_queue,
            dispatch_deadline_seconds=settings.cloud_tasks_dispatch_deadline_seconds,
            live_access=NOT_VERIFIED,
        )

    auth_missing = worker_auth_missing(settings)
    worker_oidc: dict[str, Any] = {
        "state": "configured" if not auth_missing else "not_configured",
        "audience_configured": bool(settings.effective_worker_audience),
        "allowed_invokers": len(settings.worker_invokers),
        "cloud_run_iam_trusted": settings.worker_trust_cloud_run_iam,
        "development_tokens_enabled": dev_auth_enabled(settings),
        "live_access": NOT_VERIFIED,
    }
    if auth_missing:
        worker_oidc["missing"] = auth_missing

    database = {
        "state": "configured",
        "mode": settings.database_connection_mode,
        "iam_authentication": settings.database_connection_mode == "cloud_sql_iam",
        "detail": "connection configured; reachability is reported by /readyz",
        "live_access": NOT_VERIFIED,
    }
    return {
        "environment": settings.environment,
        "gcp_region": settings.gcp_region,
        "capabilities": {
            "auth.clerk": clerk,
            "models": models,
            "worker.dispatch": worker_dispatch,
            "worker.oidc": worker_oidc,
            "database": database,
            "professional.substantive_responses": substantive_responses(),
            "documents": document_capability(settings),
            "notifications.in_app": {
                "state": "available",
                "detail": (
                    "durable in-app notification record and principal-scoped API implemented; "
                    "deployed smoke check required for live verification"
                ),
                "live_access": NOT_VERIFIED,
            },
            "notifications.email": {
                "state": "not_built",
                "detail": (
                    "no SES sender, outbox dispatch, receipt reconciliation or live check exists"
                ),
            },
            "consultations": {
                "state": "blocked" if dispatch.state != "configured" else "configured",
                "detail": (
                    "blocked until outbox worker dispatch is configured; "
                    "delivery never creates a booking or legal engagement"
                    if dispatch.state != "configured"
                    else "outbox consultation delivery and recipient inbox configured; "
                    "live delivery requires credentialed smoke check"
                ),
                "calendar_booking": "deferred",
                "email_notices": "not_built",
                "live_access": NOT_VERIFIED,
            },
        },
        "limits": {
            "step_budget_seconds": settings.worker_step_budget_seconds,
            "worker_request_timeout_seconds": settings.worker_request_timeout_seconds,
            "lease_seconds": settings.worker_lease_seconds,
            "dispatch_deadline_seconds": settings.cloud_tasks_dispatch_deadline_seconds,
            "model_daily": {
                "period": "UTC admission day",
                "platform": {
                    "max_tokens": settings.model_platform_daily_max_tokens,
                    "max_model_calls": settings.model_platform_daily_max_calls,
                    "max_cost_usd_nanos": settings.model_platform_daily_max_cost_usd_nanos,
                },
                "user": {
                    "max_tokens": settings.model_user_daily_max_tokens,
                    "max_model_calls": settings.model_user_daily_max_calls,
                    "max_cost_usd_nanos": settings.model_user_daily_max_cost_usd_nanos,
                },
                "organisation": {
                    "max_tokens": settings.model_organisation_daily_max_tokens,
                    "max_model_calls": settings.model_organisation_daily_max_calls,
                    "max_cost_usd_nanos": settings.model_organisation_daily_max_cost_usd_nanos,
                },
            },
            "message_daily": {
                "period": "UTC admission day",
                "platform": settings.message_platform_daily_max_messages,
                "user": settings.message_user_daily_max_messages,
                "organisation": settings.message_organisation_daily_max_messages,
            },
        },
        "note": ("configured is not live: credentialed model/region/account, identity and "
                 "dispatch smoke tests are task 10.11 evidence"),
    }


def log_capabilities(settings: Settings, *, component: str) -> None:
    """One startup log line per capability (no secrets)."""
    report = capability_report(settings)
    for name, cap in report["capabilities"].items():
        if name == "models":
            for role in ("primary", "bulk", "fallback"):
                m = cap[role]
                log.info("%s capability models.%s: %s %s region=%s live_access=%s", component,
                         role, m["state"], m.get("model_id"), m.get("region"),
                         m.get("live_access"))
            continue
        log.info("%s capability %s: %s %s", component, name, cap["state"],
                 cap.get("detail") or cap.get("missing") or "")
