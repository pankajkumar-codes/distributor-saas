"""Bills found among the uploaded files, added to Purchase invoices (#951), on PostgreSQL as app_rw. Skipped unless
PG_ADMIN_URL is set. Made-up bills only."""

import io
import zipfile

import pytest

from . import test_pdf_fee_layout as layout
from .conftest import PG_ADMIN_URL, scalar
from .fixtures import own_excel as xl
from .fixtures.pdf import invoice_page, pdf
from .test_bundles_postgres import month_of_pdfs, shop, staged, uploads_of  # noqa: F401  (shop is a fixture)
from .test_parse_postgres import GSTIN
from .test_purchase_sections_postgres import read_as
from .test_purchases_postgres import confirm_body, gstin, invoice
from .test_uploads_postgres import get, post, run_jobs, upload
from .test_uploads_postgres import shop as plain_shop  # noqa: F401  (a fixture shop needs)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

PHOTO = b"\xff\xd8\xff" + b"\x00" * 20


def move(shop_, upload, **body):
    pg, biz, _ = shop_
    return post(pg, f"/api/v1/b/{biz}/uploads/{upload['id']}/to-purchases", body or None)


def one(shop_, name):
    return next(u for u in uploads_of(shop_) if u["file_name"] == name)


def test_the_upload_says_where_its_bill_stands_until_it_is_confirmed(shop):  # noqa: F811
    pg, biz, _ = shop
    staged(shop, [("Nov/Amazon/fee.pdf", dict(month_of_pdfs())["bills/fee.pdf"])])
    fee = one(shop, "fee.pdf")
    assert fee["can_add_to_purchases"] and fee["purchase"] is None
    file_id = move(shop, fee, purpose="resale").json()["file_id"]
    assert one(shop, "fee.pdf")["purchase"] == {"file_id": file_id, "purpose": "resale", "state": "reading"}
    run_jobs(shop)
    now = one(shop, "fee.pdf")
    assert now["purchase"]["state"] == "to_check" and not now["can_add_to_purchases"]
    (draft,) = get(pg, f"/api/v1/b/{biz}/purchase-drafts?file_id={file_id}").json()["drafts"]
    assert post(pg, f"/api/v1/b/{biz}/purchase-drafts/{draft['id']}/discard").status_code in (200, 204)
    assert one(shop, "fee.pdf")["purchase"]["state"] == "discarded"


def test_a_photo_goes_to_purchases_when_the_seller_says_it_is_a_bill(shop):  # noqa: F811
    pg, biz, _ = shop
    staged(shop, [("Nov/bills/bill.jpeg", PHOTO)])
    photo = one(shop, "bill.jpeg")
    assert photo["can_add_to_purchases"] and photo["can_mark_non_gst"]
    file_id = move(shop, photo).json()["file_id"]
    run_jobs(shop)
    now = one(shop, "bill.jpeg")
    assert (now["reject_reason"], now["purchase"]["state"], now["can_mark_non_gst"]) == ("bill_by_seller", "to_check", False)
    (f,) = get(pg, f"/api/v1/b/{biz}/purchase-files").json()["files"]
    assert (f["id"], f["kind"], f["status"]) == (file_id, "image", "read")
    assert scalar(pg.owner, "select count(*) from platform.audit_log where action = 'imports.upload_is_bill'") == 1
    assert scalar(pg.owner, "select count(*) from imports.import_runs") == 0  # never a sale


def test_a_bill_already_in_purchases_is_not_added_twice(shop):  # noqa: F811
    pg, biz, _ = shop
    bill = dict(month_of_pdfs())["bills/fee.pdf"]
    (draft,) = read_as(shop, "from-email.pdf", bill, "business_use")
    staged(shop, [("Nov/Amazon/fee.pdf", bill)])
    fee = one(shop, "fee.pdf")
    assert fee["purchase"] == {"file_id": draft["file_id"], "purpose": "business_use", "state": "to_check"}
    assert not fee["can_add_to_purchases"]
    assert move(shop, fee).json()["file_id"] == draft["file_id"]
    assert scalar(pg.owner, "select count(*) from imports.purchase_files") == 1


def zipped(shop_, bill, name="rqxdz_Nov.pdf"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"invoices/{name}", bill)
    upload(shop_, "meesho", "invoice-rqxdz.zip", buf.getvalue(), "application/zip")
    run_jobs(shop_)
    return one(shop_, "invoice-rqxdz.zip")


