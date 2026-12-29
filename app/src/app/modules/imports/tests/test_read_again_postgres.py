"""Files an earlier version read, read again once (#935), and a marketplace's zip of mixed files (#936), on PostgreSQL as
app_rw. Skipped unless PG_ADMIN_URL is set. Made-up figures."""

import dataclasses
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime

import pytest
from sqlalchemy import text

from app.modules.imports import jobs, reading, readers, reread, summaries, uploads
from app.modules.imports.readers import register_readers
from platform_common import jobs as platform_jobs
from platform_common.clock import IST, FrozenClock

from .conftest import PG_ADMIN_URL, as_user, new_business, scalar
from .fixtures import amazon as fxa
from .fixtures import meesho as fxm
from .fixtures.pdf import invoice_page, pdf
from .test_doc_numbers import ROWS
from .test_doc_numbers import workbook as numbers_book
from .test_marketplace_confirm_postgres import check, confirm, monthly, on_day
from .test_parse_postgres import GSTIN, state
from .test_summaries import amazon as amazon_summary
from .test_uploads_postgres import get, post, run_jobs, upload
from .test_uploads_postgres import shop as _shop  # noqa: F401  (the shop fixture)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
APP_PDF = "application/pdf"


@pytest.fixture(autouse=True)
def real_readers():
    readers.clear_for_tests()
    register_readers()
    yield
    readers.clear_for_tests()


@pytest.fixture()
def shop(_shop, monkeypatch):  # noqa: F811
    """The API and the jobs on one day: a file's version covers the settings in force on the day it is read."""
    on_day(_shop, (2026, 12, 28))
    for module in (jobs, uploads):
        monkeypatch.setattr(module, "get_clock", lambda: FrozenClock(datetime(2026, 12, 28, 12, tzinfo=IST)))
    return _shop


@pytest.fixture()
def older(monkeypatch):
    """Inside `with older():` files are read as an earlier version did: its own version name, no layout checked."""
    real = reading._profile

    @contextmanager
    def reads():
        with monkeypatch.context() as m:
            m.setattr(reread, "_code", lambda: "an earlier version")
            m.setattr(reading, "_profile", lambda *a: dataclasses.replace(real(*a), verified=False))
            yield

    return reads


LINE = (("61091000", "1", "PCS", "100.00", "18", "9.00", "9.00", ""),)


def invoice(number="INV-1", lines=LINE):
    return pdf([invoice_page(number, seller=GSTIN, lines=lines)])


def again(shop, sub="alice"):
    pg, biz, _ = shop
    return pg.client.post(f"/api/v1/b/{biz}/uploads/read-again", headers=as_user(sub))


def runs_of(pg, upload_id):
    return [tuple(r) for r in pg.owner.connect().execute(
        text("select status, profile_verified from imports.import_runs where upload_id = :u order by uploaded_at, id"),
        {"u": upload_id})]


