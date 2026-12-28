"""The invoice computation (LLD-4 §3, L4-1): place of supply, line amounts, the invoice
discount and charges apportioned to lines, tax per line and component, totals,
classification, and the block and warn checks of §3.4.

Contract for S4-b (agreed with the Lead): pos_override is validated as a state code by
the draft route before it gets here; the locked-return check, credit-note limits,
s.34(2), numbering, the PoS-override audit row and the marketplace info line belong to
finalize and the draft routes, not to this function.

Pure: it reads only its input. load_inputs (inputs.py) does the database reads, so the
golden tests drive this function directly. Every amount is Decimal and is rounded once,
where LLD-4 says, with the rounding mode from refdata.
"""

from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal

from platform_common.errors import Invalid
from platform_common.money import AMOUNT_LIMIT, PAISE, round_to_paise

from .model import ComputeInput, Computation, Issue, LineIn, LineOut, Tax
from .words import inr

ZERO = Decimal()
RUPEE = Decimal(1)
HALVES = 2  # CGST and SGST/UTGST each take half the rate (LLD-4 §3.2 step 5, tax-computation §3)

TOO_LARGE = "This amount is too large. Check the quantity and price."  # #481: past what a money column holds
_EXEMPT_FIX = "Exempt items need a bill of supply; not supported yet."  # BH-2
_NOT_TAXABLE_FIX = {
    "exempt": _EXEMPT_FIX,
    "nil_rated": "Nil-rated items need a bill of supply; not supported yet.",
    "non_gst": "Non-GST items aren't supported on invoices yet.",
}


class _Checks:
    def __init__(self):
        self.blocks: list[Issue] = []
        self.warnings: list[Issue] = []

    def block(self, code, fix, field=None, line_no=None):
        self.blocks.append(Issue(code, fix, field, line_no))

    def warn(self, code, fix, field=None, line_no=None):
        self.warnings.append(Issue(code, fix, field, line_no))


def to_rupee(total: Decimal, mode: str) -> Decimal:
    """The total to the nearest rupee (D-174): 100.49 is 100, 100.50 is 101. A total that would round to nothing keeps
    its paise: a document for zero rupees would say that nothing is owed."""
    return total.quantize(RUPEE, rounding=mode).quantize(PAISE) or total


def compute(inp: ComputeInput) -> Computation:
    mode = inp.rules.rounding_mode

    def r(x: Decimal) -> Decimal:
        return round_to_paise(x, rounding=mode)

    checks = _Checks()
    computed_pos, pos = _place_of_supply(inp, checks)
    inter = None if pos is None else pos != inp.seller.state_code
    utgst = inter is False and pos in inp.rules.utgst_state_codes

    # Line base, gross and line discount: one rounding for the base (R1, RM44-1).
    bases = [_base(i, line, r) for i, line in enumerate(inp.lines)]
    discount_shares = _apportion(inp.invoice_discount, [b for _, b in bases], "invoice_discount")
    after = [b - s for (_, b), s in zip(bases, discount_shares, strict=True)]
    if any(a < ZERO for a in after):  # unreachable by the largest-remainder method; kept as a guard
        raise Invalid(
            "discount_makes_line_negative",
            "The invoice discount would take a line below zero.",
            field="invoice_discount",
        )
    charges_total = _charges_total(inp)
    if charges_total >= AMOUNT_LIMIT:
        raise Invalid("amount_too_large", TOO_LARGE, field="charges")
    # AC4-24: never divides by zero. With no lines yet, a typed charge or discount is kept
    # and the no_lines block stops finalize, so the draft can still be saved (Staff, #80).
    if charges_total > ZERO and inp.lines and sum(after, ZERO) == ZERO:
        raise Invalid("charge_without_value", "A charge needs lines with value after the discount.", field="charges")
    charge_shares = _apportion(charges_total, after, "charges")

    lines = []
    for i, line in enumerate(inp.lines):
        gross, base = bases[i]
        taxable = after[i] + charge_shares[i]
        rate = _line_checks(i, line, inp, checks)
        taxes = () if rate is None or inter is None else _taxes(taxable, rate, inter, utgst, r)
        lines.append(
            LineOut(
                line_no=line.line_no,
                product=line.product,
                quantity=line.quantity,
                unit_price=line.unit_price,
                gross=gross,
                line_discount=gross - base,
                base=base,
                discount_share=discount_shares[i],
                charge_share=charge_shares[i],
                taxable=taxable,
                rate=rate,
                taxes=taxes,
                total=taxable + sum((t.amount for t in taxes), ZERO),
            )
        )

    _stock_warnings(inp, checks)

    def total_of(*components):
        return sum((t.amount for ln in lines for t in ln.taxes if t.component in components), ZERO)

    taxable_total = sum((ln.taxable for ln in lines), ZERO)
    cgst, sgst, igst = total_of("CGST"), total_of("SGST", "UTGST"), total_of("IGST")
    total = taxable_total + cgst + sgst + igst
    doc_total = to_rupee(total, mode) if inp.rules.round_off_line else total
    round_off = doc_total - total
    if doc_total >= AMOUNT_LIMIT:
        raise Invalid("amount_too_large", TOO_LARGE, field="lines")

    supply_class = _classify(inp, inter, doc_total)
    _document_checks(inp, checks, max(total, doc_total), supply_class)
    if not inp.lines:
        checks.block("no_lines", "Add at least one line.", field="lines")

    return Computation(
        computed_pos=computed_pos,
        pos_state_code=pos,
        is_inter_state=inter,
        utgst=utgst,
        supply_class=supply_class,
        lines=tuple(lines),
        gross_total=sum((ln.gross for ln in lines), ZERO),
        line_discount_total=sum((ln.line_discount for ln in lines), ZERO),
        invoice_discount=inp.invoice_discount,
        charges_total=charges_total,
        taxable_total=taxable_total,
        cgst_total=cgst,
        sgst_total=sgst,
        igst_total=igst,
        round_off=round_off,
        rounds_total=inp.rules.round_off_line,
        doc_total=doc_total,
        amount_in_words=inr(doc_total),
        rounding_mode=mode,
        blocks=tuple(checks.blocks),
        warnings=tuple(checks.warnings),
    )


