"""Amazon's Merchant Tax Report readers (R1-M4 S1; platform-reader-spec section 2): the monthly
`MTR_B2C-...csv` and `MTR_B2B-...csv` files, usually inside a zip, UTF-8 with a BOM.

Written from the spec's header list, then checked against the owner's real reports: both profiles are verified
(B2C #533, B2B #547; refdata `imports.profile.<id>.verified` true). The shipping, gift-wrap and promo columns are read for
the value checks of #626 (A3, A4) by their real header names. The TCS columns are not read: TCS never changes a return's
tax (A5).

What a row means is the build's job (R1-M7). This reader reads each row as written (signed amounts, a
rate written as a fraction stored as a percent), keeps the file's own invoice and credit note numbers,
and holds what it can't place: an unknown transaction type, a missing HSN, quantity or ship-to state, a
refund with no credit note number, a row that charges both IGST and CGST or SGST. A row with no value at
all (a cancel, a free replacement) is shown as zero-value and left out of the return, never dropped.
"""

from decimal import Decimal

from app.modules.business.interface import gstin_state

from ..models import StagedRowStatus
from ..parsing import FieldKind, FieldSpec, MappingProfile
from .base import HeaderReader

PERCENT = Decimal(100)
DATETIME = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d")

# The transaction types the spec saw (Amazon documents more; the reader holds any other).
KNOWN_TYPES = ("Shipment", "Cancel", "Refund", "FreeReplacement")
CORE = ("Seller Gstin", "Transaction Type", "Shipment Item Id", "Hsn/sac", "Tax Exclusive Gross", "Invoice Amount")
B2B_ONLY = ("Customer Bill To Gstid",)


def _text(name, *headers, **kw):
    return FieldSpec(name, headers, **kw)


def _money(name, *headers):
    return FieldSpec(name, headers, FieldKind.decimal, required=False)


def _rate(name, *headers):
    return FieldSpec(name, headers, FieldKind.decimal, required=False, scale=PERCENT)  # 0.18 -> 18.00


def _stamp(name, *headers):
    return FieldSpec(name, headers, FieldKind.datetime, required=False, formats=DATETIME)


COMMON = (
    _text("seller_gstin", "Seller Gstin"),
    _text("invoice_number", "Invoice Number", required=False),
    _stamp("invoice_date", "Invoice Date"),
    _text("txn_type", "Transaction Type"),
    _text("order_id", "Order Id", required=False),
    _text("shipment_id", "Shipment Id", required=False),
    _text("shipment_item_id", "Shipment Item Id"),
    _stamp("shipment_date", "Shipment Date"),
    _stamp("order_date", "Order Date"),
    FieldSpec("quantity", ("Quantity",), FieldKind.decimal, required=False),
    _text("hsn", "Hsn/sac", required=False),
    _text("ship_to_state", "Ship To State", required=False),
    _text("ship_from_state", "Ship From State", required=False),
    _money("invoice_amount", "Invoice Amount"),
    _money("taxable_value", "Tax Exclusive Gross"),
    _money("total_tax", "Total Tax Amount"),
    _rate("cgst_rate", "Cgst Rate"),
    _rate("sgst_rate", "Sgst Rate"),
    _rate("utgst_rate", "Utgst Rate"),
    _rate("igst_rate", "Igst Rate"),
    _rate("cess_rate", "Compensatory Cess Rate"),
    _money("cgst_tax", "Cgst Tax"),
    _money("sgst_tax", "Sgst Tax"),
    _money("utgst_tax", "Utgst Tax"),
    _money("igst_tax", "Igst Tax"),
    _money("cess_tax", "Compensatory Cess Tax", "Compensatory Cess Tax Amount"),  # the spelling drifted once
    _money("shipping_amount", "Shipping Amount"),
    _money("gift_wrap_amount", "Gift Wrap Amount"),
    _money("item_promo_discount", "Item Promo Discount"),
    # Read for the value checks of #626 (A3, A4): the "... Basis" columns are the charge without tax, and shipping and
    # gift wrap carry their own tax columns. Headers as in the owner's real B2C and B2B files (2026-12-08).
    _money("principal_basis", "Principal Amount Basis"),
    _money("shipping_basis", "Shipping Amount Basis"),
    _money("shipping_cgst", "Shipping Cgst Tax"),
    _money("shipping_sgst", "Shipping Sgst Tax"),
    _money("shipping_utgst", "Shipping Utgst Tax"),
    _money("shipping_igst", "Shipping Igst Tax"),
    _money("shipping_cess", "Shipping Cess Tax Amount", "Shipping Cess Tax"),  # B2C and B2B spell it differently
    _money("gift_wrap_basis", "Gift Wrap Amount Basis"),
    _money("gift_wrap_cgst", "Gift Wrap Cgst Tax"),
    _money("gift_wrap_sgst", "Gift Wrap Sgst Tax"),
    _money("gift_wrap_utgst", "Gift Wrap Utgst Tax"),
    _money("gift_wrap_igst", "Gift Wrap Igst Tax"),
    _money("gift_wrap_cess", "Gift Wrap Compensatory Cess Tax"),
    _money("item_promo_basis", "Item Promo Discount Basis"),
    _money("item_promo_tax", "Item Promo Tax"),
    _money("shipping_promo_basis", "Shipping Promo Discount Basis"),
    _money("shipping_promo_tax", "Shipping Promo Tax"),
    _money("gift_wrap_promo_basis", "Gift Wrap Promo Discount Basis"),
    _money("gift_wrap_promo_tax", "Gift Wrap Promo Tax"),
    _text("fulfillment_channel", "Fulfillment Channel", required=False),
    _text("payment_method", "Payment Method Code", required=False),
    _text("credit_note_no", "Credit Note No", required=False, key_blank_ok=True),
    _stamp("credit_note_date", "Credit Note Date"),
)
B2B_FIELDS = (
    _text("buyer_gstin", "Customer Bill To Gstid", required=False),
    _text("ship_to_gstin", "Customer Ship To Gstid", required=False),
    _text("irn", "Irn Number", required=False),
    _text("irn_status", "Irn Filing Status", required=False),
    _stamp("irn_date", "Irn Date"),
    _text("irn_error", "Irn Error Code", required=False),
)
# One sale item is one row; a refund of it has the same Shipment Item Id with a credit note number.
DEDUP = ("seller_gstin", "shipment_item_id", "txn_type", "credit_note_no")


