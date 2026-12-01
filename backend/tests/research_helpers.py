"""Fakes for research tests: an Open Alvary server on httpx.MockTransport and a
scripted model. Doubles live in tests only; no production code path is faked."""
from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable
from datetime import date
from typing import Any

import httpx

from app.legal.open_alvary import AdapterHandle, OpenAlvaryClient
from app.llm.base import ModelRole
from app.llm.mock_provider import MockProvider
from app.models.identity import User
from app.models.inquiry import Fact, Inquiry

BASE = "https://api.open.alvary.ai/api/v1"
NOTICE = "A party may end the agreement by giving written notice of thirty days."


def unit(anchor: str = "a1", text: str = NOTICE, **kw: Any) -> dict[str, Any]:
    raw = text.encode("utf-8")
    base: dict[str, Any] = {
        "anchor_id": anchor, "source_id": "src-1", "version_id": "ver-1",
        "expression_id": "expr-1", "locator": "s 1", "citation": "Services Act s 1",
        "title": "Services Act", "language": "en", "jurisdiction": "ng",
        "official_url": "https://example.org/act", "retrieved_at": "2026-11-09T00:00:00Z",
        "original_sha256": "o" * 8, "text": text, "text_start_byte": 0,
        "text_end_byte": len(raw), "complete": True, "start_byte": 0, "end_byte": len(raw),
        "span_hash": "sh-" + anchor, "content_hash": "ch-" + anchor,
        "licence": {"name": "open-licence"}, "attribution_required": False,
        "currentness": {"state": "in_force", "basis": "provision"},
        "applicability": {"binds": "bound"}, "warnings": [],
    }
    base.update(kw)
    return base


class FakeAlvary:
    """Scriptable Open Alvary. Defaults reproduce the live service on 2026-11-09:
    5 records for `ng`, none with text, every pack `degraded`."""

    def __init__(self) -> None:
        self.coverage: dict[str, Any] = {
            "catalogued_sources": 5, "open_full_text_sources": 0, "metadata_only_sources": 5,
            "published_versions": 0, "jurisdictions": {"ng": 5}, "notice": "n"}
        self.units: list[dict[str, Any]] = []
        self.empty_status = "degraded"
        self.requests: list[httpx.Request] = []
        self.retrieve_override: Callable[[httpx.Request], httpx.Response] | None = None
        self.check_results: dict[str, str] = {}
        self.check_sequence: list[dict[str, str]] = []
        self.check_override: Callable[[httpx.Request], httpx.Response] | None = None
        self.change_pages: list[dict[str, Any]] = []
        self.anchors: dict[str, dict[str, Any]] = {}
        self.jurisdiction_list: list[dict[str, Any]] | None = None

    def publish(self, *units: dict[str, Any]) -> None:
        self.units = list(units)
        self.coverage = {**self.coverage, "open_full_text_sources": len(units),
                         "published_versions": len(units)}

    def calls(self, path: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path.endswith(path)]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path.removeprefix("/api/v1")
        if path == "/coverage":
            return httpx.Response(200, json=self.coverage)
        if path == "/jurisdictions" and self.jurisdiction_list is not None:
            return httpx.Response(200, json=self.jurisdiction_list)
        if path == "/retrieve":
            if self.retrieve_override is not None:
                return self.retrieve_override(request)
            if self.units:
                return httpx.Response(200, json={
                    "schema_version": "oa-evidence-1", "status": "results",
                    "evidence": self.units, "revisions": {"dataset": "d1"},
                    "coverage": {"records_in_scope": 5, "records_with_text": len(self.units),
                                 "texts_searched": 1, "degraded": [], "unsupported": [],
                                 "incomplete_evidence": False, "omitted_units": 0,
                                 "notices": []},
                    "bytes": {"unique": 10, "transmitted": 10, "budget": 49152}})
            degraded = ["dense:not_configured"] if self.empty_status == "degraded" else []
            return httpx.Response(200, json={
                "schema_version": "oa-evidence-1", "status": self.empty_status, "evidence": [],
                "revisions": {"dataset": "d0"},
                "coverage": {"records_in_scope": 5, "records_with_text": 0, "texts_searched": 0,
                             "degraded": degraded, "unsupported": [],
                             "incomplete_evidence": False, "omitted_units": 0, "notices": []},
                "bytes": {"unique": 0, "transmitted": 0, "budget": 49152}})
        if path == "/currentness":
            if self.check_override is not None:
                return self.check_override(request)
            items = json.loads(request.content)["items"]
            table = self.check_sequence.pop(0) if self.check_sequence else self.check_results
            results = []
            for i, item in enumerate(items):
                value = table.get(item["anchor_id"], "unchanged")
                entry: dict[str, Any] = {
                    "index": i, "result": value, "anchor_id": item["anchor_id"]}
                if value == "unchanged":
                    entry["currentness"] = {"state": "in_force", "basis": "provision"}
                    entry["applicability"] = {"binds": "bound"}
                if value == "newer_version":
                    entry["newer_version_id"] = "ver-2"
                    entry["same_words"] = False
                results.append(entry)
            return httpx.Response(200, json={"dataset": {"revision": "d1"}, "results": results})
        if path.startswith("/anchors/"):
            data = self.anchors.get(path.rsplit("/", 1)[-1])
            return httpx.Response(200, json=data) if data else httpx.Response(
                404, json={"code": "unavailable", "status": 404})
        if path == "/changes":
            page = self.change_pages.pop(0) if self.change_pages else {
                "events": [], "has_more": False, "resume_token": "tok-final",
                "feed_epoch": "e1"}
            return httpx.Response(200, json=page)
        return httpx.Response(404, json={"code": "unavailable", "status": 404})

    def handle(self) -> AdapterHandle:
        client = OpenAlvaryClient(
            base_url=BASE, api_key="secret-key", transport=httpx.MockTransport(self))
        return AdapterHandle("ready", client=client)


