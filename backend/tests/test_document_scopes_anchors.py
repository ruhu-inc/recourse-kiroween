"""Review scope route and anchor inspection route tests
(private-documents tasks 2.2 and 3.1; Requirements 15 and 22).
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.db.session import get_session
from app.documents import service as doc_svc
from app.main import create_app
from app.models.documents import (
    DocumentReadingVersion,
    ExtractionVersion,
    PrivateDocument,
    PrivateDocumentAnchor,
    PrivateDocumentVersion,
    ReviewScope,
)
from app.models.identity import User
from app.models.inquiry import Inquiry
from tests.conftest import auth_headers, requires_pg


class _FakeResult:
    def __init__(self, items):
        self._items = items

    def scalar_one_or_none(self):
        return self._items[0] if self._items else None

    def scalars(self):
        return self

    def all(self):
        return list(self._items)


@pytest.mark.scenario("RDA14")
@pytest.mark.asyncio
async def test_inspect_anchor_verifies_hash_labels_and_hides_storage_ref() -> None:
    """Req 15.1-15.5: verified quote, locator, OCR & tracked-change labels, no storage_ref."""
    text = "Clause 1: Standard term.\nClause 2: Proposed indemnity cap.\nClause 3: Deleted clause."
    raw = text.encode("utf-8")
    clause2 = b"Clause 2: Proposed indemnity cap."
    start = raw.index(clause2)
    end = start + len(clause2)
    qhash = hashlib.sha256(clause2).hexdigest()

    doc = PrivateDocument(
        id="doc_1", owner_user_id="u_1", matter_id="m_1", state="active", revision=1
    )
    version = PrivateDocumentVersion(
        id="ver_1",
        document_id="doc_1",
        owner_user_id="u_1",
        matter_id="m_1",
        storage_ref="gs://private-bucket/secret-object-name-123",
        sha256="a" * 64,
        size_bytes=1024,
        detected_type="docx",
        state="ready",
        retention_state="retained",
    )
    ext = ExtractionVersion(
        id="ext_1",
        document_version_id="ver_1",
        document_sha256="a" * 64,
        parser_version="docx-v1",
        ocr_version="ocr-v1",
        extraction_hash="b" * 64,
        status="partial",
        warnings=["ocr_text_unverified"],
        text_content=text,
        revision_map={
            "schema": 1,
            "revisions": [
                {
                    "id": "rev_1",
                    "kind": "insertion",
                    "block_ref": "p2",
                    "byte_start": start,
                    "byte_end": end,
                }
            ],
        },
    )
    anchor = PrivateDocumentAnchor(
        id="anc_1",
        owner_user_id="u_1",
        matter_id="m_1",
        extraction_version_id="ext_1",
        block_kind="paragraph",
        block_ref="p2",
        byte_start=start,
        byte_end=end,
        quote_hash=qhash,
        page=1,
        printed_page_label="1",
        valid=True,
    )
    reading = DocumentReadingVersion(
        id="rd_1",
        owner_user_id="u_1",
        matter_id="m_1",
        document_id="doc_1",
        document_version_id="ver_1",
        extraction_version_id="ext_1",
        client_request_id="cr1",
        request_hash="c" * 64,
        document_sha256="a" * 64,
        extraction_hash="b" * 64,
        revision_map_hash="d" * 64,
        view="as_authored",
        reading_hash="e" * 64,
        state="confirmed",
    )

    store = {
        (ExtractionVersion, "ext_1"): ext,
        (PrivateDocumentVersion, "ver_1"): version,
        (PrivateDocument, "doc_1"): doc,
    }
    exec_calls = [0]

    class _FakeSession:
        async def get(self, model, ident):
            return store.get((model, ident))

        async def execute(self, _stmt):
            idx = exec_calls[0]
            exec_calls[0] += 1
            if idx == 0:
                return _FakeResult([anchor])
            return _FakeResult([reading])

    result = await doc_svc.inspect_anchor(
        _FakeSession(), owner_user_id="u_1", matter_id="m_1", anchor_id="anc_1"
    )
    assert result["id"] == "anc_1"
    assert result["quote"] == "Clause 2: Proposed indemnity cap."
    assert result["quote_hash"] == qhash
    assert result["extraction_status"] == "partial"
    assert result["ocr_label"] == "ocr_text_unverified"
    assert result["reading_label"] == "proposed_insertion"
    assert result["reading_version_ids"] == ["rd_1"]
    assert result["locator"]["block_ref"] == "p2"
    assert result["locator"]["page"] == 1
    serialized = json.dumps(result)
    assert "secret-object-name-123" not in serialized
    assert "storage_ref" not in serialized

    # Hash mismatch -> DocumentNotFound (404).
    anchor.quote_hash = "0" * 64
    exec_calls[0] = 0
    with pytest.raises(doc_svc.DocumentNotFound):
        await doc_svc.inspect_anchor(
            _FakeSession(), owner_user_id="u_1", matter_id="m_1", anchor_id="anc_1"
        )

    # Tombstoned document -> DocumentNotFound (404).
    anchor.quote_hash = qhash
    doc.state = "tombstoned"
    exec_calls[0] = 0
    with pytest.raises(doc_svc.DocumentNotFound):
        await doc_svc.inspect_anchor(
            _FakeSession(), owner_user_id="u_1", matter_id="m_1", anchor_id="anc_1"
        )


@pytest.mark.asyncio
async def test_review_scope_and_anchor_http_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    """HTTP contract for POST/GET review-scopes and GET anchors/{id}."""
    app = create_app()

    class _DummySession:
        async def commit(self) -> None:
            return None

    async def _override_session():
        yield _DummySession()

    async def _override_principal():
        return Principal(user_id="u_owner", auth_subject="sub_owner", is_operator=False)

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_principal] = _override_principal

    fake_scope = ReviewScope(
        id="scope_1",
        owner_user_id="u_owner",
        matter_id="mat_1",
        document_version_ids=["ver_1"],
        reading_version_ids=["rd_1"],
        contract_set_version_id=None,
        objective="Check termination clause",
        missing_schedules=["Schedule B"],
        state="active",
        revision=1,
        created_at=datetime(2026, 11, 19, 0, 0, tzinfo=UTC),
    )

    async def _fake_create_scope(_session, **kwargs):
        if kwargs["document_version_ids"] == ["not_ready"]:
            raise doc_svc.DocumentRejected("version_not_ready")
        if kwargs["document_version_ids"] == ["too_big"]:
            raise doc_svc.DocumentRejected("review_page_limit")
        if kwargs["matter_id"] == "foreign":
            raise doc_svc.DocumentNotFound("missing")
        return fake_scope

    async def _fake_list_scopes(_session, *, owner_user_id, matter_id):
        if matter_id == "foreign":
            raise doc_svc.DocumentNotFound("missing")
        return [fake_scope]

    async def _fake_inspect_anchor(_session, *, owner_user_id, matter_id, anchor_id):
        if anchor_id != "anc_ok" or matter_id != "mat_1":
            raise doc_svc.DocumentNotFound("missing")
        return {
            "id": "anc_ok",
            "matter_id": "mat_1",
            "document_id": "doc_1",
            "document_version_id": "ver_1",
            "extraction_version_id": "ext_1",
            "reading_version_ids": ["rd_1"],
            "locator": {
                "block_kind": "paragraph",
                "block_ref": "p1",
                "page": 2,
                "printed_page_label": "2",
                "bbox": None,
                "byte_start": 0,
                "byte_end": 12,
            },
            "quote": "Sample quote",
            "quote_hash": hashlib.sha256(b"Sample quote").hexdigest(),
            "extraction_status": "complete",
            "ocr_label": None,
            "reading_label": "selected_text",
        }

    monkeypatch.setattr(doc_svc, "create_review_scope", _fake_create_scope)
    monkeypatch.setattr(doc_svc, "list_review_scopes", _fake_list_scopes)
    monkeypatch.setattr(doc_svc, "inspect_anchor", _fake_inspect_anchor)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 201 create review scope
        res = await client.post(
            "/v1/matters/mat_1/review-scopes",
            json={
                "client_request_id": "cr_scope_1",
                "document_version_ids": ["ver_1"],
                "reading_version_ids": ["rd_1"],
                "objective": "Check termination clause",
            },
        )
        assert res.status_code == 201
        body = res.json()
        assert body["review_scope"]["id"] == "scope_1"
        assert body["review_scope"]["missing_schedules"] == ["Schedule B"]

        # Hand-parsed validation error never echoes private text
        bad = await client.post(
            "/v1/matters/mat_1/review-scopes",
            json={
                "client_request_id": "",
                "document_version_ids": [],
                "objective": "SECRET_PRIVATE_OBJECTIVE_TEXT",
            },
        )
        assert bad.status_code == 422
        assert "SECRET_PRIVATE_OBJECTIVE_TEXT" not in bad.text

        # version_not_ready -> 409; review_page_limit -> 422; foreign -> 404
        not_ready = await client.post(
            "/v1/matters/mat_1/review-scopes",
            json={"client_request_id": "cr2", "document_version_ids": ["not_ready"]},
        )
        assert not_ready.status_code == 409
        assert not_ready.json()["code"] == "version_not_ready"

        too_big = await client.post(
            "/v1/matters/mat_1/review-scopes",
            json={"client_request_id": "cr3", "document_version_ids": ["too_big"]},
        )
        assert too_big.status_code == 422
        assert too_big.json()["code"] == "review_page_limit"

        foreign = await client.post(
            "/v1/matters/foreign/review-scopes",
            json={"client_request_id": "cr4", "document_version_ids": ["ver_1"]},
        )
        assert foreign.status_code == 404

        # List review scopes
        listed = await client.get("/v1/matters/mat_1/review-scopes")
        assert listed.status_code == 200
        assert [s["id"] for s in listed.json()["review_scopes"]] == ["scope_1"]

        # Inspect anchor: 200 for owner, 404 for guessed/wrong-matter anchor
        anc_ok = await client.get("/v1/matters/mat_1/anchors/anc_ok")
        assert anc_ok.status_code == 200
        assert anc_ok.json()["anchor"]["quote"] == "Sample quote"
        assert anc_ok.json()["anchor"]["reading_label"] == "selected_text"

        anc_missing = await client.get("/v1/matters/mat_1/anchors/guessed_id")
        assert anc_missing.status_code == 404
        anc_wrong_matter = await client.get("/v1/matters/other_mat/anchors/anc_ok")
        assert anc_wrong_matter.status_code == 404


@pytest.mark.scenario("RDA17")
@requires_pg
@pytest.mark.asyncio
async def test_pg_anchor_and_scope_owner_isolation_rda17(session: AsyncSession) -> None:
    """RDA17: foreign user guessing anchor or scope IDs gets indistinguishable 404."""
    u1 = User(auth_subject="doc-scope-u1", display_name="Owner")
    u2 = User(auth_subject="doc-scope-u2", display_name="Outsider")
    session.add_all([u1, u2])
    await session.flush()

    m1 = Inquiry(owner_user_id=u1.id, topic="Employment")
    session.add(m1)
    await session.flush()

    doc = PrivateDocument(owner_user_id=u1.id, matter_id=m1.id, state="active")
    session.add(doc)
    await session.flush()

    ver = PrivateDocumentVersion(
        document_id=doc.id,
        owner_user_id=u1.id,
        matter_id=m1.id,
        storage_ref="local/secret-file",
        sha256="1" * 64,
        size_bytes=512,
        detected_type="pdf",
        page_count=3,
        state="ready",
        retention_state="retained",
    )
    session.add(ver)
    await session.flush()

    quote = "Termination requires 30 days notice."
    ext = ExtractionVersion(
        owner_user_id=u1.id,
        matter_id=m1.id,
        document_version_id=ver.id,
        document_sha256="1" * 64,
        parser_version="pdf-v1",
        extraction_hash="2" * 64,
        status="complete",
        text_content=quote,
    )
    session.add(ext)
    await session.flush()

    anchor = PrivateDocumentAnchor(
        owner_user_id=u1.id,
        matter_id=m1.id,
        extraction_version_id=ext.id,
        block_kind="paragraph",
        block_ref="page1",
        byte_start=0,
        byte_end=len(quote.encode("utf-8")),
        quote_hash=hashlib.sha256(quote.encode("utf-8")).hexdigest(),
        page=1,
        valid=True,
    )
    session.add(anchor)
    await session.commit()

    app = create_app()

    async def _override():
        yield session

    app.dependency_overrides[get_session] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Owner creates scope and inspects anchor
        s_res = await client.post(
            f"/v1/matters/{m1.id}/review-scopes",
            headers=auth_headers("doc-scope-u1"),
            json={"client_request_id": "cr_pg_1", "document_version_ids": [ver.id]},
        )
        assert s_res.status_code == 201

        a_res = await client.get(
            f"/v1/matters/{m1.id}/anchors/{anchor.id}",
            headers=auth_headers("doc-scope-u1"),
        )
        assert a_res.status_code == 200
        assert a_res.json()["anchor"]["quote"] == quote

        # Outsider gets 404 on both
        assert (
            await client.get(
                f"/v1/matters/{m1.id}/anchors/{anchor.id}",
                headers=auth_headers("doc-scope-u2"),
            )
        ).status_code == 404
        assert (
            await client.post(
                f"/v1/matters/{m1.id}/review-scopes",
                headers=auth_headers("doc-scope-u2"),
                json={"client_request_id": "cr_pg_2", "document_version_ids": [ver.id]},
            )
        ).status_code == 404
