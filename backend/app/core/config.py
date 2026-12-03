"""Application configuration.

All settings load from environment variables. Secrets stay server-side and are
never committed. Model strings and region are config-driven per the stack steering.
"""
import os
from functools import lru_cache
from typing import Any, Literal

from pydantic import AliasChoices, AwareDatetime, BaseModel, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ModelBudgetRate(BaseModel):
    location: str = Field(min_length=1, max_length=64)
    input_usd_nanos_per_token: int = Field(ge=0, le=1000000000, strict=True)
    output_usd_nanos_per_token: int = Field(ge=0, le=1000000000, strict=True)
    source: str = Field(min_length=1, max_length=2048)
    valid_until: AwareDatetime


class Settings(BaseSettings):
    connection_requests_per_day: int = Field(default=20, ge=1, le=1000)
    # Public `/@handle` pages (professional-presence Requirement 36). The app's
    # public origin for canonical and share links, such as
    # https://recourse.example; empty uses the forwarded host. Pages are
    # `noindex` until Open question 16 decides otherwise.
    public_app_url: str = ""
    public_profiles_indexable: bool = False
    message_platform_daily_max_messages: int = Field(default=10000, ge=0, le=1000000)
    message_user_daily_max_messages: int = Field(default=200, ge=0, le=1000000)
    message_organisation_daily_max_messages: int = Field(default=1000, ge=0, le=1000000)
    model_config = SettingsConfigDict(
        env_file=(".env", ".env.local"), env_file_encoding="utf-8", extra="ignore",
        populate_by_name=True, hide_input_in_errors=True,
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        if "_env_file" not in kwargs:
            env = kwargs.get("environment") or os.environ.get("ENVIRONMENT", "")
            if (
                str(env).strip().lower() == "production"
                or os.environ.get("RECOURSE_DISABLE_ENV_FILE") == "1"
            ):
                kwargs["_env_file"] = None
        super().__init__(*args, **kwargs)

    # No "demo" environment (D33/D34): there is one real application.
    environment: Literal["development", "staging", "production"] = "development"
    log_level: str = "INFO"

    database_url: str = Field(
        default="postgresql://recourse:recourse@localhost:5433/recourse",
        description="psycopg3 connection string",
    )
    database_connection_mode: Literal["url", "cloud_sql_iam"] = "url"
    cloud_sql_instance: str = ""  # project:europe-west1:instance
    cloud_sql_database: str = ""
    cloud_sql_iam_user: str = ""  # PostgreSQL IAM username, not a password
    cloud_sql_ip_type: Literal["private", "public"] = "private"
    database_connect_timeout_seconds: int = Field(default=30, ge=1, le=120)
    database_pool_size: int = Field(default=5, ge=1, le=50)
    database_max_overflow: int = Field(default=5, ge=0, le=50)
    database_pool_timeout_seconds: int = Field(default=30, ge=1, le=120)

    # GCP project and region (D24/D30: europe-west1 for every GCP resource).
    gcp_project_id: str = ""
    gcp_region: str = "europe-west1"

    # LLM provider: "litellm" (default, model-agnostic) or "mock" (dev/test only)
    llm_provider: str = "litellm"
    primary_model: str = "vertex_ai/gemini-3.8-flash"
    bulk_model: str = "bedrock/eu.anthropic.claude-haiku-5-5"
    fallback_model: str = "bedrock/eu.anthropic.claude-sonnet-5-5"
    # Provider routing passed to LiteLLM. Vertex AI calls go to europe-west1
    # (D24); Bedrock defaults to eu-north-1 (D37). An empty vertex_project falls
    # back to gcp_project_id. Configured names do not prove model availability
    # in the region or account access: that is checked under task 10.11.
    vertex_project: str = ""
    vertex_location: str = "global"
    aws_region: str = "eu-north-1"
    # D39: Cloud Run reaches Bedrock by exchanging its Google ID token for this AWS
    # role (AssumeRoleWithWebIdentity). Empty -> the ambient AWS credential chain
    # (local profile). No AWS key is ever stored for a deployed service.
    aws_role_arn: str = ""
    aws_web_identity_audience: str = "recourse-aws-bedrock"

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
    # Firebase Auth ID-token verification (required for any deployed environment).
    # Tokens are RS256 JWTs issued by https://securetoken.google.com/<project_id>
    # with aud=<project_id>, verified against Google's public JWKS.
    firebase_project_id: str = ""
    firebase_jwks_url: str = (
        "https://www.googleapis.com/service_accounts/v1/jwk/"
        "securetoken@system.gserviceaccount.com"
    )
    firebase_issuer: str = ""  # empty -> https://securetoken.google.com/<firebase_project_id>
    # Firm invitation emails, sent over SMTP so any provider works (Resend,
    # Postmark, SES, Google Workspace). Empty host: no email is sent and the
    # inviter copies the invitation link instead. Links use public_app_url.
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    # "Recourse <team@example.com>"; required when smtp_host is set.
    smtp_from: str = ""
    smtp_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    firm_invitation_days: int = Field(default=14, ge=1, le=60)
    # Automated tests ONLY: HS256 secret for signed test tokens. Refused in
    # production; leave empty everywhere else so missing Firebase Auth fails closed.
    test_auth_secret: str = ""
    # Guest chat (.kiro/drafts/guest-chat.md): visitors chat with their personal
    # agent for a few free replies before signing in. Off unless explicitly
    # enabled, and guest tokens are never accepted while the secret is empty.
    # The secret signs guest tokens (HS256, kid "guest") and keys the hash of
    # the client network address; the raw address is never stored.
    # Languages the personal agent may converse in, comma-separated
    # (.kiro/drafts/multilingual, Requirement 9). A language is added only
    # after its evaluation passes. English is always chat-ready.
    chat_ready_languages: str = "en"
    guest_chat_enabled: bool = False
    guest_token_secret: SecretStr = SecretStr("")
    guest_free_replies: int = Field(default=3, ge=0, le=100)
    # How long a guest token lasts, and how long unclaimed guest data is kept.
    guest_retention_hours: int = Field(default=24, ge=1, le=720)
    guest_sessions_per_ip_per_day: int = Field(default=5, ge=0, le=100000)
    guest_sessions_per_day: int = Field(default=2000, ge=0, le=10000000)
    # X-Forwarded-For entries added by trusted proxies, counted from the right
    # (app/core/client_address.py). 0 keeps the first entry, which can be forged.
    trusted_proxy_hops: int = Field(default=0, ge=0, le=5)
    # Briefly log X-Forwarded-For, cut to networks, to measure trusted_proxy_hops.
    log_forwarded_shape: bool = False

    live_legal_corpus_enabled: bool = False
    autonomous_release_enabled: bool = False
    # Billing live payment provider seam (billing Groups 10.1 & 11.1-11.2).
    # Strictly False by default so no real client can be charged without an
    # explicit owner decision, webhook secret, and verified live check.
    billing_live_provider_enabled: bool = False
    billing_provider_webhook_secret: str = ""
    # Multi-jurisdiction public-API legal adapters (EUR-Lex, eCFR, CourtListener,
    # legislation.gov.uk) and Vertex/Gemini Google Search Grounding.
    # Both default False (fail-closed) unless explicitly enabled via config.
    eu_us_legal_adapters_enabled: bool = False
    web_grounding_enabled: bool = False
    web_grounding_model: str = ""
    web_grounding_timeout_seconds: float = Field(default=25.0, gt=0, le=60)
    legal_adapter_timeout_seconds: float = Field(default=6.0, gt=0, le=60)
    gemini_api_key: SecretStr = Field(
        default=SecretStr(""),
        validation_alias=AliasChoices("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    )
    courtlistener_api_token: SecretStr = Field(default=SecretStr(""))
    # Open Alvary REST adapter. The key is server-side only (Authorization
    # header) and never logged; an empty key means the adapter is not configured.
    open_alvary_base_url: str = "https://api.open.alvary.ai/api/v1"
    open_alvary_api_key: SecretStr = Field(
        default=SecretStr(""),
        validation_alias=AliasChoices("OPEN_ALVARY_API_KEY", "OPEN_ALVARY_KEY"),
    )
    open_alvary_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    open_alvary_max_attempts: int = Field(default=3, ge=1, le=3)
    open_alvary_requests_per_minute: int = Field(default=60, ge=1, le=100000)
    # Research plan budgets (docs/10 s4, docs/11): every plan is bounded and stops
    # with an explicit completion reason; none of these loops or sleeps.
    research_max_issues: int = Field(default=6, ge=1, le=20)
    research_max_queries: int = Field(default=12, ge=1, le=200)
    research_max_reformulations: int = Field(default=2, ge=0, le=10)
    research_max_expansions: int = Field(default=6, ge=0, le=100)
    research_max_retrieved_bytes: int = Field(default=1000000, ge=4096, le=100000000)
    research_retrieve_max_units: int = Field(default=10, ge=1, le=25)
    research_retrieve_max_bytes: int = Field(default=49152, ge=4096, le=262144)
    research_deadline_seconds: int = Field(default=86400, ge=60, le=2592000)
    research_default_wait_seconds: int = Field(default=900, ge=60, le=86400)
    research_changes_max_pages: int = Field(default=5, ge=1, le=100)
    # Whole-document reading (.kiro/drafts/research-quality Requirement 5). With it
    # off, research sees only the first 40 passages of a document, as before.
    research_whole_document_enabled: bool = True
    # Characters of document text the drafting call may receive.
    research_document_prompt_chars: int = Field(default=40000, ge=2000, le=400000)
    # Characters per read-window call when a document is larger than the prompt.
    research_document_window_chars: int = Field(default=24000, ge=2000, le=200000)
    research_max_document_windows: int = Field(default=12, ge=0, le=100)
    # Research quality checks (.kiro/drafts/research-quality Requirements 3, 4, 6).
    research_max_repair_rounds: int = Field(default=2, ge=0, le=3)
    research_max_support_calls: int = Field(default=4, ge=0, le=50)
    # Claim-support verification: off until measured on the frozen evaluation set (R8.2).
    research_claim_support_enabled: bool = False
    task_default_lifetime_seconds: int = Field(default=604800, ge=60)
    task_default_max_tokens: int = Field(default=200000, ge=0, le=1000000000)
    task_default_max_model_calls: int = Field(default=100, ge=0, le=1000000)
    task_default_max_cost_usd_nanos: int = Field(default=1000000000, ge=0, le=1000000000000)
    task_max_output_tokens: int = Field(default=1536, ge=1, le=32768)
    # A private chat reply can be a full answer with a list of next steps, so it
    # gets more room than other task calls. A reply that still reaches the cap
    # is kept as far as it got and marked as cut short.
    chat_reply_max_output_tokens: int = Field(default=4096, ge=1, le=32768)
    # Characters of the person's own documents a chat reply may read (all
    # documents together). Longer documents contribute their most relevant parts.
    chat_document_context_chars: int = Field(default=24000, ge=0, le=200000)
    builder_max_output_tokens: int = Field(default=4096, ge=1, le=32768)
    # A translation is as long as its text (up to 8000 characters, more tokens in
    # some scripts), so it needs a larger output cap than a chat reply.
    translation_max_output_tokens: int = Field(default=8192, ge=1, le=32768)
    # Exact model IDs -> approved per-token upper rates, source and expiry.
    # Empty does not mean free: task-bound model execution is unavailable.
    model_budget_rates: dict[str, ModelBudgetRate] = Field(default_factory=dict)
    # Shared platform resource guardrails, independent of client payment or a
    # firm's published policy. A task must fit all applicable allowances.
    model_platform_daily_max_tokens: int = Field(default=10000000, ge=0, le=1000000000000)
    model_platform_daily_max_calls: int = Field(default=10000, ge=0, le=1000000)
    model_user_daily_max_calls: int = Field(default=2000, ge=0, le=1000000)
    model_organisation_daily_max_calls: int = Field(default=5000, ge=0, le=1000000)
    model_platform_daily_max_cost_usd_nanos: int = Field(
        default=50000000000, ge=0, le=1000000000000,
    )
    model_user_daily_max_tokens: int = Field(default=2000000, ge=0, le=1000000000000)
    model_user_daily_max_cost_usd_nanos: int = Field(
        default=10000000000, ge=0, le=1000000000000,
    )
    model_organisation_daily_max_tokens: int = Field(default=5000000, ge=0, le=1000000000000)
    model_organisation_daily_max_cost_usd_nanos: int = Field(
        default=25000000000, ge=0, le=1000000000000,
    )

    @model_validator(mode="after")
    def _check_database_connection(self) -> "Settings":
        fields = (self.cloud_sql_instance, self.cloud_sql_database, self.cloud_sql_iam_user)
        if self.database_connection_mode == "url":
            if any(fields):
                raise ValueError(
                    "Cloud SQL settings require DATABASE_CONNECTION_MODE=cloud_sql_iam"
                )
            if not self.database_url.strip():
                raise ValueError("DATABASE_URL is required in url connection mode")
            return self
        if any(not value or value != value.strip() for value in fields):
            raise ValueError("Cloud SQL IAM mode requires instance, database and IAM username")
        parts = self.cloud_sql_instance.split(":")
        if len(parts) != 3 or any(not part or any(c.isspace() for c in part) for part in parts):
            raise ValueError("CLOUD_SQL_INSTANCE must be project:region:instance")
        if parts[1] != "europe-west1" or self.gcp_region != "europe-west1":
            raise ValueError("Cloud SQL must use europe-west1 under the selected stack")
        if self.gcp_project_id and parts[0] != self.gcp_project_id:
            raise ValueError("CLOUD_SQL_INSTANCE must belong to GCP_PROJECT_ID")
        if any(c.isspace() for c in self.cloud_sql_iam_user):
            raise ValueError("CLOUD_SQL_IAM_USER cannot contain whitespace")
        if self.cloud_sql_iam_user.endswith(".gserviceaccount.com"):
            raise ValueError("PostgreSQL IAM usernames omit the .gserviceaccount.com suffix")
        return self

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
    def effective_firebase_issuer(self) -> str:
        if self.firebase_issuer.strip():
            return self.firebase_issuer.strip()
        pid = self.firebase_project_id.strip()
        return f"https://securetoken.google.com/{pid}" if pid else ""

    @property
    def effective_vertex_project(self) -> str:
        return self.vertex_project or self.gcp_project_id

    @property
    def effective_web_grounding_model(self) -> str:
        if self.web_grounding_model.strip():
            return self.web_grounding_model.strip()
        model = self.primary_model.strip()
        if "/" in model:
            return model.split("/", 1)[1]
        return model or "gemini-2.5-flash"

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
