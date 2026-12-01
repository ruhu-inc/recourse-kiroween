"""Configuration acceptance is independent of live readiness or release approval."""
import json
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.deployment import deployment_errors


def deployment_settings(**changes):
    rates = {
        model: {
            "location": location, "input_usd_nanos_per_token": 1,
            "output_usd_nanos_per_token": 2, "source": "synthetic test rate; not billing evidence",
            "valid_until": datetime.now(UTC) + timedelta(days=1),
        }
        for model, location in (
            ("vertex_ai/test-primary", "global"),
            ("bedrock/test-bulk", "eu-north-1"), ("bedrock/test-fallback", "eu-north-1"),
        )
    }
    return Settings(_env_file=None, **{
        "environment": "production", "test_auth_secret": "", "worker_dev_auth_secret": "",
        "llm_provider": "litellm",
        "gcp_project_id": "test-project", "database_connection_mode": "cloud_sql_iam",
        "cloud_sql_instance": "test-project:europe-west1:test-instance",
        "cloud_sql_database": "test_database", "cloud_sql_iam_user": "runtime@test-project.iam",
        "primary_model": "vertex_ai/test-primary", "bulk_model": "bedrock/test-bulk",
        "fallback_model": "bedrock/test-fallback", "model_budget_rates": rates,
        "worker_dispatch_mode": "cloud_tasks", "cloud_tasks_queue": "test-jobs",
        "worker_service_url": "https://worker.example.invalid",
        "worker_tasks_service_account": "tasks@test-project.iam.gserviceaccount.com",
        "worker_invoker_service_accounts": "tasks@test-project.iam.gserviceaccount.com",
        "worker_trust_cloud_run_iam": True,
        "clerk_issuer": "https://identity.example.invalid",
        "clerk_jwks_url": "https://identity.example.invalid/.well-known/jwks.json",
        "clerk_authorized_parties": "https://app.example.invalid",
        "operator_subjects": "test-operator", **changes,
    })


@pytest.mark.parametrize("component", ["api", "worker"])
def test_complete_configuration_is_not_live_verification(component):
    assert deployment_errors(deployment_settings(), component) == []
    assert deployment_errors(deployment_settings(environment="staging"), component) == []


@pytest.mark.parametrize("field,value,expected", [
    ("environment", "development", "ENVIRONMENT"),
    ("gcp_project_id", "", "GCP_PROJECT_ID"),
    ("aws_region", "us-west-2", "AWS_REGION"),
    ("aws_region", "us-east-1", "AWS_REGION"),
    ("vertex_location", "us-central1", "VERTEX_LOCATION"),
    ("cloud_tasks_location", "us-central1", "europe-west1"),
    ("test_auth_secret", "private-test-secret", "TEST_AUTH_SECRET"),
    ("worker_dev_auth_secret", "private-worker-secret", "WORKER_DEV_AUTH_SECRET"),
    ("llm_provider", "mock", "LLM_PROVIDER"),
    ("llm_provider", "unknown", "LLM_PROVIDER"),
    ("worker_dispatch_mode", "local_http", "WORKER_DISPATCH_MODE"),
    ("worker_dispatch_mode", "none", "WORKER_DISPATCH_MODE"),
    ("cloud_tasks_queue", "", "CLOUD_TASKS_QUEUE"),
    ("worker_service_url", "http://worker.example.invalid", "WORKER_SERVICE_URL"),
    ("worker_service_url", "https://worker.example.invalid/tasks", "WORKER_SERVICE_URL"),
    ("worker_oidc_audience", "https://worker.example.invalid?token=secret", "WORKER_OIDC_AUDIENCE"),
    ("worker_tasks_service_account", "person@example.invalid", "WORKER_TASKS_SERVICE_ACCOUNT"),
    ("primary_model", "bedrock/test-primary", "PRIMARY_MODEL"),
    ("bulk_model", "", "BULK_MODEL"),
    ("fallback_model", "openai/test-fallback", "FALLBACK_MODEL"),
    ("bulk_model", "bedrock/", "BULK_MODEL"),
    ("model_budget_rates", {}, "MODEL_BUDGET_RATES"),
    ("alvary_handoff_enabled", True, "flags off"),
    ("autonomous_release_enabled", True, "flags off"),
    ("web_grounding_enabled", True, "WEB_GROUNDING_ENABLED"),
])
def test_development_or_incomplete_configuration_cannot_start(field, value, expected):
    settings = deployment_settings(**{field: value})
    assert any(expected in issue for issue in deployment_errors(settings, "api"))


