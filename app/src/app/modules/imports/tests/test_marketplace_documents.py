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


def test_a_flipkart_sale_to_a_registered_buyer_is_b2b_and_its_return_a_registered_note():  # #908
    from app.modules.imports.documents import supply_class

    gstin = "29demob5678b1zd"
    ret = flipkart(event_type="Return", event_subtype="Return", taxable_value="-100.00", igst_tax="-18.00",
                   buyer_invoice_id="FKCN1", buyer_gstin=gstin)
    (sale, note), problems = m.flipkart_documents([row(2, flipkart(buyer_gstin=gstin)), row(3, ret)], fy_of, STATES)
    assert problems == [] and sale.buyer_gstin == note.buyer_gstin == gstin.upper()
    assert supply_class(sale.kind, sale.buyer_gstin, sale.inter_state, sale.total, Decimal("250000"), None) == "B2B"
    assert supply_class(note.kind, note.buyer_gstin, note.inter_state, note.total, Decimal("250000"), None) == "CDNR"


def test_two_lines_of_one_flipkart_invoice_with_different_buyers_are_a_problem():  # #908
    rows = [row(2, flipkart(buyer_gstin="29DEMOB5678B1ZD")), row(3, flipkart())]
    assert m.flipkart_documents(rows, fy_of, STATES)[1] == [("place_of_supply_disagrees", [3])]


def test_the_supply_class_of_a_marketplace_sale_is_b2cs_unless_it_is_a_large_inter_state_one():
    from app.modules.imports.documents import supply_class

    (d,), _ = m.flipkart_documents([row(2, flipkart())], fy_of, STATES)
    assert supply_class(d.kind, d.buyer_gstin, d.inter_state, d.total, Decimal("250000"), None) == "B2CS"


# --- Amazon (#626, answers A1 to A8) ---------------------------------------------------------------------------------

def amazon(**kw):
    base = {"seller_gstin": SELLER, "txn_type": "Shipment", "invoice_number": "IN-1", "invoice_date": "2026-07-04T10:00:00",
            "hsn": "61091000", "quantity": "1", "ship_to_state": "Karnataka", "taxable_value": "100.00",
            "total_tax": "18.00", "igst_rate": "18", "igst_tax": "18.00", "cgst_tax": "0", "sgst_tax": "0",
            "utgst_tax": "0", "cess_tax": "0", "credit_note_no": None, "credit_note_date": None}
    return {**base, **kw}


def refund(**kw):
    return amazon(**{"txn_type": "Refund", "taxable_value": "-100.00", "total_tax": "-18.00", "igst_tax": "-18.00",
                     "credit_note_no": "CN-1", "credit_note_date": "2026-08-02T00:00:00", **kw})


def test_amazon_shipment_is_an_invoice_by_its_number_and_date_and_has_no_operator_gstin_from_the_file():  # A2, A7
    d, ln = one(m.amazon_documents([row(2, amazon())], fy_of, STATES)[0])
    assert (d.kind, d.number, d.date, d.pos, d.inter_state) == ("invoice", "IN-1", date(2026, 7, 4), "29", True)
    assert d.operator_gstin is None and d.buyer_gstin is None  # Amazon's GSTIN is the seller's setting, applied at build
    assert (ln.taxable_value, ln.igst, ln.rate) == (Decimal("100.00"), Decimal("18.00"), Decimal("18"))


def test_amazon_refund_is_a_credit_note_in_its_own_month_linked_to_the_sale():  # A2, s.34(2)
    d, ln = one(m.amazon_documents([row(3, refund())], fy_of, STATES)[0])
    assert (d.kind, d.number, d.date) == ("credit_note", "CN-1", date(2026, 8, 2))
    assert (d.original_number, d.original_date) == ("IN-1", date(2026, 7, 4))
    assert (ln.taxable_value, ln.igst) == (Decimal("100.00"), Decimal("18.00"))  # absolute values


def test_amazon_refund_with_no_credit_note_date_never_takes_the_invoice_date():  # A2
    docs, problems = m.amazon_documents([row(3, refund(credit_note_date=None))], fy_of, STATES)
    assert docs == [] and problems == [("row_unusable", [3])]


def test_amazon_value_is_tax_exclusive_gross_and_shipping_is_never_added_but_its_tax_is_counted():  # A3
    v = amazon(taxable_value="145.00", total_tax="26.10", shipping_basis="40.00", shipping_igst="7.20",
               gift_wrap_basis="5.00", gift_wrap_igst="0.90", shipping_amount="47.20")
    _, ln = one(m.amazon_documents([row(2, v)], fy_of, STATES)[0])
    assert (ln.taxable_value, ln.igst) == (Decimal("145.00"), Decimal("26.10"))


def test_amazon_inside_the_state_utgst_goes_with_sgst_and_a_b2b_row_keeps_the_buyer():  # A6
    v = amazon(ship_to_state="West Bengal", igst_rate="0", igst_tax="0", cgst_rate="9", sgst_rate="9", cgst_tax="9.00",
               sgst_tax="0", utgst_tax="9.00", buyer_gstin="19AAAAB0000B1Z5")
    d, ln = one(m.amazon_documents([row(2, v)], fy_of, STATES)[0])
    assert (ln.cgst, ln.sgst, ln.igst, ln.rate) == (Decimal("9.00"), Decimal("9.00"), Decimal("0"), Decimal("18"))
    assert d.buyer_gstin == "19AAAAB0000B1Z5" and d.inter_state is False


