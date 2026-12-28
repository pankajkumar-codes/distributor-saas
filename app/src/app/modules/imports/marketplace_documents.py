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

from decimal import ROUND_HALF_UP, Decimal

from .documents import Doc, Line, _date, dec, fold, state_code
from .readers.amazon import tax_heads as amazon_tax_heads

PAISA = Decimal("0.01")


def paisa(value: Decimal) -> Decimal:
    return value.quantize(PAISA, rounding=ROUND_HALF_UP)


def _gstin(value) -> str:
    return str(value or "").strip().upper()


def meesho_documents(rows, fy_of, states: dict[str, str], kind: str) -> tuple[list[Doc], list[tuple[str, list[int]]]]:
    """Documents from the included rows of a Meesho run (`kind` is "sales" or "returns"), in file order, and the
    problems found: (code, row numbers). `rows` are (number, id, values, line_key, fixed_hsn, fixed_state)."""
    docs: dict[tuple, Doc] = {}
    problems: dict[str, list[int]] = {}
    doc_kind = "credit_note" if kind == "returns" else "invoice"
    for number, row_id, v, line_key, fixed_hsn, fixed_state in rows:
        day = _date(v.get("cancel_return_date")) if kind == "returns" else (
            _date(v.get("manifest_date")) or _date(v.get("order_date")))
        pos = fixed_state or state_code(v.get("ship_to_state"), states)
        gstin, sub_order = _gstin(v.get("gstin")), str(v.get("sub_order_num") or "").strip()
        if day is None or pos is None or not gstin or not sub_order:
            problems.setdefault("row_unusable", []).append(number)
            continue
        key = (gstin, doc_kind, fold(sub_order), fy_of(day))
        taxable, tax = paisa(dec(v.get("taxable_value"))), paisa(dec(v.get("tax_amount")))
        inter_state = pos != gstin[:2]
        half = paisa(tax / 2)
        doc = docs.get(key)
        if doc is None:
            doc = docs[key] = Doc(
                gstin=gstin, kind=doc_kind, number=sub_order, key=key[2], date=day, original_number=None,
                original_date=None, buyer_gstin=None, pos=pos, inter_state=inter_state,
                stated_total=None, operator_gstin=_gstin(v.get("eco_gstin")) or None)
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
