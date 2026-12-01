"""PDF safety checks read the document's structure, not its raw bytes."""
import io

import pytest
from pypdf import PdfWriter

from app.documents.pdf import PdfRejected, extract_pdf
from app.documents.settings import DocumentSettings
from tests.documents_helpers import pdf_bytes

S = DocumentSettings()


def _written(build) -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=300)
    build(writer)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_marker_text_inside_page_content_is_not_active_content():
    """Page and image streams contain these byte sequences by chance, and a
    contract may simply mention them. Neither is something a viewer would run."""
    text = "Clause 4: the /JS and /Launch /JavaScript /EmbeddedFile markers are plain text"
    result = extract_pdf(pdf_bytes([text]), S)
    assert result.page_count == 1 and "/JavaScript" in result.text


def test_binary_stream_data_is_not_searched():
    # An image-like stream that happens to contain every marker.
    noise = b"\x00\x9c/JS \x01/Launch\xff/EmbeddedFiles\x02" * 64
    data = _written(lambda w: w._add_object(_stream(noise)))
    assert b"/EmbeddedFiles" in data
    assert extract_pdf(data, S).page_count == 1


def _stream(payload: bytes):
    from pypdf.generic import StreamObject

    stream = StreamObject()
    stream._data = payload
    return stream


@pytest.mark.scenario("RDA10")
@pytest.mark.parametrize("extra", [
    b"/OpenAction << /S /JavaScript /JS (app.alert(1)) >> ",
    b"/OpenAction << /S /Launch /F (calc.exe) >> ",
    b"/Names << /EmbeddedFiles 9 0 R >> ",
    b"/AA << /WC << /S /SubmitForm /F (https://example.invalid) >> >> ",
    # A name written with hex escapes is the same name to a viewer.
    b"/OpenAction << /S /Java#53cript /J#53 (app.alert(1)) >> ",
])
def test_active_content_in_the_catalog_is_rejected(extra):
    with pytest.raises(PdfRejected) as rejected:
        extract_pdf(pdf_bytes(["x"], extra_catalog=extra), S)
    assert rejected.value.code == "pdf_active_content"


def test_script_and_attachments_behind_indirect_references_are_rejected():
    for build in (lambda w: w.add_js("app.alert(1)"),
                  lambda w: w.add_attachment("note.txt", b"attached")):
        with pytest.raises(PdfRejected) as rejected:
            extract_pdf(_written(build), S)
        assert rejected.value.code == "pdf_active_content"


def test_js_as_an_ordinary_resource_name_is_not_script():
    # /JS is only script inside an action; here it is just a dictionary key.
    result = extract_pdf(pdf_bytes(["x"], extra_catalog=b"/PieceInfo << /JS 5 >> "), S)
    assert result.page_count == 1
