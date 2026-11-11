"""Bounded text-PDF extraction with pypdf (pure Python, no network, no rendering).

The reader never executes or follows anything in the file. Encrypted files and files
with active content (JavaScript, launch actions, embedded files, form submission) are
rejected. Pages without a text layer are reported as missing, never guessed.
"""
from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass, field
from typing import Any

from pypdf import PdfReader
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, NameObject

from app.documents.settings import DocumentSettings

PARSER_VERSION = "pypdf-6.1.3"
# Names that mark active content, as a dictionary key or as a name value:
# /Names << /JavaScript ... >>, /S /Launch, /Type /EmbeddedFile, and so on.
_ACTIVE_NAMES = frozenset({
    "/JavaScript", "/Launch", "/EmbeddedFile", "/EmbeddedFiles", "/SubmitForm",
    "/ImportData", "/RichMedia",
})
# Objects inspected before giving up. Far above any file within the size and
# page limits; reaching it means the structure itself is abnormal.
_MAX_OBJECTS = 500_000


class PdfRejected(Exception):
    """Unsafe or unreadable PDF; `code` is a stable, content-free reason."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class PdfBlock:
    page: int
    byte_start: int
    byte_end: int
    quote_hash: str


@dataclass
class PdfExtraction:
    text: str
    page_count: int
    blocks: list[PdfBlock] = field(default_factory=list)
    missing_pages: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def partial(self) -> bool:
        return bool(self.missing_pages)


def _has_active_content(reader: PdfReader) -> bool:
    """Look for active content in the document's own structure.

    Every dictionary reachable from the trailer is inspected, including those
    stored in compressed object streams. Stream data is never read: it is page
    drawing instructions, fonts and images, where the same byte sequences occur
    by chance (a raw-byte search rejected about one ordinary PDF in twenty per
    megabyte) and can never be an action a viewer would run.
    """
    seen: set[tuple[int, int]] = set()
    pending: list[Any] = [reader.trailer]
    inspected = 0
    while pending:
        item = pending.pop()
        if isinstance(item, IndirectObject):
            ref = (item.idnum, item.generation)
            if ref in seen:
                continue
            seen.add(ref)
            try:
                item = item.get_object()
            except Exception:  # noqa: BLE001, S112 - an unreadable object holds nothing runnable
                continue
        inspected += 1
        if inspected > _MAX_OBJECTS:
            raise PdfRejected("pdf_unreadable")
        if isinstance(item, DictionaryObject):
            # dict.items gives the stored references; indexing would resolve them.
            entries = list(dict.items(item))
            keys = {key for key, _ in entries}
            if keys & _ACTIVE_NAMES:
                return True
            # /JS is also an ordinary resource name; it is script only in an action.
            if "/JS" in keys and ("/S" in keys or item.get("/Type") == "/Action"):
                return True
            for _, value in entries:
                if isinstance(value, NameObject):
                    if value in _ACTIVE_NAMES:
                        return True
                elif isinstance(value, IndirectObject | DictionaryObject | ArrayObject):
                    pending.append(value)
        elif isinstance(item, ArrayObject):
            for value in list.__iter__(item):
                if isinstance(value, NameObject):
                    if value in _ACTIVE_NAMES:
                        return True
                elif isinstance(value, IndirectObject | DictionaryObject | ArrayObject):
                    pending.append(value)
    return False


def extract_pdf(data: bytes, s: DocumentSettings) -> PdfExtraction:
    if not data.lstrip()[:5] == b"%PDF-":
        raise PdfRejected("pdf_unreadable")
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise PdfRejected("pdf_encrypted")
        if _has_active_content(reader):
            raise PdfRejected("pdf_active_content")
        count = len(reader.pages)
    except PdfRejected:
        raise
    except Exception as exc:  # noqa: BLE001 - parser errors carry file content
        raise PdfRejected("pdf_unreadable") from exc
    if count < 1:
        raise PdfRejected("pdf_unreadable")
    if count > s.max_pages_per_file:
        raise PdfRejected("pdf_too_many_pages")

    parts: list[str] = []
    blocks: list[PdfBlock] = []
    missing: list[int] = []
    cursor = 0
    for number in range(1, count + 1):
        try:
            page_text = (reader.pages[number - 1].extract_text() or "").strip()
        except Exception:  # noqa: BLE001
            page_text = ""
        if not page_text:
            missing.append(number)
            continue
        raw = page_text.encode("utf-8")
        if parts:
            cursor += len(b"\n\n")
        blocks.append(PdfBlock(
            page=number, byte_start=cursor, byte_end=cursor + len(raw),
            quote_hash=hashlib.sha256(raw).hexdigest()))
        cursor += len(raw)
        parts.append(page_text)
    warnings = ["pdf_text_layer_unverified"]
    if missing:
        warnings.append("pages_without_text_layer_need_ocr")
    return PdfExtraction(
        text="\n\n".join(parts), page_count=count, blocks=blocks, missing_pages=missing,
        warnings=warnings)
