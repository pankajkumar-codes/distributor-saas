"""Supplier credit and debit notes without a bill in Kartaa, and uploaded note files recorded as notes (#890), on
PostgreSQL as app_rw: recorded with their own supplier and section, put on a bill only when exactly one confirmed bill has
the number they name, matched with the GSTR-2B, scoped to the business. Skipped unless PG_ADMIN_URL is set. Made-up GSTINs
and synthetic PDFs only."""

import uuid

import pytest
from sqlalchemy import text

from .conftest import PG_ADMIN_URL, new_business, scalar
from .test_gstr2b_postgres import doc, on, upload  # noqa: F401  (on is a fixture)
from .test_purchase_notes_postgres import a_bill
from .test_purchase_sections_postgres import read_as
from .test_purchases_postgres import SUPPLIER, confirm_body, invoice, shop  # noqa: F401  (shop is a fixture)
from .test_uploads_postgres import get, post
from .test_uploads_postgres import shop as plain_shop  # noqa: F401  (a fixture shop needs)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def own_note(**kw):
    """A credit note like the 2B sample's CN-1: taxable 100, CGST 9, SGST 9, from SUPPLIER, naming no invoice."""
    return {"kind": "credit", "supplier_gstin": SUPPLIER, "supplier_name": "Demo Seller", "note_number": "CN-1",
            "note_date": "2026-07-20", "purpose": "business_use", "reverse_charge": False, "taxable_value": "100.00",
            "cgst": "9.00", "sgst": "9.00", **kw}


def test_a_note_without_a_bill_is_recorded_with_its_own_section_and_matches_the_gstr2b(on):  # noqa: F811
    pg, biz, _ = on
    made = post(pg, f"/api/v1/b/{biz}/purchase-notes", own_note(), key=uuid.uuid4().hex)
    assert made.status_code == 201, made.text
    out = made.json()
    assert (out["review_id"], out["supplier_gstin"], out["purpose"], out["reverse_charge"], out["doc_number"]) == (
        None, SUPPLIER, "business_use", False, None)
    assert out["tax_total"] == "18.00"
    listed = get(pg, f"/api/v1/b/{biz}/purchase-notes").json()
    assert [n["note_number"] for n in listed["notes"]] == ["CN-1"] and listed["has_more"] is False
    view = pg.owner.connect().execute(text(
        "select purpose, reverse_charge, supplier_name, doc_number from imports.v_purchase_notes")).all()
    assert view == [("business_use", False, "Demo Seller", None)]  # what the 3B worksheet and period files read
    upload(on, doc())
    rep = get(pg, f"/api/v1/b/{biz}/gstr2b/periods/2026-07").json()
    cn = next(r for r in rep["results"] if r["record"]["doc_number"] == "CN-1")
    assert (cn["status"], cn["bill"]["kind"], cn["bill"]["review_id"]) == ("matched", "credit", None)


def test_a_note_without_a_bill_is_checked(shop):  # noqa: F811
    pg, biz, _ = shop
    url = f"/api/v1/b/{biz}/purchase-notes"

    def code(body):
        r = post(pg, url, body)
        assert r.status_code != 201, (body, r.text)
        return r.status_code, r.json()["error"]["code"], r.json()["error"].get("field")

    assert code(own_note(supplier_gstin="19ABCDE1234F1Z9")) == (422, "supplier_gstin_invalid", "supplier_gstin")
    assert code(own_note(note_date="2999-01-01")) == (422, "note_date_in_future", "note_date")
    assert code(own_note(original_number="X-1", original_date="2026-07-21")) == (
        422, "original_date_after_note", "original_date")
    assert code(own_note(taxable_value="0", cgst="0", sgst="0")) == (422, "note_empty", "taxable_value")
    assert post(pg, url, {k: v for k, v in own_note().items() if k != "purpose"}).status_code == 422
    assert post(pg, url, own_note(purpose="stock")).status_code == 422
    assert post(pg, url, own_note()).status_code == 201
    r = post(pg, url, own_note(note_number="cn- 1"))  # the same number, folded
    assert (r.status_code, r.json()["error"]["code"]) == (409, "purchase_note_exists")
    assert post(pg, url, own_note(kind="debit")).status_code == 201  # a debit note may share a credit note's number


