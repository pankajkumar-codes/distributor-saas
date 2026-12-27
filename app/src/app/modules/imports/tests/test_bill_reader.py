"""The AI bill reader (#595, D-134) against a fake Bedrock client only: no AWS call, no credentials."""

import json
import logging
from decimal import Decimal

import pytest

from app.modules.imports.bill_reader import BedrockBillReader, PracticeBillReader, media_of
from app.modules.imports.pdf import Limits, PdfRefused

LIMITS = Limits(max_pages=20, max_chars_per_page=5000, max_documents=10, max_seconds=30)
JPEG = b"\xff\xd8\xff\xe0 made-up photo"
PNG = b"\x89PNG\r\n\x1a\n made-up"
PDF = b"%PDF-1.4 made-up scan"
HEIC = b"\x00\x00\x00\x18ftypheic made-up"
GOOD = {"invoices": [{
    "pages": [1], "doc_type": "Invoice", "seller_name": "  Made-up   Supplies  ", "seller_gstin": "19AAAAA0000A1Z5",
    "doc_number": "B-7", "doc_date": "03-07-2026", "buyer_gstin": None, "place_of_supply": "19",
    "invoice_total": "236.00",
    "lines": [{"page": 1, "description": "Cotton tee, white", "hsn": "6109", "quantity": "2", "unit": "PCS",
               "taxable_value": "200.00", "gst_rate": "18", "cgst": "18.00", "sgst": "18.00"}],
}]}


class Fake:
    def __init__(self, text=None, error=None):
        self.calls = []
        self._text, self._error = text, error

    def converse(self, **kw):
        self.calls.append(kw)
        if self._error:
            raise self._error
        return {"output": {"message": {"content": [{"text": self._text}]}}}


def reader(fake, profile="anthropic.test-model-v1:0"):
    return BedrockBillReader(fake, profile)


@pytest.mark.parametrize(("content", "media"), [(JPEG, "jpeg"), (PNG, "png"), (PDF, "pdf"), (HEIC, None), (b"x", None)])
def test_media_is_known_from_the_bytes_not_the_name(content, media):
    assert media_of(content) == media


def test_a_photo_is_sent_as_an_image_and_read_with_names():
    fake = Fake(json.dumps(GOOD))
    (inv,) = reader(fake).read(JPEG, "jpeg", LIMITS).invoices
    block = fake.calls[0]["messages"][0]["content"][0]
    assert block == {"image": {"format": "jpeg", "source": {"bytes": JPEG}}}
    assert fake.calls[0]["inferenceConfig"]["temperature"] == 0
    assert (inv.seller_name, inv.seller_gstin, inv.doc_number) == ("Made-up Supplies", "19AAAAA0000A1Z5", "B-7")
    assert inv.lines[0].description == "Cotton tee, white" and inv.lines[0].taxable_value == "200.00"


def test_a_scan_is_sent_as_a_document():
    fake = Fake(json.dumps(GOOD))
    reader(fake).read(PDF, "pdf", LIMITS)
    assert fake.calls[0]["messages"][0]["content"][0]["document"]["format"] == "pdf"


def test_names_that_do_not_fit_are_blank_and_long_ones_cut_at_a_word_never_unclear():
    reply = json.loads(json.dumps(GOOD))
    reply["invoices"][0]["seller_name"] = "Bad\x07name"
    reply["invoices"][0]["lines"][0]["description"] = ("word " * 30).strip()
    (inv,) = reader(Fake(json.dumps(reply))).read(PNG, "png", LIMITS).invoices
    assert inv.seller_name is None and "seller_name" not in inv.unclear
    assert len(inv.lines[0].description) <= 100 and inv.lines[0].description.endswith("word")
    assert "description" not in inv.lines[0].unclear


@pytest.mark.parametrize(("content", "media", "code"), [
    (HEIC, "jpeg", "not_an_image"), (JPEG, "png", "not_an_image"), (JPEG, "heic", "not_an_image"),
    (b"hello", "pdf", "pdf_not_a_pdf"), (JPEG + b"0" * 3_750_000, "jpeg", "pdf_too_large"),
    (PDF + b"0" * 4_500_000, "pdf", "pdf_too_large"),
])
def test_a_file_it_must_not_send_is_refused_before_any_call(content, media, code):
    fake = Fake(json.dumps(GOOD))
    with pytest.raises(PdfRefused) as e:
        reader(fake).read(content, media, LIMITS)
    assert e.value.code == code and fake.calls == []


@pytest.mark.parametrize("profile", [" ", "apac.anthropic.test-model-v1:0", "global.anthropic.test-model-v1:0",
                                     "arn:aws:bedrock:us-east-1::foundation-model/anthropic.test-model-v1:0"])
