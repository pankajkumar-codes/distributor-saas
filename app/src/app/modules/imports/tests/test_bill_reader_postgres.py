"""The AI bill reader in the purchase flow (#595, D-134), on PostgreSQL as app_rw, with a fake reader: no AWS.
Skipped unless PG_ADMIN_URL is set. Made-up photos only."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from app.modules.imports import bill_reader, purchases
from app.modules.imports.pdf import ExtractedInvoice, ExtractedLine, PdfRefused, ReadResult
from platform_common.clock import FrozenClock

from .conftest import PG_ADMIN_URL, new_business, scalar
from .fixtures.pdf import pdf
from .test_purchases_postgres import JPEG, SUPPLIER, confirm_body, line, read, shop  # noqa: F401
from .test_uploads_postgres import get, post
from .test_uploads_postgres import shop as plain_shop  # noqa: F401

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

HEIC = b"\x00\x00\x00\x18ftypheic made-up photo"
READING = ReadResult((ExtractedInvoice(
    pages=(1,), doc_type="Invoice", seller_name="Made-up Supplies", seller_gstin=SUPPLIER, doc_number="B-7",
    doc_date="03-07-2026", invoice_total=None, unclear=frozenset({"invoice_total"}),
    lines=(ExtractedLine(page=1, description="Cotton tee", hsn="6109", quantity="2", unit="PCS", taxable_value="200.00",
                         gst_rate="18", cgst="18.00", sgst="18.00"),),
),))


class FakeReader:
    id = "ai_bedrock_v1"

    def __init__(self, result=READING, error=None):
        self.calls, self._result, self._error = [], result, error

    def read(self, content, media, limits):
        self.calls.append(media)
        if self._error:
            raise PdfRefused(self._error)
        return self._result


def switch(pg, key, value):
    with pg.owner.begin() as c:
        c.execute(text("update refdata.values set value = :v where key = :k"), {"v": value, "k": key})
        c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                       " values (:i, 'test', '{}', 0, 0, 1)"), {"i": uuid.uuid4()})


@pytest.fixture()
def ai(shop):  # noqa: F811
    pg = shop[0]
    fake = FakeReader()
    bill_reader.set_bill_reader(fake)
    switch(pg, "imports.purchase.ai_reader_enabled", "true")
    yield shop, fake
    bill_reader.set_bill_reader(None)
    switch(pg, "imports.purchase.ai_reader_enabled", "false")
    for key, value in CAPS.items():
        switch(pg, key, value)
    with pg.owner.begin() as c:
        c.execute(text("delete from platform.rate_counters where bucket like 'ai\\_bill\\_read:%'"))


CAPS = {"imports.purchase.ai_reads_per_month": "300", "imports.purchase.ai_reads_per_user_per_day": "100",
        "imports.purchase.ai_reads_platform_per_day": "100", "imports.purchase.ai_max_pages": "5"}


def outcomes(pg):
    rows = pg.owner.connect().execute(text(
        "select data->>'outcome' from platform.audit_log where action = 'imports.purchase_ai_read_skipped'"
        " order by at, id")).scalars().all()
    return list(rows)


def second_business(shop_, sub="alice"):
    pg, _, queue = shop_
    biz = new_business(pg, sub)
    with pg.owner.begin() as c:
        c.execute(text("update business.profiles set business_type = 'retail' where business_id = :b"), {"b": biz})
    return (pg, biz, queue)


def test_a_photo_read_by_ai_fills_the_draft_and_nothing_is_saved_before_confirm(ai):
    shop_, fake = ai
    pg, biz, _ = shop_
    f, (d,) = read(shop_, "bill.jpg", JPEG, "image/jpeg")
    assert fake.calls == ["jpeg"] and f["status"] == "read"
    assert (d["reader"], d["supplier_name"], d["supplier_gstin"], d["doc_number"]) == (
        "ai_bedrock_v1", "Made-up Supplies", SUPPLIER, "B-7")
    assert d["unclear"] == ["invoice_total"] and d["lines"][0]["description"] == "Cotton tee"
    assert scalar(pg.owner, "select count(*) from imports.purchase_reviews") == 0
    assert scalar(pg.owner, "select count(*) from catalog.products") == 0  # nothing reaches the catalog unseen
    body = confirm_body(d, supplier_name="Made-up Supplies Pvt Ltd", doc_number="B-7", invoice_total="236.00",
                        lines=[line(d["lines"][0]["id"])])
    done = post(pg, f"/api/v1/b/{biz}/purchase-drafts/{d['id']}/confirm", body)
    assert done.status_code == 201, done.text
    assert done.json()["supplier_name"] == "Made-up Supplies Pvt Ltd"  # what the business confirmed, not what was read


def test_switched_off_no_reader_is_asked_and_the_draft_is_blank(ai):
    shop_, fake = ai
    switch(shop_[0], "imports.purchase.ai_reader_enabled", "false")
    _, (d,) = read(shop_, "bill.jpg", JPEG, "image/jpeg")
    assert fake.calls == [] and (d["reader"], d["lines"], d["supplier_name"]) == ("none", [], None)


def test_a_failed_reading_is_a_blank_draft_not_a_rejection_and_the_audit_has_no_values(ai):
    shop_, _ = ai
    pg = shop_[0]
    bill_reader.set_bill_reader(FakeReader(error="pdf_paid_reader_failed"))
    f, (d,) = read(shop_, "bill.png", b"\x89PNG\r\n\x1a\n made-up", "image/png")
    assert (f["status"], f["reject_reason"], d["reader"]) == ("read", None, "none")
    data = scalar(pg.owner, "select data from platform.audit_log where action = 'imports.purchase_ai_read_skipped'")
    assert data["outcome"] == "pdf_paid_reader_failed" and set(data) == {"file_id", "reader", "outcome"}


def test_a_heic_photo_is_not_sent_and_stays_type_in(ai):
    shop_, fake = ai
    _, (d,) = read(shop_, "bill.heic", HEIC, "image/heic")
    assert fake.calls == [] and d["reader"] == "none"


def test_a_business_over_its_monthly_reads_gets_a_blank_draft(ai):
    shop_, fake = ai
    switch(shop_[0], "imports.purchase.ai_reads_per_month", "1")
    _, (first,) = read(shop_, "one.jpg", JPEG, "image/jpeg")
    _, (second,) = read(shop_, "two.jpg", JPEG + b"2", "image/jpeg")
    assert (first["reader"], second["reader"]) == ("ai_bedrock_v1", "none") and fake.calls == ["jpeg"]


def test_a_read_just_after_midnight_on_the_1st_counts_for_the_new_month(ai, monkeypatch):
    """#987: 00:30 in India on 1 January is 19:00 UTC on 31 December. The month's limit starts at midnight in India."""
    shop_, fake = ai
    switch(shop_[0], "imports.purchase.ai_reads_per_month", "1")
    seen = []
    for at in (datetime(2026, 12, 31, 18, 0, tzinfo=UTC),   # 31 December, 23:30 in India: the old month's one read
               datetime(2026, 12, 31, 19, 0, tzinfo=UTC),   # 1 January, 00:30: the new month's one read
               datetime(2026, 12, 31, 20, 0, tzinfo=UTC),   # 01:30: used up
               datetime(2027, 1, 1, 6, 0, tzinfo=UTC)):     # 11:30: still used up
        monkeypatch.setattr(purchases, "get_clock", lambda at=at: FrozenClock(at))
        _, (d,) = read(shop_, f"{at:%d%H}.jpg", JPEG + f"{at:%d%H}".encode(), "image/jpeg")
        seen.append(d["reader"])
    assert seen == ["ai_bedrock_v1", "ai_bedrock_v1", "none", "none"] and len(fake.calls) == 2


