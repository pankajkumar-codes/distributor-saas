"""Confirm for the Meesho and Flipkart reports (D-127, issue #544, slice D2): the mapper is wired, cash back and price
adjustments are set aside when the file is confirmed, documents are written as marketplace documents. The treatment
flag stays false in refdata, so these tests switch the gate on in code only. Skipped unless PG_ADMIN_URL is set."""

import uuid
from datetime import datetime

import pytest
from sqlalchemy import text

from app import api as app_api
from app.modules.imports import readers
from app.modules.imports.readers import register_platform_readers
from platform_common.clock import IST, FrozenClock, get_clock

from .conftest import PG_ADMIN_URL, scalar
from .fixtures import amazon as fxa
from .fixtures import flipkart as fxf
from .fixtures import meesho as fx
from .test_parse_postgres import GSTIN, state
from .test_uploads_postgres import get, post, run_jobs, shop, upload  # noqa: F401  (the shop fixture)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


@pytest.fixture(autouse=True)
def real_readers(monkeypatch):
    monkeypatch.setenv("DEMO_READERS", "1")
    readers.clear_for_tests()
    register_platform_readers()
    yield
    readers.clear_for_tests()


FULL = "61091000"


def on_day(shop, day):  # noqa: F811
    app_api.app.dependency_overrides[get_clock] = lambda: FrozenClock(datetime(*day, 12, tzinfo=IST))


def switch_on(monkeypatch):
    monkeypatch.setattr("app.modules.imports.confirm._treatment_confirmed", lambda *a, **k: True)


def monthly(shop):  # noqa: F811
    pg, biz, _ = shop
    r = post(pg, f"/api/v1/b/{biz}/filing-profile/frequency", {"frequency": "monthly", "effective_from": "2026-07-01"},
             key=uuid.uuid4().hex)
    assert r.status_code in (200, 201), r.text


def stage_meesho(shop, rows):  # noqa: F811
    zipped = fxa.zipped({"tcs_sales.xlsx": fx.workbook(rows)})
    upload_id, _ = upload(shop, "meesho", "july.zip", zipped, "application/zip")
    run_jobs(shop)
    return state(shop, upload_id)["run_id"]


def confirm(shop, run_id):  # noqa: F811
    pg, biz, _ = shop
    return post(pg, f"/api/v1/b/{biz}/runs/{run_id}/confirm", {"changed": []}, key=uuid.uuid4().hex)


def check(shop, run_id):  # noqa: F811
    pg, biz, _ = shop
    return get(pg, f"/api/v1/b/{biz}/runs/{run_id}/confirm-check").json()


def q(pg, sql):
    return pg.owner.connect().execute(text(sql)).all()


def test_with_the_treatment_flag_off_a_meesho_file_still_cannot_be_confirmed(shop):  # noqa: F811
    pg, _, _ = shop
    on_day(shop, (2026, 11, 28))
    monthly(shop)
    run_id = stage_meesho(shop, [fx.sale("1", gstin=GSTIN, hsn=FULL)])
    assert "treatment_unconfirmed" in [b["code"] for b in check(shop, run_id)["blockers"]]
    out = confirm(shop, run_id)
    assert out.status_code == 409 and out.json()["error"]["code"] == "confirm_blocked"
    assert scalar(pg.owner, "select count(*) from imports.documents") == 0


def test_a_price_adjustment_is_set_aside_at_confirm_and_the_sales_become_marketplace_documents(shop, monkeypatch):  # noqa: F811
    pg, _, _ = shop
    on_day(shop, (2026, 11, 28))
    switch_on(monkeypatch)
    monthly(shop)
    run_id = stage_meesho(shop, [fx.sale("1", gstin=GSTIN, hsn=FULL), fx.adjustment("2", gstin=GSTIN, hsn=FULL)])
    out = check(shop, run_id)
    assert out["blockers"] == [] and out["included"] == 1 and out["left_out"]["set_aside"] == 1
    done = confirm(shop, run_id)
    assert done.status_code == 200 and done.json()["documents"] == 1
    (doc,) = q(pg, "select source, marketplace, doc_kind, doc_number, operator_gstin, supply_class from imports.documents")
    assert (doc.source, doc.marketplace, doc.doc_kind, doc.doc_number) == ("marketplace", "meesho", "invoice", "SO-1_1")
    assert doc.operator_gstin == "29DEMOC9999C1Z1"  # the mapper's value is kept; the return build uses it later
    (res,) = q(pg, "select r.kind, r.note from imports.row_resolutions r join imports.import_rows w on w.id = r.row_id"
                   " where w.hold_reason = 'price_adjustment'")
    assert res.kind == "set_aside" and res.note.startswith("Set aside when confirming")