def test_a_file_an_earlier_version_could_not_use_is_read_again_and_its_first_reading_stays_on_record(shop, older):
    pg, biz, _ = shop
    with older():
        first, _ = upload(shop, "own_invoices_pdf", "a.pdf", invoice(), APP_PDF)
        run_jobs(shop)
        assert state(shop, first)["read_again"] is False  # nothing newer to read it with
        old_version = scalar(pg.owner, "select read_version from imports.uploads where id = :u", u=first)
    # The same file sent again is the same file: it says so, and which one, instead of a bare "Read."
    second, _ = upload(shop, "own_invoices_pdf", "a copy.pdf", invoice(), APP_PDF)
    run_jobs(shop)
    copy = state(shop, second)
    assert (copy["status"], copy["run_ids"], copy["repeat_of"]["file_name"]) == ("parsed", [], "a.pdf")

    before = state(shop, first)
    assert before["read_again"] is True and before["repeat_of"] is None
    assert again(shop).json() == {"files": 1}
    assert state(shop, first)["status"] == "received"  # the page shows it as being read
    run_jobs(shop)
    after = state(shop, first)
    assert (after["status"], after["read_again"]) == ("parsed", False)
    assert runs_of(pg, first) == [("discarded", False), ("staged", True)]
    assert after["run_ids"] == after["staged_run_ids"] and after["run_ids"] != before["run_ids"]
    # What the first reading said stays: its rows on the discarded run, and which version read it and when in the audit.
    assert scalar(pg.owner, "select count(*) from imports.import_rows where run_id = :r", r=before["run_id"]) == 1
    kept = scalar(pg.owner, "select data from platform.audit_log where action = 'imports.upload_read_again'")
    assert (kept["was"], kept["reason"], kept["read_version"]) == ("parsed", None, old_version)
    assert kept["read_at"] and kept["new_version"] == scalar(pg.owner, "select read_version from imports.uploads where id = :u", u=first)
    # Once is enough.
    assert again(shop).json() == {"files": 0} and run_jobs(shop) == []
    assert runs_of(pg, first) == [("discarded", False), ("staged", True)]


def test_two_requests_at_once_read_a_file_once_and_leave_one_set_of_rows(shop, older):
    pg, _, _ = shop
    with older():
        ids = [upload(shop, "own_invoices_pdf", f"{n}.pdf", invoice(f"INV-{n}"), APP_PDF)[0] for n in range(4)]
        run_jobs(shop)
    with ThreadPoolExecutor(4) as pool:
        sent = [r.json()["files"] for r in pool.map(lambda _: again(shop), range(4))]
    assert sum(sent) == 4
    run_jobs(shop)
    for u in ids:
        assert runs_of(pg, u) == [("discarded", False), ("staged", True)]
    assert scalar(pg.owner, "select count(*) from imports.import_rows w join imports.import_runs r on r.id = w.run_id"
                            " where r.status = 'staged'") == 4


def test_a_file_in_a_return_or_with_a_decided_row_is_left_as_it_is(shop, older, monkeypatch):
    pg, biz, _ = shop
    monthly(shop)
    in_return, _ = upload(shop, "own_invoices_pdf", "a.pdf", invoice(), APP_PDF)
    no_hsn = (("", "1", "PCS", "100.00", "18", "9.00", "9.00", ""),)
    decided, _ = upload(shop, "own_invoices_pdf", "b.pdf", invoice("INV-2", lines=no_hsn), APP_PDF)
    run_jobs(shop)
    run_id = state(shop, in_return)["run_id"]
    assert check(shop, run_id)["can_confirm"] and confirm(shop, run_id).status_code == 200
    held = scalar(pg.owner, "select id from imports.import_rows where status = 'held'")
    done = post(pg, f"/api/v1/b/{biz}/rows/{held}/resolve", {"action": "set_aside", "note": "not mine"}, key=uuid.uuid4().hex)
    assert done.status_code in (200, 201), done.text
    before = [state(shop, u) for u in (in_return, decided)]
    monkeypatch.setattr(reread, "_code", lambda: "a later version")
    assert [u["read_again"] for u in before] == [False, False]
    assert again(shop).json() == {"files": 0}
    assert [state(shop, u) for u in (in_return, decided)] == before
    assert scalar(pg.owner, "select count(*) from imports.document_lines") == 1


