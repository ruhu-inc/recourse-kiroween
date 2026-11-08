"""Open Alvary REST adapter (downstream, server-side client)."""
from app.legal.open_alvary.client import OpenAlvaryClient
from app.legal.open_alvary.egress import ResearchQuery
from app.legal.open_alvary.factory import AdapterHandle, build_adapter
from app.legal.open_alvary.interpret import (
    RequiredAction,
    action_for_error,
    find_quote_byte_range,
    interpret_currentness,
    verify_quote,
)

__all__ = [
    "AdapterHandle", "OpenAlvaryClient", "RequiredAction", "ResearchQuery",
    "action_for_error", "build_adapter", "find_quote_byte_range",
    "interpret_currentness", "verify_quote",
]
