"""Document loader and stdlib OOXML `.docx` reader/writer for Harvey LAB tasks.

Reads Harvey LAB `documents/` (`.txt`, `.md`, `.json`, `.csv`, `.pdf` via `pypdf`
when installed, and `.docx` via stdlib `zipfile` + `xml.etree.ElementTree`).
For `.docx` files, preserves tracked insertions (`<w:ins>`), tracked deletions
(`<w:del>`), and Word comments (`word/comments.xml`) clearly marked in text,
and enforces strict ZIP/DTD safety limits before XML parsing.

Also provides `write_deliverable_docx` using only the Python standard library so
Recourse can emit valid OOXML `.docx` deliverables without external dependencies.
"""
from __future__ import annotations

import csv
import email
import email.policy
import hashlib
import io
import json
import re
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET  # noqa: S405 (DTD/ENTITY rejected before parsing)
from xml.sax.saxutils import escape as xml_escape

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{W_NS}}}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
XML_NS = "http://www.w3.org/XML/1998/namespace"

_MAX_ZIP_ENTRIES = 500
_MAX_ENTRY_BYTES = 15 * 1024 * 1024
_MAX_TOTAL_BYTES = 50 * 1024 * 1024
_MAX_EXPANSION_RATIO = 100.0

_XML_INVALID_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f]")

SUPPORTED_TEXT_EXTENSIONS = frozenset({".txt", ".md", ".markdown", ".json", ".csv", ".eml"})
SUPPORTED_EXTENSIONS = SUPPORTED_TEXT_EXTENSIONS | frozenset({".docx", ".xlsx", ".pdf"})


class LabDocumentError(ValueError):
    """Raised when a Harvey LAB document or OOXML package is unsafe or unreadable."""


@dataclass(frozen=True)
class LoadedDocument:
    """In-memory representation of a Harvey LAB matter document."""

    relative_path: str
    format: str
    content: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True)
class _WordComment:
    comment_id: str
    author: str
    date: str
    text: str

    def format_tag(self) -> str:
        meta_parts: list[str] = []
        if self.author:
            meta_parts.append(f"author={self.author}")
        if self.date:
            meta_parts.append(f"date={self.date}")
        meta = f" ({', '.join(meta_parts)})" if meta_parts else ""
        return f"[COMMENT #{self.comment_id}{meta}: {self.text}]"


class _RejectDtdTreeBuilder(ET.TreeBuilder):
    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise LabDocumentError("docx_dtd_forbidden")


def _parse_xml_safe(data: bytes) -> ET.Element:
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise LabDocumentError("docx_dtd_forbidden")
    try:
        parser = ET.XMLParser(target=_RejectDtdTreeBuilder())  # noqa: S314
        return ET.fromstring(data, parser=parser)  # noqa: S314
    except (ET.ParseError, ValueError, LookupError) as exc:
        raise LabDocumentError(f"docx_xml_unreadable: {exc}") from exc


def _check_docx_container(
    zf: zipfile.ZipFile,
    compressed_size: int,
    *,
    required_entry: str = "word/document.xml",
) -> None:
    infos = zf.infolist()
    if len(infos) > _MAX_ZIP_ENTRIES:
        raise LabDocumentError("docx_too_many_entries")
    total = 0
    names_lower: set[str] = set()
    for info in infos:
        name = info.filename
        if name.startswith("/") or ".." in name.split("/") or "\\" in name:
            raise LabDocumentError("docx_unsafe_path")
        if info.flag_bits & 0x1:
            raise LabDocumentError("docx_encrypted")
        if info.file_size > _MAX_ENTRY_BYTES:
            raise LabDocumentError("docx_entry_too_large")
        total += info.file_size
        low = name.lower()
        names_lower.add(low)
        if "vbaproject" in low or "macrosheet" in low:
            raise LabDocumentError("docx_macros_forbidden")
    if total > _MAX_TOTAL_BYTES:
        raise LabDocumentError("docx_expansion_too_large")
    if compressed_size > 0 and total / compressed_size > _MAX_EXPANSION_RATIO:
        raise LabDocumentError("docx_expansion_ratio")
    if "[content_types].xml" not in names_lower or required_entry not in names_lower:
        raise LabDocumentError("ooxml_missing_required_entry")


