"""The Marketplace fees section of Purchase invoices (#962, D-226), on PostgreSQL as app_rw. Skipped unless PG_ADMIN_URL
is set. Synthetic PDFs only; the supplier GSTIN carries a marketplace PAN from the reference-data fee list."""

import pytest
from sqlalchemy import text

from app.modules.imports import purchases

from .conftest import PG_ADMIN_URL
from .fixtures.pdf import invoice_page, pdf
from .test_purchase_move_postgres import move, open_ids
from .test_purchase_sections_postgres import products, read_as, use_line
from .test_purchases_postgres import TWO_LINES, confirm_body, gstin, invoice, shop  # noqa: F401  (shop is a fixture)
from .test_uploads_postgres import get, post
from .test_uploads_postgres import shop as plain_shop  # noqa: F401  (a fixture shop needs)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

FEES = gstin("29AACCF6368D1Z")  # a marketplace's PAN, as on its fee invoices


def fee_invoice(number):
    return pdf([invoice_page(number, seller=FEES, lines=TWO_LINES)])


def drafts(pg, biz, purpose):
    return get(pg, f"/api/v1/b/{biz}/purchase-drafts?open_only=true&purpose={purpose}").json()["drafts"]


def test_the_fee_list_matches_on_the_pan_only():
    pans = frozenset({"AACCF6368D"})
    assert purchases.is_marketplace_fee(FEES, pans) and purchases.is_marketplace_fee(" " + FEES.lower(), pans)
    assert not purchases.is_marketplace_fee("29AACCF6368", pans) and not purchases.is_marketplace_fee(None, pans)
    assert not purchases.is_marketplace_fee(gstin("19ABCDE1234F1Z"), pans)


def test_a_fee_bill_elsewhere_is_suggested_moves_and_confirms_with_no_product(shop):  # noqa: F811
    pg, biz, _ = shop
    (fee,) = read_as(shop, "meesho-fees.pdf", fee_invoice("MLI-1"), "business_use")
    (goods,) = read_as(shop, "goods.pdf", invoice("G-1"), "business_use")
    listed = {d["file_id"]: d["suggested_purpose"] for d in drafts(pg, biz, "business_use")}
    assert listed == {fee["file_id"]: "marketplace_fees", goods["file_id"]: None}  # only the marketplace's bill
    assert move(pg, biz, [fee["file_id"]], "marketplace_fees").status_code == 200
    (there,) = drafts(pg, biz, "marketplace_fees")
    assert there["purpose"] == "marketplace_fees" and there["suggested_purpose"] is None  # already where it belongs
    assert open_ids(pg, biz, "business_use") == {goods["file_id"]}
    fee_lines = [use_line(fee["lines"][0]["id"], product_name="Platform fee"),
                 use_line(fee["lines"][1]["id"], product_name="Shipping fee", taxable_value="100.00", cgst="9.00",
                          sgst="9.00")]
    body = confirm_body(fee, supplier_gstin=FEES, doc_number="MLI-1", purpose="marketplace_fees", lines=fee_lines)
    with_product = confirm_body(fee, supplier_gstin=FEES, doc_number="MLI-1", purpose="marketplace_fees")
    refused = post(pg, f"/api/v1/b/{biz}/purchase-drafts/{fee['id']}/confirm", with_product)
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "business_use_has_no_product"
    before = products(pg)
    done = post(pg, f"/api/v1/b/{biz}/purchase-drafts/{fee['id']}/confirm", body)
    assert done.status_code == 201, done.text
    assert done.json()["purpose"] == "marketplace_fees" and products(pg) == before  # nothing reaches products or stock
    listed = get(pg, f"/api/v1/b/{biz}/purchase-invoices?purpose=marketplace_fees").json()["invoices"]
    assert [i["doc_number"] for i in listed] == ["MLI-1"]
    with pg.owner.connect() as c:
        kinds = c.execute(text("select distinct purpose from imports.v_purchase_lines where business_id = :b"),
                          {"b": biz}).scalars().all()
    assert kinds == ["marketplace_fees"]  # the published view the GSTR-2B check and GSTR-3B read carries it
    # Confirmed: it stays where it is.
    assert move(pg, biz, [fee["file_id"]], "business_use").status_code == 409


def test_a_fee_bill_can_still_be_confirmed_under_another_section(shop):  # noqa: F811
    pg, biz, _ = shop
    (fee,) = read_as(shop, "amazon-fees.pdf", fee_invoice("KA-1"), "business_use")
    body = confirm_body(fee, supplier_gstin=FEES, doc_number="KA-1", purpose="business_use",
                        lines=[use_line(fee["lines"][0]["id"]), use_line(fee["lines"][1]["id"], taxable_value="100.00",
                                                                         cgst="9.00", sgst="9.00")])
    assert post(pg, f"/api/v1/b/{biz}/purchase-drafts/{fee['id']}/confirm", body).status_code == 201  # a suggestion only
