"""A marketplace's own GSTR-1 summary from the upload to check C-25 (#910), and a price-cut note's printed date (#907), on
PostgreSQL. Skipped unless PG_ADMIN_URL is set. Made-up figures."""

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.modules.filing.interface import run_checks

from .conftest import PG_ADMIN_URL, ctx, new_business, scalar, user_id
from .fixtures import flipkart as fxf
from .test_marketplace_confirm_postgres import FULL, monthly, on_day, q, real_readers  # noqa: F401  (a fixture)
from .test_marketplace_notes_postgres import FROM, flipkart, july, ok
from .test_parse_postgres import GSTIN
from .test_summaries import FLIPKART_GSTIN, sold
from .test_summaries import flipkart as summary
from .test_uploads_postgres import get, run_jobs, shop, upload  # noqa: F401  (the shop fixture)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
JULY = "GSTR return report - Jul 1 2026 To Jul 31 2026.xlsx"


def found(shop, build):  # noqa: F811
    pg, biz, _ = shop
    with pg.app_rw.begin() as c:
        ctx(c, user_id(pg.owner, "alice"), biz)
        return [f.message for f in run_checks(Session(bind=c), build) if f.code == "C-25"]


def add_summary(shop, data, name=JULY):  # noqa: F811
    up, _ = upload(shop, "flipkart", name, data, XLSX)
    run_jobs(shop)
    pg, biz, _ = shop
    return get(pg, f"/api/v1/b/{biz}/uploads/{up}").json()


def test_a_missing_cash_back_shows_as_a_difference_and_goes_once_it_is_added(shop):  # noqa: F811
    pg, biz, _ = shop
    on_day(shop, FROM)
    monthly(shop)
    runs = flipkart(shop, [fxf.sale("1", gstin=GSTIN, hsn=FULL)], [fxf.note("LY1", gstin=GSTIN)])
    ok(shop, runs["orders"])
    before = july(shop)
    sale = before.sections.b2cs[0].amounts
    ok(shop, runs["cashback"])
    full = july(shop).sections.b2cs[0].amounts
    assert full.taxable_value > sale.taxable_value

    got = add_summary(shop, summary(sold(str(sale.taxable_value), "0", str(sale.cgst), gstin=GSTIN)))
    assert (got["status"], got["run_ids"], got["doc_numbers"]) == ("parsed", [], 0)
    assert got["note"].startswith("Read Flipkart's own GSTR-1 summary for July 2026.")
    b = july(shop)
    (msg,) = found(shop, b)
    assert f"sales before tax {sale.taxable_value} in the summary, {full.taxable_value} in Kartaa" in msg
    # The newest summary of the month is the one compared, and nothing it holds is ever added to the sales.
    add_summary(shop, summary(sold(str(full.taxable_value), "0", str(full.cgst), gstin=GSTIN), amended=[[GSTIN, "5", "18", "June 2026"]]))
    b = july(shop)
    (msg,) = found(shop, b)
    assert "lists 1 corrected sale of an earlier month (June 2026)" in msg
    assert b.sections.b2cs[0].amounts == full
    # Flipkart's GSTIN comes from the summary until the seller enters one.
    assert b.sections.b2cs[0].operator_gstin == FLIPKART_GSTIN


def test_a_summary_with_no_month_in_its_name_is_placed_by_its_invoice_numbers(shop):  # noqa: F811
    pg, biz, _ = shop
    on_day(shop, FROM)
    monthly(shop)
    runs = flipkart(shop, [fxf.sale("1", gstin=GSTIN, hsn=FULL)], [])
    ok(shop, runs["orders"])
    number = q(pg, "select doc_number from imports.documents")[0].doc_number
    got = add_summary(shop, summary(sold("9999", "0", "0", gstin=GSTIN), series=[[GSTIN, number, number, "1"]]), "Flipkart.xlsx")
    assert "finds it from the invoice numbers" in got["note"]
    (msg,) = found(shop, july(shop))
    assert "for July 2026 doesn't match" in msg and "sales before tax 9999.00 in the summary" in msg


def test_another_gstins_summary_is_refused_and_no_other_business_sees_one(shop):  # noqa: F811
    pg, biz, _ = shop
    assert add_summary(shop, summary(sold(gstin="29AAAAA0000A1Z4")))["reject_reason"] == "wrong_gstin"
    assert add_summary(shop, summary(sold(gstin=GSTIN)), "again " + JULY)["status"] == "parsed"
    other = new_business(pg, "olga")
    for sub, b, n in (("olga", other, 0), ("alice", biz, 1)):
        with pg.app_rw.begin() as c:
            ctx(c, user_id(pg.owner, sub), b)
            assert c.execute(text("select count(*) from imports.marketplace_summaries")).scalar() == n
    assert scalar(pg.owner, "select taxable_value from imports.marketplace_summaries") == Decimal("231.36")
