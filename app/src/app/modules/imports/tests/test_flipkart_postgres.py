"""The Flipkart readers through the upload pipeline on PostgreSQL (R1-M4 slice 2). Skipped unless
PG_ADMIN_URL is set."""

import pytest
from sqlalchemy import text

from app.modules.imports import readers
from app.modules.imports.readers import register_platform_readers

from .fixtures import amazon as fxa
from .fixtures import flipkart as fx
from .conftest import PG_ADMIN_URL, scalar
from .test_parse_postgres import GSTIN, state
from .test_uploads_postgres import run_jobs, shop, upload  # noqa: F401  (the shop fixture)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
NAME = "Sales Report - Jul 2026.xlsx"


@pytest.fixture(autouse=True)
def real_readers():
    readers.clear_for_tests()
    register_platform_readers()
    yield
    readers.clear_for_tests()


def good(gstin=GSTIN):
    return fx.workbook([fx.sale("1", gstin=gstin), fx.sale("2", gstin=gstin, hsn=""), fx.sale("3", gstin=gstin, sub="Cancellation", taxable="0.0", invoice="0.0")],
                       [fx.note("CN-1", gstin=gstin)])


def test_one_workbook_stages_a_sales_run_and_a_cash_back_run(shop):  # noqa: F811
    pg, _, _ = shop
    upload_id, _ = upload(shop, "flipkart", NAME, good(), XLSX)
    assert run_jobs(shop) == ["done"]
    assert state(shop, upload_id)["status"] == "parsed"
    runs = pg.owner.connect().execute(
        text("select profile_id, sheet, profile_verified from imports.import_runs order by profile_id")).all()
    assert [(r.profile_id, r.sheet, r.profile_verified) for r in runs] == [
        ("flipkart/cashback@1", "Cash Back Report", True), ("flipkart/orders@1", "Sales Report", True)]
    counts = {(r.status, r.hold_reason): r.n for r in pg.owner.connect().execute(
        text("select status, hold_reason, count(*) n from imports.import_rows group by 1, 2"))}
    assert counts == {("new", None): 1, ("held", "blank_hsn"): 1, ("skipped_zero", None): 1,
                      ("held", "cashback_adjustment"): 1}


def test_a_workbook_inside_a_zip_works_and_a_second_upload_makes_no_new_runs(shop):  # noqa: F811
    pg, _, _ = shop
    z = fxa.zipped({NAME: good()})
    one, _ = upload(shop, "flipkart", "july.zip", z, "application/zip")
    two, _ = upload(shop, "flipkart", "july-again.zip", z, "application/zip")
    assert run_jobs(shop) == ["done", "done"]
    assert state(shop, one)["run_id"] == state(shop, two)["run_id"]
    assert scalar(pg.owner, "select count(*) from imports.import_runs") == 2
    assert scalar(pg.owner, "select count(*) from imports.import_rows") == 4


def test_another_gstin_on_a_later_row_in_either_sheet_rejects_the_workbook(shop):  # noqa: F811
    pg, _, _ = shop
    sales = fx.workbook([fx.sale("1", gstin=GSTIN), fx.sale("2", gstin=fx.OTHER)])
    notes = fx.workbook([fx.sale("1", gstin=GSTIN)], [fx.note("CN-1", gstin=GSTIN), fx.note("CN-2", gstin=fx.OTHER)])
    for content in (sales, notes):
        upload_id, _ = upload(shop, "flipkart", NAME, content, XLSX)
        run_jobs(shop)
        out = state(shop, upload_id)
        assert (out["status"], out["reject_reason"]) == ("rejected", "wrong_gstin")
    assert scalar(pg.owner, "select count(*) from imports.import_runs") == 0


def test_a_workbook_with_a_header_only_cash_back_sheet_stages_the_sales_and_an_empty_run(shop):  # noqa: F811
    from .test_uploads_postgres import get
    pg, biz, _ = shop
    upload_id, _ = upload(shop, "flipkart", NAME, fx.workbook([fx.sale("1", gstin=GSTIN)], []), XLSX)
    run_jobs(shop)
    assert state(shop, upload_id)["status"] == "parsed"
    assert scalar(pg.owner, "select count(*) from imports.import_rows") == 1
    empty = scalar(pg.owner, "select id from imports.import_runs where profile_id = 'flipkart/cashback@1'")
    body = get(pg, f"/api/v1/b/{biz}/runs/{empty}").json()
    assert body["counts"]["new"] == 0 and "no_rows" in [w["code"] for w in body["warnings"]]


def test_a_workbook_with_no_sheet_a_reader_names_is_an_unknown_layout(shop):  # noqa: F811
    import io
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.title = "Other"
    wb.create_sheet("Another")
    buf = io.BytesIO()
    wb.save(buf)
    upload_id, _ = upload(shop, "flipkart", NAME, buf.getvalue(), XLSX)
    run_jobs(shop)
    assert state(shop, upload_id)["status"] == "rejected"


