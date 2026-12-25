"""The optional invoice logo (#613, D-142) in the invoice-document template and the renderer.

Without a logo the page is exactly what it was before: test_signature.py's golden hashes (taken before #601 and #613)
still hold, and they are checked here once more with a null logo. With one, the picture prints at the left of the seller
header (#759), at most 18 mm tall and 50 mm wide and keeping its proportions; it is checked before it is used, and nothing is
fetched: the fetcher answers only the fixed LOGO_URL (and SIGNATURE_URL) from memory."""

import base64
import hashlib
import json
import struct
import uuid
import zlib

import pytest

from renderer import document_template, template

from test_document_template import NOTE, full_doc
from test_signature import GOLDEN, INVOICE_COPIES, NOTE_COPIES, pages, signed

MM = 96 / 25.4  # WeasyPrint lays out in CSS pixels


def png(width=300, height=100) -> bytes:
    """A small real PNG: a filled teal block."""
    row = b"\x00" + b"\x0f\x76\x6e\xff" * width

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(row * height)) + chunk(b"IEND", b""))


def with_logo(d: dict, image: bytes | None = None, kind="image/png") -> dict:
    return {**d, "logo": {"type": kind, "data": base64.b64encode(image or png()).decode()}}


@pytest.mark.parametrize("case", sorted(GOLDEN))
def test_without_a_logo_every_page_is_byte_for_byte_what_it_was_before(case):
    make, digest = GOLDEN[case]
    assert hashlib.sha256(pages({**make(), "logo": None}).encode()).hexdigest() == digest  # null = none


def test_with_a_logo_only_the_header_row_and_its_style_change():  # #759: beside the seller's name
    plain, logo = pages(full_doc(copies=INVOICE_COPIES)), pages(with_logo(full_doc(copies=INVOICE_COPIES)))
    cell = f'<td class="logo"><img src="{document_template.LOGO_URL}" alt="Logo"></td>'
    assert logo.count(cell) == 3  # one per copy
    expected = plain.replace('<table class="head"><tr><td class="seller">',
                             f'<table class="head"><tr>{cell}<td class="seller">').replace(
        "</style>", f"{document_template.LOGO_STYLE}</style>")
    assert logo == expected


def test_the_picture_is_never_placed_in_the_page():
    data = base64.b64encode(png()).decode()
    html = pages(with_logo(full_doc()))
    assert data not in html and "data:" not in html and "base64" not in html


@pytest.mark.parametrize("bad", [
    {"type": "image/gif", "data": base64.b64encode(b"GIF89a....").decode()},
    {"type": "image/svg+xml", "data": base64.b64encode(b"<svg/>").decode()},
    {"type": "image/png", "data": "not base64!"},
    {"type": "image/png", "data": base64.b64encode(b"\xff\xd8\xff\xe0 a jpeg called png").decode()},
    {"type": "image/jpeg", "data": base64.b64encode(png()).decode()},
    {"type": "image/png", "data": ""},
    {"type": "image/png", "data": base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * (200 * 1024)).decode()},
    {"type": "image/png"},
    {"type": "image/png", "data": 12},
    "logo.png",
    [],
])
def test_a_malformed_logo_is_refused(bad):
    with pytest.raises(ValueError):
        template.render_htmls({**full_doc(), "logo": bad})
    with pytest.raises(ValueError):
        template.resources({**full_doc(), "logo": bad})


def test_a_logo_up_to_200_kb_is_taken():
    big = png() + b"\x00" * (150 * 1024)  # trailing bytes after IEND: only the size and first bytes are checked here
    assert template.resources(with_logo(full_doc(), big)) == {document_template.LOGO_URL: (big, "image/png")}


def test_resources_are_the_checked_pictures_under_their_fixed_names_only():
    image = png()
    assert template.resources(with_logo(full_doc(), image)) == {document_template.LOGO_URL: (image, "image/png")}
    both = template.resources(signed(with_logo(full_doc(), image)))
    assert set(both) == {document_template.LOGO_URL, document_template.SIGNATURE_URL}
    assert template.resources({"template": "invoice-draft", "logo": {"type": "image/png", "data": "x"}}) == {}


