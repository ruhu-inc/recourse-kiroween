"""DOCX safety checks and text extraction using only the standard library.

The package is treated as hostile: macros, external relationships, embedded
objects, DTDs, encrypted entries, traversal names and decompression bombs are
rejected before any text is read. Text is returned verbatim; it is data.
"""
from __future__ import annotations

import hashlib
import io
import re
import unicodedata
import zipfile
import zlib
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET  # noqa: S405 (DOCTYPE/ENTITY rejected first)

from app.documents.settings import DocumentSettings

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
PARSER_VERSION = "stdlib-docx-1"


class DocxRejected(Exception):
    """Unsafe or unreadable DOCX; `code` is a stable, content-free reason."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class Block:
    kind: str  # paragraph | table_cell
    ref: str
    text: str
    byte_start: int = 0
    byte_end: int = 0

    @property
    def quote_hash(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


@dataclass
class DocxExtraction:
    blocks: list[Block]
    text: str
    has_tracked_changes: bool
    has_comments: bool
    warnings: list[str] = field(default_factory=list)
    partial: bool = False

    @property
    def extraction_hash(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


_DOCTYPE = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)
_REVISION_TAGS = {
    W + t for t in ("ins", "del", "moveFrom", "moveTo", "rPrChange", "pPrChange",
                    "sectPrChange", "tblPrChange", "numberingChange")
}
_SECONDARY = re.compile(r"^word/(footnotes|endnotes|header\d*|footer\d*)\.xml$")


def _check_container(zf: zipfile.ZipFile, compressed_size: int, s: DocumentSettings) -> None:
    infos = zf.infolist()
    if len(infos) > s.zip_max_entries:
        raise DocxRejected("docx_too_many_entries")
    total = 0
    names = set()
    for info in infos:
        name = info.filename
        if name.startswith("/") or ".." in name.split("/") or "\\" in name:
            raise DocxRejected("docx_unsafe_path")
        if info.flag_bits & 0x1:
            raise DocxRejected("docx_encrypted")
        if info.file_size > s.zip_max_entry_bytes:
            raise DocxRejected("docx_entry_too_large")
        total += info.file_size
        names.add(name.lower())
        low = name.lower()
        if "vbaproject" in low or "macrosheet" in low or low.endswith(".bin") and "vba" in low:
            raise DocxRejected("docx_macros")
        if low.startswith("word/embeddings/") or low.startswith("word/activex/"):
            raise DocxRejected("docx_active_content")
    if total > s.zip_max_total_bytes:
        raise DocxRejected("docx_expansion_too_large")
    if compressed_size > 0 and total / compressed_size > s.zip_max_ratio:
        raise DocxRejected("docx_expansion_ratio")
    if "[content_types].xml" not in names or "word/document.xml" not in names:
        raise DocxRejected("docx_not_wordprocessingml")


def _read(zf: zipfile.ZipFile, name: str, s: DocumentSettings) -> bytes:
    # Bounded read: headers can lie about size.
    try:
        with zf.open(name) as fh:
            data = fh.read(s.zip_max_entry_bytes + 1)
    except (zipfile.BadZipFile, zlib.error, RuntimeError, EOFError, KeyError) as exc:
        raise DocxRejected("docx_unreadable") from exc
    if len(data) > s.zip_max_entry_bytes:
        raise DocxRejected("docx_entry_too_large")
    return data


def _parse(data: bytes) -> ET.Element:
    if _DOCTYPE.search(data):
        raise DocxRejected("docx_dtd_forbidden")
    try:
        return ET.fromstring(data)  # noqa: S314 (DTD/ENTITY rejected above)
    except ET.ParseError as exc:
        raise DocxRejected("docx_unreadable") from exc


def _para_text(p: ET.Element) -> str:
    out: list[str] = []
    for el in p.iter():
        if el.tag == W + "t" and el.text:
            out.append(el.text)
        elif el.tag == W + "tab":
            out.append("\t")
        elif el.tag in (W + "br", W + "cr"):
            out.append("\n")
    return "".join(out)


def _inside_deletion(root: ET.Element) -> set[int]:
    """ids of w:t elements that live under w:del / w:moveFrom (none exist as w:t, but be safe)."""
    skip: set[int] = set()
    for tag in ("del", "moveFrom"):
        for d in root.iter(W + tag):
            for t in d.iter(W + "t"):
                skip.add(id(t))
    return skip


def extract_docx(data: bytes, s: DocumentSettings) -> DocxExtraction:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise DocxRejected("docx_unreadable") from exc
    with zf:
        _check_container(zf, len(data), s)
        for name in zf.namelist():
            low = name.lower()
            if low.endswith(".rels"):
                rels = _read(zf, name, s)
                if re.search(rb'TargetMode\s*=\s*["\']External', rels, re.IGNORECASE):
                    raise DocxRejected("docx_external_relationship")
            if low == "[content_types].xml":
                if b"macroenabled" in _read(zf, name, s).lower():
                    raise DocxRejected("docx_macros")
        root = _parse(_read(zf, "word/document.xml", s))
        names = set(zf.namelist())
        has_comments = "word/comments.xml" in names or any(
            True for _ in root.iter(W + "commentReference"))
        secondary = sorted(n for n in names if _SECONDARY.match(n))
        secondary_text = False
        for n in secondary:
            sec = _parse(_read(zf, n, s))
            if any((t.text or "").strip() for t in sec.iter(W + "t")):
                secondary_text = True

    has_tracked = any(el.tag in _REVISION_TAGS for el in root.iter())
    deleted = _inside_deletion(root)
    body = root.find(W + "body")
    if body is None:
        raise DocxRejected("docx_unreadable")

    blocks: list[Block] = []
    p_idx = 0
    t_idx = 0

    def add(kind: str, ref: str, text: str) -> None:
        text = unicodedata.normalize("NFC", text)
        if text.strip():
            blocks.append(Block(kind, ref, text))

    for child in body:
        if child.tag == W + "p":
            p_idx += 1
            add("paragraph", f"p{p_idx}", _para_text_skipping(child, deleted))
        elif child.tag == W + "tbl":
            t_idx += 1
            for r, row in enumerate(child.iter(W + "tr"), start=1):
                for c, cell in enumerate(row.findall(W + "tc"), start=1):
                    text = "\n".join(_para_text_skipping(p, deleted)
                                     for p in cell.iter(W + "p"))
                    add("table_cell", f"t{t_idx}r{r}c{c}", text)

    pieces: list[str] = []
    offset = 0
    for b in blocks:
        raw = b.text.encode("utf-8")
        b.byte_start = offset
        b.byte_end = offset + len(raw)
        pieces.append(b.text)
        offset = b.byte_end + 1  # one "\n" separator byte
    text = "\n".join(pieces)

    warnings = ["page_numbers_unavailable_for_docx"]
    partial = False
    if secondary_text:
        warnings.append("headers_footers_footnotes_endnotes_not_extracted")
        partial = True
    if has_tracked:
        warnings.append("tracked_changes_present")
    if has_comments:
        warnings.append("comments_present")
    return DocxExtraction(blocks, text, has_tracked, has_comments, warnings, partial)


def _para_text_skipping(p: ET.Element, deleted: set[int]) -> str:
    out: list[str] = []
    for el in p.iter():
        if el.tag == W + "t" and el.text and id(el) not in deleted:
            out.append(el.text)
        elif el.tag == W + "tab":
            out.append("\t")
        elif el.tag in (W + "br", W + "cr"):
            out.append("\n")
    return "".join(out)
