"""Document ingestion settings (kept apart from core/config.py)."""
from __future__ import annotations

import os
from functools import lru_cache
from typing import Any, Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

MIB = 1024 * 1024
ALLOWED_TYPES: dict[str, str] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "png": "image/png",
    "jpeg": "image/jpeg",
}


class DocumentSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DOCUMENTS_", env_file=(".env", ".env.local"), env_file_encoding="utf-8",
        extra="ignore", hide_input_in_errors=True,
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        if "_env_file" not in kwargs:
            if (
                os.environ.get("ENVIRONMENT", "").strip().lower() == "production"
                or os.environ.get("RECOURSE_DISABLE_ENV_FILE") == "1"
            ):
                kwargs["_env_file"] = None
        super().__init__(*args, **kwargs)

    max_file_bytes: int = Field(default=20 * MIB, ge=1, le=100 * MIB)
    max_pages_per_file: int = Field(default=100, ge=1, le=1000)
    max_pages_per_review: int = Field(default=200, ge=1, le=5000)
    # none: blocked. local: development only. gcs: private bucket in europe-west1 (D38).
    storage_backend: Literal["none", "local", "gcs"] = "none"
    local_storage_dir: str = ""
    gcs_bucket: str = ""
    # none: every upload stays quarantined. clamd: ClamAV sidecar over TCP (D38).
    scanner_backend: Literal["none", "clamd"] = "none"
    clamd_host: str = "127.0.0.1"
    clamd_port: int = Field(default=3310, ge=1, le=65535)
    clamd_timeout_seconds: float = Field(default=60.0, gt=0, le=600)
    # Archive expansion limits for DOCX containers.
    zip_max_entries: int = Field(default=1000, ge=1, le=100000)
    zip_max_entry_bytes: int = Field(default=50 * MIB, ge=1)
    zip_max_total_bytes: int = Field(default=200 * MIB, ge=1)
    zip_max_ratio: int = Field(default=100, ge=1)

    def limits(self) -> dict[str, object]:
        return {
            "max_file_bytes": self.max_file_bytes,
            "max_pages_per_file": self.max_pages_per_file,
            "max_pages_per_review": self.max_pages_per_review,
            "allowed_types": dict(ALLOWED_TYPES),
        }


@lru_cache
def get_document_settings() -> DocumentSettings:
    return DocumentSettings()
