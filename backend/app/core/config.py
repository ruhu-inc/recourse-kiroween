"""Application configuration.

All settings load from environment variables. Secrets stay server-side and are
never committed. Model strings and region are config-driven per the stack steering.
"""
from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # No "demo" environment (D33/D34): there is one real application.
    environment: Literal["development", "staging", "production"] = "development"
    log_level: str = "INFO"

    database_url: str = Field(
        default="postgresql://recourse:recourse@localhost:5433/recourse",
        description="psycopg3 connection string",
    )

    # GCP project and region (D24/D30: europe-west1 for every GCP resource).
    gcp_project_id: str = ""
    gcp_region: str = "europe-west1"

    # LLM provider: "litellm" (default, model-agnostic) or "mock" (dev/test only)
    llm_provider: str = "litellm"
    primary_model: str = "vertex_ai/gemini-3.8-flash"
    bulk_model: str = "bedrock/anthropic.claude-haiku-5-5"
    fallback_model: str = "bedrock/anthropic.claude-sonnet-5-5"
    # Provider routing passed to LiteLLM. Vertex AI calls go to europe-west1
    # (D24); Bedrock defaults to us-east-1 (D24). An empty vertex_project falls
    # back to gcp_project_id. Configured names do not prove model availability
    # in the region or account access: that is checked under task 10.11.
    vertex_project: str = ""
    vertex_location: str = "europe-west1"
    aws_region: str = "us-east-1"

    # --- Durable worker wakes (D20/D30, decision D35) ---
    # The processing_jobs table is the source of truth; Cloud Tasks only wakes
    # the private worker service for a specific job id.
    # "none": no dispatcher; jobs stay queued and capability reports say so.
    # "cloud_tasks": authenticated Cloud Tasks HTTP tasks (deployed environments).
    # "local_http": POST to a locally running worker (development only; refused
    #   in production).
    worker_dispatch_mode: Literal["none", "cloud_tasks", "local_http"] = "none"
    cloud_tasks_project: str = ""  # empty -> gcp_project_id
    cloud_tasks_location: str = "europe-west1"
    cloud_tasks_queue: str = ""
    # Base URL of the private worker Cloud Run service (no trailing path).
    worker_service_url: str = ""
    # OIDC audience for worker tokens; empty -> worker_service_url.
    worker_oidc_audience: str = ""
    # Service account Cloud Tasks uses to mint the OIDC token for each task.
    worker_tasks_service_account: str = ""
    # Comma-separated service-account emails allowed to invoke the worker
    # (the Cloud Tasks and Cloud Scheduler identities). Empty -> every worker
    # request is refused.
    worker_invoker_service_accounts: str = ""
    # Set true ONLY when the worker runs as a private Cloud Run service with the
    # invoker IAM check enabled and run.invoker granted solely to the allowlisted
    # service accounts. Cloud Run verifies the Google signature at its front end
    # and forwards the token with the signature redacted; with this flag the
    # worker then checks audience, issuer, expiry and the email allowlist on the
    # forwarded claims. Intact signatures are always verified with google-auth.
    worker_trust_cloud_run_iam: bool = False
    # Development and automated tests ONLY: HS256 secret for worker invocation
    # tokens (used by the local_http dispatcher and tests). Refused in production.
    worker_dev_auth_secret: str = ""
    # P0 operating limits (stack steering; validated under task 3.7). The lease
    # outlasts the application step budget so a live step cannot be taken over.
    worker_step_budget_seconds: int = 240
    worker_lease_seconds: int = 300
    worker_request_timeout_seconds: int = 300
    cloud_tasks_dispatch_deadline_seconds: int = 360
    # Bounded reconcile sweep (Cloud Scheduler). A confirmed wake older than
    # this with the job still unclaimed is re-dispatched under a new wake name.
    worker_reconcile_batch_limit: int = 50
    worker_redispatch_after_seconds: int = 900
    # Time limit for the post-commit dispatch call made inside an API request.
    worker_dispatch_timeout_seconds: float = 10.0

    # Platform operators (who verify professionals, suspend agents) — an
    # explicit allowlist of auth subjects. Operator authority is never
    # self-grantable; it is configured server-side only.
    operator_subjects: str = ""  # comma-separated auth subjects
    # Clerk session-token verification (required for any deployed environment).
    clerk_jwks_url: str = ""
    clerk_issuer: str = ""
    # Comma-separated allowed `azp` origins, e.g. https://app.example.com
    clerk_authorized_parties: str = ""
    # Automated tests ONLY: HS256 secret for signed test tokens. Refused in
    # production; leave empty everywhere else so missing Clerk fails closed.
    test_auth_secret: str = ""

    alvary_handoff_enabled: bool = False
    live_legal_corpus_enabled: bool = False
    autonomous_release_enabled: bool = False

    @model_validator(mode="after")
    def _check_worker_limits(self) -> "Settings":
        step = self.worker_step_budget_seconds
        request = self.worker_request_timeout_seconds
        lease = self.worker_lease_seconds
        deadline = self.cloud_tasks_dispatch_deadline_seconds
        # The step finishes (and commits) inside the request; the lease outlives
        # the request so no second worker takes over a live request; Cloud Tasks
        # waits longer than the request; Google caps HTTP-task deadlines at 30 min.
        if not (0 < step < request <= lease and request < deadline <= 1800):
            raise ValueError(
                "worker limits must satisfy 0 < step budget < request timeout <= lease "
                "and request timeout < Cloud Tasks dispatch deadline <= 1800 seconds"
            )
        return self

    # Derived values (no hardcoding in business logic).
    @property
    def effective_cloud_tasks_project(self) -> str:
        return self.cloud_tasks_project or self.gcp_project_id

    @property
    def effective_vertex_project(self) -> str:
        return self.vertex_project or self.gcp_project_id

    @property
    def effective_worker_audience(self) -> str:
        return self.worker_oidc_audience or self.worker_service_url

    @property
    def worker_invokers(self) -> frozenset[str]:
        return frozenset(
            s.strip().lower() for s in self.worker_invoker_service_accounts.split(",") if s.strip()
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
