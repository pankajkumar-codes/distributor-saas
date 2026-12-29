"""Scans and photos of the seller's own invoices sent by the ordinary upload or in a zip, read by AI (#957), on PostgreSQL
as app_rw with a fake reader: no AWS. Skipped unless PG_ADMIN_URL is set. Empty pages and made-up photos only."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from sqlalchemy import text

from app import api as app_api
from app.modules.imports import bill_reader
from app.modules.imports.pdf import ExtractedInvoice, ExtractedLine, ReadResult

from platform_common.clock import IST, FrozenClock, get_clock

from .conftest import PG_ADMIN_URL, scalar
from .fixtures.pdf import pdf
from .test_bill_reader_postgres import switch
from .test_bundles_postgres import staged, uploads_of
from .test_own_ai_postgres import OWN, FakeReader, ai, body, reading  # noqa: F401  (ai is a fixture)
from .test_purchases_postgres import JPEG, gstin
from .test_uploads_postgres import run_jobs as run_once
from .test_uploads_postgres import get, post, shop, upload  # noqa: F401  (shop is a fixture)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

OTHER = gstin("29ABCDE1234F1Z")


@pytest.fixture(autouse=True)
def nov17(request):
    if "ai" in request.fixturenames:
        request.getfixturevalue("ai")
        app_api.app.dependency_overrides[get_clock] = lambda: FrozenClock(datetime(2026, 11, 17, 12, tzinfo=IST))  # zips open


def run_jobs(shop_):
    while run_once(shop_):  # reading the upload queues the AI reading
        pass


def aside(work):
    """Runs it as another worker or request would: its own thread, while the caller's transaction is open."""
    with ThreadPoolExecutor(1) as pool:
        return pool.submit(work).result(timeout=20)  # a lock held during the read would end here


def scan(n=0, pages=1):
    return pdf([[]] * pages) + b"\n%% scan %d\n" % n


def send(shop_, name="scan.pdf", content=None):
    upload_id = upload(shop_, "own_invoices_pdf", name, content or scan(), "application/pdf")[0]
    run_jobs(shop_)
    return upload_id


def seen(shop_, upload_id):
    pg, biz, _ = shop_
    return get(pg, f"/api/v1/b/{biz}/uploads/{upload_id}").json()


def ask(shop_, *ids, sub="alice"):
    pg, biz, _ = shop_
    return post(pg, f"/api/v1/b/{biz}/uploads/ask-ai", {"upload_ids": list(ids)}, sub=sub)


def confirm(shop_, up, **kw):
    pg, biz, _ = shop_
    return post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{up['ai']['drafts'][0]['id']}/confirm", body(**kw))


def files(pg):
    return scalar(pg.owner, "select count(*) from imports.own_ai_files")


def test_a_scan_is_read_by_ai_and_reaches_the_return_only_when_confirmed_as_the_same_file(ai):  # noqa: F811
    s, fake = ai
    pg, biz, _ = s
    up = seen(s, send(s))
    assert fake.calls == [("pdf", "sale")]
    assert (up["status"], up["ai"]["state"], up["ai"]["looks"], up["ai"]["can_ask"]) == ("rejected", "to_check", "sale", False)
    assert [d["doc_number"] for d in up["ai"]["drafts"]] == ["OUT-7"]
    assert scalar(pg.owner, "select count(*) from imports.documents") == 0
    assert get(pg, f"/api/v1/b/{biz}/own-ai-drafts?open_only=true").json()["drafts"] == []  # listed once, on its file
    assert get(pg, f"/api/v1/b/{biz}/own-ai-files").json()["files"] == []

    assert confirm(s, up).status_code == 201
    done = seen(s, up["id"])
    assert (done["status"], done["reject_reason"], done["ai"], done["staged_run_ids"]) == ("parsed", None, None, [])
    assert len(done["run_ids"]) == 1 and len(uploads_of(s)) == 1
    assert scalar(pg.owner, "select count(*) from imports.documents") == 1


def test_a_scan_with_two_invoices_waits_until_both_are_decided(ai):  # noqa: F811
    s, _ = ai
    two = ReadResult(reading().invoices + reading(number="OUT-8").invoices)
    bill_reader.set_bill_reader(FakeReader(two))
    pg, biz, _ = s
    up = seen(s, send(s))
    first, second = [d["id"] for d in up["ai"]["drafts"]]
    path = f"/api/v1/b/{biz}/own-ai-drafts/{{}}/confirm"
    assert post(pg, path.format(first), body()).status_code == 201
    half = seen(s, up["id"])
    assert half["status"] == "parsed" and [d["id"] for d in half["ai"]["drafts"]] == [second]
    assert post(pg, path.format(second), body(doc_number="OUT-8")).status_code == 201
    done = seen(s, up["id"])
    assert done["ai"] is None and len(done["run_ids"]) == 2


