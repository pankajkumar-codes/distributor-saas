"""Own-invoice PDFs through the upload pipeline on PostgreSQL (R1-M6 slice 2b). Skipped unless PG_ADMIN_URL is set.
Synthetic PDFs only."""

import sys
import uuid
from datetime import datetime

import pytest
from sqlalchemy import text

from app.modules.imports import readers
from app.modules.imports.readers import register_readers

from platform_common.clock import IST, FrozenClock, get_clock

from .conftest import PG_ADMIN_URL, new_business, scalar
from .fixtures import own_excel as xl
from .fixtures.pdf import bomb, invoice_page, pdf
from .test_own_excel_postgres import XLSX, book
from .test_parse_postgres import GSTIN, state
from .test_uploads_postgres import get, post, run_jobs, shop, upload  # noqa: F401  (the shop fixture)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
APP_PDF = "application/pdf"
TWO_LINES = (("6109", "2", "PCS", "200.00", "18", "18.00", "18.00", ""),
             ("6110", "1", "NOS", "100.00", "18", "9.00", "9.00", ""))


@pytest.fixture(autouse=True)
def real_readers():
    readers.clear_for_tests()
    register_readers()
    yield
    readers.clear_for_tests()


def page(number="INV-1", **kw):
    return invoice_page(number, seller=GSTIN, **kw)


def rows(pg):
    return pg.owner.connect().execute(
        text("select row_number, status, hold_reason from imports.import_rows order by row_number")).all()


def settle(shop_, name, data):  # noqa: F811
    upload_id, _ = upload(shop_, "own_invoices_pdf", name, data, APP_PDF)
    run_jobs(shop_)
    return state(shop_, upload_id)


def test_a_pdf_is_read_staged_and_held_where_a_detail_is_unclear(shop):  # noqa: F811
    pg, _, _ = shop
    no_hsn = page("INV-3", lines=(("", "1", "PCS", "100.00", "18", "9.00", "9.00", ""),))
    out = settle(shop, "inv.pdf", pdf([page("INV-1", lines=TWO_LINES), page("INV-2"), no_hsn]))
    assert (out["status"], out["reject_reason"]) == ("parsed", None)
    assert [(r.status, r.hold_reason) for r in rows(pg)] == [
        ("new", None), ("new", None), ("new", None), ("held", "pdf_unclear")]
    run = pg.owner.connect().execute(
        text("select marketplace, report_type, profile_id, profile_verified from imports.import_runs")).one()
    assert tuple(run) == ("own_invoices", "invoices_pdf", "own_invoices/invoices_pdf@1", True)  # verified since #852


def test_the_hold_wording_comes_from_refdata_and_the_row_cannot_be_accepted(shop):  # noqa: F811
    pg, biz, _ = shop
    settle(shop, "inv.pdf", pdf([page("INV-3", lines=(("", "1", "PCS", "100.00", "18", "9.00", "9.00", ""),))]))
    run_id = scalar(pg.owner, "select id from imports.import_runs")
    (row,) = get(pg, f"/api/v1/b/{biz}/runs/{run_id}/rows?status=held").json()["rows"]
    assert row["reason_label"] == "Check this against your invoice"
    assert [a["action"] for a in row["allowed_actions"]] == ["set_aside"]  # accept is off for this reason
    assert row["values"]["Unclear fields"] == "hsn"  # the field names only, never a value from the file


@pytest.fixture()
def dec30(shop):  # noqa: F811
    """The day typing a quantity starts (#955); the shop's API is frozen on an earlier one."""
    from app import api

    api.app.dependency_overrides[get_clock] = lambda: FrozenClock(datetime(2026, 12, 30, 12, tzinfo=IST))
    return shop


NO_QUANTITY = ("61091000", "", "PCS", "200.00", "18", "18.00", "18.00", "")


def held_line(shop_, line, name="inv.pdf"):
    pg, biz, _ = shop_
    run_id = settle(shop_, name, pdf([page("INV-3", lines=(line,), date="05-12-2026")]))["run_id"]
    (row,) = get(pg, f"/api/v1/b/{biz}/runs/{run_id}/rows?status=held").json()["rows"]
    return run_id, row


def decide(shop_, row, **body):
    pg, biz, _ = shop_
    return post(pg, f"/api/v1/b/{biz}/rows/{row['row_id']}/resolve", {"note": "Counted from my stock book", **body}, key=uuid.uuid4().hex)


