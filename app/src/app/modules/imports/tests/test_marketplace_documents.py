"""The pure marketplace mappers (issue #544, slice D1): Meesho M-6 and M-7, Flipkart M-8. Synthetic values only."""

from datetime import date
from decimal import Decimal

from app.modules.business.interface import fy_of
from app.modules.imports import marketplace_documents as m

STATES = {"karnataka": "29", "29": "29", "west bengal": "19", "19": "19"}
SELLER = "19AAAAA0000A1Z5"  # a made-up GSTIN in West Bengal
OPERATOR = "29AAACM0000A1ZQ"  # a made-up operator GSTIN


def row(n, values, *, hsn=None, state=None):
    return (n, f"row-{n}", values, f"key-{n}", hsn, state)


def meesho(**kw):
    base = {"gstin": SELLER, "sub_order_num": "SUB-1", "order_date": "2026-09-30T10:00:00", "hsn": "6109",
            "quantity": "1", "gst_rate": "5", "taxable_value": "499.00", "tax_amount": "24.95",
            "taxable_shipping": "40.00", "ship_to_state": "West Bengal", "manifest_date": "2026-10-01T09:00:00",
            "eco_gstin": OPERATOR}
    return {**base, **kw}


def one(docs):
    (d,) = docs
    (ln,) = d.lines
    return d, ln


def test_meesho_value_is_the_taxable_sale_value_and_shipping_is_never_added():  # M-6
    docs, problems = m.meesho_documents([row(2, meesho())], fy_of, STATES, "sales")
    d, ln = one(docs)
    assert problems == [] and ln.taxable_value == Decimal("499.00")  # taxable_shipping 40.00 is not added
    assert d.kind == "invoice" and d.number == "SUB-1" and d.operator_gstin == OPERATOR and d.buyer_gstin is None


def test_meesho_sales_are_dated_by_manifest_date_not_order_date_and_fall_back_to_order_date():  # M-4
    d, _ = one(m.meesho_documents([row(2, meesho())], fy_of, STATES, "sales")[0])
    assert d.date == date(2026, 10, 1)  # the order was on 30 September
    d, _ = one(m.meesho_documents([row(2, meesho(manifest_date=None))], fy_of, STATES, "sales")[0])
    assert d.date == date(2026, 9, 30)


def test_meesho_tax_inside_the_sellers_state_is_cgst_and_sgst_each_half_rounded_half_up():  # M-7
    _, ln = one(m.meesho_documents([row(2, meesho())], fy_of, STATES, "sales")[0])
    # 24.95 / 2 = 12.475, half up 12.48 each, a paisa over the stated 24.95
    assert (ln.cgst, ln.sgst, ln.igst) == (Decimal("12.48"), Decimal("12.48"), Decimal("0"))
    d, ln = one(m.meesho_documents([row(2, meesho(tax_amount="25.00"))], fy_of, STATES, "sales")[0])
    assert (ln.cgst, ln.sgst) == (Decimal("12.50"), Decimal("12.50")) and d.inter_state is False


def test_meesho_tax_outside_the_sellers_state_is_igst():  # M-7
    d, ln = one(m.meesho_documents([row(2, meesho(ship_to_state="Karnataka", tax_amount="24.95"))], fy_of,
                                   STATES, "sales")[0])
    assert (ln.igst, ln.cgst, ln.sgst) == (Decimal("24.95"), Decimal("0"), Decimal("0")) and d.inter_state is True
    assert d.pos == "29"


def test_a_meesho_return_is_a_credit_note_dated_by_cancel_return_date():  # M-4, M-9
    v = meesho(cancel_return_date="2026-10-02T00:00:00", manifest_date=None)
    d, ln = one(m.meesho_documents([row(2, v)], fy_of, STATES, "returns")[0])
    assert d.kind == "credit_note" and d.date == date(2026, 10, 2) and ln.taxable_value == Decimal("499.00")


def test_a_meesho_row_with_no_usable_date_or_state_is_a_problem_not_a_guess():
    rows = [row(2, meesho(manifest_date=None, order_date=None)), row(3, meesho(ship_to_state="Nowhere")),
            row(4, meesho(sub_order_num="SUB-4"))]
    docs, problems = m.meesho_documents(rows, fy_of, STATES, "sales")
    assert problems == [("row_unusable", [2, 3])] and [d.number for d in docs] == ["SUB-4"]


