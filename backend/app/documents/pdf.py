"""Bounded text-PDF extraction with pypdf (pure Python, no network, no rendering).

The reader never executes or follows anything in the file. Encrypted files and files
with active content (JavaScript, launch actions, embedded files, form submission) are
rejected. Pages without a text layer are reported as missing, never guessed.
"""
from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field

from pypdf import PdfReader

from app.documents.settings import DocumentSettings

PARSER_VERSION = "pypdf-6.1.3"
_ACTIVE = re.compile(
    rb"/(?:JavaScript|JS|Launch|EmbeddedFile|EmbeddedFiles|SubmitForm|ImportData|RichMedia)\b"
)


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


def extract_pdf(data: bytes, s: DocumentSettings) -> PdfExtraction:
    if not data.lstrip()[:5] == b"%PDF-":
        raise PdfRejected("pdf_unreadable")
    if _ACTIVE.search(data):
        raise PdfRejected("pdf_active_content")
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise PdfRejected("pdf_encrypted")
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