def test_a_line_that_only_lacks_its_quantity_takes_the_one_typed(shop, dec30):  # noqa: F811  # #955
    pg, biz, _ = shop
    run_id, row = held_line(shop, NO_QUANTITY)
    assert row["reason_label"] == "Quantity missing" and "quantity" not in row["shown"]
    assert [a["action"] for a in row["allowed_actions"]] == ["set_aside", "enter_quantity"]
    for bad, code in (("0", "quantity_invalid"), ("0.000", "quantity_invalid"), ("-1", "quantity_invalid"),
                      ("two", "quantity_invalid"), ("1e3", "quantity_invalid"), ("\u0967", "quantity_invalid"), ("", "value_required")):
        out = decide(shop, row, action="enter_quantity", value=bad)
        assert (out.status_code, out.json()["error"]["code"]) == (422, code), bad
    assert scalar(pg.owner, "select count(*) from imports.row_resolutions") == 0
    done = decide(shop, row, action="enter_quantity", value="2.5").json()
    assert (done["resolution"]["action"], done["resolution"]["value"]) == ("enter_quantity", "2.5")
    assert done["resolution"]["note"] == "Counted from my stock book" and done["resolution"]["at"]
    assert "quantity" not in done["shown"]  # the row as the file said it is not changed
    kept = pg.owner.connect().execute(text(
        "select fix_field, fix_value, created_by = (select created_by from imports.uploads) as mine from imports.row_resolutions")).one()
    assert tuple(kept) == ("quantity", "2.5", True)
    assert post(pg, f"/api/v1/b/{biz}/filing-profile/frequency", {"frequency": "monthly", "effective_from": "2026-10-01"},
                key=uuid.uuid4().hex).status_code in (200, 201)
    check = get(pg, f"/api/v1/b/{biz}/runs/{run_id}/confirm-check").json()
    assert check["can_confirm"], check["blockers"]
    assert post(pg, f"/api/v1/b/{biz}/runs/{run_id}/confirm", {"changed": []}, key=uuid.uuid4().hex).status_code in (200, 201)
    line = pg.owner.connect().execute(text("select quantity, taxable_value from imports.document_lines")).one()
    assert (str(line.quantity.normalize()), str(line.taxable_value)) == ("2.5", "200.00")


@pytest.mark.parametrize("line", [
    ("", "", "PCS", "200.00", "18", "18.00", "18.00", ""),  # no HSN either
    ("6109", "", "PCS", "200.00", "18", "18.00", "11.00", ""),  # CGST and SGST that differ
])
def test_a_line_with_a_second_problem_takes_no_quantity(shop, dec30, line):  # noqa: F811  # #955
    _, row = held_line(shop, line)
    assert [a["action"] for a in row["allowed_actions"]] == ["set_aside"]
    assert decide(shop, row, action="enter_quantity", value="1").json()["error"]["code"] == "action_not_allowed"


def test_a_scan_with_no_text_is_refused_whole_in_plain_words(shop):  # noqa: F811
    pg, biz, _ = shop
    out = settle(shop, "scan.pdf", pdf([[]]))
    assert (out["status"], out["reject_reason"]) == ("rejected", "no_text_layer")
    assert "scan" in out["reject_message"] and scalar(pg.owner, "select count(*) from imports.import_runs") == 0
    mixed = settle(shop, "mixed.pdf", pdf([page("INV-1"), []]))
    assert mixed["reject_reason"] == "no_text_layer"


def test_another_sellers_pdf_and_an_ambiguous_one_are_refused(shop):  # noqa: F811
    pg, _, _ = shop
    other = invoice_page("INV-1", seller=xl.OTHER)
    assert settle(shop, "other.pdf", pdf([other]))["reject_reason"] == "wrong_gstin"
    two = page("INV-1", header_extra=[(40, 560, "Invoice No: INV-2")])
    assert settle(shop, "two.pdf", pdf([two]))["reject_reason"] == "pdf_ambiguous"
    assert scalar(pg.owner, "select count(*) from imports.import_runs") == 0


def test_a_file_that_is_not_a_pdf_or_is_broken_is_refused(shop):  # noqa: F811
    assert settle(shop, "x.pdf", b"hello")["reject_reason"] == "not_a_pdf"
    assert settle(shop, "y.pdf", b"%PDF-1.4\nnot really")["reject_reason"] == "read_failed"