def _boxes(document, name):
    def walk(box):
        yield box
        for child in getattr(box, "children", []) or []:
            yield from walk(child)

    out = []
    for i, page in enumerate(document.pages):
        for box in walk(page._page_box):
            if type(box).__name__ in ("InlineReplacedBox", "BlockReplacedBox"):
                if getattr(getattr(box, "element", None), "get", lambda _: None)("src") == name:
                    out.append((i, box.width / MM, box.height / MM))
    return out


@pytest.mark.parametrize("size, expected_mm", [
    ((300, 100), (50, 50 / 3)),  # wide: 50 mm wide sets it
    ((2000, 100), (50, 2.5)),  # very wide
    ((400, 400), (18, 18)),  # square: 18 mm tall sets it
    ((100, 400), (4.5, 18)),  # tall
    ((40, 20), (40 / MM, 20 / MM)),  # small: printed at its own size, never enlarged
])
def test_the_logo_keeps_its_proportions_within_18_mm_by_50_mm(size, expected_mm):
    from renderer import handler

    d = with_logo(full_doc(), png(*size))
    doc = handler.joined(template.render_htmls(d), handler.DenyAllFetcher(template.resources(d)))
    found = _boxes(doc, document_template.LOGO_URL)
    assert len(found) == 1 and found[0][0] == 0  # once, on the first page of the copy
    _, w, h = found[0]
    assert (w, h) == (pytest.approx(expected_mm[0], abs=0.05), pytest.approx(expected_mm[1], abs=0.05))


def test_a_short_invoice_with_a_logo_and_a_signature_keeps_its_page_count_and_fetches_nothing_else():
    from renderer import handler

    plain_doc, full = full_doc(copies=INVOICE_COPIES), signed(with_logo(full_doc(copies=INVOICE_COPIES)))
    fetcher = handler.DenyAllFetcher(template.resources(full))
    plain = handler.joined(template.render_htmls(plain_doc))
    both = handler.joined(template.render_htmls(full), fetcher)
    assert len(plain.pages) == len(both.pages)
    assert fetcher.refused == []
    assert both.write_pdf().count(b"/Subtype /Image") + both.write_pdf().count(b"/Subtype/Image") >= 2


def test_a_planted_url_is_still_refused_when_a_logo_is_present():
    from renderer import handler

    d = with_logo(full_doc())
    fetcher = handler.DenyAllFetcher(template.resources(d))
    html = template.render_htmls(d)[0].replace("</body>", '<img src="http://127.0.0.1:9/x"><img src="kartaa-logo:other"></body>')
    handler.render_pdf(html, fetcher)
    assert fetcher.refused == ["http://127.0.0.1:9/x", "kartaa-logo:other"]


def test_the_handler_renders_an_input_with_a_logo_end_to_end_and_refuses_a_bad_one():
    from renderer import handler

    from test_render import BUCKET, FakeS3

    s3 = FakeS3()
    for name, doc, ok in (("good", with_logo(full_doc(copies=NOTE_COPIES, note=NOTE)), True),
                          ("bad", {**full_doc(), "logo": {"type": "image/png", "data": "!!"}}, False)):
        b, r = uuid.uuid4(), uuid.uuid4()
        key, out = f"render-input/b/{b}/{r}/input.json", f"documents/b/{b}/{r}/document.pdf"
        s3.objects[key] = json.dumps(doc).encode()
        event = {"Records": [{"messageId": name, "body": json.dumps({"key": key})}]}
        failures = handler.sqs_handler(event, s3, BUCKET)["batchItemFailures"]
        if ok:
            assert failures == [] and s3.objects[out].startswith(b"%PDF-") and b"/Image" in s3.objects[out]
        else:
            assert failures == [{"itemIdentifier": name}] and out not in s3.objects