def test_a_zipped_bill_is_named_and_its_preview_shows_the_bill(shop):  # noqa: F811  # #956
    pg, biz, _ = shop
    bill = dict(month_of_pdfs())["bills/fee.pdf"]
    up = zipped(shop, bill)
    assert (up["reject_reason"], up["inside"], up["can_add_to_purchases"]) == ("bill_to_you", "rqxdz_Nov.pdf", True)
    look = get(pg, f"/api/v1/b/{biz}/uploads/{up['id']}/preview").json()
    assert (look["kind"], look["file_name"]) == ("pdf", "rqxdz_Nov.pdf")
    assert pg.client.get(look["url"]).content == bill
    file_id = move(shop, up, purpose="resale").json()["file_id"]
    (f,) = get(pg, f"/api/v1/b/{biz}/purchase-files").json()["files"]
    assert (f["id"], f["file_name"], f["purpose"]) == (file_id, "rqxdz_Nov.pdf", "resale")


def test_a_zip_whose_bill_is_already_in_purchases_is_not_offered(shop):  # noqa: F811  # #956
    pg, _, _ = shop
    bill = dict(month_of_pdfs())["bills/fee.pdf"]
    (draft,) = read_as(shop, "from-email.pdf", bill, "business_use")
    up = zipped(shop, bill)
    assert up["purchase"] == {"file_id": draft["file_id"], "purpose": "business_use", "state": "to_check"}
    assert not up["can_add_to_purchases"]
    assert move(shop, up).json()["file_id"] == draft["file_id"]
    assert scalar(pg.owner, "select count(*) from imports.purchase_files") == 1


def test_the_list_marks_a_bill_that_is_already_confirmed(shop):  # noqa: F811
    pg, biz, _ = shop
    (first,) = read_as(shop, "a.pdf", invoice("SUP-1"), "resale")
    assert post(pg, f"/api/v1/b/{biz}/purchase-drafts/{first['id']}/confirm", confirm_body(first)).status_code in (200, 201)
    read_as(shop, "b.pdf", invoice("SUP-1") + b"\n%again", "resale")
    read_as(shop, "c.pdf", invoice("G-2"), "resale")
    drafts = get(pg, f"/api/v1/b/{biz}/purchase-drafts?open_only=true").json()["drafts"]
    assert {d["file_name"]: d["already_confirmed"] for d in drafts} == {"b.pdf": True, "c.pdf": False}


def test_a_sale_cannot_be_called_a_bill(shop):  # noqa: F811
    staged(shop, [month_of_pdfs()[0]])
    sale = one(shop, "INV-1.pdf")
    assert not sale["can_add_to_purchases"] and move(shop, sale).status_code == 409


FEES = gstin("29AACCF6368D1Z")  # a PAN on the marketplace fee list (D-226)


def fee_pdf(number, seller=FEES):
    return pdf([invoice_page(number, seller=seller, buyer=GSTIN)])


def drafts_in(shop_, purpose):
    pg, biz, _ = shop_
    return [d["doc_number"] for d in get(pg, f"/api/v1/b/{biz}/purchase-drafts?open_only=true&purpose={purpose}").json()["drafts"]]


def test_a_marketplaces_fee_bill_goes_under_marketplace_fees_unless_the_seller_says_otherwise(shop):  # noqa: F811
    """D-226: sorted from a zip, zipped alone, and on a marketplace's card: each is known for a fee bill, and is added
    with no section asked. It still waits for the seller to confirm it, and a section the seller names wins."""
    pg, biz, _ = shop
    staged(shop, [("Nov/Amazon/fee.pdf", fee_pdf("FEE-1")), ("Nov/Amazon/goods.pdf", fee_pdf("G-1", xl.OTHER)),
                  ("Nov/Amazon/told.pdf", fee_pdf("FEE-2"))])
    zip_ = zipped(shop, fee_pdf("FEE-3"))
    upload(shop, "meesho", "card.pdf", fee_pdf("FEE-4"), "application/pdf")
    run_jobs(shop)
    ups = {u["file_name"]: u for u in uploads_of(shop)}
    assert {n: u["reject_reason"] for n, u in ups.items()} == {
        "fee.pdf": "bill_marketplace_fee", "goods.pdf": "bill_to_you", "told.pdf": "bill_marketplace_fee",
        "invoice-rqxdz.zip": "bill_marketplace_fee", "card.pdf": "bill_marketplace_fee"}
    assert zip_["inside"] == "rqxdz_Nov.pdf" and "Marketplace fees" in zip_["reject_message"]
    went = {n: move(shop, u, **({"purpose": "business_use"} if n == "told.pdf" else {})).json()["purpose"]
            for n, u in ups.items()}
    assert went == {"fee.pdf": "marketplace_fees", "goods.pdf": "business_use", "told.pdf": "business_use",
                    "invoice-rqxdz.zip": "marketplace_fees", "card.pdf": "marketplace_fees"}
    run_jobs(shop)
    assert sorted(drafts_in(shop, "marketplace_fees")) == ["FEE-1", "FEE-3", "FEE-4"]
    assert sorted(drafts_in(shop, "business_use")) == ["FEE-2", "G-1"]
    assert scalar(pg.owner, "select count(*) from imports.purchase_reviews") == 0  # nothing is confirmed by itself


