"""Documents from a marketplace report's included rows (CA marketplace confirm answers; issue #544,
slice D1). Pure: no database, no refdata. Confirm calls a mapper only for a profile whose refdata
`imports.profile.<id>.treatment_confirmed` is true, so each platform is switched on by a reviewed refdata change.

Meesho (items M-6 and M-7). The file has one row per sub order and no invoice number, so the sub order number stands
in as the document number (the seller's own invoice is Meesho's, and its number is only in Meesho's PDFs). A sales row
is an invoice dated by `manifest_date` (`order_date` where there is no manifest date); a return row is a credit note
dated by `cancel_return_date`. The value is `total_taxable_sale_value` as it stands: it already holds the shipping
and other charges, so `taxable_shipping` is read and never added (M-6). The file states one `tax_amount`: with the
customer in the seller's state it is CGST and SGST, each half rounded half up to the paisa, otherwise IGST (M-7). A
paisa left over from halving is the rounding gap the checks word as rounding (the tax difference tolerance in refdata).

Flipkart (item M-8). A Sale row is an invoice and a Return row a credit note, each by the Buyer Invoice ID and Buyer
Invoice Date on the row. A Cancellation that carries value is a credit note, and a Return Cancellation is a sale
document (an invoice, positive), both by their own Buyer Invoice ID and date. The file states signed amounts, so a
credit note takes the absolute value. Flipkart's file has no e-commerce operator GSTIN, so `operator_gstin` is not
filled for it here (open for the return build).

Two notes carry a value and no goods (D-213), so their quantity is 0 and Table 12 changes in value only:

Flipkart cash back (#906). The Sales Report states a sale after the bank's offer is taken off; the offer is part of the
price (CGST Act s.2(31), s.15(1)), so the Cash Back sheet's row adds it back, and its negative row on a return takes it off
again. `kind` is the effect on value (a debit note adds, a credit note takes off); Flipkart prints the opposite names, kept
in `note_type` for Table 13. Its HSN, and the invoice it belongs to, come from the order's row in the Sales Report.

Meesho price cut (#907). A quantity-0 negative sales row is a credit note (s.34(1)) numbered in the seller's own CM series.
The report has no note number, so the document number is the sub order, " PC " and the month. The report has no
note date either: it is the date on the note's PDF when the TAX_INVOICE zip was added first, otherwise the last day of the
month Meesho reported the row in, which is what places a note (s.34(2)).

Meesho: the customer is not registered (a marketplace B2C row), so `buyer_gstin` is None. Flipkart: a row that names the
buyer's GSTIN ("Business GST Number") is a B2B document (#908), any other is B2C. The supply class follows the same rule as
own invoices.

Amazon (issue #626; Amazon items A1 to A8, team/program-lead/amazon-ca-questions-v1.md). A Shipment row is an invoice by
its Invoice Number and Invoice Date; a Refund row is a credit note by its own Credit Note No and Credit Note Date, linked
to the invoice it refunds. The file states a refund as negative amounts, so a credit note takes the absolute value.
Zero-value Cancel and FreeReplacement rows never get here (the reader leaves them out as zero-value, A1). The value is
"Tax Exclusive Gross" as it stands, which already holds shipping and gift wrap less promo discounts (A3, A4; never added
again, like Meesho's M-6). The tax is the file's own CGST, SGST, UTGST (written as SGST, the portal's State/UT tax), IGST
and cess of the item, shipping and gift wrap (the reader holds a row whose columns do not add up). TCS columns are what Amazon collected under s.52 and never change the tax on a document (A5). An
MTR file has no e-commerce operator GSTIN column (A7): the seller enters Amazon's once, and the return build applies it.
A B2B row carries the buyer's GSTIN ("Customer Bill To Gstid"). Values are rounded half up to the paisa; never binary floating point.
"""

import calendar
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from .documents import Doc, Line, _date, dec, fold, state_code
from .readers.amazon import tax_heads as amazon_tax_heads
from .readers.meesho import is_price_cut

PAISA = Decimal("0.01")
MONTHS = calendar.month_name[1:]


def paisa(value: Decimal) -> Decimal:
    return value.quantize(PAISA, rounding=ROUND_HALF_UP)


def _gstin(value) -> str:
    return str(value or "").strip().upper()