def test_from_28_dec_a_price_adjustment_says_why_it_stays_out_and_asks_nothing(shop):  # noqa: F811
    """#866: no report says who paid a Meesho price adjustment, so the seller is told the sale stays at full value; the
    only action is set aside, with that reason in its words."""
    pg, biz, _ = shop
    on_day(shop, (2026, 12, 28))
    run_id = stage_meesho(shop, [fx.sale("1", gstin=GSTIN, hsn=FULL), fx.adjustment("2", gstin=GSTIN, hsn=FULL)])
    rows = get(pg, f"/api/v1/b/{biz}/runs/{run_id}/rows").json()["rows"]
    (held,) = [r for r in rows if r["hold_reason"] == "price_adjustment"]
    (only,) = held["allowed_actions"]
    assert only["action"] == "set_aside" and "full value" in only["effect_note"] and "Nothing to do" in only["effect_note"]


def test_before_the_decision_applies_a_price_adjustment_still_blocks_as_undecided(shop, monkeypatch):  # noqa: F811
    on_day(shop, (2026, 11, 13))
    switch_on(monkeypatch)
    monthly(shop)
    run_id = stage_meesho(shop, [fx.sale("1", gstin=GSTIN, hsn=FULL), fx.adjustment("2", gstin=GSTIN, hsn=FULL)])
    assert "rows_undecided" in [b["code"] for b in check(shop, run_id)["blockers"]]


