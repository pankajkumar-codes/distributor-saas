"""What other modules may call in catalog (LLD-3 §8). Sales (LLD-4) reads products for
invoice lines and marks them used at finalize; Home reads the setup counts.

Every function takes the caller's transaction (uow.tx) and runs under its business's
row-level security, so another business's product or customer is simply not found.
"""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from app.modules.refdata import value_on
from platform_common.errors import Conflict, Deny

from ..data_export import export_tables
from ..inventory import (
    ConfirmedPurchaseLine,
    stock_since,
    NewCatalogItem,
    ReceivedLine,
    receive_confirmed_purchase_line,
    record_credit_note_return,
    record_debit_note_out,
    reverse_invoice_stock,
    record_sale_out,
)
from ..rates import RateRow, rate_on

# Explicit as well as row-level security (#52 review): the bound business only.
_MINE = "business_id = nullif(current_setting('app.tenant_id', true), '')::uuid"

__all__ = [
    "special_buyer_gstins",
    "export_tables",
    "code_in_use",
    "Address",
    "ConfirmedPurchaseLine",
    "NewCatalogItem",
    "ReceivedLine",
    "receive_confirmed_purchase_line",
    "record_sale_out",
    "record_credit_note_return",
    "record_debit_note_out",
    "reverse_invoice_stock",
    "CustomerSnapshot",
    "ProductForLine",
    "SetupCounts",
    "customer_snapshot",
    "fold_name",
    "products_named",
    "units_by_code",
    "movements_for_document",
    "mark_used",
    "product_for_line",
    "products_for_lines",
    "rate_from_mrp",
    "setup_counts",
]


@dataclass(frozen=True)
class ProductForLine:
    product_id: uuid.UUID
    code: str
    name: str
    hsn: str | None
    uqc: str
    sale_rate: Decimal  # per unit, excluding GST [RM43-3]
    tax_category: str
    has_cess: bool
    status: str  # active or archived; LLD-4 decides what an archived product may do
    rate: Decimal | None
    rate_id: uuid.UUID | None
    rate_valid_from: date | None
    rate_confirmed: bool
    rate_changed_within_warning_window: bool
    price_needed: bool = False  # R2-M3: the selling price per 1 qty was never set
    on_hand: Decimal | None = Decimal()  # R2-M3: stock on hand now, never blocking a sale; None while stock is off (#800)
    mrp: Decimal | None = None  # per unit, GST included; required on every invoiced product (D-107)


_PAISE = Decimal("0.01")


def rate_from_mrp(mrp: Decimal | None, tax_category: str, rate: Decimal | None, has_cess: bool = False) -> Decimal | None:
    """The rate per unit before GST that an MRP implies (D-107, Pankaj): MRP / (1 + GST%/100), rounded
    half up to the paisa, e.g. MRP 100.00 at 18% gives 84.75. A product outside GST (exempt, nil-rated, non-GST)
    carries no GST, so its rate is the MRP itself. None when there is no MRP, the product has cess, or a taxable product has no rate on
    the day. Tax is still worked out on this rate, tax-exclusive; the paise the rounding leaves are what the
    invoice's round-off already absorbs (CA-5 stays open for back-calculating the taxable value itself)."""
    if mrp is None or has_cess:
        return None  # an MRP with cess in it also holds the cess; MRP / (1 + GST%) would overstate the rate (D-107)
    if tax_category != "taxable":
        return mrp.quantize(_PAISE, ROUND_HALF_UP)
    if rate is None:
        return None
    return (mrp * 100 / (100 + rate)).quantize(_PAISE, ROUND_HALF_UP)


@dataclass(frozen=True)
class Address:
    line1: str | None
    line2: str | None
    city: str | None
    pin: str | None
    state_code: str


@dataclass(frozen=True)
class CustomerSnapshot:
    customer_id: uuid.UUID
    name: str
    gstin: str | None
    gstin_state_code: str | None
    billing: Address
    delivery: Address  # the billing address again when delivery_same_as_billing
    delivery_same_as_billing: bool
    credit_days: int
    status: str  # active or archived; LLD-4 decides what an archived customer may do
    buyer_kind: str = "regular"  # regular, sez or deemed_export (#868): the last two can't be invoiced yet


@dataclass(frozen=True)
class SetupCounts:
    active_products: int
    products_missing_hsn: int
    active_customers: int


