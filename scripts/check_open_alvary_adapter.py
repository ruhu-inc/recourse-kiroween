#!/usr/bin/env python3
"""Read-only live checks of the Open Alvary adapter (legal-research task 10.2).

Sends only the synthetic, non-confidential queries below through the app's own
client, and checks /coverage, /retrieve, /search/text, /anchors/{id},
POST /currentness, /versions/{id}/text and /changes against the models in
`app/legal/open_alvary/models.py`. Every discrepancy is recorded. The key is
read from the environment and never written. Not research or release evidence:
legal quality and launch questions are reviewed separately.

Usage:
    OPEN_ALVARY_API_KEY=... backend/.venv/bin/python scripts/check_open_alvary_adapter.py \
        --output backend/evidence/gate-4.2-open-alvary-adapter-<date>.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.legal.open_alvary.client import OpenAlvaryClient  # noqa: E402
from app.legal.open_alvary.egress import ResearchQuery  # noqa: E402
from app.legal.open_alvary.errors import OpenAlvaryError, RetryLater  # noqa: E402
from app.legal.open_alvary.models import CheckItem, EvidenceUnit  # noqa: E402

BASE_URL = "https://api.open.alvary.ai/api/v1"
# Synthetic topics only: no names, facts, amounts or narrative.
QUERIES = (
    ("rw", "termination of employment contract"),
    ("rw", "notice period"),
    ("ng", "termination of employment notice"),
    ("ng", "tenancy deposit"),
    ("ng", "fundamental rights"),
)


def _git_sha() -> str:
    """The checked-out commit, read from .git without running a process."""
    git = ROOT / ".git"
    try:
        head = (git / "HEAD").read_text().strip()
        if head.startswith("ref: "):
            ref = head[5:]
            loose = git / ref
            if loose.exists():
                return loose.read_text().strip()[:7]
            for line in (git / "packed-refs").read_text().splitlines():
                if line.endswith(" " + ref):
                    return line.split()[0][:7]
            return "unknown"
        return head[:7]
    except OSError:
        return "unknown"


async def _paced(method: Any, *args: Any, **kwargs: Any) -> Any:
    """Waits out the client's own request pacing, which raises instead of
    sleeping so that research can schedule a durable wait."""
    for _ in range(5):
        try:
            return await method(*args, **kwargs)
        except RetryLater as exc:
            if exc.cause is not None:
                raise
            await asyncio.sleep(max(0.0, (exc.until - datetime.now(UTC)).total_seconds()) + 0.5)
    return await method(*args, **kwargs)


def _unit_summary(u: EvidenceUnit) -> dict[str, Any]:
    return {"citation": u.citation, "jurisdiction": u.jurisdiction,
            "anchored": bool(u.anchor_id and u.span_hash),
            "complete": u.complete, "text_bytes": len((u.text or "").encode("utf-8")),
            "currentness": u.currentness.state if u.currentness else None,
            "binds": u.applicability.binds if u.applicability else None,
            "licence_stated": bool(u.licence)}


async def run(base_url: str, key: str) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    discrepancies: list[dict[str, Any]] = []
    observations: list[str] = []

    def record(name: str, ok: bool, **info: Any) -> None:
        checks.append({"check": name, "ok": ok, **info})

    client = OpenAlvaryClient(base_url=base_url, api_key=key, timeout_seconds=30,
                              max_attempts=2, requests_per_minute=30)
    sampled: list[EvidenceUnit] = []
    async with client:
        cov = await _paced(client.coverage)
        record("coverage", True, jurisdictions=cov.jurisdictions,
               open_full_text_sources=cov.open_full_text_sources,
               published_versions=cov.published_versions)
        for jur, text in QUERIES:
            current = ResearchQuery(q=text, jurisdictions=(jur,), scope="applicable",
                                    as_of_omitted=True, max_units=5, max_evidence_bytes=16384)
            dated = ResearchQuery(q=text, jurisdictions=(jur,), scope="applicable",
                                  as_of=datetime.now(UTC).date(), max_units=5,
                                  max_evidence_bytes=16384)
            for label, query in (("current", current), ("dated", dated)):
                name = f"/retrieve {jur} '{text}' ({label})"
                try:
                    pack = await _paced(client.retrieve_evidence, query)
                except OpenAlvaryError as exc:
                    record(name, False, error=type(exc).__name__)
                    discrepancies.append({"where": name, "error": type(exc).__name__})
                    continue
                units = pack.evidence or []
                cov_raw = pack.coverage if isinstance(pack.coverage, dict) else {}
                record(name, True, status=pack.status, units=len(units),
                       records_with_text=cov_raw.get("records_with_text"),
                       degraded=cov_raw.get("degraded"),
                       units_sample=[_unit_summary(u) for u in units[:3]])
                if label == "current":
                    sampled.extend(u for u in units[:1] if u.anchor_id)
                    for u in units:
                        missing = [f for f in ("anchor_id", "version_id", "span_hash", "text",
                                               "citation") if not getattr(u, f)]
                        if missing:
                            discrepancies.append({"where": name, "missing": missing})
            try:
                hits = await _paced(
                    client.search_text,
                    ResearchQuery(q=text, jurisdictions=(jur,), as_of_omitted=True), limit=5)
                record(f"/search/text {jur} '{text}'", True, status=hits.status,
                       items=len(hits.items or []))
            except OpenAlvaryError as exc:
                record(f"/search/text {jur} '{text}'", False, error=type(exc).__name__)
                discrepancies.append({"where": "/search/text", "error": type(exc).__name__})

        if not sampled:
            discrepancies.append({"where": "/retrieve", "issue": "no anchored unit returned"})
        for u in sampled:
            assert u.anchor_id and u.version_id
            anchor = await _paced(client.get_anchor, u.anchor_id)
            within = (anchor.start_byte is not None and anchor.end_byte is not None
                      and u.start_byte is not None and u.end_byte is not None
                      and anchor.start_byte <= u.start_byte and u.end_byte <= anchor.end_byte)
            same_content = anchor.content_hash == u.content_hash
            record(f"/anchors {u.citation}", within and same_content,
                   span_hash_equal=anchor.span_hash == u.span_hash,
                   unit_within_anchor=within, content_hash_equal=same_content)
            if not (within and same_content):
                discrepancies.append({"where": "/anchors", "citation": u.citation})
            text = (await _paced(client.get_text, u.version_id)).encode("utf-8")
            exact = (u.text_start_byte is not None and u.text_end_byte is not None
                     and text[u.text_start_byte:u.text_end_byte].decode("utf-8", "replace")
                     == u.text)
            record(f"/versions/text {u.citation}", exact, version_bytes=len(text),
                   unit_text_matches_version_bytes=exact)
            if not exact:
                discrepancies.append({"where": "/versions/text", "citation": u.citation})
            result = (await _paced(
                client.check_currentness,
                [CheckItem(anchor_id=u.anchor_id, span_hash=u.span_hash)])).results[0]
            rechecked = result.currentness.state if result.currentness else None
            retrieved = u.currentness.state if u.currentness else None
            record(f"POST /currentness {u.citation}", True, result=result.result,
                   retrieved_state=retrieved, rechecked_state=rechecked)
            if retrieved != rechecked:
                observations.append(
                    f"{u.citation}: in-force state '{retrieved}' at retrieval but "
                    f"'{rechecked}' at the currentness check")

        first = await _paced(client.changes, start="now", limit=5)
        record("/changes start=now", bool(first.resume_token), events=len(first.events or []))
        if first.resume_token:
            again = await _paced(client.changes, resume_token=first.resume_token, limit=5)
            record("/changes resume", bool(again.resume_token), events=len(again.events or []))
        else:
            discrepancies.append({"where": "/changes", "issue": "no resume token"})

    dated = [c for c in checks if c["check"].endswith("(dated)")]
    if dated and all(c.get("units") == 0 for c in dated):
        observations.append("Every dated query returned no text: the corpus cannot filter "
                            "its versions by date yet. Recourse retries current-law questions "
                            "once without the date and says so in the answer's limits.")
    return {"checks": checks, "discrepancies": discrepancies, "observations": observations,
            "coverage": {"jurisdictions": cov.jurisdictions,
                         "open_full_text_sources": cov.open_full_text_sources,
                         "published_versions": cov.published_versions,
                         "catalogued_sources": cov.catalogued_sources}}


def evidence(result: dict[str, Any], base_url: str) -> dict[str, Any]:
    now = datetime.now(UTC)
    failed = [c for c in result["checks"] if not c["ok"]]
    ok = not failed and not result["discrepancies"]
    sha = _git_sha()
    return {
        "schema": "recourse-gate-evidence-v1",
        "date": now.date().isoformat(),
        "scope": ("Read-only live Open Alvary adapter checks with synthetic queries through "
                  "the app's client, using Secret Manager open-alvary-api-key in recourse-513902"),
        "boundaries": {
            "deployed": False,
            "live_access_verified": True,
            "live_adapter_verified": ok,
            "live_research_verified": False,
            "legal_quality_validated": False,
            "release_authorized": False,
            "coverage": result["coverage"],
            "checks": result["checks"],
            "discrepancies": result["discrepancies"],
            "observations": result["observations"],
        },
        "kind": "live",
        "check": "open_alvary_live_adapter",
        "command": ("OPEN_ALVARY_API_KEY=<from secret open-alvary-api-key> "
                    "backend/.venv/bin/python scripts/check_open_alvary_adapter.py "
                    f"-> {'pass' if ok else 'fail'}"),
        "resource_id": base_url,
        "region": "global",
        "outcome": "pass" if ok else "fail",
        "error_class": None if ok else "adapter_contract_discrepancy",
        "redactions": ["OPEN_ALVARY_API_KEY omitted",
                       "synthetic topic queries only; no matter, client or party text",
                       "retrieved law text not stored; citations, sizes and hashes only"],
        "commit": sha,
        "gate": "4.2 open_alvary_live_adapter",
        "build": {"git_sha": sha},
        "checked_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "checked_by": "operator-cli",
        "stale_if": ["OPEN_ALVARY_BASE_URL", "open-alvary-api-key",
                     "backend/app/legal/open_alvary/models.py",
                     "Open Alvary dataset revision"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--credential-env", default="OPEN_ALVARY_API_KEY")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    key = os.environ.get(args.credential_env, "").strip()
    if not key:
        print(f"{args.credential_env} is not set", file=sys.stderr)
        return 2
    record = evidence(asyncio.run(run(args.base_url, key)), args.base_url)
    text = json.dumps(record, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        if args.output.exists():
            print(f"{args.output} exists; evidence is never overwritten", file=sys.stderr)
            return 2
        args.output.write_text(text, encoding="utf-8")
    print(text)
    return 0 if record["outcome"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