def _zero(*values) -> bool:
    return all(v is None or v == 0 for v in values)


TOLERANCE_KEY = "filing.tax_diff_tolerance"  # a paisa per row (A3); read through refdata_keys, none without a context
PAISA = Decimal("0.01")
CHARGES = ("shipping", "gift_wrap")
PROMOS = ("item_promo", "shipping_promo", "gift_wrap_promo")


def _d(n: dict, key: str) -> Decimal:
    v = n.get(key)
    return Decimal() if v in (None, "") else Decimal(str(v))


def tax_heads(n: dict, tolerance: Decimal = Decimal()) -> tuple[Decimal, Decimal, Decimal, Decimal] | None:
    """(IGST, CGST, SGST incl. UTGST, cess) of a Shipment or Refund row, signed as the file writes them, or None where
    they do not add up to the row's Total Tax Amount (A3). Shipping and gift wrap are part of the item's value (s.15(2)(c),
    s.8), so their tax columns are added to the item's. A promo discount on the invoice lowers the tax (s.15(3)(a), A4):
    the file gives promo tax as one figure, so it is taken off IGST, or off CGST and SGST in halves, only when the row
    charges just one of those, and only when that is what makes the total agree. Anything else is None, never guessed."""
    igst = _d(n, "igst_tax") + sum(_d(n, f"{c}_igst") for c in CHARGES)
    cgst = _d(n, "cgst_tax") + sum(_d(n, f"{c}_cgst") for c in CHARGES)
    sgst = _d(n, "sgst_tax") + _d(n, "utgst_tax") + sum(_d(n, f"{c}_sgst") + _d(n, f"{c}_utgst") for c in CHARGES)
    cess = _d(n, "cess_tax") + sum(_d(n, f"{c}_cess") for c in CHARGES)
    if n.get("total_tax") in (None, ""):
        return igst, cgst, sgst, cess
    total = _d(n, "total_tax")
    if abs(igst + cgst + sgst + cess - total) <= tolerance:
        return igst, cgst, sgst, cess
    promo = sum(abs(_d(n, f"{p}_tax")) for p in PROMOS)
    if not promo or cess:
        return None
    promo = promo.copy_sign(total)  # a refund states everything negative
    if not cgst and not sgst:
        igst -= promo
    elif not igst:
        half = (promo / 2).quantize(PAISA)
        cgst, sgst = cgst - half, sgst - (promo - half)
    else:
        return None
    return (igst, cgst, sgst, cess) if abs(igst + cgst + sgst + cess - total) <= tolerance else None


def _value_agrees(n: dict, tolerance: Decimal) -> bool:
    """Tax Exclusive Gross is the row's whole taxable value (A3): the item, shipping and gift wrap without tax, less the
    promo discounts. Checked against the Basis columns where the file has them; a gap over a paisa means our reading of
    the columns is wrong for this row, so it is held rather than reported."""
    if n.get("principal_basis") in (None, ""):
        return True  # an older layout without the Basis columns: nothing to check against
    gross = _d(n, "taxable_value")
    promos = sum((abs(_d(n, f"{p}_basis")) for p in PROMOS), Decimal()).copy_sign(gross)
    expected = _d(n, "principal_basis") + sum(_d(n, f"{c}_basis") for c in CHARGES) - promos
    return abs(gross - expected) <= tolerance


def _charge_rate_differs(n: dict, tolerance: Decimal) -> bool:
    """Shipping or gift wrap taxed at a rate other than the item's (A3 point 5). Reporting it needs a line per rate,
    which this mapper does not make yet, so the row is held for the seller and their CA."""
    item_rate = sum(_d(n, k) for k in ("igst_rate", "cgst_rate", "sgst_rate", "utgst_rate"))
    for c in CHARGES:
        basis = _d(n, f"{c}_basis")
        if not basis:
            continue
        tax = sum(_d(n, f"{c}_{h}") for h in ("igst", "cgst", "sgst", "utgst"))
        if abs(tax - basis * item_rate / PERCENT) > tolerance:
            return True
    return False


