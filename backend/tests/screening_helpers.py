"""HTTP helper: take a matter through the real screening flow to `cleared`."""
from __future__ import annotations

import uuid
from typing import Any

from tests.conftest import auth_headers

PARTIES = [{"name": "Jane Doe", "role": "client"},
           {"name": "Acme Trading Ltd", "role": "counterparty"}]


async def api_clear_screening(
    client: Any, *, client_sub: str, matter_id: str, firm_sub: str, recipient_agent_id: str,
    parties: list[dict[str, str]] | None = None, days: int = 30,
) -> str:
    body = {"recipient_agent_id": recipient_agent_id, "parties": parties or PARTIES}
    base = f"/v1/inquiries/{matter_id}/conflict-screenings"
    preview = await client.post(base + "/preview", headers=auth_headers(client_sub), json=body)
    assert preview.status_code == 200, preview.text
    requested = await client.post(base, headers=auth_headers(client_sub), json={
        **body, "client_request_id": uuid.uuid4().hex,
        "package_hash": preview.json()["package_hash"]})
    assert requested.status_code == 201, requested.text
    sid, revision = requested.json()["id"], requested.json()["revision"]
    decide = f"/v1/conflict-screenings/{sid}/decisions"
    started = await client.post(decide, headers=auth_headers(firm_sub), json={
        "operation_id": uuid.uuid4().hex, "expected_revision": revision,
        "decision": "start_review"})
    assert started.status_code == 200, started.text
    cleared = await client.post(decide, headers=auth_headers(firm_sub), json={
        "operation_id": uuid.uuid4().hex, "expected_revision": started.json()["revision"],
        "decision": "clear", "reason_code": "no_conflict_found", "valid_days": days})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["state"] == "cleared"
    return str(sid)
