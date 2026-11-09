"""The single place research code obtains its Open Alvary client. Tests replace
`get_handle` with a handle built on httpx.MockTransport."""
from __future__ import annotations

from app.core.config import get_settings
from app.legal.open_alvary import AdapterHandle, build_adapter


def get_handle() -> AdapterHandle:
    return build_adapter(get_settings())
