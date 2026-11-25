"""The visitor's network address, for rate limits only.

Proxies append to X-Forwarded-For, so only the last few entries were written
by infrastructure Recourse trusts (Firebase Hosting and Cloud Run's front end);
anything before them came from the client and can be forged. The number of
trusted hops is measured on the deployed service (`LOG_FORWARDED_SHAPE`) and set
with `TRUSTED_PROXY_HOPS`.
"""
from __future__ import annotations

import ipaddress

from fastapi import Request


def _entries(request: Request) -> list[str]:
    raw = request.headers.get("x-forwarded-for", "")
    return [e.strip() for e in raw.split(",") if e.strip()]


def client_address(request: Request, trusted_hops: int) -> str:
    """The entry `trusted_hops` from the right of X-Forwarded-For.

    With `trusted_hops` 0 the first entry is used, as before the hop count was
    measured; it can be forged, so set the hop count wherever a limit matters."""
    entries = _entries(request)
    if trusted_hops > 0:
        if len(entries) >= trusted_hops:
            return entries[-trusted_hops][:64]
    elif entries:
        return entries[0][:64]
    return request.client.host if request.client else "unknown"


def _mask(entry: str) -> str:
    try:
        address = ipaddress.ip_address(entry)
    except ValueError:
        return "not-an-address"
    if address.version == 4:
        return ".".join(entry.split(".")[:3]) + ".x"
    return ":".join(address.exploded.split(":")[:3]) + ":x"


def forwarded_shape(request: Request) -> list[str]:
    """X-Forwarded-For with each address cut to its network, for measuring
    which entry is the visitor without logging whole addresses."""
    return [_mask(e) for e in _entries(request)]
