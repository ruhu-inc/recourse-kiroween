"""Adapter factory: an explicit blocked state, never canned success."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import httpx

from app.core.config import Settings
from app.legal.open_alvary.client import OpenAlvaryClient

AdapterState = Literal["ready", "disabled_by_flag", "not_configured"]


@dataclass(frozen=True)
class AdapterHandle:
    state: AdapterState
    client: OpenAlvaryClient | None = None
    detail: str = ""

    @property
    def ready(self) -> bool:
        return self.state == "ready" and self.client is not None


def build_adapter(
    settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None,
) -> AdapterHandle:
    if not settings.live_legal_corpus_enabled:
        return AdapterHandle("disabled_by_flag", detail="live_legal_corpus_enabled is off")
    key = settings.open_alvary_api_key.get_secret_value().strip()
    if not key:
        return AdapterHandle("not_configured", detail="OPEN_ALVARY_API_KEY is not set")
    try:
        client = OpenAlvaryClient(
            base_url=settings.open_alvary_base_url,
            api_key=key,
            timeout_seconds=settings.open_alvary_timeout_seconds,
            max_attempts=settings.open_alvary_max_attempts,
            requests_per_minute=settings.open_alvary_requests_per_minute,
            transport=transport,
        )
    except ValueError:
        return AdapterHandle("not_configured", detail="OPEN_ALVARY_BASE_URL is invalid")
    return AdapterHandle("ready", client=client)