def test_a_note_naming_one_bill_here_goes_on_that_bill_and_is_checked_against_it(shop):  # noqa: F811
    pg, biz, _ = shop
    review = a_bill(shop)  # SUP-1, CGST 27, SGST 27
    url = f"/api/v1/b/{biz}/purchase-notes"
    r = post(pg, url, own_note(original_number="sup-1", cgst="27.01"))
    assert (r.status_code, r.json()["error"]["code"]) == (422, "credit_note_too_large")
    made = post(pg, url, own_note(original_number="sup-1"))
    assert made.status_code == 201, made.text
    out = made.json()
    assert (out["review_id"], out["doc_number"], out["purpose"]) == (review, "SUP-1", "resale")  # the bill's section
    assert [n["note_number"] for n in get(pg, f"/api/v1/b/{biz}/purchase-invoices/{review}/notes").json()["notes"]] == [
        "CN-1"]
    other = post(pg, url, own_note(note_number="CN-2", original_number="NOT-HERE"))
    assert other.json()["review_id"] is None and other.json()["doc_number"] == "NOT-HERE"


def test_an_uploaded_note_file_is_recorded_as_a_note_and_its_draft_is_settled(shop):  # noqa: F811
    pg, biz, _ = shop
    (d,) = read_as(shop, "credit-note.pdf", invoice("CN-7"), "business_use")
    url = f"/api/v1/b/{biz}/purchase-drafts/{d['id']}/note"
    key = uuid.uuid4().hex
    made = post(pg, url, own_note(note_number="CN-7"), key=key)
    assert made.status_code == 201, made.text
    assert made.json()["draft_id"] == d["id"]
    again = post(pg, url, own_note(note_number="CN-7"), key=key)  # a retry gives the same note
    assert again.status_code == 201 and again.json()["id"] == made.json()["id"]
    assert get(pg, f"/api/v1/b/{biz}/purchase-drafts/{d['id']}").json()["decision"] == "noted"
    open_ids = [x["id"] for x in get(pg, f"/api/v1/b/{biz}/purchase-drafts?open_only=true").json()["drafts"]]
    assert d["id"] not in open_ids
    r = post(pg, url, own_note(note_number="CN-8"))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "purchase_already_reviewed")
    r = post(pg, f"/api/v1/b/{biz}/purchase-drafts/{d['id']}/confirm", confirm_body(d))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "purchase_already_reviewed")
    assert post(pg, f"/api/v1/b/{biz}/purchase-drafts/{d['id']}/discard").status_code == 409
    assert scalar(pg.owner, "select count(*) from imports.purchase_notes") == 1
    data = pg.owner.connect().execute(text(
        "select data from platform.audit_log where action = 'imports.purchase_note_added'")).scalars().all()
    assert data[0]["draft_id"] == d["id"] and "CN-7" not in str(data)


def test_a_confirmed_draft_cant_become_a_note(shop):  # noqa: F811
    pg, biz, _ = shop
    (d,) = read_as(shop, "goods.pdf", invoice("SUP-1"), "resale")
    assert post(pg, f"/api/v1/b/{biz}/purchase-drafts/{d['id']}/confirm", confirm_body(d)).status_code == 201
    r = post(pg, f"/api/v1/b/{biz}/purchase-drafts/{d['id']}/note", own_note())
    assert (r.status_code, r.json()["error"]["code"]) == (409, "purchase_already_reviewed")


def test_another_business_sees_nothing_and_cant_use_the_draft(shop):  # noqa: F811
    pg, biz, _ = shop
    (d,) = read_as(shop, "credit-note.pdf", invoice("CN-7"), "business_use")
    assert post(pg, f"/api/v1/b/{biz}/purchase-notes", own_note()).status_code == 201
    other = new_business(pg, "bob")
    assert get(pg, f"/api/v1/b/{other}/purchase-notes", sub="bob").json() == {"notes": [], "has_more": False}
    assert post(pg, f"/api/v1/b/{other}/purchase-drafts/{d['id']}/note", own_note(), sub="bob").status_code == 404
    assert get(pg, f"/api/v1/b/{biz}/purchase-notes", sub="bob").status_code in (403, 404)
    assert post(pg, f"/api/v1/b/{biz}/purchase-notes", own_note(note_number="X"), sub="bob").status_code in (403, 404)
    # The note "bob" records in his own business can't go on alice's bill, even naming its number.
    a_bill(shop)
    theirs = post(pg, f"/api/v1/b/{other}/purchase-notes", own_note(original_number="SUP-1"), sub="bob")
    assert theirs.status_code == 201 and theirs.json()["review_id"] is None


def test_an_uploaded_note_brings_the_original_invoice_number_it_prints(shop):  # noqa: F811
    """#965: the check screen fills in the original invoice number from the note itself, so nothing is typed by hand."""
    pg, biz, _ = shop
    (d,) = read_as(shop, "credit-note.pdf", invoice("CN-9", title="CREDIT NOTE", original=("SUP-1", "03-07-2026")),
                   "marketplace_fees")
    assert (d["doc_type"], d["doc_number"], d["original_number"]) == ("Credit note", "CN-9", "SUP-1")
    (plain,) = read_as(shop, "bill.pdf", invoice("SUP-2"), "business_use")
    assert plain["original_number"] is None