def test_a_failed_reading_still_counts_against_the_monthly_cap(ai):
    """#728: every call is paid for, so a reply the business can't use is counted too."""
    shop_, _ = ai
    switch(shop_[0], "imports.purchase.ai_reads_per_month", "1")
    failing = FakeReader(error="pdf_paid_reader_failed")
    bill_reader.set_bill_reader(failing)
    read(shop_, "one.jpg", JPEG, "image/jpeg")
    read(shop_, "two.jpg", JPEG + b"2", "image/jpeg")
    assert failing.calls == ["jpeg"] and outcomes(shop_[0]) == ["pdf_paid_reader_failed", "monthly_reads_used"]


def test_one_person_cannot_multiply_reads_by_making_more_businesses(ai):
    """#728: the per-person daily cap holds across all of that person's businesses."""
    shop_, fake = ai
    pg = shop_[0]
    switch(pg, "imports.purchase.ai_reads_per_user_per_day", "1")
    _, (first,) = read(shop_, "one.jpg", JPEG, "image/jpeg")
    _, (second,) = read(second_business(shop_), "two.jpg", JPEG + b"2", "image/jpeg")
    assert (first["reader"], second["reader"]) == ("ai_bedrock_v1", "none") and fake.calls == ["jpeg"]
    assert outcomes(pg) == ["daily_reads_used"]


