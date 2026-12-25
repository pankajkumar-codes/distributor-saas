"""The optional invoice signature (#601, D-138) in the invoice-document template and the renderer.

Without a signature the page must be exactly what it is without one, byte for byte: the golden hashes below were first
taken from main at 76a831b (before #601, after #604 added the UPI QR style) and retaken for the #759 layout (seller
header, Bill to and Ship to side by side, denser rows, Kartaa footer line) and again for the #790 footer over the fixtures in
test_document_template.py. If a later change to the template or to those fixtures is meant to change the page, take
the hashes again from that change and say so in its PR.

With one, the picture prints inside the signatory block's existing 12 mm space, the page keeps its layout, the picture
is checked before it is used, and nothing is fetched: the fetcher answers only the fixed SIGNATURE_URL from memory."""

import base64
import hashlib
import json
import struct
import uuid
import zlib

import pytest

from renderer import document_template, template

from test_document_template import CANCELLED, NOTE, doc, full_doc

INVOICE_COPIES = ["Original for Recipient", "Triplicate for Supplier", "Duplicate for Transporter"]
NOTE_COPIES = ["Original for Recipient", "Duplicate for Supplier"]

GOLDEN = {  # sha256 of the page sets joined by NUL, retaken for the #790 footer line
    "practice_invoice": (lambda: full_doc(), "e5487fc289a94c2b2ec3918d3b1f7fa653e9e72763bf1527d7d49764ef5fcd08"),
    "live_invoice_copies": (lambda: full_doc(practice=False, copies=INVOICE_COPIES),
                            "4d63ad4fc016cfad8d600f1ca3691a272cce85eeaa44d1ccf762b104533b3c66"),
    "credit_note": (lambda: full_doc(note=NOTE, copies=NOTE_COPIES),
                    "2e3ad39db0a897e4d86611af0e3bef2a48974d4c882c438755a2dc68e3462f93"),
    "debit_note_live": (lambda: full_doc(practice=False, note={**NOTE, "kind": "debit_note"}),
                        "274cb5bfdeadbd944e1697cbdf74d1c7189ff12beed15ea9f58d2a72d80f77eb"),
    "cancelled": (lambda: full_doc(cancelled=CANCELLED), "782af16af4e1df7bfcbe9fd240d4de2e34ad4b6ece4a2c0c9f02c25289d62685"),
    "minimal": (lambda: doc(), "cf3603b3fb33cdd0cdb3f4350c34ba9a52cfe98f81c85ef639d33e95d4148017"),
}


def png(width=120, height=40) -> bytes:
    """A small real PNG: a black stroke on a transparent background."""
    rows = []
    for y in range(height):
        rows.append(b"\x00" + b"".join(b"\x00\x00\x00\xff" if abs(y - height // 2) < 2 else b"\x00\x00\x00\x00"
                                       for _ in range(width)))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b""))


def signed(d: dict, image: bytes | None = None, kind="image/png") -> dict:
    return {**d, "signature": {"type": kind, "data": base64.b64encode(image or png()).decode()}}


def pages(d: dict) -> str:
    return "\x00".join(template.render_htmls(d))


@pytest.mark.parametrize("case", sorted(GOLDEN))
def test_without_a_signature_every_page_is_byte_for_byte_what_it_was_before(case):
    make, digest = GOLDEN[case]
    assert hashlib.sha256(pages(make()).encode()).hexdigest() == digest
    assert hashlib.sha256(pages({**make(), "signature": None}).encode()).hexdigest() == digest  # null = none


def test_with_a_signature_only_the_signatory_space_and_its_style_change():
    plain, with_sig = pages(full_doc(copies=INVOICE_COPIES)), pages(signed(full_doc(copies=INVOICE_COPIES)))
    img = f'<img src="{document_template.SIGNATURE_URL}" alt="Signature">'
    assert with_sig.count(img) == 3  # one per copy
    expected = plain.replace('<div class="space"></div>', f'<div class="space">{img}</div>').replace(
        "</style>", f"{document_template.SIGNATURE_STYLE}</style>")
    assert with_sig == expected


def test_the_picture_is_never_placed_in_the_page():
    data = base64.b64encode(png()).decode()
    html = pages(signed(full_doc()))
    assert data not in html and "data:" not in html and "base64" not in html


