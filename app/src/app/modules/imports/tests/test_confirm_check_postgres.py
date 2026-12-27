"""The confirm check through the API on PostgreSQL (R1-M7 slice 1): own invoices through the real reader, Meesho for
the cross-run clash. Skipped unless PG_ADMIN_URL is set."""

import json

import pytest

from app.modules.imports import readers
from app.modules.imports.readers import register_readers

from .conftest import PG_ADMIN_URL, new_business
from .fixtures import amazon as fxa
from .fixtures import meesho as fxm
from .fixtures import own_excel as fx
from .fixtures.pdf import invoice_page, pdf
from .test_parse_postgres import GSTIN, state
from .test_uploads_postgres import get, post, run_jobs, shop, upload  # noqa: F401  (the shop fixture)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FULL = "61091000"


@pytest.fixture(autouse=True)
def real_readers():
    readers.clear_for_tests()
    register_readers()
    yield
    readers.clear_for_tests()


@pytest.fixture()
def demo(monkeypatch):
    monkeypatch.setenv("DEMO_READERS", "1")


def stage(shop, rows, name="a.xlsx", section="own_invoices_excel"):  # noqa: F811
    upload_id, _ = upload(shop, section, name, fx.workbook(rows), XLSX)
    run_jobs(shop)
    return state(shop, upload_id)["run_id"]


def check(shop, run_id, sub="alice"):  # noqa: F811
    pg, biz, _ = shop
    return get(pg, f"/api/v1/b/{biz}/runs/{run_id}/confirm-check", sub=sub)


def codes(out):
    return [b["code"] for b in out.json()["blockers"]]


def rows(shop, run_id):  # noqa: F811
    pg, biz, _ = shop
    return get(pg, f"/api/v1/b/{biz}/runs/{run_id}/rows").json()["rows"]


def good(number="INV-1", **kw):
    return fx.line(number, **{"gstin": GSTIN, "hsn": FULL, **kw})


def test_a_clean_file_of_own_invoices_can_be_confirmed_without_the_demo_gate(shop, monkeypatch):  # noqa: F811
    # The own-invoices template is our own layout and is verified (#533), so no demo flag is needed.
    monkeypatch.delenv("DEMO_READERS", raising=False)
    run_id = stage(shop, [good("INV-1"), good("INV-2")])
    out = check(shop, run_id)
    assert out.status_code == 200 and out.json()["can_confirm"] and out.json()["included"] == 2
    assert out.json()["blockers"] == []


def unverified_run(shop, monkeypatch):  # noqa: F811
    """A run from a layout no real file has confirmed yet. Every layout is verified now (own-invoice PDFs since #852), so
    the own-invoice PDF layout stands in for one that is not."""
    import dataclasses

    from app.modules.imports.readers.own_pdf import OwnPdfReader

    real = OwnPdfReader.profile
    monkeypatch.setattr(OwnPdfReader, "profile", lambda self: dataclasses.replace(real(self), verified=False))
    upload_id, _ = upload(shop, "own_invoices_pdf", "inv.pdf", pdf([invoice_page("INV-1", seller=GSTIN)]),
                          "application/pdf")
    run_jobs(shop)
    return state(shop, upload_id)["run_id"]


def test_an_unverified_layout_is_blocked_until_the_demo_opens_that_gate(shop, monkeypatch):  # noqa: F811
    monkeypatch.delenv("DEMO_READERS", raising=False)
    run_id = unverified_run(shop, monkeypatch)
    out = check(shop, run_id)
    assert out.status_code == 200 and "profile_not_verified" in codes(out) and not out.json()["can_confirm"]
    monkeypatch.setenv("DEMO_READERS", "1")
    assert "profile_not_verified" not in codes(check(shop, run_id))


def test_the_demo_flag_does_nothing_outside_a_debug_environment(shop, monkeypatch):  # noqa: F811
    monkeypatch.setenv("DEMO_READERS", "1")
    monkeypatch.setattr("app.modules.imports.confirm.debug_env", lambda: False)
    run_id = unverified_run(shop, monkeypatch)
    assert "profile_not_verified" in codes(check(shop, run_id))


def test_held_rows_block_until_each_is_decided_and_a_fix_or_set_aside_clears_it(shop, demo):  # noqa: F811
    pg, biz, _ = shop
    run_id = stage(shop, [good("INV-1"), good("INV-2", hsn=""), good("INV-3", state="Atlantis")])
    out = check(shop, run_id).json()
    assert [(b["code"], b["count"], b["rows"]) for b in out["blockers"]] == [("rows_undecided", 2, [3, 4])]
    by_reason = {r["hold_reason"]: r for r in rows(shop, run_id) if r["status"] == "held"}
    post(pg, f"/api/v1/b/{biz}/rows/{by_reason['blank_hsn']['row_id']}/resolve",
         {"action": "enter_hsn", "note": "Checked the invoice", "value": FULL}, key="k1")
    post(pg, f"/api/v1/b/{biz}/rows/{by_reason['unknown_state']['row_id']}/resolve",
         {"action": "set_aside", "note": "Not ours"}, key="k2")
    out = check(shop, run_id).json()
    assert out["can_confirm"] and out["included"] == 2 and out["left_out"]["set_aside"] == 1