def test_bulk_and_fallback_may_run_on_vertex_at_its_location():
    # Owner decision 2026-11-26: AWS could not count Claude 5.5 tokens in
    # eu-north-1, so bulk and fallback moved to Gemini on Vertex.
    def rates(bulk_location):
        return {model: {
            "location": location, "input_usd_nanos_per_token": 1,
            "output_usd_nanos_per_token": 2, "source": "synthetic test rate; not billing evidence",
            "valid_until": datetime.now(UTC) + timedelta(days=1),
        } for model, location in (("vertex_ai/test-primary", "global"),
                                  ("vertex_ai/test-bulk", bulk_location))}
    on_vertex = deployment_settings(bulk_model="vertex_ai/test-bulk",
                                    fallback_model="vertex_ai/test-primary",
                                    model_budget_rates=rates("global"))
    assert deployment_errors(on_vertex, "worker") == []
    wrong_place = deployment_settings(bulk_model="vertex_ai/test-bulk",
                                      fallback_model="vertex_ai/test-primary",
                                      model_budget_rates=rates("eu-north-1"))
    assert any("BULK_MODEL" in issue for issue in deployment_errors(wrong_place, "worker"))


def test_live_legal_research_may_run_when_its_key_is_set():
    on = deployment_settings(live_legal_corpus_enabled=True,
                             open_alvary_api_key=SecretStr("oa-key"))
    assert deployment_errors(on, "api") == []
    assert deployment_errors(on, "worker") == []
    keyless = deployment_settings(live_legal_corpus_enabled=True,
                                  open_alvary_api_key=SecretStr("  "))
    assert any("OPEN_ALVARY_API_KEY" in issue for issue in deployment_errors(keyless, "api"))


def test_vertex_model_calls_may_use_global_by_owner_decision_d39():
    settings = deployment_settings(vertex_location="global")
    assert deployment_errors(settings, "api") == []
    # D39 & Requirement 5.2: europe-west1 is refused for Vertex model calls.
    regional = deployment_settings(vertex_location="europe-west1")
    assert any("VERTEX_LOCATION" in issue for issue in deployment_errors(regional, "api"))
    # The rate must match the global location the calls really use.
    rates = deployment_settings().model_budget_rates
    rates["vertex_ai/test-primary"] = rates["vertex_ai/test-primary"].model_copy(
        update={"location": "europe-west1"})
    mismatched = deployment_settings(vertex_location="global", model_budget_rates=rates)
    assert any("PRIMARY_MODEL" in issue for issue in deployment_errors(mismatched, "api"))


@pytest.mark.parametrize("arn", [
    "arn:aws:iam::123456789012:role/recourse-bedrock",
    "",
])
def test_bedrock_role_is_optional_but_must_be_a_role_arn(arn):
    assert deployment_errors(deployment_settings(aws_role_arn=arn), "worker") == []


@pytest.mark.parametrize("arn", ["role/recourse", "arn:aws:iam::12:user/x", "arn:aws:s3:::b"])
def test_malformed_bedrock_role_is_refused(arn):
    issues = deployment_errors(deployment_settings(aws_role_arn=arn), "worker")
    assert any("AWS_ROLE_ARN" in issue for issue in issues)


def test_default_local_database_is_not_a_deployment_target():
    settings = deployment_settings(
        database_connection_mode="url", cloud_sql_instance="", cloud_sql_database="",
        cloud_sql_iam_user="",
    )
    assert any("DATABASE_CONNECTION_MODE" in issue for issue in deployment_errors(settings, "api"))


@pytest.mark.parametrize("origin", [
    "", "*", "https://*.example.invalid", "http://app.example.invalid",
    "https://app.example.invalid/", "https://app.example.invalid/path",
    "https://user:password@app.example.invalid", "https://app.example.invalid#token",
    "https://app.example.invalid:invalid", "https://app.example.invalid,",
    "https://app.example.invalid\\other", "https://app.example.invalid:8443",
])
def test_clerk_requires_exact_https_origins(origin):
    settings = deployment_settings(clerk_authorized_parties=origin)
    assert any("CLERK_AUTHORIZED_PARTIES" in issue for issue in deployment_errors(settings, "api"))


def test_model_rates_must_match_region_and_stay_current():
    settings = deployment_settings()
    rate = settings.model_budget_rates[settings.primary_model]
    rate.valid_until = datetime.now(UTC) - timedelta(seconds=1)
    assert any("PRIMARY_MODEL" in issue for issue in deployment_errors(settings, "api"))
    rate.valid_until = datetime.now(UTC) + timedelta(days=1)
    rate.location = "europe-west1"
    assert any("PRIMARY_MODEL" in issue for issue in deployment_errors(settings, "api"))


@pytest.mark.parametrize("changes,expected", [
    ({"worker_invoker_service_accounts": ""}, "WORKER_INVOKER_SERVICE_ACCOUNTS"),
    ({"worker_invoker_service_accounts": "someone@example.invalid"}, "service accounts"),
    ({"worker_invoker_service_accounts": "other@test-project.iam.gserviceaccount.com"},
     "allowlist"),
    ({"worker_trust_cloud_run_iam": False}, "WORKER_TRUST_CLOUD_RUN_IAM"),
])
def test_private_worker_configuration_is_required(changes, expected):
    assert any(expected in issue for issue in deployment_errors(
        deployment_settings(**changes), "worker",
    ))