def test_a_refused_file_is_read_again_only_by_those_who_may_upload_and_only_in_their_business(shop, monkeypatch):
    pg, biz, _ = shop
    with monkeypatch.context() as m:
        m.setattr(reread, "_code", lambda: "an earlier version")
        m.setattr("app.modules.imports.uploads.read_pdf", lambda *a, **k: (_ for _ in ()).throw(reading.Refused("read_failed")))
        up, _ = upload(shop, "own_invoices_pdf", "a.pdf", invoice(), APP_PDF)
        run_jobs(shop)
    assert state(shop, up)["reject_reason"] == "read_failed"
    assert again(shop, "cathy").status_code in (403, 404)
    new_business(pg, "olga")
    assert again(shop, "olga").status_code == 404
    other = scalar(pg.owner, "select business_id from identity.memberships m join identity.users u on u.id = m.user_id"
                             " where u.cognito_sub = 'olga'")
    assert pg.client.post(f"/api/v1/b/{other}/uploads/read-again", headers=as_user("olga")).json() == {"files": 0}
    assert again(shop).json() == {"files": 1}
    run_jobs(shop)
    out = state(shop, up)
    assert (out["status"], out["reject_reason"], len(out["run_ids"])) == ("parsed", None, 1)


def test_a_setting_that_starts_later_makes_a_waiting_file_due(shop):
    """The version covers the import settings in force, so a dated rule reaches files still waiting to be added: from
    29 December 2026 cash back and price cuts are counted (D-213)."""
    up, _ = upload(shop, "own_invoices_pdf", "a.pdf", invoice(), APP_PDF)
    run_jobs(shop)
    assert state(shop, up)["read_again"] is False
    on_day(shop, (2026, 12, 29))
    assert state(shop, up)["read_again"] is True


def test_amazons_reports_and_its_own_summary_in_one_zip_are_all_used(shop):
    """What a seller gets by zipping the Amazon folder: a zip in the zip, folders, a fee invoice."""
    pg, biz, _ = shop
    z = fxa.zipped({
        "Amazon/MTR_b2c.zip": fxa.zipped({"MTR_B2C-JULY-2026.csv": fxa.b2c_good(GSTIN)}),
        "Amazon/GSTR1-JULY-2026-A1.xlsx": amazon_summary(GSTIN),
        "Amazon/TaxDocuments/KA-1.pdf": b"%PDF-1.4 a fee invoice"})
    up, _ = upload(shop, "amazon", "Amazon.zip", z, "application/zip")
    run_jobs(shop)
    out = state(shop, up)
    assert (out["status"], len(out["run_ids"]), out["warnings"]) == ("parsed", 1, [])
    assert "MTR_B2C-JULY-2026.csv (sales)" in out["note"] and "GSTR1-JULY-2026-A1.xlsx (compared with your sales)" in out["note"]
    assert "Not needed for your sales: 1 PDF." in out["note"]
    row = pg.owner.connect().execute(text("select upload_id, operator_gstin, period_start, unit from imports.marketplace_summaries")).one()
    assert (str(row.upload_id), row.operator_gstin, str(row.period_start), row.unit) == (up, "19CCCCC0000C1C5", "2026-07-01", "PCS")
    listed = [u for u in get(pg, f"/api/v1/b/{biz}/uploads").json()["uploads"] if u["id"] == up]
    assert listed == [out]


def test_an_amazon_summary_kept_before_its_unit_was_read_gives_it_once_read_again(shop, older, monkeypatch):  # #934
    pg, _, _ = shop
    with older(), monkeypatch.context() as m:
        m.setattr(summaries, "_one_unit", lambda *a: None)  # what an earlier version kept: no unit, and
        m.setattr(summaries, "_no_b2b", lambda *a: None)  # nothing about business sales (#943)
        up, _ = upload(shop, "amazon", "GSTR1-JULY-2026-A1.xlsx", amazon_summary(GSTIN, b2b=(), notes=()), "application/octet-stream")
        run_jobs(shop)
    units = lambda: [tuple(r) for r in pg.owner.connect().execute(  # noqa: E731
        text("select unit, no_b2b from imports.marketplace_summaries order by created_at, id"))]
    assert state(shop, up)["status"] == "parsed" and units() == [(None, None)]
    assert again(shop).json() == {"files": 1}
    run_jobs(shop)
    assert state(shop, up)["status"] == "parsed" and units() == [("PCS", True)]  # one summary, its empty facts filled in