def _stage(shop, sales, notes=()):  # noqa: F811
    from .test_uploads_postgres import get
    pg, biz, _ = shop
    upload_id, _ = upload(shop, "flipkart", NAME, fx.workbook(sales, list(notes)), XLSX)
    assert run_jobs(shop) == ["done"]
    runs = {r.profile_id: r.id for r in pg.owner.connect().execute(text("select id, profile_id from imports.import_runs"))}
    return {pid: get(pg, f"/api/v1/b/{biz}/runs/{rid}/rows").json()["rows"] for pid, rid in runs.items()}


def test_a_return_cancellation_is_kept_beside_its_return_and_a_plain_cancellation_with_value_is_held(shop):  # noqa: F811
    """D-124: imports.flipkart_return_cancellation = net_against_return, through the real pipeline."""
    rows = _stage(shop, [
        fx.sale("1", gstin=GSTIN, event="Return", sub="Return", taxable="-100.0", invoice="-118.0"),
        fx.sale("1", gstin=GSTIN, event="Return", sub="Return Cancellation", taxable="100.0", invoice="118.0"),
        fx.sale("2", gstin=GSTIN, sub="Cancellation", taxable="100.0", invoice="118.0"),
    ])["flipkart/orders@1"]
    by = {(r["values"].get("Order Item Id") or r["values"].get("Order Item ID"), r["values"].get("Event Sub Type")): r
          for r in rows}
    assert by[("OI-1", "Return")]["status"] == "new"
    assert by[("OI-1", "Return Cancellation")]["status"] == "new"
    assert (by[("OI-2", "Cancellation")]["status"], by[("OI-2", "Cancellation")]["hold_reason"]) == ("held", "sanity")


def _on(day):
    from datetime import datetime

    from app import api as app_api
    from platform_common.clock import IST, FrozenClock, get_clock
    app_api.app.dependency_overrides[get_clock] = lambda: FrozenClock(datetime(*day, 12, tzinfo=IST))


def test_from_28_dec_a_cash_back_row_is_a_bank_offer_left_out_with_no_question(shop):  # noqa: F811
    """#866: Flipkart's Help sheet says the Cash Back Report lists bank-funded offers, so the seller is not asked who paid:
    the only way out is set aside (also done for them at confirm), and the words say why."""
    _on((2026, 12, 28))
    (row,) = _stage(shop, [fx.sale("1", gstin=GSTIN)], [fx.note("CN-1", gstin=GSTIN)])["flipkart/cashback@1"]
    assert (row["status"], row["hold_reason"]) == ("held", "cashback_adjustment")
    (only,) = row["allowed_actions"]
    assert only["action"] == "set_aside" and row["reason_label"] == "Flipkart bank-offer cash back"
    assert "paid by the bank" in only["effect_note"] and "Nothing to do" in only["effect_note"]


def test_a_cash_back_row_offers_i_paid_for_this_cash_back_and_nothing_else_releases_it(shop):  # noqa: F811
    """D-124: imports.cashback_treatment = hold_until_seller_confirms, until 27 Dec 2026 (#866 ends the question).
    The seller's statement is `accept` with its own wording."""
    import uuid

    from .conftest import new_business
    from .test_uploads_postgres import post
    _on((2026, 12, 27))
    pg, biz, _ = shop
    (row,) = _stage(shop, [fx.sale("1", gstin=GSTIN)], [fx.note("CN-1", gstin=GSTIN)])["flipkart/cashback@1"]
    assert (row["status"], row["hold_reason"]) == ("held", "cashback_adjustment")
    actions = {a["action"]: a for a in row["allowed_actions"]}
    assert list(actions) == ["set_aside", "accept"]
    assert actions["accept"]["label"] == "I paid for this cash back"
    assert "bank or Flipkart paid" in actions["accept"]["effect_note"]
    url = f"/api/v1/b/{biz}/rows/{row['row_id']}/resolve"
    # A note is required, like every decision; another business gets 404 and nothing is recorded.
    assert post(pg, url, {"action": "accept", "note": ""}, key=uuid.uuid4().hex).status_code == 422
    other = new_business(pg, "bob")
    assert post(pg, f"/api/v1/b/{other}/rows/{row['row_id']}/resolve", {"action": "accept", "note": "Mine"},
                sub="bob", key=uuid.uuid4().hex).status_code == 404
    assert scalar(pg.owner, "select count(*) from imports.row_resolutions") == 0
    done = post(pg, url, {"action": "accept", "note": "Offer ran on my listing, I paid"}, key=uuid.uuid4().hex)
    assert done.status_code == 200
    assert done.json()["resolution"]["action"] == "accept" and done.json()["allowed_actions"] == []
    audit = scalar(pg.owner, "select data::text from platform.audit_log where action = 'imports.row_accepted'")
    assert '"hold_reason": "cashback_adjustment"' in audit