async def test_production_apps_hide_docs_and_refuse_unconfigured_startup():
    from app.main import create_app
    from app.workers.service import create_worker_app

    for path, factory in (("app.main.get_settings", create_app),
                          ("app.workers.service.get_settings", create_worker_app)):
        with patch(path, return_value=deployment_settings()):
            app = factory()
            async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as c:
                for route in ("/docs", "/redoc", "/openapi.json"):
                    response = await c.get(route)
                    assert response.status_code == 404
                    assert response.headers["cache-control"] == "no-store, private"
        with patch(path, return_value=deployment_settings(worker_dispatch_mode="none")):
            with pytest.raises(RuntimeError, match="WORKER_DISPATCH_MODE"):
                factory()


def test_validation_does_not_disclose_secret_values():
    secret = "do-not-print-this-secret"  # noqa: S105
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, cloud_sql_instance="invalid", test_auth_secret=secret)
    assert secret not in str(error.value)
    result = subprocess.run(  # noqa: S603 -- fixed test command
        [sys.executable, "-m", "app.core.deployment", "--component", "api"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["live_access"] == "not_verified" and report["release_approved"] is False
    assert "input_value" not in result.stdout


def _service_env(name):
    from pathlib import Path

    import yaml

    path = Path(__file__).resolve().parents[2] / "infra" / "cloud-run" / name
    container = yaml.safe_load(path.read_text())["spec"]["template"]["spec"]["containers"][0]
    return {item["name"]: item.get("value") for item in container["env"]}


def test_deployed_services_share_rates_that_match_their_model_locations():
    """The service files are the deployment's rate configuration. A rate whose
    location differs from the route's, or rates that differ between the API and
    the worker, would refuse model calls or account them inconsistently."""
    api, worker = _service_env("api-service.yaml"), _service_env("worker-service.yaml")
    rates = json.loads(api["MODEL_BUDGET_RATES"])
    assert rates == json.loads(worker["MODEL_BUDGET_RATES"])
    for env in (api, worker):
        for role in ("PRIMARY_MODEL", "BULK_MODEL", "FALLBACK_MODEL"):
            model = env[role]
            assert model == api[role]
            location = (env["VERTEX_LOCATION"] if model.startswith("vertex_ai/")
                        else env["AWS_REGION"])
            assert rates[model]["location"] == location, role
            assert rates[model]["input_usd_nanos_per_token"] > 0
            assert rates[model]["output_usd_nanos_per_token"] > 0
            datetime.fromisoformat(rates[model]["valid_until"].replace("Z", "+00:00"))
    # Settings accept the value exactly as deployed.
    assert set(Settings(model_budget_rates=rates).model_budget_rates) == set(rates)
@pytest.mark.parametrize("variable", ["K_SERVICE", "K_REVISION"])
def test_cloud_run_refuses_to_start_as_development(monkeypatch, variable):
    from app.main import create_app
    from app.workers.service import create_worker_app
    monkeypatch.setenv(variable, "recourse-api")
    for path, factory in (("app.main.get_settings", create_app),
                          ("app.workers.service.get_settings", create_worker_app)):
        with patch(path, return_value=deployment_settings(environment="development")):
            with pytest.raises(RuntimeError, match="ENVIRONMENT"):
                factory()


def test_local_development_still_builds_without_cloud_run_variables(monkeypatch):
    from app.main import create_app
    from app.workers.service import create_worker_app
    monkeypatch.delenv("K_SERVICE", raising=False)
    monkeypatch.delenv("K_REVISION", raising=False)
    for path, factory in (("app.main.get_settings", create_app),
                          ("app.workers.service.get_settings", create_worker_app)):
        with patch(path, return_value=deployment_settings(environment="development")):
            assert factory() is not None


def test_runtime_image_defaults_to_production_and_service_files_set_environment():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    runtime = (root / "backend/Dockerfile").read_text().split("AS runtime", 1)[1]
    assert "ENVIRONMENT=production" in runtime
    for name in ("api-service.yaml", "worker-service.yaml"):
        text = (root / "infra/cloud-run" / name).read_text()
        assert re.search(r"name: ENVIRONMENT, value: (staging|production)\b", text)


async def test_api_docs_are_served_only_in_development(monkeypatch):
    from app.main import create_app
    monkeypatch.delenv("K_SERVICE", raising=False)
    monkeypatch.delenv("K_REVISION", raising=False)
    for environment, expected in (("development", 200), ("staging", 404), ("production", 404)):
        configured = deployment_settings(environment=environment)
        with patch("app.main.get_settings", return_value=configured):
            app = create_app()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as c:
            for route in ("/docs", "/redoc", "/openapi.json"):
                assert (await c.get(route)).status_code == expected, (environment, route)