# -- Place of supply (§3.1, tax-computation §2) ------------------------------------------
def _place_of_supply(inp: ComputeInput, checks: _Checks) -> tuple[str | None, str | None]:
    b = inp.buyer
    if b.gstin:
        if b.ship_to_third_party:  # case B: the buyer's principal place of business
            computed = b.gstin_state_code
        elif b.customer_collects:  # case D, registered (LLD-4 §15, EM decision)
            computed = b.gstin_state_code
            checks.warn(
                "pos_customer_collects",
                "Place of supply for goods the buyer collects is set to the buyer's GSTIN state. If the goods went"
                " somewhere else, untick \"The customer collects the goods\" and enter the ship-to state.",
                field="customer_collects",
            )
        else:  # case A: where the goods are delivered; never the GSTIN state as a fallback
            computed = b.ship_to_state
    else:  # case C: unregistered or cash sale (and case D unregistered)
        computed = b.ship_to_state or b.bill_to_state
    if computed is None:
        checks.block("buyer_state_missing", "Add the buyer's state.", field="ship_to.state_code")

    if inp.pos_override is None:
        return computed, computed
    if not (inp.pos_override_reason or "").strip():
        checks.block(
            "pos_override_reason_missing",
            "Say why you changed the place of supply.",
            field="pos_override_reason",
        )
    return computed, inp.pos_override


# -- Line amounts (§3.2 steps 1-4) -------------------------------------------------------
def _base(i: int, line: LineIn, r) -> tuple[Decimal, Decimal]:
    """(gross, base) for one line. A line still missing its quantity or price counts as
    zero here and is blocked in _line_checks."""
    q, p = line.quantity, line.unit_price
    if q is not None and q <= ZERO:
        raise Invalid("quantity_not_positive", "Quantity must be more than zero.", field=f"lines.{i}.quantity")
    if p is not None and p < ZERO:
        raise Invalid("price_negative", "Price can't be below zero.", field=f"lines.{i}.unit_price")
    value = ZERO if q is None or p is None else q * p
    if value >= AMOUNT_LIMIT:  # checked before rounding, which can't take a number this long (#481)
        raise Invalid("amount_too_large", TOO_LARGE, field=f"lines.{i}.quantity")
    gross = r(value)
    kind, d = line.discount_kind, line.discount_value
    if kind is None or d is None:
        return gross, gross
    if kind == "percent":
        if not ZERO <= d <= 100:
            raise Invalid("discount_percent_range", "A discount is 0 to 100%.", field=f"lines.{i}.discount_value")
        return gross, r(value * (100 - d) / 100)
    if not ZERO <= d <= gross:
        raise Invalid(
            "discount_above_value", "The discount is more than the line's value.", field=f"lines.{i}.discount_value"
        )
    return gross, gross - d


