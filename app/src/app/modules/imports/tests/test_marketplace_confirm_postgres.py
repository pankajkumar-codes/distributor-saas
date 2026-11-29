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


def test_from_29_november_the_reviewed_flags_let_a_meesho_file_be_confirmed_and_amazon_stays_closed(shop):  # noqa: F811
    """Slice E: no code switch here, the refdata flags themselves. Amazon's flag was not touched."""
    pg, _, _ = shop
    on_day(shop, (2026, 11, 29))
    monthly(shop)
    run_id = stage_meesho(shop, [fx.sale("1", gstin=GSTIN, hsn=FULL), fx.adjustment("2", gstin=GSTIN, hsn=FULL)])
    out = check(shop, run_id)
    assert out["blockers"] == [] and out["included"] == 1 and out["left_out"]["set_aside"] == 1
    done = confirm(shop, run_id)
    assert done.status_code == 200 and done.json()["documents"] == 1
    assert scalar(pg.owner, "select count(*) from imports.documents where source = 'marketplace'") == 1
    assert scalar(pg.owner, "select value from refdata.values where key = 'imports.profile.amazon_mtr_b2c_v1.treatment_confirmed'"
                  " and valid_to is null") == "false"