def test_the_platform_daily_ceiling_stops_reads_for_everyone(ai):
    shop_, fake = ai
    pg = shop_[0]
    switch(pg, "imports.purchase.ai_reads_platform_per_day", "1")
    read(shop_, "one.jpg", JPEG, "image/jpeg")
    _, (other,) = read(second_business(shop_, "zara"), "two.jpg", JPEG + b"2", "image/jpeg", sub="zara")
    assert other["reader"] == "none" and fake.calls == ["jpeg"] and outcomes(pg) == ["platform_reads_used"]


def test_a_long_scan_is_not_sent_but_a_short_one_is(ai):
    shop_, fake = ai
    pg = shop_[0]
    switch(pg, "imports.purchase.ai_max_pages", "2")
    _, (long_,) = read(shop_, "long.pdf", pdf([[]] * 3))
    _, (short,) = read(shop_, "short.pdf", pdf([[]] * 2))
    assert (long_["reader"], short["reader"]) == ("none", "ai_bedrock_v1") and fake.calls == ["pdf"]
    assert outcomes(pg) == ["too_many_pages"]


def test_another_business_cannot_see_an_ai_draft(ai):
    from .conftest import new_business

    shop_, _ = ai
    pg, _, _ = shop_
    _, (d,) = read(shop_, "bill.jpg", JPEG, "image/jpeg")
    other = new_business(pg, "zara")
    assert get(pg, f"/api/v1/b/{other}/purchase-drafts/{d['id']}", "zara").status_code == 404


