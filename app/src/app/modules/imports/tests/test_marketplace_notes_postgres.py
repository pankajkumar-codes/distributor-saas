"""Flipkart cash back and Meesho price cuts in the return (#906, #907, D-213), from the uploaded file to the built GSTR-1.
Skipped unless PG_ADMIN_URL is set."""

import uuid
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.modules.filing.interface import build_return, instances_between
from platform_common.clock import IST, FrozenClock

from .conftest import PG_ADMIN_URL, as_user, ctx, user_id
from .fixtures import amazon as fxa
from .fixtures import flipkart as fxf
from .fixtures import meesho as fx
from .fixtures.pdf import pdf
from .test_doc_numbers import workbook as numbers_book
from .test_marketplace_confirm_postgres import (  # noqa: F401  (real_readers is a fixture)
    FULL, check, confirm, monthly, on_day, q, real_readers, stage_meesho)
from .test_parse_postgres import GSTIN
from .test_uploads_postgres import run_jobs, shop, upload  # noqa: F401  (the shop fixture)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
BEFORE, FROM = (2026, 12, 28), (2026, 12, 29)


def returned(note):
    """The debit note Flipkart lists when an order with a bank offer comes back: the same note, negative."""
    return {**note, "Document Type": "Debit Note", "Document Sub Type": "Return",
            **{k: f"-{note[k]}" for k in ("Invoice Amount", "Taxable Value", "CGST Amount", "SGST (or UTGST) Amount")}}


def flipkart(shop, sales, notes, name="fk.xlsx", again=False):  # noqa: F811
    """`again`: a fresh download of the same report. Its bytes differ, so it isn't taken for the file already uploaded."""
    pg, _, _ = shop
    before = {r.id for r in q(pg, "select id from imports.import_runs")}
    upload(shop, "flipkart", name, fxf.workbook(sales, notes, help_sheet=not again), XLSX)
    run_jobs(shop)
    runs = [r for r in q(pg, "select id, report_type from imports.import_runs") if r.id not in before]
    return {r.report_type: str(r.id) for r in runs}


def july(shop):  # noqa: F811
    pg, biz, _ = shop
    with pg.app_rw.begin() as c:
        ctx(c, user_id(pg.owner, "alice"), biz)
        tx = Session(bind=c)
        inst = [i for i in instances_between(tx, GSTIN, date(2026, 7, 1), date(2026, 7, 31)) if i.form == "GSTR1"][0]
        return build_return(tx, inst)


def ok(shop, run_id):  # noqa: F811
    done = confirm(shop, run_id)
    assert done.status_code == 200, (done.text, check(shop, run_id)["blockers"])
    return done.json()


def test_cash_back_adds_to_its_sale_in_tables_7_12_and_14_whichever_sheet_is_added_first(shop):  # noqa: F811
    pg, biz, _ = shop
    on_day(shop, FROM)
    monthly(shop)
    runs = flipkart(shop, [fxf.sale("1", gstin=GSTIN, hsn=FULL), fxf.sale("2", gstin=GSTIN, hsn=FULL)],
                    [fxf.note("LY1", gstin=GSTIN), fxf.note("LY2", gstin=GSTIN, item="2"),
                     returned(fxf.note("LZ1", gstin=GSTIN, item="2"))])
    assert ok(shop, runs["cashback"])["documents"] == 3
    ok(shop, runs["orders"])
    r = pg.client.put(f"/api/v1/b/{biz}/marketplace-settings/default-unit/flipkart", json={"value": "PCS"}, headers=as_user("alice"))
    assert r.status_code == 200
    r = pg.client.put(f"/api/v1/b/{biz}/marketplace-settings/flipkart-gstin", json={"value": "29AABCF1234F1CB"},
                      headers=as_user("alice"))
    assert r.status_code == 200
    b = july(shop)
    (row,) = b.sections.b2cs
    assert row.amounts.taxable_value == Decimal("208.47") and row.amounts.cgst == row.amounts.sgst == Decimal("18.76")
    (hsn,) = b.sections.hsn_b2c  # one row: the notes change its value, never its quantity
    assert (hsn.hsn, hsn.quantity, hsn.amounts.taxable_value) == (FULL, 2, Decimal("208.47"))
    assert b.gap.is_zero()
    (eco,) = b.sections.eco  # Table 14
    assert eco.amounts.taxable_value == Decimal("208.47")


def test_a_cash_back_note_takes_its_orders_product_unit(shop):  # noqa: F811
    pg, biz, _ = shop
    on_day(shop, FROM)
    monthly(shop)
    for run_id in flipkart(shop, [fxf.sale("1", gstin=GSTIN, hsn=FULL)], [fxf.note("LY1", gstin=GSTIN)]).values():
        ok(shop, run_id)
    body = {"code": "sku-1", "name": "Some made up item", "hsn": "6109", "uqc": "KGS", "sale_rate": "100", "mrp": "118",
            "tax_category": "taxable", "rate": {"rate": "18", "valid_from": "2026-04-01"}}
    assert pg.client.post(f"/api/v1/b/{biz}/products", json=body,
                          headers={**as_user("alice"), "Idempotency-Key": uuid.uuid4().hex}).status_code == 201
    assert {ln.uqc for ln in july(shop).lines} == {"KGS"}


