"""load_inputs: everything compute needs, read through other modules' interfaces in the
caller's unit of work (LLD-4 §3; interface agreed with the Lead in
team/docs/s4c-compute-interface.md). S4-b calls compute(load_inputs(...)) on every draft
save and inside finalize.

Reads, all under row-level security for the bound business: catalog products (rate on
doc_date) and the customer snapshot, the business profile, readiness, HSN digits and
e-invoicing status, and refdata in force on doc_date.
"""

from datetime import date

from sqlalchemy.orm import Session

from app.modules.business.interface import (
    einvoice_status,
    get_profile,
    hsn_b2c_relief,
    hsn_band_missing,
    hsn_min_digits,
    ready_for_documents,
)
from app.modules.catalog.interface import customer_snapshot, products_for_lines
from app.modules.filing.interface import gstr1_period_month
from app.modules.refdata import RefdataMissing, first_valid_from, value_on
from platform_common.errors import Invalid

from .model import Buyer, ComputeInput, DraftIn, DraftLineIn, LineIn, Rules, Seller


def load_inputs(tx: Session, draft: DraftIn, lines: list[DraftLineIn], *, today: date) -> ComputeInput:
    """Raises Deny("not_found") for a customer that is unknown, another business's or
    deleted (catalog.customer_snapshot); Invalid for a business without a profile or a
    document date the app has no tax rules for."""
    on = draft.doc_date
    profile = get_profile(tx)
    if profile is None:
        raise Invalid("business_profile_missing", "Add your business details first.", field="business")
    try:
        rules = _rules(tx, on, profile.gstin, round_off=profile.round_off_total)
        band_missing = hsn_band_missing(tx, on)
        seller = Seller(
            state_code=profile.state_code,
            hsn_min_digits=hsn_min_digits(tx, on),
            einvoice_status=einvoice_status(tx, on),
            ready_missing=tuple(ready_for_documents(tx).missing),
            hsn_band_missing_fy=band_missing and band_missing.fy,
            hsn_min_digits_if_band_set=band_missing and band_missing.digits_if_up_to,
            hsn_b2c_relief=hsn_b2c_relief(tx, on),
        )
        # Keep inside the try: it reads catalog refdata on doc_date too, so a date before
        # that rule's history is a 422 here rather than a 500 (Lead and Staff, #89).
        products = products_for_lines(tx, [ln.product_id for ln in lines if ln.product_id], on)
    except RefdataMissing as e:
        if not _before_history(tx, e):
            raise  # a gap, an overlap or a missing key is a refdata defect: 500 and an alarm
        raise Invalid(
            "doc_date_not_supported", "The app has no GST rules for this invoice date.", field="doc_date"
        ) from None
    return ComputeInput(
        doc_date=on,
        today=today,
        seller=seller,
        buyer=_buyer(tx, draft),
        lines=tuple(
            LineIn(
                ln.line_no,
                products.get(ln.product_id) if ln.product_id else None,
                ln.quantity,
                ln.unit_price,
                ln.discount_kind,
                ln.discount_value,
            )
            for ln in lines
        ),
        rules=rules,
        invoice_discount=draft.invoice_discount,
        charges=draft.charges,
        pos_override=draft.pos_override,
        pos_override_reason=draft.pos_override_reason,
        has_eway_details=draft.has_eway_details,
    )


def _before_history(tx: Session, e: RefdataMissing) -> bool:
    """The only RefdataMissing that is the user's date, not our data: no row because the
    date is earlier than the key's first row (Staff, #89)."""
    first = first_valid_from(tx, e.key)
    return e.found == 0 and first is not None and e.on < first


def _rules(tx: Session, on: date, gstin: str | None = None, *, round_off: bool = False) -> Rules:
    # The B2CL limit follows the return period, not the document date (CA expert v4, #362).
    b2cl_on = gstr1_period_month(tx, gstin, on) if gstin else on
    return Rules(
        rounding_mode=value_on(tx, "invoice.rounding_mode", on),
        round_off_line=round_off,  # D-174: the business's setting; invoice.round_to_rupee (D-111) is no longer read
        utgst_state_codes=frozenset(c.strip() for c in value_on(tx, "gst.utgst_state_codes", on).split(",")),
        b2cl_threshold=value_on(tx, "gstr1.b2cl_threshold", b2cl_on),
        unregistered_address_threshold=value_on(tx, "invoice.unregistered_address_threshold", on),
        eway_threshold=value_on(tx, "eway.consignment_value_threshold", on),
        rsp_hsn_prefixes=_rsp_prefixes(tx, on),
        warn_rate=value_on(tx, "gst.rate_warn.rate", on) if value_on(tx, "gst.rate_warn.enabled", on) else None,
    )


def _rsp_prefixes(tx: Session, on: date) -> tuple[str, ...]:
    """CGST rule 31D (#723): the HSN prefixes valued on the retail sale price on `on`, none before it applies."""
    if not value_on(tx, "invoice.rsp_valuation.enabled", on):
        return ()
    return tuple(p.replace(" ", "") for p in value_on(tx, "invoice.rsp_valuation.hsn_prefixes", on).split(",") if p.strip())


def _state(address: dict | None) -> str | None:
    return ((address or {}).get("state_code") or "").strip() or None


def _has_line(address) -> bool:
    """A delivery address with a street line, not just a state (Rule 46(e), G9)."""
    if isinstance(address, str):
        return bool(address.strip())
    return bool(((address or {}).get("line1") or "").strip())


def _buyer(tx: Session, draft: DraftIn) -> Buyer:
    if draft.customer_id is None:  # cash sale (BH-11)
        cash = draft.cash_buyer or {}
        return Buyer(
            gstin=None,
            gstin_state_code=None,
            name=cash.get("name"),
            bill_to_state=_state(draft.bill_to) or _state(cash),
            ship_to_state=_state(draft.ship_to),
            has_delivery_address=_has_line(draft.ship_to) or _has_line(cash.get("address")),
            customer_collects=draft.customer_collects,
        )
    snap = customer_snapshot(tx, draft.customer_id)
    billing = {"state_code": snap.billing.state_code, "line1": snap.billing.line1}
    delivery = {"state_code": snap.delivery.state_code, "line1": snap.delivery.line1}
    # The draft's own addresses win; without one, the customer's (case A takes the
    # delivery address's state, Staff on #80).
    return Buyer(
        gstin=snap.gstin,
        gstin_state_code=snap.gstin_state_code,
        name=snap.name,
        bill_to_state=_state(draft.bill_to) or _state(billing),
        ship_to_state=_state(draft.ship_to) or _state(delivery),
        has_delivery_address=_has_line(draft.ship_to) if draft.ship_to else _has_line(delivery),
        has_billing_address=_has_line(draft.bill_to) if draft.bill_to else _has_line(billing),
        ship_to_third_party=draft.ship_to_third_party,
        customer_collects=draft.customer_collects,
        kind=snap.buyer_kind,
    )
