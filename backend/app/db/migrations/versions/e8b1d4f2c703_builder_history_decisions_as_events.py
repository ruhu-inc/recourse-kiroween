"""Old builder decisions become events in the history

Before manual test B6 the builder recorded a confirm, discard or withdraw as a
line the owner had "typed" ("Confirm proposed workflow change.", "Withdraw
requirement: …"). New decisions are events ("You confirmed the workflow
change."). This rewrites the old lines into the same events, so every client
(web, mobile, exports) reads one shape. Only those exact generated lines change;
anything the owner wrote is left alone.

Each rewritten entry keeps its original text in `migrated_from`, so the
downgrade restores it exactly.

Revision ID: e8b1d4f2c703
Revises: c3f8a1d6e472
Create Date: 2026-12-03
"""
from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "e8b1d4f2c703"
down_revision: str | Sequence[str] | None = "c3f8a1d6e472"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The builder's field labels when the old lines were written (agent_builder.FIELD_LABELS).
_LABELS = {
    "purpose": "purpose",
    "services": "approved services",
    "intake": "intake questions",
    "availability": "availability",
    "service mode": "service enquiries",
    "review mode": "case-specific requests",
    "escalation": "review keywords",
    "fees": "fees",
}
_DECISION = re.compile(r"^(Confirm|Discard) proposed (.+) change\.$")
_WITHDRAW = "Withdraw requirement: "


def _canonical(value: object) -> str:
    # Same serialisation as agent_builder.canonical.
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _as_event(entry: dict[str, Any]) -> dict[str, Any] | None:
    if entry.get("role") != "owner" or not isinstance(entry.get("text"), str):
        return None
    text = entry["text"]
    match = _DECISION.match(text)
    if match:
        # Some older lines kept the raw field name ("service_mode").
        field = match.group(2).replace("_", " ")
        part = _LABELS.get(field, field)
        verb = "confirmed" if match.group(1) == "Confirm" else "discarded"
        new_text = f"You {verb} the {part} change."
    elif text.startswith(_WITHDRAW) and len(text) > len(_WITHDRAW):
        new_text = "You withdrew: " + text[len(_WITHDRAW):]
    else:
        return None
    return {**entry, "role": "event", "text": new_text, "migrated_from": text}


def _rewrite(convert: Any) -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, conversation FROM agent_builder_drafts")).all()
    for draft_id, raw in rows:
        try:
            history = json.loads(str(raw or "[]"))
        except ValueError:
            continue
        if not isinstance(history, list):
            continue
        changed = False
        out = []
        for entry in history:
            new = convert(entry) if isinstance(entry, dict) else None
            out.append(new if new is not None else entry)
            changed = changed or new is not None
        if changed:
            bind.execute(
                sa.text("UPDATE agent_builder_drafts SET conversation = :c WHERE id = :id"),
                {"c": _canonical(out), "id": draft_id},
            )


def _restore(entry: dict[str, Any]) -> dict[str, Any] | None:
    if entry.get("role") != "event" or not isinstance(entry.get("migrated_from"), str):
        return None
    restored = {k: v for k, v in entry.items() if k != "migrated_from"}
    restored.update(role="owner", text=entry["migrated_from"])
    return restored


def upgrade() -> None:
    _rewrite(_as_event)


def downgrade() -> None:
    _rewrite(_restore)