def _apportion(total: Decimal, weights: list[Decimal], field: str) -> list[Decimal]:
    """`total` shared in proportion to `weights` by the largest-remainder method (A2, A3;
    LLD-4 §15, EM decision on #80): each exact share is floored to the paisa, and the paise
    left over go one each to the largest remainders, a tie going to the later line. The
    shares sum exactly to `total` and none is negative or above its exact share by more
    than a paisa. Example 7: 0.33 / 0.33 / 0.34."""
    if total == ZERO or not weights:
        return [ZERO] * len(weights)
    whole = sum(weights, ZERO)
    if total < ZERO:
        raise Invalid(f"{field}_negative", "The amount can't be below zero.", field=field)
    if whole <= ZERO:
        raise Invalid(f"{field}_without_value", "The lines have no value to share it over.", field=field)
    if total != total.quantize(PAISE):
        raise Invalid(f"{field}_not_paise", "Enter the amount in rupees and paise.", field=field)
    if field == "invoice_discount" and total > whole:
        raise Invalid("invoice_discount_above_value", "The discount is more than the lines' value.", field=field)
    exact = [total * w / whole for w in weights]
    shares = [e.quantize(PAISE, rounding=ROUND_FLOOR) for e in exact]
    left = int((total - sum(shares, ZERO)) / PAISE)  # whole paise, fewer than the number of lines
    by_remainder = sorted(range(len(exact)), key=lambda i: (exact[i] - shares[i], i), reverse=True)
    for i in by_remainder[:left]:
        shares[i] += PAISE
    return shares


def _charges_total(inp: ComputeInput) -> Decimal:
    for i, (_, amount) in enumerate(inp.charges):
        if amount < ZERO:
            raise Invalid("charge_negative", "A charge can't be below zero.", field=f"charges.{i}.amount")
    return sum((a for _, a in inp.charges), ZERO)


def _taxes(taxable: Decimal, rate: Decimal, inter: bool, utgst: bool, r) -> tuple[Tax, ...]:
    """§3.2 step 5: inter-state IGST at the full rate; intra-state two halves, each rounded
    on its own (R3, Example 3)."""
    if inter:
        return (Tax("IGST", rate, r(taxable * rate / 100)),)
    half = rate / HALVES
    amount = r(taxable * half / 100)
    return (Tax("CGST", half, amount), Tax("UTGST" if utgst else "SGST", half, amount))


# -- Checks (§3.4) -----------------------------------------------------------------------
def _below_rsp(line: LineIn, inp: ComputeInput) -> bool:
    """A discount on the line or the invoice, or a price below MRP / (1 + GST%) (D-107's default rate)."""
    if line.discount_value or inp.invoice_discount:
        return True
    p = line.product
    if p is None or p.mrp is None or p.rate is None or line.unit_price is None:
        return False
    return line.unit_price < (p.mrp * 100 / (100 + p.rate)).quantize(PAISE, ROUND_HALF_UP)


