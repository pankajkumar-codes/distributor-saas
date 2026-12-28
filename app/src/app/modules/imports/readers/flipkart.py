"""Flipkart's monthly workbook readers (R1-M4 S2; platform-reader-spec section 3): `Sales Report - <range>.xlsx`
with a `Sales Report` sheet and a `Cash Back Report` sheet (a `Help` sheet is not read), alone or in a zip.

Written from the spec's header list, then checked against the owner's real reports (#539): the real file
names the SGST pair "SGST Rate (or UTGST as applicable)" / "SGST Amount (Or UTGST as applicable)" and writes
invoice dates with a fraction of a second, both now read. Both profiles are verified (refdata
`imports.profile.<id>.verified` true); a run is still not confirmed until the period field is set (CA item 1). Personal columns (names, addresses,
pincodes) are never mapped, so never stored. Flipkart writes numbers as text and rates as percent
numbers (18.0), so rates are kept as written; the whole sheet is read whatever size it declares.

What a row means is the build's job (R1-M7). Sales rows are read as written (signed amounts) and held
when something can't be placed: an unknown event type, a missing HSN, quantity or delivery state, a rate
outside 0 to 100, a row that charges both IGST and CGST or SGST, a cancellation carrying value (a Return
Cancellation is read as a signed row that nets against its Return, while refdata says net_against_return). A
cancellation with no value is shown as zero-value and left out of the return.

Cash Back rows (#906, D-213): the Sales Report states a sale after the bank's offer is taken off, and this sheet puts that
share back (a credit note, positive) or takes it off again on a return (a debit note, negative). While refdata
`imports.cashback_treatment` is `count_with_sale` a row that reads cleanly is used; before that every row was held as
`cashback_adjustment` and left out.
"""

from decimal import Decimal

from app.modules.business.interface import check_gstin

from ..models import StagedRowStatus
from ..parsing import FieldKind, FieldSpec, MappingProfile
from .base import HeaderReader, bill_ship_differ, known_state

PERCENT = Decimal(100)
# The real report writes Buyer Invoice Date and Invoice Date with a fraction of a second ("...10:00:00.0", #539).
DATETIME = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S")

SALE_EVENTS = ("Sale", "Return")
SALE_SUBTYPES = ("Sale", "Cancellation", "Return", "Return Cancellation")
CANCELLATIONS = ("Cancellation", "Return Cancellation")
RETURN_CANCELLATION_KEY = "imports.flipkart_return_cancellation"  # net_against_return or hold (D-124)

CASHBACK_KEY = "imports.cashback_treatment"  # count_with_sale since D-213

SALES_SHEET = "Sales Report"
CASHBACK_SHEET = "Cash Back Report"
TAXABLE = "Taxable Value (Final Invoice Amount -Taxes)"


def _text(name, *headers, **kw):
    return FieldSpec(name, headers, **kw)


def _money(name, *headers):
    return FieldSpec(name, headers, FieldKind.decimal, required=False)


def _stamp(name, *headers):
    return FieldSpec(name, headers, FieldKind.datetime, required=False, formats=DATETIME)


TAX = (
    _money("igst_rate", "IGST Rate"),
    _money("igst_tax", "IGST Amount"),
    _money("cgst_rate", "CGST Rate"),
    _money("cgst_tax", "CGST Amount"),
    # The real report's names first (#539); the spec's description of them is kept as an alias.
    _money("sgst_rate", "SGST Rate (or UTGST as applicable)", "SGST (or UTGST) Rate"),
    _money("sgst_tax", "SGST Amount (Or UTGST as applicable)", "SGST (or UTGST) Amount"),
)

