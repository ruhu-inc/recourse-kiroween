"""Tests for operations tasks 1.2 (service/image posture), 13.1 (retention registry),
and 18.1-18.3 (model-path isolation and LiteLLM-only enforcement).
"""
from __future__ import annotations

import ast
from pathlib import Path

from app.core.config import Settings
from app.core.deployment import deployment_errors
from app.core.retention import (
    BACKUP_WINDOWS,
    PROVISIONAL_STATUS,
    RETENTION_CLASSES,
    disclose_retention_summary,
    get_retention_class,
    retention_classes_for,
)
from tests.test_deployment import deployment_settings

REPO_ROOT = Path(__file__).resolve().parents[2]


# ------------------------------------------------------------------ Task 1.2


def test_cloud_run_service_files_and_dockerfile_posture() -> None:
    """Task 1.2: both service files set ENVIRONMENT, scaling, timeout, digest and IAM posture."""
    api_yaml = (REPO_ROOT / "infra" / "cloud-run" / "api-service.yaml").read_text(encoding="utf-8")
    worker_yaml = (REPO_ROOT / "infra" / "cloud-run" / "worker-service.yaml").read_text(
        encoding="utf-8"
    )
    dockerfile = (REPO_ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    image_check = (REPO_ROOT / "scripts" / "check_runtime_image.py").read_text(encoding="utf-8")

    # Both service files declare ENVIRONMENT and timeoutSeconds: 300 and pinned digests.
    for text in (api_yaml, worker_yaml):
        assert "{name: ENVIRONMENT, value:" in text
        assert "timeoutSeconds: 300" in text
        assert "@sha256:" in text

    # API: minScale 1, public invoker-iam-disabled, NO AWS_ROLE_ARN.
    assert 'minScale: "1"' in api_yaml
    assert 'invoker-iam-disabled: "true"' in api_yaml
    assert "AWS_ROLE_ARN" not in api_yaml

    # Worker: minScale 0, internal ingress, NO invoker-iam-disabled, pinned ClamAV sidecar.
    assert 'minScale: "0"' in worker_yaml
    assert "run.googleapis.com/ingress: internal" in worker_yaml
    assert "invoker-iam-disabled" not in worker_yaml
    assert "clamav" in worker_yaml.lower()

    # Dockerfile defaults to production and non-root UID 10001.
    assert "ENV ENVIRONMENT=production" in dockerfile
    assert "10001" in dockerfile

    # check_runtime_image.py verifies Config.Env ENVIRONMENT=production and bare startup refusal.
    assert 'ENVIRONMENT=production' in image_check
    assert 'Config"]["Env"]' in image_check
    assert '"state":"blocked"' in image_check


# ------------------------------------------------------------------ Task 13.1


def test_canonical_retention_class_registry_covers_all_eight_classes() -> None:
    """Task 13.1 / Requirement 29: all 8 classes exist, provisional, no invented fixed durations."""
    expected_keys = {
        "abandoned_drafts",
        "submitted_inquiries",
        "documents_and_extractions",
        "consent_and_authority_receipts",
        "audit_and_operational_logs",
        "professional_records",
        "matter_work_memory",
        "backups",
    }
    actual_keys = {rc.key for rc in RETENTION_CLASSES}
    assert actual_keys == expected_keys

    for rc in RETENTION_CLASSES:
        assert rc.approval_status == PROVISIONAL_STATUS
        assert "provisional" in rc.keep_period.lower()
        assert rc.deletion_trigger.strip()
        assert rc.exception.strip()
        assert rc.automated_purge_enabled is False
        assert get_retention_class(rc.key) == rc

    # Referenced by matters, documents, screening, and presence.
    for feature in ("matters", "documents", "screening", "presence"):
        assert len(retention_classes_for(feature)) >= 1

    summary = disclose_retention_summary()
    assert summary["approval_status"] == PROVISIONAL_STATUS
    assert summary["backup_windows"]["gcs_soft_delete_days"] == 7
    assert BACKUP_WINDOWS["restore_verified"] is False
    assert (REPO_ROOT / "docs" / "retention-policy.md").is_file()


# ------------------------------------------------------------------ Tasks 18.1-18.3


def test_vertex_location_defaults_to_global_and_api_refuses_aws_role_arn() -> None:
    """Tasks 18.1 & 18.2: Vertex requires global (D39); API refuses AWS_ROLE_ARN."""
    defaults = Settings(_env_file=None)
    assert defaults.vertex_location == "global"

    # europe-west1 is refused for Vertex model calls.
    regional = deployment_settings(vertex_location="europe-west1")
    assert any("VERTEX_LOCATION" in err for err in deployment_errors(regional, "worker"))
    assert any("VERTEX_LOCATION" in err for err in deployment_errors(regional, "api"))

    # API refuses AWS_ROLE_ARN; worker accepts a valid IAM role ARN.
    with_role = deployment_settings(
        aws_role_arn="arn:aws:iam::123456789012:role/recourse-bedrock"
    )
    assert any("AWS_ROLE_ARN" in err for err in deployment_errors(with_role, "api"))
    assert deployment_errors(with_role, "worker") == []


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            found.add(mod)
            for alias in node.names:
                if mod:
                    found.add(f"{mod}.{alias.name}")
                else:
                    found.add(alias.name)
    return found


def test_api_and_business_logic_never_import_provider_sdks_directly() -> None:
    """Task 18.3: API never builds a model provider; no API/service calls provider SDKs directly."""
    forbidden_sdks = ("litellm", "boto3", "google.genai", "vertexai", "anthropic", "openai")

    api_dir = REPO_ROOT / "backend" / "app" / "api"
    for py_file in sorted(api_dir.glob("*.py")):
        imports = _imported_modules(py_file)
        assert not any("get_provider" in imp for imp in imports), (
            f"API router {py_file.name} must not import get_provider"
        )
        for sdk in forbidden_sdks:
            assert not any(imp == sdk or imp.startswith(f"{sdk}.") for imp in imports), (
                f"API router {py_file.name} must not import provider SDK {sdk}"
            )

    services_dir = REPO_ROOT / "backend" / "app" / "services"
    for py_file in sorted(services_dir.glob("*.py")):
        imports = _imported_modules(py_file)
        for sdk in forbidden_sdks:
            assert not any(imp == sdk or imp.startswith(f"{sdk}.") for imp in imports), (
                f"Service {py_file.name} must not import provider SDK {sdk} directly"
            )