def products_for_lines(tx: Session, product_ids: list[uuid.UUID], on: date) -> dict[uuid.UUID, ProductForLine]:
    """One query for a draft's products. Deleted or unknown IDs are left out; the caller
    compares with what it asked for (product_for_line raises instead)."""
    ids = sorted(set(product_ids))
    if not ids:
        return {}
    days = int(value_on(tx, "catalog.rate_change_warning_days", on))
    products = tx.execute(
        text(
            "select id, code, name, hsn, uqc, sale_rate, tax_category, has_cess, status, price_needed, mrp"
            f" from catalog.products where id in :ids and {_MINE} and status <> 'deleted'"
        ).bindparams(bindparam("ids", expanding=True)),
        {"ids": ids},
    ).all()
    rows: dict[uuid.UUID, list[RateRow]] = {p.id: [] for p in products}
    if not rows:
        return {}
    for product_id, *rate in tx.execute(
        text(
            "select r.product_id, r.id, r.rate, r.valid_from,"
            " exists (select 1 from catalog.product_rate_voids v where v.rate_id = r.id),"
            " coalesce((select c.action = 'confirm' from catalog.product_rate_confirmations c"
            "           where c.rate_id = r.id order by c.created_at desc, c.id desc limit 1), false)"
            f" from catalog.product_rates r where r.product_id in :ids and r.{_MINE}"
        ).bindparams(bindparam("ids", expanding=True)),
        {"ids": list(rows)},
    ):
        rows[product_id].append(RateRow(*rate))
    since = stock_since(tx)  # #800: None while stock is off; otherwise only entries made since it was turned on count
    held = {} if since is None else dict(
        tx.execute(
            text("select product_id, coalesce(sum(quantity), 0) from catalog.stock_movements"
                 f" where product_id in :ids and {_MINE} and created_at >= :since group by product_id").bindparams(
                bindparam("ids", expanding=True)),
            {"ids": list(rows), "since": since},
        ).all()
    )
    out = {}
    for p in products:
        found = rate_on(rows[p.id], on, days) if p.tax_category == "taxable" else None
        out[p.id] = ProductForLine(
            p.id, p.code, p.name, p.hsn, p.uqc, p.sale_rate, p.tax_category, p.has_cess, p.status,
            found.row.rate if found else None,
            found.row.id if found else None,
            found.row.valid_from if found else None,
            found.row.confirmed if found else False,
            found.changed_within_warning_window if found else False,
            p.price_needed,
            None if since is None else held.get(p.id, Decimal()),
            p.mrp,
        )
    return out


def product_for_line(tx: Session, product_id: uuid.UUID, on: date) -> ProductForLine:
    """Deny("not_found") for an unknown, another business's or deleted product. A taxable
    product with no rate on `on` comes back with rate None; LLD-4 refuses the line
    (no_rate_on_date)."""
    found = products_for_lines(tx, [product_id], on).get(product_id)
    if found is None:
        raise Deny("not_found")
    return found


def customer_snapshot(tx: Session, customer_id: uuid.UUID) -> CustomerSnapshot:
    """What sales copies onto a draft (§8.1). Deny("not_found") for an unknown, another
    business's or deleted customer."""
    row = tx.execute(
        text(
            "select id, name, gstin, gstin_state_code, billing_line1, billing_line2, billing_city, billing_pin,"
            " billing_state_code, delivery_same_as_billing, delivery_line1, delivery_line2, delivery_city,"
            " delivery_pin, delivery_state_code, credit_days, status, buyer_kind"
            f" from catalog.customers where id = :c and {_MINE} and status <> 'deleted'"
        ),
        {"c": customer_id},
    ).one_or_none()
    if row is None:
        raise Deny("not_found")
    billing = Address(row.billing_line1, row.billing_line2, row.billing_city, row.billing_pin, row.billing_state_code)
    delivery = billing if row.delivery_same_as_billing else Address(
        row.delivery_line1, row.delivery_line2, row.delivery_city, row.delivery_pin, row.delivery_state_code
    )
    return CustomerSnapshot(row.id, row.name, row.gstin, row.gstin_state_code, billing, delivery,
                            row.delivery_same_as_billing, row.credit_days, row.status, row.buyer_kind)


def special_buyer_gstins(tx: Session) -> frozenset[str]:
    """The GSTINs of this business's customers marked as an SEZ unit or developer or a buyer of deemed exports (#868),
    archived ones included. Imports hold an uploaded sale to one of them instead of filing it as ordinary B2B."""
    rows = tx.execute(text(f"select gstin from catalog.customers where {_MINE} and status <> 'deleted'"
                           " and buyer_kind <> 'regular' and gstin is not null")).scalars()
    return frozenset(rows)


def customer_names(tx: Session, customer_ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[str, str | None]]:
    """id -> (name, GSTIN) as they are now, for this business's customers among `customer_ids` (archived and
    deleted ones included, since an old invoice may name them). Another business's ids are simply left out.
    Sales' money owed lists (#599) read it."""
    if not customer_ids:
        return {}
    rows = tx.execute(
        text(f"select id, name, gstin from catalog.customers where id in :ids and {_MINE}").bindparams(
            bindparam("ids", expanding=True)),
        {"ids": list(customer_ids)},
    ).all()
    return {r.id: (r.name, r.gstin) for r in rows}