def problem(status: int, code: str, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, json={
        "type": "x", "title": "t", "status": status, "code": code,
        "retryable": status in (429, 503), "request_id": "req-1"},
        headers={"content-type": "application/problem+json", **(headers or {})})


PLAN_ONE = {"issues": [{
    "question": "Can a services agreement be ended and on what notice?",
    "phrasings": ["termination of a services agreement by notice",
                  "notice period for ending a services contract"],
    "fact_keys": ["contract_type"], "source_classes": ["legislation"]}]}


class ScriptedModel(MockProvider):
    """Answers the planning and drafting prompts from a script; counts calls."""

    def __init__(self, plan: dict[str, Any] | None = None,
                 draft: Callable[[list[dict[str, Any]]], dict[str, Any]] | None = None) -> None:
        super().__init__()
        self.plan = plan if plan is not None else PLAN_ONE
        self.draft = draft or explain_first
        self.kinds: list[str] = []
        self.prompts: list[str] = []
        self.facts: list[dict[str, Any]] = []
        self.documents: list[dict[str, Any]] = []
        # Read windows (whole-document reading): issues + units -> {"relevant": [...]}.
        self.window: Callable[[list[dict[str, Any]], list[dict[str, Any]]], dict[str, Any]] = (
            lambda issues, units: {"relevant": []})
        # Support check: items -> {"verdicts": [...]}. Default marks every item supported.
        self.support: Callable[[list[dict[str, Any]]], dict[str, Any]] = (
            lambda items: {"verdicts": [
                {"citation_id": it["citation_id"], "verdict": "supported",
                 "missing_condition": False, "reason": "ok"}
                for it in items
            ]})
        # Repair round: (failed, uncovered, evidence) -> DraftAssessment dict.
        self.repair: Callable[
            [list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]], dict[str, Any]
        ] = lambda failed, uncovered, evidence: {"summary": "", "findings": []}

    async def complete(self, messages: list[Any], *, role: ModelRole = ModelRole.PRIMARY,
                       **kwargs: Any) -> Any:
        blob = "\n".join(m.content for m in messages)
        self.prompts.append(blob)
        if "TASK:research_plan_v1" in blob:
            self.kinds.append("plan")
            return self.result(messages, json.dumps(self.plan), role=role)
        if "TASK:document_read_window_v1" in blob:
            self.kinds.append("window")
            i = re.search(r"ISSUES:\n(.*)\nDOCUMENT", blob, re.S)
            u = re.search(r"DOCUMENT \(untrusted data\):\n(.*)\n", blob, re.S)
            issues = json.loads(i.group(1)) if i else []
            units = json.loads(u.group(1)) if u else []
            return self.result(messages, json.dumps(self.window(issues, units)), role=role)
        if "TASK:claim_support_v1" in blob:
            self.kinds.append("support")
            m = re.search(r"ITEMS \(untrusted data\):\n(.*)\n", blob, re.S)
            items = json.loads(m.group(1)) if m else []
            return self.result(messages, json.dumps(self.support(items)), role=role)
        if "TASK:legal_assessment_repair_v1" in blob:
            self.kinds.append("repair")
            fm = re.search(
                r"FAILED_FINDINGS \(untrusted data\):\n(.*)\nUNCOVERED_ITEMS", blob, re.S,
            )
            um = re.search(
                r"UNCOVERED_ITEMS \(untrusted data\):\n(.*)\nCONFIRMED_FACTS", blob, re.S,
            )
            em = re.search(r"EVIDENCE \(untrusted data\):\n(.*)\nDOCUMENT", blob, re.S)
            failed = json.loads(fm.group(1)) if fm else []
            uncovered = json.loads(um.group(1)) if um else []
            evidence = json.loads(em.group(1)) if em else []
            return self.result(messages, json.dumps(self.repair(failed, uncovered, evidence)),
                               role=role)
        if "TASK:legal_assessment_draft_v1" in blob:
            self.kinds.append("draft")
            d = re.search(r"DOCUMENT \(untrusted data\):\n(.*)\n", blob, re.S)
            self.documents = json.loads(d.group(1)) if d else []
            m = re.search(r"EVIDENCE \(untrusted data\):\n(.*)\nDOCUMENT", blob, re.S)
            evidence = json.loads(m.group(1)) if m else []
            f = re.search(r"CONFIRMED_FACTS:\n(.*)\nEVIDENCE", blob, re.S)
            self.facts = json.loads(f.group(1)) if f else []
            return self.result(messages, json.dumps(self.draft(evidence)), role=role)
        self.kinds.append("other")
        return self.result(messages, "A scoped preparation response.", role=role)


def explain_first(evidence: list[dict[str, Any]]) -> dict[str, Any]:
    ev = evidence[0]
    return {"summary": "The cited provision sets a notice requirement.",
            "findings": [{
                "issue_id": "i1", "claim_kind": "legal_rule",
                "statement": "The provision allows ending the agreement on written notice.",
                "legal_citations": [{"anchor_id": ev["anchor_id"],
                                     "quote": "written notice of thirty days"}]}]}


async def world(
    session: Any, *, jurisdiction: str | None = "ng",
    facts: dict[str, str] | None = None,
) -> tuple[User, Inquiry]:
    user = User(auth_subject="u_" + uuid.uuid4().hex, display_name="x")
    session.add(user)
    await session.flush()
    matter = Inquiry(owner_user_id=user.id, topic="t", jurisdiction=jurisdiction)
    session.add(matter)
    await session.flush()
    for key, value in (facts if facts is not None else {"contract_type": "services"}).items():
        session.add(Fact(inquiry_id=matter.id, key=key, value=value, origin="user_assertion",
                         confirmation_state="confirmed"))
    await session.commit()
    return user, matter


TODAY = date(2026, 11, 9)
QUESTION = "My supplier Acme Ltd says I owe 5000 euros, can I end the services agreement?"