def test_cash_back_is_set_aside_and_i_paid_for_this_cash_back_still_brings_a_row_in(shop, monkeypatch):  # noqa: F811
    pg, biz, _ = shop
    on_day(shop, (2026, 11, 28))
    switch_on(monkeypatch)
    monthly(shop)
    sales = [fxf.sale("1", gstin=GSTIN)]
    notes = [fxf.note("CN-1", gstin=GSTIN), fxf.note("CN-2", gstin=GSTIN)]
    upload_id, _ = upload(shop, "flipkart", "fk.xlsx", fxf.workbook(sales, notes), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    run_jobs(shop)
    cash = q(pg, "select id from imports.import_runs where profile_id = 'flipkart/cashback@1'")[0].id
    rows = get(pg, f"/api/v1/b/{biz}/runs/{cash}/rows").json()["rows"]
    assert [a["action"] for a in rows[0]["allowed_actions"]] == ["set_aside", "accept"]  # the seller's way in stays
    left = check(shop, str(cash))
    assert "rows_undecided" not in [b["code"] for b in left["blockers"]]
    assert left["included"] == 0 and left["left_out"]["set_aside"] == 2
    paid = post(pg, f"/api/v1/b/{biz}/rows/{rows[0]['row_id']}/resolve",
                {"action": "accept", "note": "I paid for this cash back"}, key=uuid.uuid4().hex)
    assert paid.status_code == 200
    after = check(shop, str(cash))
    assert after["included"] == 1 and after["left_out"]["set_aside"] == 1  # the seller's row is in, the other is out


def test_a_cash_back_sheet_is_confirmed_with_no_documents_even_when_empty_and_never_waits_on_a_ca(shop):  # noqa: F811
    """#854: the real flags only (no switch_on). An empty Cash Back sheet, and one whose rows are set aside, confirm and
    write no document; the treatment is not 'waiting on your CA'."""
    pg, biz, _ = shop
    on_day(shop, (2026, 12, 28))
    monthly(shop)
    for notes in ([], [fxf.note("CN-1", gstin=GSTIN)]):
        upload(shop, "flipkart", f"fk{len(notes)}.xlsx", fxf.workbook([fxf.sale(f"S{len(notes)}", gstin=GSTIN, hsn=FULL)], notes),
               "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        run_jobs(shop)
    runs = q(pg, "select id from imports.import_runs where profile_id = 'flipkart/cashback@1' order by id")
    assert len(runs) == 2
    for (run_id,) in runs:
        out = check(shop, str(run_id))
        assert "treatment_unconfirmed" not in [b["code"] for b in out["blockers"]], out
        assert out["can_confirm"] and out["included"] == 0, out
        assert confirm(shop, str(run_id)).status_code == 200
    assert q(pg, "select count(*) from imports.documents d join imports.import_runs r on r.id = d.first_run_id"
                 " where r.profile_id = 'flipkart/cashback@1'")[0][0] == 0


def test_the_documents_column_for_the_operator_is_additive_and_empty_for_own_invoices(shop):  # noqa: F811
    pg, _, _ = shop
    (col,) = q(pg, "select is_nullable, data_type from information_schema.columns"
                   " where table_schema = 'imports' and table_name = 'documents' and column_name = 'operator_gstin'")
    assert col.is_nullable == "YES"
    assert scalar(pg.owner, "select count(*) from imports.documents where operator_gstin is not null") == 0


def test_a_confirmed_meesho_sale_and_return_reach_the_return_as_type_e_for_their_operator(shop, monkeypatch):  # noqa: F811
    from datetime import date

    from sqlalchemy.orm import Session

    from app.modules.filing.interface import build_return, instances_between

    from .conftest import ctx, user_id

    pg, biz, _ = shop
    on_day(shop, (2026, 11, 28))
    switch_on(monkeypatch)
    monthly(shop)
    returns = fx.workbook([fx.sale("1", gstin=GSTIN, hsn=FULL, cancel_return_date="2026-07-20 00:00:00",
                                   taxable="50", tax="9", invoice="59")], headers=fx.RETURN_HEADERS)
    sales = fx.workbook([fx.sale("1", gstin=GSTIN, hsn=FULL, taxable="100", tax="18", invoice="118"),
                         fx.sale("2", gstin=GSTIN, hsn=FULL, taxable="100", tax="18", invoice="118")])
    upload_id, _ = upload(shop, "meesho", "july.zip", fxa.zipped({"tcs_sales.xlsx": sales, "tcs_sales_return.xlsx": returns}),
                          "application/zip")
    run_jobs(shop)
    for (run_id,) in q(pg, "select id from imports.import_runs order by report_type"):
        assert confirm(shop, str(run_id)).status_code == 200
    with pg.app_rw.begin() as c:
        ctx(c, user_id(pg.owner, "alice"), biz)
        tx = Session(bind=c)
        inst = [i for i in instances_between(tx, GSTIN, date(2026, 7, 1), date(2026, 7, 31)) if i.form == "GSTR1"][0]
        b = build_return(tx, inst)
    (row,) = b.sections.b2cs
    assert (row.marketplace, row.operator_gstin) == (True, "29DEMOC9999C1Z1")
    assert row.amounts.taxable_value == 150 and row.amounts.igst + row.amounts.cgst + row.amounts.sgst == 27  # 200 - 50
    assert {ln.source_kind for ln in b.lines} == {"marketplace_row"}


def test_a_flipkart_sale_needs_the_sellers_flipkart_gstin_and_then_reaches_the_return_as_type_e(shop, monkeypatch):  # noqa: F811
    """F1: C-21 blocks until the seller enters Flipkart's GSTIN; entering it needs no new upload."""
    from datetime import date

    from sqlalchemy.orm import Session

    from app.modules.filing.interface import build_return, instances_between, run_checks

    from .conftest import as_user, ctx, user_id

    pg, biz, _ = shop
    on_day(shop, (2026, 11, 28))
    switch_on(monkeypatch)
    monthly(shop)
    upload(shop, "flipkart", "fk.xlsx", fxf.workbook([fxf.sale("1", gstin=GSTIN, hsn=FULL)], []),
           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    run_jobs(shop)
    for (run_id,) in q(pg, "select id from imports.import_runs where profile_id <> 'flipkart/cashback@1'"):
        done = confirm(shop, str(run_id))
        assert done.status_code == 200, done.text

    def findings():
        with pg.app_rw.begin() as c:
            ctx(c, user_id(pg.owner, "alice"), biz)
            tx = Session(bind=c)
            inst = [i for i in instances_between(tx, GSTIN, date(2026, 7, 1), date(2026, 7, 31)) if i.form == "GSTR1"][0]
            b = build_return(tx, inst)
            return b, [f.code for f in run_checks(tx, b)]

    _, codes = findings()
    assert "C-21" in codes
    value = "29AABCF1234F1CB"  # made up; state 29, 14th character C, valid check character
    r = pg.client.put(f"/api/v1/b/{biz}/marketplace-settings/flipkart-gstin", json={"value": value}, headers=as_user("alice"))
    assert r.status_code == 200, r.text
    b, codes = findings()
    assert "C-21" not in codes
    assert [(row.marketplace, row.operator_gstin) for row in b.sections.b2cs] == [(True, value)]
    # F2: neither file has a unit, so C-18 blocks until the seller chooses a default one for Flipkart
    assert "C-18" in codes
    bad = pg.client.put(f"/api/v1/b/{biz}/marketplace-settings/default-unit/flipkart", json={"value": "XYZ"}, headers=as_user("alice"))
    assert bad.status_code == 422
    ok = pg.client.put(f"/api/v1/b/{biz}/marketplace-settings/default-unit/flipkart", json={"value": "pcs"}, headers=as_user("alice"))
    assert ok.status_code == 200 and ok.json() == {"marketplace": "flipkart", "value": "PCS"}, ok.text
    b, codes = findings()
    assert "C-18" not in codes and {ln.uqc for ln in b.lines} == {"PCS"}


def test_a_flipkart_sku_that_is_a_catalog_product_code_takes_that_products_unit_before_the_default(shop, monkeypatch):  # noqa: F811
    """F2b: the SKU (Flipkart only) is matched to an active product's code; no match falls back to the default unit."""
    from datetime import date

    from sqlalchemy.orm import Session

    from app.modules.filing.interface import build_return, instances_between

    from .conftest import as_user, ctx, user_id

    pg, biz, _ = shop
    on_day(shop, (2026, 11, 28))
    switch_on(monkeypatch)
    monthly(shop)
    upload(shop, "flipkart", "fk.xlsx", fxf.workbook([fxf.sale("1", gstin=GSTIN, hsn=FULL)], []),
           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    run_jobs(shop)
    for (run_id,) in q(pg, "select id from imports.import_runs where profile_id <> 'flipkart/cashback@1'"):
        assert confirm(shop, str(run_id)).status_code == 200
    headers = {**as_user("alice"), "Idempotency-Key": uuid.uuid4().hex}
    assert pg.client.put(f"/api/v1/b/{biz}/marketplace-settings/default-unit/flipkart", json={"value": "PCS"},
                         headers=as_user("alice")).status_code == 200

    def units():
        with pg.app_rw.begin() as c:
            ctx(c, user_id(pg.owner, "alice"), biz)
            tx = Session(bind=c)
            inst = [i for i in instances_between(tx, GSTIN, date(2026, 7, 1), date(2026, 7, 31)) if i.form == "GSTR1"][0]
            return {ln.uqc for ln in build_return(tx, inst).lines}

    assert units() == {"PCS"}  # no product has the SKU: the default
    body = {"code": "sku-1", "name": "Some made up item", "hsn": "6109", "uqc": "KGS", "sale_rate": "100", "mrp": "118",
            "tax_category": "taxable", "rate": {"rate": "18", "valid_from": "2026-04-01"}}
    assert pg.client.post(f"/api/v1/b/{biz}/products", json=body, headers=headers).status_code == 201
    assert units() == {"KGS"}  # the code matches the SKU, case ignored: the product's unit


def test_from_29_november_the_reviewed_flags_let_a_meesho_file_be_confirmed_and_amazon_opens_on_8_december(shop):  # noqa: F811
    """Slice E: no code switch here, the refdata flags themselves. Amazon's flag turned true from 2026-12-08 (#630)."""
    pg, _, _ = shop
    on_day(shop, (2026, 11, 29))
    monthly(shop)
    run_id = stage_meesho(shop, [fx.sale("1", gstin=GSTIN, hsn=FULL), fx.adjustment("2", gstin=GSTIN, hsn=FULL)])
    out = check(shop, run_id)
    assert out["blockers"] == [] and out["included"] == 1 and out["left_out"]["set_aside"] == 1
    done = confirm(shop, run_id)
    assert done.status_code == 200 and done.json()["documents"] == 1
    assert scalar(pg.owner, "select count(*) from imports.documents where source = 'marketplace'") == 1
    for profile in ("amazon_mtr_b2c_v1", "amazon_mtr_b2b_v1"):
        key = f"imports.profile.{profile}.treatment_confirmed"
        assert scalar(pg.owner, f"select value from refdata.values where key = '{key}' and valid_to is null") == "true"
        assert scalar(pg.owner, f"select value from refdata.values where key = '{key}' and valid_from < '2026-12-08'"
                      " order by valid_from desc limit 1") == "false"


# --- Amazon (#626) ---------------------------------------------------------------------------------------------------

AMAZON_GSTIN = "29AABCA1234A1CQ"  # made up; the shape of an operator's TCS registration


def stage_amazon(shop, name, content):  # noqa: F811
    upload_id, _ = upload(shop, "amazon", name, content, "text/csv")
    run_jobs(shop)
    return state(shop, upload_id)["run_id"]


def returns_for(pg, biz, start, end):
    from sqlalchemy.orm import Session

    from app.modules.filing.interface import build_return, instances_between, run_checks

    from .conftest import ctx, user_id

    with pg.app_rw.begin() as c:
        ctx(c, user_id(pg.owner, "alice"), biz)
        tx = Session(bind=c)
        inst = [i for i in instances_between(tx, GSTIN, start, end) if i.form == "GSTR1"][0]
        b = build_return(tx, inst)
        return b, [f.code for f in run_checks(tx, b)]


def test_before_8_december_an_amazon_file_cannot_be_confirmed(shop):  # noqa: F811
    """Before the owner's approval took effect (2026-12-08, #630) the switch was off and named the items then open."""
    on_day(shop, (2026, 12, 7))
    monthly(shop)
    run_id = stage_amazon(shop, "MTR_B2C-JULY-2026-1.csv", fxa.csv_bytes(fxa.B2C_HEADERS, [fxa.sale("1", gstin=GSTIN, hsn=FULL)]))
    out = check(shop, run_id)
    assert [(b["code"], b["ca_items"]) for b in out["blockers"]] == [("treatment_unconfirmed", ["M-1", "M-2", "M-8", "M-9", "V-2"])]
    assert confirm(shop, run_id).status_code == 409


def test_an_amazon_sale_and_its_later_refund_reach_their_own_months_as_type_e_once_amazons_gstin_is_entered(
        shop, monkeypatch):  # noqa: F811
    from datetime import date

    from .conftest import as_user

    pg, biz, _ = shop
    on_day(shop, (2026, 12, 8))
    switch_on(monkeypatch)
    monthly(shop)
    rows = [
        fxa.sale("1", gstin=GSTIN, hsn=FULL, inv="IN-1", intra=False, state="MAHARASHTRA"),
        fxa.sale("1", gstin=GSTIN, hsn=FULL, inv="IN-1", intra=False, state="MAHARASHTRA", kind="Refund",
                 amount="-118.00", taxable="-100.00", tax="-18.00", credit="CN-1", credit_date="2026-08-02 00:00:00"),
        fxa.sale("2", gstin=GSTIN, hsn=FULL, inv="", kind="Cancel", amount="0.00", taxable="0.00", tax="0.00"),
    ]
    run_id = stage_amazon(shop, "MTR_B2C-JULY-2026-1.csv", fxa.csv_bytes(fxa.B2C_HEADERS, rows))
    out = check(shop, run_id)
    assert out["blockers"] == [] and out["included"] == 2 and out["left_out"]["skipped_zero"] == 1, out
    assert "amazon_month_differs" in [n["code"] for n in out["notes"]]
    done = confirm(shop, run_id)
    assert done.status_code == 200 and done.json()["documents"] == 2, done.text
    docs = q(pg, "select doc_kind, doc_number, doc_date, marketplace, original_doc_number from imports.documents"
                 " order by doc_date")
    assert [tuple(d) for d in docs] == [("invoice", "IN-1", date(2026, 7, 4), "amazon", None),
                                        ("credit_note", "CN-1", date(2026, 8, 2), "amazon", "IN-1")]
    _, codes = returns_for(pg, biz, date(2026, 7, 1), date(2026, 7, 31))
    assert "C-21" in codes  # Amazon's GSTIN is not in the file (A7)
    r = pg.client.put(f"/api/v1/b/{biz}/marketplace-settings/amazon-gstin", json={"value": AMAZON_GSTIN},
                      headers=as_user("alice"))
    assert r.status_code == 200 and r.json()["marketplace"] == "amazon", r.text
    july, codes = returns_for(pg, biz, date(2026, 7, 1), date(2026, 7, 31))
    assert "C-21" not in codes
    assert [(row.pos_state_code, row.operator_gstin, row.amounts.taxable_value) for row in july.sections.b2cs] == [
        ("27", AMAZON_GSTIN, 100)]
    august, _ = returns_for(pg, biz, date(2026, 8, 1), date(2026, 8, 31))
    assert [(row.operator_gstin, row.amounts.taxable_value) for row in august.sections.b2cs] == [(AMAZON_GSTIN, -100)]
    # the Flipkart setting is untouched, and the same GSTIN for both marketplaces is a warning
    same = pg.client.put(f"/api/v1/b/{biz}/marketplace-settings/flipkart-gstin", json={"value": AMAZON_GSTIN},
                         headers=as_user("alice"))
    assert same.status_code == 200 and any("another marketplace" in w for w in same.json()["warnings"])


def test_an_amazon_b2b_sale_is_table_4a_with_amazons_gstin_written_as_etin(shop, monkeypatch):  # noqa: F811  # A6, A8
    from datetime import date

    from .conftest import as_user

    pg, biz, _ = shop
    on_day(shop, (2026, 12, 8))
    switch_on(monkeypatch)
    monthly(shop)
    headers = fxa.B2C_HEADERS + fxa.B2B_EXTRA
    row = {**fxa.sale("20", gstin=GSTIN, hsn=FULL, intra=False, state="MAHARASHTRA"),
           "Customer Bill To Gstid": fxa.OTHER, "Customer Ship To Gstid": fxa.OTHER}
    run_id = stage_amazon(shop, "MTR_B2B-JULY-2026-1.csv", fxa.csv_bytes(headers, [row]))
    out = check(shop, run_id)
    assert out["blockers"] == [] and "amazon_b2b_einvoice" in [n["code"] for n in out["notes"]], out
    assert confirm(shop, run_id).status_code == 200
    assert pg.client.put(f"/api/v1/b/{biz}/marketplace-settings/amazon-gstin", json={"value": AMAZON_GSTIN},
                         headers=as_user("alice")).status_code == 200
    b, codes = returns_for(pg, biz, date(2026, 7, 1), date(2026, 7, 31))
    assert "C-21" not in codes
    assert [(r.recipient_gstin, r.operator_gstin, r.marketplace) for r in b.sections.b2b] == [(fxa.OTHER, AMAZON_GSTIN, True)]


def test_from_8_december_the_reviewed_flag_itself_lets_an_amazon_file_be_confirmed(shop):  # noqa: F811  # #630
    """No code switch here: the refdata rows the owner approved."""
    pg, _, _ = shop
    on_day(shop, (2026, 12, 8))
    monthly(shop)
    run_id = stage_amazon(shop, "MTR_B2C-JULY-2026-1.csv", fxa.csv_bytes(fxa.B2C_HEADERS, [fxa.sale("1", gstin=GSTIN, hsn=FULL)]))
    out = check(shop, run_id)
    assert out["blockers"] == [] and out["included"] == 1, out
    done = confirm(shop, run_id)
    assert done.status_code == 200 and done.json()["documents"] == 1, done.text
    assert scalar(pg.owner, "select count(*) from imports.documents where marketplace = 'amazon'") == 1


def test_a_missing_marketplace_report_is_named_on_the_return_until_it_is_added_or_marked_none(shop):  # noqa: F811
    """#909 (C-24): a seller with marketplace sales only was never told that a report was missing."""
    from datetime import date

    from sqlalchemy.orm import Session

    from app.modules.filing.interface import build_return, instances_between, run_checks
    from app.modules.imports.interface import platform_report_gaps

    from .conftest import ctx, user_id

    pg, biz, _ = shop
    on_day(shop, (2026, 12, 28))
    monthly(shop)

    def found():
        with pg.app_rw.begin() as c:
            ctx(c, user_id(pg.owner, "alice"), biz)
            tx = Session(bind=c)
            inst = [i for i in instances_between(tx, GSTIN, date(2026, 7, 1), date(2026, 7, 31)) if i.form == "GSTR1"][0]
            return [f.message for f in run_checks(tx, build_return(tx, inst)) if f.code == "C-24"]

    def gaps(platforms):
        with pg.app_rw.begin() as c:
            ctx(c, user_id(pg.owner, "alice"), biz)
            return [(g.platform, g.reports, g.not_added)
                    for g in platform_report_gaps(Session(bind=c), platforms, [date(2026, 7, 1)])]

    run_id = stage_meesho(shop, [fx.sale("1", gstin=GSTIN, hsn=FULL)])
    assert gaps([]) == [("meesho", ("returns",), False), ("meesho", ("orders",), True)]  # has data, though not chosen
    assert gaps(["amazon"])[0] == ("amazon", (), False)  # chosen, nothing uploaded
    assert confirm(shop, run_id).status_code == 200
    (only,) = found()
    assert only.startswith("Meesho's returns report (tcs_sales_return) for July 2026 is not uploaded")
    r = post(pg, f"/api/v1/b/{biz}/uploads/none-this-month", {"section": "meesho", "month": "2026-07"}, key=uuid.uuid4().hex)
    assert r.status_code in (200, 201), r.text
    assert found() == []


def test_another_business_never_sees_these_report_gaps(shop):  # noqa: F811
    from datetime import date

    from sqlalchemy.orm import Session

    from app.modules.imports.interface import platform_report_gaps

    pg, _, _ = shop
    on_day(shop, (2026, 12, 28))
    monthly(shop)
    stage_meesho(shop, [fx.sale("1", gstin=GSTIN, hsn=FULL)])
    with pg.app_rw.begin() as c:
        c.execute(text("select set_config('app.tenant_id', :b, true)"), {"b": str(uuid.uuid4())})
        assert platform_report_gaps(Session(bind=c), [], [date(2026, 7, 1)]) == []


def test_amazon_numbers_on_zero_value_rows_count_in_documents_issued(shop, monkeypatch):  # noqa: F811  # #916, D-217
    from datetime import date

    from sqlalchemy.orm import Session

    from app.modules.filing import table13

    from .conftest import ctx, new_business, user_id

    pg, biz, _ = shop
    on_day(shop, (2026, 12, 8))
    switch_on(monkeypatch)
    monthly(shop)
    zero = {"amount": "0.00", "taxable": "0.00", "tax": "0.00"}
    rows = [
        fxa.sale("1", gstin=GSTIN, hsn=FULL, inv="IN-1", intra=False, state="MAHARASHTRA"),
        fxa.sale("2", gstin=GSTIN, hsn="", inv="IN-2", kind="Cancel", **zero),
        fxa.sale("3", gstin=GSTIN, hsn=FULL, inv="IN-3", intra=False, state="MAHARASHTRA"),
        fxa.sale("4", gstin=GSTIN, hsn=FULL, inv="IN-4", kind="FreeReplacement", **zero),
        fxa.sale("5", gstin=GSTIN, hsn="", inv="", kind="Cancel", **zero),  # no number: nothing to count
    ]
    run_id = stage_amazon(shop, "MTR_B2C-JULY-2026-1.csv", fxa.csv_bytes(fxa.B2C_HEADERS, rows))
    assert confirm(shop, run_id).status_code == 200
    build, _ = returns_for(pg, biz, date(2026, 7, 1), date(2026, 7, 31))
    assert sorted(ln.doc_number for ln in build.lines) == ["IN-1", "IN-3"]  # the zero rows stay out of the tables (A1)
    with pg.app_rw.begin() as c:
        ctx(c, user_id(pg.owner, "alice"), biz)
        numbers, _ = table13.load_numbers(Session(bind=c), build.lines, build.instance)
    rows13 = table13.suggest(build.lines, build.cancelled, numbers)
    assert [(r.from_no, r.to_no, r.total, r.cancelled) for r in rows13] == [("IN-1", "IN-4", 4, 1)]
    assert [w for w in table13.warnings(rows13, build.lines, build.cancelled, numbers) if "add up to" in w] == []
    said = table13.checks(build, numbers, ())
    assert len(said) == 1 and "IN-4" in said[0] and "IN-2" in said[0], said
    assert table13.fingerprint(build, numbers) != build.fingerprint  # a confirmation stands for the zero rows too
    other = new_business(pg, "olga")
    for sub, b, seen in (("olga", other, 0), ("alice", biz, 2)):  # another business sees none of them
        with pg.app_rw.begin() as c:
            ctx(c, user_id(pg.owner, sub), b)
            assert c.execute(text("select count(*) from imports.v_marketplace_zero_numbers")).scalar() == seen