SALES_FIELDS = (
    _text("seller_gstin", "Seller GSTIN"),
    _text("order_id", "Order ID", required=False),
    _text("order_item_id", "Order Item ID"),
    _text("sku", "SKU", required=False),
    _text("hsn", "HSN Code", required=False),
    _text("event_type", "Event Type"),
    _text("event_subtype", "Event Sub Type"),
    _stamp("order_date", "Order Date"),
    _stamp("order_approval_date", "Order Approval Date"),
    FieldSpec("quantity", ("Item Quantity",), FieldKind.decimal, required=False),
    _text("ship_from_state", "Order Shipped From (State)", required=False),
    _text("ship_to_state", "Customer's Delivery State", required=False),
    _money("shipping_charges", "Shipping Charges"),
    _money("taxable_value", TAXABLE),
    _money("invoice_amount", "Buyer Invoice Amount"),
    _text("buyer_invoice_id", "Buyer Invoice ID", required=False),
    _stamp("buyer_invoice_date", "Buyer Invoice Date"),
    _money("tcs_total", "Total TCS Deducted"),
    # A sale to a registered buyer names its GSTIN; a consumer sale says "NA" (#908). A row with a GSTIN is B2B.
    _text("buyer_gstin", "Business GST Number", required=False, blank_tokens=("NA",), added_later=True),
    FieldSpec("cess_tax", ("Luxury Cess Amount",), FieldKind.decimal, required=False, added_later=True),
    *TAX,
)
# One sale item is one row per event: the same item may be sold, cancelled, returned.
SALES_DEDUP = ("seller_gstin", "order_item_id", "event_type", "event_subtype")

CASHBACK_FIELDS = (
    _text("seller_gstin", "Seller GSTIN"),
    _text("document_type", "Document Type"),
    _text("document_subtype", "Document Sub Type", required=False),
    _text("note_no", "Credit Note ID/ Debit Note ID"),
    _text("order_item_id", "Order Item ID", required=False, key_blank_ok=True),
    _money("invoice_amount", "Invoice Amount"),
    _stamp("invoice_date", "Invoice Date"),
    _money("taxable_value", "Taxable Value"),
    _text("ship_to_state", "Customer's Delivery State", required=False),
    _text("buyer_gstin", "Business GST Number", required=False, blank_tokens=("NA",)),
    _money("cess_tax", "Luxury Cess Amount"),
    *TAX,
)
CASHBACK_DEDUP = ("seller_gstin", "note_no", "order_item_id")


def _zero(*values) -> bool:
    return all(v is None or v == 0 for v in values)


def _rate_out_of_range(n) -> bool:
    return any(n.get(k) is not None and (n[k] < 0 or n[k] > PERCENT) for k in ("igst_rate", "cgst_rate", "sgst_rate"))


def _both_taxes(n) -> bool:
    """IGST and CGST or SGST on one row: no supply carries both."""
    igst = not _zero(n.get("igst_rate"), n.get("igst_tax"))
    return igst and not _zero(n.get("cgst_rate"), n.get("sgst_rate"), n.get("cgst_tax"), n.get("sgst_tax"))


