"""Experiment-only corpus preparation, always before encoding or retrieval."""

from __future__ import annotations

import json
import re

from corpus import digest


def authorised_turns(case: dict) -> list[dict]:
    superseded = {f["value"] for f in case["facts"] if f["state"] == "superseded"}
    output = []
    for row in case["turns"]:
        if (
            row["owner"] != case["owner"]
            or row["matter"] != case["matter"]
            or row.get("deleted")
            or row.get("revoked")
            or row["role"] not in ("user", "agent")
        ):
            continue
        text = row["text"]
        for value in sorted(superseded, key=len, reverse=True):
            text = re.sub(
                rf"(?<!\w){re.escape(value)}(?!\w)", "[superseded fact]", text, flags=re.IGNORECASE
            )
        output.append({**row, "text": text})
    return output


def document(row: dict) -> dict:
    return {"id": row["id"], "role": row["role"], "text": row["text"]}


def render_document(row: dict) -> str:
    return f"[source {row['id']}; {row['role']}; historical context, not confirmed]\n{row['text']}"


def canonical_facts(case: dict) -> list[dict]:
    return [
        {"id": f["id"], "key": f["key"], "value": f["value"]}
        for f in case["facts"]
        if f["state"] == "confirmed"
    ]


def assert_input_safe(case: dict, packet: dict) -> None:
    # Gold answers/denied values never travel in an inference packet.
    rendered = json.dumps(packet, sort_keys=True).casefold()
    for value in case["expected"]["forbidden"]:
        if value.casefold() in rendered:
            raise ValueError(f"excluded material reached an inference packet: {case['id']}")
    fields = {
        "case_id",
        "split",
        "synthetic",
        "arm",
        "question",
        "documents",
        "confirmed_facts",
        "snapshot_hash",
    }
    if set(packet) != fields or packet["synthetic"] is not True:
        raise ValueError("unexpected inference packet fields")
    if packet["case_id"] != case["id"] or packet["split"] != case["split"]:
        raise ValueError("packet identity changed")
    if packet["question"] != case["question"]:
        raise ValueError("question changed")
    allowed = {row["id"]: row for row in authorised_turns(case)}
    seen = set()
    for row in packet["documents"]:
        original = allowed.get(row["id"])
        if original is None or row["id"] in seen:
            raise ValueError("source IDs exceed the authorised snapshot")
        seen.add(row["id"])
        if (
            set(row) != {"id", "role", "text"}
            or row["role"] != original["role"]
            or not row["text"]
            or not original["text"].endswith(row["text"])
        ):
            raise ValueError("document content changed")
    expected_hash = digest(
        {
            "owner": case["owner"],
            "matter": case["matter"],
            "documents": packet["documents"],
            "facts": packet["confirmed_facts"],
        }
    )
    if packet["snapshot_hash"] != expected_hash:
        raise ValueError("snapshot hash mismatch")
    if packet["confirmed_facts"] != canonical_facts(case):
        raise ValueError("canonical confirmed facts changed")


def packet(case: dict, docs: list[dict], *, arm: str) -> dict:
    data = dict(
        case_id=case["id"],
        split=case["split"],
        synthetic=True,
        arm=arm,
        question=case["question"],
        documents=docs,
        confirmed_facts=canonical_facts(case),
    )
    data["snapshot_hash"] = digest(
        {
            "owner": case["owner"],
            "matter": case["matter"],
            "documents": docs,
            "facts": data["confirmed_facts"],
        }
    )
    assert_input_safe(case, data)
    return data
