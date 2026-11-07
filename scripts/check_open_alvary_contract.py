#!/usr/bin/env python3
"""Read-only deployed contract checks; never research or legal-release evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

BASE_URL = "https://api.open.alvary.ai/api/v1"
MAX_BYTES = 2_000_000
REQUIRED = {
    "/key": "get",
    "/coverage": "get",
    "/retrieve": "get",
    "/currentness": "post",
    "/anchors/{anchor_id}": "get",
    "/versions/{version_id}/text": "get",
    "/search/text": "get",
    "/changes": "get",
}
COUNTS = (
    "catalogued_sources",
    "open_full_text_sources",
    "metadata_only_sources",
    "published_versions",
)
Fetch = Callable[[str, str | None], tuple[dict[str, Any], object]]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # A credential must never follow a changed destination.


def base_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        value != value.strip()
        or any(ord(c) < 33 or ord(c) == 127 for c in value)
        or parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("an HTTPS API base without credentials, query or fragment is required")
    return value.rstrip("/")


def credential(value: str | None) -> str:
    result = (value or "").strip()
    if not result or len(result) > 16384 or any(ord(c) < 33 or ord(c) > 126 for c in result):
        raise ValueError("a server-side credential is missing or invalid")
    return result


def fetch_json(url: str, token: str | None) -> tuple[dict[str, Any], object]:
    url = base_url(url)
    headers = {"Accept": "application/json", "User-Agent": "Recourse-contract-verification/0.1"}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(url, headers=headers)  # noqa: S310 - HTTPS checked above.
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=20) as response:
            status, content_type = response.status, response.headers.get("Content-Type", "")
            body = response.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as error:
        status, content_type = error.code, error.headers.get("Content-Type", "")
        body = error.read(MAX_BYTES + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return {"url": url, "transport_error": type(error).__name__}, None
    report: dict[str, Any] = {"url": url, "status": status}
    if len(body) > MAX_BYTES:
        report["error"] = "response_too_large"
        return report, None
    report.update(bytes=len(body), body_sha256=hashlib.sha256(body).hexdigest())
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type != "application/json" and not (
        media_type.startswith("application/") and media_type.endswith("+json")
    ):
        report["error"] = "non_json_response"
        return report, None
    try:
        return report, json.loads(body)
    except (ValueError, UnicodeError):
        report["error"] = "invalid_json_response"
        return report, None


def public_contract(schema: object, base: str) -> dict[str, Any]:
    if not isinstance(schema, dict):
        raise ValueError("schema is not an object")
    info, paths = schema.get("info", {}), schema.get("paths", {})
    version = info.get("version") if isinstance(info, dict) else None
    if not isinstance(version, str) or re.fullmatch(r"[A-Za-z0-9._+-]{1,32}", version) is None:
        raise ValueError("schema version is missing")
    servers = schema.get("servers", [])
    if not isinstance(servers, list) or not any(
        isinstance(server, dict) and server.get("url", "").rstrip("/") == base for server in servers
    ):
        raise ValueError("schema does not name the requested API base")
    if not isinstance(paths, dict):
        raise ValueError("schema paths are missing")
    schemes = schema.get("components", {}).get("securitySchemes", {})
    bearer = schemes.get("bearer", {})
    if bearer.get("type") != "http" or bearer.get("scheme", "").lower() != "bearer":
        raise ValueError("bearer authentication is not defined")
    for path, method in REQUIRED.items():
        operation = paths.get(path, {}).get(method)
        if not isinstance(operation, dict):
            raise ValueError("a required operation is missing")
        if path != "/changes":
            security = operation.get("security", schema.get("security", []))
            if (
                not isinstance(security, list)
                or not security
                or not all(isinstance(item, dict) and "bearer" in item for item in security)
            ):
                raise ValueError("a protected operation does not require bearer access")
    return {"api_version": version, "required_operations": REQUIRED, "path_count": len(paths)}


def key_metadata(data: object) -> dict[str, Any]:
    if (
        not isinstance(data, dict)
        or data.get("kind") not in ("personal", "service", "app")
        or not {
            "id",
            "kind",
            "name",
            "created_at",
            "expires_at",
            "replaced",
            "organisation_id",
            "entitlement",
        }
        <= set(data)
        or not all(
            isinstance(data[key], str) and data[key].strip()
            for key in ("id", "organisation_id", "created_at")
        )
        or not isinstance(data["name"], str)
        or not isinstance(data.get("organisation_id"), str)
        or not data["organisation_id"]
        or not isinstance(data.get("entitlement"), dict)
        or not {"tier", "scope", "ends_at"} <= set(data["entitlement"])
        or not isinstance(data["entitlement"]["tier"], dict)
        or not isinstance(data["entitlement"]["scope"], dict)
        or type(data.get("replaced")) is not bool
    ):
        raise ValueError("credential metadata does not match the deployed contract")
    for value in (data["created_at"], data["expires_at"], data["entitlement"]["ends_at"]):
        if value is not None and (
            not isinstance(value, str)
            or datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is None
        ):
            raise ValueError("credential metadata timestamps are invalid")
    entitlement = json.dumps(data["entitlement"], sort_keys=True).encode()
    return {
        "kind": data["kind"],
        "replaced": data["replaced"],
        "organisation_sha256": hashlib.sha256(data["organisation_id"].encode()).hexdigest(),
        "entitlement_sha256": hashlib.sha256(entitlement).hexdigest(),
    }


def coverage_metadata(data: object) -> dict[str, Any]:
    if (
        not isinstance(data, dict)
        or any(type(data.get(key)) is not int or data[key] < 0 for key in COUNTS)
        or not isinstance(data.get("jurisdictions"), dict)
        or any(
            not isinstance(key, str) or type(value) is not int or value < 0
            for key, value in data["jurisdictions"].items()
        )
    ):
        raise ValueError("coverage metadata does not match the deployed contract")
    return {
        "reported_counts": {key: data[key] for key in COUNTS},
        "reported_jurisdiction_count": len(data["jurisdictions"]),
    }


def verify(
    base: str = BASE_URL,
    *,
    metadata_only: bool = False,
    token: str | None = None,
    fetch: Fetch = fetch_json,
) -> dict[str, Any]:
    base = base_url(base)
    report: dict[str, Any] = {
        "schema": "open-alvary-contract-check-v1",
        "api_base": base,
        "observed_at": datetime.now(UTC).isoformat(),
        "metadata_only": metadata_only,
        "public_contract_verified": False,
        "authenticated_metadata_verified": False,
        "live_research_verified": False,
        "legal_quality_validated": False,
        "release_authorized": False,
        "checks": [],
    }
    # No anonymous fallback when an authenticated check was requested.
    if not metadata_only:
        try:
            token = credential(token)
        except ValueError:
            report["state"] = "credential_missing_or_invalid"
            return report
    checks = report["checks"]
    exchange, schema = fetch(base + "/openapi.json", None)
    checks.append(exchange)
    try:
        if exchange.get("status") != 200:
            raise ValueError("public schema is unavailable")
        report["contract"] = public_contract(schema, base)
        exchange, policy = fetch(base + "/quota-policy", None)
        checks.append(exchange)
        if (
            exchange.get("status") != 200
            or not isinstance(policy, dict)
            or not {"enforcement", "algorithm", "grouping", "bytes"} <= set(policy)
        ):
            raise ValueError("public quota policy is unavailable")
        report["public_contract_verified"] = True
    except (ValueError, TypeError, AttributeError):
        report["state"] = "public_contract_unverified"
        return report
    if metadata_only:
        report["state"] = "public_metadata_only"
        return report
    for path, validator, field in (
        ("/key", key_metadata, "credential_metadata"),
        ("/coverage", coverage_metadata, "coverage_metadata"),
    ):
        exchange, data = fetch(base + path, token)
        checks.append(exchange)
        try:
            if exchange.get("status") != 200:
                raise ValueError("authenticated metadata is unavailable")
            report[field] = validator(data)
        except (ValueError, TypeError, AttributeError):
            report["state"] = "authenticated_metadata_unverified"
            return report
    report["authenticated_metadata_verified"] = True
    report["state"] = "authenticated_metadata_observed"
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--metadata-only", action="store_true")
    parser.add_argument("--credential-env", default="OPEN_ALVARY_API_KEY")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if re.fullmatch(r"[A-Z_][A-Z0-9_]*", args.credential_env) is None:
        parser.error("credential-env must name an environment variable, not a credential")
    try:
        report = verify(
            args.base_url,
            metadata_only=args.metadata_only,
            token=None if args.metadata_only else os.environ.get(args.credential_env),
        )
    except ValueError:
        report = {
            "state": "invalid_api_base",
            "public_contract_verified": False,
            "authenticated_metadata_verified": False,
            "release_authorized": False,
        }
    rendered = json.dumps(report, indent=2) + "\n"
    if args.output:
        fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(rendered)
    print(rendered, end="")
    return (
        0
        if (
            report.get("public_contract_verified")
            if args.metadata_only
            else report.get("authenticated_metadata_verified")
        )
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
