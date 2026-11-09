"""Test doubles and DOCX builders for document tests (doubles live in tests only)."""
from __future__ import annotations

import io
import zipfile

from app.documents.interfaces import OcrPage, OcrResult, ScanResult

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
CT = ('<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
      'content-types"><Default Extension="xml" ContentType="application/xml"/></Types>')


def docx_bytes(
    body: str, *, extra: dict[str, bytes | str] | None = None,
    content_types: str = CT, compress: int = zipfile.ZIP_DEFLATED,
) -> bytes:
    buf = io.BytesIO()
    doc = f'<?xml version="1.0"?><w:document {NS}><w:body>{body}</w:body></w:document>'
    with zipfile.ZipFile(buf, "w", compress) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("word/document.xml", doc)
        for name, data in (extra or {}).items():
            zf.writestr(name, data)
    return buf.getvalue()


def para(text: str) -> str:
    return f'<w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


class MemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    async def put(self, ref: str, data: bytes) -> None:
        self.objects[ref] = data

    async def get(self, ref: str) -> bytes:
        return self.objects[ref]

    async def delete(self, ref: str) -> None:
        self.objects.pop(ref, None)


class FakeScanner:
    def __init__(self, verdict: str = "clean", result_id: str = "scan-1") -> None:
        self.verdict = verdict
        self.result_id = result_id
        self.calls = 0

    async def scan(self, data: bytes) -> ScanResult:
        self.calls += 1
        return ScanResult(self.result_id, self.verdict)


class FakeOcr:
    async def recognize(self, data: bytes, mime: str) -> OcrResult:
        return OcrResult("fake-ocr-1", "en", [OcrPage("scanned text", [0, 0, 1, 1])])


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
PDF = b"%PDF-1.7\n%fake\n"


def pdf_bytes(pages: list[str | None], *, extra_catalog: bytes = b"") -> bytes:
    """A minimal text PDF. A None page has no text layer (like a scanned page)."""
    objects: list[bytes] = []
    kids = " ".join(f"{3 + i * 2} 0 R" for i in range(len(pages)))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R " + extra_catalog + b">>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    for i, text in enumerate(pages):
        content_ref = 4 + i * 2
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Contents {content_ref} 0 R "
            f"/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
            f">> >> >> >>".encode())
        stream = b"" if text is None else f"BT /F1 12 Tf 20 200 Td ({text}) Tj ET".encode()
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, xref,
    )
    return bytes(out)
