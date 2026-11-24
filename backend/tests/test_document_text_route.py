"""The owner's document text for the review screen: found points located by
character offsets, tampered quotes dropped, and the same indistinguishable 404
as anchor inspection for anyone else or an unreadable version."""
from __future__ import annotations

import hashlib

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.main import create_app
from app.models.documents import (
    ExtractionVersion,
    PrivateDocument,
    PrivateDocumentAnchor,
    PrivateDocumentVersion,
)
from app.models.identity import User
from app.models.inquiry import Inquiry
from tests.conftest import auth_headers, requires_pg


def _anchor(owner: str, matter: str, ext: str, raw: bytes, part: bytes, *, tamper: bool = False):
    start = raw.index(part)
    return PrivateDocumentAnchor(
        owner_user_id=owner, matter_id=matter, extraction_version_id=ext,
        block_kind="paragraph", block_ref=f"p{start}", byte_start=start,
        byte_end=start + len(part),
        quote_hash=hashlib.sha256(b"x" + part if tamper else part).hexdigest(),
        page=1, valid=True,
    )


@requires_pg
@pytest.mark.asyncio
async def test_document_text_locates_found_points_for_the_owner_only(session: AsyncSession) -> None:
    owner = User(auth_subject="doc-text-owner", display_name="Owner")
    other = User(auth_subject="doc-text-other", display_name="Outsider")
    session.add_all([owner, other])
    await session.flush()
    matter = Inquiry(owner_user_id=owner.id, topic="Tenancy")
    session.add(matter)
    await session.flush()
    doc = PrivateDocument(owner_user_id=owner.id, matter_id=matter.id, state="active")
    session.add(doc)
    await session.flush()
    old = PrivateDocumentVersion(
        document_id=doc.id, owner_user_id=owner.id, matter_id=matter.id,
        storage_ref="local/old", sha256="0" * 64, size_bytes=10, detected_type="pdf",
        state="ready", retention_state="retained", superseded=True)
    ver = PrivateDocumentVersion(
        document_id=doc.id, owner_user_id=owner.id, matter_id=matter.id,
        storage_ref="local/secret-object", sha256="1" * 64, size_bytes=512,
        detected_type="pdf", page_count=2, state="ready", retention_state="retained")
    session.add_all([old, ver])
    await session.flush()
    # Non-ASCII before the points, so byte and character offsets differ.
    text = "Café lease — signed.\nThe deposit is £1,450.\nRent is due monthly."
    raw = text.encode("utf-8")
    ext = ExtractionVersion(
        owner_user_id=owner.id, matter_id=matter.id, document_version_id=ver.id,
        document_sha256="1" * 64, parser_version="pdf-v1", extraction_hash="2" * 64,
        status="complete", text_content=text)
    session.add(ext)
    await session.flush()
    good = _anchor(owner.id, matter.id, ext.id, raw, "The deposit is £1,450.".encode())
    bad = _anchor(owner.id, matter.id, ext.id, raw, b"Rent is due monthly.", tamper=True)
    session.add_all([good, bad])
    await session.commit()

    app = create_app()

    async def _override():
        yield session

    app.dependency_overrides[get_session] = _override
    url = f"/v1/matters/{matter.id}/documents/{doc.id}/text"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get(url, headers=auth_headers("doc-text-owner"))
        assert res.status_code == 200
        body = res.json()
        assert body["version_id"] == ver.id
        assert body["text"] == text
        assert body["truncated"] is False
        assert "storage_ref" not in res.text and "secret-object" not in res.text
        # Only the anchor whose quote still matches, by character offsets.
        assert [a["anchor_id"] for a in body["anchors"]] == [good.id]
        a = body["anchors"][0]
        assert text[a["start"]:a["end"]] == "The deposit is £1,450."
        assert a["in_text"] is True

        assert (await client.get(url, headers=auth_headers("doc-text-other"))).status_code == 404

        # A version that is not readable yet has no text to review.
        ver.state = "scanning"
        await session.commit()
        assert (await client.get(url, headers=auth_headers("doc-text-owner"))).status_code == 404
