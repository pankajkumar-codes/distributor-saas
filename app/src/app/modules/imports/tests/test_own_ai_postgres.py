"""Own sales invoices made outside Kartaa, read by AI and confirmed one by one (#732), on PostgreSQL as app_rw, with
a fake reader: no AWS. Skipped unless PG_ADMIN_URL is set. Made-up photos and synthetic invoices only."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from app.modules.imports import bill_reader, own_ai, readers
from app.modules.imports.pdf import ExtractedInvoice, ExtractedLine, PdfRefused, ReadResult
from app.modules.imports.readers import register_readers
from platform_common.clock import FrozenClock

from .conftest import PG_ADMIN_URL, new_business, scalar
from .fixtures.pdf import invoice_page, pdf
from .test_bill_reader_postgres import switch
from .test_purchases_postgres import JPEG, gstin
from .test_uploads_postgres import get, post, run_jobs
from .test_uploads_postgres import shop  # noqa: F401  (a fixture)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")

OWN = "19AAPFU0939F1ZS"  # conftest.new_business
BUYER = gstin("29ABCDE1234F1Z")  # another state, valid check character
HEIC = b"\x00\x00\x00\x18ftypheic made-up photo"


def reading(seller=None, number="OUT-7", lines=None):
    return ReadResult((ExtractedInvoice(
        pages=(1,), doc_type="Invoice", seller_gstin=seller, doc_number=number, doc_date="05-10-2026",
        buyer_gstin=None, place_of_supply="West Bengal", invoice_total="1180.00",
        unclear=frozenset() if seller else frozenset({"seller_gstin"}),
        lines=lines or (ExtractedLine(page=1, description="Cotton tee", hsn="61091000", quantity="10", unit="PCS",
                                      taxable_value="1000.00", gst_rate="18", cgst="90.00", sgst="90.00"),),
    ),))


class FakeReader:
    id = "ai_bedrock_v1"

    def __init__(self, result=None, error=None):
        self.calls, self._result, self._error = [], result or reading(), error

    def read(self, content, media, limits, kind="purchase"):
        self.calls.append((media, kind))
        if self._error:
            raise PdfRefused(self._error)
        return self._result


CAPS = {"imports.own_invoices.ai_reads_per_month": "300", "imports.purchase.ai_reads_per_user_per_day": "100",
        "imports.purchase.ai_reads_platform_per_day": "300", "imports.purchase.ai_max_pages": "5"}


@pytest.fixture()
def ai(shop):  # noqa: F811
    pg, biz, _ = shop
    readers.clear_for_tests()
    register_readers()
    fake = FakeReader()
    bill_reader.set_bill_reader(fake)
    switch(pg, "imports.own_invoices.ai_reader_enabled", "true")
    r = post(pg, f"/api/v1/b/{biz}/filing-profile/frequency", {"frequency": "monthly", "effective_from": "2026-10-01"},
             key=uuid.uuid4().hex)
    assert r.status_code in (200, 201), r.text
    yield shop, fake
    bill_reader.set_bill_reader(None)
    switch(pg, "imports.own_invoices.ai_reader_enabled", "false")
    for key, value in CAPS.items():
        switch(pg, key, value)
    with pg.owner.begin() as c:
        c.execute(text("delete from platform.rate_counters where bucket like 'ai\\_bill\\_read:%'"))
    readers.clear_for_tests()


def send(shop_, name, content, ctype, sub="alice"):
    pg, biz, _ = shop_
    started = post(pg, f"/api/v1/b/{biz}/own-ai-files", {"file_name": name, "size_bytes": len(content)}, sub=sub,
                   key=uuid.uuid4().hex)
    assert started.status_code == 201, started.text
    up = started.json()["upload"]
    assert pg.client.post(up["url"], data=up["fields"], files={"file": (name, content, ctype)}).status_code == 204
    done = post(pg, f"/api/v1/b/{biz}/own-ai-files/{started.json()['file_id']}/complete", sub=sub)
    assert done.status_code == 202, done.text
    return started.json()["file_id"]


def read(shop_, name="inv.jpg", content=JPEG, ctype="image/jpeg", sub="alice"):
    file_id = send(shop_, name, content, ctype, sub)
    run_jobs(shop_)
    pg, biz, _ = shop_
    f = get(pg, f"/api/v1/b/{biz}/own-ai-files/{file_id}", sub).json()
    drafts = get(pg, f"/api/v1/b/{biz}/own-ai-drafts?file_id={file_id}", sub).json()["drafts"]
    return f, drafts


def body(**kw):
    line = {"hsn": "61091000", "quantity": "10", "unit": "PCS", "taxable_value": "1000.00", "gst_rate": "18",
            "cgst": "90.00", "sgst": "90.00"}
    out = {"doc_type": "Invoice", "doc_number": "OUT-7", "doc_date": "2026-10-05", "place_of_supply": "West Bengal",
           "invoice_total": "1180.00", "lines": [line]}
    lines = kw.pop("lines", None)
    out.update(kw)
    if lines is not None:
        out["lines"] = [{**line, **x} for x in lines]
    return out


def codes(res):
    return {(f["code"], f["level"]) for f in res.json()["findings"]}


def test_a_photo_read_by_ai_becomes_a_draft_and_nothing_reaches_the_return_before_confirm(ai):
    shop_, fake = ai
    pg, biz, _ = shop_
    f, (d,) = read(shop_)
    assert fake.calls == [("jpeg", "sale")] and f["status"] == "read"
    assert (d["reader"], d["doc_number"], d["decision"], d["practice"]) == ("ai_bedrock_v1", "OUT-7", None, False)
    assert d["lines"][0]["taxable_value"] == "1000.00" and d["unclear"] == ["seller_gstin"]
    assert scalar(pg.owner, "select count(*) from imports.documents") == 0
    assert scalar(pg.owner, "select count(*) from imports.import_runs") == 0
    done = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/confirm", body(), key="c1")
    assert done.status_code == 201, done.text
    assert done.json()["documents"] == 1 and done.json()["return_month"] == "2026-10"
    doc = pg.owner.connect().execute(text("select * from imports.documents")).one()
    assert (doc.doc_number, doc.gstin, doc.return_period, doc.source) == ("OUT-7", OWN, "2026-10", "own_upload")
    assert scalar(pg.owner, "select status from imports.import_runs") == "confirmed"
    assert get(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}").json()["decision"] == "confirmed"
    again = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/confirm", body(), key="c2")
    assert again.status_code == 409 and again.json()["error"]["code"] == "draft_decided"
    audit = scalar(pg.owner, "select data::text from platform.audit_log where action = 'imports.own_ai_confirmed'")
    assert "OUT-7" not in audit and OWN not in audit and "1000" not in audit  # ids and names only


def test_what_is_confirmed_is_what_the_seller_typed_not_what_was_read(ai):
    shop_, _ = ai
    pg, biz, _ = shop_
    _, (d,) = read(shop_)
    done = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/confirm",
                body(doc_number="OUT-8", invoice_total="1180.00"), key="c")
    assert done.status_code == 201, done.text
    assert scalar(pg.owner, "select doc_number from imports.documents") == "OUT-8"
    fields = scalar(pg.owner, "select data from platform.audit_log where action = 'imports.own_ai_confirmed'")
    assert "doc_number" in fields["fields_changed"]


def test_switched_off_no_upload_starts_and_no_reader_is_asked(ai):
    shop_, fake = ai
    pg, biz, _ = shop_
    switch(pg, "imports.own_invoices.ai_reader_enabled", "false")
    r = post(pg, f"/api/v1/b/{biz}/own-ai-files", {"file_name": "a.jpg", "size_bytes": 10}, key="k")
    assert r.status_code == 409 and r.json()["error"]["code"] == "ai_reader_off"
    assert get(pg, f"/api/v1/b/{biz}/own-ai-status").json() == {"enabled": False, "reads_left": 300}
    assert fake.calls == []


def test_a_failed_reading_is_a_blank_draft_with_a_plain_reason_and_no_values_in_the_audit(ai):
    shop_, _ = ai
    pg, _, _ = shop_
    bill_reader.set_bill_reader(FakeReader(error="pdf_paid_reader_failed"))
    f, (d,) = read(shop_, "inv.png", b"\x89PNG\r\n\x1a\n made-up", "image/png")
    assert (f["status"], d["reader"], d["lines"], d["skip_reason"]) == ("read", "none", [], "pdf_paid_reader_failed")
    assert "Type the invoice in" in d["skip_message"]
    data = scalar(pg.owner, "select data from platform.audit_log where action = 'imports.own_ai_read_skipped'")
    assert set(data) == {"file_id", "reader", "outcome"}


def test_heic_is_not_sent(ai):
    shop_, fake = ai
    _, (d,) = read(shop_, "inv.heic", HEIC, "image/heic")
    assert fake.calls == [] and d["skip_reason"] == "file_kind_not_read"


def test_a_read_just_after_midnight_on_the_1st_counts_for_the_new_month(ai, monkeypatch):
    """#987: 00:30 in India on 1 January is 19:00 UTC on 31 December. The read made then is gone from January's limit, also
    after 05:30, when the daily counters start again."""
    shop_, fake = ai
    switch(shop_[0], "imports.own_invoices.ai_reads_per_month", "1")
    seen = []
    for at in (datetime(2026, 12, 31, 19, 0, tzinfo=UTC), datetime(2027, 1, 1, 6, 0, tzinfo=UTC)):
        monkeypatch.setattr(own_ai, "get_clock", lambda at=at: FrozenClock(at))
        _, (d,) = read(shop_, f"{at:%d%H}.jpg", JPEG + f"{at:%d%H}".encode(), "image/jpeg")
        seen.append(d["skip_reason"])
    assert seen == [None, "monthly_reads_used"] and len(fake.calls) == 1


def test_the_monthly_cap_is_separate_from_purchase_bills_and_counts_failed_reads(ai):
    shop_, _ = ai
    pg = shop_[0]
    switch(pg, "imports.own_invoices.ai_reads_per_month", "1")
    switch(pg, "imports.purchase.ai_reads_per_month", "0")  # the bills' cap does not apply here
    failing = FakeReader(error="pdf_paid_reader_failed")
    bill_reader.set_bill_reader(failing)
    _, (first,) = read(shop_, "one.jpg", JPEG, "image/jpeg")
    _, (second,) = read(shop_, "two.jpg", JPEG + b"2", "image/jpeg")
    assert len(failing.calls) == 1 and second["skip_reason"] == "monthly_reads_used"
    switch(pg, "imports.purchase.ai_reads_per_month", "300")


def test_the_daily_caps_are_shared_with_the_bill_reader(ai):
    shop_, fake = ai
    pg = shop_[0]
    switch(pg, "imports.purchase.ai_reads_platform_per_day", "1")
    with pg.owner.begin() as c:  # a purchase bill already used today's one read
        c.execute(text("insert into platform.rate_counters (bucket, window_start, count) values"
                       " ('ai_bill_read:platform', date_trunc('day', now() at time zone 'utc') at time zone 'utc', 1)"
                       " on conflict do nothing"))
    _, (d,) = read(shop_)
    assert fake.calls == [] and d["skip_reason"] == "platform_reads_used"


def test_a_long_scan_is_not_sent(ai):
    shop_, fake = ai
    switch(shop_[0], "imports.purchase.ai_max_pages", "1")
    two = pdf([invoice_page("A-1", seller=OWN), invoice_page("A-2", seller=OWN)])
    _, drafts = read(shop_, "two.pdf", two, "application/pdf")
    assert fake.calls == []
    # #867: the AI is not asked, but a PDF with a text layer is still filled from its text, one draft per invoice.
    assert [(d["reader"], d["doc_number"], d["skip_reason"]) for d in drafts] == [
        ("pdf_text_v1", "A-1", None), ("pdf_text_v1", "A-2", None)]


def test_another_sellers_gstin_on_the_invoice_is_refused(ai):
    shop_, _ = ai
    pg, biz, _ = shop_
    bill_reader.set_bill_reader(FakeReader(reading(seller=BUYER)))
    _, (d,) = read(shop_)
    res = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/check", body())
    assert ("seller_gstin_not_yours", "block") in codes(res)
    out = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/confirm", body(), key="c")
    assert out.status_code == 422 and scalar(pg.owner, "select count(*) from imports.documents") == 0


def test_buyer_gstin_shape_and_check_digit_are_checked(ai):
    shop_, _ = ai
    pg, biz, _ = shop_
    _, (d,) = read(shop_)
    bad = BUYER[:14] + ("A" if BUYER[14] != "A" else "B")
    res = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/check", body(buyer_gstin=bad))
    assert ("buyer_gstin_invalid", "block") in codes(res)
    ok = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/check",
              body(buyer_gstin=BUYER, place_of_supply="Karnataka",
                   lines=[{"igst": "180.00", "cgst": "0", "sgst": "0"}]))
    assert not ok.json()["blocked"] and not ok.json()["differences"], ok.json()


def test_arithmetic_differences_need_the_sellers_tick(ai):
    shop_, _ = ai
    pg, biz, _ = shop_
    _, (d,) = read(shop_)
    odd = body(invoice_total="1200.00", lines=[{"cgst": "80.00", "sgst": "80.00"}])
    res = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/check", odd)
    assert {("tax_not_rate", "difference"), ("total_differs", "difference")} <= codes(res)
    assert not res.json()["blocked"]
    refused = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/confirm", odd, key="c1")
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "amounts_not_accepted"
    ticked = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/confirm", {**odd, "amounts_as_printed": True}, key="c2")
    assert ticked.status_code == 201, ticked.text


def test_tax_heads_against_the_place_of_supply_are_a_difference(ai):
    shop_, _ = ai
    pg, biz, _ = shop_
    _, (d,) = read(shop_)
    res = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/check", body(place_of_supply="Karnataka"))
    assert ("heads_vs_place", "difference") in codes(res)


def test_unequal_cgst_and_sgst_and_both_heads_are_blocks(ai):
    shop_, _ = ai
    pg, biz, _ = shop_
    _, (d,) = read(shop_)
    res = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/check",
               body(lines=[{"cgst": "100.00", "sgst": "80.00"}, {"igst": "18.00", "cgst": "9.00", "sgst": "9.00"}]))
    assert {("cgst_sgst_differ", "block"), ("igst_and_cgst", "block")} <= codes(res)


def test_a_short_hsn_for_the_sellers_turnover_is_a_block(ai):
    shop_, _ = ai
    pg, biz, _ = shop_
    _, (d,) = read(shop_)
    res = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/check", body(lines=[{"hsn": "6109"}]))
    assert ("hsn_too_short", "block") in codes(res)


def test_a_future_date_and_missing_fields_are_blocks(ai):
    shop_, _ = ai
    pg, biz, _ = shop_
    _, (d,) = read(shop_)
    res = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/check",
               body(doc_date="2026-12-01", doc_number=" ", lines=[{"hsn": "", "unit": "", "quantity": "x"}]))
    assert {("date_in_future", "block"), ("doc_number_missing", "block"), ("hsn_invalid", "block"),
            ("unit_missing", "block"), ("amount_invalid", "block")} <= codes(res)
    note = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/check", body(doc_type="Credit note"))
    assert ("original_missing", "block") in codes(note)


def test_the_same_number_already_in_kartaa_is_a_duplicate(ai):
    shop_, _ = ai
    pg, biz, _ = shop_
    _, (first,) = read(shop_)
    assert post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{first['id']}/confirm", body(), key="c1").status_code == 201
    _, (second,) = read(shop_, "again.jpg", JPEG + b"again", "image/jpeg")
    res = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{second['id']}/check", body(doc_number="out-7"))
    assert ("duplicate", "block") in codes(res)
    out = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{second['id']}/confirm", body(), key="c2")
    assert out.status_code == 422 and scalar(pg.owner, "select count(*) from imports.document_lines") == 1


def issued_in_kartaa(pg, biz, number, practice=False, kind="invoice", cancelled=False):
    """A finalized sales document as the database owner with triggers off (test setup only; as the filing tests do)."""
    with pg.owner.connect() as c:
        c.execute(text("set session_replication_role = replica"))
        c.execute(text(
            "insert into sales.documents (id, business_id, draft_id, kind, is_practice, series_id, doc_number, doc_date,"
            " fy, gstin, supplier_state_code, pos_state_code, is_inter_state, supply_class, gross_total,"
            " line_discount_total, invoice_discount, charges_total, taxable_total, cgst_total, sgst_total, utgst,"
            " igst_total, doc_total, amount_in_words, print, rounding_mode, method_version, finalized_by) values"
            " (:d, :b, :dr, :k, :p, :sr, :n, '2026-10-01', '2026-27', :g, '19', '19', false, 'B2CS', 100, 0, 0,"
            " 0, 100, 9, 9, false, 0, 118, 'x', '{}', 'none', 'v1', :u)"),
            {"d": (doc := uuid.uuid4()), "b": biz, "dr": uuid.uuid4(), "p": practice, "sr": uuid.uuid4(), "n": number,
             "g": OWN, "u": uuid.uuid4(), "k": kind})
        c.execute(text(
            "insert into sales.document_lines (id, business_id, document_id, line_no, name, hsn, uqc, quantity,"
            " unit_price, gross, line_discount, discount_share, charge_share, taxable, rate, rate_confirmed)"
            " values (:l, :b, :d, 1, 'Tee', '61091000', 'PCS', 1, 100, 100, 0, 0, 0, 100, 18, true)"),
            {"l": uuid.uuid4(), "b": biz, "d": doc})
        if cancelled:
            c.execute(text(
                "insert into sales.document_cancellations (id, business_id, document_id, reason, declared_not_delivered,"
                " cancelled_by) values (:i, :b, :d, 'raised_in_error', true, :u)"),
                {"i": uuid.uuid4(), "b": biz, "d": doc, "u": uuid.uuid4()})
        c.execute(text("set session_replication_role = default"))
        c.commit()


def test_the_same_number_issued_in_kartaa_is_a_duplicate_but_a_practice_one_is_not(ai):
    shop_, _ = ai
    pg, biz, _ = shop_
    _, (d,) = read(shop_)
    issued_in_kartaa(pg, biz, "PRAC-1", practice=True)
    assert ("duplicate", "block") not in codes(post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/check",
                                                   body(doc_number="PRAC-1")))
    issued_in_kartaa(pg, biz, "OUT-7")
    assert ("duplicate", "block") in codes(post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/check", body()))


def test_a_cancelled_kartaa_invoice_number_is_a_duplicate(ai):
    # #734: v_filing_lines leaves cancelled invoices out, but their number can't be used again that year.
    shop_, _ = ai
    pg, biz, _ = shop_
    _, (d,) = read(shop_)
    issued_in_kartaa(pg, biz, "OUT-7", cancelled=True)
    assert ("duplicate", "block") in codes(post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/check", body()))
    assert ("duplicate", "block") not in codes(post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/check",
                                                   body(doc_date="2027-04-05")))  # another financial year


def test_a_kartaa_debit_note_number_is_a_duplicate(ai):
    shop_, _ = ai
    pg, biz, _ = shop_
    _, (d,) = read(shop_)
    issued_in_kartaa(pg, biz, "DN-3", kind="debit_note")
    note = body(doc_type="Debit note", doc_number="DN-3", original_number="OUT-1")
    assert ("duplicate", "block") in codes(post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/check", note))
    assert ("duplicate", "block") not in codes(post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/check",
                                                   body(doc_number="DN-3")))  # an invoice with that number is not


def test_a_filed_month_refuses_and_leaves_nothing_behind(ai, monkeypatch):
    from app.modules.filing.interface import PeriodLocked

    shop_, _ = ai
    pg, biz, _ = shop_
    _, (d,) = read(shop_)

    def locked(*a, **k):
        raise PeriodLocked("period_locked", "Your Oct 2026 return is already filed.")

    monkeypatch.setattr("app.modules.imports.confirm.target_return_instance", locked)
    out = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/confirm", body(), key="c")
    assert out.status_code == 409 and out.json()["error"]["code"] == "period_locked"
    for table in ("imports.documents", "imports.import_runs", "imports.uploads", "imports.own_ai_reviews"):
        assert scalar(pg.owner, f"select count(*) from {table}") == 0, table


def test_set_aside_is_once_and_writes_nothing_to_the_return(ai):
    shop_, _ = ai
    pg, biz, _ = shop_
    _, (d,) = read(shop_)
    out = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/set-aside")
    assert out.status_code == 200 and out.json()["decision"] == "set_aside"
    assert post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/confirm", body(), key="c").status_code == 409
    assert scalar(pg.owner, "select count(*) from imports.documents") == 0
    open_drafts = get(pg, f"/api/v1/b/{biz}/own-ai-drafts?open_only=true").json()["drafts"]
    assert open_drafts == []


def test_roles_and_other_businesses(ai):
    shop_, _ = ai
    pg, biz, _ = shop_
    _, (d,) = read(shop_)
    assert get(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}", "cathy").status_code == 200  # the CA reads
    for sub in ("cathy", "bill"):
        r = post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/confirm", body(), sub=sub, key=f"k-{sub}")
        assert r.status_code == 404, sub
    assert get(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}", "bill").status_code == 404
    other = new_business(pg, "bob")
    assert get(pg, f"/api/v1/b/{other}/own-ai-drafts/{d['id']}", "bob").status_code == 404
    assert post(pg, f"/api/v1/b/{other}/own-ai-drafts/{d['id']}/confirm", body(), sub="bob", key="b").status_code == 404
    assert get(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}", "bob").status_code == 404


def test_drafts_and_reviews_are_insert_only(ai):
    shop_, _ = ai
    pg, biz, _ = shop_
    _, (d,) = read(shop_)
    post(pg, f"/api/v1/b/{biz}/own-ai-drafts/{d['id']}/set-aside")
    for table in ("imports.own_ai_drafts", "imports.own_ai_reviews"):
        with pytest.raises(Exception):  # noqa: B017 - the trigger's error
            with pg.owner.begin() as c:
                c.execute(text(f"delete from {table}"))


def test_the_same_file_twice_is_rejected(ai):
    shop_, fake = ai
    read(shop_)
    f, _ = read(shop_)
    assert (f["status"], f["reject_reason"]) == ("rejected", "already_uploaded") and len(fake.calls) == 1


def test_a_pdf_ai_did_not_read_is_filled_from_its_text_and_only_the_blank_needs_typing(ai):
    # #867: a text PDF with one value it does not print (here the quantity) is typed in on this card, not retyped.
    shop_, _ = ai
    bill_reader.set_bill_reader(FakeReader(error="pdf_paid_reader_failed"))
    page = invoice_page("OWN-3", seller=OWN, lines=(("6109", "", "PCS", "200.00", "18", "18.00", "18.00", ""),))
    f, (d,) = read(shop_, "own.pdf", pdf([page]), "application/pdf")
    assert (f["status"], d["reader"], d["skip_reason"], d["doc_number"]) == ("read", "pdf_text_v1", None, "OWN-3")
    (line,) = d["lines"]
    assert (line["hsn"], line["taxable_value"], line["quantity"]) == ("6109", "200.00", None)
    assert "quantity" in line["unclear"]