def test_cash_back_for_an_order_with_no_sales_report_row_asks_for_that_report(shop):  # noqa: F811
    on_day(shop, FROM)
    monthly(shop)
    runs = flipkart(shop, [fxf.sale("1", gstin=GSTIN, hsn=FULL)], [fxf.note("LY9", gstin=GSTIN, item="9")])
    labels = {b["code"]: b["label"] for b in check(shop, runs["cashback"])["blockers"]}
    assert "Sales Report" in labels["cashback_sale_missing"]
    flipkart(shop, [fxf.sale("9", gstin=GSTIN, hsn=FULL)], [], name="june.xlsx")
    assert check(shop, runs["cashback"])["blockers"] == []


@pytest.mark.parametrize("confirmed_before", [False, True])
def test_a_file_uploaded_before_the_change_is_counted_when_added_or_when_uploaded_again(shop, confirmed_before):  # noqa: F811
    on_day(shop, BEFORE)
    monthly(shop)
    sales, notes = [fxf.sale("1", gstin=GSTIN, hsn=FULL)], [fxf.note("LY1", gstin=GSTIN)]
    runs = flipkart(shop, sales, notes)
    if confirmed_before:
        ok(shop, runs["orders"])
        assert ok(shop, runs["cashback"])["documents"] == 0
        assert july(shop).liability.taxable_value == 100
    on_day(shop, FROM)
    if confirmed_before:
        runs = flipkart(shop, sales, notes, name="again.xlsx", again=True)
    for run_id in runs.values():
        ok(shop, run_id)
    assert july(shop).liability.taxable_value == Decimal("108.47")


def test_a_file_added_twice_never_counts_its_cash_back_twice(shop):  # noqa: F811
    on_day(shop, FROM)
    monthly(shop)
    sales, notes = [fxf.sale("1", gstin=GSTIN, hsn=FULL)], [fxf.note("LY1", gstin=GSTIN)]
    for again in (False, True):
        for run_id in flipkart(shop, sales, notes, again=again).values():
            ok(shop, run_id)
    assert july(shop).liability.taxable_value == Decimal("108.47")


def test_a_meesho_price_cut_and_a_return_of_the_same_order_both_come_off(shop):  # noqa: F811
    pg, _, _ = shop
    on_day(shop, FROM)
    monthly(shop)
    amounts = {"taxable": "100", "tax": "18", "invoice": "118"}
    sales = fx.workbook([fx.sale("1", gstin=GSTIN, hsn=FULL, **amounts), fx.sale("2", gstin=GSTIN, hsn=FULL, **amounts),
                         fx.adjustment("2", gstin=GSTIN, hsn=FULL)])
    back = fx.workbook([fx.sale("2", gstin=GSTIN, hsn=FULL, cancel_return_date="2026-07-20 00:00:00", taxable="91.53",
                                tax="16.47", invoice="108")], headers=fx.RETURN_HEADERS)
    upload(shop, "meesho", "july.zip", fxa.zipped({"tcs_sales.xlsx": sales, "tcs_sales_return.xlsx": back}), "application/zip")
    run_jobs(shop)
    for (run_id,) in q(pg, "select id from imports.import_runs order by report_type"):
        ok(shop, str(run_id))
    b = july(shop)
    assert b.liability.taxable_value == 100  # 200 - 8.47 - 91.53
    assert {(ln.doc_number, ln.note_type) for ln in b.lines if ln.doc_kind == "credit_note"} == {
        ("SO-2_1", None), ("SO-2_1 PC 2026-07", "price_cut")}
    assert b.gap.is_zero()


def test_from_29_dec_the_upload_job_itself_takes_cash_back_and_price_cuts_as_sales_rows(shop, monkeypatch):  # noqa: F811
    """The other tests' files are read on 28 Dec (conftest `job_day`) and counted when added; here the job reads on 29 Dec."""
    pg, _, _ = shop
    on_day(shop, FROM)
    monkeypatch.setattr("app.modules.imports.uploads.get_clock", lambda: FrozenClock(datetime(*FROM, 12, tzinfo=IST)))
    monthly(shop)
    runs = flipkart(shop, [fxf.sale("1", gstin=GSTIN, hsn=FULL)], [fxf.note("LY1", gstin=GSTIN)])
    cuts = stage_meesho(shop, [fx.sale("1", gstin=GSTIN, hsn=FULL), fx.adjustment("1", gstin=GSTIN, hsn=FULL)])
    assert {(r.status, r.hold_reason) for r in q(pg, "select status, hold_reason from imports.import_rows")} == {("new", None)}
    for run_id in (*runs.values(), cuts):
        ok(shop, run_id)
    assert {r.note_type for r in q(pg, "select note_type from imports.documents where doc_kind <> 'invoice'")} == {
        "bank_offer_credit_note", "price_cut"}
    assert july(shop).liability.taxable_value == Decimal("270.34")  # 100 + 8.47 cash back, 170.34 less an 8.47 price cut


