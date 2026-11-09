"""Provider protocols. No default implementation fabricates success: an unconfigured
provider is reported as blocked and the pipeline refuses to advance."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable

from app.documents.settings import DocumentSettings


class StorageBlocked(RuntimeError):
    """Object storage is not configured or not permitted in this environment."""


class StorageError(RuntimeError):
    """Object storage failed; the message never carries content or names."""


@runtime_checkable
class ObjectStorage(Protocol):
    async def put(self, ref: str, data: bytes) -> None: ...
    async def get(self, ref: str) -> bytes: ...
    async def delete(self, ref: str) -> None: ...


@dataclass(frozen=True)
class ScanResult:
    result_id: str  # provider-unique id; redelivery of the same id is a no-op
    verdict: str  # clean | infected | error


@runtime_checkable
class MalwareScanner(Protocol):
    async def scan(self, data: bytes) -> ScanResult: ...


@dataclass(frozen=True)
class OcrPage:
    text: str
    bbox: list[float] | None = None
    uncertain: bool = False


@dataclass(frozen=True)
class OcrResult:
    version: str
    language: str | None
    pages: list[OcrPage] = field(default_factory=list)


@runtime_checkable
class OcrProvider(Protocol):
    async def recognize(self, data: bytes, mime: str) -> OcrResult: ...


class LocalFilesystemStorage:
    """Development-only storage; refused in staging and production."""

    def __init__(self, root: str) -> None:
        self._root = Path(root)

    def _path(self, ref: str) -> Path:
        if not ref or ".." in ref or ref.startswith("/"):
            raise StorageError("invalid storage reference")
        return self._root / ref

    async def put(self, ref: str, data: bytes) -> None:
        path = self._path(ref)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        os.chmod(path, 0o600)

    async def get(self, ref: str) -> bytes:
        path = self._path(ref)
        if not path.exists():
            raise StorageError("object not found")
        return path.read_bytes()

    async def delete(self, ref: str) -> None:
        self._path(ref).unlink(missing_ok=True)


def storage_status(settings: DocumentSettings, environment: str) -> tuple[str, str | None]:
    """(state, reason). state is 'configured' or 'blocked'."""
    if settings.storage_backend == "none":
        return "blocked", "storage_not_configured"
    if settings.storage_backend == "gcs":
        if not settings.gcs_bucket:
            return "blocked", "gcs_bucket_not_configured"
        return "configured", None
    if environment != "development":
        return "blocked", "local_storage_refused_outside_development"
    if not settings.local_storage_dir:
        return "blocked", "storage_not_configured"
    return "configured", None


def build_storage(settings: DocumentSettings, environment: str) -> ObjectStorage | None:
    state, _ = storage_status(settings, environment)
    if state != "configured":
        return None
    if settings.storage_backend == "gcs":
        from app.documents.providers import GcsStorage

        return GcsStorage(settings.gcs_bucket)
    return LocalFilesystemStorage(settings.local_storage_dir)


def build_scanner(settings: DocumentSettings | None = None) -> MalwareScanner | None:
    """None when no scanner is configured: versions then stay quarantined."""
    from app.documents.settings import get_document_settings

    s = settings or get_document_settings()
    if s.scanner_backend != "clamd":
        return None
    from app.documents.providers import ClamdScanner

    return ClamdScanner(s.clamd_host, s.clamd_port, timeout=s.clamd_timeout_seconds)


def build_ocr() -> OcrProvider | None:
    """No OCR provider is selected yet: image pages are reported as unrecovered."""
    return None