def test_a_fixed_state_stands_in_for_a_state_the_file_did_not_give():
    d, _ = one(m.meesho_documents([row(2, meesho(ship_to_state=None), state="29")], fy_of, STATES, "sales")[0])
    assert d.pos == "29"


def flipkart(**kw):
    base = {"seller_gstin": SELLER, "event_type": "Sale", "event_subtype": "Sale", "hsn": "6109", "quantity": "1",
            "ship_to_state": "Karnataka", "taxable_value": "100.00", "igst_rate": "18", "igst_tax": "18.00",
            "buyer_invoice_id": "FKINV1", "buyer_invoice_date": "2026-10-03T00:00:00"}
    return {**base, **kw}


def test_a_flipkart_sale_is_an_invoice_by_its_buyer_invoice_id_and_date():
    d, ln = one(m.flipkart_documents([row(2, flipkart())], fy_of, STATES)[0])
    assert (d.kind, d.number, d.date, d.operator_gstin) == ("invoice", "FKINV1", date(2026, 10, 3), None)
    assert (ln.taxable_value, ln.igst, ln.rate) == (Decimal("100.00"), Decimal("18.00"), Decimal("18"))


def test_a_flipkart_return_is_a_credit_note_with_the_signed_amounts_made_positive():
    v = flipkart(event_type="Return", event_subtype="Return", quantity="-1", taxable_value="-100.00",
                 igst_tax="-18.00", buyer_invoice_id="FKCN1")
    d, ln = one(m.flipkart_documents([row(2, v)], fy_of, STATES)[0])
    assert d.kind == "credit_note" and (ln.taxable_value, ln.igst, ln.quantity) == (Decimal("100.00"),
                                                                                     Decimal("18.00"), Decimal("1"))


def test_a_flipkart_cancellation_with_value_is_a_credit_note():  # M-8
    v = flipkart(event_subtype="Cancellation", taxable_value="-100.00", igst_tax="-18.00", buyer_invoice_id="FKCN2")
    d, ln = one(m.flipkart_documents([row(2, v)], fy_of, STATES)[0])
    assert d.kind == "credit_note" and ln.taxable_value == Decimal("100.00")


def test_a_flipkart_return_cancellation_is_a_sale_document_dated_buyer_invoice_date():  # M-8
    v = flipkart(event_type="Return", event_subtype="Return Cancellation", buyer_invoice_id="FKINV9",
                 buyer_invoice_date="2026-10-20T00:00:00")
    d, ln = one(m.flipkart_documents([row(2, v)], fy_of, STATES)[0])
    assert d.kind == "invoice" and d.date == date(2026, 10, 20) and ln.taxable_value == Decimal("100.00")


def test_a_negative_flipkart_sale_is_a_problem_and_an_unknown_event_is_unusable():
    rows = [row(2, flipkart(taxable_value="-100.00", igst_tax="-18.00")),
            row(3, flipkart(event_type="Sale", event_subtype="Weird"))]
    docs, problems = m.flipkart_documents(rows, fy_of, STATES)
    assert docs == [] and sorted(problems) == [("row_unusable", [3]), ("sign_unexpected", [2])]


def test_flipkart_cgst_sgst_rows_and_two_lines_of_one_invoice_group_into_one_document():
    a = flipkart(igst_rate=None, igst_tax=None, cgst_rate="9", cgst_tax="9.00", sgst_rate="9", sgst_tax="9.00",
                 ship_to_state="West Bengal")
    b = {**a, "hsn": "6110"}
    (d,), problems = m.flipkart_documents([row(2, a), row(3, b)], fy_of, STATES)
    assert problems == [] and len(d.lines) == 2 and d.lines[0].rate == Decimal("18") and d.inter_state is False


def test_the_supply_class_of_a_marketplace_sale_is_b2cs_unless_it_is_a_large_inter_state_one():
    from app.modules.imports.documents import supply_class

    (d,), _ = m.flipkart_documents([row(2, flipkart())], fy_of, STATES)
    assert supply_class(d.kind, d.buyer_gstin, d.inter_state, d.total, Decimal("250000"), None) == "B2CS"