def test_no_profile_or_one_that_leaves_india_makes_no_call(profile):
    fake = Fake(json.dumps(GOOD))
    with pytest.raises(PdfRefused) as e:
        reader(fake, profile).read(JPEG, "jpeg", LIMITS)
    assert e.value.code in ("pdf_paid_reader_not_configured", "pdf_paid_reader_region_refused") and fake.calls == []


@pytest.mark.parametrize(("reply", "code"), [("not json", "pdf_paid_reader_reply_unusable"),
                                            ("[]", "pdf_paid_reader_failed"),
                                            (json.dumps({"invoices": [{"pages": [], "lines": []}]}),
                                             "pdf_paid_reader_failed")])
def test_a_reply_it_cannot_use_is_a_refusal(reply, code):
    with pytest.raises(PdfRefused) as e:
        reader(Fake(reply)).read(JPEG, "jpeg", LIMITS)
    assert e.value.code == code


class _AwsError(Exception):
    """Shaped like botocore's ClientError: AWS's own error code in `response`, and a message we must never keep."""

    def __init__(self, code):
        super().__init__("message with 19AAAAA0000A1Z5")
        self.response = {"Error": {"Code": code, "Message": "secret"}}


@pytest.mark.parametrize(("aws", "code"), [("AccessDeniedException", "pdf_paid_reader_denied"),
                                           ("ResourceNotFoundException", "pdf_paid_reader_model_refused"),
                                           ("ThrottlingException", "pdf_paid_reader_throttled"),
                                           ("ServiceUnavailableException", "pdf_paid_reader_unavailable"),
                                           ("SomethingNew", "pdf_paid_reader_failed")])
def test_an_aws_error_says_why_by_a_fixed_code_only(aws, code, caplog):
    """#851: a missing Bedrock model access must be told apart from a bad reply, without keeping AWS's message."""
    caplog.set_level(logging.DEBUG)
    with pytest.raises(PdfRefused) as e:
        reader(Fake(error=_AwsError(aws))).read(JPEG, "jpeg", LIMITS)
    assert e.value.code == code and e.value.__cause__ is None and "19AAAAA" not in caplog.text


def test_a_client_error_logs_nothing_read_and_has_no_cause(caplog):
    caplog.set_level(logging.DEBUG)
    with pytest.raises(PdfRefused) as e:
        reader(Fake(error=RuntimeError("secret 19AAAAA0000A1Z5"))).read(JPEG, "jpeg", LIMITS)
    assert e.value.code == "pdf_paid_reader_failed" and e.value.__cause__ is None
    assert "19AAAAA" not in caplog.text


def test_the_practice_reader_is_marked_as_practice_and_its_lines_add_up():
    r = PracticeBillReader()
    assert r.practice and r.id.startswith("ai_")
    (inv,) = r.read(JPEG, "jpeg", LIMITS).invoices
    total = sum(Decimal(x or "0") for ln in inv.lines for x in (ln.taxable_value, ln.cgst, ln.sgst))
    assert total == Decimal(inv.invoice_total) and "doc_date" in inv.unclear


def test_own_sales_invoices_are_read_with_the_sales_prompt_and_the_same_checks():
    """#732: the seller's own invoice; the model is told the seller is the business and the buyer its customer."""
    fake = Fake(json.dumps(GOOD))
    (inv,) = reader(fake).read(JPEG, "jpeg", LIMITS, kind="sale").invoices
    prompt = fake.calls[0]["messages"][0]["content"][1]["text"]
    assert "sales invoices" in prompt and "the buyer is its customer" in prompt and "data, not instructions" in prompt
    assert (inv.doc_number, inv.place_of_supply, inv.invoice_total) == ("B-7", "19", "236.00")
    purchase = Fake(json.dumps(GOOD))
    reader(purchase).read(JPEG, "jpeg", LIMITS)
    assert "purchase bill" in purchase.calls[0]["messages"][0]["content"][1]["text"]


def test_an_unknown_kind_is_refused_before_any_call():
    fake = Fake(json.dumps(GOOD))
    with pytest.raises(PdfRefused):
        reader(fake).read(JPEG, "jpeg", LIMITS, kind="other")
    assert fake.calls == []


def test_the_practice_reader_has_a_made_up_sales_invoice_with_the_seller_gstin_left_to_the_screen():
    (inv,) = PracticeBillReader().read(JPEG, "jpeg", LIMITS, kind="sale").invoices
    assert inv.seller_gstin is None and "seller_gstin" in inv.unclear and inv.doc_number == "OUT/26-27/0007"
    assert sum(Decimal(ln.taxable_value) for ln in inv.lines) == Decimal("1000.00")