@pytest.mark.parametrize(("seller", "buyer", "rate", "looks"), [
    (OTHER, OWN, "18", "bill"), (OTHER, None, "18", "bill"), (None, None, None, "non_gst"), (None, None, "18", "sale"),
    (OWN, OTHER, "18", "sale")])
def test_what_it_looks_like_is_only_said(ai, seller, buyer, rate, looks):  # noqa: F811
    s, _ = ai
    tax = "90.00" if rate else None
    bill_reader.set_bill_reader(FakeReader(ReadResult((ExtractedInvoice(
        pages=(1,), doc_type="Invoice", seller_gstin=seller, buyer_gstin=buyer, doc_number="N-1",
        lines=(ExtractedLine(page=1, taxable_value="1000.00", gst_rate=rate, cgst=tax, sgst=tax),)),))))
    up = seen(s, send(s))
    assert (up["ai"]["looks"], up["reject_reason"]) == (looks, "no_text_layer")
    assert up["can_mark_non_gst"] and up["can_add_to_purchases"]  # the seller decides


def test_saying_what_the_file_is_ends_the_check(ai):  # noqa: F811
    s, _ = ai
    pg, biz, _ = s
    first, second = seen(s, send(s, "a.pdf", scan(1))), seen(s, send(s, "b.pdf", scan(2)))
    assert post(pg, f"/api/v1/b/{biz}/uploads/{first['id']}/non-gst").json()["ai"] is None
    assert post(pg, f"/api/v1/b/{biz}/uploads/{second['id']}/to-purchases", {"purpose": "resale"}).status_code == 202
    for up in (first, second):
        assert confirm(s, up).status_code == 409
    assert scalar(pg.owner, "select count(*) from imports.documents") == 0


def test_saying_it_while_ai_reads_leaves_nothing_to_check(ai):  # noqa: F811
    s, _ = ai
    pg, biz, queue = s

    class Slow(FakeReader):
        def read(self, *a, **kw):
            assert aside(lambda: post(pg, f"/api/v1/b/{biz}/uploads/{self.upload_id}/non-gst")).status_code == 200  # not kept waiting
            return super().read(*a, **kw)

    slow = Slow()
    bill_reader.set_bill_reader(slow)
    slow.upload_id = upload(s, "own_invoices_pdf", "scan.pdf", scan(), "application/pdf")[0]
    run_jobs(s)
    assert seen(s, slow.upload_id)["reject_reason"] == "non_gst_by_seller"
    assert scalar(pg.owner, "select reject_reason from imports.own_ai_files") == "not_needed"
    assert scalar(pg.owner, "select count(*) from imports.own_ai_drafts") == 0


def test_the_same_bytes_are_never_sent_again_by_an_update_or_a_second_copy(ai):  # noqa: F811
    s, fake = ai
    pg, biz, _ = s
    up = send(s)
    copy = send(s, "copy.pdf")
    with pg.owner.begin() as c:
        c.execute(text("update imports.uploads set read_version = 'older'"))
    assert post(pg, f"/api/v1/b/{biz}/uploads/read-again").json()["files"] == 2
    run_jobs(s)
    assert len(fake.calls) == 1 and files(pg) == 1
    assert seen(s, up)["ai"]["state"] == seen(s, copy)["ai"]["state"] == "to_check"
    assert ask(s, up, copy).json()["sent"] == 0  # nor by a press: it was read
    assert confirm(s, seen(s, up)).status_code == 201
    assert seen(s, copy)["ai"]["state"] == "confirmed"