def test_a_fee_bill_already_in_another_section_is_not_moved(shop):  # noqa: F811
    bill = fee_pdf("FEE-9")
    (draft,) = read_as(shop, "from-email.pdf", bill, "resale")
    staged(shop, [("Nov/Amazon/fee.pdf", bill)])
    done = move(shop, one(shop, "fee.pdf")).json()
    assert (done["file_id"], done["purpose"]) == (draft["file_id"], "resale")


def test_a_pdf_that_also_holds_another_suppliers_bill_is_not_taken_for_a_fee_bill(shop):  # noqa: F811
    both = pdf([invoice_page("FEE-1", seller=FEES, buyer=GSTIN), invoice_page("G-1", seller=xl.OTHER, buyer=GSTIN)])
    staged(shop, [("Nov/both.pdf", both)])
    assert one(shop, "both.pdf")["reject_reason"] == "bill_to_you"


FLIPKART = gstin("29AACCF0683K1Z")


def flipkart(title, number, amounts, original=None):
    """A page laid out like Flipkart's fee papers (#965), for this business. Every number and amount is made up."""
    right = ([(350, 616, "Credit Note Date: 31-08-2026"), (350, 604, "Credit Note #:"), (350, 592, number),
              (350, 580, "Original Invoice #:"), (350, 568, original)] if original
             else [(350, 616, "Invoice Date: 31-08-2026"), (350, 604, f"Invoice #: {number}")])
    value, igst, total = amounts
    items = [*layout.letterhead(title), *layout.buyer(right), *layout.heading(), *layout.row(466, "Fixed Fee", value, igst, total),
             (203, 452, "Total"), (243, 452, value), (430, 452, igst), (537, 452, total)]
    return pdf([[(x, y, t.replace(layout.SUPPLIER, FLIPKART).replace(layout.OWN, GSTIN)) for x, y, t in items]])


def test_a_flipkart_fee_invoice_and_its_credit_note_go_under_marketplace_fees_and_the_note_stays_a_note(shop):  # noqa: F811
    """D-226 with D-228: both are known on upload. The credit note is recorded as a note, which lowers the credit, and is
    never counted as a bill."""
    pg, biz, _ = shop
    staged(shop, [("Nov/Flipkart/commission.pdf", flipkart("Commission/Tax Invoice", "DEMOR01", ("50.00", "9.00", "59.00"))),
                  ("Nov/Flipkart/credit.pdf", flipkart("CREDIT NOTE", "DEMOC01", ("24.00", "4.32", "28.32"), "DEMOR01"))])
    for name in ("commission.pdf", "credit.pdf"):
        up = one(shop, name)
        assert (up["section"], up["reject_reason"]) == ("flipkart", "bill_marketplace_fee")
        assert move(shop, up).json()["purpose"] == "marketplace_fees"
    run_jobs(shop)
    listed = get(pg, f"/api/v1/b/{biz}/purchase-drafts?open_only=true&purpose=marketplace_fees").json()["drafts"]
    read = {d["doc_type"]: d for d in listed}
    assert {k: d["doc_number"] for k, d in read.items()} == {"Invoice": "DEMOR01", "Credit note": "DEMOC01"}
    note = read["Credit note"]
    assert note["original_number"] == "DEMOR01"
    body = {"kind": "credit", "supplier_gstin": note["supplier_gstin"], "supplier_name": "Demo Marketplace",
            "note_number": note["doc_number"], "note_date": "2026-08-31", "original_number": note["original_number"],
            "purpose": "marketplace_fees", "reverse_charge": False, "taxable_value": "24.00", "igst": "4.32"}
    made = post(pg, f"/api/v1/b/{biz}/purchase-drafts/{note['id']}/note", body)
    assert made.status_code == 201, made.text
    assert (made.json()["kind"], made.json()["purpose"], made.json()["tax_total"]) == ("credit", "marketplace_fees", "4.32")
    assert one(shop, "credit.pdf")["purchase"]["state"] == "noted"
    assert scalar(pg.owner, "select count(*) from imports.purchase_reviews") == 0