def test_two_jobs_at_the_last_free_read_reserve_exactly_one(ai):
    """#728: the reservation is taken before the paid call and is atomic, so a burst of parallel jobs cannot all pass
    the check. Two threads race for a platform cap of 1; exactly one gets it, and the count stays at 1."""
    import threading
    from datetime import UTC, datetime

    from app.modules.imports.purchases import reserve_daily_ai_read

    shop_, _ = ai
    pg = shop_[0]
    day = datetime(2026, 12, 15, tzinfo=UTC)
    start, results = threading.Barrier(2), []

    def race(user):
        start.wait()
        results.append(reserve_daily_ai_read(user, day, user_cap=5, platform_cap=1))

    threads = [threading.Thread(target=race, args=(str(uuid.uuid4()),)) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert sorted(results, key=str) == sorted([None, "platform_reads_used"], key=str)
    counts = dict(pg.owner.connect().execute(text(
        "select bucket, count from platform.rate_counters where bucket like 'ai\\_bill\\_read:%' and window_start = :w"),
        {"w": day}).all())
    assert counts["ai_bill_read:platform"] == 1
    assert sorted(v for k, v in counts.items() if k.startswith("ai_bill_read:user:")) == [1]  # the loser's is rolled back


from .test_pdf_supplier_bills import SUPPLIER as BILL_SUPPLIER  # noqa: E402


# #851: a PDF whose text gives only part of the bill goes to the AI reader; what the AI leaves blank comes from the text.
def test_an_incomplete_pdf_reading_is_given_to_ai_and_its_blanks_are_filled_from_the_text(ai):
    from .test_pdf_supplier_bills import partly_read_page

    shop_, _ = ai
    ai_read = ExtractedInvoice(pages=(1,), doc_type="Invoice", seller_name=None, seller_gstin=SUPPLIER, doc_number=None,
                               doc_date="05-11-2026", unclear=frozenset({"doc_number", "invoice_total"}),
                               lines=READING.invoices[0].lines)
    fake = FakeReader(ReadResult((ai_read,)))
    bill_reader.set_bill_reader(fake)
    f, (d,) = read(shop_, "tally.pdf", pdf([partly_read_page()]))
    assert fake.calls == ["pdf"] and d["reader"] == "ai_bedrock_v1" and d["ai_outcome"] is None
    assert d["supplier_gstin"] == SUPPLIER  # the AI's own reading wins where it has one
    assert (d["doc_number"], d["supplier_name"], d["invoice_total"]) == ("DH/GST-101/26-27", "DEMO HAIR SUPPLIES",
                                                                         "2440.00")  # from the text reading
    assert d["unclear"] == [] and [ln["description"] for ln in d["lines"]] == ["Cotton tee"]  # the AI's lines


def test_when_ai_cannot_read_it_the_text_reading_stays_and_the_reason_is_shown(ai):
    from .test_pdf_supplier_bills import partly_read_page

    shop_, _ = ai
    bill_reader.set_bill_reader(FakeReader(error="pdf_paid_reader_denied"))
    _, (d,) = read(shop_, "tally.pdf", pdf([partly_read_page()]))
    assert (d["reader"], d["ai_outcome"], d["supplier_gstin"]) == ("pdf_text_v1", "pdf_paid_reader_denied", BILL_SUPPLIER)
    assert len(d["lines"]) == 3 and d["lines"][0]["quantity"] == "1"


def test_a_photo_not_read_says_why(ai):
    shop_, _ = ai
    switch(shop_[0], "imports.purchase.ai_reader_enabled", "false")
    _, (d,) = read(shop_, "bill.jpg", JPEG, "image/jpeg")
    assert (d["reader"], d["ai_outcome"]) == ("none", "switched_off")
    bill_reader.set_bill_reader(None)
    _, (d,) = read(shop_, "bill2.jpg", JPEG + b"2", "image/jpeg")
    assert (d["reader"], d["ai_outcome"]) == ("none", "not_configured")


def test_a_complete_pdf_reading_never_asks_the_ai(ai):
    from .test_purchases_postgres import invoice

    shop_, fake = ai
    _, (d,) = read(shop_, "full.pdf", invoice())
    assert fake.calls == [] and d["reader"] == "pdf_text_v1" and d["ai_outcome"] is None


def test_a_bill_whose_pages_cannot_be_split_is_a_draft_not_a_rejection(ai):
    from .test_pdf_supplier_bills import amazon_pages

    shop_, fake = ai
    bill_reader.set_bill_reader(FakeReader(error="pdf_paid_reader_unavailable"))
    pages = amazon_pages()
    pages[1] = [*pages[1], (330, 690, "Invoice Date : 12.11.2026")]
    f, (d,) = read(shop_, "two-dates.pdf", pdf(pages))
    assert (f["status"], f["reject_reason"], d["reader"], d["ai_outcome"]) == (
        "read", None, "none", "pdf_paid_reader_unavailable")