def test_the_twenty_first_scan_of_a_day_waits_for_the_seller(ai):  # noqa: F811
    s, fake = ai
    pg, biz, _ = s
    staged(s, [(f"mine/{n:02}.pdf", scan(n)) for n in range(20)] + [("mine/last.jpg", JPEG)])
    assert len(fake.calls) == 20
    (left,) = [u for u in uploads_of(s) if u["ai"]["state"] != "to_check"]
    assert (left["ai"]["state"], left["ai"]["can_ask"]) == ("not_asked", True) and "up to 20 a day" in left["ai"]["message"]
    before = get(pg, f"/api/v1/b/{biz}/own-ai-status").json()["reads_left"]
    assert before == 280
    assert ask(s, left["id"], sub="mallory").status_code == 404 and ask(s, left["id"], sub="cathy").status_code in (403, 404)
    assert ask(s, left["id"], left["id"]).json()["sent"] == 1
    assert ask(s, left["id"]).json()["sent"] == 0  # being read
    run_jobs(s)
    assert len(fake.calls) == 21 and seen(s, left["id"])["ai"]["state"] == "to_check"


def test_the_month_cap_holds_while_another_file_is_being_read(ai):  # noqa: F811
    s, _ = ai
    pg, biz, _ = s
    switch(pg, "imports.own_invoices.ai_reads_per_month", "1")

    class Together(FakeReader):
        def read(self, *a, **kw):
            aside(lambda: run_jobs(s))  # the other file's job runs now, before this read is in the table
            return super().read(*a, **kw)

    both = Together()
    bill_reader.set_bill_reader(both)
    ids = [upload(s, "own_invoices_pdf", f"{n}.pdf", scan(n), "application/pdf")[0] for n in range(2)]
    run_jobs(s)
    assert len(both.calls) == 1
    states = sorted(seen(s, i)["ai"]["state"] for i in ids)
    assert states == ["not_read", "to_check"]
    refused = next(u for u in (seen(s, i) for i in ids) if u["ai"]["state"] == "not_read")
    assert "month's AI reading limit" in refused["ai"]["message"] and len(refused["ai"]["drafts"]) == 1  # it can be typed in


def test_a_failed_read_can_be_asked_again_and_every_call_counts(ai):  # noqa: F811
    s, _ = ai
    pg, biz, _ = s
    failing = FakeReader(error="pdf_paid_reader_throttled")
    bill_reader.set_bill_reader(failing)
    up = send(s)
    assert (seen(s, up)["ai"]["state"], seen(s, up)["ai"]["can_ask"]) == ("not_read", True)
    assert ask(s, up).json()["sent"] == 1
    run_jobs(s)
    good = FakeReader()
    bill_reader.set_bill_reader(good)
    assert ask(s, up).json()["sent"] == 1
    assert seen(s, up)["ai"]["state"] == "reading"
    run_jobs(s)
    now = seen(s, up)
    assert now["ai"]["state"] == "to_check" and len(now["ai"]["drafts"]) == 1
    assert get(pg, f"/api/v1/b/{biz}/own-ai-status").json()["reads_left"] == 297 and files(pg) == 1
    assert confirm(s, now).status_code == 201


def test_a_scan_too_long_for_ai_is_typed_in_and_not_offered_again(ai):  # noqa: F811
    s, fake = ai
    up = seen(s, send(s, content=scan(pages=6)))
    assert fake.calls == [] and up["ai"]["state"] == "not_read" and not up["ai"]["can_ask"] and up["ai"]["drafts"]


def test_only_the_sellers_own_unread_invoices_are_sent(ai):  # noqa: F811
    s, fake = ai
    pg, _, _ = s
    staged(s, [("Non-GST/old.pdf", scan(1)), ("Non-GST/old.jpg", JPEG), ("Amazon/shot.jpg", JPEG + b"1"), ("mine/new.jpg", JPEG + b"2")])
    ups = {u["file_name"]: u for u in uploads_of(s)}
    assert len(fake.calls) == 1 and ups["new.jpg"]["ai"]["state"] == "to_check"
    assert {ups[n]["reject_reason"] for n in ("old.pdf", "old.jpg")} == {"non_gst_named"}
    assert [n for n, u in ups.items() if u["ai"]] == ["new.jpg"]


def test_with_ai_off_a_scan_says_what_it_said_before(ai):  # noqa: F811
    s, fake = ai
    pg, _, _ = s
    switch(pg, "imports.own_invoices.ai_reader_enabled", "false")
    up = send(s)
    assert seen(s, up)["ai"] is None and fake.calls == [] and ask(s, up).json()["sent"] == 0


@pytest.mark.parametrize("said", ['{"invoices": []}', '```json\n{"invoices": []}\n```', '```\n{"invoices": []}\n```'])
def test_a_fence_round_the_reply_is_taken_off(said):
    assert bill_reader._bare(said).strip() == '{"invoices": []}'