def price_cut_date(v: dict, printed: date | None = None) -> date | None:
    """The day that places a Meesho price cut in the month Meesho reported it in (s.34(2)): `printed`, the date on the note's
    PDF, when it is in that month, otherwise the month's last day. The month is the first one, from the order's own on, with
    the file's month number. Never the order date: the note can't come before its invoice."""
    ordered = _date(v.get("order_date"))
    try:
        month = int(str(v.get("month_number") or "").strip())
    except ValueError:
        return None
    if ordered is None or not 1 <= month <= len(MONTHS):
        return None
    following = date(ordered.year + (month < ordered.month), month, 1)
    while following.month == month:
        following += timedelta(days=1)
    last = following - timedelta(days=1)
    return printed if printed and (printed.year, printed.month) == (last.year, last.month) else last


def meesho_documents(rows, fy_of, states: dict[str, str], kind: str,
                     note_dates: dict[str, date] | None = None) -> tuple[list[Doc], list[tuple[str, list[int]]]]:
    """Documents from the included rows of a Meesho run (`kind` is "sales" or "returns"), in file order, and the
    problems found: (code, row numbers). `rows` are (number, id, values, line_key, fixed_hsn, fixed_state).
    `note_dates`: a price-cut note's printed date by sub order, where its PDF was read (doc_numbers.price_cut_dates)."""
    docs: dict[tuple, Doc] = {}
    problems: dict[str, list[int]] = {}
    doc_kind = "credit_note" if kind == "returns" else "invoice"
    for number, row_id, v, line_key, fixed_hsn, fixed_state in rows:
        cut = kind == "sales" and is_price_cut(v)
        day = price_cut_date(v, (note_dates or {}).get(str(v.get("sub_order_num") or "").strip())) if cut else _date(v.get("cancel_return_date")) if kind == "returns" else (
            _date(v.get("manifest_date")) or _date(v.get("order_date")))
        pos = fixed_state or state_code(v.get("ship_to_state"), states)
        gstin, sub_order = _gstin(v.get("gstin")), str(v.get("sub_order_num") or "").strip()
        if day is None or pos is None or not gstin or not sub_order:
            problems.setdefault("row_unusable", []).append(number)
            continue
        taxable, tax = dec(v.get("taxable_value")), dec(v.get("tax_amount"))
        if cut:
            if max(taxable, tax) > 0:
                problems.setdefault("sign_unexpected", []).append(number)
                continue
            taxable, tax = -taxable, -tax
        taxable, tax = paisa(taxable), paisa(tax)
        this_kind = "credit_note" if cut else doc_kind
        doc_number = f"{sub_order} PC {day:%Y-%m}" if cut else sub_order
        key = (gstin, this_kind, fold(doc_number), fy_of(day))
        inter_state = pos != gstin[:2]
        half = paisa(tax / 2)
        doc = docs.get(key)
        if doc is None:
            doc = docs[key] = Doc(
                gstin=gstin, kind=this_kind, number=doc_number, key=key[2], date=day, original_number=None,
                original_date=None, buyer_gstin=None, pos=pos, inter_state=inter_state,
                stated_total=None, operator_gstin=_gstin(v.get("eco_gstin")) or None,
                note_type="price_cut" if cut else None)
        elif doc.pos != pos:
            problems.setdefault("place_of_supply_disagrees", []).append(number)
        doc.lines.append(Line(
            row_id=row_id, row_number=number, line_key=line_key,
            hsn=str(fixed_hsn or v.get("hsn") or "").strip(), hsn_from="fixed" if fixed_hsn else "file",
            unit=None, quantity=dec(v.get("quantity"), None), rate=dec(v.get("gst_rate")), taxable_value=taxable,
            igst=tax if inter_state else Decimal(0), cgst=Decimal(0) if inter_state else half,
            sgst=Decimal(0) if inter_state else half, cess=Decimal(0)))
    return list(docs.values()), [(code, sorted(nums)) for code, nums in problems.items()]


def _flipkart_kind(event_type, subtype) -> str | None:
    if (event_type, subtype) == ("Sale", "Sale") or subtype == "Return Cancellation":
        return "invoice"
    if subtype in ("Return", "Cancellation"):
        return "credit_note"
    return None