@pytest.mark.skipif(sys.platform != "linux", reason="the memory limit is enforced on Linux")
def test_a_decompression_bomb_is_refused_and_the_queue_moves_on(shop):  # noqa: F811
    pg, _, _ = shop
    out = settle(shop, "bomb.pdf", bomb(700 * 1024 * 1024))
    assert (out["status"], out["reject_reason"]) == ("rejected", "read_failed")
    ok = settle(shop, "ok.pdf", pdf([page("INV-1")]))
    assert ok["status"] == "parsed"
    assert scalar(pg.owner, "select count(*) from imports.import_runs") == 1


def test_the_same_pdf_twice_makes_no_new_run_or_rows(shop):  # noqa: F811
    pg, _, _ = shop
    data = pdf([page("INV-1")])
    settle(shop, "a.pdf", data)
    first = len(rows(pg))
    settle(shop, "b.pdf", data)
    assert scalar(pg.owner, "select count(*) from imports.import_runs") == 1 and len(rows(pg)) == first


def test_the_same_document_in_an_excel_and_a_pdf_are_two_runs_not_one_that_changed(shop):  # noqa: F811
    pg, _, _ = shop
    upload(shop, "own_invoices_excel", "invoices.xlsx", book([xl.line("INV-1", gstin=GSTIN)]), XLSX)
    run_jobs(shop)
    settle(shop, "inv.pdf", pdf([page("INV-1")]))
    assert scalar(pg.owner, "select count(distinct report_type) from imports.import_runs") == 2
    assert {r.status for r in rows(pg)} == {"new"}


def test_a_parser_that_cannot_start_leaves_the_upload_for_a_retry_and_nothing_is_rejected(shop, monkeypatch):  # noqa: F811
    import subprocess

    pg, biz, _ = shop
    real = subprocess.run

    def cannot(*args, **kwargs):
        raise OSError("cannot fork")

    monkeypatch.setattr(subprocess, "run", cannot)
    upload_id, job_id = upload(shop, "own_invoices_pdf", "inv.pdf", pdf([page("INV-1")]), APP_PDF)
    assert run_jobs(shop) == ["retry"]
    out = state(shop, upload_id)
    assert (out["status"], out["reject_reason"]) == ("received", None)
    assert scalar(pg.owner, "select count(*) from platform.audit_log where action = 'imports.rejected'") == 0
    monkeypatch.setattr(subprocess, "run", real)  # the machine recovers: the retry reads it
    shop[2].send({"type": "job.run", "job_id": job_id})  # the queue redelivers
    assert run_jobs(shop) == ["done"]
    assert state(shop, upload_id)["status"] == "parsed"


def test_no_document_number_gstin_or_hsn_reaches_the_logs_or_audit_on_the_pdf_path(shop, caplog):  # noqa: F811
    import logging

    pg, _, _ = shop
    caplog.set_level(logging.DEBUG)
    number = "ZX-SECRET-4417"
    out = settle(shop, "inv.pdf", pdf([page(number, lines=(("998877", "1", "PCS", "100.00", "18", "9.00", "9.00", ""),)),
                                       page("ZX-SECRET-4418", lines=(("", "1", "PCS", "100.00", "18", "9.00", "9.00", ""),))]))
    assert out["status"] == "parsed"
    audit = str(pg.owner.connect().execute(text("select a::text from platform.audit_log a")).all())
    seen = audit + caplog.text
    for secret in ("ZX-SECRET", "998877", GSTIN):
        assert secret not in seen


@pytest.mark.parametrize("code", ["too_slow", "too_complex"])
def test_a_pdf_that_runs_out_of_time_or_memory_is_called_too_complex(shop, monkeypatch, code):  # noqa: F811
    from app.modules.imports import reading
    from app.modules.imports.pdf import PdfRefused

    def refuse(*args, **kwargs):
        raise PdfRefused(code)

    monkeypatch.setattr(reading, "read_sandboxed", refuse)
    out = settle(shop, "heavy.pdf", pdf([page("INV-1")]))
    assert (out["status"], out["reject_reason"]) == ("rejected", "pdf_too_complex")
    assert "too complex" in out["reject_message"]