def test_meeshos_sales_and_its_invoice_list_in_one_zip_are_both_used(shop):
    """The list alone used to be kept, and the sales beside it dropped without a word."""
    pg, _, _ = shop
    z = fxa.zipped({"tcs_sales.xlsx": fxm.workbook([fxm.sale("1", gstin=GSTIN)]), "Tax_invoice_details.xlsx": numbers_book(*ROWS),
                    "x1.pdf": b"%PDF-1.4"})
    up, _ = upload(shop, "meesho", "all.zip", z, "application/zip")
    run_jobs(shop)
    out = state(shop, up)
    assert (out["status"], len(out["run_ids"])) == ("parsed", 1)
    assert "tcs_sales.xlsx (sales)" in out["note"] and "Tax_invoice_details.xlsx (invoice numbers)" in out["note"]
    assert scalar(pg.owner, "select count(*) from imports.marketplace_doc_numbers where upload_id = :u", u=up) == 3


def test_a_summary_for_another_gstin_in_the_zip_is_named_and_not_kept(shop):
    pg, _, _ = shop
    z = fxa.zipped({"MTR_B2C.csv": fxa.b2c_good(GSTIN), "GSTR1-JULY-2026-A1.xlsx": amazon_summary("29AAAAA0000A1Z4")})
    up, _ = upload(shop, "amazon", "Amazon.zip", z, "application/zip")
    run_jobs(shop)
    out = state(shop, up)
    assert out["status"] == "parsed"
    assert out["warnings"] == ["GSTR1-JULY-2026-A1.xlsx is for a different GSTIN than your business, so it isn't used."]
    assert scalar(pg.owner, "select count(*) from imports.marketplace_summaries") == 0


# --- a file that waits is tried again (#945) ---------------------------------------------------------------------


def ask(shop, upload_id, sub="alice", biz=None):
    pg, own, _ = shop
    return post(pg, f"/api/v1/b/{biz or own}/uploads/{upload_id}/try-again", sub=sub)


def sql(pg, statement, **params):
    with pg.owner.begin() as c:
        c.execute(text(statement), params)


def waiting(shop, minutes=20):
    """An invoice PDF whose message was lost, some minutes ago."""
    pg, _, queue = shop
    upload_id, job_id = upload(shop, "own_invoices_pdf", "INV-1.pdf", invoice(), APP_PDF)
    queue.sent.clear()
    sql(pg, "update imports.uploads set updated_at = now() - make_interval(mins => :m) where id = :u", m=minutes, u=upload_id)
    sql(pg, "update platform.jobs set created_at = now() - make_interval(mins => :m) where id = :j", m=minutes, j=job_id)
    return upload_id, job_id


def test_a_file_that_waits_says_so_and_can_be_tried_again_without_a_second_copy(shop):
    pg, _, queue = shop
    fresh, _ = upload(shop, "own_invoices_pdf", "INV-2.pdf", invoice("INV-2"), APP_PDF)
    assert state(shop, fresh)["slow"] is False
    upload_id, job_id = waiting(shop)
    assert state(shop, upload_id)["slow"] is True
    assert ask(shop, upload_id).json()["job_id"] == job_id  # the same job, sent again
    assert ask(shop, upload_id).status_code == 202 and len(queue.sent) == 2
    assert run_jobs(shop) == ["done", "skipped"]  # pressed twice: read once
    out = state(shop, upload_id)
    assert (out["status"], out["slow"], len(out["run_ids"])) == ("parsed", False, 1)
    assert ask(shop, upload_id).status_code == 409
    assert scalar(pg.owner, "select count(*) from platform.audit_log where action = 'imports.upload_try_again'") == 2


def test_a_file_that_waits_is_sent_again_by_itself(shop):
    upload_id, _ = waiting(shop)
    assert platform_jobs.resend() == 1 and run_jobs(shop) == ["done"]
    assert state(shop, upload_id)["status"] == "parsed" and platform_jobs.resend() == 0