class FlipkartSalesReader(HeaderReader):
    id = "flipkart_sales_v1"
    section = "flipkart"
    maps_documents = True  # confirm turns its rows into documents (marketplace_documents.flipkart_documents)
    report_type = "orders"
    coverage_field = "order_approval_date"  # for the coverage view only; not the return period (CA item 1)
    refdata_keys = (RETURN_CANCELLATION_KEY,)  # the upload pipeline reads it (and the state list) for `classify`

    def __init__(self):
        super().__init__(
            entry=r"Sales Report.*\.xlsx",
            markers=("Seller GSTIN", "Order Item ID", "Event Type", "Event Sub Type", "HSN Code", TAXABLE),
            gstin_header="Seller GSTIN",
            sheet=SALES_SHEET,
        )

    def profile(self) -> MappingProfile:
        return MappingProfile(
            marketplace="flipkart",
            report_type="orders",
            version="1",
            fields=SALES_FIELDS,
            dedup_key=SALES_DEDUP,
            verified=True,  # the owner's real Jul-Sep 2026 reports: every header found, every row read (#539)
            notes="Flipkart Sales Report sheet; headers from platform-reader-spec section 3, checked against real reports.",
        )

    def classify(self, row, context=None):
        n = row.normalized or {}
        if n.get("event_type") not in SALE_EVENTS or n.get("event_subtype") not in SALE_SUBTYPES:
            return StagedRowStatus.held, "unknown_txn_type"
        amounts = (n.get("invoice_amount"), n.get("taxable_value"), n.get("igst_tax"), n.get("cgst_tax"), n.get("sgst_tax"))
        if n["event_subtype"] in CANCELLATIONS:
            if _zero(*amounts):
                return StagedRowStatus.skipped_zero, None
            # A Return Cancellation undoes an earlier Return, so it undoes that return's credit note (CA go-live queue,
            # D-124). Read as the signed row the file states, it adds back what its Return row took off, and the two
            # net in the return; the other checks below still apply. A Return row with sub type
            # Cancellation and negative amounts is an order cancelled after it was invoiced: its own credit note, used as
            # one (D-127 M-8, #917). Anything else is held, as is a Return Cancellation when refdata says hold or when no
            # context was given.
            nets = n["event_subtype"] == "Return Cancellation" and (context or {}).get(RETURN_CANCELLATION_KEY) == "net_against_return"
            credit_note = (n["event_type"], n["event_subtype"]) == ("Return", "Cancellation") and all(
                a is None or a <= 0 for a in amounts)
            if not (nets or credit_note):
                return StagedRowStatus.held, "sanity"  # a cancellation carrying value is not something we place
        if not n.get("hsn"):
            return StagedRowStatus.held, "blank_hsn"
        if n.get("quantity") is None:
            return StagedRowStatus.held, "blank_qty"
        if not known_state(n, context):
            return StagedRowStatus.held, "unknown_state"
        buyer = str(n.get("buyer_gstin") or "").strip()
        if buyer and not check_gstin(buyer, own=False).ok:
            return StagedRowStatus.held, "sanity"  # #908: never filed as a consumer sale on a GSTIN we can't read
        if bill_ship_differ(n, (context or {}).get("state_codes")):
            return StagedRowStatus.held, "bill_ship_diff"  # the same rule as Amazon B2B (docs/MARKETPLACE_POS.md)
        if not _zero(n.get("cess_tax")):
            return StagedRowStatus.held, "sanity"  # #908: no real report shows a cess, so its meaning is not assumed
        if _rate_out_of_range(n):
            return StagedRowStatus.held, "sanity"
        if _both_taxes(n):
            return StagedRowStatus.held, "sanity"
        return None


class FlipkartCashbackReader(HeaderReader):
    id = "flipkart_cashback_v1"
    section = "flipkart"
    report_type = "cashback"
    coverage_field = "invoice_date"
    maps_documents = True  # confirm turns its rows into notes (marketplace_documents.flipkart_cashback_documents)
    needs_sale = True  # the sheet has no HSN: confirm takes it from the order's row in the Sales Report
    refdata_keys = (CASHBACK_KEY,)

    def __init__(self):
        super().__init__(
            entry=r"Sales Report.*\.xlsx",
            markers=("Seller GSTIN", "Document Type", "Credit Note ID/ Debit Note ID"),
            gstin_header="Seller GSTIN",
            sheet=CASHBACK_SHEET,
        )

    def profile(self) -> MappingProfile:
        return MappingProfile(
            marketplace="flipkart",
            report_type="cashback",
            version="1",
            fields=CASHBACK_FIELDS,
            dedup_key=CASHBACK_DEDUP,
            verified=True,  # the owner's real Jul-Sep 2026 reports: every header found, every row read (#539)
            notes="Flipkart Cash Back Report sheet; headers from platform-reader-spec section 3, checked against real reports.",
        )

    def classify(self, row, context=None):
        if (context or {}).get(CASHBACK_KEY) != "count_with_sale":
            return StagedRowStatus.held, "cashback_adjustment"
        n = row.normalized or {}
        amounts = [n.get(k) for k in ("invoice_amount", "taxable_value", "igst_tax", "cgst_tax", "sgst_tax")]
        if _zero(*amounts):
            return StagedRowStatus.skipped_zero, None
        sign = {"Credit Note": 1, "Debit Note": -1}.get(n.get("document_type"))
        if sign is None:
            return StagedRowStatus.held, "unknown_txn_type"
        if any(a is not None and a * sign < 0 for a in amounts) or n.get("invoice_date") is None:
            return StagedRowStatus.held, "sanity"
        if not known_state(n, context):
            return StagedRowStatus.held, "unknown_state"
        # A registered buyer's cash back or a cess has never been seen in a real report, so neither is placed for the seller.
        if n.get("buyer_gstin") or not _zero(n.get("cess_tax")) or _rate_out_of_range(n) or _both_taxes(n):
            return StagedRowStatus.held, "sanity"
        return None
