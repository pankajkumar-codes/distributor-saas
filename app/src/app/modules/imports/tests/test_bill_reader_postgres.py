"""The AI bill reader in the purchase flow (#595, D-134), on PostgreSQL as app_rw, with a fake reader: no AWS.
Skipped unless PG_ADMIN_URL is set. Made-up photos only."""

import uuid

import pytest
from sqlalchemy import text

from app.modules.imports import bill_reader
from app.modules.imports.pdf import ExtractedInvoice, ExtractedLine, PdfRefused, ReadResult

from .conftest import PG_ADMIN_URL, scalar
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
    switch(pg, "imports.purchase.ai_reads_per_month", "300")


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


def test_another_business_cannot_see_an_ai_draft(ai):
    from .conftest import new_business

    shop_, _ = ai
    pg, _, _ = shop_
    _, (d,) = read(shop_, "bill.jpg", JPEG, "image/jpeg")
    other = new_business(pg, "zara")
    assert get(pg, f"/api/v1/b/{other}/purchase-drafts/{d['id']}", "zara").status_code == 404