def test_an_august_price_cut_on_a_july_order_never_clashes_with_the_july_sale(shop):  # noqa: F811
    on_day(shop, FROM)
    monthly(shop)
    ok(shop, stage_meesho(shop, [fx.sale("1", gstin=GSTIN, hsn=FULL)]))
    second = stage_meesho(shop, [fx.adjustment("1", gstin=GSTIN, hsn=FULL, month_number="8")])
    pg, _, _ = shop
    second = str(q(pg, "select id from imports.import_runs where status = 'staged'")[0].id)
    out = check(shop, second)
    assert out["blockers"] == [] and "meesho_month_differs" not in [n["code"] for n in out["notes"]]
    ok(shop, second)
    (doc,) = q(pg, "select doc_date, supply_class from imports.documents where note_type = 'price_cut'")
    assert (doc.doc_date, doc.supply_class) == (date(2026, 8, 31), "B2CS")


def test_a_price_cut_takes_the_date_on_its_pdf_when_the_invoice_zip_came_first(shop):  # noqa: F811  # #907
    pg, _, _ = shop
    on_day(shop, FROM)
    monthly(shop)
    row = fx.adjustment("1", gstin=GSTIN, hsn=FULL)
    listed = numbers_book(("CREDIT_DISCOUNT", "2026-07-03 10:00:00", row["sub_order_num"], "Toy", "950300", "abcde27CM1"))
    note = pdf([[(40, 700, "Credit Note No: abcde27CM1"), (40, 680, "Credit Note Date: 16-07-2026 19:01:56"),
                 (40, 660, "Invoice No and Date: abcde2779 12-07-2026 10:13:26")]])
    upload(shop, "meesho", "TAX_INVOICE.zip", fxa.zipped({"Tax_invoice_details.xlsx": listed, "abcde27CM1.pdf": note}),
           "application/zip")
    run_jobs(shop)
    ok(shop, stage_meesho(shop, [row]))
    assert [d.doc_date for d in q(pg, "select doc_date from imports.documents where note_type = 'price_cut'")] == [date(2026, 7, 16)]


def test_a_state_meesho_spells_its_own_way_is_read_and_an_unknown_one_waits_for_the_seller(shop):  # noqa: F811  # #918
    pg, _, _ = shop
    on_day(shop, FROM)
    monthly(shop)
    run_id = stage_meesho(shop, [fx.sale("1", gstin=GSTIN, hsn=FULL, state="CHATTISGARH"),
                                 fx.sale("2", gstin=GSTIN, hsn=FULL, state="Nowhere")])
    assert [(r.status, r.hold_reason) for r in q(pg, "select status, hold_reason from imports.import_rows order by row_number")] == [
        ("new", None), ("held", "unknown_state")]
    assert [b["code"] for b in check(shop, run_id)["blockers"]] == ["rows_undecided"]


def test_a_held_row_the_seller_fixed_is_not_counted_again_when_the_report_is_uploaded_again(shop):  # noqa: F811  # #919
    pg, biz, _ = shop
    on_day(shop, FROM)
    monthly(shop)
    for again in (False, True):
        runs = flipkart(shop, [fxf.sale("1", gstin=GSTIN, hsn="")], [], again=again)
        for r in q(pg, f"select id from imports.import_rows where run_id = '{runs['orders']}' and status = 'held'"):
            done = pg.client.post(f"/api/v1/b/{biz}/rows/{r.id}/resolve", json={"action": "enter_hsn", "value": FULL, "note": "x"},
                                  headers={**as_user("alice"), "Idempotency-Key": uuid.uuid4().hex})
            assert done.status_code == 200, done.text
        ok(shop, runs["orders"])
        assert july(shop).liability.taxable_value == 100
    # the same row held again with another value: refused, never added beside the first
    runs = flipkart(shop, [fxf.sale("1", gstin=GSTIN, hsn="", taxable="120.0", invoice="141.6")], [])
    (held,) = q(pg, f"select id from imports.import_rows where run_id = '{runs['orders']}' and status = 'held'")
    pg.client.post(f"/api/v1/b/{biz}/rows/{held.id}/resolve", json={"action": "enter_hsn", "value": FULL, "note": "x"},
                   headers={**as_user("alice"), "Idempotency-Key": uuid.uuid4().hex})
    assert [b["code"] for b in check(shop, runs["orders"])["blockers"]] == ["document_differs_from_confirmed"]