def _read_zip_entry(zf: zipfile.ZipFile, member: str) -> bytes:
    try:
        with zf.open(member) as fh:
            data = fh.read(_MAX_ENTRY_BYTES + 1)
    except (zipfile.BadZipFile, zlib.error, RuntimeError, EOFError, KeyError) as exc:
        raise LabDocumentError(f"docx_member_unreadable: {member}") from exc
    if len(data) > _MAX_ENTRY_BYTES:
        raise LabDocumentError("docx_entry_too_large")
    return data


def _extract_plain_run_text(element: ET.Element, *, include_del_text: bool = False) -> str:
    parts: list[str] = []
    for node in element.iter():
        if node.tag == W + "t" and node.text:
            parts.append(node.text)
        elif include_del_text and node.tag == W + "delText" and node.text:
            parts.append(node.text)
        elif node.tag == W + "tab":
            parts.append("\t")
        elif node.tag in (W + "br", W + "cr"):
            parts.append("\n")
    return "".join(parts)


def _parse_comments(zf: zipfile.ZipFile) -> dict[str, _WordComment]:
    names = set(zf.namelist())
    if "word/comments.xml" not in names:
        return {}
    root = _parse_xml_safe(_read_zip_entry(zf, "word/comments.xml"))
    comments: dict[str, _WordComment] = {}
    for comment_el in root.findall(W + "comment"):
        cid = (comment_el.attrib.get(W + "id") or "").strip()
        if not cid:
            continue
        author = (comment_el.attrib.get(W + "author") or "").strip()
        date = (comment_el.attrib.get(W + "date") or "").strip()
        paras = [
            _extract_plain_run_text(p).strip()
            for p in comment_el.findall(W + "p")
        ]
        body = " ".join(p for p in paras if p)
        if not body:
            body = _extract_plain_run_text(comment_el).strip()
        comments[cid] = _WordComment(comment_id=cid, author=author, date=date, text=body)
    return comments


def _iter_block_children(parent: ET.Element, wanted: frozenset[str]) -> Iterator[ET.Element]:
    for child in parent:
        if child.tag in wanted:
            yield child
        elif child.tag == W + "sdt":
            content = child.find(W + "sdtContent")
            if content is not None:
                yield from _iter_block_children(content, wanted)
        elif child.tag in (W + "customXml", W + "sdtContent"):
            yield from _iter_block_children(child, wanted)
        elif child.tag == MC + "AlternateContent":
            choice = child.find(MC + "Choice")
            fallback = child.find(MC + "Fallback")
            branch = choice if choice is not None else fallback
            if branch is not None:
                yield from _iter_block_children(branch, wanted)


def _format_revision_marker(kind: str, element: ET.Element, text: str) -> str:
    author = (element.attrib.get(W + "author") or "").strip()
    date = (element.attrib.get(W + "date") or "").strip()
    meta_parts: list[str] = []
    if author:
        meta_parts.append(f"author={author}")
    if date:
        meta_parts.append(f"date={date}")
    meta = f" ({', '.join(meta_parts)})" if meta_parts else ""
    return f"[{kind}{meta}: {text}]"


def _render_inline_nodes(
    element: ET.Element,
    comments: dict[str, _WordComment],
    emitted_comments: set[str],
    out: list[str],
) -> None:
    for child in element:
        tag = child.tag
        if tag == W + "ins":
            inserted = _extract_plain_run_text(child, include_del_text=False)
            if inserted:
                out.append(_format_revision_marker("INSERTED", child, inserted))
            # Also capture any commentReference nested inside an insertion.
            for ref in child.iter(W + "commentReference"):
                cid = (ref.attrib.get(W + "id") or "").strip()
                if cid and cid in comments and cid not in emitted_comments:
                    emitted_comments.add(cid)
                    out.append(f" {comments[cid].format_tag()}")
        elif tag == W + "del":
            deleted = _extract_plain_run_text(child, include_del_text=True)
            if deleted:
                out.append(_format_revision_marker("DELETED", child, deleted))
        elif tag == W + "r":
            for r_child in child:
                if r_child.tag == W + "t" and r_child.text:
                    out.append(r_child.text)
                elif r_child.tag == W + "delText" and r_child.text:
                    out.append(r_child.text)
                elif r_child.tag == W + "tab":
                    out.append("\t")
                elif r_child.tag in (W + "br", W + "cr"):
                    out.append("\n")
                elif r_child.tag == W + "commentReference":
                    cid = (r_child.attrib.get(W + "id") or "").strip()
                    if cid and cid in comments and cid not in emitted_comments:
                        emitted_comments.add(cid)
                        out.append(f" {comments[cid].format_tag()}")
        elif tag == W + "commentReference":
            cid = (child.attrib.get(W + "id") or "").strip()
            if cid and cid in comments and cid not in emitted_comments:
                emitted_comments.add(cid)
                out.append(f" {comments[cid].format_tag()}")
        elif tag == W + "commentRangeEnd":
            cid = (child.attrib.get(W + "id") or "").strip()
            if cid and cid in comments and cid not in emitted_comments:
                emitted_comments.add(cid)
                out.append(f" {comments[cid].format_tag()}")
        elif tag in (W + "hyperlink", W + "smartTag", W + "sdt", W + "sdtContent", W + "customXml"):
            _render_inline_nodes(child, comments, emitted_comments, out)


