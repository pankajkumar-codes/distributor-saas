"""A marketplace's own GSTR-1 summary from the upload to check C-25 (#910), and a price-cut note's printed date (#907), on
PostgreSQL. Skipped unless PG_ADMIN_URL is set. Made-up figures."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.modules.filing.interface import run_checks
from app.modules.imports.interface import platform_report_gaps, summary_unit
from app.modules.imports.summaries import months_without_b2b

from .conftest import PG_ADMIN_URL, as_user, ctx, new_business, scalar, user_id
from .fixtures import amazon as fxa
from .fixtures import flipkart as fxf
from .test_confirm_postgres import confirm
from .test_marketplace_confirm_postgres import (  # noqa: F401  (real_readers is a fixture)
    FULL,
    monthly,
    on_day,
    q,
    real_readers,
    stage_amazon,
    switch_on,
)
from .test_marketplace_notes_postgres import FROM, flipkart, july, ok
from .test_parse_postgres import GSTIN
from .test_summaries import FLIPKART_GSTIN, sold
from .test_summaries import amazon as amazon_summary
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


def test_amazons_unit_and_gstin_come_from_its_workbook_and_the_seller_can_choose_another(shop, monkeypatch):  # noqa: F811  # #934
    """C-18 and C-21 clear with nothing typed once Amazon's workbook is in; what no file states is listed in `to_fill`."""
    pg, biz, _ = shop
    on_day(shop, (2026, 12, 8))
    switch_on(monkeypatch)
    monthly(shop)
    sale = fxa.sale("1", gstin=GSTIN, hsn=FULL, inv="IN-1", intra=False, state="MAHARASHTRA")
    run_id = stage_amazon(shop, "MTR_B2C-JULY-2026-1.csv", fxa.csv_bytes(fxa.B2C_HEADERS, [sale]))
    assert confirm(shop, run_id).status_code == 200
    base = f"/api/v1/b/{biz}"
    inst = next(r["instance_id"] for r in get(pg, f"{base}/returns?fy=2026-27").json()["returns"]
                if r["form"] == "GSTR1" and r["period"] == "2026-07")

    def seen():
        d = get(pg, f"{base}/returns/{inst}").json()
        return {f["code"] for f in d["findings"]} & {"C-18", "C-21"}, d["to_fill"], d

    codes, fill, d = seen()
    assert codes == {"C-18", "C-21"}
    assert fill == {"units": ["amazon"], "operator_gstins": ["amazon"], "unit_hint": None}
    assert [(f["code"], f["kind"]) for f in d["ca_flags"]] == [("exports_sez_rcm", "portal"), ("marketplace_reports", "note")]
    # A unit already chosen for other sales is offered here, never applied.
    put = lambda m, v: pg.client.put(f"{base}/marketplace-settings/default-unit/{m}", json={"value": v}, headers=as_user("alice"))  # noqa: E731
    assert put("flipkart", "NOS").status_code == 200
    codes, fill, _ = seen()
    assert codes == {"C-18", "C-21"} and fill["unit_hint"] == "NOS"

    up, _ = upload(shop, "amazon", "GSTR1-JULY-2026-A1-X.xlsx", amazon_summary(GSTIN), XLSX)
    run_jobs(shop)
    assert get(pg, f"{base}/uploads/{up}").json()["status"] == "parsed"
    codes, fill, d = seen()
    assert codes == set() and fill == {"units": [], "operator_gstins": [], "unit_hint": None}
    units = lambda: {r["uqc"] for r in get(pg, f"{base}/returns/{inst}/sections/hsn_b2c").json()["rows"]}  # noqa: E731
    assert units() == {"PCS"}
    # The seller's own choice for Amazon wins over the workbook's.
    assert put("amazon", "NOS").status_code == 200
    assert units() == {"NOS"}
    # Another business never sees the summary's unit.
    other = new_business(pg, "olga")
    with pg.app_rw.begin() as c:
        ctx(c, user_id(pg.owner, "olga"), other)
        assert summary_unit(Session(bind=c), "amazon") is None


def gaps(shop, platforms=("amazon", "flipkart")):  # noqa: F811
    pg, biz, _ = shop
    with pg.app_rw.begin() as c:
        ctx(c, user_id(pg.owner, "alice"), biz)
        return [(g.platform, g.reports, g.not_added) for g in platform_report_gaps(Session(bind=c), platforms, [date(2026, 7, 1)])]


def test_an_empty_cash_back_sheet_is_not_a_report_left_to_add(shop):  # noqa: F811  # #942
    on_day(shop, FROM)
    monthly(shop)
    runs = flipkart(shop, [fxf.sale("1", gstin=GSTIN, hsn=FULL)], [])
    ok(shop, runs["orders"])
    assert gaps(shop, ["flipkart"]) == []


def test_a_cash_back_sheet_with_a_row_is_still_named_until_it_is_added(shop):  # noqa: F811
    on_day(shop, FROM)
    monthly(shop)
    runs = flipkart(shop, [fxf.sale("1", gstin=GSTIN, hsn=FULL)], [fxf.note("LY1", gstin=GSTIN)])
    ok(shop, runs["orders"])
    assert gaps(shop, ["flipkart"]) == [("flipkart", ("cashback",), True)]


def test_amazons_b2b_report_is_not_asked_for_when_its_workbook_shows_no_business_sale(shop, monkeypatch):  # noqa: F811  # #943
    pg, _, _ = shop
    on_day(shop, (2026, 12, 8))
    switch_on(monkeypatch)
    monthly(shop)
    sale = fxa.sale("1", gstin=GSTIN, hsn=FULL, inv="IN-1", intra=False, state="MAHARASHTRA")
    run_id = stage_amazon(shop, "MTR_B2C-JULY-2026-1.csv", fxa.csv_bytes(fxa.B2C_HEADERS, [sale]))
    assert confirm(shop, run_id).status_code == 200
    asked, settled = [("amazon", ("mtr_b2b",), False)], []

    def after(name, **sheets):
        upload(shop, "amazon", name, amazon_summary(GSTIN, **sheets), XLSX)
        run_jobs(shop)
        return gaps(shop, ["amazon"])

    assert gaps(shop, ["amazon"]) == asked
    assert after("GSTR1-AUGUST-2026-A1-X.xlsx", b2b=(), notes=()) == asked  # another month's workbook
    assert after("GSTR1-JULY-2026-A1-X.xlsx", b2b=(), notes=()) == settled
    assert after("GSTR1-JULY-2026-A2-X.xlsx", notes=()) == asked  # the newest one lists a business sale
    other = new_business(pg, "olga")
    with pg.app_rw.begin() as c:
        ctx(c, user_id(pg.owner, "olga"), other)
        assert months_without_b2b(Session(bind=c), ["2026-07"]) == set()  # another business never sees it

