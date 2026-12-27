"""Per-business marketplace settings (D-127, issue #544): what a marketplace's report does not say and the seller enters
once. Insert-only versions; the latest row of a (marketplace, setting) is the value. First setting: Flipkart's and Amazon's
GSTIN for the seller's state, the e-commerce operator GSTIN (`etin`) of Table 7 type E and of a marketplace's B2B invoices
(D-127, #626 A7). Never guessed or hardcoded: until the seller enters it, GST filing blocks the marketplace sales (check C-21).

The GSTIN is checked for format and checksum and its state code against the state list. A state other than the business's
own, or a 14th character other than C (a TCS registration, from memory), is a warning the seller sees, not a refusal.
"""

from dataclasses import dataclass
from datetime import date
from typing import Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.modules.refdata import state_name, uqc_codes
from platform_common import audit
from platform_common.errors import Invalid
from platform_common.ids import uuid7

from .frequency import BOUND
from .gstin import check_gstin, message
from .profile import get_profile

Marketplace = Literal["amazon", "flipkart", "meesho"]
# Whose lines a default unit fills: each marketplace's, and the seller's own invoices read from a PDF that prints no unit (#852).
UnitSource = Literal["amazon", "flipkart", "meesho", "own_invoices"]
UNIT_SOURCES = ("amazon", "flipkart", "meesho", "own_invoices")
# Neither Flipkart's sales report nor Amazon's MTR has an operator GSTIN column (78 MTR headers checked, #626 A7); only
# Meesho's file carries it.
OPERATOR_GSTIN_MARKETPLACES = ("flipkart", "amazon")
NAMES = {"flipkart": "Flipkart", "amazon": "Amazon"}


@dataclass(frozen=True)
class OperatorGstin:
    value: str | None
    warnings: tuple[str, ...] = ()


def _latest(tx: Session, marketplace: str, setting: str) -> str | None:
    return tx.execute(
        text(f"select value from business.marketplace_settings where {BOUND} and marketplace = :m and setting = :s"
             " order by created_at desc, id desc limit 1"), {"m": marketplace, "s": setting}).scalar()


def operator_gstin(tx: Session, marketplace: str) -> str | None:
    """The e-commerce operator GSTIN the bound business entered for `marketplace`, or None."""
    return _latest(tx, marketplace, "operator_gstin")


def _warnings(tx: Session, marketplace: str, value: str, profile) -> tuple[str, ...]:
    out = []
    if profile is not None and value[:2] != profile.state_code:
        out.append("operator_state_differs")
    if value[13] != "C":
        out.append("operator_not_tcs")
    if profile is not None and value == (profile.gstin or "").upper():
        out.append("operator_is_own")  # A7: never the seller's own GSTIN
    if any(value == _latest(tx, other, "operator_gstin") for other in OPERATOR_GSTIN_MARKETPLACES if other != marketplace):
        out.append("operator_same_as_other")  # A7: Amazon's and Flipkart's are different registrations
    return tuple(out)


WARNING_TEXT = {
    "operator_state_differs": "This GSTIN does not start with your state's code. The marketplace collects tax under a"
                              " registration in your state, so check it.",
    "operator_not_tcs": "The 14th character of a tax collector's GSTIN is usually C, and this one is not. Check it against"
                        " the GST portal.",
    "operator_is_own": "This is your own GSTIN. Enter the marketplace's GSTIN for your state, not yours.",
    "operator_same_as_other": "This is the same GSTIN you entered for another marketplace. Each marketplace has its own,"
                              " so check it.",
}


def current(tx: Session, marketplace: str) -> OperatorGstin:
    value = operator_gstin(tx, marketplace)
    return OperatorGstin(value, _warnings(tx, marketplace, value, get_profile(tx)) if value else ())


def set_operator_gstin(uow, marketplace: str, raw: str, today: date) -> OperatorGstin:
    """Saves the operator GSTIN as a new version, unless it is already the value. Raises Invalid for a GSTIN that is not
    well formed, whose state is unknown, or for a marketplace whose file carries it already."""
    tx, p = uow.tx, uow.principal
    if marketplace not in OPERATOR_GSTIN_MARKETPLACES:
        raise Invalid("not_needed", "That marketplace's file already carries this GSTIN", field="marketplace")
    check = check_gstin(raw, own=False)
    if not check.ok:
        code = check.errors[0]
        raise Invalid(code, message(code, raw), field="value")
    if state_name(tx, check.state_code, today) is None or check.state_code == "96":
        raise Invalid("gstin_state", message("gstin_state"), field="value")
    profile = get_profile(tx)
    if _latest(tx, marketplace, "operator_gstin") != check.normalised:
        tx.execute(
            text("insert into business.marketplace_settings (id, business_id, marketplace, setting, value, created_by)"
                 " values (:i, :b, :m, 'operator_gstin', :v, :u)"),
            {"i": uuid7(), "b": p.business_id, "m": marketplace, "v": check.normalised, "u": p.user_id})
        audit.record(uow, "business.marketplace_operator_gstin_set", "business", p.business_id,
                     data={"marketplace": marketplace})
    return OperatorGstin(check.normalised, _warnings(tx, marketplace, check.normalised, profile))


def default_unit(tx: Session, marketplace: str) -> str | None:
    """The portal unit (UQC) the bound business chose for `marketplace`'s lines, or None. The marketplaces' files have no unit;
    `own_invoices` is the unit for the seller's own invoices read from a PDF that prints none (#852)."""
    return _latest(tx, marketplace, "default_unit")


def set_default_unit(uow, marketplace: str, raw: str, today: date) -> str:
    """Saves the default unit as a new version, unless it is already the value. The code must be on the portal's list on
    `today`; nothing is mapped or guessed."""
    tx, p = uow.tx, uow.principal
    code = (raw or "").strip().upper()
    if code not in uqc_codes(tx, today):
        raise Invalid("unit_unknown", "That unit is not on the GST portal's list", field="value")
    if _latest(tx, marketplace, "default_unit") != code:
        tx.execute(
            text("insert into business.marketplace_settings (id, business_id, marketplace, setting, value, created_by)"
                 " values (:i, :b, :m, 'default_unit', :v, :u)"),
            {"i": uuid7(), "b": p.business_id, "m": marketplace, "v": code, "u": p.user_id})
        audit.record(uow, "business.marketplace_default_unit_set", "business", p.business_id,
                     data={"marketplace": marketplace})
    return code
