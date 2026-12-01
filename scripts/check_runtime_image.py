#!/usr/bin/env python3
"""Check the local runtime image without cloud credentials or provider calls.

This verifies packaging, prerelease configuration checks and local HTTP
boundaries. It does not verify deployed Cloud Run IAM, Clerk, Cloud SQL or
model access. Containers are removed even when a check fails.
"""
import argparse
from datetime import UTC, datetime, timedelta
import json
import subprocess
import time
import urllib.error
import urllib.request
import uuid


def docker(*args: str, timeout: int = 120) -> str:
    return subprocess.check_output(["docker", *args], text=True, timeout=timeout).strip()


def fixture_environment() -> list[str]:
    """Synthetic configuration for action-free image checks, never deployment."""
    models = {
        "vertex_ai/test-primary": "global",
        "bedrock/test-bulk": "eu-north-1", "bedrock/test-fallback": "eu-north-1",
    }
    rates = {model: {
        "location": region, "input_usd_nanos_per_token": 1, "output_usd_nanos_per_token": 2,
        "source": "synthetic image check; not billing evidence",
        "valid_until": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
    } for model, region in models.items()}
    env = {
        "ENVIRONMENT": "production", "GCP_PROJECT_ID": "test-project", "LLM_PROVIDER": "litellm",
        "DATABASE_CONNECTION_MODE": "cloud_sql_iam",
        "CLOUD_SQL_INSTANCE": "test-project:europe-west1:test-instance",
        "CLOUD_SQL_DATABASE": "test_database", "CLOUD_SQL_IAM_USER": "runtime@test-project.iam",
        "PRIMARY_MODEL": "vertex_ai/test-primary", "BULK_MODEL": "bedrock/test-bulk",
        "FALLBACK_MODEL": "bedrock/test-fallback", "MODEL_BUDGET_RATES": json.dumps(rates),
        "CLERK_ISSUER": "https://identity.example.invalid",
        "CLERK_JWKS_URL": "https://identity.example.invalid/.well-known/jwks.json",
        "CLERK_AUTHORIZED_PARTIES": "https://app.example.invalid", "OPERATOR_SUBJECTS": "test-ops",
        "WORKER_DISPATCH_MODE": "cloud_tasks", "CLOUD_TASKS_QUEUE": "test-jobs",
        "WORKER_SERVICE_URL": "https://worker.example.invalid",
        "WORKER_TASKS_SERVICE_ACCOUNT": "tasks@test-project.iam.gserviceaccount.com",
        "WORKER_INVOKER_SERVICE_ACCOUNTS": "tasks@test-project.iam.gserviceaccount.com",
        "WORKER_TRUST_CLOUD_RUN_IAM": "true",
    }
    return [arg for key, value in env.items() for arg in ("--env", f"{key}={value}")]