def _bill_ship_differ(n: dict, state_codes: dict[str, str] | None) -> bool:
    """A B2B row whose Bill To state (the first two characters of the Bill To GSTIN) is not the Ship To state, so the
    place of supply is Ship To's only if the goods went to the buyer itself and Bill To's if to a third party the buyer
    named (IGST Act s.10(1)(a), (b); CA expert v2, CA-4). The report does not say which, so the row is held. A Ship To
    state that is not in the state list counts as different. Not decided without a Bill To GSTIN with a state in the
    list (B2C files have none): the row is then read as before."""
    bill = gstin_state(str(n.get("buyer_gstin") or "").strip())
    if state_codes is None or bill not in state_codes.values():
        return False
    ship = state_codes.get(" ".join(str(n.get("ship_to_state") or "").split()).casefold())
    return ship != bill


class AmazonReader(HeaderReader):
    section = "amazon"
    maps_documents = True  # confirm turns its rows into documents (marketplace_documents.amazon_documents) once the
    # profile's refdata `treatment_confirmed` is true (issue #626); until then confirm refuses with `treatment_unconfirmed`
    # The paisa tolerance of the value checks (#626 A3); asking for a context also gives classify the state list (#345)
    refdata_keys: tuple = (TOLERANCE_KEY,)
    coverage_field = "shipment_date"  # the month this file covers, for the coverage view only

    def __init__(self, kind: str):
        self.kind = kind  # "b2c" or "b2b"
        self.id = f"amazon_mtr_{kind}_v1"
        self.report_type = f"mtr_{kind}"
        super().__init__(
            entry=rf"MTR_{kind.upper()}-.+\.csv",
            markers=CORE + (B2B_ONLY if kind == "b2b" else ()),
            excluded=B2B_ONLY if kind == "b2c" else (),
            gstin_header="Seller Gstin",
        )

    def profile(self) -> MappingProfile:
        return MappingProfile(
            marketplace="amazon",
            report_type=self.report_type,
            version="1",
            fields=COMMON + (B2B_FIELDS if self.kind == "b2b" else ()),
            dedup_key=DEDUP,
            # Checked on 28-Nov-2026 against the owner's real reports with scripts/check_reader.py: B2C July-September
            # 2026 (33 of 33 headers, every row read; #533) and B2B September 2026 (39 of 39 headers, every row read; #547).
            verified=True,
            notes="Merchant Tax Report; headers from platform-reader-spec section 2, checked against real reports.",
        )

    def classify(self, row, context=None):
        n = row.normalized or {}
        kind = n.get("txn_type")
        if kind not in KNOWN_TYPES:
            return StagedRowStatus.held, "unknown_txn_type"
        amounts = (n.get("invoice_amount"), n.get("taxable_value"), n.get("total_tax"))
        if kind in ("Cancel", "FreeReplacement") and _zero(*amounts):
            return StagedRowStatus.skipped_zero, None  # A1: no value, no supply to report (s.37(1)); not in Table 13
        if kind in ("Cancel", "FreeReplacement"):
            return StagedRowStatus.held, "sanity"  # A1: a cancel or free replacement that carries value is never placed
        if not n.get("hsn"):
            return StagedRowStatus.held, "blank_hsn"
        if n.get("quantity") is None:
            return StagedRowStatus.held, "blank_qty"
        if not n.get("ship_to_state"):
            return StagedRowStatus.held, "unknown_state"
        if _bill_ship_differ(n, (context or {}).get("state_codes")):
            return StagedRowStatus.held, "bill_ship_diff"  # IGST Act s.10(1): never guess which state applies
        rates = [n.get(k) for k in ("cgst_rate", "sgst_rate", "utgst_rate", "igst_rate", "cess_rate")]
        if any(r is not None and (r > PERCENT or r < 0) for r in rates):
            return StagedRowStatus.held, "sanity"  # a rate over 100% or below 0: the scaling guess was wrong
        igst = not _zero(n.get("igst_rate"), n.get("igst_tax"))
        local = not _zero(n.get("cgst_rate"), n.get("sgst_rate"), n.get("utgst_rate"), n.get("cgst_tax"),
                          n.get("sgst_tax"), n.get("utgst_tax"))
        if igst and local:
            return StagedRowStatus.held, "sanity"  # inter-state and intra-state tax on one row
        if kind == "Refund" and not n.get("credit_note_no"):
            return StagedRowStatus.held, "sanity"  # a refund is a credit note: it must carry its number
        if kind == "Refund" and not n.get("credit_note_date"):
            return StagedRowStatus.held, "sanity"  # A2: its own date places it; never the invoice date instead
        tolerance = Decimal(str((context or {}).get(TOLERANCE_KEY) or Decimal()))
        if not _value_agrees(n, tolerance) or tax_heads(n, tolerance) is None or _charge_rate_differs(n, tolerance):
            return StagedRowStatus.held, "sanity"  # A3: the columns do not add up the way we read them
        return None