def flipkart_documents(rows, fy_of, states: dict[str, str]) -> tuple[list[Doc], list[tuple[str, list[int]]]]:
    """Documents from the included rows of a Flipkart Sales Report run, in file order, and the problems found:
    (code, row numbers). `rows` are (number, id, values, line_key, fixed_hsn, fixed_state)."""
    docs: dict[tuple, Doc] = {}
    problems: dict[str, list[int]] = {}
    for number, row_id, v, line_key, fixed_hsn, fixed_state in rows:
        kind = _flipkart_kind(v.get("event_type"), v.get("event_subtype"))
        day, doc_number = _date(v.get("buyer_invoice_date")), str(v.get("buyer_invoice_id") or "").strip()
        pos = fixed_state or state_code(v.get("ship_to_state"), states)
        gstin = _gstin(v.get("seller_gstin"))
        if kind is None or day is None or not doc_number or pos is None or not gstin:
            problems.setdefault("row_unusable", []).append(number)
            continue
        taxable, igst = paisa(dec(v.get("taxable_value"))), paisa(dec(v.get("igst_tax")))
        cgst, sgst = paisa(dec(v.get("cgst_tax"))), paisa(dec(v.get("sgst_tax")))
        quantity = dec(v.get("quantity"), None)
        if kind == "credit_note":  # the file states a return or a cancellation as negative amounts
            taxable, igst, cgst, sgst = abs(taxable), abs(igst), abs(cgst), abs(sgst)
            quantity = abs(quantity) if quantity is not None else None
        elif min(taxable, igst, cgst, sgst) < 0:
            problems.setdefault("sign_unexpected", []).append(number)
            continue
        buyer = _gstin(v.get("buyer_gstin")) or None
        key = (gstin, kind, fold(doc_number), fy_of(day))
        doc = docs.get(key)
        if doc is None:
            doc = docs[key] = Doc(
                gstin=gstin, kind=kind, number=doc_number, key=key[2], date=day, original_number=None,
                original_date=None, buyer_gstin=buyer, pos=pos, inter_state=pos != gstin[:2], stated_total=None)
        elif doc.pos != pos or doc.buyer_gstin != buyer:
            problems.setdefault("place_of_supply_disagrees", []).append(number)
        rate = dec(v.get("igst_rate")) or (dec(v.get("cgst_rate")) + dec(v.get("sgst_rate")))
        doc.lines.append(Line(
            row_id=row_id, row_number=number, line_key=line_key,
            hsn=str(fixed_hsn or v.get("hsn") or "").strip(), hsn_from="fixed" if fixed_hsn else "file",
            unit=None, quantity=quantity, rate=rate, taxable_value=taxable, igst=igst, cgst=cgst, sgst=sgst,
            cess=Decimal(0)))
    return list(docs.values()), [(code, sorted(nums)) for code, nums in problems.items()]


# Flipkart's name for a cash back note -> (sign of its amounts, effect on the sale's value, note_type).
_CASHBACK = {"Credit Note": (1, "debit_note", "bank_offer_credit_note"),
             "Debit Note": (-1, "credit_note", "bank_offer_debit_note")}


def flipkart_cashback_documents(rows, fy_of, states: dict[str, str]) -> tuple[list[Doc], list[tuple[str, list[int]]]]:
    """Notes from the included rows of a Flipkart Cash Back Report run. `rows` as above, their values completed from the
    order's Sales Report row (`hsn`, `ship_to_state`, `sale_number`, `sale_date`; confirm._with_sales)."""
    docs: dict[tuple, Doc] = {}
    problems: dict[str, list[int]] = {}
    for number, row_id, v, line_key, fixed_hsn, fixed_state in rows:
        day, doc_number = _date(v.get("invoice_date")), str(v.get("note_no") or "").strip()
        pos = fixed_state or state_code(v.get("ship_to_state"), states)
        gstin, what = _gstin(v.get("seller_gstin")), _CASHBACK.get(v.get("document_type"))
        hsn = str(fixed_hsn or v.get("hsn") or "").strip()
        if not hsn:
            problems.setdefault("cashback_sale_missing", []).append(number)
            continue
        if what is None or day is None or not doc_number or pos is None or not gstin:
            problems.setdefault("row_unusable", []).append(number)
            continue
        sign, kind, note_type = what
        taxable, igst, cgst, sgst = (paisa(sign * dec(v.get(k))) for k in ("taxable_value", "igst_tax", "cgst_tax", "sgst_tax"))
        if min(taxable, igst, cgst, sgst) < 0:
            problems.setdefault("sign_unexpected", []).append(number)
            continue
        key = (gstin, kind, fold(doc_number), fy_of(day))
        doc = docs.get(key)
        if doc is None:
            doc = docs[key] = Doc(
                gstin=gstin, kind=kind, number=doc_number, key=key[2], date=day, original_number=v.get("sale_number"),
                original_date=_date(v.get("sale_date")), buyer_gstin=None, pos=pos, inter_state=pos != gstin[:2],
                stated_total=None, note_type=note_type)
        elif doc.pos != pos:
            problems.setdefault("place_of_supply_disagrees", []).append(number)
        rate = dec(v.get("igst_rate")) or (dec(v.get("cgst_rate")) + dec(v.get("sgst_rate")))
        doc.lines.append(Line(
            row_id=row_id, row_number=number, line_key=line_key, hsn=hsn, hsn_from="fixed" if fixed_hsn else "file",
            unit=None, quantity=Decimal(0), rate=rate, taxable_value=taxable, igst=igst, cgst=cgst, sgst=sgst,
            cess=Decimal(0)))
    return list(docs.values()), [(code, sorted(nums)) for code, nums in problems.items()]