def request(base: str, path: str, data: bytes | None = None) -> tuple[int, str]:
    req = urllib.request.Request(base + path, data=data,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=2) as response:
            return response.status, response.headers.get("Cache-Control", "")
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("Cache-Control", "")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default="recourse-backend:local-review")
    args = parser.parse_args()
    image = args.image
    inspection = """import importlib.resources, importlib.util, os
from pathlib import Path
assert os.getuid() == 10001
assert not Path('/app/.env').exists()
assert not Path('/app/tests').exists()
assert importlib.util.find_spec('pytest') is None
assert importlib.resources.files('app').joinpath('db/migrations/env.py').is_file()
print('PASS: non-root runtime; migrations present; no test tooling or .env')
from app.llm.privacy import private_sdk
from app.llm.base import ModelPrivacyUnavailable
sdk = private_sdk()
assert sdk.turn_off_message_logging and sdk.suppress_debug_info
assert sdk.redact_messages_in_exceptions and sdk.cache is None
sdk.callbacks = [object()]
try:
    private_sdk()
except ModelPrivacyUnavailable:
    print('PASS: private SDK restrictions and unsafe callback refusal; no model call')
else:
    raise AssertionError('unsafe SDK callbacks were accepted')
"""
    print(docker("run", "--rm", "--platform", "linux/amd64", "--entrypoint", "python",
                 "--env", "LITELLM_LOCAL_MODEL_COST_MAP=True",
                 image, "-c", inspection), flush=True)
    print("Migration head:", docker("run", "--rm", "--platform", "linux/amd64",
                                    "--entrypoint", "alembic", image, "heads"), flush=True)
    configured = json.loads(docker("image", "inspect", image))[0]["Config"]["Env"]
    assert "ENVIRONMENT=production" in configured, "image must default to ENVIRONMENT=production"
    print("PASS: image defaults to ENVIRONMENT=production", flush=True)
    fixture = fixture_environment()
    for component in ("api", "worker"):
        report = json.loads(docker(
            "run", "--rm", "--platform", "linux/amd64", *fixture, "--entrypoint", "python",
            image, "-m", "app.core.deployment", "--component", component,
        ))
        assert report["state"] == "configuration_accepted", report
        assert report["live_access"] == "not_verified" and report["release_approved"] is False
        name = "recourse-image-check-" + uuid.uuid4().hex[:12]
        try:
            docker("run", "--detach", "--platform", "linux/amd64", "--name", name,
                   "--publish", "127.0.0.1::8080", *fixture,
                   "--env", "RECOURSE_COMPONENT=" + component, image)
            metadata = json.loads(docker("inspect", name))[0]
            port = metadata["NetworkSettings"]["Ports"]["8080/tcp"][0]["HostPort"]
            base = "http://127.0.0.1:" + port
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                try:
                    status, cache = request(base, "/healthz")
                    break
                except (urllib.error.URLError, TimeoutError, ConnectionError):
                    state = json.loads(docker("inspect", name))[0]["State"]
                    if not state["Running"]:
                        raise RuntimeError(component + " failed to start")
                    time.sleep(0.25)
            else:
                raise RuntimeError(component + " did not start within 60 seconds")
            # The worker answers /healthz too; see
            # test_p03_worker_healthz_reconcile_sweeps_and_oneshot_outbox_drain.
            assert status == 200, status
            assert cache == "no-store, private", cache
            route = "/v1/my-agent" if component == "api" else "/tasks/process-job"
            body = None if component == "api" else b'{"job_id":"synthetic-image-check"}'
            assert request(base, route, body) == (401, "no-store, private")
            for route in ("/docs", "/redoc", "/openapi.json"):
                assert request(base, route) == (404, "no-store, private")
            private_probe = "private-image-probe-not-for-operational-logs"
            assert request(base, "/" + private_probe + "?fact=" + private_probe)[0] == 404
            output = subprocess.run(["docker", "logs", name], text=True, capture_output=True,
                                    check=True, timeout=10)
            logs = output.stdout + output.stderr
            assert private_probe not in logs
            events = [json.loads(line) for line in logs.splitlines() if line.startswith('{')]
            requests = [event for event in events if event.get("event") == "http_request"]
            assert any(event["route"] == "unmatched" and event["status"] == 404
                       for event in requests)
            assert any(event["status"] == 401 for event in requests)
            assert all(event["component"] == component and len(event["correlation_id"]) == 32
                       for event in requests)
            print(f"PASS: {component} startup, auth rejection, no-store, disabled docs "
                  "and bounded request events", flush=True)
        finally:
            subprocess.run(["docker", "rm", "--force", name], check=False, capture_output=True)
    refused = subprocess.run([
        "docker", "run", "--rm", "--platform", "linux/amd64", *fixture,
        "--env", "WORKER_DISPATCH_MODE=none", image,
    ], text=True, capture_output=True, timeout=30)
    assert refused.returncode != 0 and "Deployment configuration refused" in refused.stderr
    print("PASS: unconfigured production service refuses startup", flush=True)
    # A revision started without ENVIRONMENT must not behave as development.
    bare = subprocess.run([
        "docker", "run", "--rm", "--platform", "linux/amd64", "--entrypoint", "python",
        image, "-m", "app.core.deployment", "--component", "api",
    ], text=True, capture_output=True, timeout=30)
    assert bare.returncode != 0 and '"state":"blocked"' in bare.stdout.replace(" ", "")
    print("PASS: image without service configuration is blocked, not development", flush=True)


if __name__ == "__main__":
    main()