def _render_paragraph(
    para: ET.Element,
    comments: dict[str, _WordComment],
    emitted_comments: set[str],
) -> str:
    out: list[str] = []
    _render_inline_nodes(para, comments, emitted_comments, out)
    return "".join(out).strip()


def _render_table(
    table: ET.Element,
    comments: dict[str, _WordComment],
    emitted_comments: set[str],
) -> list[str]:
    rows_out: list[str] = []
    for row in _iter_block_children(table, frozenset({W + "tr"})):
        cells: list[str] = []
        for cell in _iter_block_children(row, frozenset({W + "tc"})):
            cell_parts = [
                _render_paragraph(p, comments, emitted_comments)
                for p in _iter_block_children(cell, frozenset({W + "p"}))
            ]
            cell_text = " ".join(part for part in cell_parts if part)
            cells.append(cell_text)
        if any(cells):
            rows_out.append(" | ".join(cells))
    return rows_out


def read_docx_with_markup(source: Path | bytes) -> str:
    """Extract text from a `.docx` file preserving `<w:ins>`, `<w:del>`, and Word comments."""
    raw = source.read_bytes() if isinstance(source, Path) else source
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise LabDocumentError("docx_invalid_zip") from exc

    with zf:
        _check_docx_container(zf, len(raw))
        comments = _parse_comments(zf)
        doc_root = _parse_xml_safe(_read_zip_entry(zf, "word/document.xml"))
        body = doc_root.find(W + "body")
        if body is None:
            raise LabDocumentError("docx_missing_body")

        lines: list[str] = []
        emitted_comments: set[str] = set()
        for block in _iter_block_children(body, frozenset({W + "p", W + "tbl"})):
            if block.tag == W + "p":
                text = _render_paragraph(block, comments, emitted_comments)
                if text:
                    lines.append(text)
            elif block.tag == W + "tbl":
                lines.extend(_render_table(block, comments, emitted_comments))

        remaining = [
            comment
            for cid, comment in comments.items()
            if cid not in emitted_comments
        ]
        if remaining:
            lines.append("")
            lines.append("[WORD COMMENTS]")
            for comment in remaining:
                lines.append(comment.format_tag())

    return "\n".join(lines).strip()


def _sanitize_xml_text(value: str) -> str:
    return _XML_INVALID_CHARS_RE.sub("", value)


def _docx_paragraph_xml(text: str, *, style: str | None = None) -> str:
    clean = _sanitize_xml_text(text)
    style_xml = f'<w:pPr><w:pStyle w:val="{xml_escape(style)}"/></w:pPr>' if style else ""
    lines = clean.split("\n")
    runs: list[str] = []
    for idx, segment in enumerate(lines):
        if idx > 0:
            runs.append("<w:r><w:br/></w:r>")
        runs.append(f'<w:r><w:t xml:space="preserve">{xml_escape(segment)}</w:t></w:r>')
    return f"<w:p>{style_xml}{''.join(runs)}</w:p>"