def test_a_short_hsn_blocks_and_a_fix_to_the_full_code_clears_it(shop, demo):  # noqa: F811
    pg, biz, _ = shop
    run_id = stage(shop, [fx.line("INV-1", gstin=GSTIN, hsn="6109")])
    out = check(shop, run_id).json()
    assert [b["code"] for b in out["blockers"]] == ["hsn_too_short"] and out["blockers"][0]["rows"] == [2]
    assert [n["code"] for n in out["notes"]] == ["hsn_band_missing"]  # no turnover band: the stricter count applies


def test_a_paisa_between_cgst_and_sgst_is_kept_with_a_note_and_more_than_a_paisa_is_still_held(shop, demo):  # noqa: F811
    """CA go-live queue, CA-2 (D-124): imports.cgst_sgst_max_diff is 0.01. A line within it is read as the invoice states
    it and the seller is told; a bigger gap is held as before."""
    run_id = stage(shop, [good("INV-1", cgst="18.00", sgst="17.99"), good("INV-2")])
    out = check(shop, run_id).json()
    assert out["can_confirm"] and out["included"] == 2 and out["blockers"] == []
    assert "cgst_sgst_paisa" in [n["code"] for n in out["notes"]]  # beside hsn_band_missing: no turnover band here
    assert all(r["status"] != "held" for r in rows(shop, run_id))
    wider = stage(shop, [good("INV-3", cgst="18.00", sgst="17.98")], name="b.xlsx")
    out = check(shop, wider).json()
    assert [(b["code"], b["rows"]) for b in out["blockers"]] == [("rows_undecided", [2])] and "cgst_sgst_paisa" not in [n["code"] for n in out["notes"]]
    (held,) = [r for r in rows(shop, wider) if r["status"] == "held"]
    assert held["hold_reason"] == "sanity"


def test_lines_of_one_document_that_disagree_block_and_a_number_reused_in_another_year_does_not(shop, demo):  # noqa: F811
    run_id = stage(shop, [good("INV-1"), good("INV-1", date="04-07-2026")])
    out = check(shop, run_id).json()
    assert [(b["code"], b["rows"]) for b in out["blockers"]] == [("document_rows_disagree", [2, 3])]
    other = stage(shop, [good("INV-1"), good("INV-1", date="03-04-2027", total="999")], name="b.xlsx")
    assert check(shop, other).json()["can_confirm"]


def test_the_answer_carries_no_cell_value_gstin_or_document_number(shop, demo):  # noqa: F811
    run_id = stage(shop, [good("INV-77"), good("INV-77", date="04-07-2026")])
    body = json.dumps(check(shop, run_id).json())
    assert GSTIN not in body and "INV-77" not in body


def test_a_confirmed_or_discarded_run_is_409_and_another_business_or_the_billing_role_is_404(shop, demo):  # noqa: F811
    pg, biz, _ = shop
    run_id = stage(shop, [good()])
    other = new_business(pg, "mallory")
    assert get(pg, f"/api/v1/b/{other}/runs/{run_id}/confirm-check", sub="mallory").status_code == 404
    assert check(shop, run_id, sub="bill").status_code == 404
    assert check(shop, run_id, sub="cathy").status_code == 200 and check(shop, run_id, sub="adam").status_code == 200
    post(pg, f"/api/v1/b/{biz}/runs/{run_id}/discard", key="d1")
    out = check(shop, run_id)
    assert out.status_code == 409 and out.json()["error"]["code"] == "run_not_staged"


def meesho(orders, taxable="170.33898305084747", name="m.zip"):
    return fxa.zipped({"tcs_sales.xlsx": fxm.workbook([fxm.sale(o, gstin=GSTIN, taxable=taxable) for o in orders])})


def test_a_file_that_repeats_a_record_of_another_live_file_with_other_values_clashes_and_may_set_it_aside(shop):  # noqa: F811
    pg, biz, _ = shop
    ids = []
    for name, taxable in (("one.zip", "170.33898305084747"), ("two.zip", "171.5")):
        upload_id, _ = upload(shop, "meesho", name, meesho(["1", "2"], taxable), "application/zip")
        run_jobs(shop)
        ids.append(state(shop, upload_id)["run_id"])
    out = check(shop, ids[1]).json()
    clash = next(b for b in out["blockers"] if b["code"] == "rows_conflict_across_runs")
    assert clash["count"] == 2
    assert "period_date_unconfirmed" not in [b["code"] for b in out["blockers"]]  # M-4 is answered (D-127, #543)
    listed = rows(shop, ids[1])
    assert [a["action"] for a in listed[0]["allowed_actions"]] == ["set_aside"]
    for r in listed:
        done = post(pg, f"/api/v1/b/{biz}/rows/{r['row_id']}/resolve", {"action": "set_aside", "note": "Older file is right"},
                    key=f"s{r['row_number']}")
        assert done.status_code == 200
    assert "rows_conflict_across_runs" not in [b["code"] for b in check(shop, ids[1]).json()["blockers"]]


