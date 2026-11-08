"""DOCX safety and extraction (no database)."""
import zipfile

import pytest

from app.documents.docx import DocxRejected, extract_docx
from app.documents.settings import DocumentSettings
from tests.documents_helpers import docx_bytes, para

S = DocumentSettings()


def _reject(data: bytes, code: str, s: DocumentSettings = S) -> None:
    with pytest.raises(DocxRejected) as exc:
        extract_docx(data, s)
    assert exc.value.code == code


def test_plain_docx_extracts_with_anchor_byte_ranges():
    ex = extract_docx(docx_bytes(para("Héllo") + para("世界 clause 2")), S)
    assert [b.ref for b in ex.blocks] == ["p1", "p2"]
    raw = ex.text.encode("utf-8")
    for b in ex.blocks:
        assert raw[b.byte_start:b.byte_end].decode("utf-8") == b.text
    assert ex.blocks[1].byte_start == len("Héllo".encode()) + 1
    assert not ex.has_tracked_changes and not ex.partial


def test_table_cells_get_cell_anchors():
    tbl = ('<w:tbl><w:tr><w:tc><w:p><w:r><w:t>A1</w:t></w:r></w:p></w:tc>'
           '<w:tc><w:p><w:r><w:t>B1</w:t></w:r></w:p></w:tc></w:tr></w:tbl>')
    ex = extract_docx(docx_bytes(tbl), S)
    assert [(b.kind, b.ref) for b in ex.blocks] == [
        ("table_cell", "t1r1c1"), ("table_cell", "t1r1c2")]


def test_macros_rejected():
    _reject(docx_bytes(para("x"), extra={"word/vbaProject.bin": b"\x00"}), "docx_macros")
    ct = ('<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.ms-word.'
          'document.macroEnabled.main+xml"/></Types>')
    _reject(docx_bytes(para("x"), content_types=ct), "docx_macros")


def test_external_relationship_rejected():
    rels = ('<Relationships xmlns="x"><Relationship Id="r1" Type="t" '
            'Target="http://evil.example/a" TargetMode="External"/></Relationships>')
    _reject(docx_bytes(para("x"), extra={"word/_rels/document.xml.rels": rels}),
            "docx_external_relationship")


def test_embedded_objects_rejected():
    _reject(docx_bytes(para("x"), extra={"word/embeddings/o.bin": b"1"}),
            "docx_active_content")


def test_decompression_bomb_rejected_by_ratio_and_size():
    bomb = docx_bytes(para("x"), extra={"word/junk.xml": b"0" * 20_000_000})
    _reject(bomb, "docx_expansion_ratio")
    small = DocumentSettings(zip_max_entry_bytes=1000)
    _reject(docx_bytes(para("x" * 5000)), "docx_entry_too_large", small)


def test_too_many_entries_rejected():
    extras = {f"word/f{i}.xml": "<a/>" for i in range(30)}
    _reject(docx_bytes(para("x"), extra=extras), "docx_too_many_entries",
            DocumentSettings(zip_max_entries=10))


def test_path_traversal_rejected():
    _reject(docx_bytes(para("x"), extra={"../evil.xml": "<a/>"}), "docx_unsafe_path")


def test_dtd_rejected():
    import io

    from tests.documents_helpers import CT, NS
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", CT)
        zf.writestr("word/document.xml",
                    f'<!DOCTYPE d [<!ENTITY e "boom">]><w:document {NS}><w:body/></w:document>')
    _reject(buf.getvalue(), "docx_dtd_forbidden")


def test_not_a_zip_and_not_wordprocessingml():
    _reject(b"PK\x03\x04garbage", "docx_unreadable")


def test_tracked_changes_and_comments_detected():
    body = ('<w:p><w:ins w:id="1"><w:r><w:t>added</w:t></w:r></w:ins>'
            '<w:del w:id="2"><w:r><w:delText>gone</w:delText></w:r></w:del></w:p>')
    ex = extract_docx(docx_bytes(body), S)
    assert ex.has_tracked_changes and "gone" not in ex.text and "added" in ex.text
    ex2 = extract_docx(docx_bytes(para("x"), extra={"word/comments.xml": "<w:comments " +
                                                    'xmlns:w="urn:w"/>'}), S)
    assert ex2.has_comments


def test_footnotes_make_extraction_partial():
    fn = ('<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/'
          'main"><w:footnote><w:p><w:r><w:t>note</w:t></w:r></w:p></w:footnote></w:footnotes>')
    ex = extract_docx(docx_bytes(para("x"), extra={"word/footnotes.xml": fn}), S)
    assert ex.partial
    assert "headers_footers_footnotes_endnotes_not_extracted" in ex.warnings
