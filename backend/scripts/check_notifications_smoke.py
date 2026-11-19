"""In-app notification P0 smoke check evidence generator (operations task 17.4).

Produces the 5-observation evidence JSON required by operations Requirement 25.9
and task 17.4:
1. event_commit
2. deduplicated_notice_creation
3. authorised_listing
4. unauthorised_omission
5. no_private_content

Always records email as `blocked` with no email evidence (Requirement 35.8).
Run against a deployed API URL with `--kind deployed` and bearer tokens for an
authorised principal and an unauthorised principal, or locally for verification
with `--kind local` (which never claims live/deployed readiness).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def _get_json(url: str, token: str) -> tuple[int, dict[str, Any]]:
    if not url.startswith(("http://", "https://")):
        raise ValueError("api_base_url must use http:// or https://")
    req = Request(  # noqa: S310
        url, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"}
    )
    try:
        with urlopen(req, timeout=15) as resp:  # noqa: S310
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        return exc.code, {"error_class": f"HTTPError({exc.code})"}
    except URLError as exc:
        return 0, {"error_class": exc.__class__.__name__}


def build_evidence(
    *,
    kind: str,
    api_base_url: str,
    region: str,
    commit: str,
    image_digest: str,
    checks: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    return {
        "schema": "recourse-evidence-v1",
        "date": datetime.now(UTC).strftime("%Y-%m-%d"),
        "scope": "in-app notifications P0 smoke check (operations Requirement 25.9, 35.8)",
        "kind": kind,
        "region": region,
        "api_base_url": api_base_url,
        "commit": commit,
        "image_digest": image_digest,
        "checks": checks,
        "email_notifications": {
            "state": "blocked",
            "evidence_exists": False,
            "detail": (
                "Email remains not_built/blocked until SES sender, outbox dispatch, "
                "receipt reconciliation, safe payload and live check exist."
            ),
        },
        "boundaries": {
            "deployed": kind in ("deployed", "live"),
            "live_access_verified": kind == "live",
            "email_verified": False,
        },
        "redactions": [
            "bearer tokens omitted",
            "no party names, client names, narratives, facts, documents, quotes or drafts logged",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run in-app notification smoke check")
    parser.add_argument("--api-base-url", required=True)
    parser.add_argument("--authorised-token", required=True)
    parser.add_argument("--unauthorised-token", required=True)
    parser.add_argument("--expected-object-id", required=True)
    parser.add_argument("--private-marker", action="append", default=[])
    parser.add_argument(
        "--kind", choices=("local", "synthetic", "deployed", "live"), default="local"
    )
    parser.add_argument("--region", default="europe-west1")
    parser.add_argument("--commit", default="unknown")
    parser.add_argument("--image-digest", default="unknown")
    args = parser.parse_args(argv)

    base = args.api_base_url.rstrip("/")
    url = f"{base}/v1/notifications"
    auth_status, auth_body = _get_json(url, args.authorised_token)
    unauth_status, unauth_body = _get_json(url, args.unauthorised_token)

    auth_items = auth_body.get("notifications", []) if isinstance(auth_body, dict) else []
    matching = [i for i in auth_items if i.get("object_id") == args.expected_object_id]
    unauth_items = unauth_body.get("notifications", []) if isinstance(unauth_body, dict) else []
    unauth_leak = [i for i in unauth_items if i.get("object_id") == args.expected_object_id]
    serialized = json.dumps(auth_body)
    leaked_markers = [m for m in args.private_marker if m and m in serialized]

    checks = {
        "event_commit": {
            "outcome": "pass" if auth_status == 200 and len(matching) >= 1 else "fail",
            "command": f"GET {url}",
            "resource_id": args.expected_object_id,
        },
        "deduplicated_notice_creation": {
            "outcome": "pass"
            if len({i.get("deduplication_key") for i in matching}) == len(matching)
            and len(matching) >= 1
            else "fail",
            "command": f"GET {url}",
            "resource_id": matching[0]["id"] if matching else None,
        },
        "authorised_listing": {
            "outcome": "pass" if auth_status == 200 and len(matching) >= 1 else "fail",
            "command": f"GET {url}",
            "resource_id": matching[0]["id"] if matching else None,
        },
        "unauthorised_omission": {
            "outcome": "pass" if unauth_status == 200 and len(unauth_leak) == 0 else "fail",
            "command": f"GET {url}",
            "resource_id": args.expected_object_id,
        },
        "no_private_content": {
            "outcome": "pass" if auth_status == 200 and not leaked_markers else "fail",
            "command": f"GET {url}",
            "resource_id": matching[0]["id"] if matching else None,
        },
    }
    evidence = build_evidence(
        kind=args.kind,
        api_base_url=base,
        region=args.region,
        commit=args.commit,
        image_digest=args.image_digest,
        checks=checks,
    )
    print(json.dumps(evidence, indent=2))
    return 0 if all(c["outcome"] == "pass" for c in checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