@pytest.mark.parametrize("ended", ["failed", "done"])
def test_a_file_left_behind_by_a_job_that_ended_gets_a_new_job_once(shop, ended):
    """What an earlier version could leave: the job is over and the file still says it is being read."""
    pg, _, _ = shop
    upload_id, job_id = waiting(shop)
    sql(pg, "update platform.jobs set status = :s where id = :j", s=ended, j=job_id)
    assert platform_jobs.resend() == 0
    new = ask(shop, upload_id).json()["job_id"]
    assert new != job_id and ask(shop, upload_id).json()["job_id"] == new
    run_jobs(shop)
    assert state(shop, upload_id)["status"] == "parsed"
    assert scalar(pg.owner, "select count(*) from imports.import_runs") == 1


def test_a_file_whose_worker_died_every_time_ends_in_plain_words(shop):
    pg, _, _ = shop
    upload_id, job_id = waiting(shop)
    sql(pg, "update platform.jobs set status = 'running', attempt = :n, lease_until = now() - interval '1 minute' where id = :j",
        n=platform_jobs.MAX_ATTEMPTS, j=job_id)
    assert platform_jobs.resend() == 1 and run_jobs(shop) == ["failed"]
    out = state(shop, upload_id)
    assert (out["status"], out["reject_reason"], out["slow"]) == ("rejected", "gave_up", False)
    assert "Upload it again" in out["reject_message"]


@pytest.mark.parametrize("status", ["received", "staging"])
def test_a_zip_whose_worker_died_every_time_ends_in_plain_words(shop, status):
    from .test_bundle import zip_of
    from .test_bundles_postgres import upload_bundle

    pg, biz, queue = shop
    bundle_id, job_id = upload_bundle(shop, zip_of([("INV-1.pdf", invoice())]))
    if status == "staging":
        assert run_jobs(shop) == ["done"]
        job_id = post(pg, f"/api/v1/b/{biz}/upload-bundles/{bundle_id}/stage").json()["job_id"]
    sql(pg, "update platform.jobs set status = 'failed_retryable', attempt = :n where id = :j", n=platform_jobs.MAX_ATTEMPTS, j=job_id)
    assert run_jobs(shop) == ["failed"]
    out = get(pg, f"/api/v1/b/{biz}/upload-bundles/{bundle_id}").json()
    assert (out["status"], out["reject_reason"]) == ("rejected", "read_failed")


def test_a_purchase_bill_whose_worker_died_every_time_ends_in_plain_words(shop):
    pg, biz, queue = shop
    bill = pdf([invoice_page("FEE-1", seller="29AABCD0000D1Z5", buyer=GSTIN)])
    started = post(pg, f"/api/v1/b/{biz}/purchase-files", {"file_name": "b.pdf", "size_bytes": len(bill)}, key="k-bill").json()
    up = started["upload"]
    assert pg.client.post(up["url"], data=up["fields"], files={"file": ("b.pdf", bill, APP_PDF)}).status_code == 204
    job_id = post(pg, f"/api/v1/b/{biz}/purchase-files/{started['file_id']}/complete").json()["job_id"]
    sql(pg, "update platform.jobs set status = 'failed_retryable', attempt = :n where id = :j", n=platform_jobs.MAX_ATTEMPTS, j=job_id)
    assert run_jobs(shop) == ["failed"]
    out = get(pg, f"/api/v1/b/{biz}/purchase-files/{started['file_id']}").json()
    assert (out["status"], out["reject_reason"]) == ("rejected", "read_failed")


def test_only_someone_who_can_upload_tries_again_and_only_for_their_own_business(shop):
    pg, biz, _ = shop
    upload_id, _ = waiting(shop)
    assert ask(shop, upload_id, sub="cathy").status_code in (403, 404)
    other = new_business(pg, "mallory")
    assert ask(shop, upload_id, sub="mallory", biz=other).status_code == 404
    assert ask(shop, upload_id, sub="mallory").status_code == 404