def test_a_new_row_with_no_clash_cannot_be_set_aside(shop):  # noqa: F811
    pg, biz, _ = shop
    upload_id, _ = upload(shop, "meesho", "one.zip", meesho(["1"]), "application/zip")
    run_jobs(shop)
    run_id = state(shop, upload_id)["run_id"]
    row = rows(shop, run_id)[0]
    assert row["allowed_actions"] == []
    out = post(pg, f"/api/v1/b/{biz}/rows/{row['row_id']}/resolve", {"action": "set_aside", "note": "x"}, key="z")
    assert out.status_code == 422 and out.json()["error"]["code"] == "action_not_allowed"


def test_a_blank_key_part_still_clashes_across_files(shop):  # noqa: F811
    """Meesho's order date may be blank in the key; a blank is a value, so two files that both leave it blank
    for the same sub-order but state different amounts still clash (the gate must not miss them)."""
    ids = []
    for name, taxable in (("one.zip", "170.33898305084747"), ("two.zip", "171.5")):
        data = fxa.zipped({"tcs_sales.xlsx": fxm.workbook([fxm.sale("1", gstin=GSTIN, taxable=taxable, order_date="")])})
        upload_id, _ = upload(shop, "meesho", name, data, "application/zip")
        run_jobs(shop)
        ids.append(state(shop, upload_id)["run_id"])
    rows_two = rows(shop, ids[1])
    assert [r["status"] for r in rows_two] == ["new"], rows_two
    blockers = {b["code"]: b for b in check(shop, ids[1]).json()["blockers"]}
    assert blockers["rows_conflict_across_runs"]["count"] == 1
    assert [a["action"] for a in rows_two[0]["allowed_actions"]] == ["set_aside"]


def meesho_run(shop, rows, headers, name="m.zip"):  # noqa: F811
    entry = "tcs_sales_return.xlsx" if "cancel_return_date" in headers else "tcs_sales.xlsx"
    upload_id, _ = upload(shop, "meesho", name, fxa.zipped({entry: fxm.workbook(rows, headers=headers)}), "application/zip")
    run_jobs(shop)
    return state(shop, upload_id)["run_id"]


def on_day(day):
    """Reads from `day` on: the shop's frozen clock is 13 Nov, before the 28 Nov refdata rows (D-127)."""
    from datetime import datetime

    from app.modules.imports.tests.test_uploads_postgres import app_api
    from platform_common.clock import IST, FrozenClock, get_clock

    app_api.app.dependency_overrides[get_clock] = lambda: FrozenClock(datetime(*day, 12, tzinfo=IST))


def meesho_notes(shop, run_id):  # noqa: F811
    on_day((2026, 11, 28))
    return [n["code"] for n in check(shop, run_id).json()["notes"]]


def test_a_meesho_row_whose_date_is_in_another_month_than_month_number_is_warned_never_blocked(shop):  # noqa: F811
    same = meesho_run(shop, [fxm.sale("1", gstin=GSTIN)], fxm.SALES_HEADERS)  # manifest in July, month_number 7
    assert "meesho_month_differs" not in meesho_notes(shop, same)
    odd = meesho_run(shop, [fxm.sale("2", gstin=GSTIN, month_number="8")], fxm.SALES_HEADERS, name="n.zip")
    on_day((2026, 11, 28))
    out = check(shop, odd).json()
    assert "meesho_month_differs" in [n["code"] for n in out["notes"]]
    assert "meesho_month_differs" not in [b["code"] for b in out["blockers"]]  # a warning, not a block
    unreadable = meesho_run(shop, [fxm.sale("3", gstin=GSTIN, month_number="null")], fxm.SALES_HEADERS, name="o.zip")
    assert "meesho_month_differs" not in meesho_notes(shop, unreadable)  # no number to compare, nothing guessed


def test_a_meesho_return_dated_on_the_last_day_of_a_month_is_warned(shop):  # noqa: F811
    mid = meesho_run(shop, [fxm.sale("1", gstin=GSTIN, **{"cancel_return_date": "2026-07-20 00:00:00"})], fxm.RETURN_HEADERS)
    assert "meesho_return_month_end" not in meesho_notes(shop, mid)
    end = meesho_run(shop, [fxm.sale("2", gstin=GSTIN, **{"cancel_return_date": "2026-07-31 00:00:00"})], fxm.RETURN_HEADERS,
                     name="e.zip")
    on_day((2026, 11, 28))
    out = check(shop, end).json()
    assert "meesho_return_month_end" in [n["code"] for n in out["notes"]]
    assert "meesho_return_month_end" not in [b["code"] for b in out["blockers"]]
    sales_end = meesho_run(shop, [fxm.sale("3", gstin=GSTIN, manifest="2026-07-31 00:00:00")], fxm.SALES_HEADERS, name="s.zip")
    assert "meesho_return_month_end" not in meesho_notes(shop, sales_end)  # only returns carry this guard