_AMAZON_KINDS = {"Shipment": "invoice", "Refund": "credit_note"}


def amazon_documents(rows, fy_of, states: dict[str, str], tolerance: Decimal = Decimal()
                     ) -> tuple[list[Doc], list[tuple[str, list[int]]]]:
    """Documents from the included rows of an Amazon MTR B2C or B2B run, in file order, and the problems found:
    (code, row numbers). `rows` are (number, id, values, line_key, fixed_hsn, fixed_state); `tolerance` is the paisa gap
    the reader allowed between the tax columns and the total (the refdata paisa tolerance for tax differences)."""
    docs: dict[tuple, Doc] = {}
    problems: dict[str, list[int]] = {}
    for number, row_id, v, line_key, fixed_hsn, fixed_state in rows:
        kind = _AMAZON_KINDS.get(str(v.get("txn_type") or "").strip())
        note = kind == "credit_note"
        invoice_number, invoice_day = str(v.get("invoice_number") or "").strip(), _date(v.get("invoice_date"))
        doc_number = str(v.get("credit_note_no") or "").strip() if note else invoice_number
        day = _date(v.get("credit_note_date")) if note else invoice_day  # A2: never the invoice date for a refund
        pos = fixed_state or state_code(v.get("ship_to_state"), states)
        gstin = _gstin(v.get("seller_gstin"))
        heads = amazon_tax_heads(v, tolerance)
        if kind is None or day is None or not doc_number or pos is None or not gstin or heads is None:
            problems.setdefault("row_unusable", []).append(number)
            continue
        taxable = paisa(dec(v.get("taxable_value")))
        igst, cgst, sgst, cess = (paisa(h) for h in heads)
        amounts = (taxable, igst, cgst, sgst, cess)
        if note:  # the file states a refund as negative amounts
            if max(amounts) > 0:
                problems.setdefault("sign_unexpected", []).append(number)
                continue
            taxable, igst, cgst, sgst, cess = (abs(x) for x in amounts)
        elif min(amounts) < 0:
            problems.setdefault("sign_unexpected", []).append(number)
            continue
        quantity = dec(v.get("quantity"), None)
        quantity = abs(quantity) if quantity is not None else None
        buyer = _gstin(v.get("buyer_gstin")) or None
        key = (gstin, kind, fold(doc_number), fy_of(day))
        doc = docs.get(key)
        if doc is None:
            doc = docs[key] = Doc(
                gstin=gstin, kind=kind, number=doc_number, key=key[2], date=day,
                original_number=(invoice_number or None) if note else None,
                original_date=invoice_day if note else None, buyer_gstin=buyer, pos=pos,
                inter_state=pos != gstin[:2], stated_total=None)
        elif doc.pos != pos or doc.buyer_gstin != buyer:
            problems.setdefault("place_of_supply_disagrees", []).append(number)
        rate = dec(v.get("igst_rate")) or (dec(v.get("cgst_rate")) + dec(v.get("sgst_rate")) + dec(v.get("utgst_rate")))
        doc.lines.append(Line(
            row_id=row_id, row_number=number, line_key=line_key,
            hsn=str(fixed_hsn or v.get("hsn") or "").strip(), hsn_from="fixed" if fixed_hsn else "file",
            unit=None, quantity=quantity, rate=rate, taxable_value=taxable, igst=igst, cgst=cgst, sgst=sgst, cess=cess))
    return list(docs.values()), [(code, sorted(nums)) for code, nums in problems.items()]