def test_a_bill_to_the_business_and_a_marketplace_order_invoice_are_said_for_what_they_are(shop):  # noqa: F811  # #853
    pg, _, _ = shop
    fee = invoice_page("FEE-1", seller=xl.OTHER, buyer=GSTIN)  # a marketplace's fee invoice made out to the business
    out = settle(shop, "fee.pdf", pdf([fee]))
    assert out["reject_reason"] == "bill_to_you" and "Purchases" in out["reject_message"]
    # A fee bill whose page 2 only repeats the title: the own-invoice split refuses it, the message still names it.
    terms = [(40, 760, "TAX INVOICE"), (40, 700, "Terms and conditions apply."), (40, 680, "Authorised signatory")]
    out = settle(shop, "fee-2.pdf", pdf([invoice_page("FEE-2", seller=xl.OTHER, buyer=GSTIN), terms]))
    assert out["reject_reason"] == "bill_to_you"
    out = settle(shop, "own-2.pdf", pdf([invoice_page("INV-9"), terms]))  # own sales keep the strict split
    assert out["reject_reason"] == "pdf_ambiguous"
    order = page("ORD-1", header_extra=[(330, 600, "Order Number: 1234-5678"), (40, 380, "Sold by: Demo Seller")])
    out = settle(shop, "order.pdf", pdf([order]))
    assert out["reject_reason"] == "marketplace_order_invoice" and "twice" in out["reject_message"]
    assert scalar(pg.owner, "select count(*) from imports.import_runs") == 0  # never read as a sale
    assert settle(shop, "own.pdf", pdf([page("INV-9", header_extra=[(270, 600, "ORDER DETAILS")])]))["status"] == "parsed"


def test_a_bill_uploaded_with_the_sales_reports_goes_to_purchases_in_one_press(shop):  # noqa: F811  # #905
    import io
    import zipfile

    pg, biz, _ = shop
    fee = pdf([invoice_page("FEE-5", seller=xl.OTHER, buyer=GSTIN)])
    upload_id, _ = upload(shop, "own_invoices_pdf", "fee.pdf", fee, APP_PDF)
    run_jobs(shop)
    assert state(shop, upload_id)["reject_reason"] == "bill_to_you"
    moved = post(pg, f"/api/v1/b/{biz}/uploads/{upload_id}/to-purchases")
    assert moved.status_code == 202, moved.text
    again = post(pg, f"/api/v1/b/{biz}/uploads/{upload_id}/to-purchases")  # a second press gives the same file
    assert again.status_code == 202 and again.json()["file_id"] == moved.json()["file_id"]
    files = get(pg, f"/api/v1/b/{biz}/purchase-files?purpose=business_use").json()["files"]
    assert [f["file_name"] for f in files] == ["fee.pdf"]
    # Another business can't move it; an own sales invoice isn't a bill.
    other = new_business(pg, "mallory")
    assert post(pg, f"/api/v1/b/{other}/uploads/{upload_id}/to-purchases", sub="mallory").status_code == 404
    own = settle(shop, "own.pdf", pdf([page("INV-7")]))
    assert post(pg, f"/api/v1/b/{biz}/uploads/{own['id']}/to-purchases").status_code == 409
    # Meesho sends its fee invoice as a zip holding one PDF: that counts as a bill too.
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("fee_Nov.pdf", pdf([invoice_page("FEE-6", seller=xl.OTHER, buyer=GSTIN)]))
    zipped, _ = upload(shop, "meesho", "invoice-fee.zip", buf.getvalue(), "application/zip")
    run_jobs(shop)
    assert state(shop, zipped)["reject_reason"] == "bill_to_you"
    assert post(pg, f"/api/v1/b/{biz}/uploads/{zipped}/to-purchases").status_code == 202


def test_a_pdf_on_a_marketplace_card_is_said_for_what_it_is(shop):  # noqa: F811  # #905
    pg, biz, _ = shop
    fee, _ = upload(shop, "meesho", "fee.pdf", pdf([invoice_page("FEE-7", seller=xl.OTHER, buyer=GSTIN)]), APP_PDF)
    own, _ = upload(shop, "amazon", "inv.pdf", pdf([page("INV-8")]), APP_PDF)
    fake, _ = upload(shop, "flipkart", "fake.pdf", b"a,b\n1,2\n", APP_PDF)
    run_jobs(shop)
    assert state(shop, fee)["reject_reason"] == "bill_to_you"
    assert post(pg, f"/api/v1/b/{biz}/uploads/{fee}/to-purchases").status_code == 202
    out = state(shop, own)
    assert out["reject_reason"] == "pdf_not_a_report" and "Your own sales invoices" in out["reject_message"]
    assert state(shop, fake)["reject_reason"] == "not_a_pdf"