def _mark(tx: Session, table: str, ids: list[uuid.UUID]) -> int:
    return len(tx.execute(
        # Rows are locked in id order first, so two finalizes listing the same products in
        # a different order can't deadlock (Staff on #110).
        text(
            f"with locked as (select id from catalog.{table} where id in :ids and {_MINE}"
            f" and status <> 'deleted' order by id for update)"
            f" update catalog.{table} set first_used_at = coalesce(first_used_at, now())"
            f" where id in (select id from locked) returning id"
        ).bindparams(bindparam("ids", expanding=True)),
        {"ids": ids},
    ).all())


def mark_used(tx: Session, product_ids: list[uuid.UUID], customer_id: uuid.UUID | None = None) -> None:
    """Inside sales' finalize transaction (L3-6, [RM43-4]): sets first_used_at once, and
    raises Conflict("product_deleted") or Conflict("customer_deleted") if one was deleted
    meanwhile, so the finalize rolls back. One product on two lines counts once (RM-4.3
    row 14). It takes the same row lock as delete and doesn't bump version."""
    ids = sorted(set(product_ids))
    if ids and _mark(tx, "products", ids) != len(ids):
        raise Conflict("product_deleted", "A product on this invoice was deleted", fix="Remove the line and add it again")
    if customer_id is not None and _mark(tx, "customers", [customer_id]) != 1:
        raise Conflict("customer_deleted", "This invoice's customer was deleted", fix="Choose the customer again")


def setup_counts(tx: Session, on: date) -> SetupCounts:
    """For M3's products tile and the ON-6 checklist (§8.2)."""
    row = tx.execute(
        text(
            "select count(*) filter (where p.status = 'active'),"
            " count(*) filter (where p.status = 'active' and p.hsn is null),"
            f" (select count(*) from catalog.customers c where c.{_MINE} and c.status = 'active')"
            f" from catalog.products p where p.{_MINE} and p.status <> 'deleted'"
        ),
        {"on": on},
    ).one()
    return SetupCounts(*row)


def code_in_use(tx: Session, code: str) -> bool:
    """Is this product code taken in the bound business (case folded, deleted products do not count)? For a screen
    that asks before it submits; the create itself still refuses a taken code."""
    return tx.execute(
        text(f"select 1 from catalog.products where {_MINE} and lower(code) = lower(:c) and status <> 'deleted'"),
        {"c": (code or "").strip()}).first() is not None



def fold_name(name: str) -> str:
    """A product name for matching: spaces folded and case ignored, nothing else (no fuzzy matching)."""
    return " ".join(name.split()).casefold()


def products_named(tx: Session, names: list[str]) -> dict[str, tuple[uuid.UUID, str, str]]:
    """For the purchase check screen (D-129): each folded name that exactly one active product of the bound business has,
    with that product's id, code and name. A name two products share, or none has, is left out, so nothing is guessed."""
    wanted = sorted({fold_name(n) for n in names if n and n.strip()})
    if not wanted:
        return {}
    rows = tx.execute(
        text(f"select id, code, name, lower(regexp_replace(btrim(name), '\\s+', ' ', 'g')) as k from catalog.products"
             f" where {_MINE} and status = 'active'"
             " and lower(regexp_replace(btrim(name), '\\s+', ' ', 'g')) in :names").bindparams(
            bindparam("names", expanding=True)), {"names": wanted}).all()
    found: dict[str, list] = {}
    for r in rows:
        found.setdefault(fold_name(r.name), []).append((r.id, r.code, r.name))
    return {k: v[0] for k, v in found.items() if len(v) == 1}


def units_by_code(tx: Session, codes: list[str]) -> dict[str, str]:
    """For a marketplace line's SKU (D-127, F2b): each folded product code that an active product of the bound business
    has, with that product's unit. Matching is exact on the code (spaces trimmed, case ignored); no fuzzy matching.
    A code can belong to only one product of a business, so nothing is ambiguous."""
    wanted = sorted({c.strip().casefold() for c in codes if c and c.strip()})
    if not wanted:
        return {}
    rows = tx.execute(
        text(f"select code, uqc from catalog.products where {_MINE} and status = 'active'"
             " and lower(btrim(code)) in :codes").bindparams(bindparam("codes", expanding=True)), {"codes": wanted}).all()
    return {r.code.strip().casefold(): r.uqc for r in rows}


def movements_for_document(tx: Session, document_id: uuid.UUID) -> int:
    """How many stock movements a sales document wrote (an invoice's sale_out rows, a credit note's return_in and written_off rows), in the bound business. Read-only."""
    return tx.execute(
        text(f"select count(*) from catalog.stock_movements where {_MINE} and source_type in ('sales_invoice', 'sales_credit_note', 'credit_note_write_off', 'sales_debit_note')"
             " and source_id = :d"), {"d": document_id}).scalar_one()