def test_amazon_two_units_on_one_invoice_are_one_document_and_wrong_signs_are_problems():
    docs, problems = m.amazon_documents([row(2, amazon()), row(3, amazon()), row(4, amazon(taxable_value="-1.00"))],
                                        fy_of, STATES)
    assert len(docs) == 1 and len(docs[0].lines) == 2 and problems == [("sign_unexpected", [4])]
    _, problems = m.amazon_documents([row(5, refund(taxable_value="100.00"))], fy_of, STATES)
    assert problems == [("sign_unexpected", [5])]


def test_amazon_taxes_that_do_not_add_up_are_never_mapped():  # A3 (the reader holds such a row first)
    docs, problems = m.amazon_documents([row(2, amazon(total_tax="20.00"))], fy_of, STATES)
    assert docs == [] and problems == [("row_unusable", [2])]


def test_a_note_with_no_known_original_is_placed_by_its_own_figures():
    from app.modules.imports.documents import supply_class

    threshold = Decimal("100000")
    assert supply_class("credit_note", "19AAACX2222B1ZU", False, Decimal("50"), threshold, None) == "CDNR"
    assert supply_class("credit_note", None, True, Decimal("200000"), threshold, None) == "CDNUR"
    assert supply_class("credit_note", None, True, Decimal("50000"), threshold, None) == "B2CS"
    assert supply_class("debit_note", None, False, Decimal("200000"), threshold, None) == "B2CS"  # intra-state
    # A known original still decides.
    assert supply_class("credit_note", None, True, Decimal("50"), threshold, "B2CL") == "CDNUR"
    assert supply_class("credit_note", None, True, Decimal("200000"), threshold, "B2CS") == "B2CS"


# -- D-213: notes that carry a value and no goods -----------------------------------------------------------------------

def cashback(**kw):
    base = {"seller_gstin": SELLER, "document_type": "Credit Note", "note_no": "LY-1", "invoice_date": "2026-08-18T00:00:00",
            "taxable_value": "6.78", "igst_rate": "18", "igst_tax": "1.22", "ship_to_state": "Karnataka", "hsn": "84145130",
            "sale_number": "LW-36", "sale_date": "2026-08-17"}
    return {**base, **kw}


def test_flipkart_cash_back_adds_to_the_sale_and_its_debit_note_takes_it_off_with_no_quantity():  # #906
    back = cashback(document_type="Debit Note", note_no="LZ-1", taxable_value="-6.78", igst_tax="-1.22")
    docs, problems = m.flipkart_cashback_documents([row(2, cashback()), row(3, back)], fy_of, STATES)
    assert problems == []
    plus, minus = docs
    assert (plus.kind, plus.note_type, plus.number, plus.pos) == ("debit_note", "bank_offer_credit_note", "LY-1", "29")
    assert (minus.kind, minus.note_type) == ("credit_note", "bank_offer_debit_note")
    assert (plus.original_number, plus.original_date) == ("LW-36", date(2026, 8, 17))
    for d in docs:
        (ln,) = d.lines
        assert (ln.quantity, ln.taxable_value, ln.igst, ln.rate) == (0, Decimal("6.78"), Decimal("1.22"), 18)


def test_flipkart_cash_back_without_its_order_or_with_the_wrong_sign_is_a_problem_not_a_guess():
    rows = [row(2, cashback(hsn=None)), row(3, cashback(taxable_value="-6.78")), row(4, cashback(document_type="Memo"))]
    docs, problems = m.flipkart_cashback_documents(rows, fy_of, STATES)
    assert docs == [] and sorted(problems) == [("cashback_sale_missing", [2]), ("row_unusable", [4]), ("sign_unexpected", [3])]


def cut(**kw):
    return meesho(**{"quantity": "0", "taxable_value": "-15.25", "tax_amount": "-2.745", "gst_rate": "18", "manifest_date": None,
                     "order_date": "2026-07-10T00:00:00", "month_number": "7", **kw})


def test_a_meesho_price_cut_is_a_credit_note_of_its_own_beside_the_sale_and_the_return():  # #907
    docs, problems = m.meesho_documents([row(2, meesho()), row(3, cut(ship_to_state="Karnataka"))], fy_of, STATES, "sales")
    assert problems == []
    sale, note = docs
    assert (sale.kind, sale.number, sale.note_type) == ("invoice", "SUB-1", None)
    assert (note.kind, note.number, note.note_type) == ("credit_note", "SUB-1 PC 2026-07", "price_cut")
    (ln,) = note.lines
    assert (ln.quantity, ln.taxable_value, ln.igst) == (0, Decimal("15.25"), Decimal("2.75"))  # 2.745, half up
    assert note.operator_gstin == OPERATOR


def test_a_price_cut_is_dated_in_the_month_meesho_reported_it():
    assert m.price_cut_date(cut()) == date(2026, 7, 31)  # not the order date
    assert m.price_cut_date(cut(month_number="8")) == date(2026, 8, 31)  # an August note on a July order
    assert m.price_cut_date(cut(order_date="2026-12-20T00:00:00", month_number="1")) == date(2027, 1, 31)
    printed = date(2026, 7, 16)  # the note's own PDF says the day, when it is in the reported month
    assert m.price_cut_date(cut(), printed) == printed
    assert m.price_cut_date(cut(month_number="8"), printed) == date(2026, 8, 31)
    assert m.price_cut_date(cut(month_number="")) is None and m.price_cut_date(cut(month_number="13")) is None


def test_a_price_cut_with_mixed_signs_is_a_problem():
    docs, problems = m.meesho_documents([row(2, cut(tax_amount="2.75"))], fy_of, STATES, "sales")
    assert docs == [] and problems == [("sign_unexpected", [2])]
