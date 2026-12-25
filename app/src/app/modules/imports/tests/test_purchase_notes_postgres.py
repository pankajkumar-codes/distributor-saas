"""Supplier credit and debit notes against a confirmed purchase bill (#551), on PostgreSQL as app_rw: recorded with no
stock change, checked against what is left on the bill, scoped to the business, insert-only. Skipped unless
PG_ADMIN_URL is set. Synthetic PDFs only."""

import uuid

import pytest
from sqlalchemy import text

from .conftest import PG_ADMIN_URL, new_business, scalar
from .test_purchases_postgres import SUPPLIER, confirm_body, invoice, item, line, shop  # noqa: F401  (shop is a fixture)
from .test_uploads_postgres import get, post
from .test_uploads_postgres import shop as plain_shop  # noqa: F401  (a fixture shop needs)
from .test_purchase_sections_postgres import read_as

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def a_bill(shop_):
    """A confirmed goods bill: taxable 300, CGST 27, SGST 27 (two lines), dated 2026-07-03."""
    pg, biz, _ = shop_
    (d,) = read_as(shop_, "goods.pdf", invoice("G-1"), "resale")
    done = post(pg, f"/api/v1/b/{biz}/purchase-drafts/{d['id']}/confirm", confirm_body(d))
    assert done.status_code == 201, done.text
    return done.json()["review_id"]


def note(**kw):
    return {"kind": "credit", "note_number": "CN-1", "note_date": "2026-07-20", "taxable_value": "100.00",
            "cgst": "9.00", "sgst": "9.00", **kw}


def movements(pg):
    return scalar(pg.owner, "select count(*) from catalog.stock_movements")


def test_a_credit_note_is_recorded_against_its_bill_and_moves_no_stock(shop):  # noqa: F811
    pg, biz, _ = shop
    review = a_bill(shop)
    before = movements(pg)
    url = f"/api/v1/b/{biz}/purchase-invoices/{review}/notes"
    made = post(pg, url, note(), key=uuid.uuid4().hex)
    assert made.status_code == 201, made.text
    out = made.json()
    assert (out["kind"], out["note_number"], out["cgst"], out["igst"]) == ("credit", "CN-1", "9.00", "0")
    assert post(pg, url, note(kind="debit", note_number="DN-1", taxable_value="10", cgst="0.90", sgst="0.90")).status_code == 201
    assert [n["note_number"] for n in get(pg, url).json()["notes"]] == ["CN-1", "DN-1"]
    assert movements(pg) == before
    assert get(pg, f"/api/v1/b/{biz}/purchase-invoices/{review}").json()["doc_number"] == "SUP-1"
    data = pg.owner.connect().execute(text(
        "select data from platform.audit_log where action = 'imports.purchase_note_added'")).scalars().all()
    assert set(data[0]) == {"note_id", "review_id", "kind"} and "CN-1" not in str(data)


def test_a_note_is_checked(shop):  # noqa: F811
    pg, biz, _ = shop
    review = a_bill(shop)
    url = f"/api/v1/b/{biz}/purchase-invoices/{review}/notes"

    def code(body):
        r = post(pg, url, body)
        assert r.status_code != 201, (body, r.text)
        return r.status_code, r.json()["error"]["code"], r.json()["error"].get("field")

    assert code(note(note_date="2026-07-01")) == (422, "note_date_before_bill", "note_date")
    assert code(note(note_date="2999-01-01")) == (422, "note_date_in_future", "note_date")
    assert code(note(note_number=" ")) == (422, "note_number_invalid", "note_number")
    assert code(note(taxable_value="0", cgst="0", sgst="0")) == (422, "note_empty", "taxable_value")
    assert code(note(cgst="-1")) == (422, "amount_invalid", "cgst")
    assert code(note(cgst="27.01")) == (422, "credit_note_too_large", "cgst")  # the bill has CGST 27
    assert post(pg, url, note(kind="refund")).status_code == 422
    assert post(pg, url, note(cgst="20.00", sgst="20.00")).status_code == 201
    assert code(note(note_number="CN-2", cgst="7.01", sgst="0")) == (422, "credit_note_too_large", "cgst")  # 7 left
    assert post(pg, url, note(kind="debit", note_number="DN-1", taxable_value="0", cgst="5.00", sgst="0")).status_code == 201
    assert post(pg, url, note(note_number="CN-2", cgst="12.00", sgst="0", taxable_value="0")).status_code == 201  # 7 + 5
    r = post(pg, url, note(note_number="cn -1", cgst="0", sgst="0", taxable_value="1"))  # same number, folded
    assert (r.status_code, r.json()["error"]["code"]) == (409, "purchase_note_exists")
    assert scalar(pg.owner, "select count(*) from imports.purchase_notes") == 3


def test_notes_are_scoped_to_the_business_and_insert_only(shop):  # noqa: F811
    pg, biz, _ = shop
    review = a_bill(shop)
    assert post(pg, f"/api/v1/b/{biz}/purchase-invoices/{review}/notes", note()).status_code == 201
    other = new_business(pg, "bob")
    assert post(pg, f"/api/v1/b/{other}/purchase-invoices/{review}/notes", note(), sub="bob").status_code == 404
    assert get(pg, f"/api/v1/b/{other}/purchase-invoices/{review}/notes", sub="bob").status_code == 404
    assert get(pg, f"/api/v1/b/{other}/purchase-invoices/{review}", sub="bob").status_code == 404
    assert post(pg, f"/api/v1/b/{biz}/purchase-invoices/{uuid.uuid4()}/notes", note()).status_code == 404
    with pytest.raises(Exception, match="insert-only"):
        with pg.owner.begin() as c:
            c.execute(text("update imports.purchase_notes set cgst = 0"))
    assert SUPPLIER


def test_confirmed_bills_sort_by_every_column_and_page(shop):  # noqa: F811  (#796)
    pg, biz, _ = shop
    (a,) = read_as(shop, "a.pdf", invoice("G-1"), "resale")
    (b,) = read_as(shop, "b.pdf", invoice("G-2"), "resale")
    bodies = [confirm_body(a), confirm_body(b)]
    bodies[0].update(doc_number="b-20", doc_date="2026-07-03")
    bodies[1].update(doc_number="A-10", doc_date="2026-07-05")
    bodies[1]["lines"] = [line(b["lines"][0]["id"], "TEE-9"), {**bodies[1]["lines"][1], "new_item": item("TEE-8"), "taxable_value": "50.00",
                                                                 "cgst": "4.50", "sgst": "4.50"}]
    for d, body in zip((a, b), bodies, strict=True):
        r = post(pg, f"/api/v1/b/{biz}/purchase-drafts/{d['id']}/confirm", body)
        assert r.status_code == 201, r.text

    def numbers(query):
        return [i["doc_number"] for i in get(pg, f"/api/v1/b/{biz}/purchase-invoices?{query}").json()["invoices"]]

    assert numbers("") == ["A-10", "b-20"]  # newest bill date first
    assert (numbers("sort=number"), numbers("sort=-number")) == (["A-10", "b-20"], ["b-20", "A-10"])
    assert (numbers("sort=date"), numbers("sort=-date")) == (["b-20", "A-10"], ["A-10", "b-20"])
    assert (numbers("sort=tax"), numbers("sort=-tax")) == (["A-10", "b-20"], ["b-20", "A-10"])
    assert numbers("sort=tax&limit=1&offset=1") == ["b-20"]
    assert get(pg, f"/api/v1/b/{biz}/purchase-invoices?sort=supplier").status_code == 422