def _line_checks(i: int, line: LineIn, inp: ComputeInput, checks: _Checks) -> Decimal | None:
    """Blocks and warnings for one line; returns the rate to tax it at, or None."""
    n, at = line.line_no, f"lines.{i}"
    if line.quantity is None:
        checks.block("quantity_missing", "Add a quantity.", f"{at}.quantity", n)
    if line.unit_price is None:
        checks.block("price_missing", "Add a price.", f"{at}.unit_price", n)
    p = line.product
    if p is None:
        checks.block("product_unknown", "Choose a product.", f"{at}.product_id", n)
        return None
    if p.price_needed and line.unit_price is not None and line.unit_price == p.sale_rate:
        # R2-M4: a product made from a purchase line has no selling price until the business sets one,
        # and the draft would otherwise carry the placeholder as the price. Typing a price for this
        # invoice, or setting the product's, clears it. Never about stock.
        checks.block(
            "price_not_set",
            "Set a selling price for this product, or type a price for this invoice.",
            f"{at}.unit_price",
            n,
        )
    elif line.unit_price == ZERO:
        checks.warn("price_zero", "This line's price is 0. Check it before you finalize.", f"{at}.unit_price", n)
    if p.mrp is None:
        # D-107 (Pankaj): every product on an invoice carries its MRP; the line's rate comes from it.
        checks.block("mrp_missing", "Add the product's MRP.", f"{at}.product_id", n)
    if p.status != "active":
        checks.block(
            "product_archived", "This product is archived. Restore it or choose another.", f"{at}.product_id", n
        )
    if p.tax_category != "taxable":
        # One block says why. Such a product has no GST rate, so the HSN and rate checks
        # below would only add a wrong "no GST rate on the invoice date" to it.
        checks.block("product_exempt", _NOT_TAXABLE_FIX[p.tax_category], f"{at}.product_id", n)
        return None
    if p.has_cess:
        checks.block("product_has_cess", "Products with compensation cess aren't supported yet.", f"{at}.product_id", n)
    hsn = p.hsn or ""
    # Notification 78/2020-CT: a seller known to be up to the limit need not state the HSN digits on an
    # invoice to an unregistered buyer. Anything else (registered buyer, band unset or above) stays a block.
    relief = inp.seller.hsn_b2c_relief and not inp.buyer.gstin
    if not hsn:
        if relief:
            checks.warn(
                "hsn_missing_b2c",
                "This product has no HSN code. This invoice is for a buyer without a GSTIN and your turnover last year"
                " was within the small-business limit, so we allow it on the invoice. GSTR-1 Table 12 needs at least 4"
                " HSN digits for every sale, so add the HSN to the product before you file GSTR-1.",
                f"{at}.product_id",
                n,
            )
        else:
            checks.block("hsn_missing", "Add the product's HSN code.", f"{at}.product_id", n)
    elif (
        len(hsn) < inp.seller.hsn_min_digits
        and inp.seller.hsn_band_missing_fy
        and inp.seller.hsn_min_digits_if_band_set is not None
        and len(hsn) >= inp.seller.hsn_min_digits_if_band_set
    ):
        # No band for the preceding FY, so the stricter count applies (LLD-1 §8.3, [S4P-1]);
        # setting the band would allow this code (EM decision (b), #85). Both counts come
        # from refdata through Seller (Lead, #89).
        fy, low = inp.seller.hsn_band_missing_fy, inp.seller.hsn_min_digits_if_band_set
        checks.block(
            "hsn_needs_turnover_band",
            f"Tell us last year's turnover band (FY {fy}) to use {low}-digit HSN codes."
            f" Until then, HSN codes need at least {inp.seller.hsn_min_digits} digits.",  # mock-note-last-fy-band.md
            "business.turnover_band",
            n,
        )
    elif len(hsn) < inp.seller.hsn_min_digits and relief:
        checks.warn(
            "hsn_short_b2c",
            f"This HSN has fewer than {inp.seller.hsn_min_digits} digits. This invoice is for a buyer without a GSTIN"
            " and your turnover last year was within the small-business limit, so we allow it on the invoice. GSTR-1"
            " Table 12 needs at least 4 HSN digits for every sale, so check the code before you file GSTR-1.",
            f"{at}.product_id",
            n,
        )
    elif len(hsn) < inp.seller.hsn_min_digits:
        checks.block(
            "hsn_too_short",
            f"Your business needs HSN codes of at least {inp.seller.hsn_min_digits} digits.",
            f"{at}.product_id",
            n,
        )
    if p.rate is None:
        checks.block("rate_missing", "The product has no GST rate on the invoice date.", f"{at}.product_id", n)
        return None
    if p.rate == ZERO:  # tax-computation §5, G12; LLD-4 §15 (EM decision)
        checks.block("rate_zero", _EXEMPT_FIX, f"{at}.product_id", n)
    if hsn and any(hsn.startswith(prefix) for prefix in inp.rules.rsp_hsn_prefixes) and _below_rsp(line, inp):
        # CGST rule 31D (#723): the value is the retail sale price less GST, whatever the price or discount. A warning,
        # not a block: biris (inside 2403) and tobacco leaves (inside 2401) are not covered and HSN can't always tell.
        checks.warn(
            "rsp_valuation",
            "Pan masala and tobacco are taxed on the retail sale price from 1 Feb 2026 (CGST rule 31D): the taxable"
            " value is the MRP less GST. A discount or a lower price doesn't lower it. Biris and tobacco leaves are"
            " not covered.",
            f"{at}.unit_price",
            n,
        )
    if inp.rules.warn_rate is not None and p.rate == inp.rules.warn_rate:
        # #727: 14/2025-CT(Rate) puts the 6% bricks and tiles at 12% from 22 Sep 2025; 02/2022 is not rescinded on
        # file, so 6 stays allowed with this warning (OQ-NT-4: the notification that would end it is not on file).
        checks.warn(
            "rate_six_check",
            "6% GST for bricks and tiles may have ended on 22 Sep 2025, when these goods moved to 12%. Check the rate"
            " notification for this HSN before you finalize.",
            f"{at}.product_id",
            n,
        )
    if p.rate_changed_within_warning_window:
        checks.warn(
            "rate_changed_recently",
            "This product's GST rate changed shortly before the invoice date. Check the rate applies.",
            f"{at}.product_id",
            n,
        )
    return p.rate


