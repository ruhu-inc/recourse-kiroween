"""Application configuration.

All settings load from environment variables. Secrets stay server-side and are
never committed. Model strings and region are config-driven per the stack steering.
"""
from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Literal["development", "demo", "staging", "production"] = "development"
    log_level: str = "INFO"

    database_url: str = Field(
        default="postgresql://recourse:recourse@localhost:5433/recourse",
        description="psycopg3 connection string",
    )

    gcp_region: str = "europe-west1"

    # LLM provider: "litellm" (default, model-agnostic) or "mock" (dev/test only)
    llm_provider: str = "litellm"
    primary_model: str = "vertex_ai/gemini-3.8-flash"
    bulk_model: str = "bedrock/anthropic.claude-haiku-5-5"
    fallback_model: str = "bedrock/anthropic.claude-sonnet-5-5"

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


@lru_cache
def get_settings() -> Settings:
    return Settings()