@pytest.mark.parametrize("bad", [
    {"type": "image/gif", "data": base64.b64encode(b"GIF89a....").decode()},
    {"type": "image/svg+xml", "data": base64.b64encode(b"<svg/>").decode()},
    {"type": "image/png", "data": "not base64!"},
    {"type": "image/png", "data": base64.b64encode(b"\xff\xd8\xff\xe0 a jpeg called png").decode()},
    {"type": "image/jpeg", "data": base64.b64encode(png()).decode()},
    {"type": "image/png", "data": ""},
    {"type": "image/png", "data": base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * (100 * 1024)).decode()},
    {"type": "image/png"},
    {"type": "image/png", "data": 12},
    "image.png",
    [],
])
def test_a_malformed_signature_is_refused(bad):
    with pytest.raises(ValueError):
        template.render_htmls({**full_doc(), "signature": bad})
    with pytest.raises(ValueError):
        template.resources({**full_doc(), "signature": bad})


def test_resources_are_the_checked_picture_under_its_fixed_name_only():
    image = png()
    assert template.resources(signed(full_doc(), image)) == {document_template.SIGNATURE_URL: (image, "image/png")}
    assert template.resources(full_doc()) == {}
    assert template.resources({"template": "invoice-draft", "signature": {"type": "image/png", "data": "x"}}) == {}


def _signatory_box(document):
    """(page index, y of the 'Authorised Signatory' line) on the last page set's last page."""
    def walk(box):
        yield box
        for child in getattr(box, "children", []) or []:
            yield from walk(child)

    for i, page in enumerate(document.pages):
        for box in walk(page._page_box):
            if getattr(box, "text", None) == "Authorised Signatory":
                found = (i, round(box.position_y, 2))
    return found


def test_the_signed_pdf_has_the_picture_and_the_same_layout_as_the_unsigned_one():
    from renderer import handler

    plain_doc, signed_doc = full_doc(), signed(full_doc())
    fetcher = handler.DenyAllFetcher(template.resources(signed_doc))
    plain = handler.joined(template.render_htmls(plain_doc) * 2)
    with_sig = handler.joined(template.render_htmls(signed_doc) * 2, fetcher)
    assert len(plain.pages) == len(with_sig.pages)
    assert _signatory_box(plain) == _signatory_box(with_sig)  # the picture sits in the existing 12 mm space
    assert fetcher.refused == []
    pdf = with_sig.write_pdf()
    assert b"/Subtype /Image" in pdf or b"/Subtype/Image" in pdf
    assert b"/Image" not in handler.render_pdf(template.render_htmls(plain_doc)[0])


def test_a_planted_url_is_still_refused_when_a_signature_is_present():
    from renderer import handler

    d = signed(full_doc())
    fetcher = handler.DenyAllFetcher(template.resources(d))
    html = template.render_htmls(d)[0].replace("</body>", '<img src="http://127.0.0.1:9/x"><img src="file:///etc/passwd"></body>')
    handler.render_pdf(html, fetcher)
    assert fetcher.refused == ["http://127.0.0.1:9/x", "file:///etc/passwd"]


def test_the_handler_renders_a_signed_input_end_to_end():
    from renderer import handler

    from test_render import BUCKET, FakeS3

    b, r = uuid.uuid4(), uuid.uuid4()
    key, out = f"render-input/b/{b}/{r}/input.json", f"documents/b/{b}/{r}/document.pdf"
    s3 = FakeS3()
    s3.objects[key] = json.dumps(signed(full_doc(copies=NOTE_COPIES, note=NOTE))).encode()
    event = {"Records": [{"messageId": "m1", "body": json.dumps({"key": key})}]}
    assert handler.sqs_handler(event, s3, BUCKET) == {"batchItemFailures": []}
    assert s3.objects[out].startswith(b"%PDF-") and b"/Image" in s3.objects[out]


def test_a_malformed_signature_fails_the_render_and_writes_no_pdf():
    from renderer import handler

    from test_render import BUCKET, FakeS3

    b, r = uuid.uuid4(), uuid.uuid4()
    key, out = f"render-input/b/{b}/{r}/input.json", f"documents/b/{b}/{r}/document.pdf"
    s3 = FakeS3()
    s3.objects[key] = json.dumps({**full_doc(), "signature": {"type": "image/png", "data": "!!"}}).encode()
    event = {"Records": [{"messageId": "m1", "body": json.dumps({"key": key})}]}
    assert handler.sqs_handler(event, s3, BUCKET) == {"batchItemFailures": [{"itemIdentifier": "m1"}]}
    assert out not in s3.objects