def write_deliverable_docx(
    path: Path,
    content: str,
    *,
    title: str | None = None,
) -> Path:
    """Write a valid OOXML `.docx` file using only the Python standard library."""
    path.parent.mkdir(parents=True, exist_ok=True)
    paragraphs: list[str] = []
    if title and title.strip():
        paragraphs.append(_docx_paragraph_xml(title.strip(), style="Heading1"))

    for raw_line in content.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        stripped = raw_line.strip()
        if not stripped:
            continue
        if stripped.startswith("### "):
            paragraphs.append(_docx_paragraph_xml(stripped[4:].strip(), style="Heading3"))
        elif stripped.startswith("## "):
            paragraphs.append(_docx_paragraph_xml(stripped[3:].strip(), style="Heading2"))
        elif stripped.startswith("# "):
            paragraphs.append(_docx_paragraph_xml(stripped[2:].strip(), style="Heading1"))
        elif stripped.startswith(("- ", "* ")):
            paragraphs.append(_docx_paragraph_xml(f"• {stripped[2:].strip()}"))
        else:
            paragraphs.append(_docx_paragraph_xml(raw_line))

    if not paragraphs:
        paragraphs.append(_docx_paragraph_xml(""))

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W_NS}">'
        f"<w:body>{''.join(paragraphs)}<w:sectPr/></w:body>"
        "</w:document>"
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:styles xmlns:w="{W_NS}">'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:name w:val="Normal"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading1">'
        '<w:name w:val="heading 1"/><w:rPr><w:b/><w:sz w:val="32"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading2">'
        '<w:name w:val="heading 2"/><w:rPr><w:b/><w:sz w:val="26"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading3">'
        '<w:name w:val="heading 3"/><w:rPr><w:b/><w:sz w:val="22"/></w:rPr></w:style>'
        "</w:styles>"
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.'
        'wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.'
        'wordprocessingml.styles+xml"/>'
        "</Types>"
    )
    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    doc_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/>'
        "</Relationships>"
    )

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels_xml.encode("utf-8"))
        zf.writestr("word/_rels/document.xml.rels", doc_rels_xml.encode("utf-8"))
        zf.writestr("word/styles.xml", styles_xml.encode("utf-8"))
        zf.writestr("word/document.xml", document_xml.encode("utf-8"))
    return path


def _read_pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - pypdf is in project dependencies
        raise LabDocumentError("pypdf_not_installed") from exc

    try:
        reader = PdfReader(str(path))
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
    except Exception as exc:
        raise LabDocumentError(f"pdf_unreadable: {exc}") from exc
    return "\n\n".join(text for text in pages if text).strip()


def _read_csv_text(path: Path) -> str:
    raw = path.read_text(encoding="utf-8", errors="replace")
    reader = csv.reader(io.StringIO(raw))
    lines = [
        " | ".join(cell.strip() for cell in row)
        for row in reader
        if any(cell.strip() for cell in row)
    ]
    return "\n".join(lines).strip()


def _read_json_text(path: Path) -> str:
    raw = path.read_text(encoding="utf-8", errors="replace")
    try:
        parsed = json.loads(raw)
        return json.dumps(parsed, indent=2, sort_keys=True, ensure_ascii=False)
    except json.JSONDecodeError:
        return raw.strip()


