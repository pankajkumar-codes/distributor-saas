"""Product field checks (LLD-3 §4). Limits and lists come from refdata; nothing here
picks or suggests a value, it only refuses one that can't be right."""

import re
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.modules.refdata import uqc_name, value_on
from platform_common.errors import Invalid

CODE = re.compile(r"^[A-Za-z0-9_./-]+$")
# The column holds 18 digits with 2 after the point.
SALE_RATE = re.compile(r"^[0-9]{1,16}(\.[0-9]{1,2})?$")
# MRP: numeric(14, 2), so 12 digits before the point.
MRP = re.compile(r"^[0-9]{1,12}(\.[0-9]{1,2})?$")
TAX_CATEGORIES = ("taxable", "exempt", "nil_rated", "non_gst")


def code(tx: Session, raw: str, today: date) -> str:
    value = (raw or "").strip()
    limit = int(value_on(tx, "catalog.product_code.max_length", today))
    if not value or len(value) > limit or not CODE.match(value):
        raise Invalid(
            "code_invalid",
            f"Use 1 to {limit} letters, digits, or - _ / .",
            field="code",
        )
    return value


NAME_MAX = 200  # catalog.customers.name and catalog.products.name are varchar(200); the law sets no length (#470)


def name(raw: str) -> str:
    value = (raw or "").strip()
    if not value or len(value) > NAME_MAX:
        raise Invalid("name_invalid", f"Enter a name of up to {NAME_MAX} characters", field="name")
    printable(value, "name")
    return value


COMPANY_MAX = 100


NO_COMPANY = "-"  # the list filter's "No company", so no company may be called that


def company(raw: str | None) -> str | None:
    """The product's company (brand), optional: blank clears it. Inner spaces are kept as typed; only the ends go."""
    value = (raw or "").strip()
    if not value:
        return None
    if value == NO_COMPANY:
        raise Invalid("company_invalid", "Enter the company's name, or leave it blank for no company", field="company")
    if len(value) > COMPANY_MAX:
        raise Invalid("company_invalid", f"Enter a company name of up to {COMPANY_MAX} characters", field="company")
    printable(value, "company")
    return value


def printable(value: str, field: str) -> None:
    """Names and addresses print on invoices and go into GSTR and CSV exports, where a
    newline or tab would break the line or the row."""
    if not value.isprintable():
        raise Invalid("text_invalid", "Remove line breaks, tabs and other hidden characters", field=field)


def hsn(tx: Session, raw: str | None, today: date) -> str | None:
    """Blank means "Missing HSN". Otherwise the shape in refdata hsn.pattern (4, 6 or 8
    digits today, provisional): a typo check only, never which HSN fits (GC-P3)."""
    value = (raw or "").strip()
    if not value:
        return None
    if not value_on(tx, "hsn.pattern", today).fullmatch(value):
        raise Invalid("hsn_invalid", "That isn't a valid HSN: use digits only, with no spaces", field="hsn")
    return value


def uqc(tx: Session, raw: str, today: date) -> str:
    value = (raw or "").strip().upper()
    if uqc_name(tx, value, today) is None:
        raise Invalid("uqc_unknown", "Choose a unit from the list", field="uqc")
    return value


def sale_rate(raw: str) -> Decimal:
    """Per unit, excluding GST [RM43-3]. A decimal string only: never a float (AC3-15)."""
    if not isinstance(raw, str) or not SALE_RATE.match(raw.strip()):
        raise Invalid("sale_rate_invalid", "Enter the price as a number with up to 2 decimals, like 120.50",
                      field="sale_rate")
    return Decimal(raw.strip())


def mrp(raw: str | None) -> Decimal | None:
    """Optional, per unit, display only (D-104): never used for taxable value or tax. Blank
    clears it. A decimal string only: never a float (AC3-15)."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise Invalid("mrp_invalid", "Enter the MRP as a number with up to 2 decimals, like 120.50", field="mrp")
    value = raw.strip()
    if not value:
        return None
    if not MRP.match(value):
        raise Invalid("mrp_invalid", "Enter the MRP as a number with up to 2 decimals, like 120.50", field="mrp")
    return Decimal(value)


def barcode(raw: str | None) -> str | None:
    value = (raw or "").strip()
    if not value:
        return None
    if len(value) > 64 or not value.isprintable():
        raise Invalid("barcode_invalid", "A barcode is up to 64 printable characters", field="barcode")
    return value


def tax_category(raw: str) -> str:
    if raw not in TAX_CATEGORIES:
        raise Invalid("tax_category_invalid", f"Choose one of {', '.join(TAX_CATEGORIES)}", field="tax_category")
    return raw