def _stock_warnings(inp: ComputeInput, checks: _Checks) -> None:
    """R2-M4, warnings only: a product with nothing in stock, or less than this invoice sells
    in total, is flagged on its first line. Nothing here blocks the draft or the finalize
    (Pankaj's R2 rule: "no stock" is information)."""
    wanted: dict = {}
    for line in inp.lines:
        if line.product is not None and line.quantity is not None:
            wanted[line.product.product_id] = wanted.get(line.product.product_id, ZERO) + line.quantity
    seen = set()
    for i, line in enumerate(inp.lines):
        p = line.product
        if p is None or line.quantity is None or p.product_id in seen or p.on_hand is None:  # None: stock is off (#800)
            continue
        seen.add(p.product_id)
        at = f"lines.{i}.quantity"
        if p.on_hand <= ZERO:
            checks.warn("no_stock", f"No stock of {p.code}. You can still make this invoice.", at, line.line_no)
        elif wanted[p.product_id] > p.on_hand:
            checks.warn(
                "low_stock",
                f"Only {p.on_hand:f} {p.uqc} of {p.code} in stock; this invoice sells {wanted[p.product_id]:f}."
                " You can still make it.",
                at,
                line.line_no,
            )


def _classify(inp: ComputeInput, inter: bool | None, doc_total: Decimal):
    """§3.3, tax-computation §7: B2CL is strictly more than the threshold (G7, G8)."""
    if inp.buyer.gstin:
        return "B2B"
    if inter is None:
        return None
    return "B2CL" if inter and doc_total > inp.rules.b2cl_threshold else "B2CS"


BUYER_KIND_BLOCKS = {
    "sez": "This customer is marked as an SEZ unit or developer. Kartaa can't invoice SEZ supplies yet, because they are "
           "zero-rated and filed in their own GSTR-1 table. Make this invoice outside Kartaa for now.",
    "deemed_export": "This customer is marked as a buyer of deemed exports. Kartaa can't invoice deemed exports yet, "
                     "because they are filed in their own GSTR-1 table. Make this invoice outside Kartaa for now.",
}

_BUSINESS_PART = {"legal_name": "legal name", "address": "address", "gstin": "GSTIN"}


def _business_not_ready_words(missing: tuple[str, ...]) -> str:
    """Say which of the business's own details are missing (the buyer's details are never the cause)."""
    parts = [_BUSINESS_PART.get(m, m) for m in missing]
    listed = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    return f"Your business's {listed} {'is' if len(parts) == 1 else 'are'} missing."


def _document_checks(inp: ComputeInput, checks: _Checks, doc_total: Decimal, supply_class) -> None:
    """`doc_total` is the larger of the exact and the printed total, so rounding never takes an invoice below a limit."""
    b, rules = inp.buyer, inp.rules
    if not b.gstin and doc_total >= rules.unregistered_address_threshold:  # Rule 46(e), G9
        if not (b.name or "").strip() or not b.has_delivery_address:
            checks.block(
                "buyer_address_required",
                "For this amount an unregistered buyer's name and delivery address are required.",
                field="ship_to",
            )
    if b.gstin and not b.has_billing_address:  # Rule 46(d): a registered buyer's address (#453)
        checks.block(
            "buyer_address_missing",
            "Add the buyer's address. A tax invoice must show a registered buyer's address.",
            field="bill_to",
        )
    # #868: a supply to an SEZ is inter-state and zero-rated (IGST Act s.7(5)(b), s.16) and goes in GSTR-1 Table 6B;
    # deemed exports go in Table 6C. Neither is built, so the invoice is stopped rather than filed as ordinary B2B.
    if b.kind in BUYER_KIND_BLOCKS:
        checks.block("buyer_kind_not_supported", BUYER_KIND_BLOCKS[b.kind], field="customer")
    if inp.seller.ready_missing:
        checks.block("business_not_ready", _business_not_ready_words(inp.seller.ready_missing), field="business")
    if supply_class == "B2B" and inp.seller.einvoice_status == "applies":  # L4-4
        checks.block(
            "einvoice_applies",
            "E-invoicing applies to your business; the app can't issue e-invoices yet.",
        )
    if supply_class == "B2B" and inp.seller.einvoice_status == "unsure":
        checks.warn("einvoice_unsure", "Check whether e-invoicing applies to your business.")
    if inp.doc_date > inp.today:
        checks.block("doc_date_future", "The invoice date can't be after today.", field="doc_date")
    if doc_total > rules.eway_threshold and not inp.has_eway_details:
        checks.warn("eway_bill_needed", "An e-way bill is needed for this value. Add its details.", field="eway")