def _read_eml_text(path: Path) -> str:
    """Parse an RFC-822 `.eml` thread safely using stdlib `email`."""
    raw = path.read_bytes()
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    headers: list[str] = []
    for key in ("From", "To", "Cc", "Date", "Subject"):
        val = msg.get(key)
        if val:
            headers.append(f"{key}: {str(val).strip()}")
    parts: list[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_disposition() == "attachment":
                continue
            ctype = part.get_content_type()
            if ctype == "text/plain":
                text = part.get_content()
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
    else:
        body = msg.get_content()
        if isinstance(body, str) and body.strip():
            parts.append(body.strip())
    if not parts:
        return raw.decode("utf-8", errors="replace").strip()
    return ("\n".join(headers) + "\n\n" + "\n\n".join(parts)).strip()


def _read_xlsx_text(path: Path) -> str:
    """Extract sheet tables from an `.xlsx` workbook safely using stdlib OOXML parsing."""
    raw = path.read_bytes()
    if len(raw) > _MAX_TOTAL_BYTES:
        raise LabDocumentError("xlsx_too_large")
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise LabDocumentError("xlsx_invalid_zip") from exc

    ss_ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zf:
        _check_docx_container(zf, len(raw), required_entry="xl/workbook.xml")
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            sst_root = _parse_xml_safe(_read_zip_entry(zf, "xl/sharedStrings.xml"))
            for si in sst_root.findall(f"{ss_ns}si"):
                pieces = [t.text or "" for t in si.iter(f"{ss_ns}t")]
                shared_strings.append("".join(pieces))

        sheet_names: list[str] = []
        if "xl/workbook.xml" in zf.namelist():
            wb_root = _parse_xml_safe(_read_zip_entry(zf, "xl/workbook.xml"))
            for sheet in wb_root.iter(f"{ss_ns}sheet"):
                sheet_names.append(sheet.attrib.get("name", ""))

        worksheet_entries = sorted(
            n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
        )
        sections: list[str] = []
        for idx, entry in enumerate(worksheet_entries):
            ws_root = _parse_xml_safe(_read_zip_entry(zf, entry))
            title = (
                sheet_names[idx]
                if idx < len(sheet_names) and sheet_names[idx]
                else Path(entry).stem
            )
            rows_out: list[str] = [f"### Sheet: {title}"]
            for row in ws_root.iter(f"{ss_ns}row"):
                cells: list[str] = []
                for cell in row.findall(f"{ss_ns}c"):
                    ctype = cell.attrib.get("t", "")
                    val_el = cell.find(f"{ss_ns}v")
                    inline_el = cell.find(f"{ss_ns}is")
                    text_val = ""
                    if ctype == "s" and val_el is not None and val_el.text:
                        try:
                            text_val = shared_strings[int(val_el.text)]
                        except (ValueError, IndexError):
                            text_val = val_el.text
                    elif ctype == "inlineStr" and inline_el is not None:
                        text_val = "".join(t.text or "" for t in inline_el.iter(f"{ss_ns}t"))
                    elif val_el is not None and val_el.text is not None:
                        text_val = val_el.text
                    cells.append(text_val.strip())
                if any(cells):
                    rows_out.append(" | ".join(cells))
            if len(rows_out) > 1:
                sections.append("\n".join(rows_out))
    return "\n\n".join(sections).strip()


def read_deliverable_text(path: Path) -> str:
    """Read a deliverable or source file as plain text (preserving `.docx` redlines/comments)."""
    if not path.is_file():
        raise FileNotFoundError(str(path))
    suffix = path.suffix.lower()
    if suffix == ".docx":
        return read_docx_with_markup(path)
    if suffix == ".xlsx":
        return _read_xlsx_text(path)
    if suffix == ".eml":
        return _read_eml_text(path)
    if suffix == ".pdf":
        return _read_pdf_text(path)
    if suffix == ".csv":
        return _read_csv_text(path)
    if suffix == ".json":
        return _read_json_text(path)
    return path.read_text(encoding="utf-8", errors="replace").strip()


def load_document(path: Path, *, relative_name: str | None = None) -> LoadedDocument:
    """Load a single matter document with SHA-256 hash and extracted text."""
    raw_bytes = path.read_bytes()
    content = read_deliverable_text(path)
    suffix = path.suffix.lower().lstrip(".") or "txt"
    return LoadedDocument(
        relative_path=relative_name or path.name,
        format=suffix,
        content=content,
        size_bytes=len(raw_bytes),
        sha256=hashlib.sha256(raw_bytes).hexdigest(),
    )


def load_task_documents(task_dir: Path) -> list[LoadedDocument]:
    """Load all matter files from `<task_dir>/documents/` in deterministic path order."""
    docs_dir = (task_dir / "documents").resolve()
    if not docs_dir.is_dir():
        return []

    loaded: list[LoadedDocument] = []
    for candidate in sorted(docs_dir.rglob("*")):
        if not candidate.is_file():
            continue
        if any(part.startswith(".") for part in candidate.relative_to(docs_dir).parts):
            continue
        resolved = candidate.resolve()
        try:
            rel = resolved.relative_to(docs_dir)
        except ValueError as exc:
            raise LabDocumentError("document_path_traversal") from exc
        if candidate.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        loaded.append(load_document(resolved, relative_name=rel.as_posix()))
    return loaded


def write_deliverable_file(path: Path, content: str, *, title: str | None = None) -> Path:
    """Write a deliverable as `.docx` (OOXML ZIP) or UTF-8 text depending on extension."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".docx":
        return write_deliverable_docx(path, content, title=title)
    path.write_text(content, encoding="utf-8")
    return path
