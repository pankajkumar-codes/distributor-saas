"""The invoice logo on documents (#613, D-140): finalize records the business's current logo in the print snapshot
only while the switch is on; the PDF's render input carries that picture, and nothing at all when there is none, so a
PDF without a logo is made from exactly the input it was before. A later change or removal never changes a
document already issued; a note carries the logo current when it is issued. Made-up data and pictures. Skipped
unless PG_ADMIN_URL points at a disposable server."""

import base64
import struct
import uuid
import zlib

import pytest
from sqlalchemy import text

from .conftest import PG_ADMIN_URL, as_user
from .test_credit_notes_postgres import invoice, note, returned, state
from .test_finalize_postgres import shop, switch  # noqa: F401

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def png() -> bytes:  # a tiny real PNG (modules keep their tests apart, so business's helpers are not imported)
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    rows = b"".join(b"\x00" + b"\x00\x00\x00\xff" * 120 for _ in range(40))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 120, 40, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def jpeg() -> bytes:  # a JPEG's markers up to its frame header, enough for the header check
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    return b"\xff\xd8" + app0 + b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 60, 200, 1) + b"\x01\x11\x00\xff\xd9"


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def flip_logo(pg, on: bool):
    """Turns invoice.logo.enabled on or off as test setup; a new refdata.loads row rebuilds the app's snapshot."""
    with pg.owner.connect() as c:
        c.execute(text("update refdata.values set value = :v where key = 'invoice.logo.enabled'"),
                  {"v": "true" if on else "false"})
        c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                       " values (:i, 'test', '{}', 0, 0, 1)"), {"i": uuid.uuid4()})


@pytest.fixture()
def with_logo(shop):  # noqa: F811
    pg, biz, other = shop
    switch(pg, True)
    flip_logo(pg, True)
    try:
        yield pg, biz, other
    finally:
        flip_logo(pg, False)


def put(pg, biz, image, sub="alice"):
    r = pg.client.put(f"/api/v1/b/{biz}/logo", headers=as_user(sub), json={"image": image})
    assert r.status_code == 200, r.text


def remove(pg, biz):
    assert pg.client.delete(f"/api/v1/b/{biz}/logo", headers=as_user("alice")).status_code == 200


def snapshot(pg, doc_id):
    with pg.owner.connect() as c:
        return c.execute(text("select print from sales.documents where id = :d"), {"d": doc_id}).scalar()


def body(pg, biz, doc_id):
    from app.modules.sales import document_pdf

    with pg.owner.connect() as c:
        return document_pdf.build(c, biz, uuid.UUID(doc_id))


def test_with_no_logo_the_snapshot_and_the_render_input_have_no_logo_key(with_logo):
    pg, biz, _ = with_logo
    doc = invoice(pg, biz)
    assert "logo_id" not in snapshot(pg, doc["id"])
    assert "logo" not in body(pg, biz, doc["id"])


def test_an_invoice_with_a_logo_prints_it_and_keeps_it_after_a_change_or_removal(with_logo):
    pg, biz, _ = with_logo
    put(pg, biz, b64(png()))
    first = invoice(pg, biz)
    assert body(pg, biz, first["id"])["logo"] == {"type": "image/png", "data": b64(png())}
    put(pg, biz, b64(jpeg()))
    second = invoice(pg, biz)
    assert body(pg, biz, second["id"])["logo"]["type"] == "image/jpeg"
    assert body(pg, biz, first["id"])["logo"]["data"] == b64(png())  # issued with the PNG, still the PNG
    remove(pg, biz)
    third = invoice(pg, biz)
    assert "logo" not in body(pg, biz, third["id"]) and "logo_id" not in snapshot(pg, third["id"])
    assert base64.b64decode(body(pg, biz, second["id"])["logo"]["data"]) == jpeg()


def test_while_the_switch_is_off_finalize_records_no_logo(with_logo):
    pg, biz, _ = with_logo
    put(pg, biz, b64(png()))
    flip_logo(pg, False)
    doc = invoice(pg, biz)
    assert "logo_id" not in snapshot(pg, doc["id"])
    assert "logo" not in body(pg, biz, doc["id"])


def test_a_note_carries_the_logo_current_when_it_is_issued(with_logo):
    pg, biz, _ = with_logo
    put(pg, biz, b64(png()))
    inv = invoice(pg, biz)
    line = state(pg, biz, inv["id"]).json()["lines"][0]["original_line_id"]
    put(pg, biz, b64(jpeg()))
    note_with_logo = note(pg, biz, inv["id"], returned(line, "1")).json()
    assert body(pg, biz, note_with_logo["id"])["logo"]["type"] == "image/jpeg"
    remove(pg, biz)
    without = note(pg, biz, inv["id"], returned(line, "1")).json()
    assert "logo" not in body(pg, biz, without["id"])
    assert "logo_id" not in snapshot(pg, without["id"])  # not copied from the invoice's snapshot
    assert body(pg, biz, inv["id"])["logo"]["type"] == "image/png"


def test_another_business_never_gets_this_business_s_logo(with_logo):
    pg, biz, other = with_logo
    put(pg, biz, b64(png()))
    mine = invoice(pg, biz)
    logo_id = snapshot(pg, mine["id"])["logo_id"]
    from app.modules.business.interface import logo_image

    with pg.owner.connect() as c:
        assert logo_image(c, other, logo_id) is None
        assert logo_image(c, biz, logo_id) == ("image/png", png())


def test_a_logo_and_a_signature_travel_together_and_apart(with_logo):  # #613 beside #601
    pg, biz, _ = with_logo
    with pg.owner.connect() as c:
        c.execute(text("update refdata.values set value = 'true' where key = 'invoice.signature.enabled'"))
        c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                       " values (:i, 'test', '{}', 0, 0, 1)"), {"i": uuid.uuid4()})
    try:
        put(pg, biz, b64(png()))
        r = pg.client.put(f"/api/v1/b/{biz}/signature", headers=as_user("alice"), json={"image": b64(jpeg())})
        assert r.status_code == 200, r.text
        both = body(pg, biz, invoice(pg, biz)["id"])
        assert both["logo"]["type"] == "image/png" and both["signature"]["type"] == "image/jpeg"
        remove(pg, biz)
        sig_only = body(pg, biz, invoice(pg, biz)["id"])
        assert "logo" not in sig_only and sig_only["signature"]["type"] == "image/jpeg"
    finally:
        with pg.owner.connect() as c:
            c.execute(text("update refdata.values set value = 'false' where key = 'invoice.signature.enabled'"))
            c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                           " values (:i, 'test', '{}', 0, 0, 1)"), {"i": uuid.uuid4()})
